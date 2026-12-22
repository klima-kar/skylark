"""Stdio MCP server that gives the dyktafon voice assistant eyes, a pen and hands on the desktop.

It is a thin proxy: each tool sends one JSON line to the dyktafon daemon's control socket,
reads one JSON line back and turns it into MCP content. The daemon does the real work
(screenshots, the on-screen overlay, TTS, pointer/keyboard input, confirmation prompts).

Run it standard-library only, e.g. in a Claude Code MCP config:

    /usr/bin/python3 -I <repo>/dyktafon/mcp_server.py

MCP transport: newline-delimited JSON-RPC 2.0 on stdin/stdout; logs go to stderr only.

Environment:
    DYKTAFON_SOCKET  path of the daemon socket (default
                     $XDG_RUNTIME_DIR/dyktafon/dyktafon.sock, or /run/user/<uid>/... when
                     XDG_RUNTIME_DIR is unset). Used by tests to point at a fake daemon.
    DYKTAFON_MCP_DEBUG=1  log every request to stderr.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import socket
import sys
import threading

log = logging.getLogger("dyktafon-mcp")

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
SERVER_INFO = {"name": "dyktafon", "version": "1.0"}
INSTRUCTIONS = (
    "Fast desktop access for the voice assistant. Pages: find_page finds the user's own pages by "
    "name (bookmarks, history) and can open the best one, open_url opens a known address in their "
    "browser. Windows: window_list, window (focus, move to a monitor, maximize, close...), open_app. "
    "Screen: screen_look captures a monitor in ~35 ms, screen_show draws bubbles, marks and SVG. "
    "Hands: click_on presses a button or link by its name (no screenshot needed; controls lists the "
    "names), act batches clicks/typing/hotkeys/waits in ONE call; pointer/type_text/press_keys do one. "
    "Most take look_after for a screenshot in the same result. speak is the ONLY way the user hears you "
    "(your written reply is only shown on their screen); stay silent when they can see the result. "
    "confirm asks yes/no before anything irreversible. "
    "The daemon asks the user by itself before a click or Enter that sends, buys or deletes. remember, "
    "routine, remind and notify_when_done are for later. "
    "Coordinates are pixels of the latest screenshot of that monitor."
)

DEFAULT_TIMEOUT = 15.0
SPEAK_CHARS = 200
HANDS_TIMEOUT = 60.0  # the daemon may ask the user first (30 s)
LOOK_EXTRA = ("cursor", "all", "both")
POINTER_ACTIONS = ("move", "click", "double_click", "right_click", "middle_click", "scroll")
ACT_ACTIONS = (*POINTER_ACTIONS, "click_on", "type", "keys", "open_url", "wait")
CLICK_BUTTONS = ("click", "double_click", "right_click", "middle_click")
MARK_TYPES = ("circle", "box", "arrow", "highlight", "svg")
ROUTINE_OPS = ("save", "run", "list", "delete")
WINDOW_ACTIONS = ("focus", "move", "maximize", "restore", "minimize", "fullscreen", "left_half", "right_half", "close")
KEY_TOKEN = re.compile(r"^[a-z0-9]+$")


def socket_path() -> str:
    env = os.environ.get("DYKTAFON_SOCKET")
    if env:
        return env
    runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return os.path.join(runtime, "dyktafon", "dyktafon.sock")


class ToolError(Exception):
    """A failure reported to the model as a tool result with isError: true."""


def daemon_call(msg: dict, timeout: float = DEFAULT_TIMEOUT) -> dict:
    """Send one request to the daemon and return its reply; raise ToolError on any failure."""
    path = socket_path()
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        try:
            s.connect(path)
        except (FileNotFoundError, ConnectionRefusedError) as ex:
            raise ToolError("dyktafon daemon is not running") from ex
        s.sendall((json.dumps(msg, ensure_ascii=False) + "\n").encode())
        line = s.makefile("rb").readline()
    except socket.timeout as ex:
        raise ToolError(f"dyktafon daemon did not answer within {timeout:g} s") from ex
    except OSError as ex:
        raise ToolError(f"cannot talk to the dyktafon daemon: {ex}") from ex
    finally:
        s.close()
    if not line:
        raise ToolError("dyktafon daemon closed the connection without a reply")
    try:
        reply = json.loads(line)
    except ValueError as ex:
        raise ToolError("dyktafon daemon sent an invalid reply") from ex
    if not isinstance(reply, dict):
        raise ToolError("dyktafon daemon sent an invalid reply")
    if not reply.get("ok"):
        raise ToolError(str(reply.get("error") or "dyktafon daemon reported a failure"))
    return reply


# ---- argument validation -----------------------------------------------------------------


def _num(args: dict, key: str, *, required: bool = True, default=None, minimum=None,
         maximum=None, integer: bool = False):
    v = args.get(key)
    if v is None:
        if required:
            raise ToolError(f"'{key}' is required")
        return default
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ToolError(f"'{key}' must be a number, got {json.dumps(v)}")
    if integer and v != int(v):
        raise ToolError(f"'{key}' must be a whole number")
    if minimum is not None and v < minimum:
        raise ToolError(f"'{key}' must be >= {minimum}")
    if maximum is not None and v > maximum:
        raise ToolError(f"'{key}' must be <= {maximum}")
    return int(round(v)) if integer or float(v).is_integer() else v


def _px(args: dict, key: str, *, required: bool = True):
    """A pixel coordinate: a non-negative number, rounded to a whole pixel."""
    v = _num(args, key, required=required, minimum=0)
    return None if v is None else int(round(v))


def _str(args: dict, key: str, *, required: bool = True, default=None, choices=None):
    v = args.get(key)
    if v is None:
        if required:
            raise ToolError(f"'{key}' is required")
        return default
    if not isinstance(v, str):
        raise ToolError(f"'{key}' must be a string")
    if choices is not None and v not in choices:
        raise ToolError(f"'{key}' must be one of {', '.join(choices)} (got {v!r})")
    if required and not v.strip():
        raise ToolError(f"'{key}' must not be empty")
    return v


def _bool(args: dict, key: str, default: bool) -> bool:
    v = args.get(key)
    if v is None:
        return default
    if not isinstance(v, bool):
        raise ToolError(f"'{key}' must be true or false")
    return v


def _no_extra(args: dict, allowed: tuple[str, ...]) -> None:
    extra = sorted(set(args) - set(allowed))
    if extra:
        raise ToolError(f"unknown argument(s): {', '.join(extra)}; allowed: {', '.join(allowed) or 'none'}")


# ---- tools -------------------------------------------------------------------------------

# The user's monitors: alias -> (connector name, screenshot width, height). Asked from the daemon.
_monitors: dict[str, tuple[str, int, int]] = {}
_mon_lock = threading.Lock()


def monitors(refresh: bool = False) -> dict[str, tuple[str, int, int]]:
    with _mon_lock:
        if refresh or not _monitors:
            reply = daemon_call({"cmd": "monitors"})
            _monitors.clear()
            for m in reply.get("monitors") or []:
                _monitors[m["alias"]] = (m["name"], int(m["width"]), int(m["height"]))
        return dict(_monitors)


def _monitor(args: dict, key: str = "monitor", *, required: bool = True, extra: tuple[str, ...] = ()) -> str | None:
    """A monitor argument as its alias; its connector name ("DP-1") works too."""
    v = _str(args, key, required=required)
    if v is None or v in extra:
        return v
    for refresh in (False, True):  # a monitor may have been plugged in since
        known = monitors(refresh)
        for alias, (name, _, _) in known.items():
            if v in (alias, name):
                return alias
    raise ToolError(f"'{key}' must be one of {', '.join((*extra, *known))} (got {v!r})")


def _check_point(monitor: str, x, y, what: str = "point") -> None:
    _, w, h = monitors()[monitor]
    if not (0 <= x < w and 0 <= y < h):
        raise ToolError(f"{what} ({x}, {y}) is outside the {monitor} screenshot ({w}x{h} px)")


def _text(s: str) -> list[dict]:
    return [{"type": "text", "text": s}]


def _format_shots(reply: dict) -> list[dict]:
    shots = reply.get("shots")
    if not isinstance(shots, list) or not shots:
        return []
    content: list[dict] = []
    lines = []
    for shot in shots:
        path = shot.get("path") or ""
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError as ex:
            raise ToolError(f"cannot read screenshot {path!r}: {ex.strerror or ex}") from ex
        ext = os.path.splitext(path)[1].lower()
        mime = "image/png" if ext == ".png" else "image/webp" if ext == ".webp" else "image/jpeg"
        mon, w, h = shot.get("monitor"), shot.get("width"), shot.get("height")
        lines.append(f"{mon} monitor ({shot.get('name', '?')}): image {w}x{h} px")
        content.append({"type": "text", "text": f"[{mon} monitor]"})
        content.append({"type": "image", "data": base64.b64encode(data).decode("ascii"),
                        "mimeType": mime})
    cur = reply.get("cursor")
    if isinstance(cur, dict) and cur.get("monitor"):
        lines.append(f"mouse cursor: {cur['monitor']} monitor at x={cur.get('x')}, y={cur.get('y')}")
    else:
        lines.append("mouse cursor: on a screen the assistant does not see")
    if reply.get("note"):
        lines.append(str(reply["note"]))
    lines.append("All coordinates for screen_show/pointer/act are pixels of these images "
                 "(x right, y down, origin top-left) plus the monitor name.")
    content.append({"type": "text", "text": "\n".join(lines)})
    return content


def tool_screen_look(args: dict) -> list[dict]:
    _no_extra(args, ("monitor",))
    monitor = _monitor(args, required=False, extra=LOOK_EXTRA) or "cursor"
    reply = daemon_call({"cmd": "screen", "monitor": monitor})
    content = _format_shots(reply)
    if not content:
        raise ToolError("dyktafon daemon returned no screenshot (is it up to date?)")
    return content


def _mark_item(i: int, m) -> dict:
    if not isinstance(m, dict):
        raise ToolError(f"marks[{i}] must be an object")
    where = f"marks[{i}]"
    try:
        kind = _str(m, "type", choices=MARK_TYPES)
        monitor = _monitor(m)
        item: dict = {"type": kind, "monitor": monitor}
        if kind == "arrow":
            for k in ("x1", "y1", "x2", "y2"):
                item[k] = _px(m, k)
            _check_point(monitor, item["x1"], item["y1"], "arrow start")
            _check_point(monitor, item["x2"], item["y2"], "arrow end")
        elif kind == "svg":
            item["svg"] = _str(m, "svg")
            box = {k: _num(m, k, required=False, minimum=0) for k in ("x", "y", "w", "h")}
            if None in box.values() and any(v is not None for v in box.values()):
                raise ToolError("give all of x, y, w, h for the drawing, or none (the whole monitor)")
            item.update({k: v for k, v in box.items() if v is not None})
        else:
            item["x"] = _px(m, "x")
            item["y"] = _px(m, "y")
            _check_point(monitor, item["x"], item["y"])
            if kind == "circle":
                r = _num(m, "r", required=False, minimum=1)
                if r is not None:
                    item["r"] = r
            else:
                item["w"] = _num(m, "w", minimum=1)
                item["h"] = _num(m, "h", minimum=1)
        for k in ("label", "color"):
            v = _str(m, k, required=False)
            if v:
                item[k] = v
    except ToolError as ex:
        raise ToolError(f"{where}: {ex}") from None
    return item


def tool_screen_show(args: dict) -> list[dict]:
    _no_extra(args, ("text", "marks", "monitor", "x", "y", "seconds", "add"))
    text = _str(args, "text", required=False)
    marks = args.get("marks")
    if marks is None:
        marks = []
    if not isinstance(marks, list):
        raise ToolError("'marks' must be an array")
    seconds = _num(args, "seconds", required=False, default=10, minimum=0, maximum=3600)
    add = _bool(args, "add", False)
    items = [_mark_item(i, m) for i, m in enumerate(marks)]
    if text is not None and text.strip():
        bubble: dict = {"type": "text", "text": text.strip()}
        monitor = _monitor(args, required=False)
        x = _px(args, "x", required=False)
        y = _px(args, "y", required=False)
        if (x is None) != (y is None):
            raise ToolError("give both 'x' and 'y' for the bubble, or neither")
        if x is not None and not monitor:
            raise ToolError("'monitor' is required when the bubble has x/y")
        if monitor:
            bubble["monitor"] = monitor
        if x is not None:
            _check_point(monitor, x, y, "bubble anchor")
            bubble["x"], bubble["y"] = x, y
        items.insert(0, bubble)
    elif any(args.get(k) is not None for k in ("x", "y")):
        raise ToolError("'x'/'y' position the text bubble; give 'text' too")
    if not items:
        raise ToolError("nothing to show: give 'text' and/or 'marks' (use screen_clear to clear)")
    daemon_call({"cmd": "overlay", "items": items, "seconds": seconds, "replace": not add})
    how = "until cleared" if seconds == 0 else f"for {seconds:g} s"
    return _text(f"ok, showing {len(items)} item(s) {how}")


def tool_screen_clear(args: dict) -> list[dict]:
    _no_extra(args, ())
    daemon_call({"cmd": "overlay", "clear": True})
    return _text("ok")


def tool_speak(args: dict) -> list[dict]:
    _no_extra(args, ("text", "wait", "long"))
    text = _str(args, "text").strip()
    wait = _bool(args, "wait", False)
    if len(text) > SPEAK_CHARS and not _bool(args, "long", False):
        raise ToolError(f"nothing was said: {len(text)} characters is too long to listen to (max {SPEAK_CHARS}). Say only the "
                        "answer, in one short sentence. long=true is only for when the user asked you to read or explain something")
    # Speech runs at roughly 12-15 characters per second; allow generous slack when waiting.
    timeout = min(300.0, DEFAULT_TIMEOUT + len(text) / 5) if wait else DEFAULT_TIMEOUT
    if daemon_call({"cmd": "speak", "text": text, "wait": wait}, timeout=timeout).get("muted"):
        return _text("ok, but the user has switched the voice off: it was shown on their screen instead")
    return _text("ok, spoken" if wait else "ok, speaking")


def tool_open_url(args: dict) -> list[dict]:
    _no_extra(args, ("url", "browser", "look_after", "look_delay"))
    url = _str(args, "url").strip()
    msg: dict = {"cmd": "open_url", "url": url, "browser": _str(args, "browser", required=False)}
    look = _attach_look(msg, args)
    reply = daemon_call(msg)
    out = _text(f"ok, opened in {reply.get('browser', 'browser')}: {url}"
                + (f"\nNOTE: {reply['note']}" if reply.get("note") else ""))
    return out + (_format_shots(reply) if look else [])


def tool_find_page(args: dict) -> list[dict]:
    _no_extra(args, ("query", "open", "limit", "browser"))
    msg = {"cmd": "find_page", "query": _str(args, "query"), "open": _bool(args, "open", False),
           "limit": _num(args, "limit", required=False, default=5, minimum=1, maximum=20, integer=True),
           "browser": _str(args, "browser", required=False)}
    reply = daemon_call(msg)
    pages = reply.get("pages") or []
    if not pages:
        return _text("nothing like that in the user's saved addresses, bookmarks or history. Try another name, "
                     "search the web, or ask the user; do not guess an address")
    lines = [f"- {p['title'][:100]} | {p['url'][:300]} | {p['source']}"
             + (f", {p['visits']} visits" if p.get("visits") else "") for p in pages]
    opened = reply.get("opened")
    head = (f"ok, opened in {opened['browser']}: {pages[0]['url'][:300]}" if opened
            else "not opened: no clear winner, pick one and call open_url" if msg["open"] else "best first:")
    return _text("\n".join([head, *lines]))


def _window_line(w: dict) -> str:
    where = f"{w['monitor']}" + (f" x={w['x']} y={w['y']} {w['w']}x{w['h']}" if "x" in w else "")
    state = f" [{', '.join(w['state'])}]" if w.get("state") else ""
    return f"- {w['app']}: {w['title']} | {where}{state} | id {w['id']}"


def tool_window_list(args: dict) -> list[dict]:
    _no_extra(args, ())
    wins = daemon_call({"cmd": "windows"}).get("windows") or []
    return _text("\n".join(["open windows, topmost first:", *map(_window_line, wins)]) if wins else "no open windows")


def tool_window(args: dict) -> list[dict]:
    _no_extra(args, ("window", "action", "monitor", "look_after", "look_delay"))
    action = _str(args, "action", required=False, default="focus", choices=WINDOW_ACTIONS)
    msg: dict = {"cmd": "window", "query": _str(args, "window"), "action": action,
                 "monitor": _monitor(args, required=False)}
    look = _attach_look(msg, args)
    reply = daemon_call(msg)
    now = reply.get("window")
    lines = [f"ok, {action}. The window now:", _window_line(now)] if now else [f"ok, {action}: the window is gone"]
    if action == "close" and now:
        lines = ["asked it to close, but it is still open (it may be asking about unsaved work):", _window_line(now)]
    if reply.get("others"):
        lines += ["other windows that matched (use the id if you meant one of them):",
                  *map(_window_line, reply["others"])]
    return _text("\n".join(lines)) + (_format_shots(reply) if look else [])


def tool_open_app(args: dict) -> list[dict]:
    _no_extra(args, ("app", "monitor", "new_window", "look_after", "look_delay"))
    msg: dict = {"cmd": "open_app", "query": _str(args, "app"), "monitor": _monitor(args, required=False),
                 "new": _bool(args, "new_window", False)}
    look = _attach_look(msg, args)
    reply = daemon_call(msg, timeout=DEFAULT_TIMEOUT + 10)
    how = "was already running, now in front" if reply.get("was_running") else "started"
    lines = [f"ok, {reply['app']} {how}"]
    lines.append(_window_line(reply["window"]) if reply.get("window")
                 else "its window has not appeared yet (slow start): check window_list before saying it is open"
                      + (", and move it then" if msg["monitor"] else ""))
    if reply.get("similar"):
        lines.append("similar applications: " + ", ".join(reply["similar"]))
    return _text("\n".join(lines)) + (_format_shots(reply) if look else [])


def _validate_combo(combo: str) -> str:
    c = combo.strip().lower().replace(" ", "")
    tokens = c.split("+")
    if not all(KEY_TOKEN.match(t) for t in tokens):
        raise ToolError(f"invalid key combination {c!r}: use names joined by '+', "
                        "e.g. 'ctrl+l', 'enter', 'alt+f4', 'ctrl+shift+t'")
    return c


def _attach_look(msg: dict, args: dict) -> str | None:
    look = _monitor(args, "look_after", required=False, extra=LOOK_EXTRA)
    if look:
        msg["look_after"] = look
        delay = _num(args, "look_delay", required=False, default=0.15, minimum=0, maximum=5)
        msg["look_delay"] = delay
    return look


def tool_pointer(args: dict) -> list[dict]:
    _no_extra(args, ("action", "monitor", "x", "y", "amount", "look_after", "look_delay"))
    action = _str(args, "action", choices=POINTER_ACTIONS)
    monitor = _monitor(args)
    x = _px(args, "x")
    y = _px(args, "y")
    _check_point(monitor, x, y)
    msg: dict = {"cmd": "pointer", "action": action, "monitor": monitor, "x": x, "y": y}
    if action == "scroll":
        amount = _num(args, "amount", required=False, default=3, minimum=-50, maximum=50,
                      integer=True)
        if amount == 0:
            raise ToolError("'amount' must not be 0 (positive scrolls down, negative up)")
        msg["amount"] = amount
    elif args.get("amount") is not None:
        raise ToolError("'amount' is only for action 'scroll'")
    look = _attach_look(msg, args)
    reply = daemon_call(msg, timeout=HANDS_TIMEOUT)
    out = _text(f"ok, {action} at {monitor} ({x}, {y})")
    if look:
        out.extend(_format_shots(reply))
    return out


def tool_type_text(args: dict) -> list[dict]:
    _no_extra(args, ("text", "press_enter", "look_after", "look_delay"))
    text = args.get("text")
    if not isinstance(text, str) or text == "":
        raise ToolError("'text' is required and must be a non-empty string")
    press_enter = _bool(args, "press_enter", False)
    msg: dict = {"cmd": "keys", "text": text, "press_enter": press_enter}
    look = _attach_look(msg, args)
    timeout = min(150.0, HANDS_TIMEOUT + len(text) / 20)
    reply = daemon_call(msg, timeout=timeout)
    out = _text(f"ok, typed {len(text)} character(s)" + (" + enter" if press_enter else ""))
    if look:
        out.extend(_format_shots(reply))
    return out


def tool_press_keys(args: dict) -> list[dict]:
    _no_extra(args, ("combo", "look_after", "look_delay"))
    combo = _validate_combo(_str(args, "combo"))
    msg: dict = {"cmd": "keys", "combo": combo}
    look = _attach_look(msg, args)
    reply = daemon_call(msg, timeout=HANDS_TIMEOUT)
    out = _text(f"ok, pressed {combo}")
    if look:
        out.extend(_format_shots(reply))
    return out


def tool_act(args: dict) -> list[dict]:
    _no_extra(args, ("steps", "look_after", "look_delay"))
    raw_steps = args.get("steps")
    if not isinstance(raw_steps, list) or not raw_steps:
        raise ToolError("'steps' must be a non-empty array")
    if len(raw_steps) > 30:
        raise ToolError("'steps' has too many items (max 30)")
    steps: list[dict] = []
    extra_wait = 0.0
    for i, s in enumerate(raw_steps):
        if not isinstance(s, dict):
            raise ToolError(f"steps[{i}] must be an object")
        try:
            action = _str(s, "action", choices=ACT_ACTIONS)
            step: dict = {"action": action}
            if action in POINTER_ACTIONS:
                mon = _monitor(s)
                x, y = _px(s, "x"), _px(s, "y")
                _check_point(mon, x, y)
                step.update({"monitor": mon, "x": x, "y": y})
                if action == "scroll":
                    step["amount"] = _num(s, "amount", required=False, default=3, minimum=-50, maximum=50, integer=True)
            elif action == "click_on":
                step.update(_target(s))
            elif action == "type":
                t = s.get("text")
                if not isinstance(t, str) or t == "":
                    raise ToolError("'text' must be a non-empty string")
                step["text"] = t
                if _bool(s, "press_enter", False):
                    step["press_enter"] = True
                extra_wait += len(t) / 20
            elif action == "keys":
                step["combo"] = _validate_combo(_str(s, "combo"))
            elif action == "open_url":
                step["url"] = _str(s, "url").strip()
            elif action == "wait":
                sec = _num(s, "seconds", required=False, default=0.3, minimum=0, maximum=10)
                step["seconds"] = sec
                extra_wait += sec
        except ToolError as ex:
            raise ToolError(f"steps[{i}]: {ex}") from None
        steps.append(step)
    msg: dict = {"cmd": "act", "steps": steps}
    look = _attach_look(msg, args)
    reply = daemon_call(msg, timeout=min(200.0, HANDS_TIMEOUT + extra_wait))
    out = _text("\n".join([f"ok, completed {reply.get('done', len(steps))} step(s)", *(reply.get("notes") or [])]))
    if look:
        out.extend(_format_shots(reply))
    return out


def _target(args: dict) -> dict:
    """Which control: click_on's arguments, alone or as a step of act."""
    out: dict = {"name": _str(args, "name").strip(), "window": _str(args, "window", required=False),
                 "role": _str(args, "role", required=False),
                 "nth": _num(args, "nth", required=False, minimum=1, integer=True),
                 "button": _str(args, "button", required=False, choices=CLICK_BUTTONS)}
    return {k: v for k, v in out.items() if v is not None}


