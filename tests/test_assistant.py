import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import Any, Self
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent.parent))

from skylark import express, i18n, paths
from skylark.assistant import later, steps, t3
from skylark.assistant.later import Later
from skylark.assistant.memory import Memory
from skylark.assistant.routines import Routines
from skylark.assistant.tools import TOOLS
from skylark.assistant.turns import Turns, wants_answer, wants_to_stop

Message = dict[str, Any]

MONITORS = [
    {"alias": "left", "name": "DP-1", "width": 1000, "height": 500},
    {"alias": "right", "name": "DP-2", "width": 800, "height": 600},
]
PATIENCE_SECONDS = 10


class FakeDaemon:
    def __init__(self, runtime_dir: Path, answer: Callable[[Message], Message]) -> None:
        self.answer = answer
        self.received: list[Message] = []
        path = runtime_dir / "skylark/skylark.sock"
        path.parent.mkdir()
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.server.bind(str(path))
        self.server.listen()
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while True:
            try:
                connection, _ = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(connection,), daemon=True).start()

    def _serve(self, connection: socket.socket) -> None:
        with connection:
            message = json.loads(connection.makefile("rb").readline())
            self.received.append(message)
            connection.sendall((json.dumps(self.answer(message)) + "\n").encode())


class Launched:
    def __init__(self, command: str, runtime_dir: Path) -> None:
        self.process = subprocess.Popen(
            [str(paths.LAUNCHER), command],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={**os.environ, "XDG_RUNTIME_DIR": str(runtime_dir)},
            text=True,
        )

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_error: object) -> None:
        self.process.kill()
        self.process.communicate()

    def send(self, message: Any) -> None:
        text = message if isinstance(message, str) else json.dumps(message)
        self.process.stdin.write(text + "\n")
        self.process.stdin.flush()

    def read(self) -> Any:
        return json.loads(self.process.stdout.readline())

    def request(self, method: str, identifier: int = 1, **params: Any) -> Message:
        self.send({"jsonrpc": "2.0", "id": identifier, "method": method, "params": params})
        return self.read()

    def call(self, tool: str, **arguments: Any) -> Message:
        return self.request("tools/call", name=tool, arguments=arguments)["result"]


class InTemporaryFolder(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)


class WithDaemon(InTemporaryFolder):
    def setUp(self) -> None:
        super().setUp()
        self.replies: dict[str, Message] = {"monitors": {"ok": True, "monitors": MONITORS}}
        self.may_confirm = threading.Event()
        self.addCleanup(self.may_confirm.set)
        self.daemon = FakeDaemon(self.folder, self.answer)
        self.addCleanup(self.daemon.server.close)

    def answer(self, message: Message) -> Message:
        if message["cmd"] == "confirm":
            self.may_confirm.wait(PATIENCE_SECONDS)
            return {"ok": True, "answer": "yes"}
        return self.replies.get(message["cmd"], {"ok": True})

    def last_message(self) -> Message:
        return self.daemon.received[-1]


