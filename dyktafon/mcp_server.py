"""Stdio MCP server that gives the dyktafon voice assistant eyes, a pen and hands on the desktop.

It is a thin proxy: each tool sends one JSON line to the dyktafon daemon's control socket,
reads one JSON line back and turns it into MCP content. The daemon does the real work
(screenshots, the on-screen overlay, TTS, pointer/keyboard input, confirmation prompts).

Run it standard-library only, e.g. in a Claude Code MCP config:

    /usr/bin/python3 -I /home/user/Code/dyktafon/dyktafon/mcp_server.py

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
    "Fast desktop access for the voice assistant: open_url opens any URL in the user's Firefox "
    "instantly (~15 ms), act batches clicks/typing/hotkeys/waits and optional look_after in ONE "
    "call, screen_look captures a monitor in ~35 ms (left/right; TV ignored), screen_show draws "
    "bubbles and marks, speak talks right away (final=true skips repeating the final reply), "
    "pointer/type_text/press_keys act directly (all support look_after), confirm asks yes/no "
    "before anything irreversible. Coordinates are pixels of the latest screenshot of that monitor."
)

DEFAULT_TIMEOUT = 15.0
MONITORS = ("left", "right")
LOOK_MONITORS = ("cursor", "left", "right", "both")
POINTER_ACTIONS = ("move", "click", "double_click", "right_click", "middle_click", "scroll")
ACT_ACTIONS = (*POINTER_ACTIONS, "type", "keys", "open_url", "wait")
MARK_TYPES = ("circle", "box", "arrow", "highlight")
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

# Screenshot size per monitor, to catch out-of-range coordinates. WHY preset: the daemon's scale
# is fixed (2560x1440 -> 1568x882), and the agent often sees the screen as a file attached to the
# command (Read), not through screen_look; pointer must work then too.
_last_size: dict[str, tuple[int, int]] = {"left": (1568, 882), "right": (1568, 882)}
_size_lock = threading.Lock()


def _check_point(monitor: str, x, y, what: str = "point", need_look: bool = False) -> None:
    with _size_lock:
        size = _last_size.get(monitor)
    if size is None:
        if need_look:
            raise ToolError(f"no screenshot of the {monitor} monitor yet: call screen_look first "
                            "(coordinates are pixels of that image)")
        return
    w, h = size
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
        if mon in MONITORS and isinstance(w, int) and isinstance(h, int):
            with _size_lock:
                _last_size[mon] = (w, h)
        lines.append(f"{mon} monitor ({shot.get('name', '?')}): image {w}x{h} px")
        content.append({"type": "text", "text": f"[{mon} monitor]"})
        content.append({"type": "image", "data": base64.b64encode(data).decode("ascii"),
                        "mimeType": mime})
    cur = reply.get("cursor")
    if isinstance(cur, dict) and cur.get("monitor"):
        lines.append(f"mouse cursor: {cur['monitor']} monitor at x={cur.get('x')}, y={cur.get('y')}")
    else:
        lines.append("mouse cursor: not on the left/right monitors (TV is ignored)")
    if reply.get("note"):
        lines.append(str(reply["note"]))
    lines.append("All coordinates for screen_show/pointer/act are pixels of these images "
                 "(x right, y down, origin top-left) plus the monitor name.")
    content.append({"type": "text", "text": "\n".join(lines)})
    return content


def tool_screen_look(args: dict) -> list[dict]:
    _no_extra(args, ("monitor",))
    monitor = _str(args, "monitor", required=False, default="cursor", choices=LOOK_MONITORS)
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
        monitor = _str(m, "monitor", choices=MONITORS)
        item: dict = {"type": kind, "monitor": monitor}
        if kind == "arrow":
            for k in ("x1", "y1", "x2", "y2"):
                item[k] = _px(m, k)
            _check_point(monitor, item["x1"], item["y1"], "arrow start")
            _check_point(monitor, item["x2"], item["y2"], "arrow end")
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
        monitor = _str(args, "monitor", required=False, choices=MONITORS)
        x = _px(args, "x", required=False)
        y = _px(args, "y", required=False)
        if (x is None) != (y is None):
            raise ToolError("give both 'x' and 'y' for the bubble, or neither")
        if x is not None and not monitor:
            raise ToolError("'monitor' is required when the bubble has x/y")
        if monitor is None:
            # Default to the monitor the user is looking at (where the mouse is).
            try:
                cur = daemon_call({"cmd": "cursor"})
                if cur.get("monitor") in MONITORS:
                    monitor = cur["monitor"]
            except ToolError:
                pass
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
    _no_extra(args, ("text", "wait", "final"))
    text = _str(args, "text").strip()
    wait = _bool(args, "wait", False)
    final = _bool(args, "final", False)
    # Speech runs at roughly 12-15 characters per second; allow generous slack when waiting.
    timeout = min(300.0, DEFAULT_TIMEOUT + len(text) / 5) if wait else DEFAULT_TIMEOUT
    daemon_call({"cmd": "speak", "text": text, "wait": wait, "final": final}, timeout=timeout)
    return _text("ok, spoken" if wait else "ok, speaking")


def tool_open_url(args: dict) -> list[dict]:
    _no_extra(args, ("url",))
    url = _str(args, "url").strip()
    reply = daemon_call({"cmd": "open_url", "url": url})
    return _text(f"ok, opened in {reply.get('browser', 'browser')}: {url}")


def _validate_combo(combo: str) -> str:
    c = combo.strip().lower().replace(" ", "")
    tokens = c.split("+")
    if not all(KEY_TOKEN.match(t) for t in tokens):
        raise ToolError(f"invalid key combination {c!r}: use names joined by '+', "
                        "e.g. 'ctrl+l', 'enter', 'alt+f4', 'ctrl+shift+t'")
    return c


def _attach_look(msg: dict, args: dict) -> str | None:
    look = _str(args, "look_after", required=False, choices=LOOK_MONITORS)
    if look:
        msg["look_after"] = look
        delay = _num(args, "look_delay", required=False, default=0.15, minimum=0, maximum=5)
        msg["look_delay"] = delay
    return look


def tool_pointer(args: dict) -> list[dict]:
    _no_extra(args, ("action", "monitor", "x", "y", "amount", "look_after", "look_delay"))
    action = _str(args, "action", choices=POINTER_ACTIONS)
    monitor = _str(args, "monitor", choices=MONITORS)
    x = _px(args, "x")
    y = _px(args, "y")
    _check_point(monitor, x, y, need_look=True)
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
    reply = daemon_call(msg)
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
    timeout = min(120.0, DEFAULT_TIMEOUT + len(text) / 20)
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
    reply = daemon_call(msg)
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
                mon = _str(s, "monitor", choices=MONITORS)
                x, y = _px(s, "x"), _px(s, "y")
                _check_point(mon, x, y, need_look=True)
                step.update({"monitor": mon, "x": x, "y": y})
                if action == "scroll":
                    step["amount"] = _num(s, "amount", required=False, default=3, minimum=-50, maximum=50, integer=True)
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
    reply = daemon_call(msg, timeout=min(120.0, DEFAULT_TIMEOUT + extra_wait))
    out = _text(f"ok, completed {reply.get('done', len(steps))} step(s)")
    if look:
        out.extend(_format_shots(reply))
    return out


def tool_confirm(args: dict) -> list[dict]:
    _no_extra(args, ("question", "timeout_seconds"))
    question = _str(args, "question").strip()
    timeout = _num(args, "timeout_seconds", required=False, default=30, minimum=5, maximum=300)
    reply = daemon_call({"cmd": "confirm", "text": question, "timeout": timeout},
                        timeout=timeout + 5)
    answer = reply.get("answer")
    if answer == "yes":
        return _text("yes - the user confirmed")
    if answer == "no":
        return _text("no - the user declined; do not do it")
    if answer == "timeout":
        return _text("timeout - no answer; treat it as no and do not do it")
    raise ToolError(f"unexpected answer from the daemon: {answer!r}")


_MONITOR_PROP = {"type": "string", "enum": list(MONITORS)}

TOOLS: list[dict] = [
    {
        "name": "screen_look",
        "description": (
            "Take a screenshot to see what the user sees. Use it whenever the request refers to "
            "something on screen ('this', 'here', 'what is that', 'click ...'), and before and "
            "after every pointer action. 'cursor' (default) = the monitor with the mouse; "
            "'both' = left and right. The TV is ignored. Returns the image(s), their size and "
            "the mouse position; all coordinates for the other tools are pixels of these images."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"monitor": {"type": "string", "enum": list(LOOK_MONITORS),
                                       "default": "cursor"}},
            "additionalProperties": False,
        },
        "annotations": {"title": "Look at the screen", "readOnlyHint": True},
    },
    {
        "name": "screen_show",
        "description": (
            "Draw on the user's screen so they don't have to open the chat: a short answer as a "
            "text bubble and/or circles, boxes, arrows or highlights pointing at where to look "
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
                                    "arrow: x1,y1 -> x2,y2 (tip). Optional label, color."),
                    "items": {
                        "type": "object",
                        "properties": {
                            "type": {"type": "string", "enum": list(MARK_TYPES)},
                            "monitor": _MONITOR_PROP,
                            "x": {"type": "number"}, "y": {"type": "number"},
                            "r": {"type": "number"},
                            "w": {"type": "number"}, "h": {"type": "number"},
                            "x1": {"type": "number"}, "y1": {"type": "number"},
                            "x2": {"type": "number"}, "y2": {"type": "number"},
                            "label": {"type": "string"},
                            "color": {"type": "string", "description": "e.g. 'red' or '#ff8800'"},
                        },
                        "required": ["type", "monitor"],
                        "additionalProperties": False,
                    },
                },
                "monitor": {**_MONITOR_PROP, "description": "Monitor for the text bubble."},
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
            "Open a URL directly in a new tab of the user's running Firefox (~15 ms). ALWAYS "
            "prefer this over ctrl+t/type_text/enter or any embedded browser when opening a web page."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"url": {"type": "string", "description": "Full http(s):// URL to open."}},
            "required": ["url"],
            "additionalProperties": False,
        },
        "annotations": {"title": "Open URL in Firefox", "destructiveHint": False},
    },
    {
        "name": "act",
        "description": (
            "Run multiple desktop steps in ONE tool call (saves round-trips!): click/double_click/"
            "right_click/move/scroll, type (with optional press_enter), keys (hotkey combo), "
            "open_url, wait. Optionally set look_after ('cursor'|'left'|'right'|'both') to get a "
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
                            "monitor": _MONITOR_PROP,
                            "x": {"type": "number"}, "y": {"type": "number"},
                            "amount": {"type": "integer"},
                            "text": {"type": "string"},
                            "press_enter": {"type": "boolean"},
                            "combo": {"type": "string"},
                            "url": {"type": "string"},
                            "seconds": {"type": "number"},
                        },
                        "required": ["action"],
                        "additionalProperties": False,
                    },
                },
                "look_after": {"type": "string", "enum": list(LOOK_MONITORS),
                               "description": "Take a screenshot after the last step and return it."},
                "look_delay": {"type": "number", "default": 0.15, "minimum": 0, "maximum": 5,
                               "description": "Seconds to wait before look_after screenshot."},
            },
            "required": ["steps"],
            "additionalProperties": False,
        },
        "annotations": {"title": "Batch desktop actions", "destructiveHint": True},
    },
    {
        "name": "speak",
        "description": (
            "Say a short sentence aloud right now, e.g. 'Pracuję nad tym, za chwilę wrócę.' "
            "before delegating longer work. Set final=true when speaking your final answer early "
            "(e.g. alongside t3_thread_organize) so the daemon won't read it a second time."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string"},
                "wait": {"type": "boolean", "default": False,
                         "description": "true = return only after the speech has finished."},
                "final": {"type": "boolean", "default": False,
                          "description": "true = this IS the final spoken answer for this turn."},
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
            "(e.g. 'left') if you want a screenshot right after in the same call instead of a separate "
            "screen_look. Before anything irreversible, call confirm first. scroll: amount > 0 down, < 0 up."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": list(POINTER_ACTIONS)},
                "monitor": _MONITOR_PROP,
                "x": {"type": "number", "description": "Pixel x in that monitor's screenshot."},
                "y": {"type": "number", "description": "Pixel y in that monitor's screenshot."},
                "amount": {"type": "integer", "default": 3,
                           "description": "scroll only: notches, > 0 down, < 0 up."},
                "look_after": {"type": "string", "enum": list(LOOK_MONITORS)},
                "look_delay": {"type": "number", "default": 0.15, "minimum": 0, "maximum": 5},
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
                "look_after": {"type": "string", "enum": list(LOOK_MONITORS)},
                "look_delay": {"type": "number", "default": 0.15, "minimum": 0, "maximum": 5},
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
                "look_after": {"type": "string", "enum": list(LOOK_MONITORS)},
                "look_delay": {"type": "number", "default": 0.15, "minimum": 0, "maximum": 5},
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
            "or timeout (treat timeout as no). Phrase the question in Polish."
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
    "act": tool_act,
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
        return {"tools": TOOLS}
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