def tool_click_on(args: dict) -> list[dict]:
    _no_extra(args, ("name", "window", "role", "nth", "button", "look_after", "look_delay"))
    msg: dict = {"cmd": "click_on", **_target(args)}
    look = _attach_look(msg, args)
    reply = daemon_call(msg, timeout=HANDS_TIMEOUT)
    return _text("ok, " + "; ".join(reply.get("notes") or ["clicked"])) + (_format_shots(reply) if look else [])


def tool_controls(args: dict) -> list[dict]:
    _no_extra(args, ("window", "query", "limit"))
    reply = daemon_call({"cmd": "controls", "window": _str(args, "window", required=False),
                         "query": _str(args, "query", required=False),
                         "limit": _num(args, "limit", required=False, default=80, minimum=1, maximum=400, integer=True)})
    found = reply.get("controls") or []
    lines = [_window_line(reply["window"]), f"{len(found)} of {reply.get('total')} controls"
             + (", best match first:" if args.get("query") else ":")]
    for c in found:
        flags = [k for k in ("edit", "checked", "selected", "focused", "disabled") if c.get(k)]
        where = f" | {c['monitor']} x={c['x']} y={c['y']}" if "monitor" in c else " | on a monitor you do not use"
        lines.append(f"- {c['role']}: {c['name'] or '(no name)'}" + (f" [{', '.join(flags)}]" if flags else "") + where)
    return _text("\n".join(lines))


