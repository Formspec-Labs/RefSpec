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


def singular(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")) else word


def fold(text: str) -> str:
    """The form in which two names count as the same words: "Heart Attacks" and "heart attack"."""
    return " ".join(map(singular, tokens(text)))
