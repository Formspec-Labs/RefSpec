"""Read what RefSpec holds outside the Atlas: legal authorities, orders, forms and county changes."""

import bz2
import json
import re
import sys
from collections import Counter
from csv import DictReader
from urllib.parse import urlsplit

from cfr import INDEX, PARTS, REUSED, SUBJECTS, read_rows
from pages import Pages
from read import HERE, ROOT, law_address, section_order, sections_between, slug
from spicy_docs_citations.executive_orders import find_executive_order_citations

sys.path.insert(0, str(ROOT / "src"))
from refspec.atlas.county_succession import read_county_view
from refspec.registry.cfr_authority_notes import note_body, read_note_citations
from refspec.registry.citation_grammar import parse_authority_citation
from refspec.registry.executive_orders import executive_orders, order_changes, orders_ended
from refspec.registry.omb_inventory import (
    AGENCY_REPORT_DATE,
    HISTORICAL_REPORT_DATE,
    HISTORICAL_RESOURCE,
    RESOURCE,
    agency_codes,
)
from refspec.registry.omb_inventory import REPORT_DATE as HELD_ON
from refspec.registry.usc_section_oracle import UscSectionOracle, normalize_section

ORDERS = ROOT / "research/evidence/eo-roster-2026-08-31/derived"
ARCHIVES_DATE = "2026-12-27"
RUNS = "Office of Information and Regulatory Affairs"
STARTS = "The number starts with this agency's code. Another agency may have taken the form over before or since."
MATCHED = "RefSpec, one reader"
COUNTIES = ROOT / "research/evidence/county-succession-2026-12-20/sources.json"
HISTORY = ROOT / "src/refspec/resources/agency_history"
PACKAGE = ROOT / "src/refspec"


def read_orders(records, sources):
    """Every order that a government source confirms, and which later order changed or ended which.

    Official title tables start in 1937. An older order has only its number, so a change to one that no roster names is
    left out.
    """
    titled = executive_orders()
    with (ORDERS / "roster.csv").open() as file:
        numbers = {row["eo_number"] for row in DictReader(file)} | set(titled)
    for number in sorted(numbers, key=section_order):
        order = titled.get(number)
        name = f"Executive Order {number}"
        row = records.add("eo", number, order.title if order else name, code=f"E.O. {number}")
        row["also"] = [name, f"EO {number}"]
        if order:
            row["uri"] = order.url
            row["x"] = {"signed": order.signed, "president": order.president, "cite": order.cite}
    source = sources[("stated", "Office of the Federal Register", ARCHIVES_DATE)]
    enders = Counter()
    for link in order_changes():
        new, old = (records.keys.get(f"eo/{number}") for number in (link.later, link.earlier))
        if new is None or old is None:
            continue
        records.edges.append((new, old, link.change, f"{link.change}by", source))
        if link.change == "ended":
            enders[link.earlier] += 1
    for number in orders_ended():
        if row := records.at(f"eo/{number}"):
            # Four later orders each replaced order 6910 for one place. An order this old has no note of its own to say
            # when the last of it went.
            part = enders[number] > 1 and not row.get("uri")
            row["status"] = "Revoked or replaced, at least in part" if part else "Revoked or replaced"


