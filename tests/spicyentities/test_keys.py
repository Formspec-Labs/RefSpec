"""Exercise the regulatory keys against publisher records and the registry grammar."""

import json
import re
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from refspec.registry.identifier_shapes import (
    fr_document_form,
    is_federal_register_document_number,
    normalize_docket_reference,
    normalize_rin,
)
from refspec.spicyentities import (
    DocketKey,
    FederalRegisterDocKey,
    KeyErrorDiagnostic,
    RegulatoryDocketKey,
    RinKey,
    load_definition,
)

FIXTURES = Path(__file__).with_name("fixtures")
EVIDENCE = Path(__file__).resolve().parents[2] / "research" / "evidence"


def test_rin_owner_and_product_round_trips() -> None:
    key = RinKey.parse(" URN:REGULATORY:RIN:0970–ad30 ")
    assert key.rin == key.canonical_id == "0970-AD30"
    assert key.agency_prefix == "0970"
    assert key.uri == "urn:rkaf:us:rin:0970-AD30"
    assert key.product_uri == "urn:regulatory:rin:0970-AD30"
    for raw in (key.uri, key.product_uri, "urn:spicygov:rin:0970-AD30"):
        assert RinKey.parse(raw) == key


@pytest.mark.parametrize("raw", [
    "Not Assigned",
    "urn:regulatory:rin:urn:spicygov:rin:0970-AD30",
    "urn:spicygov:rin:urn:rkaf:us:rin:0970-AD30",
    "urn:rkaf:us:rin:urn:regulatory:rin:0970-AD30",
    "urn:rkaf:us:rin:0970-AD30:extra",
])
def test_rin_rejects_invalid_keys(raw: str) -> None:
    with pytest.raises(KeyErrorDiagnostic) as exc:
        RinKey.parse(raw)
    assert (exc.value.code, exc.value.key_value) == ("KEY-RIN-FORMAT", raw)


@pytest.mark.parametrize(("raw", "canonical", "agency"), [
    ("urn:spicygov:docket:acf-2026-0595", "ACF-2026-0595", "ACF"),
    ("ACF_FRDOC_0001", "ACF_FRDOC_0001", "ACF"),
    ("Docket No. EPA-HQ-OAR-2021-0317", "EPA-HQ-OAR-2021-0317", "EPA"),
    ("DOC-2010-0001", "DOC-2010-0001", "DOC"),
])
def test_docket_owner_and_product_round_trips(raw: str, canonical: str, agency: str) -> None:
    assert DocketKey is RegulatoryDocketKey
    key = DocketKey.parse(raw)
    assert key.docket_id == key.canonical_id == canonical
    assert key.agency_prefix == agency
    assert key.uri == f"urn:rkaf:us:regsgov:{canonical}"
    assert key.product_uri == f"urn:spicygov:docket:{canonical}"
    assert DocketKey.parse(key.uri) == DocketKey.parse(key.product_uri) == key


def test_docket_rejects_nested_prefix() -> None:
    raw = "urn:spicygov:docket:urn:rkaf:us:regsgov:ACF-2026-0595"
    with pytest.raises(KeyErrorDiagnostic) as exc:
        DocketKey.parse(raw)
    assert (exc.value.code, exc.value.key_value) == ("KEY-DOCKET-FORMAT", raw)


def test_retained_comment_keeps_publisher_null_docket() -> None:
    record = json.loads((FIXTURES / "ODNI-2009-0004-0002.source.json").read_bytes())["data"]
    assert record["id"] == "ODNI-2009-0004-0002" and record["type"] == "comments"
    attributes = record["attributes"]
    assert attributes["docketId"] is None
    assert attributes["commentOnDocumentId"] == "ODNI-2009-0004-0001"
    assert attributes["commentOn"] == "0900006480a18cfe"
    with pytest.raises(KeyErrorDiagnostic, match="KEY-DOCKET-FORMAT"):
        DocketKey.parse(attributes["commentOn"])

    # An explicit docket field licenses the spelling, without assigning a docket to this comment.
    assert attributes["originalDocumentId"] == "ODNI_FRDOC_0001-0004"
    for value in (record["id"], attributes["originalDocumentId"]):
        assert DocketKey.parse(value).canonical_id == normalize_docket_reference(value) == value

    # Document/comment keys validate the modern shape only and never invent a
    # docket: this record's ID is docket-prefixed while its docketId is null.
    from refspec.spicyentities.keys import RegulatoryCommentKey, RegulatoryDocumentKey

    assert RegulatoryCommentKey.parse(record["id"]).canonical_id == "ODNI-2009-0004-0002"
    for key_cls in (RegulatoryCommentKey, RegulatoryDocumentKey):
        assert not hasattr(key_cls, "docket_id")
        with pytest.raises(KeyErrorDiagnostic):
            key_cls.parse(attributes["commentOn"])  # opaque object ID
        with pytest.raises(KeyErrorDiagnostic):
            key_cls.parse(attributes["originalDocumentId"])  # legacy FRDOC spelling


