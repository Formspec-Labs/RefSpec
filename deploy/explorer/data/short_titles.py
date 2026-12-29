"""What the U.S. Code says each act may be cited as, and which part of its law the name covers.

The words come from the House's notes, as in 42 U.S.C. 4801: "Pub. L. 91-695, § 1, ..., provided: 'That this Act [enacting
this chapter] may be cited as the "Lead-Based Paint Poisoning Prevention Act"'". "This title" and "this subtitle" name
only that much of the law. A sentence whose reach is not printed is left out.
"""

import csv
import lzma
import re
from collections import Counter
from pathlib import Path

EVIDENCE = Path(__file__).resolve().parents[3] / "research/evidence/law-names-and-house-rules-2026-12-29"
SHORT_TITLES, CREDITS = EVIDENCE / "short-titles.tsv.xz", EVIDENCE / "credits.tsv.xz"

CREDIT = re.compile(
    r"(?:Added )?(?:Pub\. L\. (?P<public>\d+-\d+)|\w+\.? \d+, (?P<year>\d{4}), ch\. ?(?P<chapter>\d+))"
    r"(?P<part>[^§]*)(?:§§? ?(?P<section>[\w-]+))?"
)
# A law that passed other bills by reference prints the bill's own place in brackets: "§ 1(a)(9) [title I, § 108]".
# Each bill has a title I of its own, so the clause that passed it belongs to the place.
BILL = re.compile(r"(?P<clause>§ ?[\w()-]+)? ?\[(?P<part>[^\]§]*)§§? ?(?P<section>[\w-]+)")
# An act with no titles can have parts that number their sections anew, as the act of Aug. 11, 1916, does.
PART = re.compile(r"(?:div\. \w+, )?title [IVXL]+\b|div\. \w+|(?<=^, )pt\. [A-Z]+(?=, $)")

UNIT = r"(?P<unit>Act|title|division|subtitle|(?:sub)?[Pp]art|chapter|subchapter|section|joint resolution)"
ASIDE = r"(?P<aside>(?:,? as amended,?)? ?(?:\[[^\]]*(?:\[[^\]]*\][^\]]*)*\])?)"
SAYS = re.compile(r"\b(?:may|shall|is to|can)(?: also)? be (?:cited|referred to|known)(?: and cited)?(?: to)? as (?:the )?")
# "This title" inside a note's own brackets is the Code's title, so no bracket may close between those words and the name.
# Quotation marks inside the note's own are single, and a name can hold an apostrophe.
QUOTED = re.compile(rf"provided.*?\b(?<![IVX)] of )[Tt]his {UNIT}{ASIDE}(?: \(and [^‘“”]*?\))?[^\[\]‘“”]{{0,40}}? ?{SAYS.pattern}‘(?P<name>[^’]*(?:’(?!\.|,|”|$| or| and|;)[^’]*)*)’")
TOLD = re.compile(
    r"provided (?:in part )?that (?:such act|this Act|Pub\. L\. \d+-\d+|act \w+\.? \d+, \d{4}, ch\. \d+)\b[^“]*?"
    r"(?: (?:may|could|was to|shall))?(?: also)? be cited as (?:the )?“(?P<name>[^”]+)”",
    re.IGNORECASE,
)
# In the Code's own text the House turns "this Act" into "this chapter".
TEXT = re.compile(rf"\bThis {UNIT} {SAYS.pattern}[“\"](?P<name>[^”\"]+)[”\"]")
# A part of the law that PART does not know, such as a subtitle, or a bill in brackets.
INSIDE = re.compile(r"(?:Pub\. L\. \d+-\d+|Act .*?, ch\. \d+), (?!§|\w+\.? \d+, \d{4}|as )|[^“]*?§ ?[^“]*? ?\[[^“]*?\d{4}, \d+ Stat")
# A bill that one section of another bill passed: "[div. B, title I, § 125 [§ 1]]".
NESTED = re.compile(r"\[[^\]“]*§ ?[\w()-]+ ?\[§")
SHORT_TITLE = re.compile(r"^§+ ?\S+ Short title\b|\(\w\) ?Short title", re.IGNORECASE)
SPAN = re.compile(r"[(\[]§§ ?(\d+)\w?(?:-|, )(\d+)\w?[)\]]")
# The House sets right a law that names the wrong part: "This title [probably should be “subtitle”, meaning subtitle B ...",
# or "This title [probably means this subtitle, enacting ...".
MEANT = re.compile(r"\[probably (?:should be|means) [“‘]?(?:this )?(\w+)", re.IGNORECASE)
ADDED = re.compile(r", as added Pub\. L\. (\d+-\d+)")


def read_credit(credit):
    """(law, the title of the law, the section of the law), or None for the Revised Statutes and treaties."""
    # An act that went by its section number before says "formerly", and one renamed says "Formerly act July 1, 1944".
    own = re.split(r", as added |, formerly |, (?:\w+\.? \d+, \d{4}, )?\d+[A-Z]? Stat\. ", credit)[0]
    found = CREDIT.match(own)
    if not found:
        return None
    place = BILL.search(own) or found
    parts = [place["part"]] if place is found else [found["part"], (place["clause"] or "").replace("§ ", "§"), place["part"]]
    parts = [one if one.startswith("§") else one and (part := PART.search(one)) and part[0] for one in parts]
    return found["public"] or f"{found['year']}:{found['chapter']}", ", ".join(filter(None, parts)), place["section"] or ""


