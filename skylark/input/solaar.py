import os
import re
import shutil
import subprocess
from pathlib import Path

RULES = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "solaar/rules.yaml"
_HEADER = "%YAML 1.3\n"
_RULE = """# skylark: hold this button to speak
- Key: [{key}, {state}]
- Execute: [sh, -c, 'exec "$HOME/.local/bin/skylark" {command}']"""
_COMMANDS = {"pressed": "press", "released": "release"}
_AUTOSTARTED_SERVICE = "app-solaar@autostart.service"
_MICE = ("mouse", "trackball")
_ENGLISH_NAMES = {"LC_ALL": "C", "LANGUAGE": "C"}

_OURS = re.compile(r"skylark\W+(?:press|release)\b")
_DOCUMENT_BORDER = re.compile(r"(?m)^(?:---|\.\.\.)[ \t]*$")
_KEY_OF_A_RULE = re.compile(r"Key:\s*(?:\[\s*([^,\]]+)|\n?\s*-\s*(.+))")
_NAME_SAFE_IN_YAML = re.compile(r"[\w .+/-]+")
_CODENAME = re.compile(r"\s+Codename\s+: (.+)")
_KIND = re.compile(r"\s+Kind\s+: (\w+)")
_BUTTON = re.compile(r"\s+\d+: (.+?)\s*, default: ")


def installed() -> bool:
    return shutil.which("solaar") is not None


def running() -> bool:
    return subprocess.run(["pgrep", "-f", "bin/solaar"], capture_output=True).returncode == 0


def button() -> str:
    ours = next((rule for rule in _rules() if _OURS.search(rule)), None)
    if ours is None:
        return ""
    key = _KEY_OF_A_RULE.search(ours)
    return (key[1] or key[2]).strip(" '\"") if key else "?"


def buttons() -> list[tuple[str, str]]:
    found = []
    device = kind = name = ""
    for line in _solaar("show").splitlines():
        if codename := _CODENAME.match(line):
            device, kind = codename[1].strip(), ""
        elif device_kind := _KIND.match(line):
            kind = device_kind[1]
        elif listed := _BUTTON.match(line):
            name = listed[1]
        elif name:
            if kind in _MICE and _can_be_handed_over(abilities=line):
                found.append((device, name))
            name = ""
    return found


def connect(device: str, key: str) -> None:
    if not _NAME_SAFE_IN_YAML.fullmatch(key):
        raise ValueError(key)
    _solaar("config", device, "divert-keys", key, "Diverted")
    ours = [_RULE.format(key=key, state=state, command=command) for state, command in _COMMANDS.items()]
    _write([*_rules_of_the_user(), *ours])
    _restart_to_read_the_rules()


def disconnect() -> None:
    key = button()
    if not key:
        return
    _write(_rules_of_the_user())
    if not installed():
        return
    for device in {device for device, name in buttons() if name == key}:
        _solaar("config", device, "divert-keys", key, "Regular")
    _restart_to_read_the_rules()


def _can_be_handed_over(abilities: str) -> bool:
    named = set(re.split(r"[,\s]+", abilities.strip()))
    return "divertable" in named and "virtual" not in named


def _rules_of_the_user() -> list[str]:
    return [rule for rule in _rules() if not _OURS.search(rule)]


def _rules() -> list[str]:
    try:
        text = RULES.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    documents = _DOCUMENT_BORDER.split(re.sub(r"\A%YAML.*\n", "", text))
    return [document.strip("\n") for document in documents if document.strip()]


def _write(rules: list[str]) -> None:
    RULES.parent.mkdir(parents=True, exist_ok=True)
    if RULES.exists():
        shutil.copy2(RULES, RULES.with_name(f"{RULES.name}.bak"))
    RULES.write_text(_HEADER + "".join(f"---\n{rule}\n...\n" for rule in rules), encoding="utf-8")


def _solaar(*arguments: str) -> str:
    environment = {**os.environ, **_ENGLISH_NAMES}
    done = subprocess.run(["solaar", *arguments], capture_output=True, text=True, timeout=60, env=environment)
    if done.returncode:
        raise OSError((done.stderr.strip() or done.stdout.strip() or "solaar").splitlines()[-1])
    return done.stdout


def _restart_to_read_the_rules() -> None:
    subprocess.run(["systemctl", "--user", "try-restart", _AUTOSTARTED_SERVICE], capture_output=True)
