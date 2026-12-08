"""Tests for the cross-product typed keys ported onto the slice-1 foundations."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from refspec.registry.govinfo_shapes import collection_of, known_collections
from refspec.spicyentities import (
    CONCEPT_COURTLISTENER_PERSON_ID,
    CONCEPT_LDA_LOBBYIST_ID,
    CONCEPT_REGULATORY_LEGISLATIVE_BRIDGE,
    CONCEPT_SCDB_JUSTICE_ID,
    CONCEPT_SENATE_NOMINATION_ID,
    COURTLISTENER_PERSON_ID_PATTERN,
    INVERTED_BILL_DEFINITION,
    LDA_LOBBYIST_ID_PATTERN,
    ORG_ID_DEFINITION,
    PERSON_ID_DEFINITION,
    REGULATORY_LEGISLATIVE_BRIDGE_DEFINITION,
    SCDB_JUSTICE_ID_PATTERN,
    SENATE_NOMINATION_ID_PATTERN,
    URI_PREFIX_ORG,
    URI_PREFIX_PERSON,
    URI_PREFIX_SPICYGOV_DOCUMENT,
    BillKey,
    BioguideKey,
    CongressBillKey,
    CourtListenerPersonIdKey,
    EinKey,
    FecCandidateKey,
    FecCommitteeKey,
    FjcJudgeKey,
    GovInfoPackageKey,
    KeyErrorDiagnostic,
    LdaLobbyistIdKey,
    NpiKey,
    OrganizationKey,
    PersonKey,
    RegulatoryCommentKey,
    RegulatoryDocumentKey,
    RegulatoryLegislativeBridgeKey,
    RollCallKey,
    ScdbJusticeIdKey,
    SecCikKey,
    SenateNominationIdKey,
    UeiKey,
    WitnessAppearanceKey,
    definition_concept_urn,
    load_definition,
)

# ---------------------------------------------------------------------------
# Canonical entity keys: PersonKey and OrganizationKey validate issued IDs only
# ---------------------------------------------------------------------------


def test_person_key_parsing_uuid_slug_and_validation() -> None:
    p_slug = PersonKey.parse("person:nancy-pelosi")
    assert p_slug.canonical_id == "person:nancy-pelosi"
    assert p_slug.slug == "nancy-pelosi"
    assert p_slug.is_uuid is False
    assert p_slug.uri == f"{URI_PREFIX_PERSON}nancy-pelosi"

    p_uri = PersonKey.parse("URN:SPICYENTITIES:PERSON:Nancy-Pelosi")
    assert p_uri == p_slug

    p_uuid = PersonKey.parse("person:550e8400-e29b-41d4-a716-446655440000")
    assert p_uuid.is_uuid is True
    assert p_uuid.slug == "550e8400-e29b-41d4-a716-446655440000"

    for bad in ("", "nancy-pelosi", "org:epa", "person:", "person:-bad", "person:bad-", "person:bad_underscore"):
        with pytest.raises(KeyErrorDiagnostic) as exc:
            PersonKey.parse(bad)
        assert exc.value.code == "KEY-PERSON-FORMAT"


def test_organization_key_parsing_uuid_slug_and_validation() -> None:
    o_slug = OrganizationKey.parse("org:3m-company")
    assert o_slug.canonical_id == "org:3m-company"
    assert o_slug.slug == "3m-company"
    assert o_slug.is_uuid is False
    assert o_slug.uri == f"{URI_PREFIX_ORG}3m-company"

    o_uri = OrganizationKey.parse("URN:SPICYENTITIES:ORG:3M-Company")
    assert o_uri == o_slug

    o_uuid = OrganizationKey.parse("org:550e8400-e29b-41d4-a716-446655440000")
    assert o_uuid.is_uuid is True

    for bad in ("", "epa", "person:nancy-pelosi", "org:", "org:-bad", "org:bad-"):
        with pytest.raises(KeyErrorDiagnostic) as exc:
            OrganizationKey.parse(bad)
        assert exc.value.code == "KEY-ORG-FORMAT"


def test_entity_keys_never_mint_from_display_names() -> None:
    """ID issuance is the catalog's population policy; keys only validate."""
    for key_cls in (PersonKey, OrganizationKey):
        assert not hasattr(key_cls, "from_slug")
    assert definition_concept_urn(PERSON_ID_DEFINITION) == "urn:ddk:entity:concept:person-id"
    assert definition_concept_urn(ORG_ID_DEFINITION) == "urn:ddk:entity:concept:org-id"