def read_note_credit(words, section_credit):
    """Read a short-title note's credit, supplying ``ch. N`` when it omits the chapter of the section's own act."""
    text = words.removeprefix("Act ")
    if credit := read_credit(text):
        return credit
    if (note := re.match(r"(\w+\.? \d+, \d{4}), (?=title )", text)) and (
        own := re.match(rf"{re.escape(note[1])}, (ch\. ?\d+), ", section_credit)
    ):
        return read_credit(f"{note[1]}, {own[1]}, {text[note.end() :]}")
    return None


def rows(path):
    with lzma.open(path, "rt", encoding="utf8") as file:
        yield from csv.DictReader(file, delimiter="\t", quoting=csv.QUOTE_NONE)


def number_of(section):
    return int(re.match(r"\d*", section)[0] or 0)


def hundred(part, number):
    """The sections that a title's numbers run over, as 301 to 399 for title III, or None in a law not numbered so.

    The credit of 16 U.S.C. 1455a prints "title II, § 306A" for a section of title III.
    """
    values = dict(zip("IVXL", (1, 5, 10, 50), strict=True))
    digits = [values[one] for one in part.rpartition(" ")[2]]
    title = sum(-one if one < after else one for one, after in zip(digits, [*digits[1:], 0], strict=True))
    return next(((title * size, title * size + size - 1) for size in (100, 1000) if number // size == title), None)


def tidy(name):
    name = name.replace("’", "'").replace("‘", "'").strip(" .,")
    return re.sub(r"^The |, as amended$| \d(?= Act$)", "", name)


def reach(unit, aside, part, section):
    """(title of the law, first and last section or None) that a name covers, or None where the words do not say."""
    number = number_of(section)
    if meant := MEANT.search(aside):
        unit = meant[1].lower()
    if unit in ("title", "division"):
        if unit == "division":
            # A bill can have divisions of its own: "div. B, § 1000(a)(7) [div. A, title VII, § 705]".
            inner = re.match(r".*div\. \w+", part)
            return (inner[0], None) if inner else None
        return (part, None) if "title" in part else None
    if unit in ("act", "joint resolution"):
        # Inside a division, "this Act" is the bill that the division once was. An act can also give its name in its last title.
        # So can a bill that the law passed by reference.
        if "§" in part or part.count("title") > 1:
            return re.sub(r", title \w+$", "", part), None
        return part if part.startswith(("div.", "pt.")) else "", None
    if span := SPAN.search(aside):
        return part, (int(span[1]), int(span[2]))
    return (part, (number, number)) if unit == "section" and number else None


def reused_titles():
    """(law, title) -> each section number -> the law that added it, for titles that Congress filled twice.

    Title IV of the Clean Air Act was noise pollution in 1970 and acid rain in 1990, and both have a § 402.
    """
    adders = {}
    for row in rows(CREDITS):
        credit, added = read_credit(row["first"]), ADDED.search(row["first"])
        if credit and added and "title" in credit[1]:
            adders.setdefault(credit[:2], {}).setdefault(credit[2], set()).add(added[1])
    return {place for place, sections in adders.items() if any(len(by) > 1 for by in sections.values())}


def read_short_titles():
    """law -> [(title of the law, first and last section or None, name, where the Code says so, the words)]."""
    credits = {(row["title"], row["section"].lower()): row["first"] for row in rows(CREDITS)}
    first = {}
    for credit in filter(None, map(read_credit, credits.values())):
        first[credit[:2]] = min(first.get(credit[:2], 10**6), number_of(credit[2]))
    found = {}
    for row in rows(SHORT_TITLES):
        words, place = row["words"].replace("–", "-"), f"{row['title']} U.S.C. {row['section']}"
        if row["place"] == "text":
            said = TEXT.search(words)
            credit = said and read_credit(credits.get((row["title"], row["section"].lower()), ""))
            if not credit:
                continue
            law, part, section = credit
            number = number_of(section)
            unit, titled = said["unit"], "title" in part
            within = INSIDE.match(re.sub(r"^(?!Pub)", "Act ", credits[row["title"], row["section"].lower()]))
            covers = None
            if titled and unit in ("title", "subchapter") and SHORT_TITLE.search(words):
                # In a law of several titles, "this subchapter" is one of them: title I of the Securities Act of 1933.
                covers = part, hundred(part, number)
            elif number == 1 and (part or not within):
                covers = part if part.startswith("pt.") else "", None
            elif titled and number == first[law, part] and unit != "part" and (span := hundred(part, number)):
                covers = part, span  # Section 601 names title VI, unless it says "this part".
        elif "short title" in row["place"].lower():
            credit = read_note_credit(words, credits.get((row["title"], row["section"].lower()), ""))
            said = QUOTED.search(words) or TOLD.search(words)
            if not credit or not said:
                continue
            groups = said.groupdict()
            unit = "section" if NESTED.search(words) else groups.get("unit", "Act").lower()
            covers = reach(unit, groups.get("aside") or "", *credit[1:])
            if covers and not covers[0] and INSIDE.match(words):
                covers = None
            law, place = credit[0], f"{place}, {row['place'].lower()} note"
        else:
            continue
        if covers:
            found.setdefault(law, []).append((*covers, tidy(said["name"]), place, words.replace("’", "'")))
    # Title III of Pub. L. 100-418 has four subtitles, and each goes by "this subchapter". None names the title.
    for law, names in found.items():
        shared = Counter((part, span) for part, span, _, place, _ in names if part and "note" not in place)
        found[law] = [one for one in names if "note" in one[3] or shared[one[:2]] < 2]
    return found