class McpProtocol(WithDaemon):
    def setUp(self) -> None:
        super().setUp()
        self.server = Launched("mcp", self.folder)
        self.enterContext(self.server)

    def test_introduces_itself_in_the_version_asked_for(self) -> None:
        known = self.server.request("initialize", protocolVersion="2024-11-05")["result"]
        unknown = self.server.request("initialize", protocolVersion="1999-01-01")["result"]
        self.assertEqual(known["protocolVersion"], "2024-11-05")
        self.assertEqual(unknown["protocolVersion"], "2025-06-18")
        self.assertEqual(known["serverInfo"]["name"], "skylark")

    def test_lists_the_tools_with_this_users_monitors(self) -> None:
        tools = {tool["name"]: tool for tool in self.server.request("tools/list")["result"]["tools"]}
        self.assertEqual(tools.keys(), TOOLS.keys())
        look = tools["screen_look"]["inputSchema"]["properties"]["monitor"]
        self.assertEqual(look["enum"], ["cursor", "all", "both", "left", "right"])
        step = tools["act"]["inputSchema"]["properties"]["steps"]["items"]
        self.assertEqual(step["required"], ["action"])

    def test_pings_are_answered_while_a_call_waits_for_the_user(self) -> None:
        question = {"name": "confirm", "arguments": {"question": "Delete it?"}}
        self.server.send({"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": question})
        self.assertEqual(self.server.request("ping", 8), {"jsonrpc": "2.0", "id": 8, "result": {}})
        self.may_confirm.set()
        answer = self.server.read()
        self.assertEqual(answer["id"], 7)
        self.assertIn("yes", answer["result"]["content"][0]["text"])

    def test_a_call_in_flight_is_answered_after_the_input_closes(self) -> None:
        question = {"name": "confirm", "arguments": {"question": "Delete it?"}}
        self.server.send({"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": question})
        self.server.process.stdin.close()
        self.server.process.stdin = None
        self.may_confirm.set()
        self.assertEqual(self.server.read()["id"], 7)
        self.assertEqual(self.server.process.wait(PATIENCE_SECONDS), 0)

    def test_protocol_errors(self) -> None:
        cases = {
            "{": -32700,
            "[]": -32600,
            '{"id": 1, "method": "ping"}': -32600,
            '{"jsonrpc": "2.0", "id": 1, "method": 5}': -32600,
            '{"jsonrpc": "2.0", "id": 1, "method": "nothing"}': -32601,
            '{"jsonrpc": "2.0", "id": 1, "method": "ping", "params": []}': -32602,
            '{"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "nothing"}}': -32602,
        }
        for line, code in cases.items():
            with self.subTest(line):
                self.server.send(line)
                self.assertEqual(self.server.read()["error"]["code"], code)

    def test_notifications_get_no_answer_and_batches_get_one(self) -> None:
        ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
        notification = {"jsonrpc": "2.0", "method": "notifications/initialized"}
        self.server.send(notification)
        self.server.send([ping, notification, {**ping, "id": 2}])
        self.assertEqual([reply["id"] for reply in self.server.read()], [1, 2])


