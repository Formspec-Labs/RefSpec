"""Search text rules, mirrored by app/src/text.ts and held together by text-cases.json."""

import re
import unicodedata

_APOSTROPHE = re.compile("['’ʼ`]")
_INITIALS = re.compile(r"(?<![^\W_])([^\W_])\.(?=[^\W_](?:\.|(?![^\W_])))")
_TOKEN = re.compile(r"[^\W_]+")


def tokens(text: str) -> list[str]:
    """Lowercase words without accents. "U.S.C." is one word, and so is "women's"."""
    folded = unicodedata.normalize("NFKD", text)
    folded = "".join(c for c in folded if not unicodedata.combining(c)).lower()
    folded = _INITIALS.sub(r"\1", _APOSTROPHE.sub("", folded))
    return _TOKEN.findall(folded)


def phrase(text: str) -> str:
    return " ".join(tokens(text))
