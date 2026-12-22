<img src="assets/logo.svg" width="96" align="left" alt="">

# Skylark

You talk, the computer types and does things. Hold a shortcut, speak, let go: the text appears at the cursor.
A second shortcut gives a command to an assistant that opens pages, handles windows, clicks and answers aloud.

Whisper and the voice run locally. The assistant works through [T3 Code](https://t3.codes) within a subscription
you already have, without API keys. Needs KDE Plasma 6 on Wayland; the installer knows Fedora.

## Install

```sh
bin/skylark install --system   # packages and access to /dev/uinput, asks for the password
bin/skylark install            # everything else; --gpu adds Whisper on the graphics card
skylark doctor                 # what is missing and how to fix it
```

To have an agent do it, give it [INSTALL.md](INSTALL.md). `skylark uninstall` takes it back.

## Use

| | |
|---|---|
| dictate, new command, continue the last one | the shortcuts from `skylark settings`, or a Logitech button through Solaar |
| with the mouse button | alone: goes on in the last conversation; Shift: a new one; Ctrl: dictates |
| commands | "scroll down", "open Steam", "click Save", "quieter", "remind me in an hour to…" |
| stop the assistant | "stop", or Esc twice |
| correct it while it works | hold the "continue" shortcut and speak |
| your own names for pages, memory, routines | settings → Memory; "remember that…", "save the window layout as work" |

The assistant sees the monitor under the pointer when you give a command. Skylark itself asks before a click, an Enter
or a shell command that sends, buys or deletes. It is silent when you can see the result.

English and Polish follow the system's language; you may speak any language Whisper knows.
A new translation is a folder in `skylark/languages/`.

## Develop

| | |
|---|---|
| `skylark/daemon` | puts everything together: dictation, assistant, tray, control socket |
| `skylark/speech`, `voice`, `input` | Whisper, Piper, typing and shortcuts |
| `skylark/desktop`, `assistant` | the screen and windows, MCP tools and T3 Code |
| `skylark/settings`, `setup`, `languages` | the window, installer and doctor, translations |
| `assistant/` | the project in which T3 Code runs the voice assistant |

```sh
python3 -m unittest discover -s tests
uvx ruff check && uvx ruff format --check
systemctl --user restart skylark; journalctl --user -u skylark -f
```

The code has no comments, and a test keeps it so. If something needs one, make the code clearer.

## License

[GPL-3.0](LICENSE)
