"""Keep the explorer's list of CFR parts current with the eCFR.

    python cfr.py check          what changed since cfr/parts.tsv was written. Exits 1 if anything did.
    python cfr.py fetch RAW      download what `write` needs, about 900 MB
    python cfr.py write RAW      rewrite cfr/ from it, so that `git diff` shows the changes

`check` takes a minute and downloads 9 MB. It needs only the standard library and curl.
A part that has left the eCFR stays in the file with the last note it had, because older rules
still cite it. Its state is `gone`, and its edition is the last one that had it. The state `index`
marks a part that only the Office of the Federal Register's index names: the eCFR of the same date
had no such part, or a number held without rules.
"""

import importlib.util
import json
import re
import subprocess
import sys
import time
from csv import DictReader
from functools import cache
from html import unescape
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

REPO_ROOT = Path(__file__).resolve().parents[3]
EXPLORER_DATA = REPO_ROOT / "deploy/explorer/data"
CFR = EXPLORER_DATA / "cfr"
PARTS, SUBJECTS = CFR / "parts.tsv", CFR / "subjects.tsv"
# Citations that were right when a note was written, and whose number has since gone to another law.
REUSED = CFR / "reused.tsv"
AGENCIES = REPO_ROOT / "tests/fixtures/cfr_list_of_subjects/ecfr-agencies-2026-08-15.json"
NOTES = REPO_ROOT / "research/evidence/ecfr-authority-notes-2026-08-24"
ECFR = "https://www.ecfr.gov/api"
REGISTER = "https://www.federalregister.gov/api/v1"
LEVELS = ("subtitle", "chapter", "subchapter")
COLUMNS = ("title", "part", "state", "edition", *LEVELS, "heading", "authority", "scope", "source", "subjects")
SUBJECT_COLUMNS = ("title", "part", "topic", "rule", "date")
GONE = "gone"
INDEX = "index"  # The Office of the Federal Register's own index gives this part's subjects.
RULES_READ = 8  # For a part the index lacks.
NO_NAME = "XXX"  # What the eCFR prints for a number it holds without a part.


def clean(text):
    """Publisher text on one line, without markup."""
    return " ".join(unescape(re.sub(r"<[^>]*>", " ", text or "")).split())


def read_places(tree):
    """(part, place, heading) for every part in force in one title's structure file.

    The file also marks as in force some reserved numbers, headings over a range of parts, a special
    note, and numbers with no name, whose rules are published but do not apply yet.
    """
    found = []

    def walk(node, place):
        if node["type"] in LEVELS:
            place = {**place, node["type"]: node["identifier"]}
        for child in node.get("children") or []:
            if child["type"] in LEVELS:
                walk(child, place)
            if child["type"] != "part":
                continue
            number = child["identifier"]
            heading = re.sub(
                rf"^part {re.escape(number)}\W* ", "", clean(child["label_description"]), flags=re.IGNORECASE
            )
            if (
                not child["reserved"]
                and heading != NO_NAME
                and not re.fullmatch(r"[\d-]+", heading)  # "Part 60-40—60-50" is a range left without a name.
                and not re.search(r"\breserved\b\]?", heading, re.IGNORECASE)
                and re.match(rf"\s*part\s+{re.escape(number)}\b", child["label"], re.IGNORECASE)
            ):
                found.append((number, place, heading))

    walk(tree, {})
    return found


def read_rows(path):
    with path.open(newline="") as file:
        return list(DictReader(file, delimiter="\t"))


def in_force():
    return [row for row in read_rows(PARTS) if not row["state"]]


def write_rows(path, columns, rows):
    lines = ["\t".join(columns), *("\t".join(str(row.get(c) or "") for c in columns) for row in rows)]
    path.write_text("\n".join(lines) + "\n")


def order(row):
    return int(row["title"]), [(0, int(p)) if p.isdigit() else (1, p) for p in re.findall(r"\d+|\D+", row["part"])]


