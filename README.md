<img src="assets/logo.svg" width="96" align="left" alt="">

# Skylark

You speak, the computer types and does. Hold a shortcut, speak, let go: the text is typed at the
cursor, in any application, terminals included. A second shortcut is a command for the assistant, which opens pages,
handles windows, clicks and answers aloud.

Whisper runs locally, on the graphics card or the processor. The assistant works through [T3 Code](https://t3.codes),
within the subscription you already have (Claude, Codex and other providers), without API keys.

**To install it, give your agent [INSTALL.md](INSTALL.md).** It needs Fedora with KDE Plasma 6 on Wayland. Skylark is the
program's name; the command, the service and the folders are called `dyktafon`. [Po polsku](README.pl.md).

## Languages

- **The program** speaks English and Polish. It takes the system's language: Polish on a Polish system, English on every
  other. Another choice: settings → Start → Language (`ui_language`).
- **You** may speak any language Whisper knows. By default it is the program's; another one: settings → Dictation
  (`language`; `"auto"` lets Whisper guess). The style hints follow it.
- **The assistant's voice** follows the language you speak: Lessac for English, Justyna for Polish, and there are voices for
  German, Ukrainian, Czech, Spanish and French. A voice you pick yourself stays until you change the language you speak.
- **Simple commands** (below) are understood in English and Polish. In other languages the assistant does the same, a
  few seconds slower.
- **A new translation** is one file: copy `dyktafon/locale/pl.json` to `<code>.json`, translate the right-hand sides and set
  `"language"` to the language's own name. It shows up in the settings by itself.

## How it works

```
shortcut ─ KDE (KGlobalAccel) ─ daemon (tray)
                                 ├─ pw-record: the microphone
                                 ├─ Whisper worker: GPU (container or CUDA) or CPU (venv)
                                 └─ uinput: a virtual keyboard in your layout
```

- **Nothing is loaded by default.** The first press loads the model, ~3 s on the GPU and ~6 s on the CPU, while you speak.
- **The GPU when it is free:** there is VRAM for the model plus `gpu_reserve_gb`, no other process computes on ROCm (AMD:
  `/sys/class/kfd/kfd/proc`) and the lock file `gpu_lock` (if you set one) is free. Otherwise the CPU.
- **It gives way:** when something else starts computing on the GPU or VRAM runs short (a game), the model leaves the card
  within ~2 s. The next dictation runs on the CPU, and the model returns to the GPU by itself once it is free.
- **The best model that fits:** the GPU takes `gpu_model` (large-v3), and `gpu_fallback_model` (turbo) when there is no VRAM for
  it. The CPU runs `cpu_model` (turbo).
- **Phrase by phrase:** a pause of `phrase_pause_ms` (0.32 s) ends a phrase, which goes to Whisper and is typed at once. A
  phrase has at least ~1 s of speech and gets the earlier ones as context. Only on the GPU (`stream = "gpu"`): on the CPU one
  pass takes ~4 s, so there the text comes after you let go.
- **Recordings are not kept.** To tune the models on your own voice, `keep_clips = 40` leaves the last 40 in
  `~/.local/state/dyktafon/clips/`; `history.jsonl` names the file of each.
- **It frees the memory** after `idle_unload_minutes` (30) without dictation; 0 = never.
- **Against made-up text:** voice detection skips recordings without speech, and a list of known phrases drops "Thanks for
  watching" and the like.

Measured on one computer:

| | loading | a sentence |
|---|---|---|
| GPU, large-v3 (Radeon RX 9070, fp16; the default) | ~5 s, 5.4 GB VRAM | ~0.6–1.1 s |
| GPU, large-v3-turbo | ~3 s, 2.8 GB VRAM | ~0.3–0.4 s |
| CPU, large-v3-turbo (Ryzen 7 5800X3D, int8) | ~6 s | ~4–5 s |

In Polish large-v3 is clearly more accurate than turbo.

## The voice assistant

- **A new command** (`shortcut_new`): a new conversation (turquoise icon, three notes).
- **Continue** (`shortcut_continue`): the last one (blue icon, two notes): "do X", and a
  moment later "now the second step".

The text is not typed then. It goes to a project in T3 Code (the folder `asystent/` of this repo, `assistant_project`):

- **Provider and model:** any that is switched on in T3 Code; pick it in the settings (Assistant). The default is Claude
  Sonnet 5.6 with low effort. Claude has hooks, so "stop" and corrections work in the middle of a step, and dangerous shell
  commands wait for your yes. With the others "stop" arrives at their next desktop tool, and only their own permissions
  watch the shell.
- **What it does** (`asystent/CLAUDE.md`): simple things itself, harder ones through a stronger subagent. Work for a project
  goes to a thread of that project, new or already running, and its own thread is then settled.
- **Hints for Whisper of its own:** commands are short and without context, so they have `assistant_prompt` and
  `assistant_vocabulary`. The names from `[places]` are added by themselves.
- **Other machines** have to be linked in T3 (`t3 environment link`).
- **Without speaking:** `dyktafon ask "text"` (new) and `dyktafon ask -c "text"` (continue).

### Commands without a model

Skylark understands simple commands by itself and does them a fraction of a second after you let go. Only a whole, plain
sentence counts; a longer or uncertain one (no such window, several applications match) goes to the assistant.

| | examples |
|---|---|
| scrolling | "scroll down", "a little higher", "to the bottom", "more" |
| windows | "maximize", "full screen", "left half", "move Firefox to the right screen and maximize it", "close the calculator" |
| applications and pages | "open Steam", "show me the terminal", "go to YouTube", "google…", "search YouTube for…" |
| tabs | "new tab", "close the tab", "reopen the last tab", "next tab", "refresh", "back" |
| buttons | "click Sign in", "click the search field", "show numbers" and then "seven" |
| sound | "quieter", "volume 30 percent", "mute", "pause", "next song" |
| the assistant's voice | "speak slower", "speak louder", "say that again" |
| time | "what time is it", "set a timer for 5 minutes", "remind me in an hour to take the pizza out" |
| memory | "remember that the server is called Atlas", "save the window layout as work" and then "start work" |
| stopping | "stop", "that's enough", "cancel" |

- **Clicking by name** reads buttons, links and fields from the accessibility tree (AT-SPI), so it hits exactly and needs no
  screenshot. Skylark switches accessibility on in the session; **Firefox and Chrome need one restart afterwards**. Games and
  some applications don't describe their buttons: there the assistant clicks by coordinates.
- `quick_commands = false` sends everything to the assistant, `accessibility = false` stops reading the buttons.

### Stopping and correcting

- **"Stop"** or **Esc twice**: it falls silent, stops clicking and typing, and the turn ends at the next step. `dyktafon stop`
  and the tray menu do the same.
- **Shift + the button while it works** corrects the running command ("not this one, the other"): the assistant gets your
  words before its next step.
- **Move the mouse** and it stops clicking and leaves it to you.

### What you see and what you hear

A pill at the top of the screen shows what it heard, what it is doing and how it ended (`hud = false` hides it).

**It speaks only when it is worth it:** it answers a question, something failed, it needs a decision, or the result can't be
seen. "Make it full screen" is done in silence. Unless you ask for more ("read it to me", "explain"), it says at most 200
characters. A question is always answered aloud: if the assistant only writes the answer, the first paragraph is read.

- Piper reads on the CPU, starting in about 30 ms. Links, paths, ids and markdown are skipped.
- Pressing the button or a shortcut stops the reading.
- Voice, speed and loudness are in the settings (Voice); a new voice downloads itself there.

### Memory, routines and notifications

- **Memory:** "remember that…" adds a sentence to `asystent/MEMORY.local.md` (not in git). Every new conversation reads it.
- **Routines:** "remember this as my morning setup" keeps the steps or the window layout, and "morning setup" plays it.
  They are in `~/.config/dyktafon/routines.json`.
- **Reminders** survive a restart. They are spoken, and shown on the pill and in a notification.
- **Threads:** after sending work to a project, Skylark watches that thread and says when it finished, failed or waits for
  you. While you dictate or the screen is locked it holds this back. Only for threads on this computer.

### Eyes, pen and hands

- **It knows your pages.** "Go to…" looks the name up in `[places]`, then in bookmarks and history (`find_page`). It never
  guesses an address. It reads Firefox, Chrome, Chromium, Brave, Vivaldi and Edge (package, Flatpak or Snap), always from a
  copy; only the few best matches reach the model, and addresses with tokens are left out. `browser_history = false` turns it off.
- **It opens pages in your browser**: the default one, or `browser`.
- **It handles windows and applications** and reads their state afterwards, so it doesn't say "done" blindly.
- **It sees the screen.** When you give a command, the monitor under the pointer is captured and attached. The assistant opens
  the picture only if the command is about what is on it. `desk_screens` limits which monitors exist for it. Two monitors are
  called left and right, three left, middle and right.
- **It writes and draws on the screen**: bubbles, circles, boxes, arrows and any SVG ("draw a cat"). Clicks pass through.
- **It clicks and types** through uinput, with a mark where it clicks. A click waits until you let go of the mouse.
- **It asks first, and the code makes sure of it, not the model.** A click on a button that sends, buys, publishes or deletes,
  Enter in a messenger, a dangerous command in a terminal, and shell commands such as `rm`, `sudo` or `git push` are held
  until you say yes, in the notification or aloud. It doesn't ask when you named the button yourself ("click Send"). These are
  rules by name, in English and Polish (`gate.py`): they don't recognise a button without a name, so the assistant is told to
  ask as well.
- **On a locked screen** it doesn't click, type or take pictures.
- **"The assistant sees the screen"** in the tray turns the pictures off (`screen_share`). They are in
  `$XDG_RUNTIME_DIR/dyktafon/`, the last 12, until you log out. A picture the assistant looks at goes to the model like any message.

## The tray icon

A microphone with wings:

| icon | state |
|---|---|
| no dot | asleep, the model isn't loaded |
| pulsing orange dot | loading the model |
| green / blue dot | ready on the GPU / CPU |
| coral, wings beat with your voice | recording dictation |
| turquoise / blue, wings beat | recording a command: new / continued |
| violet with a turning arc | transcribing / typing |
| grey, crossed out | paused |
| red dot with an exclamation mark | an error (details in the notification and the log) |

Left click: start or stop dictating. Middle click: pause. The menu has the last dictations (a click copies one), typing the
last one again, stopping the assistant, repeating its answer, freeing the memory, three switches and the settings.

## Settings

"Settings…" in the tray, "Skylark" in the application menu, or `dyktafon settings`. A change works at once and is written to
`config.toml`, with your comments kept. All settings with comments: [config.example.toml](config.example.toml). After an edit
by hand: `dyktafon reload`. Names and terms Whisper should spell your way go into `vocabulary`; in our tests it helped more
than `hotwords`.

Your own names for pages win over bookmarks:

```toml
[places]
"Home Assistant" = "http://homeassistant.local:8123/"
```

**Your files stay out of git:** `config.toml`, `asystent/MEMORY.local.md` and `asystent/CLAUDE.local.md`. In the last one,
describe yourself to the assistant: language, monitors, projects and machines in T3, names Whisper gets wrong.

## Commands

```
dyktafon status                  # what it is doing; --json for details
dyktafon transcribe file.wav     # transcribe a file without typing (--assistant: as a command)
dyktafon settings                # the settings window
dyktafon doctor                  # what is missing and how to fix it (--json; exit code 1 = something is broken)
dyktafon get KEY | set KEY VALUE # one setting, at once
dyktafon fetch voice|whisper [NAME]   # download a voice or a model (no name: the list)
dyktafon mouse                   # optional: a Logitech button through Solaar
dyktafon toggle | cancel         # start/stop, cancel
dyktafon stop                    # stop the assistant: speech, clicking and its turn
dyktafon load gpu|cpu / unload   # load / free the model
dyktafon pause | reload | quit
systemctl --user restart dyktafon
journalctl --user -u dyktafon -f # the log (also ~/.local/state/dyktafon/dyktafon.log)
```

## Installation

Step by step, for an agent: [INSTALL.md](INSTALL.md). In short:

```
./install.sh --system    # packages and access to /dev/uinput (administrator's password)
./install.sh             # the rest: links, environments, models, voice, T3 project, service
./install.sh --gpu       # the same, and Whisper on the graphics card
./install.sh --links     # only the links (after moving the repo)
./install.sh --uninstall # remove the service and the links
```

It can be run any number of times. A file in the place of a link is kept as `*.bak`.

**Graphics card:** on AMD `--gpu` builds a podman image with ROCm (`docker/whisper`, ~22 GB), on NVIDIA it adds the CUDA
libraries to Whisper's environment. Nobody has tried the NVIDIA path on a real card yet.

## Optional

None of this is installed or set up unless you ask for it.

- **A mouse button.** On any mouse: System Settings → Mouse lets a side button press one of the shortcuts.
- **A Logitech mouse with [Solaar](https://github.com/pwr-Solaar/Solaar).** If you have Solaar, settings → Dictation can hand
  one button over to Skylark (or `dyktafon mouse`, which lists the buttons, and `dyktafon mouse connect MOUSE BUTTON`). One
  button is then enough for everything: alone it dictates, with **Ctrl** it starts a command and with **Shift** it continues
  one (`assistant_new_key`, `assistant_continue_key`). Your own Solaar rules stay, the old file is kept as `rules.yaml.bak`,
  and "Disconnect" gives the button back. It works while Solaar runs. Ctrl and Shift are read from the keyboard
  (`/dev/input`), only when you press and let go.
- **The assistant speaks after every command** (`speak_replies = "always"`), not only when you would miss something.
- **Another search engine** for "search the web for…" (`search_engine`): DuckDuckGo, Bing, Startpage, Ecosia, Kagi or an address.
- **yt-dlp**, if it is installed, lets the assistant find "the newest video of…" faster.

## Files

Everything written by hand is in this repo; outside are only links to it and things downloaded or generated.

| in the repo | what |
|---|---|
| `dyktafon/daemon.py`, `backend.py`, `gpu.py`, `worker.py`, `audio.py`, `shortcuts.py`, `mouse.py`, `keys.py`, `typer.py`, `layout.py` | the daemon: tray and sessions, Whisper on GPU/CPU, recording, shortcuts, the optional Logitech button, typing in the current keyboard layout |
| `quick.py`, `local.py`, `match.py`, `later.py`, `hud.py` | commands without a model, reminders, routines and watched threads, the pill |
| `desk.py`, `hands.py`, `a11y.py`, `gate.py`, `kwin.py`, `windows.py`, `browser.py`, `overlay.py` | the assistant's eyes, pen and hands, and what needs a yes |
| `mcp_server.py`, `hook.py`, `turns.py`, `t3.py` | the way between the assistant and the daemon |
| `tts.py`, `tts_worker.py`, `fetch.py`, `doctor.py`, `config.py`, `i18n.py` + `locale/`, `brand.py`, `icons.py` | voice, downloads, checks, settings, translations, name and logo |
| `dyktafon/settings/` | the settings window (`window.py` + `qml/`) |
| `asystent/` | the assistant's project: instructions (`CLAUDE.md`, `AGENTS.md` → the same) and permissions |
| `install/`, `docker/whisper/`, `install.sh` | the service, the menu entry, rules, requirements, the GPU image |
| `tests/` | `python3 -m unittest discover -s tests` |

| in the system | what |
|---|---|
| `~/.local/bin/dyktafon`, `~/.config/systemd/user/dyktafon.service`, `~/.local/share/applications/dyktafon.desktop`, `~/.local/share/icons/…/dyktafon.svg`, `~/.config/dyktafon/config.toml` | links into the repo |
| `~/.local/share/dyktafon/` | `venv` (Whisper), `tts/` (Piper and voices) |
| `~/.cache/dyktafon/models` | Whisper's models (`models_dir`) |
| `~/.local/state/dyktafon/` | history, recordings, logs, the last conversation, reminders |
| `$XDG_RUNTIME_DIR/dyktafon/` | the control socket and the pictures of the screen |
| `~/.claude.json` | the MCP server's registration for Claude Code (`claude mcp add`, local scope) |

## Limits

- The text is typed with the keys of the current keyboard layout. A character the layout doesn't have becomes the nearest one
  (`“”` → `"`, `…` → `...`, `ł` → `l`). New lines become spaces, so that a chat doesn't send the message.
- Windows, screenshots and the pointer's position work only in KDE (KWin).
