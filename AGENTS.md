# AGENTS.md: Skylark

For agents that change this repository. The running voice assistant follows only `assistant/CLAUDE.md`; ignore this
file when you are that assistant.

Voice control for Linux with KDE Plasma (Wayland): Whisper dictation and a voice assistant that works through T3 Code.
Python 3.12+ and PyQt6/QML; the daemon is a systemd user service on the desktop. Nothing is deployed to a server.

Read before working: `README.md` (what it does) and `INSTALL.md` (setup and requirements).

## Repo map

| Path | What |
|---|---|
| `skylark/daemon/` | the service: dictation, conversations with the assistant, tray, routines |
| `skylark/speech/`, `skylark/voice/` | recording and Whisper; the assistant's speech |
| `skylark/input/`, `skylark/desktop/` | keys and typing; windows, screenshots, clicks, the overlay |
| `skylark/assistant/` | MCP tools and hooks for the assistant's turns in T3 Code |
| `skylark/settings/`, `skylark/setup/` | the settings window (QML); `install` and `doctor` |
| `skylark/languages/` | every text and spoken word that depends on the language |
| `assistant/` | instructions of the running voice assistant |
| `install/`, `docker/whisper/` | service, desktop files, requirements, Whisper image for AMD cards |
| `tests/` | unittest, Qt offscreen, made-up data only |

## Commands

```sh
uvx ruff format --check .
uvx ruff check .
python3 -m unittest discover tests
```

The tests need the packages from `skylark/setup/packages.py` (`bin/skylark install --system`). A single module:
`python3 -m unittest tests.test_daemon`.

## Rules

1. The repository is public: no private names, home paths, e-mails or host names in code, tests or commit messages.
2. Personal files (`assistant/*.local.md`, the user's config) stay out of git.
3. No comments or docstrings; names and small functions explain the code (`tests/test_style.py`).
4. Every text the user sees goes through `tr()` or `qsTr()` and has a Polish translation, with none left over
   (`tests/test_languages.py`).
5. Tests never move the real mouse or press real keys: someone may be using the desktop. Use `tests/fake_desktop.py`
   and `tests/running_daemon.py`.
6. The assistant works through T3 Code within the user's subscription: no API keys.

## Process

1. Read the module and its tests first; a bug gets its failing test first.
2. Run the three commands above. Try a change the user can see or hear on the running daemon; restart it only when
   `skylark status` shows that it neither records nor works.
3. Independent review of the diff, then a pull request from `agent/<topic>` that says how the change was checked.
   The user merges.
