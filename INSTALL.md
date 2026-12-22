# Installing Skylark (for an agent)

Talk to the user in their language. Every step may be repeated. When something fails, start with `skylark doctor`.

1. **Check** that `echo $XDG_CURRENT_DESKTOP $XDG_SESSION_TYPE` prints `KDE wayland`; nothing else works. Put the
   repository where it will stay (after moving it: `bin/skylark install --links`). It takes 4 GB of disk, 25 GB more
   for an AMD card, 5 GB more for NVIDIA.
2. **Ask** at once: which shortcuts (held while speaking; for example Meta+Alt+Space to dictate, Meta+Alt+N for a new
   command, Meta+Alt+M to continue), which language they speak if not the system's, whether Whisper may use the
   graphics card, and whether they want the assistant (it needs T3 Code with a provider signed in).
   **Tell** them that the assistant sees the screen, clicks, and searches browser bookmarks and history, and that
   `screen_share`, `browser_history` and `assistant_enabled` switch this off.
3. **Install** packages with `bin/skylark install --system` (asks for the password, without a terminal in a window) and
   links with `bin/skylark install --links`.
4. **Set** what differs from the defaults (`skylark get` lists everything):
   ```sh
   skylark set shortcut_dictate Meta+Alt+Space
   skylark set shortcut_new Meta+Alt+N
   skylark set shortcut_continue Meta+Alt+M
   skylark set language de
   skylark set assistant_enabled false
   ```
5. **Finish** with `skylark install`, or `skylark install --gpu` in the background (an AMD image takes 10 to 20 minutes).
6. **Provider** other than Claude: `skylark settings` → Assistant. It gets the desktop tools from T3 Code: in a T3 Code
   thread call `t3_mcp_server_update` with `name: "skylark"`, the `projectId` of `<repository>/assistant` and
   `server: {"command": "<repository>/bin/skylark", "args": ["mcp"]}`. "Stop" and corrections then arrive only with its
   next desktop tool, and its shell commands are not held back for a yes: tell the user.
7. **Describe the user** to the assistant in `assistant/CLAUDE.local.md`: language, monitors, browser, their T3 projects as
   they call them aloud. Ask, don't guess. Words Whisper should spell their way: `skylark set vocabulary '["GitHub"]'`.
8. **Verify**: no ✗ in `skylark doctor`; `skylark ask "what time is it"` answers aloud; `skylark ask "how many windows are
   open"` goes through T3 Code. Ask the user to dictate a sentence and to restart Firefox or Chrome once, so that buttons can
   be clicked by name.

Only on request: a Logitech button (`skylark mouse`, needs Solaar), `speak_replies always`, another `search_engine`,
`yt-dlp` for finding videos.

| Problem | Look at |
|---|---|
| the text doesn't appear | `/dev/uinput`: `skylark install --system`, then log in again |
| letters are missing | the keyboard layout must have the letters of the language |
| Whisper stays on the processor | the tray menu says why |
| the NVIDIA model doesn't start (untested on a real card) | `~/.local/state/skylark/worker-*.log`; `skylark set mode cpu` meanwhile |
| the assistant writes but doesn't speak or click | its desktop tools: step 5, or step 6 for another provider |
