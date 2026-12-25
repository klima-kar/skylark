import subprocess
import unittest
from unittest import mock

from skylark import cli

IDLE = {"recording": False, "stage": "", "pending": 0, "speaking": False, "assistant_working": False}


class Restart(unittest.TestCase):
    def restart(self, *statuses: dict | None) -> list[str]:
        events: list[str] = []
        run = mock.Mock(
            side_effect=lambda command, **_options: (
                events.append(" ".join(command)) or subprocess.CompletedProcess(command, 0)
            )
        )
        with (
            mock.patch.object(cli, "send", side_effect=statuses),
            mock.patch.object(cli.time, "sleep", lambda _seconds: events.append("waits")),
            mock.patch.object(cli.subprocess, "run", run),
        ):
            self.assertEqual(cli.main(["restart"]), 0)
        return events

    def test_waits_for_whatever_is_going_on(self) -> None:
        going_on = {"recording": True, "stage": "typing", "pending": 1, "speaking": True}
        for sign, value in {**going_on, "assistant_working": True}.items():
            with self.subTest(sign):
                events = self.restart(IDLE | {sign: value}, IDLE)
                self.assertEqual(events, ["waits", "systemctl --user restart skylark.service"])

    def test_starts_a_daemon_that_does_not_answer(self) -> None:
        self.assertEqual(self.restart(None), ["systemctl --user restart skylark.service"])


if __name__ == "__main__":
    unittest.main()
