import gzip
import json
import struct

import build
import pytest
import write
from read import Records
from text import place, tokens


def one_list(slug, collection):
    metadata = dict.fromkeys(("rights", "publisher", "name", "about", "source", "date"), "")
    return {slug: {**metadata, "slug": slug, "collection": collection}}


def test_format_three_separates_names_fields_and_packed_lengths(tmp_path, monkeypatch):
    assert build.FORMAT == 3 and build.MANIFEST_FILE == "manifest-3.json"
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

    for name in ("water board", "water council", "wb"):
        assert ids("=" + name) == [1] and not ids("~" + name)
    for name in ("water utility", "river office"):
        assert ids("~" + name) == [1] and not ids("=" + name)
    assert not ids("~under administration")
    block = read("w/0")
    offset = 4 + int.from_bytes(block[:4], "little")
    streams = {}
    for word, count, *sizes in json.loads(block[4:offset]):
        streams[word] = (count, sizes, list(block[offset : offset + sum(sizes)]))
        offset += sum(sizes)
    assert offset == len(block)
    assert streams["river"] == (2, [1, 1], [0, 1])
    assert streams["water"] == (2, [1, 1], [1, 0])  # Never count the same term in both fields.
    assert streams["administration"] == streams["utility"] == (1, [0, 1], [1])
    assert streams["council"] == (1, [1], [1])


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
