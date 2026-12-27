import os
import sys
import unittest
from dataclasses import replace
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent.parent))

import numpy as np
from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QColor, QIcon, QPalette
from PyQt6.QtWidgets import QSystemTrayIcon

from skylark import config, i18n, icons, languages, paths
from skylark.assistant import t3
from skylark.daemon import threads, transcription
from skylark.daemon.overview import Overview
from skylark.daemon.service import survive_errors_in_qt_slots
from skylark.daemon.session import Mode
from skylark.daemon.transcription import Stage
from skylark.speech.backend import WorkerError
from skylark.speech.recorder import RATE
from tests.running_daemon import APPLICATION, READY, FakeBackend, FakeSpeaker, RunningDaemon, wait_until
from tests.temporary import InTemporaryFolder


class Dictating(RunningDaemon):
    def test_what_was_said_is_typed_and_remembered(self):
        self.speak("Hello there.")
        self.assertSoon(self.history)
        self.assertEqual(self.typer.typed, ["Hello there. "])
        entry = self.history()[0]
        self.assertEqual((entry["text"], entry["backend"], entry["seconds"]), ("Hello there.", "gpu", 2.0))
        self.assertIsNone(entry["assistant"])
        self.assertEqual(self.sounds.played, ["start", "stop"])
        self.assertTrue((paths.CLIPS_DIR / entry["clip"]).exists())
        self.assertEqual(list(transcription.IO_DIR.iterdir()), [])

    def test_a_too_short_recording_is_dropped(self):
        self.microphone.seconds = 0.1
        self.speak("Noise.")
        self.assertSoon(lambda: "cancel" in self.sounds.played)
        self.assertEqual((self.typer.typed, self.backend.for_assistant, self.history()), ([], [], []))

    def test_noise_leaves_no_entry(self):
        self.speak("")
        self.assertSoon(lambda: "cancel" in self.sounds.played)
        self.assertEqual((self.typer.typed, self.history()), ([], []))
        self.assertEqual(self.ask(cmd="status")["last"]["text"], "")

    def test_phrases_are_typed_while_the_user_still_speaks(self):
        self.backend.hears = "First."
        self.ask(cmd="press")
        self.assertSoon(lambda: self.microphone.on_phrase)
        self.assertTrue(self.microphone.on_phrase(np.zeros(RATE, dtype=np.float32), None))
        self.assertSoon(lambda: self.typer.typed == ["First. "])
        self.speak("Second.")
        self.assertSoon(self.history)
        self.assertEqual(self.history()[0]["text"], "First. Second.")

    def test_a_cpu_that_still_loads_gets_the_whole_recording_at_once(self):
        self.backend.shown = replace(READY, gpu="off", cpu="loading", active=None)
        self.ask(cmd="press")
        self.assertSoon(lambda: self.microphone.on_phrase)
        self.assertFalse(self.microphone.on_phrase(np.zeros(RATE, dtype=np.float32), None))

    def test_a_draft_written_in_the_last_pause_is_typed_without_another_pass(self):
        self.backend.hears = "Drafted."
        self.ask(cmd="press")
        self.assertSoon(lambda: self.microphone.on_lull)
        draft = self.microphone.on_lull(np.zeros(RATE, dtype=np.float32))
        self.assertSoon(lambda: draft.reply)
        self.microphone.recording.draft = draft
        self.backend.hears = "Heard again."
        self.ask(cmd="release")
        self.assertSoon(self.history)
        self.assertEqual((self.typer.typed, len(self.backend.for_assistant)), (["Drafted. "], 1))

    def test_a_draft_written_for_dictation_does_not_serve_a_command(self):
        self.ask(cmd="press")
        self.assertSoon(lambda: self.microphone.on_lull)
        self.microphone.recording.draft = self.microphone.on_lull(np.zeros(RATE, dtype=np.float32))
        self.assertSoon(lambda: self.microphone.recording.draft.reply)
        self.modifiers.keys = {"ctrl"}
        self.backend.hears = "what time is it"
        self.ask(cmd="release")
        self.assertSoon(self.history)
        self.assertEqual((self.backend.for_assistant, self.threads.expected), ([False, True], ["new"]))

    def test_a_press_that_arrives_after_its_own_release_is_ignored(self):
        self.ask(cmd="release", t=200)
        self.ask(cmd="press", t=100)
        self.assertFalse(self.ask(cmd="status")["recording"])

    def test_the_shortcut_held_and_let_go(self):
        self.backend.hears = "By keys."
        self.shortcuts.pressed.emit("dictate")
        self.assertTrue(self.ask(cmd="status")["recording"])
        self.shortcuts.released.emit("dictate")
        self.assertSoon(self.history)
        self.assertEqual(self.typer.typed, ["By keys. "])

    def test_with_a_held_shortcut_phrases_are_recognized_at_once_and_typed_at_the_end(self):
        self.hold_the_shortcut_and_say("First.", "Second.")
        self.assertEqual(self.typer.typed, [])
        self.backend.hears = "Third."
        self.shortcuts.released.emit("dictate")
        self.assertSoon(self.history)
        self.assertEqual(self.typer.typed, ["First. Second. Third. "])
        self.assertEqual(
            (self.history()[0]["text"], self.history()[0]["phrases"]), ("First. Second. Third.", 3)
        )

    def test_with_a_held_shortcut_silence_at_the_end_loses_nothing(self):
        self.hold_the_shortcut_and_say("First.")
        self.backend.hears = ""
        self.shortcuts.released.emit("dictate")
        self.assertSoon(self.history)
        self.assertEqual((self.typer.typed, "error" in self.sounds.played), (["First. "], False))

    def test_with_a_held_shortcut_a_part_neither_answers_nor_is_typed(self):
        self.desk.confirm_pending = True
        self.hold_the_shortcut_and_say("Yes,")
        self.backend.crash = WorkerError("the engine has stopped")
        with self.assertLogs("skylark", "ERROR"):
            self.shortcuts.released.emit("dictate")
            self.assertSoon(lambda: "error" in self.sounds.played)
        self.assertEqual((self.desk.answers, self.typer.typed), ([], []))
        self.assertEqual(self.history()[0]["text"], "Yes,")

    def test_a_dictation_that_turns_into_a_command_is_not_typed(self):
        self.modifiers.keys, self.modifiers.liftable = {"alt"}, False
        self.backend.hears = "Open the mail."
        self.ask(cmd="press")
        self.assertSoon(lambda: self.microphone.on_phrase)
        self.assertTrue(self.microphone.on_phrase(np.zeros(RATE, dtype=np.float32), None))
        self.assertSoon(lambda: not self.ask(cmd="status")["pending"])
        self.modifiers.keys = {"ctrl"}
        self.ask(cmd="release")
        self.modifiers.keys = set()
        self.assertSoon(lambda: self.threads.started)
        self.assertEqual(self.typer.typed, [])

    def test_with_a_held_shortcut_a_failure_to_type_is_heard(self):
        self.hold_the_shortcut_and_say("First.")
        self.replace(self.typer, "type", mock.Mock(side_effect=OSError("no keyboard")))
        with self.assertLogs("skylark", "ERROR"):
            self.shortcuts.released.emit("dictate")
            self.assertSoon(lambda: "error" in self.sounds.played)
        self.assertSoon(self.history)
        self.assertEqual(self.history()[0]["text"], "First. First.")

    def test_with_a_held_shortcut_the_whole_dictation_answers_a_question(self):
        self.desk.confirm_pending = True
        self.hold_the_shortcut_and_say("Yes,")
        self.assertEqual(self.desk.answers, [])
        self.backend.hears = "do it."
        self.shortcuts.released.emit("dictate")
        self.assertSoon(self.history)
        self.assertEqual((self.desk.answers, self.typer.typed), (["Yes, do it."], []))

    def test_a_cancelled_shortcut_types_no_phrase(self):
        self.hold_the_shortcut_and_say("First.")
        self.ask(cmd="cancel")
        self.speak("Later.")
        self.assertSoon(self.history)
        self.assertEqual(self.typer.typed, ["Later. "])

    def hold_the_shortcut_and_say(self, *phrases: str) -> None:
        self.shortcuts.pressed.emit("dictate")
        for phrase in phrases:
            self.backend.hears = phrase
            self.assertTrue(self.microphone.on_phrase(np.zeros(RATE, dtype=np.float32), None))
            self.assertSoon(lambda: not self.ask(cmd="status")["pending"])

    def test_a_cancelled_recording_types_nothing(self):
        self.ask(cmd="press")
        self.ask(cmd="cancel")
        self.assertSoon(lambda: "cancel" in self.sounds.played)
        self.assertFalse(self.ask(cmd="status")["recording"])
        self.assertEqual(self.typer.typed, [])

    def test_paused_it_does_not_record(self):
        self.ask(cmd="pause")
        self.ask(cmd="press")
        status = self.ask(cmd="status")
        self.assertEqual((status["paused"], status["recording"]), (True, False))

    def test_errors_are_heard_and_the_next_dictation_works(self):
        self.backend.crash = RuntimeError("out of memory")
        with self.assertLogs("skylark", "ERROR"):
            self.speak("Lost.")
            self.assertSoon(lambda: "error" in self.sounds.played)
        self.assertEqual(self.ask(cmd="status")["last"]["error"], "RuntimeError: out of memory")
        self.backend.crash = None
        self.speak("Kept.")
        self.assertSoon(self.history)
        self.assertEqual(self.typer.typed, ["Kept. "])

    def test_without_a_microphone_it_says_so(self):
        self.microphone.broken = True
        with self.assertLogs("skylark", "ERROR"):
            self.ask(cmd="press")
            self.assertSoon(lambda: "error" in self.sounds.played)
        self.assertFalse(self.ask(cmd="status")["recording"])

    def test_the_answer_to_a_question_is_not_typed(self):
        self.desk.confirm_pending = True
        self.speak("Yes.")
        self.assertSoon(self.history)
        self.assertEqual((self.desk.answers, self.typer.typed), (["Yes."], []))

    def test_nothing_is_recorded_on_a_locked_screen(self):
        self.desk.is_locked = True
        self.ask(cmd="press")
        self.assertSoon(lambda: "cancel" in self.sounds.played)
        self.assertFalse(self.ask(cmd="status")["recording"])


