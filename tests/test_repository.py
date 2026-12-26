import functools
import getpass
import re
import socket
import subprocess
import unittest
from pathlib import Path

import evdev

from skylark import client, languages, paths
from skylark.assistant.steps import SILENT_TOOLS, STEPS
from skylark.assistant.tools import TOOLS

ROOT = paths.REPOSITORY
PUBLISHED = "origin/main"
HOME = re.compile(r"/home/(?!user\b|you\b)\w+")
MAIL = re.compile(r"[\w.+-]+@(?!users\.noreply\.|noreply\.)[\w-]+(?:\.[\w-]+)*\.(?!service\b)[a-z]{2,}\b")
TRAILER = re.compile(r"^(?:signed-off|co-authored)-by:.*$", re.IGNORECASE | re.MULTILINE)
NO_REPLY = re.compile(r"\S*noreply\S*")
API_KEY = re.compile(r"\b[A-Z]+_API_KEY\b|^\s*(?:import|from) (?:anthropic|openai)\b", re.MULTILINE)
LINK = re.compile(r"\]\((?!https?:|#)([^)#]+)")
INSTALL_STEP = re.compile(r"INSTALL\.md, step “([^”]+)”")
TOOL_NAME = re.compile(r"`([a-z]+(?:_[a-z0-9]+)+)`")
LONGEST_INSTRUCTIONS = {"AGENTS.md": 600, "assistant/CLAUDE.md": 1_000, "INSTALL.md": 2_500}


def git(*arguments: str) -> str | None:
    result = subprocess.run(["git", "-C", str(ROOT), *arguments], capture_output=True, text=True)
    return result.stdout if result.returncode == 0 else None


def tracked() -> list[Path]:
    names = (git("ls-files", "--cached", "--others", "--exclude-standard") or "").splitlines()
    return [path for name in names if (path := ROOT / name).is_file() and name != "LICENSE"]


def texts() -> dict[str, str]:
    found = {}
    for path in tracked():
        try:
            found[str(path.relative_to(ROOT))] = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
    return found


@functools.cache
def private_words() -> set[str]:
    own = {getpass.getuser(), socket.gethostname().split(".")[0], (git("config", "user.email") or "").strip()}
    return {word for word in own if word and "noreply" not in word and not already_public(word)}


def already_public(word: str) -> bool:
    return (
        git("grep", "--quiet", "--ignore-case", "--word-regexp", "--fixed-strings", word, PUBLISHED)
        is not None
    )


def private_parts(text: str) -> list[str]:
    text = NO_REPLY.sub("", text)
    own = [word for word in private_words() if re.search(rf"\b{re.escape(word)}\b", text, re.IGNORECASE)]
    return [*HOME.findall(text), *MAIL.findall(text), *own]


@unittest.skipIf(git("rev-parse") is None, "not a git repository")
class PublicRepository(unittest.TestCase):
    def test_no_private_names_in_files(self) -> None:
        for name, text in texts().items():
            with self.subTest(name):
                self.assertEqual(private_parts(text), [])

    def test_no_private_names_in_new_commit_messages(self) -> None:
        messages = git("log", f"{PUBLISHED}..HEAD", "--format=%B")
        if messages is None:
            self.skipTest("no origin/main to compare with")
        self.assertEqual(private_parts(TRAILER.sub("", messages)), [])

    def test_personal_files_stay_out(self) -> None:
        personal = [name for name in (git("ls-files") or "").splitlines() if name.endswith(".local.md")]
        self.assertEqual(personal, [])
        self.assertIsNotNone(git("check-ignore", "assistant/anything.local.md"))

    def test_no_api_keys(self) -> None:
        for name, text in texts().items():
            if name.startswith(("skylark/", "bin/", "install/", "assistant/")):
                with self.subTest(name):
                    self.assertIsNone(API_KEY.search(text))


class Instructions(unittest.TestCase):
    def test_links_lead_somewhere(self) -> None:
        for name, text in texts().items():
            if name.endswith(".md"):
                for target in LINK.findall(text):
                    with self.subTest(file=name, link=target):
                        self.assertTrue(((ROOT / name).parent / target).exists())

    def test_steps_of_the_installation_exist(self) -> None:
        guide = (ROOT / "INSTALL.md").read_text(encoding="utf-8")
        steps = [step for name, text in texts().items() for step in INSTALL_STEP.findall(text)]
        self.assertTrue(steps)
        for step in steps:
            with self.subTest(step):
                self.assertIn(f"**{step}**", guide)

    def test_the_assistant_is_told_only_about_tools_it_has(self) -> None:
        text = (ROOT / "assistant/CLAUDE.md").read_text(encoding="utf-8")
        known = {*TOOLS, *STEPS, *SILENT_TOOLS}
        self.assertEqual(set(TOOL_NAME.findall(text)) - known, set())

    def test_they_stay_short(self) -> None:
        for name, most in LONGEST_INSTRUCTIONS.items():
            with self.subTest(name):
                self.assertLessEqual(len((ROOT / name).read_bytes()), most)


class NothingReal(unittest.TestCase):
    def test_no_real_keys_or_mouse(self) -> None:
        self.assertRaisesRegex(AssertionError, "use a fake device", evdev.UInput)

    def test_no_real_daemon(self) -> None:
        self.assertRaises(client.Unreachable, client.request, {"cmd": "status"})


class EveryLanguage(unittest.TestCase):
    def test_steps_of_the_installation_are_named_as_in_the_guide(self) -> None:
        for code in languages.available():
            for source, translation in languages.messages(code).items():
                for step in INSTALL_STEP.findall(source):
                    with self.subTest(language=code):
                        self.assertRegex(translation, f"[“„]{step}”")


if __name__ == "__main__":
    unittest.main()
