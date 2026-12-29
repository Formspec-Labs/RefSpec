"""Which of two subject headings is narrower, read from the subdivisions they print.

LCSH and FAST write a narrower subject by adding a subdivision: "Trees--Research" is narrower than "Trees". The Library
of Congress publishes most of its LCSH-to-FAST matches the other way round, with "Trees--Research" as the broader one.
The Atlas keeps those claims as published. A reader that names a direction takes it from here.
"""

SEPARATOR = "--"


def _parts(heading: str) -> list[str]:
    return [" ".join(part.split()).casefold() for part in heading.split(SEPARATOR)]


def _holds(longer: list[str], shorter: list[str]) -> bool:
    """Whether every part of the shorter heading is in the longer one, in the same order."""
    rest = iter(longer)
    return len(longer) > len(shorter) and all(part in rest for part in shorter)


def narrower_heading(one: str, other: str) -> str | None:
    """The heading that is the other one plus further parts, or None when the words do not settle it."""
    first, second = _parts(one), _parts(other)
    if _holds(first, second):
        return one
    return other if _holds(second, first) else None