# ---------------------------------------------------------------------------
# Legislative bill keys: canonical vs legacy inverted
# ---------------------------------------------------------------------------


def test_canonical_bill_key_parsing_and_normalization() -> None:
    assert BillKey is CongressBillKey

    b1 = CongressBillKey.parse("119-hr-1")
    assert (b1.congress, b1.bill_type, b1.bill_number) == (119, "hr", 1)
    assert b1.canonical_id == "119-hr-1"
    assert b1.legacy_inverted_id == "hr1-119"
    assert CongressBillKey.parse("hr1-119") == b1

    b3 = CongressBillKey.parse("  118-S-222  ")
    assert b3.canonical_id == "118-s-222"
    assert CongressBillKey.parse("S222-118") == b3
    assert INVERTED_BILL_DEFINITION["logicalTypeOptions"]["pattern"].startswith("^(hr|s|")


def test_bill_key_all_chambers_and_types() -> None:
    for btype in ("hr", "s", "hjres", "sjres", "hconres", "sconres", "hres", "sres"):
        canonical_str = f"117-{btype}-42"
        key_can = CongressBillKey.parse(canonical_str)
        assert key_can == CongressBillKey.parse(f"{btype}42-117")
        assert key_can.bill_type == btype
        assert key_can.canonical_id == canonical_str


def test_bill_key_invalid_inputs_raise_diagnostics() -> None:
    for raw, expected_code in (
        ("invalid", "KEY-BILL-FORMAT"),
        ("119-unknown-1", "KEY-BILL-TYPE-INVALID"),
        ("0-hr-1", "KEY-BILL-CONGRESS-INVALID"),
        ("119-hr-0", "KEY-BILL-NUMBER-INVALID"),
        ("hr-119", "KEY-BILL-FORMAT"),
        ("", "KEY-BILL-FORMAT"),
    ):
        with pytest.raises(KeyErrorDiagnostic) as exc:
            CongressBillKey.parse(raw)
        assert exc.value.code == expected_code


# ---------------------------------------------------------------------------
# Roll-call, Bioguide, and GovInfo keys
# ---------------------------------------------------------------------------


def test_roll_call_key_parsing_and_session_collision_avoidance() -> None:
    rc = RollCallKey.parse("119-house-2-99")
    assert (rc.congress, rc.chamber, rc.session, rc.roll_number) == (119, "house", 2, 99)
    assert rc.canonical_id == "119-house-2-99"
    assert RollCallKey.parse("urn:congress:rollcall:119-house-2-99") == rc

    session1_vote = RollCallKey(congress=119, chamber="house", session=1, roll_number=99)
    session2_vote = RollCallKey(congress=119, chamber="house", session=2, roll_number=99)
    assert session1_vote != session2_vote

    for raw, expected_code in (
        ("119-house-99", "KEY-ROLL-FORMAT"),
        ("119-joint-1-10", "KEY-ROLL-CHAMBER-INVALID"),
        ("119-house-3-10", "KEY-ROLL-SESSION-INVALID"),
        ("0-house-1-10", "KEY-ROLL-CONGRESS-INVALID"),
        ("119-house-1-0", "KEY-ROLL-NUMBER-INVALID"),
    ):
        with pytest.raises(KeyErrorDiagnostic) as exc:
            RollCallKey.parse(raw)
        assert exc.value.code == expected_code


