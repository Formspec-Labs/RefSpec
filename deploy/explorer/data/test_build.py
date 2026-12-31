import gzip
import json
import struct
from pathlib import Path

import build
import pytest
import write
from read import Records
from text import place, tokens
from write import MANIFEST_FILE

GRADUATED_SOURCES = (
    "src/refspec/text_norm.py",
    "src/refspec/atlas/agency_history.py",
    "src/refspec/section_laws.py",
    "src/refspec/subdivided_headings.py",
    "src/refspec/civic/__init__.py",
    "src/refspec/civic/agency_history.py",
    "src/refspec/civic/cfr.py",
    "src/refspec/civic/counties.py",
    "src/refspec/civic/counties_roster.py",
    "src/refspec/civic/courts.py",
    "src/refspec/civic/crosswalks.py",
    "src/refspec/civic/extra.py",
    "src/refspec/civic/laws.py",
    "src/refspec/civic/naics_hierarchy.py",
    "src/refspec/civic/pages.py",
    "src/refspec/civic/records.py",
    "src/refspec/civic/subjects.py",
    "src/refspec/civic/tables.py",
    "src/refspec/civic/writers.py",
)
CENSUS_INPUTS = (
    "research/evidence/us-counties-states-2026-12/sources.json",
    "research/evidence/us-counties-states-2026-12/national_state2020.txt.gz",
    "research/evidence/us-counties-states-2026-12/national_county2020.txt.gz",
    "research/evidence/us-counties-states-2026-12/ansi.html.gz",
)


def one_list(slug, collection):
    metadata = dict.fromkeys(("rights", "publisher", "name", "about", "source", "date"), "")
    return {slug: {**metadata, "slug": slug, "collection": collection}}


def test_version_includes_every_graduated_source():
    assert {build.ROOT / source for source in GRADUATED_SOURCES} == set(build.graduated_source_paths())


@pytest.mark.parametrize(
    "source",
    (
        *GRADUATED_SOURCES,
        *CENSUS_INPUTS,
        "research/evidence/law-names-and-house-rules-2026-12-29/short-titles.tsv.xz",
        "research/evidence/law-names-and-house-rules-2026-12-29/credits.tsv.xz",
        "src/refspec/resources/agency_history/2026-12-31.json",
    ),
)
def test_one_changed_source_byte_changes_the_explorer_version(monkeypatch, source):
    before = build.build_version({}, [])
    target = build.ROOT / source
    read = Path.read_bytes

    def changed(path):
        data = read(path)
        return bytes([data[0] ^ 1]) + data[1:] if path == target else data

    monkeypatch.setattr(Path, "read_bytes", changed)
    assert build.build_version({}, []) != before


def test_format_three_separates_names_fields_and_packed_lengths(tmp_path, monkeypatch):
    assert build.FORMAT == write.FORMAT == 3
    assert build.MANIFEST_FILE == MANIFEST_FILE == "manifest-3.json"
    monkeypatch.setattr(write, "KEY_FILES", 1)
    records = Records()
    records.add(
        "agency",
        "first",
        "Water Board",
        code="WB",
        also=["Water Council"],
        alts=[["Water utility"]],
        partof=["River Office"],
        part="under Administration",
    )
    records.add("agency", "second", "River", alts=[["Water"]])
    records.add("agency", "third", " ".join(["Ocean"] * 17))
    lists = one_list("agency", "agencies")
    manifest = write.write(records, lists, [], tmp_path, {"format": build.FORMAT})

    def read(name):
        return gzip.decompress((tmp_path / f"{name}.bin").read_bytes())

    titles = json.loads(read("t/0"))
    assert [t[0] for t in titles] == ["second", "first", "third"]
    assert read("len") == bytes([0x21, 0x0F])
    assert manifest["avgLength"] == sum(min(15, len(tokens(t[1]))) for t in titles) / 3
    table = list(struct.iter_unpack("<III", read("k/0")))

    def ids(key):
        return [n for a, b, n in table if (a, b) == place(key)]

    for name in ("water board", "water council", "water utility", "wb"):
        assert ids("=" + name) == [1] and not ids("~" + name)
    assert ids("~river office") == [1] and not ids("=river office")
    assert not ids("~under administration")
    block = read("w/0")
    offset = 4 + int.from_bytes(block[:4], "little")
    streams = {}
    for word, count, *sizes in json.loads(block[4:offset]):
        streams[word] = (count, sizes, list(block[offset : offset + sum(sizes)]))
        offset += sum(sizes)
    assert offset == len(block)
    assert streams["river"] == (2, [1, 1], [0, 1])
    assert streams["water"] == (2, [2], [0, 1])  # Each record counts once across all names.
    assert streams["administration"] == (1, [0, 1], [1])
    assert "under" not in streams
    assert streams["council"] == streams["utility"] == (1, [1], [1])


