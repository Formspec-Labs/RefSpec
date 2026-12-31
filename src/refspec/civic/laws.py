"""Read public laws, U.S. Code sections, moves, references and designations."""

import csv
import json
import lzma
import re
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from urllib.parse import quote

from refspec.civic.cfr import EXPLORER_DATA, REPO_ROOT
from refspec.civic.records import in_quotes, slug
from refspec.section_laws import section_laws

USC = REPO_ROOT / "research/evidence/usc-section-oracle-2026-08-24"
ACTS = REPO_ROOT / "portfolio/distributions/usc-act-index-2026-08-22"
DISPOSITIONS = REPO_ROOT / "research/evidence"
NAMES = REPO_ROOT / "research/evidence/usc-names-and-rewrites-2026-12-26"
LAWS = REPO_ROOT / "research/evidence/public-laws-2026-12-27"
LAW_NAME_EVIDENCE = REPO_ROOT / "research/evidence/law-names-and-house-rules-2026-12-29"
ACT_NAMES = LAW_NAME_EVIDENCE / "names.tsv"
SHORT_TITLES, CREDITS = LAW_NAME_EVIDENCE / "short-titles.tsv.xz", LAW_NAME_EVIDENCE / "credits.tsv.xz"
REFERENCES = REPO_ROOT / "research/evidence/usc-section-references-2026-12-27/references.parquet"
# The day of the House's files, which run through Public Law 119-102.
CODE_DATE = "2026-08-24"


def law_name(key):
    year, _, chapter = key.partition(":")
    if not chapter:
        return f"Public Law {key}"
    return f"Act of {year}, {chapter}" if "." in chapter else f"Act of {year}, chapter {chapter}"


def bases(places):
    """The sections that one row of Table III names, such as "403, 442" or "101 nt", without the note mark."""
    return [place.split(" ")[0] for place in (places or "").split(", ") if place]


def shorter(title, most=120):
    """The start of an official title, whole if it is short. The longest runs to 1,188 letters."""
    title = title.removesuffix(", and for other purposes")
    return title if len(title) <= most else title[:most].rpartition(" ")[0].rstrip(",;") + " …"


def quoted(text):
    """Keep the text of raised and lowered type and normalize GovInfo and House quotation marks."""
    text = re.sub(r"</?su[bp]\s*>", "", text, flags=re.IGNORECASE)
    return re.sub(r'""|``|\'\'', '"', text)


def read_enacted():
    """Every public law since 1957 that GovInfo lists, by number. The newest have only their bill's page so far."""
    laws = {}
    with (
        (LAWS / "recent.tsv").open(encoding="utf8") as new,
        lzma.open(LAWS / "laws.tsv.xz", "rt", encoding="utf8") as old,
    ):
        for file in (new, old):
            for row in csv.DictReader(file, delimiter="\t", quoting=csv.QUOTE_NONE):
                row |= {field: quoted(row[field]) for field in ("title", "short_title")}
                laws[row["law"]] = row
    return laws


def read_placements():
    """Where the newest laws went, from the table that the House fills before Table III, in the words of Table III."""
    with (LAWS / "placements.tsv").open() as file:
        for row in csv.DictReader(file, delimiter="\t", quoting=csv.QUOTE_NONE):
            what = row["what"].split()
            if "ed" in what:  # An editor's change, not the law's.
                continue
            place = ("prec. " if "prec" in what else "") + row["section"] + (" nt" if "nt" in what else "")
            state = "removed by this law" if {"repealed", "omitted"} & {*what} else None
            yield row["law"], row["act_section"] or None, row["title"], place, state


UNPRINTED = 10**9  # The index gives no volume or page.
LAST_CHAPTERS = 70  # The last volume of the Statutes at Large whose laws go by chapter, from 1956.


def law_address(key):
    return key.replace(":", "-ch").replace(" ", "")