class TheButtonByDefault(RunningDaemon):
    button_keys = ""

    def test_alone_it_goes_on_in_the_same_thread(self):
        self.speak("Compare these laptops.")
        self.assertSoon(lambda: self.threads.started)
        self.assertSoon(lambda: self.threads.last())
        self.speak("And their batteries.")
        self.assertSoon(lambda: self.threads.continued)
        self.assertEqual((self.threads.expected, self.typer.typed), (["continue", "continue"], []))

    def test_with_shift_it_starts_a_new_thread(self):
        self.modifiers.keys = {"shift"}
        self.speak("Compare these laptops.")
        self.assertSoon(lambda: self.threads.started)
        self.assertEqual(self.threads.expected, ["new"])

    def test_with_ctrl_held_it_types_in_every_pause(self):
        self.modifiers.keys = {"ctrl"}
        self.backend.hears = "Hello."
        self.ask(cmd="press")
        self.assertSoon(lambda: self.microphone.on_phrase)
        for typed in (["Hello. "], ["Hello. ", "Hello. "]):
            self.assertTrue(self.microphone.on_phrase(np.zeros(RATE, dtype=np.float32), None))
            self.assertSoon(lambda typed=typed: self.typer.typed == typed)
        self.assertEqual((self.modifiers.lifted, self.threads.started), (2, []))
        self.ask(cmd="release")
        self.assertSoon(self.history)

    def test_a_ctrl_that_cannot_be_lifted_is_waited_for(self):
        self.modifiers.keys, self.modifiers.liftable = {"ctrl"}, False
        self.backend.hears = "Hello."
        self.ask(cmd="press")
        self.assertSoon(lambda: self.microphone.on_phrase)
        self.assertTrue(self.microphone.on_phrase(np.zeros(RATE, dtype=np.float32), None))
        self.ask(cmd="release")
        self.assertSoon(lambda: len(self.backend.for_assistant) == 2)
        self.assertEqual(self.typer.typed, [])
        self.modifiers.keys = set()
        self.assertSoon(lambda: self.typer.typed == ["Hello. Hello. "])
        self.assertEqual(self.threads.started, [])

    def test_ctrl_pressed_a_moment_after_the_button_still_counts(self):
        self.backend.hears = "Hello."
        self.ask(cmd="press")
        self.assertSoon(lambda: self.ask(cmd="status")["recording"])
        self.modifiers.keys = {"ctrl"}
        self.ask(cmd="release")
        self.modifiers.keys = set()
        self.assertSoon(lambda: self.typer.typed == ["Hello. "])

    def test_without_the_assistant_it_dictates(self):
        self.write_settings("assistant_enabled = false\n")
        self.ask(cmd="reload")
        self.speak("Hello.")
        self.assertSoon(lambda: self.typer.typed == ["Hello. "])