def test_bioguide_and_govinfo_keys() -> None:
    bio = BioguideKey.parse("  p000197 ")
    assert bio.canonical_id == "P000197"
    assert BioguideKey.parse("URN:CONGRESS:MEMBER:BIOGUIDE:p000197") == bio
    for bad in ("1234567", "PP00197", "P197", "P0000197", "", "P00019A"):
        with pytest.raises(KeyErrorDiagnostic) as exc:
            BioguideKey.parse(bad)
        assert exc.value.code == "KEY-BIOGUIDE-FORMAT"

    assert "BILLS" in known_collections()
    assert collection_of("BILLS-119hr1ih") == "BILLS"
    bills_pkg = GovInfoPackageKey.parse("BILLS-119hr1ih")
    assert (bills_pkg.collection, bills_pkg.package_id, bills_pkg.canonical_id) == ("BILLS", "119hr1ih", "BILLS-119hr1ih")
    for value in (
        "CHRG-119hhrg58102", "BUDGET-2027-APP", "CPRT-118HPRT57104", "GPO-CDOC-119sdoc3",
        "CREC-2019-01-03-v164", "CDIR-2026-02-20", "PLAW-118publ50", "FR-1994-01-04", "FR-1939-11-17",
    ):
        key = GovInfoPackageKey.parse(value)
        assert key.canonical_id == value
        assert GovInfoPackageKey.parse(key.uri) == key
    assert GovInfoPackageKey.parse("gpo-cdoc-119sdoc3").uri == "urn:gpo:package:GPO-CDOC:119sdoc3"
    assert GovInfoPackageKey.parse("URN:GPO:PACKAGE:gpo-cdoc:119sdoc3").canonical_id == "GPO-CDOC-119sdoc3"
    for raw, code in (
        ("NOPARTS", "KEY-GOVINFO-PARTS"),
        *((value, "KEY-GOVINFO-FORMAT") for value in (
            "X-1", "XX-1994-01-04", "FR-1994-1-4", "FR-bad", "FR-1994-02-30",
            "BUDGET-2027-BAD", "BILLS-bad", "CREC-2019-02-30", "CDIR-2026-02-30",
            "urn:gpo:package:GPO:CDOC-119sdoc3", "urn:gpo:package:FR:1994-02-30",
        )),
    ):
        with pytest.raises(KeyErrorDiagnostic) as exc:
            GovInfoPackageKey.parse(raw)
        assert exc.value.code == code


# ---------------------------------------------------------------------------
# FEC, corporate, procurement, healthcare, and judicial registry keys
# ---------------------------------------------------------------------------


def test_fec_corporate_healthcare_and_judicial_keys() -> None:
    assert FecCandidateKey.parse("H6CA05025").office == "house"
    assert FecCandidateKey.parse("S2NY00094").office == "senate"
    assert FecCandidateKey.parse("P80001571").office == "president"
    assert FecCommitteeKey.parse("C00123456").canonical_id == "C00123456"
    assert FecCommitteeKey.parse("urn:fec:committee:C00123456").uri == "urn:fec:committee:C00123456"
    with pytest.raises(KeyErrorDiagnostic):
        FecCandidateKey.parse("X6CA05025")
    with pytest.raises(KeyErrorDiagnostic):
        FecCommitteeKey.parse("C0012345")

    ein = EinKey.parse("41-0417775")
    assert ein.canonical_id == "410417775"
    assert ein.formatted == "41-0417775"
    assert EinKey.parse("urn:irs:ein:410417775") == ein
    with pytest.raises(KeyErrorDiagnostic):
        EinKey.parse("41-04177")

    cik = SecCikKey.parse("66740")
    assert cik.canonical_id == "0000066740"
    assert cik.uri == "urn:sec:cik:0000066740"
    with pytest.raises(KeyErrorDiagnostic):
        SecCikKey.parse("0000000000")

    fjc = FjcJudgeKey.parse("1394646")
    assert fjc.canonical_id == "1394646"
    assert fjc.uri == "urn:fjc:judge:1394646"
    with pytest.raises(KeyErrorDiagnostic):
        FjcJudgeKey.parse("123")


