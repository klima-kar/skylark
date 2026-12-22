from skylark import paths
from skylark.assistant.routines import Routines
from skylark.assistant.turns import Reply, Turn, Turns
from skylark.commands.runner import Runner
from skylark.config import Config
from skylark.daemon.conversation import Conversation
from skylark.daemon.desktop_requests import DesktopRequests
from skylark.daemon.dictation import Dictation
from skylark.daemon.feedback import Feedback
from skylark.daemon.notes import Deeds
from skylark.daemon.reminders import Reminders
from skylark.daemon.replies import Replies
from skylark.daemon.routines import RoutinePlayer, RoutineRequests
from skylark.daemon.runner_host import RunnerHost
from skylark.daemon.spoken_commands import SpokenCommands
from skylark.daemon.stopping import Stopper
from skylark.daemon.text_output import TextOutput
from skylark.daemon.threads import Threads
from skylark.desktop import safety
from skylark.desktop.accessibility import Controls
from skylark.desktop.desk import Desk, DeskError
from skylark.desktop.hands import Hands
from skylark.input.typer import Typer

QUESTION_SECONDS = 30
LONGEST_QUESTION_DETAIL = 300


class Assistant:
    def __init__(
        self,
        settings: Config,
        feedback: Feedback,
        threads: Threads,
        desk: Desk,
        controls: Controls,
        typer: Typer,
        output: TextOutput,
        dictation: Dictation,
    ) -> None:
        self._settings = settings
        self._feedback = feedback
        self._desk = desk
        self._dictation = dictation
        self.turns = Turns(self._ask_user, safety.risky_shell, on_step=self._show_step)
        self._hands = Hands(desk, typer, controls, settings, self._why_not_now, self._command_in_progress)
        self.turns.granted = self._hands.use_grant
        self._replies = Replies(settings, self.turns, feedback)
        self.reminders = Reminders(threads, feedback, self._user_is_speaking, desk.locked)
        self._routines = Routines(paths.ROUTINES_FILE)
        self._player = RoutinePlayer(self._routines, desk, self._hands, feedback, self._set_volume)
        self.stopper = Stopper(output, desk, self._hands, self.turns, self._player, feedback)
        self.desktop_requests = self._create_desktop_requests()
        self._runner = Runner(desk, self._hands, settings, self._host_of_the_runner())
        self.spoken_commands = self._create_spoken_commands(threads)

    def _create_desktop_requests(self) -> DesktopRequests:
        return DesktopRequests(
            self._settings,
            self._desk,
            self._hands,
            self.turns,
            self._replies,
            RoutineRequests(self._routines, self._player, self._desk),
            self.reminders,
        )

    def _host_of_the_runner(self) -> RunnerHost:
        voice = self._feedback.voice
        return RunnerHost(
            hud=self._feedback.hud,
            speaker=voice,
            later=self.reminders.later,
            routines=self._routines,
            run_routine=self._player.play,
            desk_command=self.desktop_requests.answer,
            set_tts_speed=voice.set_speed,
            set_tts_volume=voice.set_volume,
        )

    def _create_spoken_commands(self, threads: Threads) -> SpokenCommands:
        deeds = Deeds()
        conversation = Conversation(
            self._settings, threads, self.turns, self._replies, deeds, self._feedback, self._user_is_speaking
        )
        return SpokenCommands(
            self._settings,
            self._runner,
            self.turns,
            conversation,
            deeds,
            self._feedback,
            self.stopper.stop_everything,
        )

    def _show_step(self, turn: Turn, step: str) -> None:
        self._feedback.hud.show(step, turn.said)

    def _user_is_speaking(self) -> bool:
        return self._dictation.recording

    def _command_in_progress(self) -> str:
        turn = self.turns.running()
        return turn.said if turn else ""

    def _why_not_now(self) -> str | None:
        if self._dictation.recording:
            return "the user is speaking right now: interrupted, try again in a moment"
        if self._desk.confirm_pending:
            return "waiting for the user's answer to a question: no clicking or typing until then"
        return None

    def _ask_user(self, question: str, detail: str = "") -> Reply:
        nobody_is_there = self._desk.locked()
        if nobody_is_there:
            return {"answer": "timeout", "said": None}
        try:
            return self._desk.confirm(question, QUESTION_SECONDS, detail=detail[:LONGEST_QUESTION_DETAIL])
        except DeskError:
            return {"answer": "no", "said": None}

    def _set_volume(self, level: int) -> None:
        self._runner.run({"do": "volume", "level": level})
