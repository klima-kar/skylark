"""Claude Code hook of the assistant's project: tells the dyktafon daemon what a turn is doing and
prints its answer (turns.py). Standard library only; silent and harmless when the daemon is down.
"""

import json
import os
import socket
import sys


def main() -> None:
    data = json.load(sys.stdin)
    msg = {"cmd": "hook", "event": data.get("hook_event_name"), "session": data.get("session_id"),
           "prompt": data.get("prompt"), "tool": data.get("tool_name"), "input": data.get("tool_input")}
    runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(1)
    s.connect(os.environ.get("DYKTAFON_SOCKET") or os.path.join(runtime, "dyktafon", "dyktafon.sock"))
    s.settimeout(50)  # the daemon may be asking the user
    s.sendall((json.dumps(msg) + "\n").encode())
    reply = json.loads(s.makefile("r").readline() or "{}").get("reply")
    if reply:
        print(json.dumps(reply, ensure_ascii=False))


try:
    main()
except Exception:  # noqa: BLE001 - a hook must never stand in the way
    pass