class Commanding(RunningDaemon):
    def test_a_thread_that_is_gone_is_replaced(self):
        self.modifiers.keys = {"ctrl"}
        self.speak("Compare these laptops.")
        self.assertSoon(lambda: self.threads.last())
        self.threads.gone = True
        self.modifiers.keys = {"shift"}
        self.speak("And their batteries.")
        self.assertSoon(lambda: len(self.threads.started) == 2)

    def test_a_locked_screen_takes_no_commands(self):
        self.desk.is_locked = True
        with self.assertLogs("skylark", "INFO"):
            self.ask(cmd="ask", text="What time is it?")
            self.assertSoon(lambda: "cancel" in self.sounds.played)
        self.assertEqual(self.threads.started, [])

    def test_a_new_thread_then_the_same_one(self):
        self.modifiers.keys = {"ctrl"}
        self.speak("Compare these two laptops.")
        self.assertSoon(lambda: "All done." in self.desk.pill.shown)
        started = self.threads.started[0]
        self.assertTrue(
            started.startswith("Compare these two laptops.\n\n[skylark: the user's screen at the moment")
        )
        self.assertIn("/shots/cursor.png (1000x500; pointer: x=5, y=7)", started)
        self.modifiers.keys = {"shift"}
        self.speak("And the cheaper one?")
        self.assertSoon(lambda: self.threads.continued and len(self.history()) == 2)
        thread, message = self.threads.continued[0]
        self.assertEqual((thread, message.split("\n")[0]), ("thread-1", "And the cheaper one?"))
        self.assertEqual((self.backend.for_assistant, self.typer.typed), ([True, True], []))
        self.assertEqual([entry["assistant"] for entry in self.history()], ["new", "continue"])

    def test_an_answer_to_a_question_is_read_aloud(self):
        self.threads.reply = "Forty-two gigabytes."
        self.ask(cmd="ask", text="How much space is left on the disk of the server?")
        self.assertSoon(lambda: self.speaker.said == ["Forty-two gigabytes."])

    def test_every_command_goes_to_the_assistant(self):
        for number, words in enumerate(("What time is it?", "Louder.", "Close the window."), 1):
            self.ask(cmd="ask", text=words)
            self.assertSoon(lambda number=number: len(self.threads.started) == number)

    def test_a_bare_stop_waits_for_nobody(self):
        self.threads.answering.clear()
        self.ask(cmd="ask", text="Compare these two laptops.")
        self.assertSoon(lambda: self.threads.started)
        self.ask(cmd="ask", text="Stop!")
        self.assertSoon(lambda: self.daemon._assistant.turns.running() is None)
        self.threads.answering.set()
        self.assertEqual(len(self.threads.started), 1)

    def test_a_message_t3_refused(self):
        self.threads.error = threads.SendError("no such model", detail="no such model", rejected_by_t3=True)
        self.ask(cmd="ask", text="Compare these two laptops.")
        self.assertSoon(lambda: "It did not work" in self.desk.pill.shown)
        self.assertSoon(lambda: "error" in self.sounds.played)

    def test_a_correction_reaches_the_running_turn(self):
        self.threads.answering.clear()
        self.ask(cmd="ask", text="Compare these two laptops.")
        self.assertSoon(lambda: self.threads.started)
        self.ask(cmd="ask", text="The cheaper ones, I meant.", **{"continue": True})
        self.assertSoon(lambda: "Passing your correction on" in self.desk.pill.shown)
        self.assertEqual(self.threads.continued, [])
        self.threads.answering.set()
        self.assertSoon(lambda: self.threads.continued)
        self.assertEqual(self.threads.continued[0][1], "The cheaper ones, I meant.")

    def test_stop_ends_the_turn_the_voice_and_the_typing(self):
        self.threads.answering.clear()
        self.ask(cmd="ask", text="Compare these two laptops.")
        self.assertSoon(lambda: self.ask(cmd="status")["assistant_working"])
        self.assertEqual(self.ask(cmd="status")["assistant"]["said"], "Compare these two laptops.")
        self.ask(cmd="stop")
        self.assertSoon(lambda: not self.ask(cmd="status")["assistant_working"])
        self.assertSoon(lambda: "Stopped" in self.desk.pill.shown)
        self.assertTrue(self.speaker.stopped and self.typer.cancelled and self.desk.refused)
        prompt = {
            "hook_event_name": "UserPromptSubmit",
            "prompt": self.threads.started[0],
            "session_id": "1",
        }
        self.assertEqual(self.ask(cmd="hook", event=prompt)["reply"]["continue"], False)
        self.threads.answering.set()
        self.assertFalse(wait_until(lambda: "All done." in self.desk.pill.shown, seconds=0.2))


