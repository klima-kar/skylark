import argparse
import json
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from skylark.client import Message, send

SERVICE = "skylark.service"
START_ATTEMPTS = 50
START_PAUSE_SECONDS = 0.1
STATUS_PAUSE_SECONDS = 0.5
IDLE_READINGS_TO_BELIEVE = 10
SIGNS_OF_WORK = ("recording", "stage", "pending", "speaking", "assistant_working")

Arguments = argparse.Namespace


class Failure(Exception):
    pass


def main(argv: list[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    try:
        return arguments.run(arguments) or 0
    except Failure as failure:
        print(failure, file=sys.stderr)
        return 1


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="skylark", description="Hold a button, speak, let go.")
    parser.set_defaults(run=_status, json=False)
    commands = parser.add_subparsers(metavar="COMMAND")

    def command(name: str, run: Callable[[Arguments], int | None], summary: str) -> argparse.ArgumentParser:
        subparser = commands.add_parser(name, help=summary, description=summary)
        subparser.set_defaults(run=run, command=name)
        return subparser

    command("press", _start_recording, "start a recording")
    command("release", _tell_if_running, "finish the recording")
    command("toggle", _start_recording, "start or finish a recording")
    command("cancel", _tell_if_running, "drop the recording or stop typing")
    command("stop", _tell_if_running, "stop the assistant")

    ask = command("ask", _ask, "send a command to the voice assistant")
    ask.add_argument("-c", "--continue", dest="same_thread", action="store_true", help="in its last thread")
    ask.add_argument("text", nargs="*", help="the command; read from standard input when missing")

    transcribe = command("transcribe", _transcribe, "transcribe a WAV file")
    transcribe.add_argument("file", type=Path)
    transcribe.add_argument("--assistant", action="store_true", help="as a command for the assistant")
    transcribe.add_argument("--json", action="store_true")

    command("status", _status, "show what the daemon is doing").add_argument("--json", action="store_true")
    command("load", _load, "load the Whisper model").add_argument(
        "device", nargs="?", choices=("gpu", "cpu"), default="gpu"
    )
    command("unload", _tell, "unload the Whisper model")
    command("pause", _tell, "pause or resume")
    command("reload", _tell, "read the settings again")
    command("restart", _restart, "restart the daemon as soon as it neither records nor works")
    command("quit", _tell, "stop the daemon")

    command("settings", _settings, "open the settings window").add_argument("page", nargs="?", default="")
    command("get", _get, "show the settings, or one of them").add_argument("name", nargs="?")
    change = command("set", _set, "change a setting; lists are JSON")
    change.add_argument("name")
    change.add_argument("value")

    command("doctor", _doctor, "check what is missing").add_argument("--json", action="store_true")
    install = command("install", _install, "install what is missing and start the service")
    step = install.add_mutually_exclusive_group()
    step.add_argument("--gpu", action="store_true", help="also Whisper on the graphics card")
    step.add_argument("--system", action="store_true", help="only what needs root: packages, /dev/uinput")
    step.add_argument("--links", action="store_true", help="only the links, after moving the repository")
    command("uninstall", _uninstall, "remove the service and the links")
    fetch = command("fetch", _fetch, "download a voice or a Whisper model")
    fetch.add_argument("kind", choices=("voice", "whisper"))
    fetch.add_argument("name", nargs="?", help="list them when missing")
    mouse = command("mouse", _mouse, "use a Logitech mouse button through Solaar")
    mouse.add_argument("action", nargs="?", choices=("list", "connect", "disconnect"), default="list")
    mouse.add_argument("device", nargs="?")
    mouse.add_argument("button", nargs="?")

    command("daemon", _daemon, "run the daemon")
    command("mcp", _mcp, "run the MCP server with the desktop tools")
    command("hook", _hook, "report an event of the assistant's agent")

    commands.add_parser("overlay-server").set_defaults(run=_overlay_server)
    commands.add_parser("accessibility-server").set_defaults(run=_accessibility_server)
    return parser


def _tell(arguments: Arguments) -> None:
    _request({"cmd": arguments.command})


def _tell_if_running(arguments: Arguments) -> None:
    send({"cmd": arguments.command, "t": time.time()})


def _start_recording(arguments: Arguments) -> None:
    message = {"cmd": arguments.command, "t": time.time()}
    if send(message) is not None:
        return
    subprocess.run(["systemctl", "--user", "start", SERVICE], check=False)
    for _ in range(START_ATTEMPTS):
        time.sleep(START_PAUSE_SECONDS)
        if send(message) is not None:
            return
    raise _not_running()


def _restart(_arguments: Arguments) -> int:
    idle_readings = 0
    while idle_readings < IDLE_READINGS_TO_BELIEVE:
        is_busy = _is_busy(send({"cmd": "status"}) or {})
        idle_readings = 0 if is_busy else idle_readings + 1
        time.sleep(STATUS_PAUSE_SECONDS)
    return subprocess.run(["systemctl", "--user", "restart", SERVICE], check=False).returncode


def _is_busy(status: Message) -> bool:
    return any(status.get(sign) for sign in SIGNS_OF_WORK)


def _load(arguments: Arguments) -> None:
    _request({"cmd": "load", "where": arguments.device})


def _ask(arguments: Arguments) -> None:
    text = " ".join(arguments.text) or sys.stdin.read()
    _request({"cmd": "ask", "text": text, "continue": arguments.same_thread})


def _transcribe(arguments: Arguments) -> None:
    message = {"cmd": "transcribe", "path": str(arguments.file.resolve()), "assistant": arguments.assistant}
    reply = _request(message, timeout=180)
    if reply.get("error"):
        raise Failure(_tr("error: {error}", error=reply["error"]))
    if arguments.json:
        _print_json(reply)
        return
    print(reply.get("text", ""))
    details = [reply.get("backend"), f"{reply.get('wait_ms')} ms"]
    if reply.get("dropped"):
        details.append(_tr("dropped: {text}", text=reply["dropped"]))
    print(f"({', '.join(map(str, details))})", file=sys.stderr)


def _status(arguments: Arguments) -> None:
    reply = _request({"cmd": "status"})
    if arguments.json:
        _print_json(reply)
        return
    print(reply["headline"])
    if reply.get("note"):
        print(reply["note"])
    last = reply.get("last") or {}
    if last.get("text"):
        where, duration, text = last.get("backend"), last.get("wait_ms"), last["text"]
        print(_tr("last ({where}, {ms} ms): {text}", where=where, ms=duration, text=text))


def _settings(arguments: Arguments) -> int:
    from skylark.settings import window

    return window.run(arguments.page)


def _get(arguments: Arguments) -> None:
    from skylark import config

    settings, _ = config.load()
    if not arguments.name:
        for name in config.setting_names():
            print(f"{name} = {config.toml_value(getattr(settings, name))}")
        return
    value = _setting(settings, arguments.name)
    print(value if isinstance(value, str) else config.toml_value(value))


def _set(arguments: Arguments) -> None:
    from skylark import config

    settings, _ = config.load()
    old = _setting(settings, arguments.name)
    kind = config.Config.__annotations__[arguments.name]
    try:
        config.write(arguments.name, _parse_setting(arguments.value, kind))
    except (KeyError, ValueError, TypeError) as error:
        name, expected = arguments.name, type(old).__name__
        raise Failure(
            _tr("bad value for {name} ({kind}): {error}", name=name, kind=expected, error=error)
        ) from error
    send({"cmd": "reload"})


def _setting(settings: Any, name: str) -> Any:
    from skylark import config

    if name not in config.setting_names():
        raise Failure(_tr("keys: {names}", names=", ".join(config.setting_names())))
    return getattr(settings, name)


def _parse_setting(text: str, kind: Any) -> Any:
    if kind is bool:
        return {"true": True, "false": False}[text.lower()]
    if kind in (str, int, float):
        return kind(text)
    value = json.loads(text)
    return (
        {str(name): str(item) for name, item in value.items()}
        if isinstance(value, dict)
        else [str(item) for item in value]
    )


def _doctor(arguments: Arguments) -> int:
    from skylark.setup import doctor

    return doctor.report(as_json=arguments.json)


def _install(arguments: Arguments) -> int:
    from skylark import config
    from skylark.setup import installer, links, system

    config.load()
    try:
        if arguments.system:
            system.prepare()
        elif arguments.links:
            links.create()
        else:
            return installer.install(with_gpu=arguments.gpu)
    except (installer.MissingTool, subprocess.CalledProcessError) as error:
        raise Failure(error) from error
    return 0


def _uninstall(_arguments: Arguments) -> None:
    from skylark.setup import installer

    installer.uninstall()


def _fetch(arguments: Arguments) -> None:
    from skylark import config
    from skylark.setup import downloads
    from skylark.speech.models import MODELS
    from skylark.voice.voices import VOICES

    if not arguments.name:
        print("\n".join(VOICES if arguments.kind == "voice" else MODELS))
        return
    settings, _ = config.load()
    try:
        if arguments.kind == "voice":
            print(downloads.voice(arguments.name))
        else:
            print(downloads.whisper(settings, arguments.name))
    except (OSError, ValueError) as error:
        raise Failure(_tr("not downloaded: {error}", error=error)) from error


def _mouse(arguments: Arguments) -> None:
    from skylark.input import solaar

    try:
        if arguments.action == "disconnect":
            solaar.disconnect()
            return
        if not solaar.installed():
            raise Failure(
                _tr(
                    "Solaar is not installed. It is needed only for a Logitech mouse; "
                    "a side button of any other can press a shortcut: System Settings → Mouse."
                )
            )
        if arguments.action == "connect":
            solaar.connect(arguments.device, arguments.button)
            return
        connected = solaar.button()
        for device, button in solaar.buttons():
            print(f"{'*' if button == connected else ' '} skylark mouse connect '{device}' '{button}'")
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise Failure(_tr("error: {error}", error=error)) from error


def _daemon(_arguments: Arguments) -> int:
    if send({"cmd": "status"}, timeout=0.5) is not None:
        raise Failure(_tr("skylark is already running"))
    from skylark.daemon import service

    return service.run()


def _mcp(_arguments: Arguments) -> None:
    from skylark.assistant import mcp

    mcp.serve()


def _hook(_arguments: Arguments) -> None:
    from skylark import express

    express.report_event()


def _overlay_server(_arguments: Arguments) -> int:
    from skylark.desktop.overlay import server

    return server.run()


def _accessibility_server(_arguments: Arguments) -> None:
    from skylark.desktop import accessibility_server

    accessibility_server.serve()


def _request(message: Message, timeout: float = 2.0) -> Message:
    reply = send(message, timeout)
    if reply is None:
        raise _not_running()
    return reply


def _not_running() -> Failure:
    return Failure(_tr("skylark is not running (systemctl --user start skylark)"))


def _tr(text: str, /, **values: Any) -> str:
    from skylark import config, i18n

    config.load()
    return i18n.tr(text, **values)


def _print_json(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))
