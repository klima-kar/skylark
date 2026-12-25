import subprocess
import unittest
from unittest import mock

from skylark import cli

QUIET = cli.IDLE_READINGS_TO_BELIEVE
RESTART = "systemctl --user restart skylark.service"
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
                busy = [IDLE | {sign: value}]
                events = self.restart(*busy, *[IDLE] * QUIET)
                self.assertEqual(events, ["waits"] * (len(busy) + QUIET) + [RESTART])

    def test_starts_a_daemon_that_does_not_answer(self) -> None:
        self.assertEqual(self.restart(*[None] * QUIET), ["waits"] * QUIET + [RESTART])

    def test_a_moment_between_two_kinds_of_work_is_not_the_end(self) -> None:
        recording, typing = IDLE | {"recording": True}, IDLE | {"stage": "typing"}
        going_on = [recording, IDLE, IDLE, typing]
        self.assertEqual(self.restart(*going_on, *[IDLE] * QUIET), ["waits"] * (4 + QUIET) + [RESTART])


if __name__ == "__main__":
    unittest.main()
