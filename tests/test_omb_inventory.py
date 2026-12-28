"""OIRA inventory results are scoped to the dated report, including empty results."""

import os
from pathlib import Path

import pytest

from conftest import missing_pinned_input
from refspec.registry import omb_inventory as inventory
from refspec.registry.term_explanation import explain_term
from tools import build_omb_agencies as agencies
from tools.build_omb_inventory import build_extract


def test_packaged_inventory_and_provenance():
    answer = explain_term("OMB Control Number: 0607-1004")
    result = answer.omb_inventory
    assert answer.kind == "omb_control_number" and answer.subject == "0607-1004"
    assert "Annual Business Survey" in answer.statement and result.report_date in answer.statement
    assert result.source_bytes == 104_886_624
    assert result.publisher == "Office of Information and Regulatory Affairs, Office of Management and Budget"
    assert result.report_date == "2026-11-29"
    assert result.source_url == "https://www.reginfo.gov/public/do/PRAXML?type=inventory"
    assert result.source_sha256 == "sha256:6c541fda851a125fde79d8ec4b95663615feb757d1945d5072fcd349065161bf"
    assert result.history_url == "https://www.reginfo.gov/public/do/PRAOMBHistory?ombControlNumber=0607-1004"
    assert result.requests == (inventory.InventoryRequest(
        "202602-0607-001", "0607", "Annual Business Survey", "Active", "2026-05-15", "2029-05-31",
        (inventory.InventoryCollection("Annual Business Survey", ()),),
    ),)


@pytest.mark.parametrize(("label", "reference"), [
    ("OMB No.1615-0047", "202401-1615-009"),
    ("OMB No. 1615-0040", "202607-1615-003"),
])
def test_printed_uscis_form_labels(label, reference):
    result = explain_term(label).omb_inventory
    assert reference in {request.reference for request in result.requests}


def test_request_and_collection_scope():
    rows = explain_term("OMB Control No. 0693-0103").omb_inventory.requests
    assert [(r.reference, r.agency_code, r.status) for r in rows] == [
        ("202406-0693-001", "0693", "Active"), ("202509-0925-001CF", "0925", None),
    ]
    assert rows[0].title != rows[1].title
    eggs, = inventory.lookup_omb_control_number("OMB Control Number 0581-0113").requests
    url = "http://www.ams.usda.gov/rules-regulations/eggs/complying"
    assert eggs.collections == (
        inventory.InventoryCollection("Regulations for Inspection of Eggs (handlers)", (url, url)),
        inventory.InventoryCollection("State-Quarterly Cost Rept.", ()),
    )
    census, = inventory.lookup_omb_control_number("OMB Control Number 0420-0576").requests
    assert census.collections == () and census.reference == "202402-0420-002"


def test_complete_pinned_contents():
    directory = inventory._directory()
    groups = [inventory.lookup_omb_control_number(f"OMB Control Number {number}").requests for number in directory["numbers"]]
    rows = [row for group in groups for row in group]
    assert len(groups) == 8637 and sum(len(group) > 1 for group in groups) == 54
    assert len(rows) == len({row.reference for row in rows}) == 10780
    assert sum(row.expiration_date < inventory.REPORT_DATE for row in rows) == 1253
    assert sum(len(row.collections) for row in rows) == 31504
    assert sum(row.status is None for row in rows) == 2146
    assert sum(row.status == "Active" for row in rows) == 8634
    assert sum(len(child.instrument_urls) for row in rows for child in row.collections) == 8162


def test_scoped_absence_and_unrelated_numbers():
    miss = explain_term("OMB Control Number 9999-9999")
    assert miss.unexplained_reason == "omb_control_number_not_in_inventory"
    assert miss.omb_inventory.report_date == "2026-11-29" and miss.omb_inventory.requests == ()
    for term in ("0607-1004", "Invoice 0607-1004", "OMB Control Number 0607-1004 extra", "OMB 0607-1004"):
        assert explain_term(term).unexplained_reason == "unrecognised_shape"


def test_wrong_source_or_extract_fails_closed(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="pinned source"):
        build_extract(Path(__file__))
    resource = tmp_path / inventory.RESOURCE
    resource.parent.mkdir(parents=True)
    resource.write_bytes(b"wrong")
    monkeypatch.setattr(inventory, "files", lambda _: tmp_path)
    inventory._directory.cache_clear()
    with pytest.raises(ValueError, match="resource digest mismatch"):
        explain_term("OMB Control Number 9999-9999")


@pytest.mark.slow
def test_replay_exact_original():
    source = os.environ.get("REFSPEC_OIRA_INVENTORY_20261129_PATH")
    if source is None:
        missing_pinned_input("set REFSPEC_OIRA_INVENTORY_20261129_PATH to the retained November 29 XML")
    assert build_extract(Path(source)) == inventory.files("refspec").joinpath(inventory.RESOURCE).read_bytes()


def test_agency_codes_are_what_the_evidence_gives():
    assert (agencies.ROOT / "src/refspec" / inventory.AGENCY_RESOURCE).read_bytes() == agencies.build()
    codes = inventory.agency_codes()
    assert inventory.control_number_codes() <= codes.keys()
    assert (codes["1615"].agency, codes["1615"].match) == ("u-s-citizenship-and-immigration-services", "same")
    for code, expected in (
        ("0584", ("food-and-nutrition-administration", "same")),
        ("0608", ("economic-analysis-bureau", "same")),
        ("0712", ("navy-department", "part")),
        ("0915", ("health-resources-and-services-administration", "same")),
        ("1293", ("veterans-employment-and-training-service", "same")),
        ("1515", ("customs-service", "same")),
    ):
        assert (codes[code].agency, codes[code].match) == expected, code
    assert {code for code in inventory.control_number_codes() if not codes[code].agency} == agencies.UNLISTED


@pytest.mark.parametrize(("used", "message"), [("0001", "lacks these codes"), ("3100", "No match")])
def test_a_code_that_nothing_explains_stops_the_build(monkeypatch, used, message):
    monkeypatch.setattr(agencies, "UNLISTED", set())
    monkeypatch.setattr(agencies, "control_number_codes", lambda: {used})
    with pytest.raises(SystemExit, match=message):
        agencies.build()