def own_name(names, start, title, first):
    """The popular name of a whole law, or None where the sources do not single one out.

    ``names`` are (volume, page, division, name, its places in the Code). Later laws, and the inner sections of the law
    itself, also give names, so a name counts only from the page where the law begins. Where that page has none, a
    table of contents may come first. Then a name counts from a few pages on if GovInfo gives it as the title too, or if
    every other is a division's, and from the next page if it is the only one. A name given later counts if it is the
    only one and is filed where section 1 went. Of several, these go first: the title that GovInfo gives, one filed
    where section 1 went, and one spelled out. Those left stay side by side if they can be names for one thing, as
    "Robinson-Patman Act / Robinson-Patman Antidiscrimination Act". Where they went to different places in the Code they
    are parts, and the whole is the one with no place of its own.
    """

    def bare(name):
        return slug(re.sub(r"(,| of) \d{4}$", "", name))

    def titled(one):
        return title and bare(one[3]) == bare(title)

    def ahead(one):
        return one[1] - start[1] if one[0] == start[0] else -1

    names = [(*one[:4], {tuple(place) for place in one[4] if place[1] != "note"}) for one in names]
    whole = [one for one in names if one[2] is None]
    if start:
        found = [one for one in whole if one[:2] == start] or [one for one in whole if titled(one) and 0 < ahead(one) <= 6]  # fmt: skip
        if not found and len(whole) == 1:
            near = 0 < ahead(whole[0]) <= (1 if len(names) == 1 else 6)
            found = whole if near or whole[0][0] == UNPRINTED or first & whole[0][4] else []
        whole = found
    elif whole:
        whole = [one for one in whole if one[:2] == min(one[:2] for one in names)]

    for better in (
        titled,
        lambda one: first & one[4],
        lambda one: not re.search(r"\b[A-Z]{3,}\b", one[3]),
        lambda one: not re.match(r"Part [IVX]+ of ", one[3]),
    ):
        whole = [one for one in whole if better(one)] or whole
    if len({frozenset(one[4]) for one in whole if one[4]}) > 1:
        whole = [one for one in whole if not one[4]]
    if len(whole) > 1 and any("ppropriation" in one[3] for one in whole):  # Bills passed as one law, each with a name.
        return None
    return " / ".join(one[3] for one in whole) or None


def clean_popular_section(section):
    """Strip only unmatched trailing closing parentheses (e.g. '2201)' -> '2201', keeping '220501(a)')."""
    while section.endswith(")") and section.count(")") > section.count("("):
        section = section[:-1]
    return section


def read_act_names():
    """Names of acts that a reader checked. Each row covers a whole law, one of its titles, or some of its sections."""
    with ACT_NAMES.open(encoding="utf8") as file:
        return list(csv.DictReader(file, delimiter="\t", quoting=csv.QUOTE_NONE))


# The index distinguishes acts of one name, as in "Clayton Act (Antitrust)". Initials are the act's own.
INDEX_MARK = re.compile(r" \((?=[^)]*[a-z])[^)]*\)(?= / |$)")


def index_names(label):
    """Each name in an index label, without the index's parenthetical marks."""
    return INDEX_MARK.sub("", label).split(" / ")


def code_law_names():
    """Keep a unique Code name for the whole act, and note whether section pages use it."""
    used = {(s.law, s.within or s.name) for s in section_laws().values()}
    names = {}
    for key, titles in read_short_titles().items():
        whole = {name: words for part, span, name, _, words in titles if not part and not span}
        if len(whole) != 1:
            continue
        name, words = whole.popitem()
        # A note can name the earlier act being amended, or only a range of sections of this act.
        if "amended by this Act" in words:
            name = f"Amendments to the {name}"
        elif span := re.search(r"Sections (\d+) (?:to|through) (\d+) of this Act", words):
            name = f"{name} (sections {span[1]}–{span[2]})"
        names[key] = name, (key, name) in used
    return names


