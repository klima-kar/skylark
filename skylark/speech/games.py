from pathlib import Path

_PROCESSES = Path("/proc")
_STEAM_LAUNCHER = "reaper"
_STEAM_LAUNCH_ARGUMENT = b"SteamLaunch"


def steam_runs_a_game() -> bool:
    return any(_is_steam_launcher(process) for process in _PROCESSES.glob("[0-9]*"))


def _is_steam_launcher(process: Path) -> bool:
    try:
        if (process / "comm").read_text(errors="replace").strip() != _STEAM_LAUNCHER:
            return False
        return _STEAM_LAUNCH_ARGUMENT in (process / "cmdline").read_bytes().split(b"\0")
    except OSError:
        return False