# The eCFR sets the letters l, o and i of a section number in italics, which leaves "78 o -4" for 78o-4.
APART = re.compile(r"(?<=\d) ?((?:[ilo]{1,2}|[ax](?=-\d)))(?![a-z])(?: ?- ?(?=\d))?(?: (?=\())?", re.IGNORECASE)
CODE = re.compile(r"\b(\d+)\s*(App\.?\s*)?U\.?\s?S\.?\s?C\b(\.?\s+App\b\.?)?", re.IGNORECASE)
CHAPTER = re.compile(r"\.?\s*(?:Subtitle [IVX]+ and )?(?:chapters?\b|chs?\.)\s*(\d+[a-z]*)", re.IGNORECASE)
WHOLE_CHAPTERS = re.compile(rf"{CODE.pattern}{CHAPTER.pattern}(?:(?:,? and |, )\d+[a-z]*\b(?! U))*", re.IGNORECASE)
ASIDE = re.compile(r"\((?![^()]*U\.?\s?S\.?\s?C)[^()]*\)", re.IGNORECASE)
ELSEWHERE = re.compile(
    r"\bPub\b|Public|\bStat\.|\bFR\b|\bF\.\s?R|\bCFR|Order|\bE\.\s?O|\bL\.|\bsecs?\.|\bsections?\b|\bAct\b|Plan|Title|\bparts?\b|D\.C|Appendix",
    re.IGNORECASE,
)
LEADING_SEC = re.compile(r"\.?\s*(?:secs?\.|sections?)\s+", re.IGNORECASE)
ACT_SECTION_CLAUSE = re.compile(r"\bsecs?\.", re.IGNORECASE)
TRAILING_ACT_SEC = re.compile(r"(^\.?\s*\d+[A-Za-z0-9-]*\s*),\s*(?:and\s+)?\d+[A-Za-z]*\s*,\s*$")
NEXT_OPENS = re.compile(r"\)[^)]*\(\s*$")
HYPHEN_RANGE = re.compile(r"\b(\d+[A-Za-z]+)-(\d+[A-Za-z]+-\d+[A-Za-z]*)\b")
# 45 CFR 148 prints 42 U.S.C. 300gg-92 as "300-gg92", and 24 CFR 267 prints 15 U.S.C. 78o-11 as "78-o-11".
MOVED_HYPHEN = re.compile(r"\b(\d+)-([a-z]{1,2})-?(\d+)\b")
# 26 CFR 1 prints "42 U.S.C.4332".
GLUED_CODE = re.compile(r"(\bU\.\s?S\.\s?C\.)(?=\d)")
# 15 CFR 291 prints "15 U.S.C. § 272(b)(1) and (c)(3) and § 2781". Guard dotted CFR sections like "§ 102.119".
SECOND_SIGN = re.compile(r"(\bU\.S\.C\.[^;A-Z]*?(?:,| and) )§+\s*(?=\d+(?!\d|\.\d))")
# 36 CFR 79 prints "16 U.S.C. 470aa-mm", for sections 470aa to 470mm.
LETTER_RANGE = re.compile(r"\b(\d+)([a-z]{1,3})-([a-z]{1,3}(?:-\d+)?)\b")
# 50 CFR 12 prints 16 U.S.C. 742j-1 as "742j-l", with a letter l, and 50 CFR 10 prints "742a-j-l".
# 17 CFR 240 prints "secs. 12, 15 U.S.C. 781", with a digit 1, for section 12 of the Securities Exchange Act, 78l.
DIGIT_ONE = re.compile(r"(?<=\bsecs\. 12, 15 U\.S\.C\. )781\b")
LETTER_L = re.compile(r"\b(\d+[a-z]{1,3}(?:-[a-z]{1,3})?)-l([a-z]?)\b")
PAREN_NOTE = re.compile(r"\(\s*notes?\s*\)", re.IGNORECASE)
GLUED_NOTE = re.compile(r"(?<=\d)nt\b", re.IGNORECASE)
# 14 CFR 121 cites the note preceding 42301, then resumes the list at 44101.
NOTE_CREDIT = re.compile(r", \d{5} preceding note added by Pub\. L\. \d+-\d+, sec\. \d+, \d+ Stat\. \d+(?=, \d{5}\b)")
# In 22 CFR 51 the pair "214, 214a" resumes the section list after a parenthetical credit.
# The shared reader skips the first number after a semicolon. Leave unrelated semicolons alone.
RESUMED_PAIR = re.compile(r"\);(?= (\d+), \1a, )")


def closed_up(text):
    return APART.sub(lambda m: m[1] + ("-" if "-" in m[0] else ""), text)


def normalize_authority_text(text):
    text = LETTER_L.sub(r"\1-1\2", DIGIT_ONE.sub("78l", text))
    text = LETTER_RANGE.sub(r"\1\2 to \1\3", text)
    text = GLUED_CODE.sub(r"\1 ", text)
    while (cleaned := SECOND_SIGN.sub(r"\1", text)) != text:
        text = cleaned
    return HYPHEN_RANGE.sub(r"\1 to \2", closed_up(MOVED_HYPHEN.sub(r"\1\2-\3", text)))


def note_only_usc(text):
    """U.S.C. identities cited only as a note (e.g. "28 U.S.C. 2461 note", "42 U.S.C. 1320d-2(note)")."""
    body = GLUED_NOTE.sub(" note", PAREN_NOTE.sub(" note", note_body(text)))
    cited, noted = set(), set()
    for parsed in parse_authority_citation(body):
        if parsed.authority_type != "usc" or parsed.usc_title is None:
            continue
        section = normalize_section(parsed.usc_section)
        if not section:
            continue
        ident = f"{int(parsed.usc_title)}{'A' if parsed.usc_appendix else ''}:{section}"
        (noted if parsed.usc_note else cited).add(ident)
    return noted - cited