def read_laws(db, records, *, index_only=False):
    """Every public law since 1957, older laws from the popular names index and Table III, and the U.S. Code they fill.

    The index files names given by later laws, and names of one part, under the same law. own_name() finds the law's own.
    """
    names = db.execute(f"""SELECT name, name_key, content_type, table3_key, usc_title, usc_section, see_also_key,
        division, try_cast(statutes_at_large_volume AS INTEGER), try_cast(statutes_at_large_page AS INTEGER) FROM {in_quotes(ACTS / "usc-popular-names.parquet")} ORDER BY name""").fetchall()
    placed = db.execute(f"""SELECT table3_key, act_section, usc_title, usc_section, status
        FROM {in_quotes(ACTS / "usc-act-sections.parquet")}""").fetchall()
    # The index answers "where did section 5 of this law go", so it sets aside the rows for a law with no sections.
    for key, row in db.execute(f"""SELECT table3_key, raw_value FROM {in_quotes(ACTS / "quarantine.parquet")}
        WHERE reason = 'record_without_act_section' ORDER BY ALL""").fetchall():
        row = json.loads(row)
        placed.append((key, None, row["usc_title"], row["usc_section"], row["status"]))
    # Two sessions of Congress in one year can each have a chapter 6. The act whose sections the table lists has the page.
    starts = {}
    for key, volume, page in db.execute(f"""SELECT table3_key, try_cast(statutes_at_large_volume AS INTEGER) AS v,
        min(try_cast(statutes_at_large_page AS INTEGER))
        FROM {in_quotes(ACTS / "usc-act-sections.parquet")} WHERE act_section IN ('1', '1(a)') AND v IS NOT NULL GROUP BY ALL ORDER BY ALL""").fetchall():
        starts[key] = None if key in starts or page is None else (volume, page)
    where, owners, called, loose = defaultdict(list), defaultdict(set), defaultdict(list), {}
    names = [(quoted(name), *rest) for name, *rest in names]
    for name, name_key, kind, key, title, section, _, division, volume, page in names:
        cleaned = clean_popular_section(section) if section else section
        if title and cleaned and [title, cleaned] not in where[name_key]:
            where[name_key].append([title, cleaned])
        if key:
            owners[name_key].add(key)
            called[key].append((volume or UNPRINTED, page or UNPRINTED, division, name, name_key))
        elif kind == "short-title-ref":
            loose[name_key] = name
    sections = defaultdict(list)
    for key, act, title, section, status in placed:
        sections[key].append([act, title, section, status])
    newest = defaultdict(list)
    for key, *place in read_placements():
        newest[key].append(place)
    sections |= {key: places for key, places in newest.items() if key not in sections}
    enacted = read_enacted()
    checked = {row["law"]: row for row in read_act_names() if not row["part"] and not row["first"]}
    # The section table builder applies the Code itself, after rejecting the same index names as law pages.
    code_names = {} if index_only else code_law_names()
    row_of = {}
    for key in sorted(set(sections) | set(called) | set(enacted)):
        first = {(t, base) for act, t, s, _ in sections.get(key, []) if act in ("1", "1(a)") for base in bases(s)}
        known = sorted(called.get(key, []), key=lambda one: (*one[:2], one[2] is not None, one[3]))
        # Two sessions of Congress in one year can each have a chapter 53, and the index files both under one key.
        twice = ":" in key and any(one[0] == known[0][0] + 1 for one in known)
        law = enacted.get(key)
        page = re.match(r"(\d+) Stat\. (\d+)$", (law and law["page"]) or "")
        start = (int(page[1]), int(page[2])) if page else starts.get(key)
        # An act that goes by its chapter begins at its enacting words, a page or more ahead of section 1.
        if start and not page:
            start = max((one[:2] for one in known if one[0] == start[0] and one[1] <= start[1]), default=start)
        own = (law["short_title"] or law["title"]) if law else None
        # A name from a later volume says nothing of a chapter that the table does not list, and little beside others.
        dated = [one for one in known if ":" not in key or one[0] <= LAST_CHAPTERS or one[0] == UNPRINTED]
        named = [(*one[:4], where[one[4]]) for one in dated or (known if key in sections else ())]
        review = checked.get(key)
        code, used = code_names.get(key, (None, False))
        if review:
            # A blank review rejects the index name even when GovInfo repeats it as the official title.
            title = review["name"] or code or law_name(key)
        else:
            title = None if twice else own_name(named, start, own, first)
            if used and (not title or code not in index_names(title)):
                title = code
            # One short title is printed whole, as 'Guiding … Act" or the "GENIUS Act'.
            title = title or code or (law and law["short_title"].partition('"')[0]) or law_name(key)
        # For some laws GovInfo gives the title of an inner part.
        if law and not review and title == law_name(key) and law["title"] not in {one[3] for one in known}:
            title += f": {shorter(law['title'])}"
        local = law_address(key)
        row = records.add("law", local, title, code=law_name(key))
        # One act of 1956 is "1956:78-80", a chapter and not a public law.
        congress, _, number = key.partition("-") if ":" not in key else ("", "", "")
        if law and law["govinfo"].startswith("https:"):
            row["uri"] = law["govinfo"]
        elif number and int(congress) >= 104:
            row["uri"] = f"https://www.govinfo.gov/link/plaw/{congress}/public/{number}"
        elif law:
            row["uri"] = f"https://www.govinfo.gov/app/details/{law['govinfo'].partition('-Pg')[0]}/{law['govinfo']}"
        row["alts"] = [[n] for n in dict.fromkeys(one[3] for one in known) if n != row["label"]]
        row["also"] = [f"Pub. L. {key}", f"P.L. {key}", f"PL {key}"] if number else []
        if review and review["also"]:
            row["also"].append(review["also"])
        row["x"] = {
            "names": [[n, where[k], [v, p] if max(v, p) < UNPRINTED else None] for v, p, _, n, k in known],
            "sections": sections.get(key, []),
        }
        if law:
            row["about"], row["x"]["act"] = law["title"] or None, [law["date"], law["page"]]
        row_of[key] = row
    for name_key, name in loose.items():
        if name_key not in owners:
            local = slug(name)
            if f"law/{local}" not in records.keys:
                row_of[name_key] = records.add("law", local, name)
                row_of[name_key]["x"] = {"names": [[name, where[name_key], None]], "sections": []}
                owners[name_key].add(name_key)
    lost = 0
    for name, _, _, key, title, _, see, *_ in names:
        targets = owners.get(see, ()) if see else ()
        for target in targets:
            row_of[target]["alts"].append([name])
        lost += not (key or title or targets)
    print(f"  {lost} popular names point nowhere in the source and are left out")
    return row_of


