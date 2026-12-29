import gzip
import json
import struct
import unicodedata
from itertools import accumulate
from pathlib import Path

import pytest
import write
from read import Records
from text import fold, place, tokens

CASES = json.loads((Path(__file__).parents[1] / "text-cases.json").read_text())


@pytest.mark.parametrize(("text", "want"), CASES["tokens"])
def test_words_match_the_shared_cases(text, want):
    assert tokens(text) == want


@pytest.mark.parametrize(("text", "want"), CASES["place"])
def test_each_text_is_filed_where_the_shared_cases_say(text, want):
    assert [*place(text)] == want


@pytest.mark.parametrize(("text", "want"), CASES["fold"])
def test_folded_names_match_the_shared_cases(text, want):
    assert fold(text) == want


def test_zero_combining_class_marks_join_the_same_word_as_in_the_browser():
    # The old test kept all three, splitting a single word. U+034F occurs in GND 4189173-9.
    for mark in ("\u034f", "\u0903", "\u20dd"):
        assert not unicodedata.combining(mark)
        assert tokens(f"wa{mark}ter") == ["water"]
    assert tokens("wa-ter") == ["wa", "ter"]


def test_writer_indexes_whole_laws_and_highways_but_keeps_riders_and_authority_codes_exact(tmp_path, monkeypatch):
    monkeypatch.setattr(write, "KEY_FILES", 4)
    records = Records()
    records.add("lcsh", "sh85027699", "Coffee", code="sh85027699", alts=[["Coffee beans"], ["sh85027699"]])
    riders = [[f"Water projects {i}", [], [134, 1186 + i]] for i in range(60)]
    records.add(
        "law",
        "116-260",
        "Consolidated Appropriations Act",
        alts=[[name] for name, _, _ in riders],
        x={"act": ["2020-12-27", "134 Stat. 1182"], "names": riders},
    )
    records.add("law", "1", "Clean Water Act", alts=[["Pollution control"]])
    records.add("sam-org", "1", "OFFICE OF INSPECTOR GENERAL")
    records.add("sam-org", "2", "OFFICE OF INSPECTOR GENERAL")
    records.add("omb-form", "3", "Survey")
    records.add("omb-form", "4", "Survey")
    records.add("sam-org", "5", "Agriculture")
    records.add("sam-org", "6", "Transportation")
    for key, title, short, volume, page in (
        ("117-168", "Sergeant First Class Heath Robinson Act", "Honoring our PACT Act of 2022", 136, 1759),
        ("114-94", "Fixing America's Surface Transportation Act", "FAST Act", 129, 1312),
        ("112-141", "Moving Ahead for Progress in the 21st Century Act", "MAP-21", 126, 405),
    ):
        names = [[short, [], [volume, page]], [title, [], [volume, page]]]
        names.extend([f"Rider {i}", [], [volume, page + i]] for i in range(1, 15))
        records.add(
            "law",
            key,
            title,
            alts=[[name] for name, _, _ in names if name != title],
            x={"act": ["", f"{volume} Stat. {page}"], "names": names},
        )
    records.add(
        "lcsh",
        "sh2006006840",
        "State Highway 1 (N.Z.)",
        code="sh2006006840",
        alts=[[s] for s in ("SH1", "SH5", "SH43", "SH12345678A", "sh12345678", "sh123456789", "sh1234567890")],
    )
    records.edges.extend(
        [
            (3, 7, "parent", "children", 0),
            (4, 8, "parent", "children", 0),
            (5, 7, "runby", "forms", 0),
            (6, 7, "runby", "forms", 0),
            (6, 8, "broader", "narrower", 0),
        ]
    )
    metadata = dict.fromkeys(("rights", "publisher", "name", "about", "source", "date"), "")
    lists = {
        slug: {**metadata, "slug": slug, "collection": collection}
        for slug, collection in [
            ("lcsh", "subjects"),
            ("law", "laws"),
            ("sam-org", "agencies"),
            ("omb-form", "agencies"),
        ]
    }
    write.write(records, lists, [], tmp_path, {})
    assert write.WEIGHT["lcsh"] == write.COLLECTION_WEIGHT["subjects"]
    rows = json.loads(gzip.decompress((tmp_path / "d/0.bin").read_bytes()))
    assert {(row["k"], row["p"]) for row in rows if "p" in row} == {
        ("1", "under Agriculture"),
        ("2", "under Transportation"),
        ("3", "under Agriculture"),
        ("4", "under Transportation"),
    }
    block = gzip.decompress((tmp_path / "w/0.bin").read_bytes())
    end = 4 + int.from_bytes(block[:4], "little")
    hits = {}
    for word, count, *lengths in json.loads(block[4:end]):
        # This fixture fits in one byte per record number.
        assert count == sum(lengths)
        hits[word] = []
        for length in lengths:
            hits[word].extend(rows[j]["k"] for j in accumulate(block[end : end + length]))
            end += length
    assert end == len(block)
    assert (
        not {"sh85027699", "sh2006006840", "sh12345678", "sh123456789", "sh1234567890", "projects", "rider"}
        & hits.keys()
    )
    assert all(hits[s] == ["sh2006006840"] for s in ("sh1", "sh5", "sh43", "sh12345678a"))
    assert hits["pact"] == ["117-168"] and "117-168" in hits["act"]
    assert hits["fast"] == ["114-94"] and "114-94" in hits["act"]
    assert hits["map"] == hits["21"] == ["112-141"]
    assert hits["beans"] == ["sh85027699"]
    assert hits["water"] == hits["pollution"] == ["1"]
    assert hits["appropriations"] == ["116-260"]
    for name, key in (("=sh85027699", "sh85027699"), ("~water projects 52", "116-260")):
        hashed = place(name)
        shard = tmp_path / f"k/{hashed[0] % write.KEY_FILES}.bin"
        table = struct.iter_unpack("<III", gzip.decompress(shard.read_bytes()))
        assert [rows[n]["k"] for a, b, n in table if (a, b) == hashed] == [key]


def test_rider_filter_requires_page_evidence_and_honors_any_start_page_citation():
    names = [
        ["Title", [], [140, 173]],
        ["Alias", [], [140, 173]],
        ["Alias", [], [140, 175]],
        ["Division", [], [140, 175]],
        ["Undated", [], None],
        ["Renamed", [], [141, 201]],
    ]
    assert write.law_riders({"label": "Title", "x": {"names": names}}) == {"Division"}
    assert write.law_riders({"x": {}}) == set()


def test_shared_opening_page_preserves_short_titles_filed_with_the_whole_law():
    names = [
        ["Whole law", [["15", "9001"], ["42", "201"]], [134, 281]],
        ["Short title", [["15", "9001"]], [134, 281]],
        ["Other name", [["15", "9010"]], [134, 281]],
        ["Separate division", [["7", "7901"]], [134, 281]],
        ["Later division", [["15", "9001"]], [134, 313]],
    ]
    assert write.law_riders({"label": "Whole law", "x": {"names": names}}) == {"Separate division", "Later division"}
