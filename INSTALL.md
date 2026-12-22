# Installing Skylark (for an agent)

You are installing a voice dictation daemon and a voice assistant on the user's own computer. The
command, service and folders are called `dyktafon`; people see the name Skylark. Talk to the user in
their language. The program speaks English and Polish and takes the system's language (English when it is
any other); what they speak and the assistant's voice follow it until you set them.

Every step can be run again. `dyktafon doctor` tells what is still missing and how to fix it: when
something goes wrong, run it first.

## 0. Will it work here?

- **Fedora with KDE Plasma 6 on Wayland.** `echo $XDG_CURRENT_DESKTOP $XDG_SESSION_TYPE` must print
  `KDE wayland`. GNOME, X11 and others will not work: windows, screenshots and shortcuts go through KWin.
  Another distribution with Plasma 6: install the counterparts of `RPMS` and `COMMANDS` from
  `dyktafon/doctor.py` yourself and skip `--system`'s packages.
- **The keyboard layout must have the letters of the user's language.** The text is typed as key presses in
  the layout in use: with a plain US one, Polish "ą" comes out as "a" and Cyrillic not at all. `doctor` checks it.
- ~4 GB of disk for the CPU version; 25 GB more for an AMD card, ~5 GB more for NVIDIA.
- **The assistant (optional)** needs [T3 Code](https://t3.codes) with a provider signed in (Claude,
  Codex, ...). It uses that subscription; there is no API key anywhere. Dictation works without it.

Put the repo somewhere permanent before you start: everything is linked to it. After moving it, run
`./install.sh --links`.

## 1. Ask the user (all at once)

1. **Which shortcuts?** They are held while speaking. Default: Meta+Alt+Space dictates, Meta+Alt+N gives the
   assistant a new command, Meta+Alt+M continues. (A mouse button is an optional extra: section 6.)
2. **Which language do they speak**, if not the system's? The assistant answers in it, and there are voices for
   English, Polish, German, Ukrainian, Czech, Spanish and French. The instant commands that need no model
   ("scroll down") exist in English and Polish; in another language the assistant does them, a few seconds slower.
3. **Do they have an AMD or NVIDIA card**, and may the model use it? (~1 s per sentence instead of ~4 s;
   3–6 GB of VRAM while in use.) Check yourself: `/dev/kfd` exists (AMD), `nvidia-smi` runs (NVIDIA).
4. **Do they want the assistant?** With which provider and model? Default: Claude, Sonnet 5.6, low effort.

Tell them before you go on, and let them switch off what they don't want:

- the assistant can **see the screen and click**; screenshots go to the model they chose (`desk_enabled`);
- it finds their pages in the **bookmarks and history** of their browsers; the few best matches reach the model
  (`browser_history`);
- what the installer changes: Fedora packages (it lists them), a rule that lets their account type through
  `/dev/uinput`, a service that starts with the session, a project in T3 Code and, for Claude, the desktop tools'
  registration. `./install.sh --uninstall` takes it back.

## 2. Install

```sh
./install.sh --system    # packages, /dev/uinput; asks for the password (without a terminal: in a KDE window)
./install.sh --links     # the `dyktafon` command and config.toml
```

If `--system` says that access starts after the next login, finish the rest and ask the user to log out
and in once.

Settings that differ from the defaults go in before the main step, so that it downloads the right things:

```sh
dyktafon set ui_language en                   # the program's texts, when not the system's: en or pl
dyktafon set language de                      # what they speak, when not the same; "auto" guesses each time
dyktafon set prompt "Diktierter Text."        # a style hint in that language; only English and Polish have one built in
dyktafon set assistant_prompt "Ein Befehl für den Sprachassistenten."
dyktafon set tts_voice en_GB-alba-medium      # another voice than the language's default; names: dyktafon fetch voice
dyktafon set shortcut_dictate Meta+Alt+Space  # "" = none
dyktafon set assistant_enabled false          # dictation only
```

`~/.local/bin` missing from your PATH: call `~/.local/bin/dyktafon`.

Then:

```sh
./install.sh             # Whisper on the CPU, voice, models (1.6 GB), T3 project, service
./install.sh --gpu       # instead of the line above, when they have a card and want it (run it in the background)
```

## 3. Provider and model

List what T3 Code has: `dyktafon settings` → Assistant, or