# Each table that says where a rewritten title's sections went: the first and last year a law can have used the old
# numbers. Title 10 was also renumbered in 1956, and title 49 in 1978 and 1983, so an older law means another section.
REWRITES = {
    "usc-1994-title31-disposition": (0, 1982),
    "usc-1994-title49-disposition": (0, 1994),
    "usc-1994-title49-positivelaw-disposition": (1983, 1994),
    "usc-1996-title10-ropma-disposition": (1957, 1996),
    "usc-2006-title46-disposition": (0, 2006),
    "usc-2010-title51-disposition": (0, 2010),
    "usc-2011-title41-disposition": (0, 2011),
    "usc-2014-title54-disposition": (0, 2014),
    "usc-2017-title34-disposition": (0, 2017),
    # The House's Table I, for the titles that no table above covers. Title 6 has since been emptied and used for
    # another subject, and the table for title 11 only lists new sections on similar subjects.
    "1-1": (0, 1947),
    "3-1": (0, 1948),
    "4-1": (0, 1947),
    "5A-1": (0, 1966),
    "9-1": (0, 1947),
    "10A-1": (0, 1956),
    "10B-1": (0, 1956),
    "13-1": (0, 1954),
    "14-1": (0, 1949),
    "17-1": (0, 1947),
    "17-2": (1948, 1976),
    "18-1": (0, 1948),
    "23-1": (0, 1958),
    "26-1": (1939, 1954),  # Date of the rewrite. Later retroactive amendments are handled in moved().
    "28-1": (0, 1948),
    "32-1": (0, 1956),
    "35-1": (0, 1952),
    "36-1": (0, 1998),
    "37-1": (0, 1962),
    "38-1": (0, 1958),
    "38-2": (1959, 1991),
    "39-1": (0, 1960),
    "39-2": (1961, 1970),
    "40-1": (0, 2002),
    "44-1": (0, 1968),
}


def law_year(key):
    """The last year of the law's Congress, or the year of an act that goes by its chapter."""
    left, _, _ = key.partition("-")
    return int(left) if len(left) == 4 else 1788 + 2 * int(left)


def read_standing():
    """(title, number) -> the sections of today that held that number, each with the years that it held it."""
    standing = defaultdict(list)
    with (NAMES / "standing.tsv").open() as file:
        for row in csv.DictReader(file, delimiter="\t"):
            held = [(law_year(row["first_law"]), row["first_number"])]
            held += [(law_year(law), row["section"]) for law in row["renumbered_by"].split()]
            for (first, number), (until, _) in zip(held, [*held[1:], (10**4, "")], strict=False):
                standing[row["title"], number.lower()].append((first, until, row["section"].lower()))
    return standing


def read_firsts():
    """(title, section of today) -> the laws that first wrote it, by the Code's own source credits.

    Two sections can share a number. Titles 51 and 54 are left out: they held nothing before they were enacted, so
    the House's table can only mean their text of today, also for a law that is older than the title.
    """
    firsts = defaultdict(list)
    with (NAMES / "standing.tsv").open() as file:
        for row in csv.DictReader(file, delimiter="\t"):
            if row["title"] not in ("51", "54"):
                firsts[row["title"], row["section"].lower()].append(row["first_law"])
    return firsts


def passed_before(law, other):
    """Whether one law is older than another. Two acts of one year count as neither."""
    if law_year(law) != law_year(other):
        return law_year(law) < law_year(other)
    (_, _, number), (_, _, later) = law.partition("-"), other.partition("-")
    return number.isdigit() and later.isdigit() and int(number) < int(later)


