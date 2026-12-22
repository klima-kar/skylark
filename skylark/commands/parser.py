"""Simple commands understood on the spot, without a model: scrolling, windows, tabs, volume, media,
clicking a named button, timers. The answer comes as soon as Whisper is done.

``parse(text)`` returns ``{"do": name, ...}`` or None. Only a whole, plain sentence counts: one extra
clause, and the command goes to the assistant, who understands it properly. Whether the named window
or button exists is for the daemon to see; when it is not sure either, the command goes on as well.
"""

from __future__ import annotations

import re

from skylark.matching import fold

_FILLERS = {"no", "ok", "okej", "dobra", "dobrze", "hej", "prosze", "poprosze", "teraz", "wez", "mi", "moze", "asystencie",
            "please", "now", "hey", "okay", "just", "can", "could", "would", "you", "assistant"}
_UNITS = {
    "zero": 0, "jeden": 1, "jedna": 1, "jedno": 1, "jedynka": 1, "jedynke": 1, "dwa": 2, "dwie": 2, "dwojka": 2, "dwojke": 2,
    "trzy": 3, "trojka": 3, "trojke": 3, "cztery": 4, "czworka": 4, "czworke": 4, "piec": 5, "piatka": 5, "piatke": 5,
    "szesc": 6, "szostka": 6, "szostke": 6, "siedem": 7, "siodemka": 7, "siodemke": 7, "osiem": 8, "osemka": 8, "osemke": 8,
    "dziewiec": 9, "dziewiatka": 9, "dziewiatke": 9, "dziesiec": 10, "dziesiatka": 10, "jedenascie": 11, "dwanascie": 12,
    "trzynascie": 13, "czternascie": 14, "pietnascie": 15, "szesnascie": 16, "siedemnascie": 17, "osiemnascie": 18,
    "dziewietnascie": 19, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17,
    "eighteen": 18, "nineteen": 19,
}
_TENS = {"dwadziescia": 20, "trzydziesci": 30, "czterdziesci": 40, "piecdziesiat": 50, "szescdziesiat": 60,
         "siedemdziesiat": 70, "osiemdziesiat": 80, "dziewiecdziesiat": 90, "sto": 100, "twenty": 20, "thirty": 30,
         "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100}
_NUM = r"(\d+|[a-z]+(?: [a-z]+)?)"
_LEFT, _RIGHT = r"(?:lew(?:y|ym|ego|a|ej)|left)", r"(?:praw(?:y|ym|ego|a|ej)|right)"
_SCREEN = r"(?:ekran\w*|monitor\w*|screen|display)"
_ON = rf"(?:na|on|onto|to)(?: the)? (?:({_LEFT})|({_RIGHT})) {_SCREEN}"
_THIS = r"(?:to okno|okno|to|aktywne okno|(?:this|that|the|the current|the active) window|window|this|that|it)"


def number(text: str) -> int | None:
    """A spoken number below 200: "7", "siedem", "dwadzieścia pięć"."""
    t = [w for w in fold(text).split() if not w.startswith(("procent", "percent"))]
    if len(t) == 1 and t[0].isdigit():
        return int(t[0])
    total = 0
    for i, w in enumerate(t):
        if w in _TENS and (i == 0 or total == 100):
            total += _TENS[w]
        elif w in _UNITS and i == len(t) - 1:
            total += _UNITS[w]
        else:
            return None
    return total if t else None


def _tokens(text: str, tail: bool = False) -> tuple[list[str], list[str]]:
    """The words folded (lower case, no diacritics or punctuation) and as they were said, without
    filler words around them (``tail`` keeps those at the end: "kliknij Kup teraz")."""
    said = [w for w in re.split(r"[^\w%+]+", text) if re.search(r"[^\W_]|[%+]", w)]
    t = [re.sub(r"[^a-z0-9%+]", "", fold(w)) or "?" for w in said]
    a, b = 0, len(t)
    while a < b and t[a] in _FILLERS:
        a += 1
    while not tail and b > a and t[b - 1] in _FILLERS:
        b -= 1
    return t[a:b], said[a:b]


def plain(text: str) -> str:
    return " ".join(_tokens(text)[0])


def _side(m: re.Match, left: int) -> str | None:
    return "left" if m.group(left) else "right" if m.group(left + 1) else None


def _scroll(m: re.Match) -> dict:
    s = m.group(0)
    down = bool(re.search(r"\b(dol|dolu|nizej|down|lower)\b", s))
    n = 4 if re.search(r"\b(troche|troszke|kawalek|lekko|bit|little|slightly)\b", s) else 20 if re.search(
        r"\b(mocno|duzo|sporo|bardziej|daleko|lot|far|page)\b", s) else 8
    return {"do": "scroll", "amount": n if down else -n}


def _louder(m: re.Match, sign: int) -> dict | None:
    n = number(m.group(1)) if m.group(1) else 10
    return {"do": "volume", "delta": sign * n} if n and n <= 100 else None


def _seconds(count: str, unit: str) -> int | None:
    half = count in ("pol", "half", "half a", "half an")
    n = 0.5 if half else 1 if count in ("", "a", "an") else number(count)
    if n is None:
        return None
    return int(n * (1 if unit.startswith("sek") or unit.startswith("sec") else 3600 if unit[0] in "gh" else 60))


def _click(name: str, kind: str | None) -> dict:
    # English says what it is at the end: "the save button".
    if not kind and (m := re.fullmatch(r"(.+) (button|link|field|tab)", name)):
        name, kind = m.groups()
    return {"do": "click", "name": name} | ({"kind": _KINDS[kind]} if kind else {})


_TIME = r"(?:([a-z0-9]+(?: [a-z]+)?) )?(sekund\w*|minut\w*|godzin\w*|seconds?|minutes?|hours?)"
_SCROLL = r"(?:prze(?:win\w*|wij\w*|skrol\w*|scrol\w*)|scrol\w*|skrol\w*|zjedz|jedz|wjedz|go|move|page)"
_AMOUNT = r"(?:troche|troszke|kawalek|lekko|mocno|duzo|sporo|bardziej|daleko|slightly|further|far|(?:a )?(?:little|tiny) bit|a (?:bit|little|lot)(?: more| further)?)"

_KINDS = {"przycisk": "button", "button": "button", "link": "link", "pole": "field", "field": "field",
          "karte": "tab", "zakladke": "tab", "tab": "tab"}

_RULES: list[tuple[str, object]] = [
    # -- stopping the assistant
    (r"stop|stoj|przestan(?: mowic)?|zatrzymaj sie|przerwij(?: to)?|anuluj(?: to)?|wystarczy|cicho|cisza|niewazne|daj spokoj|zostaw to|"
     r"cancel(?: that| it)?|never ?mind|(?:be )?quiet|stop (?:it|that|talking|speaking)|shut up|(?:that s )?enough|forget it|leave it|abort", {"do": "stop"}),
    # -- scrolling where the pointer is
    (rf"(?:{_SCROLL} )?(?:strone )?(?:{_AMOUNT} )?(?:w dol|nizej|do dolu|down|lower|w gore|wyzej|do gory|up|higher)(?: {_AMOUNT})?", _scroll),
    (rf"(?:{_SCROLL} )?(?:strone )?(?:na (?:sam )?(?:dol|koniec)(?: strony)?|(?:all the way )?to the (?:bottom|end)(?: of the page)?|all the way down)", {"do": "scroll", "amount": 150}),
    (rf"(?:{_SCROLL} )?(?:strone )?(?:na (?:sam )?(?:gore|poczatek)(?: strony)?|(?:all the way )?to the (?:top|beginning|start)(?: of the page)?|all the way up)", {"do": "scroll", "amount": -150}),
    # -- the active window
    (rf"(?:zminimalizuj|schowaj|minimi[sz]e)(?: {_THIS})?|hide {_THIS}", {"do": "window", "query": "active", "action": "minimize"}),
    (rf"(?:zmaksymalizuj|powieksz|maximi[sz]e)(?: {_THIS})?", {"do": "window", "query": "active", "action": "maximize"}),
    (rf"(?:przywroc|restore)(?: {_THIS})", {"do": "window", "query": "active", "action": "restore"}),
    (r"(?:exit|leave|turn off|wyjdz z|wylacz) (?:the )?(?:full ?screen(?: mode)?|pelnego ekranu|pelny ekran|pelnoekranowy)",
     {"do": "window", "query": "active", "action": "restore"}),
    (rf"(?:na |wlacz )?(?:caly|pelny) ekran|(?:(?:make|put) {_THIS} |go |enter |turn on )?(?:in )?full ?screen(?: mode)?",
     {"do": "window", "query": "active", "action": "fullscreen"}),
    (rf"(?:zamknij|close) {_THIS}", {"do": "window", "query": "active", "action": "close"}),
    (rf"(?:{_THIS} )?na (?:({_LEFT})|({_RIGHT})) (?:polowe|polowie)(?: ekranu)?",
     lambda m: {"do": "window", "query": "active", "action": f"{_side(m, 1)}_half"}),
    (rf"(?:(?:put|move|snap) )?(?:{_THIS} )?(?:(?:to|on|onto|in) )?(?:the )?(?:({_LEFT})|({_RIGHT})) half(?: of the screen)?|"
     rf"snap (?:{_THIS} )?(?:to the )?(?:({_LEFT})|({_RIGHT}))",
     lambda m: {"do": "window", "query": "active", "action": f"{_side(m, 1) or _side(m, 3)}_half"}),
    # -- a window by name, to a monitor
    (rf"(?:przenies|przerzuc|przesun|daj|wrzuc|rzuc|move|put) (.+?) {_ON}(?: i (?:(?:z?maksymalizuj|powieksz)|na (?:caly|pelny) ekran)(?: \w+)?|"
     r" and (?:maximi[sz]e(?: it)?|make it full ?screen))?",
     lambda m: {"do": "window", "query": "active" if re.fullmatch(_THIS, m.group(1)) else m.group(1).removeprefix("the "),
                "action": "maximize" if re.search(r" (?:i|and) \w*(?:maksymalizuj|powieksz|maximi)", m.group(0)) else
                          "fullscreen" if re.search(r" i na | and make ", m.group(0)) else "move", "monitor": _side(m, 2)}),
    # -- browser tabs
    (r"(?:zamknij|close)(?: te| ta| the| this)? (?:karte|zakladke|tab)", {"do": "tab", "combo": "ctrl+w"}),
    (r"(?:otworz |open )?(?:a )?(?:nowa|nowe|new) (?:karte|karta|zakladke|zakladka|tab)", {"do": "tab", "combo": "ctrl+t"}),
    (r"(?:przywroc|otworz ponownie|reopen)(?: ostatnia| zamknieta| the| last| closed)* (?:karte|zakladke|tab)", {"do": "tab", "combo": "ctrl+shift+t"}),
    (r"(?:(?:go|switch) to )?(?:the )?(?:nastepna|kolejna|next) (?:karta|zakladka|tab)", {"do": "tab", "combo": "ctrl+tab"}),
    (r"(?:(?:go|switch) to )?(?:the )?(?:poprzednia|previous) (?:karta|zakladka|tab)", {"do": "tab", "combo": "ctrl+shift+tab"}),
    (r"(?:odswiez|przeladuj|refresh|reload)(?: strone| karte|(?: the| this)? page)?", {"do": "tab", "combo": "f5"}),
    (r"wstecz|(?:cofnij|wroc)(?: sie)? (?:strone|do poprzedniej strony|na poprzednia strone)|poprzednia strona|"
     r"(?:go )?back(?: (?:one|a) page| to the previous page)?|(?:the )?previous page",
     {"do": "tab", "combo": "alt+left"}),
    # -- sound and media
    (rf"(?:glosniej|podglosnij|podglos|zrob glosniej|(?:podnies|zwieksz) glosnosc|louder|volume up|make it louder|"
     rf"turn (?:it|(?:the )?(?:volume|sound)) up|turn up(?: the)? (?:volume|sound)|(?:raise|increase)(?: the)? volume)(?: (?:o|by) {_NUM} ?(?:%|procent\w*|percent)?)?",
     lambda m: _louder(m, 1)),
    (rf"(?:ciszej|scisz|przycisz|sciszej|zrob ciszej|(?:obniz|zmniejsz) glosnosc|quieter|softer|volume down|"
     rf"make it (?:quieter|softer)|turn (?:it|(?:the )?(?:volume|sound)) down|turn down(?: the)? (?:volume|sound)|"
     rf"(?:lower|decrease|reduce)(?: the)? volume)(?: (?:o|by) {_NUM} ?(?:%|procent\w*|percent)?)?",
     lambda m: _louder(m, -1)),
    (r"wycisz(?: dzwiek| komputer)?|wylacz dzwiek|mute(?: it| (?:the )?(?:sound|computer))?|turn (?:the sound off|off the sound)", {"do": "volume", "mute": True}),
    (r"wlacz dzwiek|odcisz|unmute(?: it| (?:the )?(?:sound|computer))?|turn (?:the sound (?:back )?on|on the sound)", {"do": "volume", "mute": False}),
    (rf"(?:ustaw |set )?(?:the )?(?:glosnosc|volume)(?: na| to)? {_NUM} ?(?:%|procent\w*|percent)?",
     lambda m: {"do": "volume", "level": n} if (n := number(m.group(1))) is not None and n <= 100 else None),
    (r"mow glosniej|(?:speak|talk) (?:louder|up)", {"do": "voice", "volume": 0.1}),
    (r"mow ciszej|(?:speak|talk) (?:quieter|softer|more quietly)", {"do": "voice", "volume": -0.1}),
    (r"mow szybciej|(?:speak|talk) faster", {"do": "voice", "speed": 0.25}),
    (r"mow wolniej|(?:speak|talk) (?:slower|more slowly)", {"do": "voice", "speed": -0.25}),
    (r"powtorz(?: to| jeszcze raz| to jeszcze raz| prosze)?|co powiedziales|"
     r"(?:say|repeat) (?:that|it)(?: again)?|repeat|what did you say", {"do": "repeat"}),
    (r"pauza|zapauzuj|(?:zatrzymaj|wstrzymaj|pause|stop)(?: ten| the| this)? ?(?:film|muzyke|odtwarzanie|piosenke|video|music|movie|song)|pause",
     {"do": "media", "what": "Pause"}),
    (r"wznow(?: film| muzyke| odtwarzanie)?|graj(?: dalej)?|odtwarzaj|pusc (?:dalej|muzyke)|"
     r"(?:resume|play|continue)(?: the)?(?: video| music| movie| song)?|keep playing",
     {"do": "media", "what": "Play"}),
    (r"(?:play )?(?:the )?(?:nastepn[ay]|kolejn[ay]|next) (?:utwor|piosenk[ae]|kawalek|track|song)|skip(?: this)?(?: song| track)?", {"do": "media", "what": "Next"}),
    (r"(?:play )?(?:the )?(?:poprzedni[a]?|previous) (?:utwor|piosenka|kawalek|track|song)", {"do": "media", "what": "Previous"}),
    # -- buttons by name or number
    (r"(?:pokaz|wyswietl|show)(?: me)?(?: the)? (?:numery|numerki|przyciski|etykiety|numbers|buttons|labels)", {"do": "numbers"}),
    (r"(?:schowaj|ukryj|wyczysc|hide)(?: the)? (?:numery|numerki|etykiety|rysunki|dymek|dymki|numbers|labels)|wyczysc ekran|clear the screen", {"do": "clear"}),
    (rf"(?:kliknij |nacisnij |wybierz |click |press )?(?:w |na |the )?(?:numer|number|numerek) {_NUM}",
     lambda m: {"do": "number", "n": n} if (n := number(m.group(1))) is not None else None),
    (r"(?:kliknij|kliknac|klik|nacisnij|wcisnij|click|press|tap|hit)(?: on)?(?: w| na)?(?: the)?(?: (przycisk|link|button|pole|karte|zakladke|field|tab))? (.+)",
     lambda m: _click(m.group(2), m.group(1))),
    # -- time
    (r"(?:ktora(?: jest)?(?: teraz)? godzina|ktora jest|what time is it|(?:what s|what is|tell me) the time)", {"do": "time"}),
    (r"(?:jaki (?:mamy |jest )?(?:dzis|dzisiaj)(?: mamy| jest)? dzien|jaka (?:jest )?(?:dzis |dzisiaj )?(?:jest )?data|"
     r"ktory (?:jest )?(?:dzis|dzisiaj)|(?:what|which) day is (?:it|today)|"
     r"(?:what s|what is) (?:the date|today s date)|what date is it)(?: today)?", {"do": "date"}),
    (rf"(?:ustaw |wlacz |set |start )?(?:a )?(?:minutnik|timer|stoper) (?:na |for )?{_TIME}|(?:set |start )?(?:(?:a|an) )?{_TIME} timer",
     lambda m: {"do": "remind", "seconds": s, "text": ""}
     if (s := _seconds(m.group(1) or m.group(3) or "", m.group(2) or m.group(4))) else None),
    (rf"przypomnij(?: mi)? za {_TIME}(?: (?:o tym )?(?:zeby|ze|o|aby)(?: mam)? (.+)| (.+))?",
     lambda m: {"do": "remind", "seconds": s, "text": m.group(3) or m.group(4) or ""}
     if (s := _seconds(m.group(1) or "", m.group(2))) else None),
    (rf"remind me in {_TIME}(?: (?:to|that|about) (.+))?",
     lambda m: {"do": "remind", "seconds": s, "text": m.group(3) or ""} if (s := _seconds(m.group(1) or "", m.group(2))) else None),
    (rf"remind me (?:to|that|about) (.+) in {_TIME}",
     lambda m: {"do": "remind", "seconds": s, "text": m.group(1)} if (s := _seconds(m.group(2) or "", m.group(3))) else None),
    # -- memory
    (r"(?:zapamietaj|zapisz sobie|remember)(?: sobie)? (?:ze|that) (.+)", lambda m: {"do": "remember", "text": m.group(1)}),
    (r"(?:zapamietaj|zapisz)(?: ten| te| to)? (?:uklad(?: okien)?|okna|ustawienie okien) jako (.+)",
     lambda m: {"do": "save_routine", "name": m.group(1)}),
    (r"(?:remember|save)(?: the| this| these)? (?:(?:window )?(?:layout|arrangement)|windows) as (.+)",
     lambda m: {"do": "save_routine", "name": m.group(1)}),
    # -- searching
    (r"search (?:on )?(?:youtube|you tube) for (.+)|(?:search for|find|look for) (.+) on (?:youtube|you tube)",
     lambda m: {"do": "search", "where": "youtube", "query": m.group(1) or m.group(2)}),
    (r"search (?:on )?(?:google|the web|the internet|online) for (.+)|(?:search for|look up) (.+) (?:on google|on the web|online)",
     lambda m: {"do": "search", "where": "web", "query": m.group(1) or m.group(2)}),
    (r"(?:wygoogluj|(?:wy|po)?szukaj w (?:google|googlach|googlu|internecie|sieci)|google) (.+)",
     lambda m: {"do": "search", "where": "web", "query": m.group(1)}),
    (r"(?:(?:wy|po)?szukaj|znajdz) na (?:youtube|you tube|jutubie|youtubie) (.+)",
     lambda m: {"do": "search", "where": "youtube", "query": m.group(1)}),
    # -- the rest
    (r"zablokuj (?:ekran|komputer)|lock (?:the |my )?(?:screen|computer)", {"do": "lock"}),
    (r"jeszcze(?: raz| troche)?|wiecej|(?:a (?:bit|little) )?more|again|once more|keep going", {"do": "again"}),
    # -- applications, windows, pages: last, these take any name
    (r"(?:zamknij|close)(?: the)? (.+?)(?: window)?", lambda m: {"do": "window", "query": m.group(1), "action": "close"}),
    (rf"(?:otworz|wlacz|uruchom|odpal|wejdz (?:na|do)|open(?: up)?|launch|start|go to|visit)(?: strone| aplikacje| program)?"
     rf"(?: the| my| a)?(?: page| website| site)? (.+?)(?: app| application| program| website| page)?(?: {_ON})?",
     lambda m: {"do": "open", "query": m.group(1), "monitor": _side(m, 2),
                "page": bool(re.match(r"wejdz|go to|visit|\w+ strone |open (?:the |my )?(?:page|website|site) |.* (?:website|page)$", m.group(0)))}),
    (rf"(?:pokaz|przelacz(?: sie)? na|przejdz (?:do|na)|wroc do|switch(?: back)? to|show(?: me)?|bring up)(?: okno| the| my)? (.+?)"
     rf"(?: window)?(?: {_ON})?",
     lambda m: {"do": "show", "query": m.group(1), "monitor": _side(m, 2)}),
]
_COMPILED = [(re.compile(p), make) for p, make in _RULES]
# A name that is really the rest of a sentence.
_CLAUSE = re.compile(r"\b(?:(?<= )(?:i|a)|oraz|potem|nastepnie|ale|zeby|jesli|gdy|jak|ktory|ktora|ktore|and|then|if|which|that|how|why|where|because|co|gdzie)\b")
_FREE_TEXT = {"remind", "search", "remember"}


def parse(text: str) -> dict | None:
    """The simple command in ``text``, or None."""
    whole, short = _parse(*_tokens(text, tail=True)), _parse(*_tokens(text))
    # Only a button may be called "Buy now"; after any other name "now" or "please" is just a word.
    return whole if whole and (whole["do"] == "click" or not short) else short


def _parse(folded: list[str], said: list[str]) -> dict | None:
    t = " ".join(folded)
    if not t or len(t) > 140:
        return None
    for rx, make in _COMPILED:
        m = rx.fullmatch(t)
        if not m:
            continue
        intent = dict(make) if isinstance(make, dict) else make(m)  # type: ignore[operator]
        if intent is None:
            continue
        name = intent.get("query") or intent.get("name") or ""
        if intent["do"] not in _FREE_TEXT and (_CLAUSE.search(name) or len(name.split()) > 5):
            return None
        for key in ("text", "query", "name"):  # as it was said, with its diacritics
            if (value := intent.get(key)) and value != "active":
                i = t.rindex(value)
                first = t[:i].count(" ")
                intent[key] = " ".join(said[first:first + len(value.split())])
        return intent
    return None


def same_name(query: str, name: str) -> bool:
    """Is ``name`` surely what was said? Stricter than match.score, but it knows endings:
    "firefoksa" is Firefox and "kalkulatora" is Kalkulator."""
    q = [w.replace("ks", "x") for w in fold(re.sub(r"[^\w ]", " ", query)).split()]
    n = [w.replace("ks", "x") for w in re.findall(r"[a-z0-9]+", fold(name))]
    if not q or not n:
        return False
    if "".join(q) == "".join(n):
        return True

    def same(a: str, b: str) -> bool:
        if a == b:
            return True
        k = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
        return k >= 4 and len(a) - k <= 3 and len(b) - k <= 2

    return all(any(same(w, x) for x in n) for w in q)
