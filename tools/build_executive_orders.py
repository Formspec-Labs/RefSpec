"""Build the packaged table of executive orders from the publishers' own files.

    python tools/build_executive_orders.py fetch            # from archives.gov and federalregister.gov
    python tools/build_executive_orders.py                  # write the resource from the committed files
    python tools/build_executive_orders.py --check          # say whether the resource is what they give

The National Archives lists each order from 1937 to 1993 with its title, date and the later orders that touched it. Nine of its
pages are gone from its site, and their links go to the Internet Archive's copy. The
Federal Register's service has the orders from then on. Its first entry for a number is the order, and later ones are
corrections. Both print notes on what later orders did. An order before 1937 has no official title table, so it stays a number in the roster.
"""

import argparse
import csv
import html
import io
import json
import re
import sys
import tarfile
import urllib.request
from calendar import month_name
from collections import defaultdict
from datetime import date
from pathlib import Path

from refspec.registry.executive_orders import RESOURCE

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "research/evidence/executive-orders-2026-12-27"
PAGES, REGISTER = EVIDENCE / "pages.tar.xz", EVIDENCE / "federal-register.tsv"
SOURCES = EVIDENCE / "sources.tsv"
FIELDS = ("executive_order_number", "document_number", "publication_date", "signing_date", "title", "president", "citation",
          "disposition_notes")
SERVICE = (
    "https://www.federalregister.gov/api/v1/documents.json?conditions[presidential_document_type]=executive_order"
    "&order=oldest&per_page=1000" + "".join(f"&fields[]={field}" for field in FIELDS)
)
REGISTER_COLUMNS = ("order", "document", "published", "signed", "title", "president", "cite", "notes")
# The day each president took office.
PRESIDENTS = (
    ("1933-03-04", "Franklin D. Roosevelt"),
    ("1945-04-12", "Harry S. Truman"),
    ("1953-01-20", "Dwight D. Eisenhower"),
    ("1961-01-20", "John F. Kennedy"),
    ("1963-11-22", "Lyndon B. Johnson"),
    ("1969-01-20", "Richard Nixon"),
    ("1974-08-09", "Gerald R. Ford"),
    ("1977-01-20", "Jimmy Carter"),
    ("1981-01-20", "Ronald Reagan"),
    ("1989-01-20", "George H. W. Bush"),
    ("1993-01-20", "William J. Clinton"),
)

ENTRY = re.compile(r'<a\s+(?:name|id)="(\d+[^"]*)"[^>]*>', re.IGNORECASE)
HEADING = re.compile(r"(?:Executive Order )?(\d{4,5})(?: ?-([A-Ca-c])\b|([A-C])\b)?[ -]*(.*)")
ITEM = re.compile(r"<li[^>]*>(.*?)(?=</li>|<li[^>]*>|</ul>|$)", re.DOTALL | re.IGNORECASE)
CITE = re.compile(r"\d+ FR \d+")
FAR = 100  # Days. The widest real gap from an order to the middle of its eight neighbors is smaller.
SIGNED = re.compile(r"([A-Z][a-z]+)\.? (\d{1,2})(?:[.,] ?| )(\d{3,5})(?!\d)")
NAMED = re.compile(r"\b(?:E[OP]|E\.O\.|Executive Order(?: No\.)?) ?(\d+(?:-?[A-Z]| [A-Z](?=,))?)(?![\w-]| ?1/2)", re.IGNORECASE)
# What a line can say: the verb, or a board or council "continued by" a later order. "Committee terminated by" says
# nothing about the order itself.
VERB = re.compile(r"^(?:partially )?(?:(amend|revok|sus?persed|suspend|continu|modif|supplement|rescind|terminat|reinstat)\w*|"
                  r"(?:[a-z']+ ){1,10}(?:continued|extended)|extended|see)\b(.*)", re.IGNORECASE)
CANONICAL = {"rescind": "revok", "terminat": "revok", "suspersed": "supersed"}
# Where the Federal Register's notes start on another subject, with or without a mark in between.
SUBJECT = re.compile(r";\s*(?=[A-Za-z][A-Za-z ()]{1,45}:|Executive Order \d+(?:-[A-Z])?\s*;)|\s(?=(?:Amend|Revok|See)[a-z]*(?: by)?:)")
SAID = {"amend": ("amends", "amended by"), "revok": ("revokes", "revoked by"), "supersed": ("supersedes", "superseded by"),
        "suspend": ("suspends", "suspended by"), "continu": ("continues", "continued by"),
        "modif": ("modifies", "modified by"), "supplement": ("supplements", "supplemented by"),
        "reinstat": ("reinstates", "reinstated by")}