class AnsweringTheSocket(RunningDaemon):
    def test_status(self):
        status = self.ask(cmd="status")
        self.assertEqual(status["headline"], "🟢 Ready · GPU (large-v3)")
        self.assertEqual((status["gpu"], status["cpu"], status["active"]), ("ready", "off", "gpu"))
        self.assertEqual((status["recording"], status["stage"], status["pending"]), (False, "", 0))
        self.assertEqual((status["last"], status["assistant"], status["shortcut_errors"]), (None, None, {}))
        self.assertEqual(paths.SOCKET.stat().st_mode & 0o777, 0o600)

    def test_the_locked_screen_keeps_hands_and_eyes_away(self):
        self.desk.is_locked = True
        refusal = {"ok": False, "error": "the screen is locked: the user has to unlock it first"}
        for message in (
            {"cmd": "open_url", "url": "https://kde.org"},
            {"cmd": "screen"},
            {"cmd": "act", "steps": []},
        ):
            with self.subTest(message["cmd"]):
                self.assertEqual(self.ask(**message), refusal)
        self.assertEqual(self.desk.opened, [])
        self.assertTrue(self.ask(cmd="speak", text="Hello")["ok"])

    def test_a_page_opened_with_a_look_after(self):
        reply = self.ask(cmd="open_url", url="https://kde.org", look_after="main", look_delay=0)
        self.assertEqual(self.desk.opened, ["https://kde.org"])
        self.assertEqual(reply["shots"][0]["path"], "/shots/main.png")

    def test_routines_are_kept_in_their_file(self):
        steps = [{"action": "open_url", "url": "https://kde.org"}]
        self.assertTrue(self.ask(cmd="routine", op="save", name="Morning", steps=steps)["ok"])
        self.assertTrue(paths.ROUTINES_FILE.exists())
        self.assertTrue(self.ask(cmd="routine", op="run", name="morning")["ok"])
        self.assertEqual(self.desk.opened, ["https://kde.org"])
        unknown = self.ask(cmd="routine", op="run", name="evening")
        self.assertEqual(unknown["error"], "there is no routine “evening”. There are: Morning")

    def test_a_file_is_transcribed_but_not_typed(self):
        recording = self.folder / "recording.f32"
        np.zeros(RATE, dtype=np.float32).tofile(recording)
        self.backend.hears = "From a file."
        self.assertEqual(self.ask(cmd="transcribe", path=str(recording))["text"], "From a file.")
        self.assertIn("error", self.ask(cmd="transcribe", path="/nowhere.wav"))
        self.assertEqual(self.typer.typed, [])

    def test_quit(self):
        self.ask(cmd="quit")
        self.assertSoon(lambda: self.application.quit.called)
        self.assertFalse(paths.SOCKET.exists())