@pytest.fixture(scope="module")
def retained_fr_records() -> dict[tuple[str, str], dict]:
    legacy = EVIDENCE / "investigations-2026-08-23" / "inv-frvol" / "raw" / "fr_1996.json"
    census = EVIDENCE / "fr-collision-census-2026-09-02" / "api" / "seven-numbers.correction_of.json"
    records = {}
    for source, number in ((legacy, "96-32865"), (census, "2010-31094")):
        for row in json.loads(source.read_bytes())["results"]:
            if row["document_number"] == number:
                records[number, row["publication_date"]] = row
    assert set(records) == {("96-32865", "1996-12-27"), ("2010-31094", "2010-01-06"), ("2010-31094", "2010-12-10")}
    return records


def test_retained_legacy_federal_register_record_preserves_day(retained_fr_records: dict) -> None:
    record = retained_fr_records["96-32865", "1996-12-27"]
    assert (record["type"], record["volume"], record["start_page"]) == ("Rule", 61, 68117)
    key = FederalRegisterDocKey.parse(record["document_number"], publication_date=record["publication_date"])
    assert (key.canonical_id, key.publication_date) == ("96-32865", "1996-12-27")
    assert key.uri == "urn:rkaf:us:frdoc-legacy:96-32865:1996-12-27"
    assert key.product_uri == "urn:federalregister:document:96-32865:1996-12-27"
    for uri in (key.uri, key.product_uri):
        assert FederalRegisterDocKey.parse(uri) == key
        assert FederalRegisterDocKey.parse(uri, publication_date=date(1996, 12, 27)) == key
        assert FederalRegisterDocKey.parse(uri, publication_date="19961227") == key
        with pytest.raises(KeyErrorDiagnostic, match="KEY-FRDOC-FORMAT"):
            FederalRegisterDocKey.parse(uri, publication_date="1997-01-01")


@pytest.mark.parametrize(("number", "owner_namespace"), [
    ("2026-16134", "urn:rkaf:us:frdoc:"),
    ("C1-2026-13078", "urn:rkaf:partner:refspec:frdoc:"),
    ("R1-2026-12345", "urn:rkaf:partner:refspec:frdoc:"),
    ("96-32865", "urn:rkaf:partner:refspec:frdoc:"),
    ("X10-11220", "urn:rkaf:us:frdoc-x:"),
])
def test_federal_register_undated_owner_and_product_round_trips(number: str, owner_namespace: str) -> None:
    key = FederalRegisterDocKey.parse(number.lower())
    assert key.canonical_id == number and key.publication_date is None
    assert key.uri == owner_namespace + number
    assert key.product_uri == f"urn:federalregister:document:{number}"
    for uri in (key.uri, key.product_uri, f"urn:spicygov:frdoc:{number}"):
        assert FederalRegisterDocKey.parse(uri) == key


@pytest.mark.parametrize(("raw", "day"), [
    ("granule293", None),
    ("XYZ-2026-12345", None),
    ("urn:rkaf:us:frdoc-legacy:2026-16134:bad-day", None),
    ("urn:rkaf:us:frdoc-legacy:2026-16134:2026-01-01", None),
    ("urn:rkaf:us:frdoc-legacy:96-32865", "1996-12-27"),
    ("urn:rkaf:us:frdoc:96-32865", None),
    ("urn:rkaf:us:frdoc:96-32865", "1996-12-27"),
    ("urn:rkaf:us:frdoc:2010-31094", "2010-12-10"),
    ("urn:rkaf:us:frdoc:2026-16134:2026-01-01", None),
    ("urn:rkaf:us:frdoc-x:2026-16134", None),
    ("urn:rkaf:us:frdoc-x:X10-11220", "2010-12-21"),
    ("urn:rkaf:partner:refspec:frdoc:2026-16134", None),
    ("urn:rkaf:partner:refspec:frdoc:96-32865", "1996-12-27"),
    ("urn:federalregister:document:2026-16134:2026-01-01", None),
    ("urn:federalregister:document:2010-31094:2010-12-10", None),
    ("urn:federalregister:document:96-32865:19961227", None),
    ("urn:federalregister:document:96-32865:1996-12-27:extra", None),
    ("urn:federalregister:document:urn:spicygov:frdoc:2026-16134", None),
    ("2026-16134", "2026-02-29"),
    ("2026-16134", datetime(2026, 1, 1, tzinfo=UTC)),
])
def test_federal_register_rejects_conflicting_namespaces_and_invalid_days(raw: str, day: str | date | None) -> None:
    with pytest.raises(KeyErrorDiagnostic) as exc:
        FederalRegisterDocKey.parse(raw, publication_date=day)
    assert (exc.value.code, exc.value.key_value) == ("KEY-FRDOC-FORMAT", raw)