def tool_remember(args: dict) -> list[dict]:
    _no_extra(args, ("text", "forget"))
    reply = daemon_call({"cmd": "remember", "text": _str(args, "text"), "forget": _bool(args, "forget", False)})
    if reply.get("removed"):
        return _text("ok, forgotten: " + "; ".join(reply["removed"]))
    return _text("ok, remembered (new threads will know it)")


def tool_routine(args: dict) -> list[dict]:
    _no_extra(args, ("op", "name", "steps", "from_windows"))
    op = _str(args, "op", choices=ROUTINE_OPS)
    steps = args.get("steps") or []
    if not isinstance(steps, list) or not all(isinstance(s, dict) for s in steps):
        raise ToolError("'steps' must be an array of objects")
    reply = daemon_call({"cmd": "routine", "op": op, "name": _str(args, "name", required=op != "list"), "steps": steps,
                         "from_windows": _bool(args, "from_windows", False)}, timeout=150)
    if op == "list":
        known = reply.get("routines") or {}
        return _text("\n".join(f"- {n}: {json.dumps(s, ensure_ascii=False)}" for n, s in known.items()) or "no routines yet")
    if op == "save":
        return _text(("ok, replaced" if reply.get("replaced") else "ok, saved") + "; steps: "
                     + json.dumps(reply.get("steps"), ensure_ascii=False))
    return _text(f"ok, {op} done")