def get(url, path, pause=1.0):
    """Save one address, once. Returns None when it cannot be had."""
    if path.exists():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".partial")
    command = ["curl", "-sS", "-f", "-g", "-L", "--compressed", "--max-time", "900", "-o", str(partial), url]
    for attempt in range(3):
        done = subprocess.run(command, capture_output=True, text=True)
        time.sleep(pause * (1 + 4 * attempt))
        if done.returncode == 0:
            return partial.rename(path)
    print(f"Could not get {url}: {done.stderr.strip()}", file=sys.stderr)
    return None


def need(path):
    if path is None:
        raise SystemExit("Stopped, because the list would be incomplete")
    return path


def fetch_structure(raw):
    """CFR title -> its structure file, and the date of each title's edition."""
    titles = json.loads(need(get(f"{ECFR}/versioner/v1/titles.json", raw / "titles.json")).read_text())["titles"]
    editions = {str(t["number"]): t["latest_issue_date"] for t in titles if t["latest_issue_date"]}
    for title, date in editions.items():
        need(get(f"{ECFR}/versioner/v1/structure/{date}/title-{title}.json", raw / f"structure/title-{title}.json"))
    need(get(f"{ECFR}/admin/v1/agencies.json", raw / "agencies.json"))
    return editions


@cache
def load_script(path: Path):
    """Load a checkout-only reader by file without changing the import search path."""
    spec = importlib.util.spec_from_file_location(path.stem, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read_part_text(path):
    """The authority and source notes of each part in one title's full text, read by the script that made the 2026-08-24 notes."""
    extract_title = load_script(NOTES / "scripts/extract_notes.py").extract_title

    return {
        part.number: {
            "authority": clean(part.note).removeprefix("Authority:").strip(),
            "scope": part.scope.capitalize() if part.authority_level == "subdivision" else "",
            "source": clean(part.source).removeprefix("Source:").strip(),
        }
        for part in extract_title(path)
    }


def read_terms(xml, title, part, topics, alone):
    """The subjects a rule lists for one part.

    A rule on several parts lists each part's subjects under its own heading, such as "12 CFR Part 15".
    Without that heading, the list is the part's only when the rule changes no other part.
    """
    named = re.compile(rf"\b{title} CFR Parts? (?:(?!CFR)[\w, -])*?\b{re.escape(part)}(?![\w-])", re.IGNORECASE)
    lists, heading = [], None
    for block in ElementTree.fromstring(xml).iter("LSTSUB"):
        for node in block:
            text = " ".join("".join(node.itertext()).split())
            if node.tag == "P":
                if named.search(heading) if heading else alone:
                    lists.append(text.casefold())
            elif re.search(r"\d CFR\b", text, re.IGNORECASE):
                heading = text
    left, found = "; ".join(lists), []
    for topic in sorted(topics, key=len, reverse=True):  # "Banks, banking" is one topic.
        left, count = re.subn(rf"(?<!\w){re.escape(topic.casefold())}(?!\w)", "", left)
        if count:
            found.append(topic)
    return sorted(found)


def rules_on(raw, title, part):
    """The newest final rules on a part that give subjects."""
    path = raw / f"fr/{title}-{part}.json"
    held = json.loads(path.read_text()).get("results", []) if path.exists() else []
    return [r for r in held if r["type"] == "Rule" and r["full_text_xml_url"] and r["topics"]][:RULES_READ]


def read_subjects(raw, title, part):
    """(topic, rule, date) from the newest rule that lists subjects for this part."""
    for rule in rules_on(raw, title, part):
        text = raw / f"frxml/{rule['document_number']}.xml"
        if text.exists():
            alone = len(rule["cfr_references"]) == 1
            if topics := read_terms(text.read_bytes(), title, part, rule["topics"], alone):
                return [(topic, rule["document_number"], rule["publication_date"]) for topic in topics]
    return []


def fetch(raw):
    held = {(r["title"], r["part"]): r["subjects"] for r in read_rows(PARTS)}
    fields = ("document_number", "publication_date", "type", "topics", "cfr_references", "full_text_xml_url")
    chosen = "".join(f"&fields[]={field}" for field in fields)
    for title, date in fetch_structure(raw).items():
        need(get(f"{ECFR}/versioner/v1/full/{date}/title-{title}.xml", raw / f"full/title-{title}.xml", 2))
        for part, *_ in read_places(json.loads((raw / f"structure/title-{title}.json").read_text())):
            if held.get((title, part)) == INDEX or not re.fullmatch(r"[0-9]+(?:-[0-9]+)*", part):
                continue
            asked = f"conditions[cfr][title]={title}&conditions[cfr][part]={part}&conditions[type][]=RULE"
            need(
                get(
                    f"{REGISTER}/documents.json?{asked}&per_page=100&order=newest{chosen}",
                    raw / f"fr/{title}-{part}.json",
                )
            )
            for rule in rules_on(raw, title, part):
                get(rule["full_text_xml_url"], raw / f"frxml/{rule['document_number']}.xml")
        print(f"  title {title}, {date}", flush=True)


def write(raw):
    if (raw / "agencies.json").read_bytes() != AGENCIES.read_bytes():
        raise SystemExit(
            "The eCFR changed its list of agencies. Match the new ones first, as in research/evidence/ecfr-agency-parts-2026-12-26."
        )
    rows = {(r["title"], r["part"]): r for r in read_rows(PARTS)}
    now, subjects = {}, []
    for entry in json.loads((raw / "titles.json").read_text())["titles"]:
        title, date = str(entry["number"]), entry["latest_issue_date"]
        if not date:
            continue
        text = read_part_text(raw / f"full/title-{title}.xml")
        for part, place, heading in read_places(json.loads((raw / f"structure/title-{title}.json").read_text())):
            key = title, part
            row = {"title": title, "part": part, "edition": date, **place, "heading": heading, **text[part]}
            if rows.get(key, {}).get("subjects") == INDEX:
                row["subjects"] = INDEX
            elif found := read_subjects(raw, title, part):
                row["subjects"] = found[0][1]
                subjects += [dict(zip(SUBJECT_COLUMNS, (*key, *each), strict=True)) for each in found]
            now[key] = row
    gone = {key: {**row, "state": row["state"] or GONE} for key, row in rows.items() if key not in now}
    write_rows(PARTS, COLUMNS, sorted((now | gone).values(), key=order))
    write_rows(SUBJECTS, SUBJECT_COLUMNS, sorted(subjects, key=order))
    print(f"{len(now):,} parts in force and {len(gone):,} that have left")


def compare(before, after):
    """What changed between two readings of the parts in force, one line for each change."""
    lines = [f"New: {t} CFR {p}, {after[t, p]['heading']}" for t, p in after.keys() - before.keys()]
    lines += [f"Gone: {t} CFR {p}, {before[t, p]['heading']}" for t, p in before.keys() - after.keys()]
    for t, p in after.keys() & before.keys():
        was, now = before[t, p], after[t, p]
        if was["heading"] != now["heading"]:
            lines.append(f"Renamed: {t} CFR {p}, from {was['heading']} to {now['heading']}")
        if any(was[level] != now[level] for level in LEVELS):
            lines.append(f"Moved: {t} CFR {p}, {now['heading']}")
    return lines


def check():
    """Compare parts, places and headings. Notes and subjects are not compared, because they need the full text."""
    before = {(r["title"], r["part"]): r for r in in_force()}
    with TemporaryDirectory() as folder:
        raw = Path(folder)
        after = {
            (title, part): {**dict.fromkeys(LEVELS, ""), **place, "heading": heading}
            for title in fetch_structure(raw)
            for part, place, heading in read_places(json.loads((raw / f"structure/title-{title}.json").read_text()))
        }
        agencies = (raw / "agencies.json").read_bytes() != AGENCIES.read_bytes()
    lines = compare(before, after)
    lines += ["The list of agencies changed"] * agencies
    print("\n".join(sorted(lines)) or "Nothing changed")
    return bool(lines)


def main():
    if sys.argv[1:] == ["check"]:
        raise SystemExit(check())
    if len(sys.argv) != 3 or sys.argv[1] not in ("fetch", "write"):
        raise SystemExit(__doc__)
    {"fetch": fetch, "write": write}[sys.argv[1]](Path(sys.argv[2]))


if __name__ == "__main__":
    main()
