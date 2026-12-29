import re
from collections import Counter
from dataclasses import replace
from pathlib import Path

import pyarrow as pa
import pytest

from conftest import missing_pinned_input
from deploy.ddk import courts_nos_tables as ddk
from refspec.civic import courts
from refspec.civic.records import read_code
from refspec.registry.courtlistener_codes import (
    COURTLISTENER_JURISDICTIONS_GAPS,
    CourtListenerAcquisitionError,
    CourtListenerSourceDriftError,
)
from refspec.registry.usc_section_oracle import UscSectionOracle
from refspec.spicyentities.keys import COURTLISTENER_COURT_ID_PATTERN


@pytest.fixture(scope="module")
def js_044():
    return courts.read_js_044()


@pytest.fixture(scope="module")
def oracle():
    return UscSectionOracle.from_repository(courts.REPO_ROOT)


@pytest.fixture(scope="module")
def courtlistener_capture():
    path = courts.courtlistener_source_path()
    if not path.is_file():
        missing_pinned_input("real CourtListener jurisdictions capture is unavailable")
    return path


@pytest.mark.usefixtures("courtlistener_capture")
def test_real_courts_and_authorities_build_as_arrow_tables():
    tables = ddk.courts_nos_tables()
    assert {name: table.num_rows for name, table in tables.items()} == {
        "courtlistener-courts": 3359,
        "nature-of-suit-authorities": 42,
    }
    for name, table in tables.items():
        assert table.schema == ddk.COURTS_NOS_SCHEMAS[name]
        keys = ddk.COURTS_NOS_TABLES[name].keys.split()
        assert table.group_by(keys).aggregate([]).num_rows == table.num_rows
        for field in table.schema:
            if field.name in keys:
                assert not field.nullable
            if not field.nullable:
                assert table[field.name].null_count == 0

    table = tables["courtlistener-courts"]
    assert "parent_court_id" not in table.column_names
    rows = {row["court_id"]: row for row in table.to_pylist()}
    assert all(re.fullmatch(COURTLISTENER_COURT_ID_PATTERN, court_id) for court_id in rows)
    assert [row["source_ordinal"] for row in rows.values()] == list(range(3359))
    assert {row["source_sha256"] for row in rows.values()} == {courts.COURTLISTENER_PIN.expected_sha256}
    assert Counter(row["in_use"] for row in rows.values()) == {True: 472, False: 2887}
    assert sum(row["citation_abbreviation"] is not None for row in rows.values()) == 2061
    assert [key for key, row in rows.items() if row["jurisdiction_type"] is None] == ["ohctapp1"]
    assert [key for key, row in rows.items() if row["jurisdiction_type_is_malformed"]] == ["njcirctsussex"]
    assert rows["njcirctsussex"]["jurisdiction_type"] == "St"
    assert rows["scotus"]["start_date"] == "1789-09-24"
    assert rows["scotus"]["end_date"] is None
    assert rows["scotus"]["modified_at"] == "2014-10-30T18:59"
    for court_id in ("txctapp13A", "txctapp13B"):
        assert rows[court_id]["resource_url"] == f"https://www.courtlistener.com/?court={court_id}"
        assert read_code("court", "", [court_id]) == (court_id, None, [])


@pytest.mark.parametrize(
    ("notes", "result"),
    [
        (["txctapp13A", "Tex. App."], ("txctapp13A", None, ["Tex. App."])),
        (["Tex. App.", "txctapp13B"], ("txctapp13B", None, ["Tex. App."])),
        (["SCOTUS", "scotus"], ("scotus", None, ["SCOTUS"])),
        (["1st Cir.", "ca1"], ("ca1", None, ["1st Cir."])),
        (["Alaska"], (None, None, ["Alaska"])),
        (["txctapp13C"], (None, None, ["txctapp13C"])),
    ],
)
def test_court_notations_keep_citation_abbreviations(notes, result):
    assert read_code("court", "", notes) == result


