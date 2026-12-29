"""Search text rules, mirrored by app/src/text.ts and held together by text-cases.json."""

import re
import unicodedata
import zlib

_APOSTROPHE = re.compile("['’ʼ`]")
_INITIALS = re.compile(r"(?<![^\W_])([^\W_])\.(?=[^\W_](?:\.|(?![^\W_])))")
_TOKEN = re.compile(r"[^\W_]+")


def tokens(text: str) -> list[str]:
    """Lowercase words without accents. "U.S.C." is one word, and so is "women's"."""
    folded = unicodedata.normalize("NFKD", text)
    if not folded.isascii():
        folded = "".join(c for c in folded if not unicodedata.category(c).startswith("M"))
    folded = _INITIALS.sub(r"\1", _APOSTROPHE.sub("", folded.lower()))
    return _TOKEN.findall(folded)


def phrase(text: str) -> str:
    return " ".join(tokens(text))


def place(text: str) -> tuple[int, int]:
    """Where a text is filed: its hash, and the hash of its bytes in reverse.

    Of six million texts about 1,500 share the first with another text, which put strangers under "Exact matches".
    The two together are as good as one hash of 64 bits, and the browser needs only one function for both.
    """
    data = text.encode()
    return zlib.crc32(data), zlib.crc32(data[::-1])


def singular(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")) else word


def fold(text: str) -> str:
    """The form in which two names count as the same words: "Heart Attacks" and "heart attack"."""
    return " ".join(map(singular, tokens(text)))