def test_uei_and_npi_use_the_sealed_registry_namespaces() -> None:
    """One canonical URN per identifier: the entity-registry release's namespaces
    win, and the earlier keys-only spellings parse as aliases."""
    uei = UeiKey.parse("ylqmy5sgne55")
    assert uei.canonical_id == "YLQMY5SGNE55"
    assert uei.uri == "urn:ref:sam-entity:uei:YLQMY5SGNE55"
    assert UeiKey.parse(uei.uri) == uei
    assert UeiKey.parse("urn:sam:uei:YLQMY5SGNE55") == uei  # legacy alias
    for bad_uei in ("SHORT123", "YLQMY5SGNE5I", "YLQMY5SGNE5O"):
        with pytest.raises(KeyErrorDiagnostic) as exc:
            UeiKey.parse(bad_uei)
        assert exc.value.code == "KEY-UEI-FORMAT"

    npi = NpiKey.parse("1245319599")
    assert npi.canonical_id == "1245319599"
    assert npi.uri == "urn:ref:nppes-provider:1245319599"
    assert NpiKey.parse(npi.uri) == npi
    assert NpiKey.parse("urn:cms:npi:1245319599") == npi  # legacy alias
    with pytest.raises(KeyErrorDiagnostic) as exc:
        NpiKey.parse("1999999910")  # fails the Luhn check
    assert exc.value.code == "KEY-NPI-FORMAT"


# ---------------------------------------------------------------------------
# Regulatory document/comment keys and the regulatory-legislative bridge
# ---------------------------------------------------------------------------


def test_regulatory_document_and_comment_keys_validate_modern_shape_only() -> None:
    doc_key = RegulatoryDocumentKey.parse("URN:SPICYGOV:DOCUMENT:acf-2026-0595-0001")
    assert doc_key.canonical_id == "ACF-2026-0595-0001"
    assert doc_key.uri == f"{URI_PREFIX_SPICYGOV_DOCUMENT}ACF-2026-0595-0001"

    comment_key = RegulatoryCommentKey.parse("EPA-HQ-OAR-2021-0317-0002")
    assert comment_key.uri == "urn:spicygov:comment:EPA-HQ-OAR-2021-0317-0002"

    # No docket derivation: publisher fields are the only docket authority.
    for key_cls in (RegulatoryDocumentKey, RegulatoryCommentKey):
        assert not hasattr(key_cls, "docket_id")
        for bad in ("ACF-2026-0595", "ACF_FRDOC_0001-0004", "0900006480a18cfe", ""):
            with pytest.raises(KeyErrorDiagnostic):
                key_cls.parse(bad)