@pytest.mark.parametrize(("label", "lengths"), [(None, b""), ("—…?!", b"\x01")])
def test_lengths_are_defined_even_without_words(tmp_path, monkeypatch, label, lengths):
    monkeypatch.setattr(write, "KEY_FILES", 1)
    records = Records()
    if label:
        records.add("agency", "empty", label)
    manifest = write.write(records, one_list("agency", "agencies"), [], tmp_path, {})
    assert gzip.decompress((tmp_path / "len.bin").read_bytes()) == lengths
    assert manifest["avgLength"] == 1 and manifest["words"] == []
    assert len(gzip.decompress((tmp_path / "k/0.bin").read_bytes())) == 12 * len(records.rows)


def test_subdivision_badge_is_display_only(tmp_path, monkeypatch):
    monkeypatch.setattr(write, "KEY_FILES", 1)
    records = Records()
    records.add("lcsh", "sh99005716", "Housing", code="sh99005716")
    write.write(records, one_list("lcsh", "subjects"), [], tmp_path, {})
    [title] = json.loads(gzip.decompress((tmp_path / "t/0.bin").read_bytes()))
    assert title[5] == "LCSH subdivision"
    block = gzip.decompress((tmp_path / "w/0.bin").read_bytes())
    end = 4 + int.from_bytes(block[:4], "little")
    assert [word for word, *_ in json.loads(block[4:end])] == ["housing"]


def test_a_hub_cannot_buy_more_authority_past_512_links(tmp_path, monkeypatch):
    monkeypatch.setattr(write, "KEY_FILES", 1)
    records = Records()
    records.add("usc", "1-1", "Water", x={"laws": [None] * 512})
    records.add("usc", "1-2", "Water management", x={"laws": [None] * 1024})
    records.add("usc", "1-3", "Water supply", x={"laws": [None] * 256})
    lists = one_list("usc", "laws")
    write.write(records, lists, [], tmp_path, {})
    rows = json.loads(gzip.decompress((tmp_path / "t/0.bin").read_bytes()))
    assert [row[0] for row in rows] == ["1-1", "1-2", "1-3"]


def test_verified_headings_change_the_explorer_version(tmp_path, monkeypatch):
    verified = tmp_path / "verified-headings.tsv"
    verified.write_text("heading\tmarc\tline\nsh2001008962\t150\t14240\n")
    monkeypatch.setattr(build, "VERIFIED", verified)
    before = build.build_version({}, [])
    verified.write_text("heading\tmarc\tline\nsh2001008962\t150\t14241\n")
    assert build.build_version({}, []) != before


@pytest.mark.parametrize("attr", ["MATCHES", "HEADING_BUNDLE", "SPINE_MATCHES", "SPINE_BUNDLE"])
def test_v2_review_inputs_change_the_explorer_version(tmp_path, monkeypatch, attr):
    original = getattr(build, attr)
    copy = tmp_path / original.name
    raw = original.read_bytes()
    copy.write_bytes(raw)
    monkeypatch.setattr(build, attr, copy)
    before = build.build_version({}, [])
    copy.write_bytes(raw + b" ")
    assert build.build_version({}, []) != before


@pytest.mark.parametrize("evidence", ["AGENCY_MATCHES", "PLACE_MATCHES"])
def test_adding_or_changing_an_entity_link_changes_the_explorer_version(tmp_path, monkeypatch, evidence):
    original = getattr(build, evidence)
    path = tmp_path / original.name
    header, first, *_ = original.read_text().splitlines()
    monkeypatch.setattr(build, evidence, path)
    path.write_text(header + "\n")
    empty = build.build_version({}, [])
    path.write_text(f"{header}\n{first}\n")
    one = build.build_version({}, [])
    path.write_text(f"{header}\n{first} (rechecked)\n")
    assert len({empty, one, build.build_version({}, [])}) == 3


@pytest.mark.parametrize("attr", ["CROSSWALK_FILES", "AGROVOC_EVIDENCE_FILES"])
def test_crosswalk_and_agrovoc_evidence_files_change_the_explorer_version(tmp_path, monkeypatch, attr):
    originals = getattr(build, attr)
    copies = []
    for src in originals:
        dst = tmp_path / src.name
        dst.write_bytes(src.read_bytes())
        copies.append(dst)
    monkeypatch.setattr(build, attr, tuple(copies))
    before = build.build_version({}, [])
    copies[0].write_bytes(copies[0].read_bytes() + b"\n")
    assert build.build_version({}, []) != before