def test_real_js_044_citations_keep_fields_spans_and_refusals(js_044, oracle):
    assert len(js_044.entries) == 93
    rows = courts.extract_nature_of_suit_authorities(js_044, oracle)
    by_key = {(row["nos_code"], row["canonical_ref"], row["source_field"]): row for row in rows}
    assert Counter(row["authority_type"] for row in rows) == {
        "usc_section": 38,
        "usc_range": 2,
        "public_law": 1,
        "statute_at_large": 1,
    }
    usc = [row for row in rows if row["authority_type"].startswith("usc_")]
    assert len({row["nos_code"] for row in usc}) == 29
    assert {row["oracle_verdict"] for row in usc} == {"exists"}
    assert {row["canonical_ref"] for row in usc if row["authority_type"] == "usc_range"} == {"40:3131-3134", "15:12-27"}
    assert {row["nos_code"] for row in usc if row["open_ended"]} == {"330", "448"}

    liability = by_key["330", "45:51", "description"]
    printed = "45 U.S.C. § 51, et. seq."
    description = js_044.entry_by_code("330").description
    assert liability["source_text"] == printed
    assert (liability["char_start"], liability["char_end"]) == (description.index(printed), len(description))
    assert liability["parser_refusal"] is None
    assert liability["usc_section_end"] is None
    education = by_key["448", "20:1681", "description"]
    assert education["source_text"] == "20 U.S.C. § 1681 et seq."
    assert education["parser_refusal"] == "usc_open_ended_reference_unresolved"
    assert education["usc_section_end"] is None
    assert by_key["625", "21:881", "title"]["source_text"] == "21 U.S.C. § 881"
    assert by_key["871", "26:7609", "title"]["source_text"] == "26 USC 7609"
    law = by_key["871", "94-455", "description"]
    assert (law["public_law"], law["source_text"], law["oracle_verdict"]) == ("94-455", "P.L. 94-455", None)
    assert by_key["376", "31:3729(a)", "title"]["pinpoint"] == "(a)"
    assert by_key["376", "31:3730", "description"]["source_text"] == "31 U.S.C. § 3730"
    statute = by_key["400", "46-Stat-21", "description"]
    assert (statute["statute_volume"], statute["statute_page"], statute["source_text"]) == (46, 21, "46 Stat. 21")
    assert statute["oracle_verdict"] is None
    assert {row["canonical_ref"] for row in rows if row["nos_code"] == "443"} == {"42:3601"}
    assert not {"442", "863", "690"} & {row["nos_code"] for row in rows}
    for row in rows:
        entry = js_044.entry_by_code(row["nos_code"])
        field = getattr(entry, row["source_field"])
        assert field[row["char_start"] : row["char_end"]] == row["source_text"]
        assert row["source_sha256"] == courts.JS_044_SHA256


@pytest.mark.parametrize("citation", ["42 U.S.C. § 999999", "42 U.S.C. § 405 - 999999"])
def test_js_044_refuses_unverified_sections_and_range_endpoints(js_044, oracle, citation):
    entry = replace(js_044.entry_by_code("448"), description=f"Action under {citation}")
    source = replace(js_044, entries=(entry,))
    assert oracle.section_verdict(42, "405").verdict == "exists"
    assert oracle.section_verdict(42, "999999").verdict != "exists"
    with pytest.raises(ValueError, match=r"JS-044 448 description: U.S. Code section 42:999999"):
        courts.extract_nature_of_suit_authorities(source, oracle)


def test_js_044_checks_the_appendix_instead_of_the_main_title(js_044, oracle):
    entry = replace(js_044.entry_by_code("448"), description="Action under 42 U.S.C. App. § 405")
    assert oracle.section_verdict(42, "405").verdict == "exists"
    assert oracle.section_verdict(42, "405", appendix=True).verdict != "exists"
    with pytest.raises(ValueError, match=r"U.S. Code appendix section 42:405 has oracle verdict"):
        courts.extract_nature_of_suit_authorities(replace(js_044, entries=(entry,)), oracle)


def test_js_044_refuses_an_unparsed_range_instead_of_linking_its_start(js_044, oracle):
    entry = replace(js_044.entry_by_code("448"), description="Action under 42 U.S.C. § 405 - 404zzzz")
    with pytest.raises(ValueError, match="usc_range_unresolved"):
        courts.extract_nature_of_suit_authorities(replace(js_044, entries=(entry,)), oracle)


