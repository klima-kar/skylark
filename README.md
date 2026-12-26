<img src="assets/banner.svg" alt="Skylark" width="100%">

Voice dictation and a desktop assistant for KDE Plasma 6 on Wayland.

## What Skylark is

Hold a key or mouse button, speak, and let go. For dictation, Skylark transcribes your speech locally and types it where your cursor is. For a command, it sends what you said to an assistant running through [T3 Code](https://t3.codes), which takes a few seconds to work out what you want, act on your desktop, and answer aloud when needed. Only a bare "stop" acts at once.

Hold the dictation key and speak a paragraph to type it into any window. Or hold the assistant key and say "move Firefox to the left screen" or "remind me in twenty minutes to check the oven", and the assistant handles it for you.

## Features

### Dictation

- **Local speech recognition**: Runs on your processor or graphics card and types into the focused window using your active keyboard layout.
- **Types as you pause**: On a graphics card, finished phrases appear during pauses. When you hold a keyboard shortcut, typing waits until you let go.
- **Your words and language**: Add names, technical terms, or a short style example to guide spelling and punctuation. Dictate in any language Whisper supports; the interface is in English and Polish.

### Assistant

The assistant stays quiet when you can see the result on screen. It speaks aloud for answers, questions, problems, and background updates, or after every command if you prefer.

| You say | What happens |
|---|---|
| "Open my mail" | Finds the page in your saved addresses, bookmarks, or browser history and opens it in Firefox, Chrome, Chromium, Brave, Vivaldi, or Edge. |
| "Move Firefox to the left screen" | Launches or focuses installed apps and moves, tiles, maximizes, minimizes, restores, or closes windows across monitors. |
| "Click Save" | Finds buttons, links, tabs, menu items, and fields by their label and clicks them without a screenshot. Also types, scrolls, and presses shortcuts. |
| "What is this error about?" | Looks at the monitor under your pointer, answers aloud, and can draw temporary text bubbles, highlights, or arrows on screen. |
| "Quieter" or "Pause" | Changes system volume and mute, or pauses, resumes, and skips tracks in your media player or browser. |
| "Remind me in an hour to check the laundry" | Sets a timer or scheduled reminder that notifies you and speaks aloud even after the conversation ends. |
| "Remember that the server is called Atlas" | Saves a plain-sentence fact for future conversations alongside your own notes and named pages. |
| "Save the window layout as work" | Saves your open windows or a set of steps as a named routine you can replay by voice or from settings. |
| "Ask the backend project to check the failing tests" | Sends the task to a new or running T3 Code thread (including linked remote machines) and tells you aloud when a local thread finishes. |

### Safety and privacy

- **What stays on your computer**: Microphone audio, Whisper speech recognition, Piper's spoken voice, typing, and window control all run locally. Recordings are not saved unless you turn that on.
- **What goes to your model provider**: Assistant commands go through T3 Code to your signed-in provider, using your existing subscription without separate API keys. To carry out a command, the provider also receives what the tools return: window titles, names of buttons and fields, top bookmark or history matches, remembered facts, and screenshots, including a screenshot of the monitor under your pointer offered with each command.
- **When Skylark asks first**: Before actions that are hard to undo, Skylark asks aloud and on screen and waits for your yes. That covers clicking buttons such as Send, Post, Buy, Delete, Install, Restart, Merge, or Log out; pressing Enter in chat apps or on risky terminal commands; risky shortcuts; and (with Claude Code) risky shell commands or connected services that send or delete. Skylark refuses actions while the screen is locked and stops clicking if you move the mouse away.

You can switch parts of Skylark off in `skylark settings` or with `skylark set`:

| To switch off or adjust | Setting |
|---|---|
| The whole assistant (dictation only) | `assistant_enabled` |
| Screen viewing (or individual monitors) | `screen_share` (`desk_screens`) |
| Reading button and field names | `accessibility` |
| Searching browser bookmarks and history | `browser_history` |
| Spoken replies | `tts_enabled` |
| On-screen status bar | `hud` |
| Cancel countdown before sending a command | `assistant_confirm_seconds` |

## Requirements

Tested on **Fedora** with an **AMD GPU** (ROCm). NVIDIA GPU support is implemented, but **untested on a real card**.

### Required

| Requirement | Details |
|---|---|
| Operating system | Linux with a `systemd` user session and PipeWire |
| Desktop | KDE Plasma 6 on Wayland (`echo $XDG_CURRENT_DESKTOP $XDG_SESSION_TYPE` prints `KDE wayland`); X11 and other Wayland compositors do not work |
| Hardware | Microphone, about 4 GB of free disk space, and a CPU (a processor alone is enough; CPU transcription takes roughly 4 seconds per sentence) |
| Software | Python 3.12+, `uv`, write access to `/dev/uinput`, and a keyboard layout with the letters of your language |
| Assistant only | [T3 Code](https://t3.codes) (`t3` CLI) with a signed-in model provider; dictation works without it |

On Fedora, `bin/skylark install --system` installs `python3-pyqt6`, `python3-evdev`, `python3-numpy`, `python3-pillow`, `python3-gobject`, `at-spi2-core`, `qt6-qtdeclarative`, `layer-shell-qt`, `pipewire-utils`, `wl-clipboard`, `libnotify`, and `uv` (if `/dev/kfd` is present, also `moby-engine` unless `docker` is already installed, and, unless you can already use Docker, its service and your membership in the `docker` group, which works after the next login). On other distributions, install the matching packages yourself.

The default assistant provider is Claude Code (using the `claude` CLI to register desktop tools). Other providers in T3 Code work after adding the `skylark` MCP server in T3 Code, though without Claude Code hooks they do not pause shell commands for confirmation and receive "stop" or corrections only on their next desktop tool call.

### Optional

| Optional | What it adds |
|---|---|
| AMD GPU (ROCm, x86_64) | Faster Whisper and live typing through Docker and `/dev/kfd`; needs about 25 GB extra disk space |
| NVIDIA GPU (CUDA 12) | Faster Whisper through `nvidia-smi` and CUDA libraries; needs about 5 GB extra disk space (untested on a real card) |
| Solaar | Lets a Logitech mouse button trigger Skylark directly (`skylark mouse`); other mice can map side buttons in KDE System Settings -> Mouse |
| `yt-dlp` | Lets the assistant find a YouTube video or a channel's newest video before opening it |
| Spectacle | Fallback for screenshots if KWin ScreenShot2 is unavailable (usually preinstalled on KDE Plasma) |
| WirePlumber (`wpctl`) | System volume and mute control for the assistant (standard with PipeWire) |

### Whisper models

| Model | Download | VRAM | Default role |
|---|---|---|---|
| `large-v3-turbo` | 1.6 GB | 2.8 GB | CPU default, GPU fallback |
| `large-v3` | 3.1 GB | 5.4 GB | GPU default |
| `large-v2` | 3.1 GB | 5.4 GB | Optional |

In `auto` mode, Skylark leaves 1.5 GB of VRAM free and yields the card to games or other GPU jobs, falling back to a smaller model or the CPU. A game started through Steam gets the card at once; any other game gets it when the VRAM runs out.

## Install

Clone the repository where you want it to stay (if you move it later, run `bin/skylark install --links`):

```sh
git clone https://github.com/klima-kar/skylark.git
cd skylark
bin/skylark install --system   # Fedora packages and /dev/uinput access (asks for password)
bin/skylark install            # Whisper, Piper, links, T3 Code setup, and user service
skylark doctor                 # check setup and print fixes
```

Pass `--gpu` to `bin/skylark install` to add GPU Whisper (building the AMD ROCm image takes 10 to 20 minutes). Log out and back in if `/dev/uinput` access does not apply right away, and restart Firefox or Chrome once so button names work.

For step-by-step or agent-assisted setup, see [INSTALL.md](INSTALL.md). Run `skylark uninstall` to remove the service and links.

## First use and everyday use

Set shortcuts in `skylark settings` (Dictation) or with `skylark set shortcut_dictate`, `shortcut_new`, and `shortcut_continue`. By default you hold the keys while speaking; you can switch to start/stop tapping in settings.

With a Logitech mouse button connected through Solaar (`skylark mouse`), one button covers all three actions by default:

| Input | Action |
|---|---|
| Mouse button alone | Continue the last assistant conversation |
| `Shift` + mouse button | Start a new assistant conversation |
| `Ctrl` + mouse button | Dictate text at the cursor |

Modifier keys with the Solaar button and double-`Esc` stopping require read access to keyboard input devices. Without it, assign separate shortcuts for the assistant and say "stop" or run `skylark stop`.

- **Stop the assistant**: Say "stop", press `Esc` twice, run `skylark stop`, or use the tray menu.
- **Correct it while it works**: Hold the "continue" shortcut (or the mouse button alone) and speak. Skylark passes your correction into the running turn.

## Settings and troubleshooting

- Run `skylark settings` to configure shortcuts, language, vocabulary, models, assistant provider, voice, privacy toggles, saved pages, memory, and routines.
- Run `skylark get` and `skylark set <name> <value>` to inspect or change `~/.config/skylark/config.toml` from the terminal.
- Run `skylark doctor` to check packages, permissions, keyboard layout, models, service status, and T3 Code setup.
- Run `skylark status` or read logs with `journalctl --user -u skylark -f` and `~/.local/state/skylark/` (`skylark.log`, `worker-*.log`).

## Development

```sh
bin/verify        # style and tests, what CI runs
skylark restart   # waits until it neither records nor works
```

GitHub runs the same checks on every pull request. See [AGENTS.md](AGENTS.md) for how a change gets merged.

## License

Licensed under the GNU General Public License v3.0. See [LICENSE](LICENSE).