class ShowingTheTrayIcon(RunningDaemon):
    def setUp(self) -> None:
        super().setUp()
        self.addCleanup(APPLICATION.setPalette, APPLICATION.palette())
        self.tray = self.daemon._tray
        self.icon = self.tray._icon

    def test_a_picture_already_shown_is_not_sent_again(self):
        self.assertPicture(icons.idle(self.text_color(), "gpu", False))
        for state in (READY, replace(READY, cpu="loading")):
            self.backend.shown = state
            self.tray.refresh()
            self.assertNotSentAgain()
        self.tray.show_error("broken")
        self.assertPicture(icons.error(self.text_color()))
        self.assertNotSentAgain()

    def test_every_change_of_the_picture_is_sent_at_once(self):
        self.icon.activated.emit(QSystemTrayIcon.ActivationReason.MiddleClick)
        self.assertPicture(icons.paused())
        self.icon.activated.emit(QSystemTrayIcon.ActivationReason.MiddleClick)
        self.assertPicture(icons.idle(self.text_color(), "gpu", False))
        palette = APPLICATION.palette()
        palette.setColor(QPalette.ColorRole.WindowText, QColor("#123456"))
        APPLICATION.setPalette(palette)
        self.tray.refresh()
        self.assertPicture(icons.idle(QColor("#123456"), "gpu", False))
        self.backend.shown = replace(READY, active="cpu", note="moved to the CPU")
        self.tray.refresh()
        self.assertPicture(icons.idle(QColor("#123456"), "cpu", False))
        self.assertIn("moved to the CPU", self.icon.toolTip())

    def test_a_loading_model_still_pulses(self):
        self.backend.shown = replace(READY, gpu="loading", active=None)
        self.tray.refresh()
        first = self.icon.icon().cacheKey()
        self.assertSoon(lambda: self.icon.icon().cacheKey() != first)

    def assertPicture(self, expected: QIcon) -> None:
        self.assertEqual(self.icon.icon().pixmap(64, 64).toImage(), expected.pixmap(64, 64).toImage())

    def assertNotSentAgain(self) -> None:
        sent = self.icon.icon().cacheKey()
        self.tray.refresh()
        self.tray._animate()
        self.assertEqual(self.icon.icon().cacheKey(), sent)

    @staticmethod
    def text_color() -> QColor:
        return APPLICATION.palette().color(QPalette.ColorRole.WindowText)