def read_moves(db):
    """(old title, old section) -> each rewrite's years and where its text is today, with None for text that is lost."""
    tables = {name: defaultdict(set) for name in REWRITES}
    for name in REWRITES:
        for path in DISPOSITIONS.glob(f"usc-disposition-tables-*/{name}.parquet"):
            for a, b, c, d in db.execute(f"""SELECT former_title, former_section, new_title,
                CASE WHEN status = 'restated' THEN new_section END
                FROM {in_quotes(path)} WHERE former_section IS NOT NULL AND former_note IS NULL""").fetchall():
                tables[name][str(a), b.lower()].add(d and (str(c), d.lower()))
    ranges = []
    with (NAMES / "former-sections.tsv").open() as file:
        for row in csv.DictReader(file, delimiter="\t"):
            if row["table"] not in REWRITES:
                continue
            old, new = (row["old_title"], row["first"]), (row["new_title"], row["new_section"].lower())
            tables[row["table"]][old].add(new if new[1] else None)
            if row["last"]:
                ranges.append((row["table"], *old, row["last"], new if new[1] else None))
    for name, title, first, last, new in ranges:
        for old in [key for key in tables[name] if key[0] == title]:
            if section_order(first) <= section_order(old[1]) <= section_order(last):
                tables[name][old].add(new)
    standing = read_standing()
    rewritten = {title for title, _ in standing}

    def today(place, year):
        """Where text is now that was at this place just after the rewrite of that year."""
        later = [
            (REWRITES[n][1], n) for n in REWRITES if REWRITES[n][0] <= year < REWRITES[n][1] and place in tables[n]
        ]
        if later:
            year, name = min(later)
            return {end for one in tables[name][place] for end in (today(one, year) if one else [None])}
        # A section number can be emptied and used again. Prefer standing.tsv when it already tracks this section
        # directly (e.g. title 38 sections renumbered separately from Table I's later rewrite map).
        if place[0] in rewritten:
            y = year + year % 2
            if found := {(place[0], now) for first, until, now in standing[place] if first <= y < until}:
                return found
        # Otherwise chain into a subsequent rewrite table starting the year after this rewrite ended
        # (e.g. 17-1 ending 1947 -> 17-2 starting 1948, 39-1 ending 1960 -> 39-2 starting 1961).
        next_tables = [
            (REWRITES[n][1], n)
            for n in REWRITES
            if REWRITES[n][0] == year + 1 < REWRITES[n][1] and place in tables[n]
        ]  # fmt: skip
        if next_tables:
            next_year, name = min(next_tables)
            return {end for one in tables[name][place] for end in (today(one, next_year) if one else [None])}
        if place[0] not in rewritten:
            return {place, None}  # Nothing here says whether that section still holds the text.
        return {None}

    moves = defaultdict(list)
    for name, years in REWRITES.items():
        for old, places in tables[name].items():
            moves[old].append((years, {end for one in places for end in (today(one, years[1]) if one else [None])}))
    return moves


TITLE5_ACTS = {
    "FACA": "Federal Advisory Committee Act",
    "IGA": "Inspector General Act",
    "EGA": "Ethics in Government Act",
}


def read_title5_acts():
    """law -> [part of the law, old place, how many sections it went to, title 5 section of today], for three acts.

    They were printed in the Appendix to Title 5 by their own section numbers until 2022. The House's note under each
    section of today names every law that wrote or changed its text.
    """
    with (NAMES / "title5-acts.tsv").open() as file:
        rows = list(csv.DictReader(file, delimiter="\t"))
    places = defaultdict(set)
    for row in rows:
        places[row["act"], row["old_section"]].add(row["section"])
    found = defaultdict(list)
    for row in rows:
        old = f"{TITLE5_ACTS[row['act']]} § {row['old_section']} (5 U.S.C. App.)"
        parts = len(places[row["act"], row["old_section"]])
        found[row["law"]].append([row["act_section"] or None, old, parts, row["section"]])
    return found


def moved(moves, key, title, place, state):
    """Where a law's text went when its title was rewritten, by the one table that covers its year."""
    if not title or not (state or "").startswith("Rev. T."):
        return ()
    left, _, _ = key.partition("-")
    year = int(left) if len(left) == 4 else 1787 + 2 * int(left)
    # Table III explicitly marks amendments to the 1939 Code after the 1954 rewrite
    # (1955 ch. 663 and Public Laws 85-319 and 85-866). Never reinterpret ordinary placements.
    if title == "26" and state == "Rev. T." and 1954 < year <= 1958:
        year = 1954
    into = state.removeprefix("Rev. T.").strip()
    old = next((t for t in (title, title.removesuffix(" App.")) if (t, place.lower()) in moves), title)
    fits = [
        new
        for (first, last), new in moves.get((old, place.lower()), ())
        if first <= year <= last and into in ("", *(to[0] for to in new if to))
    ]
    return fits[0] if len(fits) == 1 else ()