class DesktopTools(WithDaemon):
    def setUp(self) -> None:
        super().setUp()
        self.server = Launched("mcp", self.folder)
        self.enterContext(self.server)

    def refusal(self, tool: str, **arguments: Any) -> str:
        result = self.server.call(tool, **arguments)
        self.assertTrue(result["isError"], result)
        return result["content"][0]["text"]

    def test_a_call_reaches_the_daemon(self) -> None:
        self.replies["open_url"] = {"ok": True, "browser": "Firefox"}
        result = self.server.call("open_url", url=" https://a.example ")
        self.assertEqual(result["content"][0]["text"], "ok, opened in Firefox: https://a.example")
        self.assertFalse(result["isError"])
        self.assertEqual(self.last_message()["url"], "https://a.example")

    def test_the_sound_and_the_voice(self) -> None:
        self.replies["sound"] = {"ok": True, "state": "volume 40%"}
        self.replies["voice"] = {"ok": True, "speed": 1.25, "volume": 0.5}
        said = self.server.call("sound", action="volume", percent=40)
        self.assertIn("ok, volume 40%", str(said))
        self.assertEqual(self.last_message()["percent"], 40)
        self.assertIn("ok, speed 1.25, volume 0.5", str(self.server.call("voice", speed=1.25)))

    def test_the_daemons_refusal_is_the_tools_error(self) -> None:
        self.replies["keys"] = {"ok": False, "error": "the screen is locked"}
        self.assertEqual(self.refusal("press_keys", combo="enter"), "error: the screen is locked")

    def test_a_screenshot_comes_back_with_the_result(self) -> None:
        picture = self.folder / "shot.png"
        picture.write_bytes(b"picture")
        shot = {"path": str(picture), "monitor": "left", "name": "DP-1", "width": 1000, "height": 500}
        self.replies["keys"] = {"ok": True, "shots": [shot], "cursor": {"monitor": "left", "x": 1, "y": 2}}
        content = self.server.call("press_keys", combo="Ctrl + L", look_after="DP-1")["content"]
        self.assertEqual([part["type"] for part in content], ["text", "text", "image", "text"])
        self.assertEqual(content[2]["mimeType"], "image/png")
        self.assertIn("left monitor at x=1, y=2", content[3]["text"])
        sent = {"cmd": "keys", "combo": "ctrl+l", "look_after": "left", "look_delay": 0.15}
        self.assertEqual(self.last_message(), sent)

    def test_steps_are_checked_before_any_runs(self) -> None:
        outside = {"action": "click", "monitor": "left", "x": 1000, "y": 5}
        cases = {
            "steps[0]: 'action' must be one of": [{"action": "dance"}],
            "steps[0]: 'combo' is required": [{"action": "keys"}],
            "steps[1]: point (1000, 5) is outside": [{"action": "wait"}, outside],
            "'steps' must not be empty": [],
        }
        for reason, batch in cases.items():
            with self.subTest(reason):
                self.assertIn(reason, self.refusal("act", steps=batch))
        self.assertNotIn("act", [message["cmd"] for message in self.daemon.received])

    def test_steps_reach_the_daemon_with_their_defaults(self) -> None:
        point = {"monitor": "right", "x": 10.4, "y": 20}
        batch = [
            {"action": "scroll", **point},
            {"action": "type", "text": " a "},
            {"action": "click_on", "name": "OK"},
        ]
        self.server.call("act", steps=batch)
        expected = [
            {"action": "scroll", "monitor": "right", "x": 10, "y": 20, "amount": 3},
            {"action": "type", "text": " a "},
            {"action": "click_on", "name": "OK"},
        ]
        self.assertEqual(self.last_message()["steps"], expected)

    def test_a_bubble_comes_before_the_marks(self) -> None:
        arrow = {"type": "arrow", "monitor": "left", "x1": 1, "y1": 2, "x2": 3, "y2": 4}
        self.server.call("screen_show", text="Here", marks=[arrow], seconds=0)
        self.assertEqual(self.last_message()["items"], [{"type": "text", "text": "Here"}, arrow])
        half_placed = {"type": "svg", "monitor": "left", "svg": "<path/>", "x": 1}
        self.assertIn("marks[0]: give all of", self.refusal("screen_show", marks=[half_placed]))
        self.assertIn("nothing to show", self.refusal("screen_show"))

    def test_wrong_arguments(self) -> None:
        cases = [
            ("speak", {"text": "a" * 201}, "too long to listen to"),
            ("speak", {"text": "a", "volume": 3}, "unknown argument(s): volume"),
            ("speak", {"text": "a", "wait": "yes"}, "'wait' must be true or false"),
            ("find_page", {"query": "a", "limit": 1.5}, "'limit' must be a whole number"),
            ("find_page", {"query": "a", "limit": True}, "'limit' must be a number"),
            ("window", {"window": "a", "monitor": "ceiling"}, "'monitor' must be one of left, right"),
            ("remind", {"text": "a"}, "give either 'seconds' or 'at'"),
            ("remind", {"text": "a", "seconds": 60, "cancel_all": True}, "goes alone"),
            ("routine", {"op": "run"}, "'name' is required"),
            ("press_keys", {"combo": "ctrl+"}, "invalid key combination"),
            ("pointer", {"action": "click", "monitor": "left", "x": 1, "y": 1, "amount": 2}, "only for"),
        ]
        for tool, arguments, reason in cases:
            with self.subTest(reason):
                self.assertIn(reason, self.refusal(tool, **arguments))


class WithoutDaemon(InTemporaryFolder):
    def test_tools_are_listed_and_calls_say_what_is_wrong(self) -> None:
        with Launched("mcp", self.folder) as server:
            self.assertEqual(len(server.request("tools/list")["result"]["tools"]), len(TOOLS))
            result = server.call("window_list")
        self.assertEqual(result["content"][0]["text"], "error: skylark daemon is not running")

    def test_the_hook_stays_silent(self) -> None:
        for event in ('{"hook_event_name": "Stop"}', "not json", ""):
            with self.subTest(event), Launched("hook", self.folder) as hook:
                output, _ = hook.process.communicate(event, PATIENCE_SECONDS)
                self.assertEqual((output, hook.process.returncode), ("", 0))


