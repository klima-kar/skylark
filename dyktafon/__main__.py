"""dyktafon: hold a button, speak, let go - the text is typed at the cursor.

  dyktafon daemon            run the tray daemon (systemd: dyktafon.service)
  dyktafon press | release   start / finish a recording (for a button or a program of yours)
  dyktafon toggle            start or finish a recording
  dyktafon cancel            drop the recording / stop typing
  dyktafon stop              stop the assistant: its speech, clicks, typing and turn
  dyktafon ask [-c] TEXT     send TEXT to the T3 voice assistant: a new thread (like Ctrl + button),
                             with -c the last assistant thread (like Shift + button)
  dyktafon transcribe FILE   transcribe a WAV file and print the text (no typing);
                             --assistant = as a command for the assistant
  dyktafon status            what it is doing (JSON with --json)
  dyktafon load [gpu|cpu]    load the model now
  dyktafon unload            unload the model (frees VRAM / RAM)
  dyktafon pause             pause / resume
  dyktafon settings          open the settings window
  dyktafon set KEY VALUE     change one setting (config.toml) and apply it; get KEY shows it
  dyktafon doctor [--json]   check what is missing and how to fix it (exit 1 = something is)
  dyktafon fetch voice|whisper [NAME]   download a voice or a Whisper model (no NAME: list them)
  dyktafon mouse             a Logitech mouse's button through Solaar: its buttons, connect, disconnect
  dyktafon reload            re-read ~/.config/dyktafon/config.toml
  dyktafon quit              stop the daemon
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

SOCKET = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "dyktafon" / "dyktafon.sock"


def send(msg: dict, timeout: float = 2.0) -> dict | None:
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(str(SOCKET))
        s.sendall((json.dumps(msg) + "\n").encode())
        data = s.makefile("r").readline()
        return json.loads(data) if data else None
    except (OSError, ValueError):
        return None
    finally:
        s.close()


def tr(text: str, **values) -> str:
    """WHY not at the top: press and release must start at once, and mostly print nothing."""
    from . import config, i18n

    config.load()
    return i18n.tr(text, **values)


def setting(cmd: str, args: list[str]) -> int:
    """get KEY | set KEY VALUE: a list is given as JSON, everything else as it is."""
    from . import config

    cfg, _ = config.load()
    if len(args) != (2 if cmd == "set" else 1) or args[0] not in cfg.__dict__ or args[0] == "places":
        print(f"dyktafon {cmd} KEY{' VALUE' if cmd == 'set' else ''}; {tr('keys: {names}', names=', '.join(cfg.__dict__))}", file=sys.stderr)
        return 2
    old = getattr(cfg, args[0])
    if cmd == "get":
        print(json.dumps(old, ensure_ascii=False) if isinstance(old, (list, dict)) else config.toml(old).strip('"'))
        return 0
    try:
        if isinstance(old, bool):
            value: object = {"true": True, "false": False}[args[1].lower()]
        elif isinstance(old, list):
            value = [str(v) for v in json.loads(args[1])]
        else:
            # A float written without a point reads back as an int: ask the field, not the value.
            value = float(args[1]) if type(old) is int and config.Config.__annotations__[args[0]] == "float" else type(old)(args[1])
        config.write(args[0], value)
    except (KeyError, ValueError, TypeError) as ex:
        print(tr("bad value for {name} ({kind}): {error}", name=args[0], kind=type(old).__name__, error=ex), file=sys.stderr)
        return 2
    send({"cmd": "reload"})
    return 0


def fetch(args: list[str]) -> int:
    from . import config
    from . import fetch as f

    if len(args) == 1 and args[0] in ("voice", "whisper"):
        print("\n".join(f.VOICES if args[0] == "voice" else config.MODEL_REPOS))
        return 0
    if len(args) != 2 or args[0] not in ("voice", "whisper"):
        print("dyktafon fetch voice|whisper [NAME]", file=sys.stderr)
        return 2
    try:
        print(f.voice(args[1]) if args[0] == "voice" else f.whisper(config.load()[0], args[1]))
    except (OSError, ValueError) as ex:
        print(tr("not downloaded: {error}", error=ex), file=sys.stderr)
        return 1
    return 0


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else "status"
    if cmd == "help" or {"-h", "--help"} & set(argv[:2]):  # `ask --help` is not a command to pass on
        print(__doc__.strip())
        return 0
    if cmd == "daemon":
        if send({"cmd": "status"}, timeout=0.5) is not None:
            print(tr("dyktafon is already running"), file=sys.stderr)
            return 1
        from .daemon import run

        return run()

    if cmd == "settings":
        from .settings import run as settings

        return settings(argv[1:])
    if cmd == "doctor":
        from .doctor import main as doctor

        return doctor("--json" in argv)
    if cmd in ("set", "get"):
        return setting(cmd, argv[1:])
    if cmd == "fetch":
        return fetch(argv[1:])
    if cmd == "mouse":
        from . import config, mouse

        config.load()
        return mouse.main(argv[1:])

    if cmd == "transcribe":
        if len(argv) < 2:
            print("dyktafon transcribe FILE.wav", file=sys.stderr)
            return 2
        reply = send({"cmd": "transcribe", "path": str(Path(argv[1]).resolve()),
                      "assistant": "--assistant" in argv}, timeout=180)
        if reply is None:
            print(tr("dyktafon is not running (systemctl --user start dyktafon)"), file=sys.stderr)
            return 1
        if reply.get("error"):
            print(tr("error: {error}", error=reply["error"]), file=sys.stderr)
            return 1
        if "--json" in argv:
            print(json.dumps(reply, ensure_ascii=False, indent=2))
        else:
            print(reply.get("text", ""))
            print(f"({reply.get('backend')}, {reply.get('wait_ms')} ms"
                  + (", " + tr("dropped: {text}", text=reply["dropped"]) if reply.get("dropped") else "") + ")", file=sys.stderr)
        return 0

    t = time.time()
    msg: dict = {"cmd": cmd, "t": t}
    if cmd == "load":
        msg["where"] = argv[1] if len(argv) > 1 else "gpu"
    if cmd == "ask":
        rest = argv[1:]
        msg["continue"] = bool(rest) and rest[0] in ("-c", "--continue")
        rest = rest[1:] if msg["continue"] else rest
        msg["text"] = " ".join(rest) if rest else sys.stdin.read()
    reply = send(msg)
    if reply is None and cmd in ("press", "toggle"):
        # WHY: the first press after login can come before the service is up: start it and retry.
        subprocess.run(["systemctl", "--user", "start", "dyktafon.service"], check=False)
        for _ in range(50):
            time.sleep(0.1)
            reply = send(msg)
            if reply is not None:
                break
    if reply is None:
        if cmd in ("release", "cancel", "stop"):
            return 0
        print(tr("dyktafon is not running (systemctl --user start dyktafon)"), file=sys.stderr)
        return 1
    if cmd == "status":
        if "--json" in argv:
            print(json.dumps(reply, ensure_ascii=False, indent=2))
        else:
            print(reply.get("headline", ""))
            if reply.get("note"):
                print(reply["note"])
            last = reply.get("last") or {}
            if last.get("text"):
                print(tr("last ({where}, {ms} ms): {text}", where=last.get('backend'), ms=last.get('wait_ms'), text=last['text']))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
