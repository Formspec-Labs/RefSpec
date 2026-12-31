"""Visitors read plain words, and a build stops at a maintainers' note."""

import gzip
import json
import shutil

import pytest
from extra import read_closures
from plain import INTERNAL, citation, event_key, name_note, notes, speak, speak_in, speak_plainly, status
from read import DEFINITIONS, ROOT, Records
from write import MANIFEST_FILE, pack

from refspec.atlas import agency_history


def test_every_plain_text_passes_its_own_guard():
    texts = []

    def walk(value):
        if isinstance(value, str):
            texts.append(value)
        elif isinstance(value, dict):
            [walk(v) for v in value.values()]
        elif isinstance(value, list):
            [walk(v) for v in value]

    walk(notes())
    assert len(texts) > 150
    assert [text for text in texts if INTERNAL.search(text)] == []


@pytest.mark.parametrize(
    ("slug", "x", "about"),
    [
        ("regsgov", {"unmatched": "no held entity roster contains a same-entity resource"}, None),
        ("id", {}, "An attribute, never a merge key."),
        ("agency", {"names": [["usda", "same", "See batch2:fr290", []]]}, None),
        ("agency", {"names": [["usda", "same", "See FR 12.", []]]}, None),
    ],
)
def test_a_maintainers_note_stops_the_build(slug, x, about):
    with pytest.raises(SystemExit, match="maintainers' note"):
        speak(slug, "not-in-plain-json", x, about)


def test_a_new_change_needs_words_and_a_changed_description_stops():
    event = {"date": "2030-01-01", "from": [["agency/new", "New"]], "to": [["agency/newer", "Newer", None]], "why": []}
    with pytest.raises(SystemExit, match="no words for the change"):
        speak("agency", "new", {"events": [event]}, None)
    with pytest.raises(SystemExit, match="no longer says"):
        speak("agency", "mines-bureau", {}, "It mines.")


def test_a_rename_differs_from_work_that_moved():
    def told(date, first, to):
        event = {
            "date": date,
            "from": [[f"agency/{first}", first]],
            "to": [[f"agency/{to}", to, "sealed"]],
            "why": ["x"],
            "basis": "y",
        }
        x = {"events": [event]}
        speak("agency", first, x, None)
        return x["events"][0]

    assert told("2002-04-18", "export-administration-bureau", "industry-and-security-bureau")["became"] is True
    moved = told("2011-10-19", "thrift-supervision-office", "federal-deposit-insurance-corporation")
    assert moved["became"] is False
    assert moved["to"][0][2] == "State savings associations."
    assert moved["basis"] is None
    assert event_key(moved) in notes()["events"]


def test_a_name_note_loses_the_registrys_numbers_and_keeps_a_page():
    assert name_note("FR 103's name is 'Defense Department', see 82 FR 1192.") == (
        "The Federal Register's name for it is 'Defense Department', see 82 FR 1192."
    )


def test_speaking_twice_changes_nothing():
    x = {"unmatched": "no held roster"}
    speak("regsgov", "PRES", x, None)
    once = json.dumps(x)
    speak("regsgov", "PRES", x, None)
    assert json.dumps(x) == once


@pytest.mark.parametrize("filename", [MANIFEST_FILE, "manifest-2.json"])
def test_standalone_rewrite_reads_the_numbered_manifest(tmp_path, filename):
    (tmp_path / filename).write_text(json.dumps({"version": "fixture", "lists": [{"slug": "regsgov"}]}))
    if filename == MANIFEST_FILE:
        (tmp_path / "manifest-2.json").write_text("stale")
    path = tmp_path / "fixture/d/0.bin"
    pack(path, json.dumps([{"l": 0, "k": "PRES", "x": {"unmatched": "no held roster"}}]).encode())
    speak_in(tmp_path)
    [row] = json.loads(gzip.decompress(path.read_bytes()))
    assert row["x"]["unmatched"] == notes()["unmatched"]["PRES"]


def test_every_kind_of_id_has_words_for_visitors():
    assert ROOT.exists()
    for path in DEFINITIONS.glob("*.json"):
        item = json.loads(path.read_text())
        speak("id", path.stem, {}, item.get("description"))


def test_a_citation_loses_the_registrys_numbers():
    assert (
        citation("Federal Register agency roster description of 41, X Board")
        == "Federal Register's page on the X Board"
    )
    assert citation("91 FR 73616 (2026-11-16), the first Register document tagged FR 627") == "91 FR 73616 (2026-11-16)"


def test_a_matched_code_does_not_say_that_nothing_matches():
    x = {"unmatched": "no held roster"}
    speak("regsgov", "MMA", x, None, matched=True)
    assert "unmatched" not in x


def test_a_renamed_agency_was_not_replaced():
    event = {"from": [["agency/old", "Old"]], "became": True}
    assert status("old", {"events": [event]}, "Replaced by another agency") == "Renamed"
    assert (
        status("old", {"events": [{**event, "became": False}]}, "Replaced by another agency")
        == "Replaced by another agency"
    )
    assert status("new", {"events": [event]}, None) is None
    assert status("mines", {"ended": "It ended."}, None) == "Closed"


@pytest.fixture
def agencies():
    records = Records()
    roster = ROOT / "tests/fixtures/federal_register_native_controls/fr-agencies-2026-12-05.json"
    for agency in json.loads(roster.read_text()):
        records.add(
            "agency", agency["slug"], agency["name"], about=agency["description"], status=None, x={"fr": agency["id"]}
        )
    return records


def test_closures_only_use_reviewed_history(agencies, monkeypatch, tmp_path):
    history = tmp_path / "resources/agency_history"
    shutil.copytree(ROOT / "src/refspec/resources/agency_history", history)
    monkeypatch.setattr(agency_history, "files", lambda package: tmp_path)
    (history / "unreviewed.json").write_text("unreviewed")
    read_closures(agencies)
    target = history / "2026-12-31.json"
    target.write_bytes(target.read_bytes() + b" ")
    with pytest.raises(ValueError, match="agency history differs"):
        read_closures(agencies)


def test_closure_explanations_stand_alone_without_a_date_sentence(agencies):
    read_closures(agencies)
    speak_plainly(agencies)
    for slug, text in notes()["closed"].items():
        assert agencies.at(f"agency/{slug}")["x"]["closed"][1] == text
        assert text and "on this day" not in text.lower()


def test_literacy_institute_is_closed_despite_the_registers_present_tense(agencies):
    read_closures(agencies)
    speak_plainly(agencies)
    institute = agencies.at("agency/national-institute-for-literacy")
    assert institute["status"] == "Closed"
    date, scope, url = institute["x"]["closed"]
    assert date == "2010-09-30" and url.startswith("https://www.archives.gov/")
    assert "20 U.S.C. § 9252" in scope and "July 1, 2015" in scope
    assert not agencies.at("agency/education-department")["status"]
