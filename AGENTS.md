# Skylark

`assistant/` instructs the running voice assistant; ignore this file when you are that assistant.

Done means `uvx ruff format --check .`, `uvx ruff check .` and `python3 -m unittest discover -s tests -t .` pass. To try a change
on the running daemon, use `skylark restart`: it waits until the user is done speaking.

Have the diff reviewed independently, then open a pull request from `agent/<topic>` that says how it was checked. The
user merges.
