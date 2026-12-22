from dataclasses import dataclass


@dataclass(frozen=True)
class Done:
    show: str
    say: str = ""
    ok: bool = True
    note: str = ""