def test_bridge_identity_includes_relationship_type() -> None:
    bridge = RegulatoryLegislativeBridgeKey.parse(
        "urn:ddk:bridge:reg-leg:EPA-HQ-OAR-2021-0317:117-hr-5376",
        relationship_type="enabling_statute",
    )
    assert bridge.canonical_id == "EPA-HQ-OAR-2021-0317:117-hr-5376:enabling_statute"
    assert bridge.relationship_type == "enabling_statute"
    assert RegulatoryLegislativeBridgeKey.parse(bridge.uri) == bridge

    # The same docket-bill pair under a different relationship is a different key.
    subject = RegulatoryLegislativeBridgeKey.parse(
        "EPA-HQ-OAR-2021-0317:117-hr-5376:subject_reference"
    )
    assert subject != bridge
    assert subject.uri != bridge.uri

    # Provenance attributes ride along without joining the identity.
    attributed = RegulatoryLegislativeBridgeKey(
        bridge.docket_key,
        bridge.bill_key,
        "enabling_statute",
        asserted_by="upstream-crosswalk@1",
        evidence_locator="docs/evidence/example.json",
    )
    assert attributed == bridge

    with pytest.raises(KeyErrorDiagnostic) as exc:
        RegulatoryLegislativeBridgeKey.parse("EPA-HQ-OAR-2021-0317")
    assert exc.value.code == "KEY-BRIDGE-FORMAT"
    with pytest.raises(KeyErrorDiagnostic) as exc:
        RegulatoryLegislativeBridgeKey.parse("EPA-HQ-OAR-2021-0317:117-hr-5376", relationship_type="  ")
    assert exc.value.code == "KEY-BRIDGE-RELATIONSHIP-INVALID"

    # An embedded relationship and a conflicting stated one are two different
    # assertions: refused, never silently resolved (review finding, 2026-12-04).
    with pytest.raises(KeyErrorDiagnostic) as exc:
        RegulatoryLegislativeBridgeKey.parse(
            "EPA-HQ-OAR-2021-0317:117-hr-5376:subject_reference",
            relationship_type="enabling_statute",
        )
    assert exc.value.code == "KEY-BRIDGE-RELATIONSHIP-CONFLICT"
    # Agreement (case-insensitive) is not a conflict.
    agreed = RegulatoryLegislativeBridgeKey.parse(
        "EPA-HQ-OAR-2021-0317:117-hr-5376:subject_reference",
        relationship_type="Subject_Reference",
    )
    assert agreed.relationship_type == "subject_reference"


def test_govinfo_python_key_wider_than_json_pattern() -> None:
    """The Python key accepts canonical IDs the pinned JSON pattern rejects.

    The shared JSON definition keeps its pinned pattern as the narrower
    SQL/JSON-Schema gate; the Python key follows GovInfo's collection
    grammars. This pins the exact divergence so a widening or narrowing on
    either side is a visible test change.
    """
    import re

    from refspec.spicyentities import GOVINFO_PACKAGE_PATTERN

    json_pattern = re.compile(GOVINFO_PACKAGE_PATTERN)
    python_accepts = [
        "CHRG-119hhrg58102", "BUDGET-2027-APP", "CPRT-118HPRT57104",
        "GPO-CDOC-119sdoc3", "CREC-2019-01-03-v164", "CDIR-2026-02-20",
        "PLAW-118publ50", "FR-1994-01-04", "FR-1939-11-17",
    ]
    json_rejects = {
        "BUDGET-2027-APP", "CPRT-118HPRT57104", "GPO-CDOC-119sdoc3",
        "FR-1994-01-04", "FR-1939-11-17",
    }
    for value in python_accepts:
        assert GovInfoPackageKey.parse(value).canonical_id == value
        assert bool(json_pattern.fullmatch(value)) == (value not in json_rejects), value


def test_bridge_definition_requires_provenance_columns() -> None:
    assert REGULATORY_LEGISLATIVE_BRIDGE_DEFINITION["logicalType"] == "object"
    assert any(
        p["vendor"] == "ddk" and p["property"] == "concept" and p["value"] == CONCEPT_REGULATORY_LEGISLATIVE_BRIDGE
        for p in REGULATORY_LEGISLATIVE_BRIDGE_DEFINITION["customProperties"]
    )
    columns = {p["name"]: p for p in REGULATORY_LEGISLATIVE_BRIDGE_DEFINITION["properties"]}
    assert set(columns) == {"docket_id", "bill_id", "relationship_type", "asserted_by", "evidence_locator"}
    assert all(columns[name]["required"] for name in columns)


def test_frdoc_key_rejects_datetime_publication_dates() -> None:
    from refspec.spicyentities import FederalRegisterDocKey

    with pytest.raises(KeyErrorDiagnostic, match="KEY-FRDOC-FORMAT"):
        FederalRegisterDocKey.parse("2026-16134", publication_date=datetime(2026, 1, 1, tzinfo=UTC))


