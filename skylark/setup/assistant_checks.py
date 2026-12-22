import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from skylark import paths
from skylark.assistant import t3
from skylark.config import Config
from skylark.i18n import tr
from skylark.setup.check import Check, judge, output_of

_CLAUDE_CODE_SETTINGS = Path.home() / ".claude.json"


def assistant(config: Config) -> Iterator[Check]:
    if not config.assistant_enabled:
        return
    command = t3.cli(config)
    if command is None:
        yield Check(
            "assistant",
            "T3 Code",
            "warn",
            tr("No t3 command: dictation works, the assistant does not."),
            tr("Install T3 Code (https://t3.codes), sign a provider in and run skylark install"),
        )
        return
    yield _project(command, Path(config.assistant_project).expanduser())
    providers = t3.providers()
    if not providers:
        problem = tr("T3 Code's list cannot be read; the names entered go out unchecked.")
        yield Check("assistant", tr("Provider and model"), "warn", problem)
        yield from _tools(config.assistant_provider, config.assistant_provider in t3.HOOKED)
        return
    provider = next((known for known in providers if known["id"] == config.assistant_provider), None)
    if provider is None or not provider["ready"]:
        yield _provider_not_ready(config.assistant_provider, providers)
        return
    yield _model(config.assistant_model, provider)
    yield from _tools(provider["label"], provider["hooks"])


def _project(command: str, project: Path) -> Check:
    if not (project / "CLAUDE.md").exists():
        return Check(
            "assistant",
            tr("The assistant's project"),
            "fail",
            tr("{folder} is not the assistant/ folder of this repo.", folder=project),
            f"skylark set assistant_project {paths.ASSISTANT_PROJECT}",
        )
    threads = output_of(command, "thread", "list", "--json", "--project", str(project), timeout=20)
    add_project = f"{command} project add --title '{tr('Voice assistant')}' {project}"
    return judge(
        "assistant",
        tr("The assistant's project in T3 Code"),
        threads is not None,
        detail=str(project),
        problem=tr("T3 Code is not running or does not know the project."),
        fix=tr("Start T3 Code, then: {command}", command=add_project),
        otherwise="warn",
    )


def _provider_not_ready(wanted: str, providers: list[t3.Provider]) -> Check:
    ready = ", ".join(provider["id"] for provider in providers if provider["ready"])
    return Check(
        "assistant",
        tr("Provider"),
        "fail",
        tr(
            "{provider} is switched off or not signed in in T3 Code. Ready: {names}.",
            provider=wanted,
            names=ready or tr("none"),
        ),
        tr("skylark settings → Assistant, or sign it in in T3 Code (Settings → Providers)"),
    )


def _model(wanted: str, provider: t3.Provider) -> Check:
    model = next((known["label"] for known in provider["models"] if known["id"] == wanted), None)
    missing = tr("{model}: there is no such model", model=wanted)
    return judge(
        "assistant",
        tr("Provider and model"),
        model is not None,
        detail=f"{provider['label']}, {model}",
        problem=f"{provider['label']}, {missing}",
        fix=tr("skylark settings → Assistant"),
    )


def _tools(provider: str, has_hooks: bool) -> Iterator[Check]:
    title = tr("The assistant's tools (MCP)")
    given_by_t3 = _starts_skylark(t3.home() / "userdata/settings.json")
    if has_hooks:
        yield judge(
            "assistant",
            title,
            given_by_t3 or _starts_skylark(_CLAUDE_CODE_SETTINGS),
            problem=tr("Without them the assistant cannot speak or see the screen."),
            fix="skylark install",
        )
        return
    yield judge(
        "assistant",
        title,
        given_by_t3,
        problem=tr("{provider} takes them from T3 Code, and they are not there.", provider=provider),
        fix=tr("INSTALL.md, step 3 (a provider other than Claude)"),
        otherwise="warn",
    )
    yield Check(
        "assistant",
        tr("Stopping halfway"),
        "warn",
        tr(
            "{provider} has no Claude Code hooks: “stop” and corrections arrive only with its next desktop "
            "tool, and shell commands do not ask first.",
            provider=provider,
        ),
    )


def _starts_skylark(settings_file: Path) -> bool:
    try:
        return _names_skylark_server(json.loads(settings_file.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return False


def _names_skylark_server(settings: Any) -> bool:
    match settings:
        case {"command": command, "args": [*options, "mcp"]} if "skylark" in f"{command} {options}":
            return True
        case dict():
            return any(_names_skylark_server(value) for value in settings.values())
        case list():
            return any(_names_skylark_server(item) for item in settings)
    return False
