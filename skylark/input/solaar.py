"""A button of a Logitech mouse as the dictation button, through Solaar. Optional: only for those who have
Solaar and ask for it. Any other mouse does it with KDE alone (System Settings → Mouse: a side button that
presses one of the shortcuts).

Unlike a shortcut, this button also works with Ctrl or Shift held (keys.py).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from skylark.i18n import tr

RULES = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "solaar/rules.yaml"
_OURS = re.compile(r"skylark\W+(?:press|release)\b")
_RULE = """# skylark: hold this button to speak
- Key: [{key}, {state}]
- Execute: [sh, -c, 'exec "$HOME/.local/bin/skylark" {command}']"""


def installed() -> bool:
    return shutil.which("solaar") is not None


def running() -> bool:
    return subprocess.run(["pgrep", "-f", "bin/solaar"], capture_output=True).returncode == 0


def _rules() -> list[str]:
    """The file's rules, one YAML document each."""
    try:
        text = RULES.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    parts = re.split(r"(?m)^(?:---|\.\.\.)[ \t]*$", re.sub(r"\A%YAML.*\n", "", text))
    return [p.strip("\n") for p in parts if p.strip()]


def button() -> str:
    """The button that dictates now, "" = none."""
    for rule in _rules():
        if _OURS.search(rule):
            found = re.search(r"Key:\s*(?:\[\s*([^,\]]+)|\n?\s*-\s*(.+))", rule)
            return (found[1] or found[2]).strip(" '\"") if found else "?"
    return ""


def _solaar(*args: str, timeout: float = 60) -> str:
    # WHY the C locale: Solaar prints and takes the names of buttons and values in the user's language.
    r = subprocess.run(["solaar", *args], capture_output=True, text=True, timeout=timeout, env={**os.environ, "LC_ALL": "C", "LANGUAGE": "C"})
    if r.returncode:
        raise OSError((r.stderr.strip() or r.stdout.strip() or "solaar").splitlines()[-1])
    return r.stdout


def buttons() -> list[tuple[str, str]]:
    """(mouse, button) for every button Solaar can hand over. Slow: Solaar asks each device (seconds)."""
    out, device, kind, name = [], "", "", ""
    for line in _solaar("show").splitlines():
        if m := re.match(r"\s+Codename\s+: (.+)", line):
            device, kind = m[1].strip(), ""
        elif m := re.match(r"\s+Kind\s+: (\w+)", line):
            kind = m[1]
        elif m := re.match(r"\s+\d+: (.+?)\s*, default: ", line):
            name = m[1]
        elif name:  # the line after a button's name says what it can do
            can = set(re.split(r"[,\s]+", line.strip()))
            if "divertable" in can and "virtual" not in can and kind in ("mouse", "trackball"):
                out.append((device, name))
            name = ""
    return out


def _write(rules: list[str]) -> None:
    RULES.parent.mkdir(parents=True, exist_ok=True)
    if RULES.exists():
        shutil.copy2(RULES, RULES.with_name("rules.yaml.bak"))
    RULES.write_text("%YAML 1.3\n" + "".join(f"---\n{r}\n...\n" for r in rules), encoding="utf-8")


def _restart() -> None:
    """Solaar reads its rules only when it starts."""
    subprocess.run(["systemctl", "--user", "try-restart", "app-solaar@autostart.service"], capture_output=True)


def connect(device: str, key: str) -> None:
    """Hand the button over to dictation; the user's own rules stay. The button stops doing what it did."""
    if not re.fullmatch(r"[\w .+/-]+", key):
        raise ValueError(key)
    _solaar("config", device, "divert-keys", key, "Diverted")
    _write([*(r for r in _rules() if not _OURS.search(r)),
            _RULE.format(key=key, state="pressed", command="press"), _RULE.format(key=key, state="released", command="release")])
    _restart()


def disconnect() -> None:
    """Take our rules out and give the button back what it did, on every mouse that has it."""
    key = button()
    if not key:
        return
    _write([r for r in _rules() if not _OURS.search(r)])
    if installed():
        for device in {d for d, k in buttons() if k == key}:
            _solaar("config", device, "divert-keys", key, "Regular")
        _restart()


def main(args: list[str]) -> int:
    """skylark mouse [connect MOUSE BUTTON | disconnect]"""
    try:
        if args[:1] == ["disconnect"]:
            disconnect()
            return 0
        if not installed():
            print(tr("Solaar is not installed. It is needed only for a Logitech mouse; a side button of any other can press a shortcut: "
                     "System Settings → Mouse."), file=sys.stderr)
            return 1
        if args[:1] == ["connect"] and len(args) == 3:
            connect(*args[1:])
        elif args:
            print("skylark mouse [connect MOUSE BUTTON | disconnect]", file=sys.stderr)
            return 2
        else:
            now = button()
            for device, key in buttons():
                print(f"{'*' if key == now else ' '} skylark mouse connect '{device}' '{key}'")
    except (OSError, ValueError, subprocess.SubprocessError) as ex:
        print(tr("error: {error}", error=ex), file=sys.stderr)
        return 1
    return 0