def test_witness_appearance_key_takes_ct_values_as_published() -> None:
    """Every CT witness_key fits (measured over 332,306 distinct keys, REF-085); the sample pins one per
    occasion kind and map status. Person keys share the shape, so the key cannot refuse them: the column
    decides, and the definition's usageNote says so."""
    sample = json.loads((Path(__file__).with_name("fixtures") / "ct-witness-keys-sample.json").read_bytes())
    for value in sample["witness_keys"].values():
        assert WitnessAppearanceKey.parse(f" {value}\n").canonical_id == value
    hex_people = [v for v in sample["person_keys"].values() if len(v) == 16]
    assert hex_people and all(WitnessAppearanceKey.parse(v) for v in hex_people)
    note, = [p["value"] for p in load_definition("ct-witness-appearance-key")["customProperties"]
             if p["property"] == "usageNote"]
    assert "never a CT person_key" in note and "House only" in note
    assert not hasattr(WitnessAppearanceKey, "uri")


@pytest.mark.parametrize("raw", [
    "00000CC84CA2CDE0",  # CT publishes lowercase; folding would invent a value
    "00000cc84ca2cde",  # 15
    "00000cc84ca2cde00",  # 17
    "00000cc84ca2cdeg",
    "meeting:329420",
    "A000014",  # a Bioguide-grouped CT person_key
    "00000cc8-4ca2cde0",
    "",
])
def test_witness_appearance_key_refuses_other_shapes(raw: str) -> None:
    with pytest.raises(KeyErrorDiagnostic) as exc:
        WitnessAppearanceKey.parse(raw)
    assert (exc.value.code, exc.value.key_value) == ("KEY-WITNESS-FORMAT", raw)


# ---------------------------------------------------------------------------
# REF-086 civic person and nomination schemes
# ---------------------------------------------------------------------------


def _usage_note(stem: str) -> str:
    note, = [
        prop["value"]
        for prop in load_definition(stem)["customProperties"]
        if prop.get("vendor") == "refspec" and prop.get("property") == "usageNote"
    ]
    return note


def _multiplicity(stem: str) -> str:
    mult, = [
        prop["value"]
        for prop in load_definition(stem)["customProperties"]
        if prop.get("vendor") == "refspec" and prop.get("property") == "multiplicity"
    ]
    return mult


def test_lda_lobbyist_id_key_from_live_sample_and_semantics() -> None:
    """Every live LDA lobbyist_id fits (88,530 distinct IDs across 10.5M rows, 0 misfits, REF-086)."""
    sample = json.loads((Path(__file__).with_name("fixtures") / "lda-lobbyist-ids-sample.json").read_bytes())
    for value in sample["lobbyist_ids"].values():
        key = LdaLobbyistIdKey.parse(value)
        assert key.lobbyist_id == key.canonical_id == value
        assert LdaLobbyistIdKey(value) == key
    for ids in sample["multi_id_name_examples"].values():
        assert len(ids) > 1
        assert [LdaLobbyistIdKey.parse(v).canonical_id for v in ids] == ids
    assert CONCEPT_LDA_LOBBYIST_ID == "urn:ddk:lobbying:concept:lda-lobbyist-id"
    assert LDA_LOBBYIST_ID_PATTERN == load_definition("lda-lobbyist-id")["logicalTypeOptions"]["pattern"]
    assert _multiplicity("lda-lobbyist-id") == "multiple"
    note = _usage_note("lda-lobbyist-id")
    assert "15,815" in note and "27" in note and "never 1:1" in note
    assert not hasattr(LdaLobbyistIdKey, "uri")
    assert not hasattr(LdaLobbyistIdKey, "from_slug")