def tool_remind(args: dict) -> list[dict]:
    _no_extra(args, ("text", "seconds", "at", "cancel_all"))
    if _bool(args, "cancel_all", False):
        return _text(f"ok, cancelled {daemon_call({'cmd': 'remind', 'cancel': True}).get('cancelled')}")
    seconds = _num(args, "seconds", required=False, minimum=1)
    at = _str(args, "at", required=False)
    if (seconds is None) == (at is None):
        raise ToolError("give either 'seconds' or 'at'")
    reply = daemon_call({"cmd": "remind", "text": _str(args, "text"), "seconds": seconds, "at": at})
    return _text(f"ok, will remind at {reply['at']}")


def tool_notify_when_done(args: dict) -> list[dict]:
    _no_extra(args, ("thread_id", "title"))
    reply = daemon_call({"cmd": "notify_when_done", "thread": _str(args, "thread_id"),
                         "title": _str(args, "title", required=False)}, timeout=30)
    return _text(f"ok, the user will hear when „{reply['title']}” is done; you may promise that")


def tool_confirm(args: dict) -> list[dict]:
    _no_extra(args, ("question", "timeout_seconds"))
    question = _str(args, "question").strip()
    timeout = _num(args, "timeout_seconds", required=False, default=30, minimum=5, maximum=300)
    reply = daemon_call({"cmd": "confirm", "text": question, "timeout": timeout},
                        timeout=timeout + 10)
    answer = reply.get("answer")
    if answer == "yes":
        return _text("yes - the user confirmed")
    if answer == "no":
        said = reply.get("said")
        return _text("no - the user declined; do not do it" if not said else
                     f"no - do not do it as asked. The user answered: \"{said}\". If that asks for something "
                     "else (first a backup, a change), do that and then confirm again")
    if answer == "timeout":
        return _text("timeout - no answer; treat it as no and do not do it")
    raise ToolError(f"unexpected answer from the daemon: {answer!r}")


