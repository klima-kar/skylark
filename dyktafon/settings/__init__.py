"""The settings window: a process of its own, so that it can neither slow down nor crash dictation.

It writes config.toml and tells the daemon to take the change over (``reload``); what the daemon is
doing comes from its ``status``. The look is in qml/.
"""

from __future__ import annotations

import sys


def run(argv: list[str]) -> int:
    from .window import main

    return main(argv[0] if argv else "")


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
