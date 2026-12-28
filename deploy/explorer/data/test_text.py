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


def test_writer_keeps_exact_codes_and_rider_titles_out_of_prefix_postings(tmp_path, monkeypatch):
    monkeypatch.setattr(write, "KEY_FILES", 4)
    records = Records()
    records.add("lcsh", "sh85027699", "Coffee", code="sh85027699", alts=[["Coffee beans"], ["sh85027699"]])
    records.add("law", "116-260", "Consolidated Appropriations Act", alts=[[f"Water projects {i}"] for i in range(60)])
    records.add("law", "1", "Clean Water Act", alts=[["Pollution control"]])
    records.add("sam-org", "1", "OFFICE OF INSPECTOR GENERAL")
    records.add("sam-org", "2", "OFFICE OF INSPECTOR GENERAL")
    records.add("omb-form", "3", "Survey")
    records.add("omb-form", "4", "Survey")
    records.add("sam-org", "5", "Agriculture")
    records.add("sam-org", "6", "Transportation")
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
    for word, count, length in json.loads(block[4:end]):
        # This fixture fits in one byte per record number.
        assert count == length
        hits[word] = [rows[j]["k"] for j in accumulate(block[end : end + length])]
        end += length
    assert "sh85027699" not in hits and "projects" not in hits
    assert hits["beans"] == ["sh85027699"]
    assert hits["water"] == hits["pollution"] == ["1"]
    assert hits["appropriations"] == ["116-260"]
    for name, key in (("sh85027699", "sh85027699"), ("water projects 52", "116-260")):
        hashed = place("=" + name)
        shard = tmp_path / f"k/{hashed[0] % write.KEY_FILES}.bin"
        table = struct.iter_unpack("<III", gzip.decompress(shard.read_bytes()))
        assert [rows[n]["k"] for a, b, n in table if (a, b) == hashed] == [key]
