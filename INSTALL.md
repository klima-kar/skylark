# Installing Skylark (for an agent)

`README.md` has the requirements and the commands; `skylark doctor` finds what is missing and prints the fix. Every step may
be repeated. Talk to the user in their language.

1. **Ask** at once: which shortcuts (held while speaking; for example Meta+Alt+Space to dictate, Meta+Alt+N for a new
   command, Meta+Alt+M to continue), which language they speak if not the system's, whether Whisper may use the
   graphics card, and whether they want the assistant (it needs T3 Code with a provider signed in).
   **Tell** them that the assistant sees the screen, clicks, and searches browser bookmarks and history, and that
   `screen_share`, `browser_history` and `assistant_enabled` switch this off.
2. **Install** with `bin/skylark install --system`, then `bin/skylark install --links`; `skylark set` what they answered
   (`skylark get` lists every setting); then `skylark install`, with `--gpu` in the background.
3. **Provider** other than Claude: `skylark settings` → Assistant. It gets the desktop tools from T3 Code: in a T3 Code
   thread call `t3_mcp_server_update` with `name: "skylark"`, the `projectId` of `<repository>/assistant` and
   `server: {"command": "<repository>/bin/skylark", "args": ["mcp"]}`. Tell the user what `skylark doctor` says about it.
4. **Describe the user** to the assistant in `assistant/CLAUDE.local.md`: language, monitors, browser, their T3 projects as
   they call them aloud. Ask, don't guess. Words Whisper should spell their way: `skylark set vocabulary '["GitHub"]'`.
5. **Verify**: no ✗ in `skylark doctor`; `skylark ask "how many windows are open"` answers aloud. Ask the user to dictate a
   sentence and to restart Firefox or Chrome once, so that buttons can be clicked by name.
