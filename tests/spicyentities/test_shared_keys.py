"""Tests for the cross-product typed keys ported onto the slice-1 foundations."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest

from refspec.registry.govinfo_shapes import collection_of, known_collections
from refspec.spicyentities import (
    CD_118_PATTERN,
    CD_119_PATTERN,
    CD_120_PATTERN,
    CMS_CCN_PATTERN,
    CMS_PAC_ID_PATTERN,
    CONCEPT_CD_118,
    CONCEPT_CD_119,
    CONCEPT_CD_120,
    CONCEPT_CMS_CCN,
    CONCEPT_CMS_PAC_ID,
    CONCEPT_CONGRESSIONAL_INSTITUTION_ID,
    CONCEPT_COUNTY_FIPS_2020,
    CONCEPT_COUNTY_FIPS_2022,
    CONCEPT_COURTLISTENER_DOCKET_ID,
    CONCEPT_COURTLISTENER_PERSON_ID,
    CONCEPT_CT_TOWN_FIPS,
    CONCEPT_DOTGOV_DOMAIN,
    CONCEPT_EPA_FRS_ID,
    CONCEPT_EPA_TRI_FACILITY_ID,
    CONCEPT_FARA_REG_ID,
    CONCEPT_FCC_FRN,
    CONCEPT_FSIS_EST_NUMBER,
    CONCEPT_GLEIF_RA_ENTITY_ID,
    CONCEPT_ISO_BIC,
    CONCEPT_ISO_MIC,
    CONCEPT_LDA_LOBBYIST_ID,
    CONCEPT_NASS_AK_AG_AREA,
    CONCEPT_NASS_PR_AG_REGION,
    CONCEPT_OCD_DIVISION_ID,
    CONCEPT_OCD_ORGANIZATION_ID,
    CONCEPT_OCD_PERSON_ID,
    CONCEPT_OFAC_UID,
    CONCEPT_REGULATORY_LEGISLATIVE_BRIDGE,
    CONCEPT_SAM_EXCLUSION_ID,
    CONCEPT_SCDB_JUSTICE_ID,
    CONCEPT_SEC_ADV_FILE_NUMBER,
    CONCEPT_SEC_CRD_NUMBER,
    CONCEPT_SENATE_NOMINATION_ID,
    CONCEPT_STATE_ABBR,
    CONCEPT_STATE_CHARTER_ID,
    CONCEPT_STATE_FIPS,
    CONCEPT_ZCTA5,
    CONGRESSIONAL_INSTITUTION_ID_PATTERN,
    COUNTY_FIPS_2020_PATTERN,
    COUNTY_FIPS_2022_PATTERN,
    COURTLISTENER_DOCKET_ID_PATTERN,
    COURTLISTENER_PERSON_ID_PATTERN,
    CT_LEGACY_COUNTY_FIPS,
    CT_PLANNING_REGION_FIPS,
    CT_TOWN_FIPS_PATTERN,
    DOTGOV_DOMAIN_PATTERN,
    EAVS_STATE_ABBRS,
    EPA_FRS_ID_PATTERN,
    EPA_TRI_FACILITY_ID_PATTERN,
    FARA_REG_ID_PATTERN,
    FCC_FRN_PATTERN,
    FSIS_EST_NUMBER_PATTERN,
    FSIS_GRANT_TYPE_NAMES,
    GLEIF_RA_ENTITY_ID_PATTERN,
    INVERTED_BILL_DEFINITION,
    ISO_BIC_PATTERN,
    ISO_MIC_PATTERN,
    LDA_LOBBYIST_ID_PATTERN,
    NASS_AK_AG_AREA_NAMES,
    NASS_AK_AG_AREA_PATTERN,
    NASS_PR_AG_REGION_NAMES,
    NASS_PR_AG_REGION_PATTERN,
    OCD_DIVISION_ID_PATTERN,
    OCD_ORGANIZATION_ID_PATTERN,
    OCD_PERSON_ID_PATTERN,
    OFAC_UID_PATTERN,
    ORG_ID_DEFINITION,
    PERSON_ID_DEFINITION,
    REGULATORY_LEGISLATIVE_BRIDGE_DEFINITION,
    SAM_EXCLUSION_ID_PATTERN,
    SCDB_JUSTICE_ID_PATTERN,
    SEC_ADV_FILE_NUMBER_PATTERN,
    SEC_CRD_NUMBER_PATTERN,
    SENATE_NOMINATION_ID_PATTERN,
    STATE_ABBR_PATTERN,
    STATE_CHARTER_ID_PATTERN,
    STATE_FIPS_PATTERN,
    URI_PREFIX_CMS_CCN,
    URI_PREFIX_CMS_PAC_ID,
    URI_PREFIX_CONGRESSIONAL_INSTITUTION,
    URI_PREFIX_ORG,
    URI_PREFIX_PERSON,
    URI_PREFIX_SEC_ADV_FILE,
    URI_PREFIX_SEC_CRD,
    URI_PREFIX_SPICYGOV_DOCUMENT,
    ZCTA5_PATTERN,
    BillKey,
    BioguideKey,
    Cd118Key,
    Cd119Key,
    Cd120Key,
    CmsCcnKey,
    CmsPacIdKey,
    CongressBillKey,
    CongressionalInstitutionIdKey,
    CountyFips2020Key,
    CountyFips2022Key,
    CourtListenerDocketIdKey,
    CourtListenerPersonIdKey,
    CtTownFipsKey,
    DotgovDomainKey,
    EinKey,
    EpaFrsIdKey,
    EpaTriFacilityIdKey,
    FaraRegIdKey,
    FccFrnKey,
    FecCandidateKey,
    FecCommitteeKey,
    FjcJudgeKey,
    FsisEstNumberKey,
    GleifRaEntityKey,
    GovInfoPackageKey,
    IsoBicKey,
    IsoMicKey,
    KeyErrorDiagnostic,
    LdaLobbyistIdKey,
    NassAkAgAreaKey,
    NassPrAgRegionKey,
    NpiKey,
    OcdDivisionIdKey,
    OcdOrganizationIdKey,
    OcdPersonIdKey,
    OfacUidKey,
    OrganizationKey,
    PersonKey,
    RegulatoryCommentKey,
    RegulatoryDocumentKey,
    RegulatoryLegislativeBridgeKey,
    RollCallKey,
    SamExclusionIdKey,
    ScdbJusticeIdKey,
    SecAdvFileNumberKey,
    SecCikKey,
    SecCrdNumberKey,
    SenateNominationIdKey,
    StateAbbrKey,
    StateCharterIdKey,
    StateFipsKey,
    UeiKey,
    WitnessAppearanceKey,
    Zcta5Key,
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

    p_ref = PersonKey.parse("ref_person:0123456789abcdef")
    assert p_ref.canonical_id == "ref_person:0123456789abcdef"
    assert p_ref.slug == "0123456789abcdef"
    assert p_ref.uri == "urn:spicyentities:ref_person:0123456789abcdef"
    assert PersonKey.parse("URN:SPICYENTITIES:REF_PERSON:0123456789ABCDEF") == p_ref

    for bad in (
        "",
        "nancy-pelosi",
        "org:epa",
        "ref_org:0123456789abcdef",
        "person:",
        "ref_person:",
        "person:-bad",
        "person:bad-",
        "person:bad_underscore",
        "ref_person:bad_underscore",
    ):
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

    o_ref = OrganizationKey.parse("ref_org:0123456789abcdef")
    assert o_ref.canonical_id == "ref_org:0123456789abcdef"
    assert o_ref.slug == "0123456789abcdef"
    assert o_ref.uri == "urn:spicyentities:ref_org:0123456789abcdef"
    assert OrganizationKey.parse("URN:SPICYENTITIES:REF_ORG:0123456789ABCDEF") == o_ref

    for bad in (
        "",
        "epa",
        "person:nancy-pelosi",
        "ref_person:0123456789abcdef",
        "org:",
        "ref_org:",
        "org:-bad",
        "org:bad-",
        "ref_org:bad_underscore",
    ):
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


# ---------------------------------------------------------------------------
# Wave 2 institutional, FARA, OFAC, and SAM exclusion schemes
# ---------------------------------------------------------------------------


def test_congressional_institution_id_key_from_sample_and_semantics() -> None:
    sample = json.loads((Path(__file__).with_name("fixtures") / "congressional-institution-ids-sample.json").read_bytes())
    for value in sample["valid_ids"]:
        key = CongressionalInstitutionIdKey.parse(value)
        assert key.institution_id == key.canonical_id == value
        assert key.uri == f"{URI_PREFIX_CONGRESSIONAL_INSTITUTION}{value}"
        assert CongressionalInstitutionIdKey.parse(key.uri) == key
    for bad in sample["invalid_examples"]:
        with pytest.raises(KeyErrorDiagnostic) as exc:
            CongressionalInstitutionIdKey.parse(bad)
        assert (exc.value.code, exc.value.key_value) == ("KEY-CONGRESSIONAL-INSTITUTION-FORMAT", bad)
    assert CONCEPT_CONGRESSIONAL_INSTITUTION_ID == "urn:ddk:legislative:concept:congressional-institution-id"
    assert CONGRESSIONAL_INSTITUTION_ID_PATTERN == load_definition("congressional-institution-id")["logicalTypeOptions"]["pattern"]
    assert _multiplicity("congressional-institution-id") == "once_per_entity"
    assert "Closed three-value vocabulary" in _usage_note("congressional-institution-id")


def test_fara_ofac_and_sam_exclusion_keys_from_live_samples() -> None:
    fara_sample = json.loads((Path(__file__).with_name("fixtures") / "fara-reg-ids-sample.json").read_bytes())
    for value in fara_sample["valid_ids"].values():
        key = FaraRegIdKey.parse(value)
        assert key.fara_reg_id == key.canonical_id == value
    assert FaraRegIdKey.parse("001").canonical_id == "001"
    for bad in fara_sample["invalid_ids"]:
        with pytest.raises(KeyErrorDiagnostic) as exc:
            FaraRegIdKey.parse(bad)
        assert (exc.value.code, exc.value.key_value) == ("KEY-FARA-REG-FORMAT", bad)
    assert CONCEPT_FARA_REG_ID == "urn:ddk:lobbying:concept:fara-reg-id"
    assert FARA_REG_ID_PATTERN == load_definition("fara-reg-id")["logicalTypeOptions"]["pattern"]
    assert _multiplicity("fara-reg-id") == "once_per_entity"
    assert not hasattr(FaraRegIdKey, "uri")

    ofac_sample = json.loads((Path(__file__).with_name("fixtures") / "ofac-uids-sample.json").read_bytes())
    for value in ofac_sample["valid_ids"].values():
        key = OfacUidKey.parse(value)
        assert key.ofac_uid == key.canonical_id == value
    for bad in ofac_sample["invalid_ids"]:
        with pytest.raises(KeyErrorDiagnostic) as exc:
            OfacUidKey.parse(bad)
        assert (exc.value.code, exc.value.key_value) == ("KEY-OFAC-UID-FORMAT", bad)
    assert CONCEPT_OFAC_UID == "urn:ddk:sanctions:concept:ofac-uid"
    assert OFAC_UID_PATTERN == load_definition("ofac-uid")["logicalTypeOptions"]["pattern"]
    assert _multiplicity("ofac-uid") == "once_per_entity"
    assert not hasattr(OfacUidKey, "uri")

    sam_sample = json.loads((Path(__file__).with_name("fixtures") / "sam-exclusion-ids-sample.json").read_bytes())
    for value in sam_sample["valid_ids"].values():
        key = SamExclusionIdKey.parse(value)
        assert key.sam_exclusion_id == key.canonical_id == value
    for bad in sam_sample["invalid_ids"]:
        with pytest.raises(KeyErrorDiagnostic) as exc:
            SamExclusionIdKey.parse(bad)
        assert (exc.value.code, exc.value.key_value) == ("KEY-SAM-EXCLUSION-FORMAT", bad)
    assert CONCEPT_SAM_EXCLUSION_ID == "urn:ddk:procurement:concept:sam-exclusion-id"
    assert SAM_EXCLUSION_ID_PATTERN == load_definition("sam-exclusion-id")["logicalTypeOptions"]["pattern"]
    assert _multiplicity("sam-exclusion-id") == "multiple"
    assert not hasattr(SamExclusionIdKey, "uri")


@pytest.mark.parametrize(
    ("key_cls", "code"),
    [
        (CongressionalInstitutionIdKey, "KEY-CONGRESSIONAL-INSTITUTION-FORMAT"),
        (FaraRegIdKey, "KEY-FARA-REG-FORMAT"),
        (OfacUidKey, "KEY-OFAC-UID-FORMAT"),
        (SamExclusionIdKey, "KEY-SAM-EXCLUSION-FORMAT"),
    ],
)
@pytest.mark.parametrize(("bad_value", "expected_type"), [(123, "int"), (True, "bool"), (None, "NoneType")])
def test_wave2_keys_refuse_non_string_values(
    key_cls: type, code: str, bad_value: object, expected_type: str
) -> None:
    with pytest.raises(KeyErrorDiagnostic) as exc:
        key_cls.parse(bad_value)  # type: ignore[arg-type]
    assert exc.value.code == code
    assert f"must be a str, got {expected_type}" in str(exc.value)


# ---------------------------------------------------------------------------
# Wave 3 schemes: CMS, GLEIF/ISO, SEC ADV, and Gov/Infra (Streams 3A-3D)
# ---------------------------------------------------------------------------


def test_wave3_cms_keys_from_live_samples_and_zero_padding() -> None:
    pac_fx = json.loads((Path(__file__).with_name("fixtures") / "cms-pac-ids-sample.json").read_bytes())
    for value in pac_fx["valid_ids"].values():
        key = CmsPacIdKey.parse(value)
        assert key.pac_id == key.canonical_id == value
        assert key.uri == f"{URI_PREFIX_CMS_PAC_ID}{value}"
        assert CmsPacIdKey.parse(key.uri) == key
    assert CmsPacIdKey.from_unpadded("42198374").canonical_id == "0042198374"
    for bad in (*pac_fx["invalid_ids"], *pac_fx["rejected_semantic_ids"]):
        with pytest.raises(KeyErrorDiagnostic) as exc:
            CmsPacIdKey.parse(bad)
        assert exc.value.code == "KEY-CMS-PAC-ID-FORMAT"
    with pytest.raises(KeyErrorDiagnostic) as exc:
        CmsPacIdKey.from_unpadded("0")
    assert exc.value.code == "KEY-CMS-PAC-ID-FORMAT"
    assert CONCEPT_CMS_PAC_ID == "urn:ddk:healthcare:concept:cms-pac-id"
    assert CMS_PAC_ID_PATTERN == load_definition("cms-pac-id")["logicalTypeOptions"]["pattern"]
    assert _multiplicity("cms-pac-id") == "once_per_entity"

    ccn_fx = json.loads((Path(__file__).with_name("fixtures") / "cms-ccns-sample.json").read_bytes())
    for value in ccn_fx["valid_ids"].values():
        key = CmsCcnKey.parse(value)
        assert key.ccn == key.canonical_id == value
        assert key.uri == f"{URI_PREFIX_CMS_CCN}{value}"
        assert CmsCcnKey.parse(key.uri) == key
    for bad in ccn_fx["invalid_ids"]:
        with pytest.raises(KeyErrorDiagnostic) as exc:
            CmsCcnKey.parse(bad)
        assert exc.value.code == "KEY-CMS-CCN-FORMAT"
    assert CONCEPT_CMS_CCN == "urn:ddk:healthcare:concept:cms-ccn"
    assert CMS_CCN_PATTERN == load_definition("cms-ccn")["logicalTypeOptions"]["pattern"]
    assert _multiplicity("cms-ccn") == "multiple"


def test_wave3_gleif_and_iso_keys_from_samples() -> None:
    ra_fx = json.loads((Path(__file__).with_name("fixtures") / "gleif-ra-entity-ids-sample.json").read_bytes())
    for value in ra_fx["valid_ids"].values():
        key = GleifRaEntityKey.parse(value)
        assert key.canonical_id == value
        assert GleifRaEntityKey.from_parts(key.ra_code, key.jurisdiction, key.native_id) == key
    fdic_key = GleifRaEntityKey.parse("RA000744|US|35444")
    assert (fdic_key.ra_code, fdic_key.jurisdiction, fdic_key.native_id) == ("RA000744", "US", "35444")
    for bad in ra_fx["invalid_ids"]:
        with pytest.raises(KeyErrorDiagnostic) as exc:
            GleifRaEntityKey.parse(bad)
        assert exc.value.code == "KEY-GLEIF-RA-ENTITY-FORMAT"
    for sentinel in ("RA888888|US|12345", "RA999999|GB|99999"):
        with pytest.raises(KeyErrorDiagnostic) as exc:
            GleifRaEntityKey.parse(sentinel)
        assert exc.value.code == "KEY-GLEIF-RA-ENTITY-SENTINEL"
    assert CONCEPT_GLEIF_RA_ENTITY_ID == "urn:ddk:corporate:concept:gleif-ra-entity-id"
    assert GLEIF_RA_ENTITY_ID_PATTERN == load_definition("gleif-ra-entity-id")["logicalTypeOptions"]["pattern"]
    assert _multiplicity("gleif-ra-entity-id") == "multiple"

    bic_fx = json.loads((Path(__file__).with_name("fixtures") / "iso-bics-sample.json").read_bytes())
    for value in bic_fx["valid_ids"].values():
        key = IsoBicKey.parse(value)
        assert key.canonical_id == value
        assert key.is_branch == (len(value) == 11)
    for bad in bic_fx["invalid_ids"]:
        with pytest.raises(KeyErrorDiagnostic) as exc:
            IsoBicKey.parse(bad)
        assert exc.value.code == "KEY-ISO-BIC-FORMAT"
    assert CONCEPT_ISO_BIC == "urn:ddk:corporate:concept:iso-bic"
    assert ISO_BIC_PATTERN == load_definition("iso-bic")["logicalTypeOptions"]["pattern"]

    mic_fx = json.loads((Path(__file__).with_name("fixtures") / "iso-mics-sample.json").read_bytes())
    for value in mic_fx["valid_ids"].values():
        assert IsoMicKey.parse(value).canonical_id == value
    for bad in mic_fx["invalid_ids"]:
        with pytest.raises(KeyErrorDiagnostic) as exc:
            IsoMicKey.parse(bad)
        assert exc.value.code == "KEY-ISO-MIC-FORMAT"
    assert CONCEPT_ISO_MIC == "urn:ddk:corporate:concept:iso-mic"
    assert ISO_MIC_PATTERN == load_definition("iso-mic")["logicalTypeOptions"]["pattern"]


def test_wave3_sec_adv_keys_from_samples() -> None:
    crd_fx = json.loads((Path(__file__).with_name("fixtures") / "sec-crd-numbers-sample.json").read_bytes())
    for value in crd_fx["valid_ids"].values():
        key = SecCrdNumberKey.parse(value)
        assert key.canonical_id == value
        assert key.uri == f"{URI_PREFIX_SEC_CRD}{value}"
        assert SecCrdNumberKey.parse(key.uri) == key
    for bad in crd_fx["invalid_ids"]:
        with pytest.raises(KeyErrorDiagnostic) as exc:
            SecCrdNumberKey.parse(bad)
        assert exc.value.code == "KEY-SEC-CRD-FORMAT"
    assert CONCEPT_SEC_CRD_NUMBER == "urn:ddk:corporate:concept:sec-crd-number"
    assert SEC_CRD_NUMBER_PATTERN == load_definition("sec-crd-number")["logicalTypeOptions"]["pattern"]

    adv_fx = json.loads((Path(__file__).with_name("fixtures") / "sec-adv-file-numbers-sample.json").read_bytes())
    for value in adv_fx["valid_ids"].values():
        key = SecAdvFileNumberKey.parse(value)
        assert key.canonical_id == value
        assert key.uri == f"{URI_PREFIX_SEC_ADV_FILE}{value}"
        assert SecAdvFileNumberKey.parse(key.uri) == key
        assert key.adviser_type == ("RIA" if value.startswith("801-") else "ERA")
    for bad in adv_fx["invalid_ids"]:
        with pytest.raises(KeyErrorDiagnostic) as exc:
            SecAdvFileNumberKey.parse(bad)
        assert exc.value.code == "KEY-SEC-ADV-FILE-FORMAT"
    assert CONCEPT_SEC_ADV_FILE_NUMBER == "urn:ddk:corporate:concept:sec-adv-file-number"
    assert SEC_ADV_FILE_NUMBER_PATTERN == load_definition("sec-adv-file-number")["logicalTypeOptions"]["pattern"]


def test_wave3_gov_infra_keys_from_samples() -> None:
    dotgov_fx = json.loads((Path(__file__).with_name("fixtures") / "dotgov-domains-sample.json").read_bytes())
    for value in dotgov_fx["valid_ids"].values():
        assert DotgovDomainKey.parse(value).canonical_id == value
    for bad in dotgov_fx["invalid_ids"]:
        with pytest.raises(KeyErrorDiagnostic) as exc:
            DotgovDomainKey.parse(bad)
        assert exc.value.code == "KEY-DOTGOV-DOMAIN-FORMAT"
    assert CONCEPT_DOTGOV_DOMAIN == "urn:ddk:gov-infra:concept:dotgov-domain"
    assert DOTGOV_DOMAIN_PATTERN == load_definition("dotgov-domain")["logicalTypeOptions"]["pattern"]

    ocd_p_fx = json.loads((Path(__file__).with_name("fixtures") / "ocd-person-ids-sample.json").read_bytes())
    for value in ocd_p_fx["valid_ids"].values():
        key = OcdPersonIdKey.parse(value)
        assert key.canonical_id == value
        assert value.endswith(key.uuid)
    for bad in ocd_p_fx["invalid_ids"]:
        with pytest.raises(KeyErrorDiagnostic) as exc:
            OcdPersonIdKey.parse(bad)
        assert exc.value.code == "KEY-OCD-PERSON-FORMAT"
    assert CONCEPT_OCD_PERSON_ID == "urn:ddk:legislative:concept:ocd-person-id"
    assert OCD_PERSON_ID_PATTERN == load_definition("ocd-person-id")["logicalTypeOptions"]["pattern"]

    ocd_o_fx = json.loads((Path(__file__).with_name("fixtures") / "ocd-organization-ids-sample.json").read_bytes())
    for value in ocd_o_fx["valid_ids"].values():
        key = OcdOrganizationIdKey.parse(value)
        assert key.canonical_id == value
        assert value.endswith(key.uuid)
    for bad in ocd_o_fx["invalid_ids"]:
        with pytest.raises(KeyErrorDiagnostic) as exc:
            OcdOrganizationIdKey.parse(bad)
        assert exc.value.code == "KEY-OCD-ORGANIZATION-FORMAT"
    assert CONCEPT_OCD_ORGANIZATION_ID == "urn:ddk:legislative:concept:ocd-organization-id"
    assert OCD_ORGANIZATION_ID_PATTERN == load_definition("ocd-organization-id")["logicalTypeOptions"]["pattern"]

    frn_fx = json.loads((Path(__file__).with_name("fixtures") / "fcc-frns-sample.json").read_bytes())
    for value in frn_fx["valid_ids"].values():
        assert FccFrnKey.parse(value).canonical_id == value
    assert FccFrnKey.from_unpadded("1234567").canonical_id == "0001234567"
    for bad in (*frn_fx["invalid_ids"], *frn_fx["semantically_rejected_ids"]):
        with pytest.raises(KeyErrorDiagnostic) as exc:
            FccFrnKey.parse(bad)
        assert exc.value.code == "KEY-FCC-FRN-FORMAT"
    assert CONCEPT_FCC_FRN == "urn:ddk:telecom:concept:fcc-frn"
    assert FCC_FRN_PATTERN == load_definition("fcc-frn")["logicalTypeOptions"]["pattern"]

    frs_fx = json.loads((Path(__file__).with_name("fixtures") / "epa-frs-ids-sample.json").read_bytes())
    for value in frs_fx["valid_ids"].values():
        assert EpaFrsIdKey.parse(value).canonical_id == value
    for bad in frs_fx["invalid_ids"]:
        with pytest.raises(KeyErrorDiagnostic) as exc:
            EpaFrsIdKey.parse(bad)
        assert exc.value.code == "KEY-EPA-FRS-FORMAT"
    assert CONCEPT_EPA_FRS_ID == "urn:ddk:environment:concept:epa-frs-id"
    assert EPA_FRS_ID_PATTERN == load_definition("epa-frs-id")["logicalTypeOptions"]["pattern"]

    tri_fx = json.loads((Path(__file__).with_name("fixtures") / "epa-tri-facility-ids-sample.json").read_bytes())
    for value in tri_fx["valid_ids"].values():
        assert EpaTriFacilityIdKey.parse(value).canonical_id == value
    for bad in tri_fx["invalid_ids"]:
        with pytest.raises(KeyErrorDiagnostic) as exc:
            EpaTriFacilityIdKey.parse(bad)
        assert exc.value.code == "KEY-EPA-TRI-FACILITY-FORMAT"
    # Post-2009 EPA TRI-MEweb 'W'-at-position-5 facility IDs (live US_1a_2025.txt):
    assert EpaTriFacilityIdKey.parse("0096WMLNSDCALLE").canonical_id == "0096WMLNSDCALLE"
    assert EpaTriFacilityIdKey.parse("3131WLDCST881HD").canonical_id == "3131WLDCST881HD"
    assert EPA_TRI_FACILITY_ID_PATTERN == "^[0-9]{4}[0-9A-Z][A-Z0-9]{10}$"
    assert CONCEPT_EPA_TRI_FACILITY_ID == "urn:ddk:environment:concept:epa-tri-facility-id"
    assert EPA_TRI_FACILITY_ID_PATTERN == load_definition("epa-tri-facility-id")["logicalTypeOptions"]["pattern"]


@pytest.mark.parametrize(
    ("key_cls", "code"),
    [
        (CmsPacIdKey, "KEY-CMS-PAC-ID-FORMAT"),
        (CmsCcnKey, "KEY-CMS-CCN-FORMAT"),
        (GleifRaEntityKey, "KEY-GLEIF-RA-ENTITY-FORMAT"),
        (IsoBicKey, "KEY-ISO-BIC-FORMAT"),
        (IsoMicKey, "KEY-ISO-MIC-FORMAT"),
        (SecCrdNumberKey, "KEY-SEC-CRD-FORMAT"),
        (SecAdvFileNumberKey, "KEY-SEC-ADV-FILE-FORMAT"),
        (DotgovDomainKey, "KEY-DOTGOV-DOMAIN-FORMAT"),
        (OcdPersonIdKey, "KEY-OCD-PERSON-FORMAT"),
        (OcdOrganizationIdKey, "KEY-OCD-ORGANIZATION-FORMAT"),
        (FccFrnKey, "KEY-FCC-FRN-FORMAT"),
        (EpaFrsIdKey, "KEY-EPA-FRS-FORMAT"),
        (EpaTriFacilityIdKey, "KEY-EPA-TRI-FACILITY-FORMAT"),
    ],
)
@pytest.mark.parametrize(("bad_value", "expected_type"), [(123, "int"), (True, "bool"), (None, "NoneType")])
def test_wave3_keys_refuse_non_string_values(
    key_cls: type, code: str, bad_value: object, expected_type: str
) -> None:
    with pytest.raises(KeyErrorDiagnostic) as exc:
        key_cls.parse(bad_value)  # type: ignore[arg-type]
    assert exc.value.code == code
    assert f"must be a str, got {expected_type}" in str(exc.value)


# ---------------------------------------------------------------------------
# Wave 4 scheme: U.S. state secretary-of-state composite charter IDs (Stream 4A)
# ---------------------------------------------------------------------------


def test_wave4_state_charter_id_key_from_samples_and_validation() -> None:
    fx = json.loads((Path(__file__).with_name("fixtures") / "state-charter-ids-sample.json").read_bytes())
    for value in fx["valid_ids"].values():
        key = StateCharterIdKey.parse(value)
        assert key.canonical_id == value
        assert key.state_charter_id == value
        jurisdiction, charter_number = value.split("|", 1)
        assert key.jurisdiction == jurisdiction
        assert key.state_code == jurisdiction[3:]
        assert key.charter_number == charter_number
        assert StateCharterIdKey.from_parts(jurisdiction, charter_number) == key

    # Leading zeros stay verbatim text.
    ct = StateCharterIdKey.parse("US-CT|0001234")
    assert (ct.jurisdiction, ct.state_code, ct.charter_number) == ("US-CT", "CT", "0001234")
    assert StateCharterIdKey.parse("US-NC|0001234.1").charter_number == "0001234.1"

    # Exact 2-letter USPS set: 50 states + DC, PR, VI, GU, AS, MP.
    valid_usps = (
        "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA",
        "HI", "ID", "IL", "IN", "IA", "KS", "KY", "LA", "ME", "MD",
        "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ",
        "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC",
        "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY",
        "DC", "PR", "VI", "GU", "AS", "MP",
    )
    assert len(valid_usps) == 56
    for code in valid_usps:
        parsed = StateCharterIdKey.parse(f"US-{code}|0001")
        assert parsed.state_code == code
        assert parsed.charter_number == "0001"

    for bad_jurisdiction in ("US-XX|0001234", "US-ZZ|0001234", "US-UK|0001234", "US-AA|0001234"):
        with pytest.raises(KeyErrorDiagnostic) as exc:
            StateCharterIdKey.parse(bad_jurisdiction)
        assert exc.value.code == "KEY-STATE-CHARTER-JURISDICTION"

    for bad in fx["invalid_ids"]:
        with pytest.raises(KeyErrorDiagnostic) as exc:
            StateCharterIdKey.parse(bad)
        assert exc.value.code == "KEY-STATE-CHARTER-FORMAT"

    for key_name, float_bad in fx["parser_semantic_rejections"].items():
        if key_name == "note":
            continue
        with pytest.raises(KeyErrorDiagnostic) as exc:
            StateCharterIdKey.parse(float_bad)
        assert exc.value.code == "KEY-STATE-CHARTER-FLOAT-COERCED"
    with pytest.raises(KeyErrorDiagnostic) as exc:
        StateCharterIdKey.parse("US-FL|00042.0")
    assert exc.value.code == "KEY-STATE-CHARTER-FLOAT-COERCED"

    for bad_value, expected_type in ((123, "int"), (True, "bool"), (None, "NoneType")):
        with pytest.raises(KeyErrorDiagnostic) as exc:
            StateCharterIdKey.parse(bad_value)  # type: ignore[arg-type]
        assert exc.value.code == "KEY-STATE-CHARTER-FORMAT"
        assert f"must be a str, got {expected_type}" in str(exc.value)

    with pytest.raises(KeyErrorDiagnostic) as exc:
        StateCharterIdKey.from_parts("US-CT", 1234)  # type: ignore[arg-type]
    assert exc.value.code == "KEY-STATE-CHARTER-FORMAT"

    assert CONCEPT_STATE_CHARTER_ID == "urn:ddk:corporate:concept:state-charter-id"
    assert STATE_CHARTER_ID_PATTERN == load_definition("state-charter-id")["logicalTypeOptions"]["pattern"]
    assert _multiplicity("state-charter-id") == "once_per_entity"
    assert not hasattr(StateCharterIdKey, "uri")


# ---------------------------------------------------------------------------
# U.S. civic geography and CourtListener docket keys (ss-hn93)
# ---------------------------------------------------------------------------


def test_state_abbr_and_state_fips_keys_and_eavs_scope() -> None:
    assert len(EAVS_STATE_ABBRS) == 56
    assert CONCEPT_STATE_ABBR == "urn:ddk:geography:concept:state-abbr"
    assert CONCEPT_STATE_FIPS == "urn:ddk:geography:concept:state-fips"
    assert STATE_ABBR_PATTERN == load_definition("state-abbr")["logicalTypeOptions"]["pattern"]
    assert STATE_FIPS_PATTERN == load_definition("state-fips")["logicalTypeOptions"]["pattern"]

    al = StateAbbrKey.parse("AL")
    assert (al.canonical_id, al.state_fips, al.is_eavs_unit) == ("AL", "01", True)
    assert StateFipsKey.parse("01").state_abbr == "AL"
    assert StateFipsKey.parse("09").is_eavs_unit is True
    assert StateFipsKey.parse("72").state_abbr == "PR"

    # Freely Associated States / UM / USPS military codes are valid USPS/ANSI abbrs outside EAVS 56 units.
    fm = StateAbbrKey.parse("FM")
    assert (fm.state_fips, fm.is_eavs_unit) == ("64", False)
    assert StateFipsKey.parse("64").is_eavs_unit is False
    aa = StateAbbrKey.parse("AA")
    assert (aa.state_fips, aa.is_eavs_unit) == (None, False)

    state_note = _usage_note("state-abbr")
    assert "EAVS 56 units" in state_note and "US" in state_note and "FM" in state_note
    fips_note = _usage_note("state-fips")
    assert "leading zeros" in fips_note


def test_county_fips_vintages_isolate_connecticut_and_historical_codes() -> None:
    assert CONCEPT_COUNTY_FIPS_2020 == "urn:ddk:geography:concept:county-fips-2020"
    assert CONCEPT_COUNTY_FIPS_2022 == "urn:ddk:geography:concept:county-fips-2022"
    assert COUNTY_FIPS_2020_PATTERN == load_definition("county-fips-2020")["logicalTypeOptions"]["pattern"]
    assert COUNTY_FIPS_2022_PATTERN == load_definition("county-fips-2022")["logicalTypeOptions"]["pattern"]

    # Unchanged counties parse under both vintages and preserve leading zeros.
    for code in ("01001", "48201", "72127"):
        k20 = CountyFips2020Key.parse(code)
        k22 = CountyFips2022Key.parse(code)
        assert (k20.canonical_id, k20.state_fips, k20.county_code, k20.vintage) == (code, code[:2], code[2:], "2020")
        assert (k22.canonical_id, k22.state_fips, k22.county_code, k22.vintage) == (code, code[:2], code[2:], "2022")

    assert len(CT_LEGACY_COUNTY_FIPS) == 8
    assert len(CT_PLANNING_REGION_FIPS) == 9
    for ct_legacy in sorted(CT_LEGACY_COUNTY_FIPS):
        k20 = CountyFips2020Key.parse(ct_legacy)
        assert k20.is_ct_legacy_county is True and k20.state_abbr == "CT"
        with pytest.raises(KeyErrorDiagnostic) as exc:
            CountyFips2022Key.parse(ct_legacy)
        assert (exc.value.code, exc.value.key_value) == ("KEY-COUNTY-FIPS-2022-FORMAT", ct_legacy)

    for ct_pr in sorted(CT_PLANNING_REGION_FIPS):
        k22 = CountyFips2022Key.parse(ct_pr)
        assert k22.is_ct_planning_region is True and k22.state_abbr == "CT"
        with pytest.raises(KeyErrorDiagnostic) as exc:
            CountyFips2020Key.parse(ct_pr)
        assert (exc.value.code, exc.value.key_value) == ("KEY-COUNTY-FIPS-2020-FORMAT", ct_pr)

    # Pre-2020 historical county codes vs modern successors / retired codes.
    for old_code, new_code in (
        ("02261", "02063"),
        ("02270", "02158"),
        ("46113", "46102"),
        ("51515", "51019"),
        ("51560", "51005"),
    ):
        assert CountyFips2020Key.parse(old_code).canonical_id == old_code
        assert CountyFips2022Key.parse(new_code).canonical_id == new_code
        with pytest.raises(KeyErrorDiagnostic) as exc:
            CountyFips2022Key.parse(old_code)
        assert exc.value.code == "KEY-COUNTY-FIPS-2022-FORMAT"

    note_2020 = _usage_note("county-fips-2020")
    note_2022 = _usage_note("county-fips-2022")
    assert "owl:sameAs" in note_2020 and "17140" in note_2020 and "55xxx" in note_2020
    assert "owl:sameAs" in note_2022 and "02261" in note_2022 and "51560" in note_2022 and "29380" in note_2022


def test_ct_town_fips_accepts_legacy_and_planning_region_cousubs() -> None:
    assert CONCEPT_CT_TOWN_FIPS == "urn:ddk:geography:concept:ct-town-fips"
    assert CT_TOWN_FIPS_PATTERN == load_definition("ct-town-fips")["logicalTypeOptions"]["pattern"]
    assert _multiplicity("ct-town-fips") == "multiple"

    legacy_bethel = CtTownFipsKey.parse("0900104720")
    modern_bethel = CtTownFipsKey.parse("0919004720")
    assert (legacy_bethel.state_fips, legacy_bethel.state_abbr, legacy_bethel.county_fips, legacy_bethel.town_code, legacy_bethel.vintage_era) == (
        "09", "CT", "09001", "04720", "legacy_2020"
    )
    assert (modern_bethel.state_fips, modern_bethel.state_abbr, modern_bethel.county_fips, modern_bethel.town_code, modern_bethel.vintage_era) == (
        "09", "CT", "09190", "04720", "planning_region_2022"
    )
    assert legacy_bethel.town_code == modern_bethel.town_code == "04720"
    assert legacy_bethel != modern_bethel


def test_congressional_district_vintage_keys_and_census_rules() -> None:
    from refspec.spicyentities.keys import (
        _CD_2020_CYCLE_MAX_DISTRICT,
        _CONGRESSIONAL_STATE_FIPS,
        AT_LARGE_CONGRESSIONAL_STATE_FIPS_2020_CYCLE,
        NONVOTING_CONGRESSIONAL_STATE_FIPS,
    )

    assert len({CONCEPT_CD_118, CONCEPT_CD_119, CONCEPT_CD_120}) == 3
    assert CONCEPT_CD_118 == "urn:ddk:geography:concept:cd-118"
    assert CONCEPT_CD_119 == "urn:ddk:geography:concept:cd-119"
    assert CONCEPT_CD_120 == "urn:ddk:geography:concept:cd-120"
    assert CD_118_PATTERN == load_definition("cd-118")["logicalTypeOptions"]["pattern"]
    assert CD_119_PATTERN == load_definition("cd-119")["logicalTypeOptions"]["pattern"]
    assert CD_120_PATTERN == load_definition("cd-120")["logicalTypeOptions"]["pattern"]

    # Closed 2020-cycle apportionment partition: 44 multi-district + 6 at-large + 6 nonvoting = 56; 429 + 6 = 435 seats.
    multi_fips = frozenset(_CD_2020_CYCLE_MAX_DISTRICT)
    assert len(multi_fips) == 44
    assert multi_fips.isdisjoint(AT_LARGE_CONGRESSIONAL_STATE_FIPS_2020_CYCLE)
    assert multi_fips.isdisjoint(NONVOTING_CONGRESSIONAL_STATE_FIPS)
    assert AT_LARGE_CONGRESSIONAL_STATE_FIPS_2020_CYCLE.isdisjoint(NONVOTING_CONGRESSIONAL_STATE_FIPS)
    assert multi_fips | AT_LARGE_CONGRESSIONAL_STATE_FIPS_2020_CYCLE | NONVOTING_CONGRESSIONAL_STATE_FIPS == _CONGRESSIONAL_STATE_FIPS
    assert sum(_CD_2020_CYCLE_MAX_DISTRICT.values()) + len(AT_LARGE_CONGRESSIONAL_STATE_FIPS_2020_CYCLE) == 435

    for cls, congress in ((Cd118Key, 118), (Cd119Key, 119), (Cd120Key, 120)):
        regular = cls.parse("0902")
        assert (regular.congress, regular.state_fips, regular.state_abbr, regular.district_code) == (
            congress, "09", "CT", "02"
        )
        assert not (regular.is_at_large or regular.is_nonvoting_delegate or regular.is_water_only)
        for max_valid in ("0107", "0652", "1502", "3002", "4838"):
            assert cls.parse(max_valid).canonical_id == max_valid
        at_large = cls.parse("0200")
        assert at_large.is_at_large is True and at_large.state_abbr == "AK"
        delegate = cls.parse("1198")
        assert delegate.is_nonvoting_delegate is True and delegate.state_abbr == "DC"
        pr_rc = cls.parse("7298")
        assert pr_rc.is_nonvoting_delegate is True and pr_rc.state_abbr == "PR"
        for water_geoid, water_abbr in (("17ZZ", "IL"), ("09ZZ", "CT")):
            water = cls.parse(water_geoid)
            assert water.is_water_only is True and water.state_abbr == water_abbr

    for stem in ("cd-118", "cd-119", "cd-120"):
        note = _usage_note(stem)
        assert "hud_cd_geoid" in note and "cd_code" in note and "AL, GA, LA, NC, NY" in note
        assert "SC" not in note


def test_zcta5_ocd_division_and_courtlistener_docket_keys() -> None:
    assert CONCEPT_ZCTA5 == "urn:ddk:geography:concept:zcta5"
    assert ZCTA5_PATTERN == load_definition("zcta5")["logicalTypeOptions"]["pattern"]
    z_pr = Zcta5Key.parse("00601")
    assert (z_pr.canonical_id, z_pr.zcta3) == ("00601", "006")
    assert Zcta5Key.parse("20746").zcta3 == "207"
    assert "zip5" in _usage_note("zcta5")

    assert CONCEPT_OCD_DIVISION_ID == "urn:ddk:geography:concept:ocd-division-id"
    assert OCD_DIVISION_ID_PATTERN == load_definition("ocd-division-id")["logicalTypeOptions"]["pattern"]
    ocd = OcdDivisionIdKey.parse("ocd-division/country:us/state:al/cd:2")
    assert ocd.country == "us"
    assert ocd.segments == (("country", "us"), ("state", "al"), ("cd", "2"))
    assert OcdDivisionIdKey.parse("ocd-division/country:us").segments == (("country", "us"),)
    assert OcdDivisionIdKey.parse("ocd-division/country:us/state:ak/cd:at-large").segments[-1] == ("cd", "at-large")
    assert OcdDivisionIdKey.parse("ocd-division/country:us/state:ny/place:new_york/council_district:36").segments[-1] == (
        "council_district", "36"
    )
    assert "ocd-jurisdiction" in _usage_note("ocd-division-id")

    assert CONCEPT_COURTLISTENER_DOCKET_ID == "urn:ddk:judicial:concept:courtlistener-docket-id"
    assert COURTLISTENER_DOCKET_ID_PATTERN == load_definition("courtlistener-docket-id")["logicalTypeOptions"]["pattern"]
    assert _multiplicity("courtlistener-docket-id") == "once_per_entity"
    for val in ("1", "1001069", "73613631"):
        key = CourtListenerDocketIdKey.parse(val)
        assert key.docket_id == key.canonical_id == val
    docket_note = _usage_note("courtlistener-docket-id")
    assert "court_docket_groups" in docket_note and "regulations-gov-docket-id" in docket_note
    assert "(court_id, docket_number) alone is insufficient" in docket_note

    for cls in (
        StateAbbrKey,
        StateFipsKey,
        CountyFips2020Key,
        CountyFips2022Key,
        CtTownFipsKey,
        Cd118Key,
        Cd119Key,
        Cd120Key,
        Zcta5Key,
        OcdDivisionIdKey,
        CourtListenerDocketIdKey,
    ):
        assert not hasattr(cls, "uri")
        assert not hasattr(cls, "from_slug")


@pytest.mark.parametrize(
    ("key_cls", "code", "mutations"),
    [
        (
            StateAbbrKey,
            "KEY-STATE-ABBR-FORMAT",
            ("", "ca", "Ca", " CA", "CA ", "CA\n", "USA", "12", "US", "XX", "ZZ"),
        ),
        (
            StateFipsKey,
            "KEY-STATE-FIPS-FORMAT",
            ("", "1", "9", "001", " 01", "01 ", "01\n", "00", "03", "07", "14", "43", "52", "99", "CA", "١٢"),
        ),
        (
            CountyFips2020Key,
            "KEY-COUNTY-FIPS-2020-FORMAT",
            (
                "", "1001", "010010", " 01001", "01001 ", "01001\n",
                "09110", "09120", "09190",  # CT 2022 Planning Regions refused under 2020
                "09000", "09002", "09999",  # invalid CT prefixes
                "01000", "01999", "23099",  # statewide / unknown / synthetic EAC Maine placeholder
                "00001", "03001", "99001",  # invalid state FIPS prefixes
            ),
        ),
        (
            CountyFips2022Key,
            "KEY-COUNTY-FIPS-2022-FORMAT",
            (
                "", "1001", "091100", " 09110", "09110 ", "09110\n",
                "09001", "09003", "09015",  # CT 2020 legacy counties refused under 2022
                "09000", "09100", "09999",  # invalid CT prefixes
                "02201", "02232", "02261", "02270", "02280", "12025", "30113", "46113", "51515", "51560",  # retired pre-2020 counties
                "01000", "01999", "23099",  # statewide / unknown / synthetic EAC Maine placeholder
                "00001", "03001", "99001",
            ),
        ),
        (
            CtTownFipsKey,
            "KEY-CT-TOWN-FIPS-FORMAT",
            (
                "", "900104720", "0100104720", "090010472", "09001047200",
                " 0900104720", "0900104720 ", "0900104720\n",
                "0900204720", "0910004720", "0999904720",  # invalid CT county/region prefix
                "0900100000", "0911000000", "0900199999", "0911099999",  # undefined water / placeholder COUSUB
            ),
        ),
        (
            Cd118Key,
            "KEY-CD-118-FORMAT",
            (
                "", "902", "01", "00", "ZZ", "17zz", "09Zz", " 0101", "0101 ", "0101\n",
                "1100", "6000", "6600", "6900", "7200", "7800",  # HUD hud_cd_geoid aliases
                "0108", "0653", "0697", "3003", "1597", "4839",  # out-of-range district numbers
                "0600", "3000", "0201", "0198", "0699", "6498", "0001", "9901",
            ),
        ),
        (
            Cd119Key,
            "KEY-CD-119-FORMAT",
            (
                "", "902", "01", "17zz", " 0102", "0102 ", "1100", "7200",
                "0108", "0653", "0697", "3003", "1597", "4839",
                "0600", "0201", "0198", "0699", "6498", "0001", "9901",
            ),
        ),
        (
            Cd120Key,
            "KEY-CD-120-FORMAT",
            (
                "", "902", "01", "17zz", " 0102", "0102 ", "1100", "7200",
                "0108", "0653", "0697", "3003", "1597", "4839",
                "0600", "0201", "0198", "0699", "6498", "0001", "9901",
            ),
        ),
        (
            Zcta5Key,
            "KEY-ZCTA5-FORMAT",
            ("", "601", "1001", "20746-1234", " 20746", "20746 ", "20746\n", "00000", "99999", "2074X", "٢٠٧٤٦"),
        ),
        (
            OcdDivisionIdKey,
            "KEY-OCD-DIVISION-FORMAT",
            (
                "",
                "ocd-jurisdiction/country:us/state:al/government",
                "ocd-division",
                "ocd-division/country:US/state:al",
                "ocd-division/country:us/state:AL",
                "ocd-division/country:us/",
                "ocd-division/country:u",
                "ocd-division/country:usa",
                "ocd-division/state:al",
                "ocd-division/country:us/state:",
                "ocd-division/country:us/:al",
                "ocd-division/country:us/cd2:1",
                "ocd-division/country:us/place.1:cary",
                "ocd-division/country:us/_bad:1",
                "ocd-division/country:us/-bad:1",
                "ocd-division/country:us/1:2",
                "ocd-division/country:us/state:new york",
                " ocd-division/country:us",
                "ocd-division/country:us ",
                "ocd-division/country:us\n",
                "ocd-division/country:us/state:al?v=1",
            ),
        ),
        (
            CourtListenerDocketIdKey,
            "KEY-COURTLISTENER-DOCKET-FORMAT",
            (
                "", "0", "01", "073613631", "-1", "+12", " 12", "12 ", "12\n",
                "12.0", "12a", "١٢", "urn:courtlistener:docket:12", "ACF-2026-0595",
            ),
        ),
    ],
)
def test_civic_geography_and_docket_negative_mutation_battery(
    key_cls: type, code: str, mutations: tuple[str, ...]
) -> None:
    for raw in mutations:
        with pytest.raises(KeyErrorDiagnostic) as exc:
            key_cls.parse(raw)
        assert (exc.value.code, exc.value.key_value) == (code, raw)


@pytest.mark.parametrize(
    ("key_cls", "code"),
    [
        (StateAbbrKey, "KEY-STATE-ABBR-FORMAT"),
        (StateFipsKey, "KEY-STATE-FIPS-FORMAT"),
        (CountyFips2020Key, "KEY-COUNTY-FIPS-2020-FORMAT"),
        (CountyFips2022Key, "KEY-COUNTY-FIPS-2022-FORMAT"),
        (CtTownFipsKey, "KEY-CT-TOWN-FIPS-FORMAT"),
        (Cd118Key, "KEY-CD-118-FORMAT"),
        (Cd119Key, "KEY-CD-119-FORMAT"),
        (Cd120Key, "KEY-CD-120-FORMAT"),
        (Zcta5Key, "KEY-ZCTA5-FORMAT"),
        (OcdDivisionIdKey, "KEY-OCD-DIVISION-FORMAT"),
        (CourtListenerDocketIdKey, "KEY-COURTLISTENER-DOCKET-FORMAT"),
    ],
)
@pytest.mark.parametrize(
    ("bad_value", "expected_type"),
    [
        (902, "int"),
        (True, "bool"),
        (False, "bool"),
        (None, "NoneType"),
    ],
)
def test_civic_geography_and_docket_keys_refuse_non_string_values(
    key_cls: type, code: str, bad_value: object, expected_type: str
) -> None:
    with pytest.raises(KeyErrorDiagnostic) as exc:
        key_cls.parse(bad_value)  # type: ignore[arg-type]
    assert exc.value.code == code
    assert f"must be a str, got {expected_type}" in str(exc.value)


@pytest.mark.parametrize(
    ("stem", "key_cls", "old_regex_oracle", "probes", "expected_divergences"),
    [
        (
            "state-abbr",
            StateAbbrKey,
            r"^[A-Z]{2}$",
            ("AL", "CT", "DC", "PR", "FM", "US", "XX", "ZZ", "ca", " CA"),
            {"US", "XX", "ZZ"},
        ),
        (
            "state-fips",
            StateFipsKey,
            r"^[0-9]{2}$",
            ("01", "09", "48", "72", "00", "03", "99", "1", "CA"),
            {"00", "03", "99"},
        ),
        (
            "county-fips-2020",
            CountyFips2020Key,
            r"^[0-9]{5}$",
            ("01001", "09001", "46113", "51515", "09110", "01000", "01999", "23099", "00001", "1001"),
            {"09110", "01000", "01999", "23099", "00001"},
        ),
        (
            "county-fips-2022",
            CountyFips2022Key,
            r"^[0-9]{5}$",
            (
                "01001", "09110", "46102", "51019", "09001",
                "02201", "02232", "02261", "02270", "02280", "12025", "30113", "46113", "51515", "51560",
                "01000", "23099", "1001",
            ),
            {
                "09001", "02201", "02232", "02261", "02270", "02280", "12025", "30113",
                "46113", "51515", "51560", "01000", "23099",
            },
        ),
        (
            "ct-town-fips",
            CtTownFipsKey,
            r"^09[0-9]{8}$",
            ("0900104720", "0919004720", "0900204720", "0900100000", "0900199999", "900104720"),
            {"0900204720", "0900100000", "0900199999"},
        ),
        (
            "cd-118",
            Cd118Key,
            r"^[0-9]{2}(?:[0-9]{2}|ZZ)$",
            ("0101", "0200", "1198", "17ZZ", "09ZZ", "1100", "7200", "0108", "0653", "0697", "3003", "1597", "0600", "0201", "0198", "902"),
            {"1100", "7200", "0108", "0653", "0697", "3003", "1597", "0600", "0201", "0198"},
        ),
        (
            "cd-119",
            Cd119Key,
            r"^[0-9]{2}(?:[0-9]{2}|ZZ)$",
            ("0102", "0200", "1198", "17ZZ", "09ZZ", "1100", "7200", "0108", "0653", "0697", "3003", "1597", "0600", "0201", "0198", "902"),
            {"1100", "7200", "0108", "0653", "0697", "3003", "1597", "0600", "0201", "0198"},
        ),
        (
            "cd-120",
            Cd120Key,
            r"^[0-9]{2}(?:[0-9]{2}|ZZ)$",
            ("0102", "0200", "1198", "17ZZ", "09ZZ", "1100", "7200", "0108", "0653", "0697", "3003", "1597", "0600", "0201", "0198", "902"),
            {"1100", "7200", "0108", "0653", "0697", "3003", "1597", "0600", "0201", "0198"},
        ),
        (
            "zcta5",
            Zcta5Key,
            r"^[0-9]{5}$",
            ("00601", "20746", "00000", "99999", "1001"),
            {"00000", "99999"},
        ),
        (
            "ocd-division-id",
            OcdDivisionIdKey,
            r"^ocd-division/country:[a-z]{2}(?:/[a-z][a-z_-]*:[a-z0-9._~-]+)*$",
            (
                "ocd-division/country:us",
                "ocd-division/country:us/state:al/cd:2",
                "ocd-division/country:us/state:ny/place:new_york/council_district:36",
                "ocd-division/country:us/cd2:1",
                "ocd-jurisdiction/country:us/state:al/government",
            ),
            set(),
        ),
        (
            "courtlistener-docket-id",
            CourtListenerDocketIdKey,
            r"^[1-9][0-9]*$",
            ("1", "1001069", "73613631", "0", "01", "-1", "ACF-2026-0595"),
            set(),
        ),
    ],
)
def test_geography_parsers_and_frozen_regex_oracle_divergences(
    stem: str,
    key_cls: type,
    old_regex_oracle: str,
    probes: tuple[str, ...],
    expected_divergences: set[str],
) -> None:
    """Pin deliberate semantic tightenings beyond the SQL/JSON-Schema regex oracle."""
    schema_pattern = load_definition(stem)["logicalTypeOptions"]["pattern"]
    assert schema_pattern == old_regex_oracle
    oracle_re = re.compile(old_regex_oracle)
    observed: set[str] = set()
    for raw in probes:
        oracle_accepts = bool(oracle_re.fullmatch(raw))
        try:
            key_cls.parse(raw)
        except KeyErrorDiagnostic:
            key_accepts = False
        else:
            key_accepts = True
        if oracle_accepts != key_accepts:
            observed.add(raw)
    assert observed == expected_divergences


def test_government_unit_keys_validate_issued_ids_and_canonical_public_links():
    from refspec.spicyentities import CONCEPT_GOV_UNIT_ID, GOV_UNIT_ID_DEFINITION, GovernmentUnitKey

    identifier = "gov_unit:0ef34a567890abcd"
    link = "https://id.spicygov.ai/gov_unit/0ef34a567890abcd"
    key = GovernmentUnitKey.parse(identifier)
    assert CONCEPT_GOV_UNIT_ID == "urn:ddk:entity:concept:gov-unit-id"
    assert GOV_UNIT_ID_DEFINITION == load_definition("gov-unit-id")
    assert key.canonical_id == identifier and key.uri == link
    assert GovernmentUnitKey.parse(link) == key
    assert not hasattr(GovernmentUnitKey, "from_slug")
    for bad in (
        "Vermont", "gov_unit:50", "org:0ef34a567890abcd", "person:0ef34a567890abcd",
        identifier.upper(), identifier[:-1], identifier + "0", identifier + "\n",
        link + "/", link + "?date=2025", link.replace("/gov_unit/", "/org/"),
        link.replace("https:", "http:"), link.replace(".ai/", ".ai.example/"),
    ):
        with pytest.raises(KeyErrorDiagnostic) as exc:
            GovernmentUnitKey.parse(bad)
        assert exc.value.key_value == bad


# ---------------------------------------------------------------------------
# USDA agricultural geography and FSIS inspection keys
# ---------------------------------------------------------------------------


def test_nass_ak_ag_area_key_from_sample_and_county_isolation() -> None:
    sample = json.loads((Path(__file__).with_name("fixtures") / "nass-ak-ag-areas-sample.json").read_bytes())
    assert NASS_AK_AG_AREA_PATTERN == "^(02010|02020|02090|02110|02122)$"
    assert NASS_AK_AG_AREA_PATTERN == load_definition("nass-ak-ag-area")["logicalTypeOptions"]["pattern"]
    assert CONCEPT_NASS_AK_AG_AREA == "urn:ddk:usda:concept:nass-ak-ag-area"
    assert _multiplicity("nass-ak-ag-area") == "once_per_entity"
    assert len(NASS_AK_AG_AREA_NAMES) == 5

    for value in sample["valid_ids"].values():
        key = NassAkAgAreaKey.parse(value)
        assert key.canonical_id == key.area_code == value
        assert key.state_fips == "02"
        assert key.area_name == NASS_AK_AG_AREA_NAMES[value]

    for bad in sample["invalid_ids"]:
        with pytest.raises(KeyErrorDiagnostic) as exc:
            NassAkAgAreaKey.parse(bad)
        assert (exc.value.code, exc.value.key_value) == ("KEY-NASS-AK-AG-AREA-FORMAT", bad)

    # Strict type isolation: overlapping 5-digit strings never compare equal across NASS AK and Census county keys.
    for overlapping in ("02020", "02090", "02110", "02122"):
        nass_key = NassAkAgAreaKey.parse(overlapping)
        assert nass_key != CountyFips2020Key.parse(overlapping)
        assert nass_key != CountyFips2022Key.parse(overlapping)
    assert NassAkAgAreaKey.parse("02010").area_name == "Aleutian Islands"
    assert not hasattr(NassAkAgAreaKey, "uri")
    assert not hasattr(NassAkAgAreaKey, "from_slug")


def test_nass_pr_ag_region_key_from_sample_and_county_isolation() -> None:
    sample = json.loads((Path(__file__).with_name("fixtures") / "nass-pr-ag-regions-sample.json").read_bytes())
    assert NASS_PR_AG_REGION_PATTERN == "^7200[1-8]$"
    assert NASS_PR_AG_REGION_PATTERN == load_definition("nass-pr-ag-region")["logicalTypeOptions"]["pattern"]
    assert CONCEPT_NASS_PR_AG_REGION == "urn:ddk:usda:concept:nass-pr-ag-region"
    assert _multiplicity("nass-pr-ag-region") == "once_per_entity"
    assert len(NASS_PR_AG_REGION_NAMES) == 8
    assert NASS_PR_AG_REGION_NAMES["72001"] == "Utuado"
    assert NASS_PR_AG_REGION_NAMES["72005"] == "Caguas"
    assert NASS_PR_AG_REGION_NAMES["72008"] == "San German"

    for value in sample["valid_ids"].values():
        key = NassPrAgRegionKey.parse(value)
        assert key.canonical_id == key.region_code == value
        assert key.state_fips == "72"
        assert key.region_name == NASS_PR_AG_REGION_NAMES[value]

    for bad in sample["invalid_ids"]:
        with pytest.raises(KeyErrorDiagnostic) as exc:
            NassPrAgRegionKey.parse(bad)
        assert (exc.value.code, exc.value.key_value) == ("KEY-NASS-PR-AG-REGION-FORMAT", bad)

    # Strict type isolation on colliding Census PR municipio codes (Adjuntas 72001, Aguada 72003, Aguadilla 72005, Aguas Buenas 72007).
    for colliding in ("72001", "72003", "72005", "72007"):
        nass_key = NassPrAgRegionKey.parse(colliding)
        assert nass_key != CountyFips2020Key.parse(colliding)
        assert nass_key != CountyFips2022Key.parse(colliding)
    assert not hasattr(NassPrAgRegionKey, "uri")
    assert not hasattr(NassPrAgRegionKey, "from_slug")


def test_fsis_est_number_key_from_sample_and_raw_mpi_normalization() -> None:
    sample = json.loads((Path(__file__).with_name("fixtures") / "fsis-est-numbers-sample.json").read_bytes())
    assert FSIS_EST_NUMBER_PATTERN == load_definition("fsis-est-number")["logicalTypeOptions"]["pattern"]
    assert CONCEPT_FSIS_EST_NUMBER == "urn:ddk:usda:concept:fsis-est-number"
    assert _multiplicity("fsis-est-number") == "multiple"
    assert set(FSIS_GRANT_TYPE_NAMES) == {"M", "P", "G", "V", "I"}

    for value in sample["valid_ids"].values():
        key = FsisEstNumberKey.parse(value)
        assert key.canonical_id == key.est_number == value
        assert key.grants == tuple(value.split("+"))
        assert all(gt in FSIS_GRANT_TYPE_NAMES for gt in key.grant_types)

    smithfield = FsisEstNumberKey.parse("M17D+P7613+V17D")
    assert smithfield.is_composite is True
    assert smithfield.grants == ("M17D", "P7613", "V17D")
    assert smithfield.grant_types == ("M", "P", "V")
    assert FsisEstNumberKey.parse("M1234A").is_composite is False

    for raw, expected in sample["raw_mpi_normalization_cases"].items():
        assert FsisEstNumberKey.from_mpi_raw(raw).canonical_id == expected

    for bad in sample["invalid_ids"]:
        with pytest.raises(KeyErrorDiagnostic) as exc:
            FsisEstNumberKey.parse(bad)
        assert (exc.value.code, exc.value.key_value) == ("KEY-FSIS-EST-NUMBER-FORMAT", bad)

    with pytest.raises(KeyErrorDiagnostic) as exc:
        FsisEstNumberKey.from_mpi_raw(1234)  # type: ignore[arg-type]
    assert exc.value.code == "KEY-FSIS-EST-NUMBER-FORMAT"

    assert not hasattr(FsisEstNumberKey, "uri")
    assert not hasattr(FsisEstNumberKey, "from_slug")


@pytest.mark.parametrize(
    ("key_cls", "code"),
    [
        (NassAkAgAreaKey, "KEY-NASS-AK-AG-AREA-FORMAT"),
        (NassPrAgRegionKey, "KEY-NASS-PR-AG-REGION-FORMAT"),
        (FsisEstNumberKey, "KEY-FSIS-EST-NUMBER-FORMAT"),
    ],
)
@pytest.mark.parametrize(
    ("bad_value", "expected_type"),
    [
        (2020, "int"),
        (True, "bool"),
        (None, "NoneType"),
    ],
)
def test_usda_keys_refuse_non_string_values(
    key_cls: type, code: str, bad_value: object, expected_type: str
) -> None:
    with pytest.raises(KeyErrorDiagnostic) as exc:
        key_cls.parse(bad_value)  # type: ignore[arg-type]
    assert exc.value.code == code
    assert f"must be a str, got {expected_type}" in str(exc.value)