def code_lists(text):
    """Title -> the runs of section numbers printed right after it. A run ends where the note turns to anything else.

    Without this, a page of the Statutes at Large, a Secretary's Order such as 9-83 or a section of an act
    reads as a section of the last title named.
    """
    # Strip subsection markers first, then the surrounding credit (e.g. "Sec. 1000(a)(7)" in 22 CFR 51).
    # A parenthesis containing another U.S.C. title must retain that title.
    text = ASIDE.sub(" ", ASIDE.sub(" ", NOTE_CREDIT.sub("", text)))
    heads = list(CODE.finditer(text))
    ends = [head.start() for head in heads[1:]] + [len(text)]
    runs = {}
    for head, end in zip(heads, ends, strict=False):
        run = text[head.end() : end]
        title = head[1] + ("A" if head[2] or head[3] else "")
        if CHAPTER.match(run):
            continue
        # Allow a leading section keyword immediately after "U.S.C." (e.g. "31 U.S.C. Sec. 1111" in 5 CFR 1320).
        lead = LEADING_SEC.match(run)
        turn = ELSEWHERE.search(run, lead.end() if lead else 0)
        piece = run[: turn.start()] if turn else run
        # Drop interleaved act section numbers before the next U.S.C. head or Pub. L. inside a "secs." clause (17 CFR 240).
        clause_start = max(text.rfind(";", 0, head.start()) + 1, text.rfind("Section ", 0, head.start()), 0)
        at_next = (not turn and end < len(text)) or (
            turn is not None and bool(re.match(r"Pub(?:lic|\b)", run[turn.start() :], re.IGNORECASE))
        )
        if at_next and ACT_SECTION_CLAUSE.search(text[clause_start : head.start()]):
            piece = TRAILING_ACT_SEC.sub(r"\1", piece)
        # "secs. 1408 (6 U.S.C. 1137), 1501 (6 U.S.C. 1151)" in 49 CFR 1500: the number between the two parentheses is
        # the act's own section. Asides are gone by now, so a ")" left here closes the one that the title stands in.
        if NEXT_OPENS.search(piece):
            piece = piece.partition(")")[0]
        runs.setdefault(title, []).append(piece)
    return runs


def cited_orders(text):
    """The numbers of the executive orders that a note cites. 29 CFR 70 prints "Executive Order. 12,600"."""
    text = text.replace("Executive Order.", "Executive Order")
    return {order.number for order in find_executive_order_citations(text, authority_field=True)}


def in_run(citation, runs):
    title, _, section = citation.identity.partition(":")
    word = re.compile(rf"(?<![\w.-]){re.escape(section)}(?!\w)", re.IGNORECASE)
    return any(word.search(run) for run in runs.get(title, ()))


# The sealed Table III index retains the year and chapter but omits <public-law>. These pairs come
# from congress + <public-law> and search-key on the same <act> in fulldump@119-73.xml (ACTS/receipt.json).
# Exclude contradictory citations: 7 CFR 630's page is from 1936, not PL 75-430, and 45 CFR 51's
# Immigration and Nationality Act is not PL 82-114. A chapter number alone is never a law number.
EARLY_LAWS = {
    "59-209": "1906:3060", "59-321": "1906:3572", "64-260": "1916:451", "66-280": "1920:285",
    "67-34": "1921:42", "71-780": "1931:374", "72-231": "1932:333", "73-121": "1934:55",
    "73-397": "1934:590", "74-46": "1935:85", "74-816": "1936:831", "74-835": "1936:858",
    "75-718": "1938:676", "76-238": "1939:387", "78-410": "1944:373", "78-534": "1944:665",
    "79-572": "1946:709", "79-706": "1946:933", "80-336": "1947:458", "80-566": "1948:359",
    "80-896": "1948:826", "81-152": "1949:288", "81-193": "1949:372", "81-226": "1949:425",
    "81-516": "1950:188", "82-414": "1952:477", "83-88": "1953:164", "83-565": "1954:655",
    "83-566": "1954:656", "83-703": "1954:1073", "84-188": "1955:423", "84-592": "1956:400",
    "84-627": "1956:462", "84-930": "1956:890", "84-959": "1956:930", "84-1021": "1956:1030",
}  # fmt: skip


def title_citations(text, records):
    """Cite the title at the stated scope. Chapter and former appendix numbers are not main-text sections."""
    for head in CODE.finditer(text):
        title = records.keys.get(f"usc-title/{head[1]}")
        if title is None:
            continue
        if head[2] or head[3]:
            yield title, "The note cites the appendix to this title."
        elif (chapter := CHAPTER.match(text, head.end())) and (
            chapter[1].lower() in records.rows[title]["x"]["chapters"]
        ):
            yield title, "The note cites a chapter of this title."


# How a law came to be linked when its number is not in the note, or not right there.
BY_PAGE = "The note cites a page of the Statutes at Large that this law is printed on."
BETWEEN = "The note cites a range of sections, and this one is between its ends."
MISPRINT = "The note misprints this law's number. The page it cites is where this law begins."