class ChangingSettings(RunningDaemon):
    def test_only_what_changed_is_set_up_again(self):
        self.write_settings("sound_volume = 0.9\ngpu_model = 'small'\nshortcut_dictate = 'Meta+Z'\n")
        self.ask(cmd="reload")
        self.assertSoon(lambda: self.sounds.volumes[-1] == 0.9)
        self.assertSoon(lambda: self.shortcuts.applied[-1]["dictate"] == "Meta+Z")
        self.assertEqual(self.backend.unloaded, ["the model's settings changed: it will be loaded again"])
        self.assertEqual(self.desk.screens_read, 0)

    def test_an_unreadable_file_changes_nothing(self):
        paths.CONFIG_FILE.write_text("sound_volume = ")
        self.ask(cmd="reload")
        self.assertFalse(wait_until(lambda: len(self.sounds.volumes) > 1, seconds=0.1))

    def test_a_switch_in_the_menu_is_written_down(self):
        self.daemon.menu.rebuild()
        label = i18n.tr("The assistant sees the screen")
        switch = next(action for action in self.daemon.menu.actions() if action.text() == label)
        self.assertTrue(switch.isChecked())
        switch.trigger()
        self.assertFalse(config.load()[0].screen_share)
        self.assertIn("switched the screen view off", self.ask(cmd="screen")["error"])

    def test_the_whole_text_of_a_shortened_entry_can_be_read(self):
        said = "A sentence that does not fit into a line of the menu, however wide it is drawn there."
        self.modifiers.keys = {"ctrl"}
        self.ask(cmd="press")
        self.backend.hears = said
        self.ask(cmd="release")
        self.assertSoon(self.history)
        self.daemon.menu.rebuild()
        submenus = [action.menu() for action in self.daemon.menu.actions() if action.menu()]
        cut = [menu for menu in submenus if any(entry.toolTip() == said for entry in menu.actions())]
        self.assertEqual([menu.toolTipsVisible() for menu in cut], [True])