def test_js_044_does_not_infer_authorities_from_bare_prose(js_044, oracle):
    entry = replace(
        js_044.entry_by_code("448"),
        title="Section 405(g) appeal",
        description="An action under Title VII or under the Privacy Act.",
    )
    assert courts.extract_nature_of_suit_authorities(replace(js_044, entries=(entry,)), oracle) == []


def test_js_044_keeps_first_occurrence_separately_for_each_field(js_044, oracle):
    entry = replace(
        js_044.entry_by_code("448"),
        title="Review under 42 USC 405",
        description="Under 42 U.S.C. § 405, then 42 USC 405.",
    )
    found = courts.extract_nature_of_suit_authorities(replace(js_044, entries=(entry,)), oracle)
    assert [
        (r["source_field"], r["canonical_ref"], r["char_start"], r["char_end"], r["source_text"]) for r in found
    ] == [
        ("title", "42:405", 13, 23, "42 USC 405"),
        ("description", "42:405", 6, 21, "42 U.S.C. § 405"),
    ]


def test_js_044_rejects_same_length_layout_digest_drift(tmp_path):
    bad_layout = tmp_path / courts.JS_044_LAYOUT.name
    payload = courts.JS_044_LAYOUT.read_bytes()
    changed = payload.replace(b"Civil Nature of Suit", b"civil Nature of Suit", 1)
    assert changed != payload and len(changed) == len(payload)
    bad_layout.write_bytes(changed)
    with pytest.raises(ValueError, match="JS-044 layout digest drift"):
        courts.read_js_044(bad_layout)


def test_courts_reject_same_length_capture_digest_drift(courtlistener_capture, tmp_path, monkeypatch):
    bad_capture = tmp_path / courts.COURTLISTENER_FILENAME
    payload = courtlistener_capture.read_bytes()
    changed = payload.replace(b"Supreme Court of the United States", b"supreme Court of the United States", 1)
    assert changed != payload and len(changed) == len(payload)
    bad_capture.write_bytes(changed)
    monkeypatch.setenv("REFSPEC_COURTLISTENER_JURISDICTIONS_PATH", str(bad_capture))
    with pytest.raises(CourtListenerSourceDriftError, match="digest drift"):
        courts.read_courtlistener_courts()


def test_courts_resolve_source_directory_and_fail_on_missing_capture(tmp_path, monkeypatch):
    monkeypatch.setenv("REFSPEC_COURTLISTENER_JURISDICTIONS_PATH", " \t")
    monkeypatch.setenv("REFSPEC_REGISTRY_SOURCES", "\t ")
    assert courts.courtlistener_source_path() == courts.DEFAULT_SOURCES / courts.COURTLISTENER_FILENAME
    monkeypatch.setenv("REFSPEC_REGISTRY_SOURCES", f" {tmp_path} \t")
    assert courts.courtlistener_source_path() == tmp_path / courts.COURTLISTENER_FILENAME
    capture = tmp_path / "configured.html"
    monkeypatch.setenv("REFSPEC_COURTLISTENER_JURISDICTIONS_PATH", f" \t{capture} ")
    assert courts.courtlistener_source_path() == capture
    assert courts.courtlistener_source_path("override") == Path("override") / courts.COURTLISTENER_FILENAME
    with pytest.raises(CourtListenerAcquisitionError, match="local jurisdictions source is not a regular file"):
        courts.read_courtlistener_courts()