def tool_list() -> list[dict]:
    """The tools, with the monitors this user has."""
    try:
        names = list(monitors(refresh=True))
    except ToolError:
        names = []  # the daemon is down: calls will say so
    monitor = {"type": "string", **({"enum": names} if names else {})}
    look = {"type": "string", **({"enum": [*LOOK_EXTRA, *names]} if names else {})}
    after = {
        "look_after": {**look, "description": "Take a screenshot of this monitor afterwards and return it."},
        "look_delay": {"type": "number", "default": 0.15, "minimum": 0, "maximum": 5,
                       "description": "Seconds to wait before that screenshot."},
    }
    browser = {"type": "string", "description": "Only if the user names one: firefox, chrome, chromium, brave, "
                                                "vivaldi or edge. Default: their usual browser."}
    return _tools(monitor, look, after, browser)


def _tools(_monitor_prop: dict, _look_prop: dict, _after: dict, _browser_prop: dict) -> list[dict]:
    _target_props = {
        "name": {"type": "string", "description": "click_on: the text on the button, link or field, as it is written there."},
        "window": {"type": "string", "description": "click_on: application or title words. Default: the active window."},
        "role": {"type": "string", "description": "click_on: only this kind, e.g. 'link', 'button', 'entry'."},
        "nth": {"type": "integer", "minimum": 1, "description": "click_on: which one, when several have that name."},
        "button": {"type": "string", "enum": list(CLICK_BUTTONS), "description": "click_on: default click."},
    }
    return [
        {
            "name": "screen_look",
            "description": (
                "Take a screenshot to see what the user sees. Use it whenever the request refers to "
                "something on screen ('this', 'here', 'what is that', 'click ...'), and before and "
                "after every pointer action. 'cursor' (default) = the monitor with the mouse; "
                "'all' = every one. Returns the image(s), their size and "
                "the mouse position; all coordinates for the other tools are pixels of these images."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {"monitor": {**_look_prop, "default": "cursor"}},
                "additionalProperties": False,
            },
            "annotations": {"title": "Look at the screen", "readOnlyHint": True},
        },
        {
            "name": "screen_show",
            "description": (
                "Draw on the user's screen so they don't have to open the chat: a short answer as a "
                "text bubble and/or circles, boxes, arrows, highlights or a free SVG drawing, pointing at where to look "
                "or click. Keep bubble text short (a sentence or a few lines). Mark coordinates are "
                "pixels of the latest screen_look image of that monitor. The bubble goes on the "
                "mouse's monitor at bottom-center unless monitor/x/y are given. Replaces what is "
                "shown unless add=true; seconds=0 keeps it until screen_clear."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "Short text for a bubble."},
                    "marks": {
                        "type": "array",
                        "description": ("circle: x,y[,r]; box/highlight: x,y (top-left),w,h; "
                                        "arrow: x1,y1 -> x2,y2 (tip). Optional label, color. svg: anything "
                                    "else (a sketch, a diagram, a face): markup in 'svg', drawn over the "
                                    "whole monitor in screenshot pixels, or into x,y,w,h."),
                        "items": {
                            "type": "object",
                            "properties": {
                                "type": {"type": "string", "enum": list(MARK_TYPES)},
                                "monitor": _monitor_prop,
                                "x": {"type": "number"}, "y": {"type": "number"},
                                "r": {"type": "number"},
                                "w": {"type": "number"}, "h": {"type": "number"},
                                "x1": {"type": "number"}, "y1": {"type": "number"},
                                "x2": {"type": "number"}, "y2": {"type": "number"},
                                "label": {"type": "string"},
                                "svg": {"type": "string", "description": (
                                    "SVG elements, <svg> wrapper optional: paths, shapes, text, gradients; no "
                                    "CSS, filters or scripts. Thick bright strokes read best.")},
                                "color": {"type": "string", "description": "a colour name or '#ff8800'"},
                            },
                            "required": ["type", "monitor"],
                            "additionalProperties": False,
                        },
                    },
                    "monitor": {**_monitor_prop, "description": "Monitor for the text bubble."},
                    "x": {"type": "number", "description": "Optional bubble anchor (needs y, monitor)."},
                    "y": {"type": "number"},
                    "seconds": {"type": "number", "default": 10, "minimum": 0,
                                "description": "How long to show; 0 = until screen_clear."},
                    "add": {"type": "boolean", "default": False,
                            "description": "true = keep what is already shown."},
                },
                "additionalProperties": False,
            },
            "annotations": {"title": "Show on screen", "readOnlyHint": False,
                            "destructiveHint": False},
        },
        {
            "name": "screen_clear",
            "description": "Remove everything screen_show has drawn on the screen.",
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
            "annotations": {"title": "Clear the screen overlay", "destructiveHint": False},
        },
        {
            "name": "open_url",
            "description": (
                "Open a URL directly in a new tab of the user's browser and bring it to the front. ALWAYS "
                "prefer this over ctrl+t/type_text/enter or any embedded browser. Only for an address you "
                "know from the user, find_page or a search: NEVER guess one."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {"url": {"type": "string", "description": "Full http(s):// URL to open."},
                               "browser": _browser_prop, **_after},
                "required": ["url"],
                "additionalProperties": False,
            },
            "annotations": {"title": "Open a page", "destructiveHint": False},
        },
        {
            "name": "find_page",
            "description": (
                "Find one of the user's own pages by name ('Home Assistant', 'mail', 'the forum I read "
                "yesterday') in their saved addresses, bookmarks and browsing history. Use it FIRST whenever "
                "they name a page or service without an address. open=true opens the best match at once when it "
                "clearly wins, else it returns candidates for open_url."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "The name in a few words, as its title would say it."},
                    "open": {"type": "boolean", "default": False},
                    "limit": {"type": "integer", "default": 5, "minimum": 1, "maximum": 20},
                    "browser": _browser_prop,
                },
                "required": ["query"],
                "additionalProperties": False,
            },
            "annotations": {"title": "Find the user's page", "destructiveHint": False},
        },
        {
            "name": "window_list",
            "description": "The open windows, topmost first: application, title, monitor, position, state, id.",
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
            "annotations": {"title": "List windows", "readOnlyHint": True},
        },
        {
            "name": "window",
            "description": (
                "Do something with an open window: focus (bring to the front), move (to a monitor), maximize, "
                "restore, minimize, fullscreen, left_half, right_half, close. A monitor can be given with any of "
                "them. \"On the left screen\" = move with monitor left; the halves only when they "
                "say half (\"on the left half\"). The window also comes to the front, and its state afterwards is returned. No need to call "
                "window_list or take a screenshot first. Never drag windows with the mouse or script KWin yourself."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "window": {"type": "string", "description": (
                        "Application name, words of the title, an id from window_list, or 'active'.")},
                    "action": {"type": "string", "enum": list(WINDOW_ACTIONS), "default": "focus"},
                    "monitor": _monitor_prop,
                    **_after,
                },
                "required": ["window"],
                "additionalProperties": False,
            },
            "annotations": {"title": "Control a window", "destructiveHint": False},
        },
        {
            "name": "open_app",
            "description": (
                "Show an installed application by name ('Steam', 'calculator', 'browser', in the user's language too): brings its window "
                "to the front if it runs, else starts it and waits for the window; with monitor, puts it there. "
                "Use it instead of the application menu or a shell command."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "app": {"type": "string"},
                    "monitor": _monitor_prop,
                    "new_window": {"type": "boolean", "default": False,
                                   "description": "true = start another one even if it already runs."},
                    **_after,
                },
                "required": ["app"],
                "additionalProperties": False,
            },
            "annotations": {"title": "Open an application", "destructiveHint": False},
        },
        {
            "name": "act",
            "description": (
                "Run multiple desktop steps in ONE tool call (saves round-trips!): click_on (a control by its name: "
                "prefer it over coordinates), click/double_click/right_click/move/scroll, type (with optional press_enter), keys (hotkey combo), "
                "open_url, wait. Optionally set look_after (a monitor) to get a "
                "fresh screenshot right back in the same result. Before anything irreversible call confirm first."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "steps": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "action": {"type": "string", "enum": list(ACT_ACTIONS)},
                                "monitor": _monitor_prop,
                                "x": {"type": "number"}, "y": {"type": "number"},
                                "amount": {"type": "integer"},
                                "text": {"type": "string"},
                                "press_enter": {"type": "boolean"},
                                "combo": {"type": "string"},
                                "url": {"type": "string"},
                                "seconds": {"type": "number"},
                                **_target_props,
                            },
                            "required": ["action"],
                            "additionalProperties": False,
                        },
                    },
                    **_after,
                },
                "required": ["steps"],
                "additionalProperties": False,
            },
            "annotations": {"title": "Batch desktop actions", "destructiveHint": True},
        },
        {
            "name": "click_on",
            "description": (
                "Click a button, link, tab, menu item or field BY ITS NAME in a window: no screenshot, no "
                "coordinates, much faster and surer than pointer. Several with that name: you get the list, "
                "then give a fuller name or nth. If the window does not describe its controls (games, some "
                "applications, a browser not restarted since accessibility was switched on), it says so: then "
                "screen_look and pointer."
            ),
            "inputSchema": {"type": "object", "properties": {**_target_props, **_after}, "required": ["name"],
                            "additionalProperties": False},
            "annotations": {"title": "Click by name", "destructiveHint": True},
        },
        {
            "name": "controls",
            "description": (
                "What can be clicked or filled in a window: names, kinds and positions of its buttons, links and "
                "fields, in ~0.1 s, without a screenshot. With query, the best matches first."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "window": {"type": "string", "description": "Application or title words. Default: the active window."},
                    "query": {"type": "string"},
                    "limit": {"type": "integer", "default": 80, "minimum": 1, "maximum": 400},
                },
                "additionalProperties": False,
            },
            "annotations": {"title": "List controls", "readOnlyHint": True},
        },
        {
            "name": "remember",
            "description": (
                "Keep one fact for all future conversations when the user asks to remember something, corrects how "
                "you should act, or explains a name ('serwer to atlas'). One self-contained sentence. Never "
                "passwords. forget=true removes the lines that contain the text."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {"text": {"type": "string"}, "forget": {"type": "boolean", "default": False}},
                "required": ["text"], "additionalProperties": False,
            },
            "annotations": {"title": "Remember", "destructiveHint": False},
        },
        {
            "name": "routine",
            "description": (
                "Named sets of steps the user starts by saying the name ('morning setup'), without you. "
                "op=save with from_windows=true stores the applications open now and their monitors ('remember "
                "this as…'); steps add more or replace that. Steps: {action: open_app, app, monitor, then: maximize|"
                "fullscreen|left_half|right_half}, {action: window, window, do, monitor}, {action: open_url, url}, "
                "{action: find_page, query}, {action: volume, level}, {action: say, text}, {action: keys, combo}, "
                "{action: type, text}, {action: click_on, name, window}, {action: wait, seconds}. To change one: "
                "list, then save it again."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "op": {"type": "string", "enum": list(ROUTINE_OPS)},
                    "name": {"type": "string", "description": "As the user will say it."},
                    "steps": {"type": "array", "items": {"type": "object"}},
                    "from_windows": {"type": "boolean", "default": False},
                },
                "required": ["op"], "additionalProperties": False,
            },
            "annotations": {"title": "Routines", "destructiveHint": False},
        },
        {
            "name": "remind",
            "description": "Say something aloud and show it at a later time, even after this conversation is over.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "What to say then, in the user's language."},
                    "seconds": {"type": "number", "description": "From now; or give 'at'."},
                    "at": {"type": "string", "description": "Local date and time, 2026-01-31T18:30."},
                    "cancel_all": {"type": "boolean", "default": False},
                },
                "additionalProperties": False,
            },
            "annotations": {"title": "Remind", "destructiveHint": False},
        },
        {
            "name": "notify_when_done",
            "description": (
                "Tell the user aloud when a T3 thread on this computer finishes or waits for an answer. Call it "
                "after dispatching work to a project thread, with that thread's id."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {"thread_id": {"type": "string"},
                               "title": {"type": "string", "description": "A short name to say, e.g. 'eksport map'."}},
                "required": ["thread_id"], "additionalProperties": False,
            },
            "annotations": {"title": "Notify when done", "destructiveHint": False},
        },
        {
            "name": "speak",
            "description": (
                "Say something aloud. This is the ONLY way the user hears you: your written reply is never "
                "read. Use it for what they can't see or would miss: the answer to a question, a failure, "
                "something you need from them, a result that comes after a longer wait. Don't use it to confirm "
                "what they see happen (a window moved, a page opened, a click): stay silent then. One short "
                "sentence with the answer first; no greeting, no repeating the request, no offers."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "wait": {"type": "boolean", "default": False,
                             "description": "true = return only after the speech has finished."},
                    "long": {"type": "boolean", "default": False,
                             "description": f"Allows more than {SPEAK_CHARS} characters: only when the user asked "
                                            "you to read a text or to explain more."},
                },
                "required": ["text"],
                "additionalProperties": False,
            },
            "annotations": {"title": "Speak", "destructiveHint": False},
        },
        {
            "name": "pointer",
            "description": (
                "Move, click or scroll the mouse in any app at screenshot coordinates. Pass look_after "
                "(a monitor) if you want a screenshot right after in the same call instead of a separate "
                "screen_look. Before anything irreversible, call confirm first. scroll: amount > 0 down, < 0 up."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": list(POINTER_ACTIONS)},
                    "monitor": _monitor_prop,
                    "x": {"type": "number", "description": "Pixel x in that monitor's screenshot."},
                    "y": {"type": "number", "description": "Pixel y in that monitor's screenshot."},
                    "amount": {"type": "integer", "default": 3,
                               "description": "scroll only: notches, > 0 down, < 0 up."},
                    **_after,
                },
                "required": ["action", "monitor", "x", "y"],
                "additionalProperties": False,
            },
            "annotations": {"title": "Mouse", "destructiveHint": True},
        },
        {
            "name": "type_text",
            "description": (
                "Type text into the focused field of the focused app. Optional press_enter=true presses "
                "Enter right after (call confirm first if it sends); optional look_after returns a screenshot."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "press_enter": {"type": "boolean", "default": False},
                    **_after,
                },
                "required": ["text"],
                "additionalProperties": False,
            },
            "annotations": {"title": "Type text", "destructiveHint": True},
        },
        {
            "name": "press_keys",
            "description": (
                "Press one key or key combination in the focused app, e.g. 'enter', 'ctrl+l', "
                "'ctrl+t', 'alt+tab', 'esc', 'ctrl+shift+t', 'pagedown', 'f5'. Optional look_after "
                "returns a screenshot right after."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "combo": {"type": "string"},
                    **_after,
                },
                "required": ["combo"],
                "additionalProperties": False,
            },
            "annotations": {"title": "Press keys", "destructiveHint": True},
        },
        {
            "name": "confirm",
            "description": (
                "Ask the user a yes/no question, shown on screen and spoken; they answer by "
                "clicking or by voice. MUST be used before anything irreversible: sending a "
                "message or email, posting, buying, deleting, submitting a form. Returns yes, no "
                "or timeout (treat timeout as no). Phrase the question in the user's language."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "question": {"type": "string"},
                    "timeout_seconds": {"type": "number", "default": 30, "minimum": 5,
                                        "maximum": 300},
                },
                "required": ["question"],
                "additionalProperties": False,
            },
            "annotations": {"title": "Ask for confirmation", "readOnlyHint": True},
        },
    ]


