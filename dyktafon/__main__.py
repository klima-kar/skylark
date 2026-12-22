"""dyktafon: hold a button, speak, let go - the text is typed at the cursor.

  dyktafon daemon            run the tray daemon (systemd: dyktafon.service)
  dyktafon press | release   start / finish a recording (Solaar rules call these)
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


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else "status"
    if cmd in ("-h", "--help", "help"):
        print(__doc__.strip())
        return 0
    if cmd == "daemon":
        if send({"cmd": "status"}, timeout=0.5) is not None:
            print("dyktafon już działa", file=sys.stderr)
            return 1
        from .daemon import run

        return run()

    if cmd == "transcribe":
        if len(argv) < 2:
            print("dyktafon transcribe PLIK.wav", file=sys.stderr)
            return 2
        reply = send({"cmd": "transcribe", "path": str(Path(argv[1]).resolve()),
                      "assistant": "--assistant" in argv}, timeout=180)
        if reply is None:
            print("dyktafon nie działa (systemctl --user start dyktafon)", file=sys.stderr)
            return 1
        if reply.get("error"):
            print("błąd:", reply["error"], file=sys.stderr)
            return 1
        if "--json" in argv:
            print(json.dumps(reply, ensure_ascii=False, indent=2))
        else:
            print(reply.get("text", ""))
            print(f"({reply.get('backend')}, {reply.get('wait_ms')} ms"
                  + (f", odrzucone: {reply['dropped']}" if reply.get("dropped") else "") + ")", file=sys.stderr)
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
        print("dyktafon nie działa (systemctl --user start dyktafon)", file=sys.stderr)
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
                print(f"ostatnio ({last.get('backend')}, {last.get('wait_ms')} ms): {last['text']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