def sort_key(number):
    return int(re.match(r"\d+", number)[0]), number


def relations(item):
    """(relation, order) for each order that a line names, such as "Revoked by: EO 1, May 1, 1953 (in part)".

    "In part" can stand before the colon for the whole line, or after one order for that order alone. Other remarks in
    brackets, such as "(which was revoked by EO 2)", are about something else. "Revokes advisory committees established
    by" an order only changes that order, whose own note can still say that it was revoked. Two orders can each revoke a
    part and "together" the whole, so the last of them ended it.
    """
    whole = "together revokes all" in item
    some = re.match(r"[A-Za-z ]+\((?!continued)[^)]*\):", item)  # "Supersedes (export control provisions):"
    item = re.sub(r",? read in conjunction with .*", "", item)  # The order named there is untouched.
    item = re.sub(r"\((?!in part\))[^()]*\)|\[[^\]]*\]", " ", item)
    colon = item.find(":")
    lead_bare = re.match(r"([A-Za-z ()]+:\s*)(\d+(?:-?[A-Z])?)(?=\s*[,;]|$)", item) if colon >= 0 else None
    if lead_bare and not NAMED.search(item[: lead_bare.end()]):
        item = f"{lead_bare[1]}EO {lead_bare[2]}{item[lead_bare.end():]}"
    named = list(NAMED.finditer(item))
    if not named:
        return
    head = item[: colon if 0 <= colon < named[0].start() else named[0].start()].strip(" ;")
    if not (found := VERB.match(head)) or len(head) > 60:
        return
    stem = (found[1] or ("" if head.lower().startswith("see") else "continu")).lower()
    own = re.sub(r"\b\w+ established by\b", "", head)
    passive = bool(re.search(r"\bby\b|^\w+ed\b", own, re.IGNORECASE))
    verb = SAID[CANONICAL.get(stem, stem)][passive] if stem else "see"
    if re.search(r"\bcommittees\b|\bestablished\b", head, re.IGNORECASE):
        verb, stem = SAID["amend"][passive], None
    limited = some or re.search(r"\bpar(?:t|y|tially)\b|\bextent\b", head, re.IGNORECASE)
    for one, after in zip(named, [*(n.start() for n in named[1:]), len(item)], strict=False):
        part = stem and (limited or whole or re.search(r"\bin part\)", item[one.end() : after]))
        last = whole and one is named[-1]
        yield verb + (" together" if last else " in part" if part else ""), re.sub(r"(?<=\d)[ -]?(?=[A-Z])", "-", one[1].upper())


def text(markup):
    return " ".join(html.unescape(re.sub(r"<!--.*?-->|<[^>]+>", " ", markup, flags=re.DOTALL)).split())


def day(words):
    """(year, month, day) as printed, such as "June 29,1955". The year can be cut short, as in "January 31, 950"."""
    if not (found := SIGNED.search(words)):
        return None
    month = next((i for i, name in enumerate(month_name) if i and name.startswith(found[1][:3])), None)
    return month and (int(found[3]), month, int(found[2]))


def entries(page):
    marks = list(ENTRY.finditer(page))
    ends = [mark.start() for mark in marks[1:]] + [len(page)]
    for mark, end in zip(marks, ends, strict=False):
        head, _, rest = page[mark.end() : end].partition("<ul")
        # The anchor can name another order, as in "<a name=9819></a>9826". The printed number is the order's own.
        if rest and (found := HEADING.match(text(head))):
            title = re.sub(r"^Executive Order No\. (?=[A-Z])", "", found[4].strip()).replace("``", "“").replace("''", "”")
            yield "-".join(filter(None, (found[1], (found[2] or found[3] or "").upper()))), mark[1], title, [
                text(i) for i in ITEM.findall("<ul" + rest)
            ]