HANDLERS = {
    "screen_look": tool_screen_look,
    "screen_show": tool_screen_show,
    "screen_clear": tool_screen_clear,
    "open_url": tool_open_url,
    "find_page": tool_find_page,
    "window_list": tool_window_list,
    "window": tool_window,
    "open_app": tool_open_app,
    "act": tool_act,
    "click_on": tool_click_on,
    "controls": tool_controls,
    "remember": tool_remember,
    "routine": tool_routine,
    "remind": tool_remind,
    "notify_when_done": tool_notify_when_done,
    "speak": tool_speak,
    "pointer": tool_pointer,
    "type_text": tool_type_text,
    "press_keys": tool_press_keys,
    "confirm": tool_confirm,
}


# ---- JSON-RPC / MCP plumbing -------------------------------------------------------------


class RpcError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code, self.message = code, message


_out_lock = threading.Lock()


def send(obj) -> None:
    data = json.dumps(obj, ensure_ascii=True, separators=(",", ":")) + "\n"
    with _out_lock:
        sys.stdout.buffer.write(data.encode("ascii"))
        sys.stdout.buffer.flush()


def call_tool(params: dict) -> dict:
    name = params.get("name")
    if not isinstance(name, str):
        raise RpcError(-32602, "tools/call needs a string 'name'")
    handler = HANDLERS.get(name)
    if handler is None:
        raise RpcError(-32602, f"Unknown tool: {name}")
    args = params.get("arguments")
    if args is None:
        args = {}
    if not isinstance(args, dict):
        raise RpcError(-32602, "'arguments' must be an object")
    try:
        return {"content": handler(args), "isError": False}
    except ToolError as ex:
        return {"content": _text(f"error: {ex}"), "isError": True}
    except Exception as ex:  # noqa: BLE001 - never let a tool bug kill the server
        log.exception("tool %s failed", name)
        return {"content": _text(f"error: internal failure in {name}: {type(ex).__name__}: {ex}"),
                "isError": True}