class Hook(WithDaemon):
    def test_prints_what_the_daemon_answers(self) -> None:
        self.replies["hook"] = {"ok": True, "reply": {"continue": False}}
        event = {
            "hook_event_name": "PreToolUse",
            "session_id": "s",
            "tool_name": "Bash",
            "tool_input": {"command": "ls"},
        }
        with Launched("hook", self.folder) as hook:
            output, _ = hook.process.communicate(json.dumps(event), PATIENCE_SECONDS)
        self.assertEqual(json.loads(output), {"continue": False})
        self.assertEqual(self.last_message(), {"cmd": "hook", "event": event})

    def test_prints_nothing_when_there_is_nothing_to_say(self) -> None:
        self.replies["hook"] = {"ok": True, "reply": {}}
        with Launched("hook", self.folder) as hook:
            output, _ = hook.process.communicate('{"prompt":\n "a\\nb"}\n', PATIENCE_SECONDS)
        self.assertEqual((output, self.last_message()["event"]), ("", {"prompt": "a\nb"}))


class Button(WithDaemon):
    def test_the_press_carries_its_time(self) -> None:
        before = time.time()
        with Launched("press", self.folder) as press:
            press.process.communicate(timeout=PATIENCE_SECONDS)
        message = self.last_message()
        self.assertEqual(message["cmd"], "press")
        self.assertTrue(before - 1 <= message["t"] <= time.time())

    def test_the_short_way_leads_to_the_same_socket(self) -> None:
        self.assertEqual(express.socket_path(), str(paths.SOCKET))


class Providers(InTemporaryFolder):
    def test_reads_t3s_lists(self) -> None:
        effort = {
            "id": "effort",
            "label": "Effort",
            "options": [{"id": "low"}, {"id": "high", "isDefault": True}],
        }
        fast = {"id": "fast", "type": "boolean", "currentValue": False}
        capabilities = {"optionDescriptors": [effort, fast]}
        model = {"slug": "m1", "name": "Model 1", "isDefault": True, "capabilities": capabilities}
        common = {"enabled": True, "models": [model]}
        self.store("a", {**common, "instanceId": "codex", "driver": "codex", "status": "ready"})
        self.store("b", {**common, "instanceId": "claudeAgent", "driver": "claudeAgent", "status": "error"})
        self.store("off", {**common, "instanceId": "x", "enabled": False})
        self.store("odd", [1])
        (self.folder / "caches/broken.json").write_text("{")
        with mock.patch.dict(os.environ, {"T3CODE_HOME": str(self.folder)}):
            claude, codex = t3.providers()
        self.assertEqual((claude["id"], claude["hooks"], claude["ready"]), ("claudeAgent", True, False))
        self.assertEqual((codex["id"], codex["hooks"], codex["ready"]), ("codex", False, True))
        options = codex["models"][0]["options"]
        self.assertEqual(
            [(option["id"], option["default"]) for option in options], [("effort", "high"), ("fast", "false")]
        )

    def store(self, name: str, content: Any) -> None:
        path = self.folder / f"caches/{name}.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(content))


class InEnglish(unittest.TestCase):
    def setUp(self) -> None:
        self.addCleanup(i18n.use, i18n.current())
        i18n.use("en")


class AgentWithoutHooks(InEnglish):
    def test_stop_and_correction_arrive_with_its_desktop_tools(self) -> None:
        shown: list[str] = []
        turns = Turns(on_step=lambda _turn, step: shown.append(step))
        page = {"url": "https://a.example"}
        self.assertIsNone(turns.tool("open_url", page))
        turn = turns.start("open it", "open it")
        self.assertIsNone(turns.tool("open_url", page))
        self.assertEqual(shown, ["Opening a page: a.example"])
        turns.correct("not that")
        self.assertIn("not that", turns.tool("open_url", {}))
        self.assertIsNone(turns.tool("open_url", {}))
        turns.halt()
        self.assertIn("stop", turns.tool("open_url", {}))
        self.assertEqual(turns.finish(turn), [])

    def test_a_turn_with_hooks_is_left_to_them(self) -> None:
        turns = Turns()
        turns.start("open it", "open it")
        turns.hook({"event": "UserPromptSubmit", "session": "s", "prompt": "open it"})
        turns.correct("not that")
        self.assertIsNone(turns.tool("open_url", {}))