def read_pages():
    """number -> (title, printed date, citation, page's name, anchor, its lines), from every page of the tables.

    Six pages have lost their first order. An older copy gives it, and nothing else: its notes stop in 2008.
    """
    found = {}
    with tarfile.open(PAGES) as archive:
        for member in sorted(archive.getmembers(), key=lambda m: (m.name.count("/"), m.name)):
            if not member.isfile():
                continue
            page = archive.extractfile(member).read().decode("utf-8", errors="replace")
            older, name = member.name.startswith("older/"), Path(member.name).stem
            for number, anchor, title, items in entries(page):
                signed = next((day(i) for i in items if i.lower().startswith("signed")), None)
                cite = next((m for i in items if i.lower().startswith("federal register page") and (m := CITE.search(i))), None)
                if older and number in found:
                    continue
                if number in found and found[number][:3] != (title, signed, cite[0] if cite else ""):
                    raise SystemExit(f"{name} lists {number} again, with other words")
                found[number] = (title, signed, cite[0] if cite else "", name, anchor, items, member.name.removesuffix(".html"))
    return found


def signed_on(found):
    """number -> ISO date. A printed year that does not fit gives way to the page's own year, if the rest then does.

    Orders are numbered nearly in the order they were signed, so a date far from its neighbors' is a misprint, such as
    "July 31, 1961" on the page for 1951. A date that nothing here can repair stays empty.
    """
    numbers = sorted(found, key=sort_key)
    printed = {}
    for number in numbers:
        try:
            printed[number] = date(*found[number][1])
        except (TypeError, ValueError):
            printed[number] = None
    # The 1966 table omits the day. The 1964 table dates the very same amendment
    # under EO 11157. Match the complete item so an adjacent order cannot lend its date.
    if "11292" in found and "Signed: August 1966" in found["11292"][5]:
        notes = [item for line in found["11157"][5] if line.startswith("Amended by: ")
                 for item in line.removeprefix("Amended by: ").split("; ") if item.startswith("EO 11292 ")]
        if notes != ["EO 11292 , August 1, 1966"]:
            raise SystemExit("Check the date of EO 11292 in the amendment notes for EO 11157")
        printed["11292"] = date(*day(notes[0]))
    dates, repaired = {}, []
    for i, number in enumerate(numbers):
        near = sorted(printed[n] for n in numbers[max(0, i - 4) : i + 5] if n != number and printed[n])
        middle = near[len(near) // 2]
        when = printed[number]
        if when is None or abs((when - middle).days) > FAR:
            try:
                when = date(int(found[number][3][:4]), *found[number][1][1:])
            except (TypeError, ValueError):
                when = None
            when = when if when and abs((when - middle).days) <= FAR else None
            repaired.append(f"{number}: {found[number][1]} on page {found[number][3]} -> {when}")
        dates[number] = when.isoformat() if when else ""
    return dates, repaired


def president(signed, page):
    """A year with two presidents has a page for each, named after them. Another year has one, whatever the day."""
    year, _, surname = page.partition("-")
    held = [name for (first, name), (until, _) in zip(PRESIDENTS, [*PRESIDENTS[1:], ("9999", "")], strict=True)
            if first[:4] <= year <= until[:4]]
    if surname:
        held = [name for name in held if name.lower().endswith(f" {surname}")]
    elif len(held) > 1:
        raise SystemExit(f"The page {page} does not say whose orders it lists")
    if signed and not year_fits(signed, page):
        raise SystemExit(f"{signed} is not on its page, {page}")
    return held[0]


def year_fits(signed, page):
    """The page for Truman's part of 1953 starts with an order of December 31, 1952."""
    return signed[:4] == page[:4] or signed == "1952-12-31"


def read_register():
    """number -> the first document that the Federal Register's service files under it."""
    first = {}
    with REGISTER.open(encoding="utf8", newline="") as file:
        for row in sorted(csv.DictReader(file, delimiter="\t"), key=lambda r: r["published"]):
            if row["order"] and row["title"] != "Correction":
                first.setdefault(row["order"], row)
    return first


def read_changes(found):
    """(later, earlier) -> "ended", "restored" or "changed", from (order, its notes).

    A change can be noted under one order or both. Where one note says "in part" and the other does not, the fuller
    note stands, unless both orders also say it of the whole, or the earlier order's own note says both: that a part was
    revoked and that the later order superseded it. Where the later order is said to end the earlier one, which itself
    is only said to be amended, the earlier order's own note stands. A note that has an order act on a later one is a
    misprint and says nothing.
    """
    ends, others = defaultdict(set), defaultdict(set)
    for number, items in found:
        for item in items:
            for words, other in relations(item):
                verb = words.removesuffix(" in part").removesuffix(" together")
                own = verb.endswith(" by")
                later, earlier = (other, number) if own else (number, other)
                if verb == "see" or sort_key(later) <= sort_key(earlier):
                    continue
                if verb.startswith(("revoke", "supersede")):
                    ends[later, earlier].add(
                        "all" if words.endswith(" together") else "part" if verb != words else "own" if own else "whole"
                    )
                    if own and words.endswith(" in part"):
                        ends[later, earlier].add("own part")
                else:
                    others[later, earlier].add("restored" if verb.startswith("reinstate") else "own" if own else "changed")
    changes = {}
    for pair in ends.keys() | others.keys():
        ended, other = ends[pair], others[pair]
        over = "all" in ended or {"own", "whole"} <= ended or {"own", "own part"} <= ended
        over = over or (ended and "part" not in ended and ("own" in ended or "own" not in other))
        changes[pair] = "ended" if over else "restored" if "restored" in other else "changed"
    return changes


def build():
    found, register = read_pages(), read_register()
    dates, repaired = signed_on(found)
    orders = {}
    with SOURCES.open() as file:
        links = {row["page"]: row["link"] for row in csv.DictReader(file, delimiter="\t")}
    for number, (title, _, cite, page, anchor, _, source_page) in found.items():
        url = f"{links[source_page]}#{anchor}"
        orders[number] = (number, title, dates[number], president(dates[number], page), cite, url)
    for number, row in register.items():
        there = f"https://www.federalregister.gov/executive-order/{number}"
        held = (number, row["title"], row["signed"], row["president"], row["cite"], there)
        if number in orders and orders[number][2] != row["signed"]:
            raise SystemExit(f"The two sources date order {number} differently")
        orders[number] = held
    changes = read_changes([
        *((number, items) for number, (*_, items, _) in found.items()),
        *((number, SUBJECT.split(row["notes"])) for number, row in register.items()),
    ])
    print(f"{len(orders):,} orders, {len(changes):,} links between orders", file=sys.stderr)
    print("Dates that do not fit:", *repaired, sep="\n  ", file=sys.stderr)
    rows = sorted(orders.values(), key=lambda r: sort_key(r[0]))
    pairs = sorted(((*pair, what) for pair, what in changes.items()), key=lambda r: (sort_key(r[0]), sort_key(r[1])))
    return {
        "orders.tsv": table(("order", "title", "signed", "president", "cite", "url"), rows),
        "changes.tsv": table(("later", "earlier", "change"), pairs),
    }


def table(head, rows):
    out = io.StringIO()
    writer = csv.writer(out, delimiter="\t", lineterminator="\n")
    writer.writerow(head)
    writer.writerows(rows)
    return out.getvalue().encode("utf8")


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=60) as answer:
        return answer.read()


def fetch():
    """Take the orders the Federal Register has now. The Archives' tables end in 1993 and nine of them are gone, so
    their committed copy stands."""
    rows, url = [], SERVICE
    while url:
        page = json.loads(get(url))
        for row in page["results"]:
            said = "; ".join(line.strip() for line in (row["disposition_notes"] or "").splitlines() if line.strip())
            who = (row["president"] or {}).get("name", "")
            rows.append([*(str(row[key] or "") for key in FIELDS[:5]), who, row["citation"] or "", said])
        url = page.get("next_page_url")
    REGISTER.write_bytes(table(REGISTER_COLUMNS, rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", nargs="?", choices=("fetch", "write"), default="write")
    parser.add_argument("--check", action="store_true", help="write nothing, and fail if the resource is out of date")
    args = parser.parse_args()
    if args.action == "fetch":
        fetch()
    folder = ROOT / "src/refspec" / RESOURCE
    made = build()
    if args.check:
        stale = [name for name, data in made.items() if (folder / name).read_bytes() != data]
        raise SystemExit(f"Out of date: {stale}" if stale else 0)
    folder.mkdir(parents=True, exist_ok=True)
    for name, data in made.items():
        (folder / name).write_bytes(data)


if __name__ == "__main__":
    main()