def section_order(section):
    """As the Code prints them: 470a, 470a-1, 470b, then 470aa, 470mm, and 470aaa last."""
    parts = re.findall(r"\d+|\D+", section)
    return [(0, int(p), "") if p.isdigit() else (1, len(p.strip("-–")), p.strip("-–")) for p in parts]


def span(place):
    """The two ends of a range such as "101 to 505", or None for one section such as "498c-5"."""
    for ends in re.finditer(r"-| to ", place):
        first, last = place[: ends.start()], place[ends.end() :]
        if first[:1].isdigit() and last[:1].isdigit() and section_order(first) < section_order(last):
            return first, last
    return None


def sections_between(ordered, first, last):
    """Indices between two printed ends, inclusive, in a title sorted by section number."""
    lo = bisect_left(ordered, section_order(first), key=lambda item: item[0])
    hi = bisect_right(ordered, section_order(last), key=lambda item: item[0])
    return (index for _, index in ordered[lo:hi])


def read_references(db, records, sources):
    """The other sections that a section's own text cites, where the House marked the citation.

    Only the text of the Code counts, not the editors' notes under it. The House leaves many citations unmarked, most
    of all in title 26, so a section without links here may still cite others.
    """
    held = {row["local"].lower(): index for index, row in enumerate(records.rows) if row["list"] == "usc"}
    source = sources[("stated", "Office of the Law Revision Counsel, U.S. House", CODE_DATE)]
    linked, ranges, lost = set(), set(), 0
    by_title = defaultdict(list)
    for local, index in held.items():
        title, section = local.split("-", 1)
        by_title[title].append((section_order(section), index))
    for sections in by_title.values():
        sections.sort()
    for title, section, to_title, to_section in db.execute(f"""SELECT title, section, to_title, to_section
        FROM {in_quotes(REFERENCES)}""").fetchall():
        here, there = held.get(f"{title}-{section}"), held.get(f"{to_title}-{to_section}")
        if here is not None and there is not None:
            linked.add((here, there))
            records.edges.append((here, there, "cites", "citedby", source))
        elif here is not None and (ends := span(to_section)) and all(f"{to_title}-{s}" in held for s in ends):
            # A complete hyphenated section wins above. Never complete a clipped href such as 12112-121.
            ranges.update((here, i) for i in sections_between(by_title[str(to_title)], *ends) if i != here)
        else:
            lost += 1
    ranges -= linked
    how = sources[("rule", "The House marked a range of Code sections that includes this one.", CODE_DATE)]
    # The reverse group "spanned" is reserved for regulations and renders its members as CFR parts.
    records.explorer_edges.extend((a, b, "spans", "citedby", how) for a, b in sorted(ranges))
    print(f"  {len(linked):,} direct Code references, {len(ranges):,} by range, {lost:,} unresolved")


def read_section_laws(records, laws):
    """Attach the source act and the reviewed section or title a reader can search by name."""
    for (title, section), found in section_laws().items():
        row, law = records.at(f"usc/{title}-{section.replace(' ', '_')}"), laws.get(found.law)
        if not row or not law:
            continue
        row["x"]["of"] = [f"law/{law['local']}", found.name or law_name(found.law), found.also, found.act_section, found.within]
        # The Communications Decency Act added § 230 to the Communications Act of 1934.
        # The Education Amendments give eight sections the same title. Start at § 901.
        if (found.law, found.act_section) == ("1934:652", "230"):
            row["also"].append(f"Section {found.act_section}")
        if (found.law, found.act_section) == ("92-318", "901") and found.also:
            row["also"].append(found.also)
            law["also"].append(found.also)