def test_federal_register_prose_requires_a_recognized_form() -> None:
    assert FederalRegisterDocKey.parse_prose("c1-2026-13078").canonical_id == "C1-2026-13078"
    for number in ("granule293", "XYZ-2026-12345", "96-32865"):
        with pytest.raises(KeyErrorDiagnostic, match="KEY-FRDOC-FORMAT"):
            FederalRegisterDocKey.parse_prose(number)


def test_retained_federal_register_collision_preserves_both_publisher_records(retained_fr_records: dict) -> None:
    number = "2010-31094"
    dates = ("2010-01-06", "2010-12-10")
    first, second = (retained_fr_records[number, day] for day in dates)
    assert first["agency_names"] == ["Environmental Protection Agency"]
    assert second["agency_names"] == ["Transportation Department", "Federal Aviation Administration"]
    assert first["title"] != second["title"]
    for day in (None, *dates):
        for prefix in ("", "urn:federalregister:document:", "urn:spicygov:frdoc:"):
            key = FederalRegisterDocKey.parse(prefix + number, publication_date=day)
            assert (key.canonical_id, key.publication_date) == (number, day)
            assert key.is_refused_collision and key.minted_uri is None
            for attribute in ("uri", "product_uri"):
                with pytest.raises(KeyErrorDiagnostic) as exc:
                    getattr(key, attribute)
                assert (exc.value.code, exc.value.key_value) == ("KEY-FRDOC-COLLISION", number)


@pytest.mark.parametrize(
    ("name", "adapter", "diagnostic", "old_pattern", "probes", "divergences"),
    [
        (
            "rin", RinKey, "KEY-RIN-FORMAT", r"^\d{4}-[A-Z0-9]{4}$",
            ("1234-5678", "0970-1D30", "0970-AD3A", "0970-AD3", "Not Assigned", "3064-AE56", "2060-AV52"),
            {"1234-5678", "0970-1D30", "0970-AD3A"},
        ),
        (
            "federal-register-document-number", FederalRegisterDocKey, "KEY-FRDOC-FORMAT", r"^[A-Z0-9]*-?\d{4}-\d{4,6}$",
            ("XYZ-2026-12345", "2026-123456", "2026-123", "R1-2026-12345", "R1-12345", "E5-2394",
             "2026-X", "96-32865", "2010-31094", "granule293"),
            {"XYZ-2026-12345", "2026-123456", "2026-123", "R1-12345", "E5-2394", "96-32865"},
        ),
        (
            "regulations-gov-docket-id", DocketKey, "KEY-DOCKET-FORMAT", r"^[A-Z0-9]+(-[A-Z0-9]+)*-[0-9]{4}-[A-Z0-9_.-]+$",
            ("ACF_FRDOC_0001", "FEMA-1971-DR", "DOT_SOMEDOC_0001", "EPA-HQ-OAR-2021-0317",
             "USCIS-2025-0004", "ODNI-2009-0004-0002", "CP26-20-000"),
            {"ACF_FRDOC_0001", "FEMA-1971-DR"},
        ),
    ],
)
def test_registry_parsers_and_frozen_definition_divergences(
    name, adapter, diagnostic, old_pattern, probes, divergences,
) -> None:
    definition = load_definition(name)
    schema_pattern = definition["logicalTypeOptions"]["pattern"]
    observed_old, observed_schema = set(), set()
    for raw in (*definition["examples"], *probes):
        old_accepts = bool(re.fullmatch(old_pattern, raw))
        if adapter is RinKey:
            expected = normalize_rin(raw)
            old_accepts |= expected is not None
            # The registry normalizes syntax more broadly than the owner namespace can mint.
            if raw == "0970-AD3A":
                assert expected == raw
                expected = None
        elif adapter is DocketKey:
            expected = normalize_docket_reference(raw)
        else:
            accepted_form = fr_document_form(raw) in {"modern", "correction", "republication", "legacy"}
            expected = raw if accepted_form or is_federal_register_document_number(raw, column_licensed=True) else None

        if expected is None:
            with pytest.raises(KeyErrorDiagnostic, match=diagnostic):
                adapter.parse(raw)
        else:
            assert adapter.parse(raw).canonical_id == expected

        accepted = expected is not None
        if old_accepts != accepted:
            observed_old.add(raw)
        if bool(re.fullmatch(schema_pattern, raw)) != accepted:
            observed_schema.add(raw)

    assert observed_old == divergences
    assert observed_schema == divergences