def cited_acts(cited):
    """The acts that the cited Code sections are part of, each with those sections. The most cited comes first."""
    acts = {}
    for section in cited:
        if of := section["x"].get("of"):
            law, name, also, _, within = of
            acts.setdefault((law, name), [law, name, also, [], within])[3].append(section["local"])
    return sorted(acts.values(), key=lambda act: -len(act[3]))


# What a note says around its citations. Any other word left over once the linked citations are taken out names something.
PLAIN_WORDS = re.compile(
    r"a|added|also|amended|an|and|apr|april|are|as|at|aug|august|by|dec|december|et|feb|"
    r"february|for|from|has|have|in|is|issued|its|jan|january|jul|july|jun|june|mar|march|may|"
    r"noted|nov|november|oct|october|of|on|or|otherwise|part|parts|pub|sec|secs|section|"
    r"sections|sep|sept|september|seq|sequence|stat|subpart|subparts|the|therein|through|thru|to|"
    r"under|unless|us|usc|v"
)
DATED = r"[\s,()]*(?:[A-Z][a-z]+\.? \d{1,2}, \d{4})?[\s,()]*"
ORDER = re.compile(
    rf"\b(?:E\.\s?O\.?|Executive Orders?\.?)\s*(?:Nos?\.)?\s*\d[\d,]*(?:{DATED}\d+ FR [\d,]+)?"
    rf"(?:{DATED}3 CFR,?[^;A-Z]*Comp\.?(?:, ?pp?\. ?[\d-]+)?)?",
    re.IGNORECASE,
)
PUBLIC_LAW = re.compile(r"\b(?:Pub(?:\.|lic) ?L(?:\.|aw)?s?|P\.\s?L\.)(?: Nos?\.)?\s*\d+[-–]\d+", re.IGNORECASE)
STATUTE = re.compile(r"\b\d+[A-Z]? Stat\b\.?", re.IGNORECASE)


# Things that a note can cite and that no list here holds.
UNHELD = re.compile(
    r"\b(?:reorg(?:anization|\.)? plan|delegation|proclamation|proc\.|memorandum|directive|circular|treaty|convention|"
    r"protocol|R\.\s?S\.|U\.S\.T\.|D\.C\. Code|(?:department(?:al)?|secretary(?:['’]s)?(?: of labor['’]s)?|agency) orders?)|"
    r"\b(?!3 CFR)\d+ CFR\b",
    re.IGNORECASE,
)
AMENDMENT_LINK = re.compile(r"Links? to an? (?:amendment|delay)[^;]*?\d+ FR \d+(?:, \w+\.? \d+, \d{4})?", re.IGNORECASE)


# 12 CFR 351 prints "12 U.S.C. 1851; 1811 et seq.", and the shared reader skips a number right after a semicolon.
RESUMED = re.compile(r";\s*(?:and\s+)?(\d+[a-z]*(?:-\d+[a-z]*)?)(?![\w-])(?!\s*(?:U\.?\s?S|Stat|C\.?F\.?R|F\.?R))", re.IGNORECASE)

# 36 CFR 73 prints "16 U.S.C. 470a-1, a-2, d", and no reader here turns a letter alone into a section.
LETTERS = re.compile(r"\bU\.S\.C\.[^;.]*?\d[a-z]*(?:-\d+)?(?:, and |, | and )(?!et\b|ch\b|pt\b)[a-z]{1,2}(?:-\d+)?(?=[,;.]|\sand\s|\s*$)")
SECTION_NUMBER = re.compile(r"(?<![\w.-])\d+[a-z]*(?:-\d+[a-z]*)*(?![\w-]|\.\d)")


def _section_token_linked(number, sections):
    """True when a section number, or both endpoints of a hyphenated range, is in `sections`."""
    if number in sections:
        return True
    parts = number.split("-")
    for i in range(1, len(parts)):
        start, end = "-".join(parts[:i]), "-".join(parts[i:])
        if start.isdigit() and end.isdigit():
            # Expand abbreviated numeric range ends such as "591-96" -> ("591", "596").
            full_end = f"{start[: -len(end)]}{end}" if len(end) < len(start) else end
            if start in sections and full_end in sections and int(full_end) > int(start):
                return True
        elif not end.isdigit() and start in sections and end in sections:
            return True
    return False