def dispatch(method: str, params: dict):
    """Return the result of a request; raise RpcError for protocol errors."""
    if method == "initialize":
        asked = params.get("protocolVersion")
        version = asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
        return {"protocolVersion": version, "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO, "instructions": INSTRUCTIONS}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": tool_list()}
    if method == "tools/call":
        return call_tool(params)
    raise RpcError(-32601, f"Method not found: {method}")


def handle(msg) -> dict | None:
    """Handle one decoded JSON-RPC message; return the response or None for notifications."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
        return {"jsonrpc": "2.0", "id": msg.get("id") if isinstance(msg, dict) else None,
                "error": {"code": -32600, "message": "Invalid Request"}}
    method = msg.get("method")
    is_request = "id" in msg
    if method is None:
        return None  # a response to something we never send; ignore
    if not is_request:
        log.debug("notification %s", method)
        return None  # notifications/initialized, notifications/cancelled, ... never answered
    mid = msg["id"]
    if not isinstance(method, str):
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32600, "message": "Invalid Request"}}
    params = msg.get("params")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        return {"jsonrpc": "2.0", "id": mid,
                "error": {"code": -32602, "message": "params must be an object"}}
    log.debug("request %s %s", mid, method)
    try:
        return {"jsonrpc": "2.0", "id": mid, "result": dispatch(method, params)}
    except RpcError as ex:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": ex.code, "message": ex.message}}
    except Exception as ex:  # noqa: BLE001
        log.exception("request %s failed", method)
        return {"jsonrpc": "2.0", "id": mid,
                "error": {"code": -32603, "message": f"Internal error: {ex}"}}


def _handle_and_send(msg) -> None:
    reply = handle(msg)
    if reply is not None:
        send(reply)


def main() -> int:
    logging.basicConfig(
        stream=sys.stderr,
        level=logging.DEBUG if os.environ.get("DYKTAFON_MCP_DEBUG") else logging.INFO,
        format="dyktafon-mcp %(levelname)s %(message)s",
    )
    log.info("started (socket %s)", socket_path())
    workers: list[threading.Thread] = []
    for raw in sys.stdin.buffer:
        line = raw.strip()
        if not line:
            continue
        try:
            msg = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
            continue
        if isinstance(msg, list):  # JSON-RPC batch (allowed by 2025-03-26)
            if not msg:
                send({"jsonrpc": "2.0", "id": None,
                      "error": {"code": -32600, "message": "Invalid Request"}})
                continue
            replies = [r for r in (handle(m) for m in msg) if r is not None]
            if replies:
                send(replies)
            continue
        if isinstance(msg, dict) and msg.get("method") == "tools/call" and "id" in msg:
            # Tool calls may block (confirm waits for the user); keep answering pings meanwhile.
            t = threading.Thread(target=_handle_and_send, args=(msg,), daemon=True)
            t.start()
            workers = [w for w in workers if w.is_alive()] + [t]
        else:
            _handle_and_send(msg)
    for t in workers:  # let in-flight tool calls answer before exiting
        t.join(timeout=60)
    log.info("stdin closed, exiting")
    return 0


if __name__ == "__main__":
    sys.exit(main())
