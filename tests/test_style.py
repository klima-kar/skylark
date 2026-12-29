import ast
import io
import re
import tokenize
import unittest
from pathlib import Path

ROOT = Path(__file__).parent.parent
FOLDERS = ("skylark", "tests", "bin", "install", "docker")
SHEBANG = re.compile(r"\A#!.*\n")
HASH_COMMENT = re.compile(r"(?m)^\s*#|\s#\s")
QML_COMMENT = re.compile(r"(?m)(?:^|\s)//|/\*")


def sources(*suffixes: str) -> list[Path]:
    files = [path for folder in FOLDERS for path in (ROOT / folder).rglob("*") if path.is_file()]
    return [path for path in files if path.suffix in suffixes]


def python_prose(text: str) -> list[int]:
    tokens = tokenize.generate_tokens(io.StringIO(text).readline)
    comments = [token.start[0] for token in tokens if token.type == tokenize.COMMENT]
    strings = [
        node.lineno
        for node in ast.walk(ast.parse(text))
        if isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
    ]
    return comments + strings


class NoComments(unittest.TestCase):
    def test_python(self):
        for path in [*sources(".py"), ROOT / "bin/skylark"]:
            with self.subTest(path.relative_to(ROOT)):
                self.assertEqual(python_prose(SHEBANG.sub("\n", path.read_text())), [])

    def test_qml(self):
        for path in sources(".qml"):
            with self.subTest(path.relative_to(ROOT)):
                self.assertIsNone(QML_COMMENT.search(path.read_text()))

    def test_everything_else(self):
        others = [
            *sources(".toml", ".rules", ".service", ".desktop"),
            *(ROOT / ".github").rglob("*.yml"),
            *(ROOT / "docker").rglob("Dockerfile"),
        ]
        for path in others:
            with self.subTest(path.relative_to(ROOT)):
                self.assertIsNone(HASH_COMMENT.search(SHEBANG.sub("", path.read_text())))


if __name__ == "__main__":
    unittest.main()