def what_is_linked(text, names, pages, sections):
    """"all" when a note cites nothing besides the linked laws, sections and orders, "some" when it does, else None.

    "chapters" is for a note that is "all" but for whole chapters of the Code, which lead to their title.

    `names` are the names of the linked laws, and `sections` the numbers of the linked Code sections. None means that words are left over that may or may not name another law, so
    a page must not say either thing.
    """
    if any(head[2] or head[3] for head in CODE.finditer(text)) or UNHELD.search(text):
        return "some"
    if any(CHAPTER.match(text, head.end()) for head in CODE.finditer(text)):
        rest = WHOLE_CHAPTERS.sub(" ", text)
        return "chapters" if rest != text and what_is_linked(rest, names, pages, sections) == "all" else "some"
    if any(number.lower() not in sections for number in RESUMED.findall(text)) or LETTERS.search(text):
        return "some"
    for clause in text.split(";"):
        if STATUTE.search(clause) and not (CODE.search(clause) or PUBLIC_LAW.search(clause) or pages.cited(clause)[0]):
            return None  # The page may be a law already linked by its section, or another one.
    text = AMENDMENT_LINK.sub(" ", text)
    # 36 CFR 230 prints "2103(d) & 2109(e)", and the reader stops at the "&".
    printed = " ".join(run for runs in code_lists(STATUTE.sub("Stat.", text)).values() for run in runs)
    if any(not _section_token_linked(number, sections) for number in SECTION_NUMBER.findall(printed.lower())):
        return None
    for name in sorted({re.sub(r",? (?:of )?\d{4}$", "", name) for name in names}, key=len, reverse=True):
        text = re.sub(rf"\b{re.escape(name)}\b", " ", text, flags=re.IGNORECASE)
    for linked in (ORDER, PUBLIC_LAW, CODE):
        text = linked.sub(" ", text)
    text = re.sub(r"\([A-Z]{2,}\)|\b(?:[Ss]ub)?[Tt]itle [IVXLC]+\b", " ", text)
    # A section's own letters, as in 300gg-11 or 1395hh, follow a digit. Two of the same letter name a paragraph.
    words = re.findall(r"(?<![\w-])[a-z]{2,}(?![\w-]*\d)", re.sub(r"[.()]", " ", text).lower())
    return None if any(not PLAIN_WORDS.fullmatch(word) and len(set(word)) > 1 for word in words) else "all"


def read_reused():
    """Section numbers that a note cites for text which stood there before Congress gave the number to another law."""
    reused = {}
    for row in read_rows(REUSED):
        first, last = int(row["first"]), int(row["last"] or row["first"])
        numbers = {f"{row['title']}:{number}" for number in range(first, last + 1)}
        reused.setdefault(row["part"], []).append((numbers, [row["title"], row["first"], row["last"] or None, row["then"] or None, row["moved"].split()]))
    return reused


def in_one_act(records, ends, between):
    """Whether one act holds both ends of a range and all between, or none does, as in a title that is itself a law."""
    rows = [records.at(f"usc/{end}") for end in ends]
    if None in rows:
        return False
    rows += [records.rows[index] for index in between]
    return len({tuple(row["x"].get("of", ())[:2]) for row in rows}) == 1