def test_ddk_metadata_matches_columns_and_relationships():
    courts_name, authorities = "courtlistener-courts", "nature-of-suit-authorities"
    court_spec, nos_spec = (ddk.COURTS_NOS_TABLES[name] for name in (courts_name, authorities))
    assert court_spec.keys == "court_id"
    assert nos_spec.keys == "nos_code authority_type canonical_ref source_field"
    for name, schema in ddk.COURTS_NOS_SCHEMAS.items():
        assert set(ddk.COURTS_NOS_COLUMNS[name]) == set(schema.names)
        assert all(ddk.COURTS_NOS_COLUMNS[name].values())
    assert ddk.COURTS_NOS_SCHEMAS[courts_name].field("source_ordinal") == pa.field("source_ordinal", pa.int32(), False)
    assert ddk.COURTS_NOS_SCHEMAS[authorities].field("usc_title") == pa.field("usc_title", pa.int32())
    assert ddk.COURTS_NOS_CONCEPTS[authorities, "public_law"] == "urn:ddk:legislative:concept:public-law"
    attributes = ddk.COURTS_NOS_ATTRIBUTE_CONCEPTS
    assert all(isinstance(concept, str) for concept in attributes)
    assert attributes == {
        ddk.COURTS_NOS_CONCEPTS[courts_name, "jurisdiction_type"],
        *(
            ddk.COURTS_NOS_CONCEPTS[authorities, field]
            for field in ("nos_code", "usc_title", "usc_section", "usc_section_end")
        ),
    }
    assert ddk.COURT_ID not in attributes
    assert ddk.PUBLIC_LAW not in attributes
    assert [(link["source"], link["target"]) for link in ddk.COURTS_NOS_RELATIONSHIPS] == [
        (
            {"dataset": authorities, "paths": [[{"field": "usc_title"}], [{"field": "usc_section"}]]},
            {"dataset": "usc-section-names", "paths": [[{"field": "title"}], [{"field": "section"}]]},
        ),
        (
            {"dataset": authorities, "paths": [[{"field": "public_law"}]]},
            {"dataset": "laws", "paths": [[{"field": "law"}]]},
        ),
    ]
    for link in ddk.COURTS_NOS_RELATIONSHIPS:
        assert (link["cardinality"], link["resolution"], link["nulls"]) == ("many_to_one", "unresolved_allowed", "skip")


def test_ddk_discovery_metadata_shows_dataset_specific_reuse_terms():
    publishers = ddk.COURTS_NOS_PUBLISHERS
    terms = ddk.COURTS_NOS_TERMS
    unknowns = ddk.COURTS_NOS_UNKNOWNS
    assert all(set(publisher) == {"name", "url"} for group in publishers.values() for publisher in group)
    assert {
        "name": "Formspec Labs LLC (RefSpec)",
        "url": "https://github.com/Formspec-Labs/RefSpec",
    } in publishers[ddk.AUTHORITIES]
    assert all(set(term) == {"label", "scope", "url"} for group in terms.values() for term in group)
    assert [term["scope"] for term in terms[ddk.COURTS]] == ["data"]
    assert "has not stated reuse terms" in terms[ddk.COURTS][0]["label"]
    assert "public domain" not in terms[ddk.COURTS][0]["label"].lower()
    assert [term["scope"] for term in terms[ddk.AUTHORITIES]] == ["data", "derivedView"]
    assert "public domain" in terms[ddk.AUTHORITIES][0]["label"]
    assert terms[ddk.AUTHORITIES][1]["url"] == "https://creativecommons.org/licenses/by/4.0/"
    assert set(unknowns[ddk.COURTS][0]) == {"fact", "reason"}
    assert "rightsStatus='notStated'" in unknowns[ddk.COURTS][0]["reason"]
    assert ddk.COURTS_NOS_DERIVED_TABLES == frozenset({ddk.AUTHORITIES})
    assert ddk.COURTS_NOS_LINKING_TABLES == frozenset({ddk.AUTHORITIES})
    assert all(
        set(caution) == {"summary", "details"} for group in ddk.COURTS_NOS_CAUTIONS.values() for caution in group
    )
    summaries = {caution["details"]: caution["summary"] for caution in ddk.COURTS_NOS_CAUTIONS[ddk.COURTS]}
    assert [summaries[gap["reason"]] for gap in COURTLISTENER_JURISDICTIONS_GAPS] == [
        "CourtListener supplies its own court identifiers.",
        "Opinion type and status codes are unavailable here.",
        "Counts and modification times reflect one capture.",
        "Some jurisdiction types are missing or malformed.",
    ]