def test_courtlistener_person_id_key_from_live_sample_and_semantics() -> None:
    """Every live CourtListener person_id fits (16,191 distinct IDs across court_people and all
    person-FK satellite tables, max 16242, 0 outside court_people, 0 misfits, REF-086)."""
    sample = json.loads((Path(__file__).with_name("fixtures") / "courtlistener-person-ids-sample.json").read_bytes())
    for value in sample["person_ids"].values():
        key = CourtListenerPersonIdKey.parse(value)
        assert key.person_id == key.canonical_id == value
    # Alias rows share the positive-integer shape, so the table's is_alias_of_id filter decides.
    alias = sample["alias_row"]
    assert CourtListenerPersonIdKey.parse(alias["person_id"]).canonical_id == alias["person_id"]
    assert CourtListenerPersonIdKey.parse(alias["is_alias_of_id"]).canonical_id == alias["is_alias_of_id"]
    assert CONCEPT_COURTLISTENER_PERSON_ID == "urn:ddk:judicial:concept:courtlistener-person-id"
    assert COURTLISTENER_PERSON_ID_PATTERN == load_definition("courtlistener-person-id")["logicalTypeOptions"]["pattern"]
    assert _multiplicity("courtlistener-person-id") == "once_per_entity"
    note = _usage_note("courtlistener-person-id")
    assert "is_alias_of_id IS NOT NULL" in note and "fjc_id" in note and "legacy FJC jid" in note
    assert "appointer_id" in note and "position_id" in note
    assert not hasattr(CourtListenerPersonIdKey, "uri")
    assert not hasattr(CourtListenerPersonIdKey, "from_slug")


def test_scdb_justice_id_key_from_live_sample_and_sentinel_refusal() -> None:
    """All 117 positive SCDB tenure IDs (116 distinct individuals) fit (0 misfits, REF-086);
    -99 and 0 sentinels are refused, and non-consecutive tenures require valid_through end-dating."""
    sample = json.loads((Path(__file__).with_name("fixtures") / "scdb-justice-ids-sample.json").read_bytes())
    for value in sample["justice_ids"].values():
        key = ScdbJusticeIdKey.parse(value)
        assert key.justice_id == key.canonical_id == value
    hughes = sample["non_consecutive_tenure_pairs"]["charles_evans_hughes"]
    assert ScdbJusticeIdKey.parse(hughes["earlier_tenure_id"]).canonical_id == "63"
    assert ScdbJusticeIdKey.parse(hughes["later_tenure_id"]).canonical_id == "75"
    for sentinel in sample["refused_sentinels"].values():
        with pytest.raises(KeyErrorDiagnostic) as exc:
            ScdbJusticeIdKey.parse(sentinel)
        assert (exc.value.code, exc.value.key_value) == ("KEY-SCDB-JUSTICE-FORMAT", sentinel)
    assert CONCEPT_SCDB_JUSTICE_ID == "urn:ddk:judicial:concept:scdb-justice-id"
    assert SCDB_JUSTICE_ID_PATTERN == load_definition("scdb-justice-id")["logicalTypeOptions"]["pattern"]
    assert _multiplicity("scdb-justice-id") == "once_per_entity"
    note = _usage_note("scdb-justice-id")
    assert "116 distinct individuals" in note and "63" in note and "75" in note
    assert "valid_through" in note and "guard:merge-gives-two-once-per-entity-values" in note and "-99" in note
    assert not hasattr(ScdbJusticeIdKey, "uri")
    assert not hasattr(ScdbJusticeIdKey, "from_slug")


def test_senate_nomination_id_key_from_live_sample_and_semantics() -> None:
    """All 27,724 distinct live nomination_ids fit (0 misfits, REF-086); event-key, never identity anchor."""
    sample = json.loads((Path(__file__).with_name("fixtures") / "senate-nomination-ids-sample.json").read_bytes())
    for value in sample["nomination_ids"].values():
        key = SenateNominationIdKey.parse(value)
        assert key.nomination_id == key.canonical_id == value

    unparted = SenateNominationIdKey.parse("117-pn-1783")
    assert (unparted.congress, unparted.number, unparted.part_number) == (117, 1783, None)
    parted = SenateNominationIdKey.parse("119-pn-730-68")
    assert (parted.congress, parted.number, parted.part_number) == (119, 730, 68)

    kbj_ids = sample["single_nominee_across_congresses"]["nomination_ids"]
    assert len(kbj_ids) == 5
    assert [SenateNominationIdKey.parse(v).canonical_id for v in kbj_ids] == kbj_ids

    assert CONCEPT_SENATE_NOMINATION_ID == "urn:ddk:legislative:concept:nomination-id"
    assert SENATE_NOMINATION_ID_PATTERN == load_definition("senate-nomination-id")["logicalTypeOptions"]["pattern"]
    assert _multiplicity("senate-nomination-id") == "multiple"
    note = _usage_note("senate-nomination-id")
    assert "Event-key" in note and "never a person identity anchor" in note and "update_date" in note
    assert not hasattr(SenateNominationIdKey, "uri")
    assert not hasattr(SenateNominationIdKey, "from_slug")