class AgentWithHooks(InEnglish):
    def setUp(self) -> None:
        super().setUp()
        self.answer: Message = {"answer": "yes"}
        self.questions: list[tuple[str, str]] = []
        self.turns = Turns(self.ask, gate_shell=lambda command: "rm" in command)
        self.turn = self.turns.start("open it", "open  it\n\n[skylark: a note]")
        self.hook("UserPromptSubmit", prompt="open it\n[skylark: a note]")

    def ask(self, question: str, detail: str) -> Message:
        self.questions.append((question, detail))
        return self.answer

    def hook(self, event: str, session: str = "s", **details: Any) -> Message:
        return self.turns.hook({"event": event, "session": session, **details})

    def refusal(self, tool: str, **arguments: Any) -> str:
        reply = self.hook("PreToolUse", tool=tool, input=arguments)
        return reply.get("hookSpecificOutput", {}).get("permissionDecisionReason", "")

    def test_a_correction_refuses_the_calls_sent_together_with_the_first(self) -> None:
        self.turns.correct("not that")
        self.assertIn("“not that”", self.refusal("Read"))
        self.assertIn("in the other result", self.refusal("Read"))
        self.turn.refuse_until = 0
        self.assertEqual(self.refusal("Read"), "")
        self.assertEqual(self.turn.said, "open it not that")

    def test_a_correction_at_the_end_keeps_the_turn_going(self) -> None:
        self.assertEqual(self.hook("Stop"), {})
        self.turns.correct("and close it")
        self.assertEqual(self.hook("Stop")["decision"], "block")

    def test_a_stop_ends_the_turn_and_drops_corrections(self) -> None:
        self.turns.correct("not that")
        self.assertEqual(self.turns.halt(), 1)
        self.assertIs(self.hook("PreToolUse", tool="Read")["continue"], False)
        self.assertIsNone(self.turns.running())
        self.assertEqual(self.turns.finish(self.turn), [])

    def test_words_too_late_for_the_turn_come_back(self) -> None:
        self.turns.correct("not that")
        self.assertEqual(self.turns.finish(self.turn), ["not that"])

    def test_other_sessions_pass_untouched(self) -> None:
        self.turns.halt()
        self.assertEqual(self.hook("PreToolUse", session="other", tool="Bash", input={"command": "rm x"}), {})

    def test_the_user_is_asked_before_something_final(self) -> None:
        harmless = [
            ("Bash", {"command": "ls"}),
            ("Bash", {"command": "rm -rf /tmp/a /tmp/b"}),
            ("mcp__skylark__screen_show", {}),
            ("mcp__t3-code__t3_thread_send", {}),
        ]
        for tool, arguments in harmless:
            self.assertEqual(self.refusal(tool, **arguments), "")
        self.assertEqual(self.questions, [])
        for tool in ("Bash", "mcp__mail__send_message", "mcp__t3-code__t3_project_delete"):
            self.refusal(tool, command="rm -rf ~/x")
        details = [detail for _, detail in self.questions]
        self.assertEqual(details, ["rm -rf ~/x", "mail: send_message", "t3-code: t3_project_delete"])

    def test_a_no_carries_the_users_words(self) -> None:
        self.answer = {"answer": "no", "said": "later"}
        self.assertIn("did not allow this. They said: “later”.", self.refusal("Bash", command="rm x"))
        self.answer = {"answer": "timeout", "said": None}
        self.assertIn("did not allow this (no answer).", self.refusal("Bash", command="rm x"))

    def test_a_yes_already_given_is_enough(self) -> None:
        self.turns.granted = lambda: True
        self.assertEqual(self.refusal("Bash", command="rm x"), "")
        self.assertEqual(self.questions, [])


class Steps(InEnglish):
    def test_in_a_few_words(self) -> None:
        self.assertEqual(steps.describe("mcp__skylark__click_on", {"name": "Save"}), "Clicking: Save")
        self.assertEqual(steps.describe("mcp__x__do_this", {}), "do this")
        self.assertIsNone(steps.describe("mcp__skylark__speak", {"text": "Hi"}))
        self.assertEqual(steps.describe_command("window", {"query": "Steam"}), "Arranging a window: Steam")
        self.assertIsNone(steps.describe_command("monitors", {}))


class Questions(unittest.TestCase):
    def test_wants_an_answer(self) -> None:
        for said in ("How much is it", "Ile to kosztuje?", "Wyjaśnij mi to", "please tell me more"):
            self.assertTrue(wants_answer(said), said)
        for said in ("Open what I saved", "Otwórz pocztę", "make sure it is on top"):
            self.assertFalse(wants_answer(said), said)

    def test_only_a_bare_stop_stops(self) -> None:
        for said in ("Stop.", "stop", "Przestań!"):
            self.assertTrue(wants_to_stop(said), said)
        for said in ("Stop the music", "Przestań to czytać i otwórz pocztę", "", "Don't stop"):
            self.assertFalse(wants_to_stop(said), said)


