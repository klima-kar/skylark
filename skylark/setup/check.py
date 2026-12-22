import subprocess
from dataclasses import dataclass


@dataclass(frozen=True)
class Check:
    group: str
    title: str
    state: str
    detail: str = ""
    fix: str = ""


def judge(
    group: str,
    title: str,
    passed: bool,
    detail: str = "",
    problem: str = "",
    fix: str = "",
    otherwise: str = "fail",
) -> Check:
    return Check(group, title, "ok", detail) if passed else Check(group, title, otherwise, problem, fix)


def output_of(*command: str, timeout: float = 10) -> str | None:
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.strip() if result.returncode == 0 else None
