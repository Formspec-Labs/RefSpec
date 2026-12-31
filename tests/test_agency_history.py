import json
from datetime import date
from pathlib import Path

from refspec.atlas.agency_history import agency_history
from refspec.atlas.v3_source_data import canonical_digest
from tools import record_agency_history_terminations as terminations


def test_doe_rename_and_symbol_are_dated_separately():
    assert agency_history(140, as_of=date(1998, 10, 6)) == []
    assert [f["kind"] for f in agency_history(140, as_of=date(1998, 10, 7))] == ["rename"]
    assert agency_history(140, as_of=date(1998, 10, 28))[-1]["kind"] == "routing_symbol_documented"


def test_idca_transfers_and_preservation_keep_distinct_recipients():
    funds, oversight, delegation = agency_history(258)
    assert (funds["recipientAgency"], oversight["recipientAgency"]) == (476, 6)
    assert delegation["recipient"] is None
    assert delegation["delegationSource"]["sha256"].startswith("sha256:")


def test_mines_lookup_preserves_both_land_management_transfers():
    assert len(agency_history(290, as_of=date(1996, 1, 18))) == 1
    transfers = agency_history(290, as_of=date(1996, 3, 12))
    assert [row["recipientAgency"] for row in transfers] == [212, 275, 275]
    assert len({row["function"] for row in transfers}) == 3
    assert agency_history(290)[-1]["recipient"] is None
    assert agency_history(999999) == []


def test_g2_terminations_are_dated_facts_with_no_recipient():
    """REF-084: Panama Canal Commission, USTTA and TA ended with no successor; each is one termination fact."""
    assert agency_history(400, as_of=date(2004, 9, 30)) == []
    assert [f["kind"] for f in agency_history(400)] == ["termination"]
    assert [f["effective"] for f in (*agency_history(496), *agency_history(484))] == ["1996-10-11", "2007-08-09"]
    assert all(f["recipient"] is None for agency in (400, 484, 496) for f in agency_history(agency))
    assert agency_history(8) == []  # AoA's re-parenting stays held: no reparent kind


def test_reviewed_claims_rederive_through_canonical_digest():
    """Each 2026-12-05 fact's reviewedClaim is canonical_digest of its committed claim, less claim_digest."""
    root = Path(__file__).resolve().parents[1]
    claims = json.loads((root / terminations.CLAIMS).read_text())["claims"]
    facts = json.loads((root / terminations.FACTS).read_text())["facts"]
    for claim, fact in zip(claims, facts, strict=True):
        body = {key: value for key, value in claim.items() if key != "claim_digest"}
        assert fact["reviewedClaim"] == claim["claim_digest"] == canonical_digest(body)
        assert (fact["agency"], fact["effective"]) == (claim["origin"]["fr_id"], claim["effective"])
        assert fact["source"]["sha256"] == claim["source"]["source_digest"]
    planted = dict(claims[0], effective="2004-09-30")
    planted.pop("claim_digest")
    assert canonical_digest(planted) != facts[0]["reviewedClaim"]


def test_literacy_institute_closed_before_its_authorizing_law_was_repealed():
    assert agency_history(348, as_of=date(2010, 9, 29)) == []
    (fact,) = agency_history(348, as_of=date(2010, 9, 30))
    assert (fact["kind"], fact["effective"], fact["recipient"]) == ("termination", "2010-09-30", None)
    assert (fact["repeal"]["enacted"], fact["repeal"]["effective"]) == ("2014-07-22", "2015-07-01")
    path = Path(__file__).resolve().parents[1] / "research/evidence/agency-history-2026-12-31/termination-claims.json"
    (claim,) = json.loads(path.read_text())["claims"]
    assert claim.pop("claim_digest") == fact["reviewedClaim"] == canonical_digest(claim)
    assert fact["agency"] == claim["origin"]["fr_id"]
    for field in ("kind", "effective", "scope", "recipient"):
        assert fact[field] == claim[field]
    for source, evidence in (
        (fact["source"], claim["source"]),
        (fact["contextSource"], claim["context"]),
        (fact["repeal"]["source"], claim["repeal"]["source"]),
    ):
        assert source == {"url": evidence["source_locator"], "sha256": evidence["source_digest"]}