def read_authorities(records, sources):
    """Every CFR part as the eCFR has it now, with the law it says it rests on.

    A range leads to every section in force between its ends. "Et seq." has no stated end, so it leads to its first
    section only. A part that has left the eCFR keeps its record, because older rules still cite it.
    """
    in_force = {}
    for index, row in enumerate(records.rows):
        if row["list"] == "usc" and row["x"]["state"] == "current":
            title, section = row["local"].split("-", 1)
            in_force.setdefault(title, []).append((section_order(section), index))
    for sections in in_force.values():
        sections.sort()
    oracle = UscSectionOracle.from_repository(ROOT)
    pages, reused = Pages.read(), read_reused()
    acts = {}
    for index, row in enumerate(records.rows):
        if row["list"] == "law":
            for name in [row["label"], *(a[0] for a in row["alts"])]:
                acts.setdefault(slug(name), set()).add(index)
    found = lost = stray = 0
    others, paged, misprints = [], 0, 0
    for part in read_rows(PARTS):
        key = f"{part['title']}-{part['part']}"
        row = records.at(f"cfr/{key}")
        if row is None:
            row = records.add("cfr", key, part["heading"], code=f"{part['title']} CFR Part {part['part']}")
        elif slug(row["label"]) != slug(part["heading"]):
            row["alts"].append([row["label"]])
            row["label"] = part["heading"]
        date = part["edition"]
        if part["state"]:
            row["status"], row["x"]["gone"] = "Not in the CFR now", date
            row["x"]["indexed"] = part["state"] == INDEX
        if not part["authority"]:
            continue
        text = part["authority"]
        row["x"]["authority"] = [text, part["scope"] or None, part["source"] or None, date]
        if row["x"].get("gone"):
            continue
        text = normalize_authority_text(text)
        here = records.keys[f"cfr/{key}"]
        source = sources[("stated", "Code of Federal Regulations", date)]
        targets, within, runs, ranges = set(), set(), code_lists(text), []
        former = reused.get(key, ())
        old, met = {number for numbers, _ in former for number in numbers}, set()
        missed = bool(former)
        for title, why in sorted(set(title_citations(text, records))):
            records.explorer_edges.append((here, title, "cites", "citedby", sources[("rule", why, date)]))
        notes_only = note_only_usc(text)
        on_page, meant = pages.cited(text)
        for citation in read_note_citations(RESUMED_PAIR.sub("),", text), oracle=oracle):
            if citation.family == "cfr":
                others.append((here, citation.identity.replace(":", "-"), source))
                missed = missed or not citation.identity.startswith("3:")  # Title 3 prints the orders.
                continue
            if citation.family == "public_law" and citation.identity in meant:
                misprints += 1
                continue
            if citation.family == "usc" and (citation.identity in notes_only or not in_run(citation, runs)):
                stray += 1
                continue
            title, _, start = citation.identity.partition(":")
            if citation.family == "usc" and title.endswith("A"):
                continue  # The title link above keeps the appendix separate from today's Code.
            if citation.family == "usc" and citation.identity in old:
                met.add(citation.identity)
                end = f"{title}:{citation.span_end}"
                if citation.span_end and end not in old:
                    targets.add(records.keys.get(f"usc/{end.replace(':', '-')}"))
                continue
            # 18 CFR 300 prints 16 U.S.C. 832-832l, with a letter l, as "832-8321".
            misprint = len(start) > 2 and re.fullmatch(rf"{start}1", citation.span_end or "")
            if citation.family == "usc" and citation.span_end and not misprint:
                between = set(sections_between(in_force.get(title, ()), start, citation.span_end))
                within |= between
                ends = [f"{title}-{start}", f"{title}-{citation.span_end}"]
                ranges.append([*ends, in_one_act(records, ends, between)])
                end_hit = records.keys.get(f"usc/{title}-{citation.span_end}")
                if end_hit is not None and f"{title}:{citation.span_end}" not in notes_only:
                    targets.add(end_hit)
            if citation.family == "act":
                named = acts.get(slug(citation.identity), ())
                hit = next(iter(named)) if len(named) == 1 else None
            elif citation.family == "public_law":
                key = EARLY_LAWS.get(citation.identity, citation.identity)
                hit = records.keys.get(f"law/{law_address(key)}")
            else:
                prefix = "usc" if citation.family == "usc" else "law"
                hit = records.keys.get(f"{prefix}/{citation.identity.replace(':', '-')}")
            found, lost = found + (hit is not None), lost + (hit is None)
            missed = missed or (hit is None and citation.family != "act")
            targets.add(hit)
        for numbers, told in former:
            if numbers.isdisjoint(met):
                raise ValueError(f"{key} no longer cites {told[0]} U.S.C. {told[1]}. Remove its row from {REUSED.name}.")
        if former:
            row["x"]["former"] = [told for _, told in former]
        orders = {records.keys.get(f"eo/{number}") for number in cited_orders(text)}
        missed = missed or bool(notes_only) or None in orders
        targets |= orders
        for target in targets - {None}:
            records.edges.append((here, target, "authority", "allows", source))
        if part_acts := cited_acts([records.rows[target] for target in sorted(targets - {None})]):
            row["x"]["acts"] = part_acts
        if ranges:
            row["x"]["ranges"] = [list(r) for r in sorted({tuple(r) for r in ranges})]
        linked = {records.keys[f"law/{law_address(key)}"] for key in [*on_page, *meant.values()]} | targets - {None}
        names = {name for act in part_acts for name in (*act[1:3], *act[4:]) if name}  # act[3] is the list of sections.
        sections = {one["local"].split("-", 1)[1].lower() for one in map(records.rows.__getitem__, linked) if one["list"] == "usc"}
        for law in map(records.rows.__getitem__, linked):
            if law["list"] == "law":
                names |= {law["label"], *(alt[0] for alt in law["alts"])}
        if state := "some" if missed else what_is_linked(text, names, pages, sections):
            row["x"]["linked"] = state
        for laws, how in ((on_page, BY_PAGE), (meant.values(), MISPRINT)):
            for law in {records.keys[f"law/{law_address(key)}"] for key in laws} - targets:
                records.edges.append((here, law, "authority", "allows", sources[("rule", how, date)]))
                paged += 1
        # The note names the ends of a range and not the sections between them, so those links say so.
        for target in within - targets:
            records.edges.append((here, target, "spans", "spanned", sources[("rule", BETWEEN, date)]))
    # A part can cite one that comes later in the list, so these wait until every part has its record. Title 3 is
    # cited by page, as in "3 CFR 142", and never by part.
    held = {(here, records.keys.get(f"cfr/{key}"), source) for here, key, source in others if not key.startswith("3-")}
    held = sorted(link for link in held if link[1] not in (None, link[0]))
    records.edges += [(here, there, "cites", "citedby", source) for here, there, source in held]
    print(f"  {found:,} cited laws and sections found, {lost:,} not held, {stray:,} stray numbers left out")
    print(
        f"  {paged:,} laws found by page, {misprints} misprinted law numbers set right, {len(held):,} other parts cited"
    )


