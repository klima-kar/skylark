import re

_CODE_BLOCK = re.compile(r"```.*?```", re.DOTALL)
_LABELLED_LINK = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_ADDRESS = re.compile(r"https?://\S+")
_INLINE_CODE = re.compile(r"`([^`]*)`")
_LIST_OR_HEADING_MARK = re.compile(r"(?m)^\s*(?:[-*•]|\d+\.|#+)\s*")
_EMPHASIS_OR_TABLE = re.compile(r"[*_~|>#]")
_FILE_PATH = re.compile(r"(?:~|\.)?/(?:[\w.-]+/)+[\w.-]*")
_IDENTIFIER = re.compile(r"\b(?:mcp:)?[0-9a-f]{8}-[0-9a-f-]{27,}\b")
_WHITESPACE = re.compile(r"\s+")
_SPACE_BEFORE_PUNCTUATION = re.compile(r"\s+([,.;:!?])")
_ORPHANED_COMMA = re.compile(r",\s*(?=[,.;:!?])")

_REPLACEMENTS = (
    (_CODE_BLOCK, " "),
    (_LABELLED_LINK, r"\1"),
    (_ADDRESS, " "),
    (_INLINE_CODE, r"\1"),
    (_LIST_OR_HEADING_MARK, ""),
    (_EMPHASIS_OR_TABLE, ""),
    (_FILE_PATH, " "),
    (_IDENTIFIER, " "),
    (_WHITESPACE, " "),
    (_SPACE_BEFORE_PUNCTUATION, r"\1"),
    (_ORPHANED_COMMA, ""),
)

_PARAGRAPH_END = re.compile(r"\n\s*\n|(?m:^\s*---+\s*$)")
_SENTENCE_ENDS = (". ", "? ", "! ")


def plain_speech(text: str) -> str:
    for pattern, replacement in _REPLACEMENTS:
        text = pattern.sub(replacement, text)
    return text.strip()


def first_paragraph(text: str, limit: int = 260) -> str:
    paragraph = plain_speech(_PARAGRAPH_END.split(text.strip(), maxsplit=1)[0])
    if len(paragraph) <= limit:
        return paragraph
    beginning = paragraph[:limit]
    last_sentence_end = max(beginning.rfind(end) for end in _SENTENCE_ENDS)
    if last_sentence_end > limit // 4:
        return beginning[: last_sentence_end + 1]
    return beginning.rsplit(" ", 1)[0] + "…"