class TalkingToT3(InTemporaryFolder):
    def setUp(self) -> None:
        super().setUp()
        self.replace(threads, "LAST_THREAD_FILE", self.folder / "state/assistant.json")
        self.replace(t3, "command", lambda _settings: ([str(self.folder / "t3")], dict(os.environ)))
        self.settings = config.Config(
            assistant_project=str(self.folder), assistant_options=["effort=low", "nonsense"]
        )
        self.threads = threads.Threads(self.settings)

    def answer(self, output: str, code: int = 0) -> None:
        script = f'#!/bin/sh\necho "$@" > {self.folder}/arguments\ncat > {self.folder}/message\n'
        stream = 1 if code == 0 else 2
        (self.folder / "t3").write_text(f"{script}echo '{output}' >&{stream}\nexit {code}\n")
        (self.folder / "t3").chmod(0o755)

    def test_a_started_thread_is_the_last_one(self):
        self.assertIsNone(self.threads.last())
        self.answer('{"threadId": "abc", "reply": "Hello."}')
        self.assertEqual(self.threads.start("Say hello."), "Hello.")
        self.assertEqual((self.folder / "message").read_text(), "Say hello.")
        arguments = (self.folder / "arguments").read_text()
        self.assertIn("thread start --json --wait --generate-title --provider", arguments)
        self.assertIn(f"--option effort=low {self.folder} -", arguments)
        self.assertEqual(self.threads.last(), "abc")

    def test_a_thread_is_continued(self):
        self.answer('{"reply": "Again."}')
        self.assertEqual(self.threads.continue_with("abc", "Once more."), "Again.")
        self.assertEqual((self.folder / "arguments").read_text(), "thread send --json --wait abc -\n")

    def test_t3_started_ahead_gets_the_message_later(self):
        self.answer('{"threadId": "abc", "reply": "Hello."}')
        self.addCleanup(self.threads.close)
        self.threads.expect(Mode.NEW)
        self.assertTrue(wait_until((self.folder / "arguments").exists))
        (self.folder / "t3").unlink()
        self.assertEqual(self.threads.start("Say hello."), "Hello.")
        self.assertEqual((self.folder / "message").read_text(), "Say hello.")

    def test_t3_started_ahead_for_another_thread_is_not_used(self):
        self.answer('{"reply": "Again."}')
        self.addCleanup(self.threads.close)
        self.threads.expect(Mode.NEW)
        self.assertTrue(wait_until((self.folder / "arguments").exists))
        self.assertEqual(self.threads.continue_with("abc", "Once more."), "Again.")
        self.assertEqual((self.folder / "arguments").read_text(), "thread send --json --wait abc -\n")

    def test_what_t3_says_when_it_refuses(self):
        self.answer("no such model", code=1)
        with self.assertLogs("skylark", "ERROR"), self.assertRaises(threads.SendError) as refused:
            self.threads.start("Say hello.")
        self.assertTrue(refused.exception.rejected_by_t3)
        self.assertEqual(refused.exception.reason, "no such model")

    def test_no_t3_at_all(self):
        with self.assertRaises(threads.SendError) as failed:
            self.threads.start("Say hello.")
        self.assertFalse(failed.exception.rejected_by_t3)


class Surviving(InTemporaryFolder):
    def test_an_error_in_a_slot_is_logged_and_life_goes_on(self):
        self.replace(sys, "excepthook", sys.excepthook)
        survive_errors_in_qt_slots()
        later: list[str] = []
        with self.assertLogs("skylark", "CRITICAL") as logged:
            QTimer.singleShot(0, lambda: later[0])
            QTimer.singleShot(1, lambda: later.append("alive"))
            self.assertTrue(wait_until(lambda: later))
        self.assertIn("IndexError", logged.output[0])


class Tooltip(unittest.TestCase):
    def test_after_a_dictation_in_every_language(self):
        self.addCleanup(i18n.use, i18n.current())
        heard = {"text": "Hello.", "backend": "gpu", "model": "large-v3", "wait_ms": 700}
        for language in languages.available():
            i18n.use(language)
            for last, shown in ((heard, "Hello."), ({"text": ""}, ""), ({"error": "x"}, ""), (None, "")):
                with self.subTest(language, last=last):
                    self.assertIn(shown, self.tooltip(last))

    @staticmethod
    def tooltip(last: dict[str, Any] | None) -> str:
        overview = partial(Overview, backend=FakeBackend(), voice=FakeSpeaker(), turns=None, hud=None)
        return overview(
            dictation=SimpleNamespace(current=None, recording=False, paused=False),
            transcriber=SimpleNamespace(stage=Stage.IDLE),
            history=SimpleNamespace(last=last),
            shortcuts=None,
        ).tooltip()


if __name__ == "__main__":
    unittest.main()