def read_code_sections(db, records, laws):
    spans = {}
    for title, section, years in db.execute(f"""SELECT title, section, list(DISTINCT year ORDER BY year)
        FROM {in_quotes(USC / "usc-oracle-annual-sections.parquet")} WHERE NOT appendix GROUP BY 1, 2""").fetchall():
        runs = []
        for year in years:
            if runs and runs[-1][1] == year - 1:
                runs[-1][1] = year
            else:
                runs.append([year, year])
        spans[title, section] = runs
    status = defaultdict(list)
    for title, section, state in db.execute(
        f"SELECT title, section, status FROM {in_quotes(USC / 'usc-oracle-sections.parquet')}"
    ).fetchall():
        status[title, section].append(state)
    subs = defaultdict(list)
    for title, section, sub in db.execute(
        f"SELECT title, section, sub FROM {in_quotes(USC / 'usc-oracle-subsections.parquet')}"
    ).fetchall():
        subs[title, section].append(sub)

    headings = defaultdict(list)
    for (
        title,
        section,
        heading,
    ) in db.execute(f"""SELECT DISTINCT regexp_extract(identifier, '/t(\\d+)/s(.+)$', 1)::INTEGER,
        lower(replace(regexp_extract(identifier, '/t(\\d+)/s(.+)$', 2), '–', '-')), rtrim(heading, '.')
        FROM {in_quotes(NAMES / "headings.parquet")} WHERE coalesce(status, '') = '' ORDER BY ALL""").fetchall():
        headings[title, section].append(heading)

    by_title = defaultdict(list)
    for title, section in sorted(set(status) | set(spans), key=lambda k: (k[0], section_order(k[1]))):
        states = status.get((title, section), ["gone"])
        state = "current" if "current" in states else states[0]
        # Congress has given a few numbers to two sections. Such a number goes by both headings.
        cite, heading = f"{title} U.S.C. § {section}", " / ".join(headings.get((title, section.lower()), ()))
        row = records.add("usc", f"{title}-{section.replace(' ', '_')}", f"{cite}: {heading}" if heading else cite)
        row["also"] = [cite, f"{title} USC {section}"]
        row["uri"] = (
            f"https://uscode.house.gov/view.xhtml?req=granuleid:USC-prelim-title{title}-section{quote(section)}&num=0&edition=prelim"
            if state != "gone"
            else None
        )
        row["x"] = {
            "state": state,
            "subs": sorted(subs[title, section], key=section_order),
            "years": spans.get((title, section), []),
            "laws": [],
            "names": [],
            "from": [],
            "to": [],
        }
        row["status"] = {"current": None, "gone": "Not in the current Code", "unknown": None}.get(state, state.capitalize())
        if by_title[title]:
            before = by_title[title][-1]
            before["x"]["next"], row["x"]["prev"] = section, before["x"]["section"]
        row["x"]["section"] = section
        by_title[title].append(row)

    def find(title, section):
        base = next(iter(bases(section)), "").lower()
        return records.at(f"usc/{title}-{base}")

    held = {str(title): [(section_order(row["x"]["section"]), row) for row in rows] for title, rows in by_title.items()}

    def filled(title, place):
        """The sections that one place in Table III stands for, such as "1711a" or "101 to 505"."""
        if "prec." in place:
            return []  # the table of sections ahead of a chapter
        if row := find(title, place):
            return [row]
        if ends := span(place.lower()):
            first, last = map(section_order, ends)
            return [row for at, row in held.get(title, ()) if first <= at <= last]
        return []

    firsts = read_firsts()

    def could_write(law, passed, target, ranged):
        """A range such as "1-9834" takes in sections that Congress added long after the law, and numbers get reused."""
        # A number whose last edition is older than the law was gone by then. Pub. L. 107-217 wrote title 40 anew as
        # "101-18304" in 2002, and the old 40 U.S.C. 486 is not part of it.
        last = target["x"]["years"][-1][1] if target["x"]["state"] == "gone" and ranged and target["x"]["years"] else None
        if last and passed and last < int(passed[:4]):
            return False
        since = firsts.get(tuple(target["local"].lower().split("-", 1)), ())
        return not since or any(not passed_before(law, first) for first in since)

    moves = read_moves(db)
    renamed = defaultdict(list)
    for title, section in moves:
        renamed[title].append((section_order(section), section))

    def before(title, place):
        """The old sections that one place in Table III stands for, such as "283-287"."""
        title = title if title in renamed else (title or "").removesuffix(" App.")
        if (title, place.lower()) in moves or not (ends := span(place.lower())):
            return [place.lower()]
        first, last = map(section_order, ends)
        return [section for at, section in renamed[title] if first <= at <= last]

    read_section_laws(records, laws)

    acts = read_title5_acts()
    for key, row in laws.items():
        ref = [f"law/{row['local']}", row["label"], row["code"]]
        wrote, went, unheld = {}, {}, set()
        for act, old, parts, section in acts.get(key, ()):
            now = find("5", section)
            went.setdefault(now["local"], ((0,), [now["local"], act, old, parts, now["label"]]))
        for act, title, section, state in row["x"]["sections"]:
            for place in (section or "").split(", "):
                note = re.search(r" nts?$", place) and "note"
                old = before(title, place) if (state or "").startswith("Rev. T.") and not note else ()
                for was in old:
                    new = moved(moves, row["local"], title, was, state)
                    for now in filter(None, (one and find(*one) for one in sorted(new, key=str))):
                        # When the old section was split or partly repealed, the law's own words may not be here.
                        # Of two rows that lead here, one that names the old section says more than a range.
                        rank = (len(new), was != place.lower())
                        if now["local"] not in went or rank < went[now["local"]][0]:
                            how = [now["local"], act, f"{title} U.S.C. § {was}", len(new), now["label"]]
                            went[now["local"]] = (rank, how)
                # Those numbers are from before the rewrite. The section that has the number now is another one.
                if (state or "").startswith(("Rev. T.", "I.R.C.")):
                    continue
                name = f"{title}-{re.sub(r' nts?$', '', place).lower()}"
                if title and "prec." not in place and not records.at(f"usc/{name}"):
                    unheld.add(name)
                for target in filled(title, place):
                    if not could_write(row["local"], (row["x"].get("act") or [""])[0], target, not state and not find(title, place)):
                        continue
                    # An appropriation can contain a named act that covers only some sections.
                    # Respect the section credit when it withholds that name (e.g. 7 U.S.C. 2219).
                    credit = target["x"].get("of")
                    label = ref[2] if ":" in key and credit and credit[:2] == [ref[0], ref[2]] else ref[1]
                    target["x"]["laws"].append([ref[0], label, ref[2], act, note, state])
                    # A note is not the section. A row with a state is text since repealed or left out, or a number
                    # from before its title was rewritten.
                    if not note and not state:
                        wrote.setdefault(target["local"], [target["local"], act, target["label"]])
        row["x"]["wrote"] = list(wrote.values())
        if unheld:  # Ranges, and sections that no edition here holds. The page links to every other place.
            row["x"]["unheld"] = sorted(unheld)
        row["x"]["moved"] = [how for local, (_, how) in went.items() if local not in wrote]
        for local, *how, _ in row["x"]["moved"]:
            records.at(f"usc/{local}")["x"].setdefault("before", []).append([*ref, *how])
        for name, places, _ in row["x"]["names"]:
            for title, section in places:
                if target := find(title, section):
                    target["x"]["names"].append([name, ref[0]])
    for path in sorted(DISPOSITIONS.glob("usc-disposition-tables-2026-11-18*/*.parquet")):
        for a, b, c, d, *notes in db.execute(
            f"""SELECT former_title, former_section, new_title, new_section, bool_and(former_note IS NOT NULL),
            coalesce(bool_and(new_text LIKE '%note%'), false) FROM {in_quotes(path)}
            GROUP BY ALL ORDER BY ALL"""
        ).fetchall():
            old, new = find(a, b), find(c, d) if c else None
            for here, there, title, section, way in ((old, new, c, d, "to"), (new, old, a, b, "from")):
                # Each is a title, a section, its record if there is one, and whether the text was a note there, and here.
                move = [title, section, there and there["local"], *(notes[::-1] if way == "to" else notes)]
                if here and title and move not in here["x"][way]:
                    here["x"][way].append(move)
    chapters = defaultdict(list)
    for title, chapter in db.execute(
        f"SELECT title, chapter FROM {in_quotes(USC / 'usc-oracle-chapters.parquet')}"
    ).fetchall():
        chapters[title].append(chapter)
    yearly = defaultdict(dict)
    for (
        title,
        year,
        count,
    ) in db.execute(f"""SELECT title, year, count(DISTINCT section) FROM {in_quotes(USC / "usc-oracle-annual-sections.parquet")}
        WHERE NOT appendix GROUP BY 1, 2""").fetchall():
        yearly[title][year] = count
    names = json.loads((EXPLORER_DATA / "usc-titles.json").read_text())
    for title in sorted(by_title):
        row = records.add("usc-title", str(title), names[str(title)], code=f"{title} U.S.C.")
        row["also"] = [f"Title {title}", f"USC Title {title}", f"U.S. Code Title {title}"]
        row["uri"] = f"https://uscode.house.gov/browse/prelim@title{title}&edition=prelim"
        row["x"] = {
            "title": title,
            "chapters": sorted(chapters[title], key=section_order),
            "sections": [[r["x"]["section"], r["x"]["state"]] for r in by_title[title]],
            "years": sorted(yearly[title].items()),
        }


# Short titles in the Code and the parts of a law they cover (REF-110).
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
            # 16 U.S.C. 558a prints both the new name and the one that applied before the 2025 rewrite.
            if f"prior to the general amendment of Pub. L. {law} by" in words:
                continue
        else:
            continue
        if covers:
            found.setdefault(law, []).append((*covers, tidy(said["name"]), place, words.replace("’", "'")))
    # Title III of Pub. L. 100-418 has four subtitles, and each goes by "this subchapter". None names the title.
    for law, names in found.items():
        shared = Counter((part, span) for part, span, _, place, _ in names if part and "note" not in place)
        found[law] = [one for one in names if "note" in one[3] or shared[one[:2]] < 2]
    return found