def read_rule_subjects(records, sources):
    """Subjects of the CFR parts that the Office of the Federal Register's index lacks, from the rules that wrote them."""
    topics = {row["label"].casefold(): i for i, row in enumerate(records.rows) if row["list"] == "fr-topic"}
    if not topics:  # The list was left out of this build.
        return
    for row in read_rows(SUBJECTS):
        source = sources[("stated", "Office of the Federal Register", row["date"])]
        part = records.keys[f"cfr/{row['title']}-{row['part']}"]
        if records.rows[part]["x"].get("gone"):
            continue
        records.edges.append((part, topics[row["topic"].casefold()], "subjects", "regulations", source))


def history(number):
    return f"https://www.reginfo.gov/public/do/PRAOMBHistory?ombControlNumber={number}"


def read_control_numbers():
    """(control number, its requests with the latest first, agency code, whether the 2001 inventory has it).

    The code is the latest request's. A number from the 2001 inventory alone has no request here, so the code that
    starts it has to do. So it does where each request, with a reference ending in CF, is another agency's to use a
    common form: OIRA gives those no status, and none is from the agency whose form it is.
    """
    held = json.loads(bz2.decompress((PACKAGE / RESOURCE).read_bytes()))["numbers"]
    before = set((PACKAGE / HISTORICAL_RESOURCE).read_text().split())
    for number in sorted(held.keys() | before):
        requests = [r["request"] | {"collections": r["collections"]} for r in held.get(number, [])]
        requests.sort(key=lambda r: r["reference"], reverse=True)
        requests.sort(key=lambda r: r["status"] != "Active")
        own = [r for r in requests if not r["reference"].endswith("CF")]
        yield number, requests, own[0]["agency_code"] if own else number[:4], number in before


def instrument_urls(requests):
    """OIRA sometimes supplies bare domains, instructions or email addresses in the URL field."""
    seen = set()
    for request in requests:
        for title, urls in request["collections"]:
            for raw in urls:
                url = raw.strip()
                if not re.fullmatch(r"https?://[^\s\\\x00-\x1f\x7f]+", url, re.IGNORECASE):
                    continue
                try:
                    parsed = urlsplit(url)
                    if not parsed.hostname or parsed.username is not None or parsed.port == 0:
                        continue
                except ValueError:  # Invalid IPv6 address, port or authority.
                    continue
                pair = title, url
                if pair not in seen:
                    seen.add(pair)
                    yield list(pair)


def read_forms(records, sources):
    """Every control number, and its agency.

    A code can name an office that the Federal Register does not list. The form then goes to the department, and its
    page names the office. OIRA states the code and its name. Which agency of the Federal Register that is, one reader
    matched, so the link names both unless the two names are the same.
    """
    agencies, linked, total = agency_codes(), 0, 0
    for number, requests, code, before in read_control_numbers():
        name = f"OMB control number {number}"
        row = records.add("omb-form", number, requests[0]["title"] if requests else name, code=number)
        row["also"] = [f"OMB {number}", f"OMB No. {number}"]
        row["uri"] = history(number)
        row["status"] = None if requests else "Only in the 2001 inventory"
        titles = [title for request in requests for title, _ in request["collections"]]
        row["alts"] = [[t] for t in dict.fromkeys([r["title"] for r in requests] + titles) if t != row["label"]]
        fields = ("reference", "status", "concluded_date", "expiration_date")
        row["x"] = {"requests": [[r[f] for f in fields] for r in requests], "in2001": before}
        if urls := list(instrument_urls(requests)):
            row["x"]["urls"] = urls[:1000]
            row["x"]["urlsSource"] = [RUNS, HELD_ON]
            if len(urls) > 1000:
                row["x"]["urlsTotal"] = len(urls)
        if requests and (expires := requests[0]["expiration_date"]) and expires < HELD_ON:
            row["x"]["pastApprovalDate"] = True
        agency, total = agencies[code], total + 1
        if agency.match != "same" or "agency" not in records.lists:
            row["x"]["office"] = agency.name
        if agency.agency and "agency" in records.lists:
            stated = any(not r["reference"].endswith("CF") for r in requests)
            kinds = [
                ("stated", RUNS, HELD_ON)
                if stated
                else ("rule", STARTS, HELD_ON if requests else HISTORICAL_REPORT_DATE)
            ]
            there = records.keys[f"agency/{agency.agency}"]
            if slug(agency.name) != slug(records.rows[there]["label"]):
                kinds.append(("review", MATCHED, AGENCY_REPORT_DATE))
            for kind in kinds:
                records.edges.append((records.keys[f"omb-form/{number}"], there, "runby", "forms", sources[kind]))
            linked += 1
    print(f"  {linked:,} of {total:,} forms lead to an agency")


