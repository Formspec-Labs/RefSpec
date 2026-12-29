"""What RefSpec's own notes say to a visitor.

The registry and the ID definitions hold notes from one maintainer to another: "no held roster", "never a merge key",
"FR 103" for an agency's number, which looks like a page of the Federal Register. They stay as they are, because they
record how a decision was made. `plain.json` holds what the explorer prints in their place, and a build stops at a note
that would print the maintainers' words.

build.py runs this on every agency, code and kind of ID. It can also run alone on a folder that is already built:

    uv run --with orjson python deploy/explorer/data/plain.py SITE_DATA
"""

import gzip
import json
import re
import sys
from functools import cache
from pathlib import Path

from write import MANIFEST_FILE

INTERNAL = re.compile(
    r"\bheld\b|\broster|merge key|batch\d|\bG2\b|REF-\d|urn:|\bsealed\b|\bDefer\b|same-entity|\bin hand\b|crosswalk"
    r"|adjudicat|HTTP \d|\bthe owner\b|alias round|_id\b|\bGEOID \(|<uuid>|slug|cross-stack|\bODCS\b|(?<!\d )\bFR \d{1,3}\b",
    re.IGNORECASE,
)
# The registry's number for an agency. "82 FR 1192" is a page, and has a volume before it.
AGENCY = r"(?<!\d )\bFR \d{1,3}\b"


@cache
def notes():
    return json.loads(Path(__file__).with_name("plain.json").read_text("utf8"))


def name_note(text):
    """Why a name is an agency's, without the numbers and the lists that only maintainers know."""
    if text.startswith("Derived from the pinned rosters"):
        return "RefSpec worked it out from the Federal Register's name for the agency, by a fixed rule."
    text = re.sub(rf"{AGENCY}('s name)? is ('[^']+')", r"The Federal Register's name for it is \2", text)
    text = re.sub(rf" \({AGENCY}\)", "", text)
    text = re.sub(rf"\({AGENCY}[,;] ", "(", text)
    text = re.sub(rf", {AGENCY}\)", ")", text)
    text = re.sub(r"(?:[;,] |,? and |,? but )?\bno held roster (?:holds|contains|names)[^.;,]*", "", text)
    return re.sub(r"\bholds (it|its|only|their)\b", r"lists \1", text).replace(" .", ".")


def citation(cite):
    """A public record's name, without the registry's number for the agency."""
    cite = re.sub(
        r"^Federal Register agency roster (?:description|record)(?: of)? \d+, ", "Federal Register's page on the ", cite
    )
    return re.sub(r", the first \w+ document tagged FR \d+$", "", cite)


def event_key(event):
    """A change is known by its day and the first agency that it began with."""
    return f"{event['date']} {event['from'][0][0].partition('/')[2]}"


def speak(slug, local, x, about, *, matched=False):
    """Put plain words in a record's notes, and return its description."""
    said, key = notes(), f"{slug}/{local}"
    if slug == "id":
        # A definition's usage note is for the people who load the codes. Only a rewritten one is for a visitor.
        x["usage"] = said["usage"].get(local)
        about = said["about"].get(local, about)
    if matched:  # A later decision found the agency.
        x.pop("unmatched", None)
    if x.get("unmatched"):
        x["unmatched"] = said["unmatched"].get(local, x["unmatched"])
    for event in x.get("events", []) if slug == "agency" else ():
        note = said["events"].get(event_key(event))
        if note is None:
            raise SystemExit(f"plain.json has no words for the change {event_key(event)!r}")
        event["became"] = note.get("became", False)
        if note.get("closed"):  # The work had moved before the day that the agency closed.
            event["closed"] = True
        if note.get("renamed_since"):  # The agency that took the work had another name then.
            event["renamedSince"] = True
        took = note.get("took", {})
        names = {there: name for there, name, *_ in event["to"]}
        event["to"] = [[there, name, took.get(there.partition("/")[2])] for there, name in names.items()]
        event["records"] = [[citation(cite), url] for cite, url in event.get("records", [])]
        event["why"], event["basis"] = [note["why"]] if "why" in note else [], None
    if x.get("closed"):
        x["closed"] = [x["closed"][0], said["closed"].get(local, x["closed"][1]), x["closed"][2]]
    if "no" in x:
        x["no"] = [[name, why] for name, why in said["no"].get(local, [])]
    if slug == "agency":
        for name in x.get("names", []):
            name[2] = said["names"].get(name[0]) or name_note(name[2])
        if quote := said["ended"].get(local):
            if quote not in " ".join((about or "").split()):
                raise SystemExit(f"The Federal Register's description of {key} no longer says {quote!r}")
            x["ended"] = quote
    shown = [x.get("usage"), x.get("unmatched"), *[w for e in x.get("events", []) for w in e.get("why", [])]]
    shown += [took for e in x.get("events", []) for *_, took in e["to"]] if slug == "agency" else []
    shown += [cite for e in x.get("events", []) for cite, _ in e.get("records", [])] if slug == "agency" else []
    shown += [n[2] for n in x.get("names", [])] if slug == "agency" else []
    shown += [why for _, why in x.get("no", [])] + (x["closed"][1:2] if x.get("closed") else [])
    shown += [about] if slug == "id" else []
    for text in shown:
        if text and (found := INTERNAL.search(text)):
            raise SystemExit(f"{key} would show visitors a maintainers' note ({found[0]!r}): {text[:160]}")
    return about


def status(local, x, before):
    """What a page and a search result say of an agency that is gone."""
    onward = [
        e
        for e in x.get("events", [])
        if not e.get("open") and any(there == f"agency/{local}" for there, _ in e["from"])
    ]
    if onward and all(e["became"] for e in onward):
        return "Renamed"
    return before or ("Closed" if x.get("ended") else None)


SPOKEN = {"agency", "regsgov", "id"}


def speak_plainly(records):
    """Give every agency, code and kind of ID its plain words. An agency that its publisher says has ended is closed."""
    matched = {end for a, b, group, *_ in records.edges if group == "same" for end in (a, b)}
    for index, row in enumerate(records.rows):
        if row["list"] in SPOKEN:
            row["about"] = speak(row["list"], row["local"], row["x"], row.get("about"), matched=index in matched)
            if row["list"] == "agency":
                row["status"] = status(row["local"], row["x"], row.get("status"))


def speak_in(out):
    """The same for built data. Search results keep an agency's old status until the next full build."""
    path = out / MANIFEST_FILE
    if not path.exists():
        path = out / "manifest-2.json"
    manifest = json.loads(path.read_text("utf8"))
    slugs = [entry["slug"] for entry in manifest["lists"]]
    for path in sorted((out / manifest["version"] / "d").glob("*.bin")):
        rows = json.loads(gzip.decompress(path.read_bytes()))
        spoken = [row for row in rows if slugs[row["l"]] in SPOKEN]
        for row in spoken:
            x = row.setdefault("x", {})
            matched = any(group == "same" for group, *_ in row.get("e", []))
            if about := speak(slugs[row["l"]], row["k"], x, row.get("d"), matched=matched):
                row["d"] = about
            if slugs[row["l"]] == "agency" and (now := status(row["k"], x, row.get("s"))):
                row["s"] = now
        if spoken:
            data = json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode()
            path.write_bytes(gzip.compress(data, 9, mtime=0))


if __name__ == "__main__":
    speak_in(Path(sys.argv[1]))