```sh
python3 -I -c 'import sys; sys.path.insert(0, "."); from dyktafon import t3
for p in t3.providers(): print(p["id"], "ready" if p["ready"] else "not signed in", [m["id"] for m in p["models"]])'
dyktafon set assistant_provider codex
dyktafon set assistant_model <id from the list>
dyktafon set assistant_options '["reasoningEffort=low"]'   # the options' names differ per model; [] = the model's defaults
```

Fast and cheap is right here: it answers a spoken command. It passes harder work on by itself.

**Claude:** nothing more. `install.sh` registered the desktop tools with `claude mcp add`.

### Another provider than Claude

It gets the desktop tools from T3 Code, for the assistant's project only. Do this from a T3 Code thread
(if you are not running in one, ask the user to open a thread there and paste this section):

1. `t3_project_list`: find the project whose folder is `<repo>/asystent`.
2. `t3_mcp_server_update` with `name: "dyktafon"`, that `projectId` and
   `server: {"command": "/usr/bin/python3", "args": ["-I", "<repo>/dyktafon/mcp_server.py"]}`, with the full path.

Tell the user what is different: "stop" and corrections reach another provider only at its next desktop
tool, and its shell commands are not held back for a yes by Skylark. The provider's own permissions apply.

## 4. Tell the assistant who it works for

Fill in `asystent/CLAUDE.local.md` with the user: their language, monitors, browser, names the
dictation gets wrong, and a table of their T3 projects as they call them aloud (`t3_project_list`).
Ask, don't guess. Names and terms Whisper should spell their way go into `vocabulary`:
`dyktafon set vocabulary '["GitHub", "Kowalski"]'`.

## 5. Check

```sh
dyktafon doctor          # --json for you; exit code 1 = something is broken
```

Every ✗ must go; read each `!` to the user: it works, with that limit. Then, without typing into the
user's windows:

```sh
dyktafon transcribe some.wav                       # any WAV with speech: prints the text
dyktafon ask "what time is it"                     # answered aloud, without a model
dyktafon ask "tell me how many windows are open"   # goes through T3 Code (ask in the user's language)
```

Last, ask the user to hold the shortcut in a text field and say a sentence, and to restart Firefox or
Chrome once (buttons can then be clicked by name). Show them the tray icon and `dyktafon settings`.

## 6. Optional extras

Only what the user asks for; none is needed. Mention them in one sentence and leave it there.

- **A mouse button, any mouse:** System Settings → Mouse: a side button that presses one of the shortcuts.
- **A Logitech mouse through Solaar:** one button for dictation, and with Ctrl or Shift for the assistant. Only when they
  have such a mouse. Solaar not installed: ask before you install it (`sudo dnf install solaar`), it takes over the mouse's
  settings. `dyktafon mouse` lists the buttons, `dyktafon mouse connect '<mouse>' '<button>'` hands one over: it stops doing
  what it did, so let them choose. `dyktafon mouse disconnect` gives it back.
- **Speaking after every command:** `dyktafon set speak_replies always`.
- **Another search engine:** `dyktafon set search_engine duckduckgo` (names in `config.example.toml`).
- **yt-dlp:** the assistant finds the newest video of a channel faster. `sudo dnf install yt-dlp`.
- **Recordings for tuning:** `dyktafon set keep_clips 40`. None are kept otherwise.

## When it doesn't work

| What you see | What to do |
|---|---|
| anything | `dyktafon doctor`, then `journalctl --user -u dyktafon -n 50` |
| the shortcut does nothing | doctor names a shortcut another program holds: choose another in `dyktafon settings` |
| text doesn't appear | `/dev/uinput` is not writable: `./install.sh --system`, then log in again |
| accented letters come out plain or are missing | the keyboard layout doesn't have them: add one that does, in System Settings → Keyboard |
| it hears another language | `dyktafon get language`; "" follows the program's language |
| it doesn't hear anything | the microphone: settings → Dictation, there is a list of them |
| Whisper stays on the CPU | the tray menu gives the reason: too little free VRAM, a game, another GPU job |
| the NVIDIA model doesn't start | `~/.local/state/dyktafon/worker-*.log`; `dyktafon set mode cpu` keeps dictation working. This path was written without an NVIDIA card at hand: expect to look into it |
| the assistant doesn't answer | is T3 Code running and the provider signed in there? |
| the assistant writes but doesn't speak or click | its desktop tools are missing: step 3 |

## Remove

`./install.sh --uninstall` stops the service, removes the links and the registration, and lists what it
left (models, recordings, settings), for the user to decide.