class Remembering(InTemporaryFolder):
    def test_remember_and_forget(self) -> None:
        memory = Memory(self.folder / "MEMORY.local.md")
        self.assertEqual(memory.remember(" The server \n is Atlas "), {"ok": True, "removed": [], "count": 1})
        self.assertEqual(memory.remember("The server is Atlas")["count"], 1)
        memory.remember("Speak softly")
        self.assertEqual(memory.facts(), ["The server is Atlas", "Speak softly"])
        self.assertEqual(memory.forget("atlas"), {"ok": True, "removed": ["The server is Atlas"], "count": 1})
        self.assertIn("There is: Speak softly", memory.forget("atlas")["error"])
        self.assertFalse(memory.remember(" ")["ok"])
        self.assertFalse(memory.forget("")["ok"])


class SavedRoutines(InTemporaryFolder):
    def test_names_ignore_case(self) -> None:
        routines = Routines(self.folder / "routines.json")
        self.assertEqual(routines.all(), {})
        self.assertFalse(routines.save("Morning", [{"action": "wait"}]))
        self.assertTrue(routines.save(" morning ", []))
        self.assertEqual(routines.all(), {"morning": []})
        self.assertEqual(routines.find("MORNING"), "morning")
        self.assertTrue(routines.delete("Morning"))
        self.assertFalse(routines.delete("Morning"))


class ForLater(InTemporaryFolder):
    def setUp(self) -> None:
        super().setUp()
        self.told: list[Any] = []
        self.happened = threading.Event()
        self.thread: Message = {"threadId": "t1", "title": "Maps", "status": "running"}
        self.enterContext(mock.patch.object(later, "POLL_SECONDS", 0.02))

    def later(self, **options: Any) -> Later:
        plans = Later(
            self.folder / "later.json",
            self.tell,
            self.tell_done,
            lambda _id: {"thread": self.thread},
            **options,
        )
        self.addCleanup(plans.close)
        return plans

    def tell(self, reminder: Any) -> None:
        self.told.append(reminder["text"])
        self.happened.set()

    def tell_done(self, watch: Any, report: Message) -> None:
        self.told.append((watch["title"], report["thread"]["status"]))
        self.happened.set()

    def test_a_reminder_comes_on_time_and_once(self) -> None:
        plans = self.later()
        plans.remind(time.time() + 1000, "far")
        plans.remind(time.time() + 0.05, " near ")
        self.assertTrue(self.happened.wait(PATIENCE_SECONDS))
        self.assertEqual(self.told, ["near"])
        self.assertEqual(plans.cancel_reminders(), 1)

    def test_reminders_survive_a_restart(self) -> None:
        plans = self.later()
        plans.remind(time.time() + 1000, "far")
        plans.close()
        self.assertEqual([reminder["text"] for reminder in self.later().reminders], ["far"])

    def test_a_thread_is_reported_when_it_ends(self) -> None:
        plans = self.later()
        plans.watch("t1")
        self.assertFalse(self.happened.wait(0.2))
        self.thread = {**self.thread, "status": "completed"}
        self.assertTrue(self.happened.wait(PATIENCE_SECONDS))
        self.assertEqual((self.told, plans.watches), ([("Maps", "completed")], []))

    def test_one_reading_may_still_show_the_end_of_the_previous_turn(self) -> None:
        plans = self.later()
        watch = later.Watch(id="t1", title="Maps", since=time.time(), ended=0)
        self.thread = {**self.thread, "status": "completed"}
        plans._look_at(watch)
        self.assertEqual(self.told, [])
        plans._look_at(watch)
        self.assertEqual(self.told, [("Maps", "completed")])

    def test_nothing_is_said_while_it_must_be_quiet(self) -> None:
        self.thread = {**self.thread, "status": "completed"}
        plans = self.later(quiet=lambda: True)
        plans.watch("t1", " Shop ")
        self.assertFalse(self.happened.wait(0.2))
        self.assertEqual([watch["title"] for watch in plans.watches], ["Shop"])


if __name__ == "__main__":
    unittest.main()