def read_counties(path, pin, records):
    view = read_county_view(path, sha256=pin["sha256"], byte_length=pin["bytes"])
    pages = json.loads(COUNTIES.read_text())
    with (HERE / "county-names.tsv").open() as file:
        names = {row["code"]: row["name"] for row in DictReader(file, delimiter="\t")}
    for code, name in names.items():
        records.add("county", code, name, code=code)["x"]["events"] = []

    def ref(code):
        return [f"county/{code}", names[code]]

    # The notices list each piece of a split on its own; a reader wants one dated change.
    changes = {}
    for event in view["events"]:
        change = changes.setdefault(
            (event["effective_on"], event["original"]), {"to": [], "kind": event["kind"], "files": {}}
        )
        change["to"] += event["results"]
        change["files"] |= {s["file"]: pages[s["file"]]["url"] for s in event["sources"]}
    for (date, code), change in sorted(changes.items()):
        story = {
            "date": date,
            "from": [ref(code)],
            "to": [[*ref(c), None] for c in change["to"]],
            "why": [],
            "basis": "Connecticut's regions replaced its counties in Census data. They are not the same areas."
            if change["kind"] == "planningRegion"
            else None,
            "records": [
                [f"Census Bureau notice {n}" if len(change["files"]) > 1 else "Census Bureau notice", url]
                for n, url in enumerate(change["files"].values(), 1)
            ],
        }
        for each in [code, *change["to"]]:
            records.at(f"county/{each}")["x"]["events"].append(story)
        records.at(f"county/{code}")["status"] = "Code no longer used"


def read_closures(records):
    """Agencies that ended with no successor."""
    if "agency" not in records.lists:
        return
    agencies = {row["x"]["fr"]: row for row in records.rows if row["list"] == "agency"}
    for path in sorted(HISTORY.glob("*.json")):
        for fact in json.loads(path.read_text())["facts"]:
            if fact["kind"] == "termination" and fact["recipient"] is None:
                row = agencies[fact["agency"]]
                row["x"]["closed"] = [fact["effective"], fact["scope"], fact["source"]["url"]]
                row["status"] = row["status"] or "Closed"


INITIALS = re.compile(
    r"((?:[A-Z][\w’'-]*,? |of |and |the |for |in |to |with |or )+(?:Act|Amendments)(?: of \d{4})?),? \([“\"]?([A-Z]{3,})[”\"]?\)"
)


def read_other_names(records):
    """Names that a record's own list lacks, for the search box only.

    The Federal Register says "Energy Department", and the eCFR and Regulations.gov say "Department of Energy". No list
    of laws gives the initials of one, but other records print them behind its name, as in "Health Insurance Portability
    and Accountability Act (HIPAA)". A name that two laws share, with or without its year, gives neither its initials.
    An agency never gets the name that the Federal Register gives another one.
    """
    taken = {slug(row["label"]): index for index, row in enumerate(records.rows) if row["list"] == "agency"}
    for a, b, group, *_ in records.edges:
        for index, other in ((a, b), (b, a)):
            here, there = records.rows[index], records.rows[other]
            alias = group == "same" and here["list"] == "agency" and there["list"] in ("ecfr-agency", "regsgov")
            if alias and taken.get(slug(there["label"]), index) == index:
                here["also"].append(there["label"])
    laws = {}
    for index, row in enumerate(records.rows):
        for name in [row["label"], *(a[0] for a in row["alts"])] if row["list"] == "law" else ():
            for one in (name, re.sub(r"(,| of) \d{4}$", "", name)):
                laws.setdefault(slug(one), set()).add(index)
    for row in records.rows:
        for text in (row["label"], row.get("about"), *(a[0] for a in row["alts"])):
            for found in INITIALS.finditer(text or ""):
                named = laws.get(
                    slug(re.sub(r"^(?:(?:the|of|and|for|in|to|with|or) )+", "", found[1], flags=re.IGNORECASE)), ()
                )
                if len(named) == 1:
                    also = records.rows[next(iter(named))]["also"]
                    if found[2] not in also:
                        also.append(found[2])
