from skylark import i18n


def tr(text: str, /, **values: object) -> str:
    return str(i18n.tr(text, **values))