@pytest.mark.parametrize(
    ("key_cls", "code"),
    [
        (LdaLobbyistIdKey, "KEY-LDA-LOBBYIST-FORMAT"),
        (CourtListenerPersonIdKey, "KEY-COURTLISTENER-PERSON-FORMAT"),
        (ScdbJusticeIdKey, "KEY-SCDB-JUSTICE-FORMAT"),
    ],
)
@pytest.mark.parametrize(
    "raw",
    [
        "",
        "0",
        "01",
        "00123",
        "-1",
        "-99",
        "+12",
        " 12",
        "12 ",
        "12\n",
        "\t12",
        "1 2",
        "12.0",
        "12a",
        "A12",
        "١٢٣",
        "urn:lda:lobbyist:12",
    ],
)
def test_positive_integer_person_keys_refuse_whitespace_zero_and_invalid_shapes(
    key_cls: type[LdaLobbyistIdKey | CourtListenerPersonIdKey | ScdbJusticeIdKey],
    code: str,
    raw: str,
) -> None:
    with pytest.raises(KeyErrorDiagnostic) as exc:
        key_cls.parse(raw)
    assert (exc.value.code, exc.value.key_value) == (code, raw)


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "117-PN-1783",  # uppercase PN refused rather than folded
        "117-Pn-1783",
        " 117-pn-1783",  # leading whitespace refused rather than trimmed
        "117-pn-1783 ",  # trailing whitespace refused
        "117-pn-1783\n",
        "\t117-pn-1783",
        "117-pn- 1783",
        "0-pn-1",
        "0117-pn-1783",
        "117-pn-0",
        "117-pn-01",
        "117-pn-1783-0",
        "117-pn-1783-00",
        "117-pn-1783-01",
        "117-pn-1783-1-2",
        "PN1783",
        "117-PN1783",
        "117-hr-1",
        "urn:congress:nomination:117-pn-1783",
        "١١٧-pn-١",
    ],
)
def test_senate_nomination_id_key_refuses_invalid_case_whitespace_and_shapes(raw: str) -> None:
    with pytest.raises(KeyErrorDiagnostic) as exc:
        SenateNominationIdKey.parse(raw)
    assert (exc.value.code, exc.value.key_value) == ("KEY-SENATE-NOMINATION-FORMAT", raw)


@pytest.mark.parametrize(
    ("key_cls", "code"),
    [
        (LdaLobbyistIdKey, "KEY-LDA-LOBBYIST-FORMAT"),
        (CourtListenerPersonIdKey, "KEY-COURTLISTENER-PERSON-FORMAT"),
        (ScdbJusticeIdKey, "KEY-SCDB-JUSTICE-FORMAT"),
        (SenateNominationIdKey, "KEY-SENATE-NOMINATION-FORMAT"),
    ],
)
@pytest.mark.parametrize(
    ("bad_value", "expected_type"),
    [
        (118, "int"),
        (True, "bool"),
        (False, "bool"),
        (None, "NoneType"),
    ],
)
def test_ref086_keys_refuse_non_string_values(
    key_cls: type, code: str, bad_value: object, expected_type: str
) -> None:
    with pytest.raises(KeyErrorDiagnostic) as exc:
        key_cls.parse(bad_value)  # type: ignore[arg-type]
    assert exc.value.code == code
    assert f"must be a str, got {expected_type}" in str(exc.value)
