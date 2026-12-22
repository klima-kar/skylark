from typing import Any

from skylark.assistant.tools.exchange import Content, ask, with_screenshots
from skylark.assistant.tools.looking import LOOK_AFTER
from skylark.assistant.tools.parameters import Flag, Text, WholeNumber
from skylark.assistant.tools.tool import Effect, tool

TITLE_LENGTH = 100
ADDRESS_LENGTH = 300

_BROWSER = Text("Only if the user names one: firefox, chrome, chromium, brave, vivaldi or edge.")


@tool(
    "Open a page",
    "Open an address in a new tab of the user's browser, in front. Always use this instead of typing into "
    "the address bar. Only for an address from the user, find_page or a search: NEVER guess one.",
    Effect.CAN_BE_UNDONE,
    url=Text("Full http(s):// address.", required=True),
    browser=_BROWSER,
    **LOOK_AFTER,
)
def open_url(url: str, browser: str | None, **look: Any) -> Content:
    reply = ask({"cmd": "open_url", "url": url, "browser": browser, **look})
    note = f"\nNOTE: {reply['note']}" if reply.get("note") else ""
    return with_screenshots(f"ok, opened in {reply.get('browser', 'browser')}: {url}{note}", reply)


@tool(
    "Find the user's page",
    "Find one of the user's own pages by name ('Home Assistant', 'mail', 'the forum I read yesterday') in "
    "their saved addresses, bookmarks and history. Use it FIRST whenever they name a page or service "
    "without an address.",
    Effect.CAN_BE_UNDONE,
    query=Text("The name in a few words, as its title would say it.", required=True),
    open=Flag("Open the best match when it clearly wins.", default=False),
    limit=WholeNumber(default=5, minimum=1, maximum=20),
    browser=_BROWSER,
)
def find_page(query: str, open: bool, limit: int, browser: str | None) -> str:
    reply = ask({"cmd": "find_page", "query": query, "open": open, "limit": limit, "browser": browser})
    pages = reply.get("pages") or []
    if not pages:
        return (
            "nothing like that in the user's saved addresses, bookmarks or history. Try another name, "
            "search the web, or ask the user; do not guess an address"
        )
    return "\n".join([_outcome(reply.get("opened"), pages[0], open), *map(_page_line, pages)])


def _outcome(opened: dict[str, Any] | None, best: dict[str, Any], wanted_open: bool) -> str:
    if opened:
        return f"ok, opened in {opened['browser']}: {best['url'][:ADDRESS_LENGTH]}"
    return "not opened: no clear winner, pick one and call open_url" if wanted_open else "best first:"


def _page_line(page: dict[str, Any]) -> str:
    visits = f", {page['visits']} visits" if page.get("visits") else ""
    return f"- {page['title'][:TITLE_LENGTH]} | {page['url'][:ADDRESS_LENGTH]} | {page['source']}{visits}"
