import sys

_BOLD, _YELLOW, _RESET = "\033[1m", "\033[33m", "\033[0m"


def heading(text: str) -> None:
    print(f"{_BOLD}== {text}{_RESET}", flush=True)


def detail(text: object) -> None:
    print(f"   {text}", flush=True)


def warn(text: object) -> None:
    print(f"{_YELLOW}!! {text}{_RESET}", file=sys.stderr, flush=True)
