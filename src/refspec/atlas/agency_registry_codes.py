"""The Agency Registry View 1.6 code tables (REF-083): agency LCNAF links and namespaced fiscal codes.

Two families of rows the 1.6 view carries beside the REF-072 tables, each
rebuilt here from pinned bytes and checked row for row when a view is verified:

* **LCNAF links** -- Federal Register agency to Library of Congress Name
  Authority id, the 79 mechanical pairs of GOV-B's batch 1 the owner approved
  as a category (G1, 2026-12-04). Each link is bound to its own content digest
  and the decision to the digest of the whole mechanical set, so a changed row
  stales the decision; the FR side of every row is re-read from the refreshed
  Federal Register roster and refused on drift. The 21 judged rows are held.
* **Fiscal codes** -- USAspending's ``agency_codes.csv`` (2026-09-17) attached
  to Federal Hierarchy records of the pinned FH roster: the FPDS sub-tier code
  as an identifier, its CGAC and FREC as attributes, never merge keys. A code
  carried by one FH record attaches ``exactSingle``; one carried by a
  department and its same-name sub-tier attaches to the record whose FH level
  the publisher's ``TOPTIER_FLAG`` names (``levelDisambiguated``). Everything
  else is residue with a reason, and the parity is exact: every source row is
  one attached identifier or one residue row. Every value is a namespaced URN
  from a closed list: a bare three-digit code would join EPA's OMB agency 020
  to Treasury's CGAC 020.

Nothing here is matched by name; the only joins are exact publisher codes.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from refspec.atlas.agency_projection import (
    FH_RELEASE_KEY,
    FR_REFRESH_RELEASE_KEY,
    REGULATIONS_GOV_REFRESH_RELEASE_KEY,
    AgencyProjection,
    AgencyRegistryView,
    parent_by_subject,
)
from refspec.atlas.v3_source_data import RegistryRelease
from refspec.input_pin import read_verified_file_pin

_ROOT = Path(__file__).resolve().parents[3]

LCNAF_CANDIDATES_PATH = "plans/agency-registry-lcnaf-batch-1-candidates.json"
LCNAF_DECISIONS_PATH = "plans/agency-registry-lcnaf-batch-1-decisions.json"
_LCNAF_CANDIDATES_SHA256 = "sha256:8500689f55bf67a574f61de92dd5efb287460a2bd5e9a7817905473177262fa1"
_LCNAF_CANDIDATES_BYTES = 55_615
_LCNAF_DECISIONS_SHA256 = "sha256:51fb1786bc45d8b00eee7009f1521bd8448576a61e553d87af65440b85d4aa68"
_LCNAF_DECISIONS_BYTES = 677
LCNAF_EVIDENCE_TIER = "E3"  # G1 D10: Wikidata P244 is E3 corroboration
EXPECTED_LCNAF_LINKS = 79
EXPECTED_LCNAF_HELD = 21

USASPENDING_AGENCY_CODES_PATH = "tests/fixtures/usaspending_agency_codes/agency-codes-2026-09-17.csv"
USASPENDING_AGENCY_CODES_RELEASE = "usaspending-agency-codes-2026-09-17"
USASPENDING_AGENCY_CODES_URL = "https://files.usaspending.gov/reference_data/agency_codes.csv"
_USASPENDING_SHA256 = "sha256:5bcac9b93d519b5b12148843e1d2cdbed0f855ccfe603a831bd3b77bea536e10"
_USASPENDING_BYTES = 296_485
_USASPENDING_HEADER = (
    "CGAC AGENCY CODE", "AGENCY NAME", "AGENCY ABBREVIATION", "FREC", "FREC Entity Description", "FREC ABBREVIATION",
    "SUBTIER CODE", "SUBTIER NAME", "SUBTIER ABBREVIATION", "Admin Org Name", "ADMIN_ORG", "TOPTIER_FLAG", "IS_FREC",
    "FREC CGAC ASSOCIATION", "USER SELECTABLE ON USASPENDING.GOV", "MISSION", "ABOUT AGENCY DATA", "WEBSITE",
    "CONGRESSIONAL JUSTIFICATION", "ICON FILENAME", "COMMENT",
)
EXPECTED_USASPENDING_ROWS = 1_535

#: The closed namespace list: each fiscal scheme, its URN prefix and its kind (REF-083; GB1 definitions).
FISCAL_NAMESPACES: Mapping[str, tuple[str, str]] = {
    "fpds-agency-code": ("urn:ref:fpds-agency-code:", "identifier"),
    "cgac": ("urn:ref:cgac:", "attribute"),
    "frec": ("urn:ref:frec:", "attribute"),
}
FISCAL_RESIDUE_REASONS = frozenset({"noSubtierCode", "noFederalHierarchyRecord", "levelRuleNotOne"})
_FH_LEVEL = {"Department/Ind. Agency": "TRUE", "Sub-Tier": "FALSE"}
FH_ORG_PREFIX = "urn:ref:federal-hierarchy-org:"


def _digest(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()
    return "sha256:" + hashlib.sha256(payload).hexdigest()


def _read(path: str, sha256: str, byte_length: int, root: Path) -> bytes:
    return read_verified_file_pin(root / path, expected_sha256=sha256, expected_byte_length=byte_length, logical_path=path)


def input_pins() -> dict[str, str]:
    """The pinned inputs the code tables are rebuilt from, by logical path; the manifest's release names them."""

    return {
        LCNAF_CANDIDATES_PATH: _LCNAF_CANDIDATES_SHA256,
        LCNAF_DECISIONS_PATH: _LCNAF_DECISIONS_SHA256,
        USASPENDING_AGENCY_CODES_PATH: _USASPENDING_SHA256,
    }


def namespaced(scheme: str, value: str) -> str:
    """The one spelling a fiscal code is stored under; refuses a scheme outside the closed list or an empty value."""

    if scheme not in FISCAL_NAMESPACES or not value or value != value.strip():
        raise ValueError(f"fiscal code {scheme!r}:{value!r} is outside the closed namespace list or empty")
    return FISCAL_NAMESPACES[scheme][0] + value


def lcnaf_link_rows(fr_roster: RegistryRelease, *, root: Path = _ROOT) -> tuple[dict[str, Any], ...]:
    """The owner-approved LCNAF links, each re-read against the refreshed Federal Register roster."""

    if fr_roster.key != FR_REFRESH_RELEASE_KEY:
        raise ValueError("LCNAF links read the refreshed Federal Register roster")
    candidates = json.loads(_read(LCNAF_CANDIDATES_PATH, _LCNAF_CANDIDATES_SHA256, _LCNAF_CANDIDATES_BYTES, root))
    decisions = json.loads(_read(LCNAF_DECISIONS_PATH, _LCNAF_DECISIONS_SHA256, _LCNAF_DECISIONS_BYTES, root))
    links = candidates["links"]
    for link in links:
        content = {key: value for key, value in link.items() if key not in {"content_digest", "fr_document_count"}}
        if _digest(content) != link["content_digest"]:
            raise ValueError(f"{link['link_id']} content differs from its digest")
    mechanical = [link for link in links if link["mechanical"]]
    decision = decisions["category_decision"]
    if (
        decisions["reviewer_iri"] != "urn:ref:reviewer:refspec-owner"
        or decision["answer"] != "accept"
        or decision["category"] != "mechanical"
        or decision["mechanical_digest"] != candidates["mechanical_digest"]
        or _digest([link["content_digest"] for link in mechanical]) != decision["mechanical_digest"]
    ):
        raise ValueError("the LCNAF category decision is not bound to these mechanical links")
    if (len(mechanical), len(links) - len(mechanical)) != (EXPECTED_LCNAF_LINKS, EXPECTED_LCNAF_HELD):
        raise ValueError("LCNAF batch 1 parity differs from the decided 79 links and 21 held")
    resources = {resource.iri: resource for resource in fr_roster.resources}
    parents = parent_by_subject(fr_roster)
    decision_row = {
        "answer": decision["answer"], "channel": decision["channel"], "content_digest": decision["mechanical_digest"],
        "decided_on": decision["decided_on"], "note": decision["note"], "reviewer": decisions["reviewer_iri"],
    }
    rows = []
    for link in mechanical:
        iri = f"urn:ref:federal-register-agency:{link['fr_agency_id']}"
        resource = resources.get(iri)
        parent = parents.get(iri)
        parent_name = None if parent is None else str(resources[parent].native_payload["name"])
        if resource is None or (str(resource.native_payload["name"]), parent_name) != (
            link["fr_publisher_name"], link["fr_parent_publisher_name"]
        ):
            raise ValueError(f"{link['link_id']} FR name or parent drifted from the refreshed roster")
        rows.append({
            "link_id": link["link_id"], "fr_resource": iri, "fr_publisher_name": link["fr_publisher_name"],
            "lcnaf_id": link["lcnaf_id"], "wikidata_item": link["wikidata_item"], "basis": link["basis"],
            "parent_agreement": link["parent_agreement"], "evidence_tier": LCNAF_EVIDENCE_TIER, "decision": decision_row,
        })
    rows.sort(key=lambda row: row["link_id"])
    return tuple(rows)


def _usaspending_rows(root: Path) -> list[dict[str, str]]:
    payload = _read(USASPENDING_AGENCY_CODES_PATH, _USASPENDING_SHA256, _USASPENDING_BYTES, root)
    reader = csv.reader(io.StringIO(payload.decode("utf-8-sig"), newline=""))
    header = tuple(next(reader))
    if header != _USASPENDING_HEADER:
        raise ValueError("USAspending agency_codes.csv header drifted from the reviewed capture")
    rows = [dict(zip(header, row, strict=True)) for row in reader]
    if len(rows) != EXPECTED_USASPENDING_ROWS:
        raise ValueError(f"USAspending agency_codes.csv row count {len(rows)} drifted")
    return rows


_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:[\\/]")
_TILDE_PATH_RE = re.compile(r"(?:^|[\s'\"(\[{,=])~[\\/]")
_LOCAL_UNIX_PATH_RE = re.compile(r"(?i)(?:^|[\s'\"(\[{,=])/(?:users|home|private|tmp)(?:/|$)")


def _parse_positive_row_number(row_text: str, locator: str) -> int:
    if not (row_text and row_text.isascii() and row_text.isdigit() and not row_text.startswith("0")):
        raise ValueError(f"fiscal row_locator has invalid row number: {locator!r}")
    return int(row_text)


def canonical_usaspending_row_locator(index: int) -> str:
    """Return the canonical public USAspending row locator without repo fixture paths."""
    if isinstance(index, bool) or not isinstance(index, int) or index < 1:
        raise ValueError(f"USAspending row index must be a positive integer, got {index!r}")
    return f"{USASPENDING_AGENCY_CODES_URL}#row={index}"


def _validate_public_row_locator(locator: object, *, table_name: str = "fiscal") -> str:
    if not isinstance(locator, str) or not locator or locator != locator.strip():
        raise ValueError(f"{table_name} has empty/non-string or padded row_locator: {locator!r}")
    if any(ch in locator for ch in "\r\n\t\\"):
        raise ValueError(f"{table_name} row_locator contains unsafe character or backslash: {locator!r}")
    lowered = locator.lower()
    if "tests/fixtures" in lowered:
        raise ValueError(f"{table_name} row_locator leaks test fixture path: {locator!r}")
    if (
        "file://" in lowered
        or _WINDOWS_DRIVE_RE.match(locator)
        or _TILDE_PATH_RE.search(locator)
        or _LOCAL_UNIX_PATH_RE.search(locator)
    ):
        raise ValueError(f"{table_name} row_locator leaks non-public path: {locator!r}")
    parsed = urlsplit(locator)
    if parsed.scheme != "https" or not parsed.netloc or parsed.username is not None or parsed.password is not None:
        raise ValueError(f"{table_name} row_locator must be a public https URL: {locator!r}")
    public_row_prefix = f"{USASPENDING_AGENCY_CODES_URL}#row="
    if locator.startswith(public_row_prefix):
        _parse_positive_row_number(locator.removeprefix(public_row_prefix), locator)
    return locator


def sanitize_fiscal_row_locator(locator: str) -> str:
    """Rewrite the legacy fixture-path USAspending locator to its public URL and fail closed on other leaks."""
    if not isinstance(locator, str) or not locator or locator != locator.strip():
        raise ValueError(f"fiscal row_locator must be a non-empty string, got {locator!r}")
    legacy_prefix = f"{USASPENDING_AGENCY_CODES_PATH}#row="
    if locator.startswith(legacy_prefix):
        row_num = _parse_positive_row_number(locator.removeprefix(legacy_prefix), locator)
        candidate = canonical_usaspending_row_locator(row_num)
    else:
        candidate = locator
    return _validate_public_row_locator(candidate, table_name="fiscal")


def assert_no_test_fixture_row_locators(
    rows: Sequence[Mapping[str, Any]], *, table_name: str = "fiscal",
) -> None:
    """Fail closed if any production row_locator references test fixtures, local paths, or non-https schemes."""
    for row in rows:
        _validate_public_row_locator(row.get("row_locator"), table_name=table_name)


def fiscal_code_tables(
    fh_roster: RegistryRelease,
    *,
    root: Path = _ROOT,
    use_public_row_locator: bool = False,
) -> tuple[tuple[dict[str, Any], ...], tuple[dict[str, Any], ...]]:
    """Attach USAspending's codes to pinned FH records by exact code; return (codes, residue) with exact parity.

    ``use_public_row_locator`` defaults to ``False`` solely so historical sealed Agency
    Registry Views (1.6-1.9) keep reproducing their frozen manifest SHA-256 pins;
    DDK catalog export and new releases emit the public URL locator and reject any
    ``tests/fixtures/`` leak.
    """

    if fh_roster.key != FH_RELEASE_KEY:
        raise ValueError("fiscal codes attach to the pinned Federal Hierarchy roster")
    by_code: dict[str, list[Any]] = defaultdict(list)
    for resource in fh_roster.resources:
        code = resource.native_payload.get("agencycode")
        if code:
            by_code[str(code)].append(resource)
    codes: list[dict[str, Any]] = []
    residue: list[dict[str, Any]] = []
    for index, row in enumerate(_usaspending_rows(root), start=1):
        locator = (
            canonical_usaspending_row_locator(index)
            if use_public_row_locator
            else f"{USASPENDING_AGENCY_CODES_PATH}#row={index}"
        )
        common = {"source_release": USASPENDING_AGENCY_CODES_RELEASE, "row_locator": locator}
        code = row["SUBTIER CODE"]
        if not code:
            residue.append({**common, "value": None, "reason": "noSubtierCode"})
            continue
        hits = by_code.get(code, [])
        rule = "exactSingle"
        if len(hits) > 1:
            hits = [hit for hit in hits if _FH_LEVEL.get(str(hit.native_payload.get("fhorgtype"))) == row["TOPTIER_FLAG"]]
            rule = "levelDisambiguated"
        if len(hits) != 1:
            reason = "noFederalHierarchyRecord" if rule == "exactSingle" else "levelRuleNotOne"
            residue.append({**common, "value": namespaced("fpds-agency-code", code), "reason": reason})
            continue
        (holder,) = hits
        attached = {
            "holder": holder.iri, "holder_publisher_name": str(holder.native_payload["fhorgname"]),
            **common, "attach_rule": rule,
        }
        values = [("fpds-agency-code", code)]
        if row["CGAC AGENCY CODE"]:
            values.append(("cgac", row["CGAC AGENCY CODE"]))
        if row["FREC"] and row["FREC CGAC ASSOCIATION"] == "TRUE":
            values.append(("frec", row["FREC"]))
        for scheme, value in values:
            codes.append({**attached, "namespace": scheme, "kind": FISCAL_NAMESPACES[scheme][1], "value": namespaced(scheme, value)})
    identifiers = [row for row in codes if row["kind"] == "identifier"]
    owners: dict[str, set[str]] = defaultdict(set)
    for row in identifiers:
        owners[row["value"]].add(row["holder"])
    if any(len(holders) > 1 for holders in owners.values()):
        raise ValueError("an FPDS agency code would attach to two Federal Hierarchy records")
    if len(identifiers) + len(residue) != EXPECTED_USASPENDING_ROWS:
        raise ValueError("fiscal code parity differs: every source row is one identifier or one residue row")
    check_fiscal_rows(codes, residue)
    if use_public_row_locator:
        assert_no_test_fixture_row_locators(codes, table_name="agency-registry-fiscal-codes")
        assert_no_test_fixture_row_locators(residue, table_name="agency-registry-fiscal-code-residue")
    codes.sort(key=lambda row: (row["holder"], row["namespace"], row["value"], row["row_locator"]))
    return tuple(codes), tuple(residue)


def check_fiscal_rows(codes: Sequence[Mapping[str, Any]], residue: Sequence[Mapping[str, Any]]) -> None:
    """Refuse any row whose value is bare, outside its namespace, or whose kind is not its scheme's."""

    for row in codes:
        prefix, kind = FISCAL_NAMESPACES.get(str(row["namespace"]), ("", ""))
        value = str(row["value"])
        if not prefix or not value.startswith(prefix) or len(value) == len(prefix) or row["kind"] != kind:
            raise ValueError(f"fiscal code row {row['row_locator']} value {value!r} is not namespaced as {row['namespace']!r}")
        if not str(row["holder"]).startswith(FH_ORG_PREFIX):
            raise ValueError(f"fiscal code row {row['row_locator']} holder is not a Federal Hierarchy record")
    for row in residue:
        if row["reason"] not in FISCAL_RESIDUE_REASONS:
            raise ValueError(f"fiscal residue reason {row['reason']!r} is outside the closed vocabulary")
        if row["value"] is not None and not str(row["value"]).startswith(FISCAL_NAMESPACES["fpds-agency-code"][0]):
            raise ValueError(f"fiscal residue row {row['row_locator']} value is not namespaced")


__all__ = [
    "EXPECTED_LCNAF_HELD",
    "EXPECTED_LCNAF_LINKS",
    "EXPECTED_USASPENDING_ROWS",
    "FISCAL_NAMESPACES",
    "FISCAL_RESIDUE_REASONS",
    "LCNAF_CANDIDATES_PATH",
    "LCNAF_DECISIONS_PATH",
    "USASPENDING_AGENCY_CODES_PATH",
    "USASPENDING_AGENCY_CODES_RELEASE",
    "USASPENDING_AGENCY_CODES_URL",
    "assert_no_test_fixture_row_locators",
    "canonical_usaspending_row_locator",
    "check_fiscal_rows",
    "fiscal_code_tables",
    "input_pins",
    "lcnaf_link_rows",
    "namespaced",
    "sanitize_fiscal_row_locator",
]


def component_rows(
    rosters: Sequence[RegistryRelease], projection: AgencyProjection, view: AgencyRegistryView,
) -> list[dict[str, str]]:
    """Derive CISA's FH identity, parent and redesignation from reviewed, mutually consistent sources."""
    sources = {release.key: release.resources for release in rosters}
    cisa, = (row for row in projection.rows if row.source_value == "CISA")
    dhs, = (row for row in projection.rows if row.source_value == "DHS")
    alias, = (a for a in view.aliases or () if a["target"] == cisa.org and a["fr_relation"] == "partOf")
    hold, = (h for h in view.non_emissions if h["item_id"] == "no-fr-bridge:regs:CISA")
    record, = alias["records"]
    fh, = (r.native_payload for r in sources[FH_RELEASE_KEY] if r.iri == cisa.org)
    regs, = (r.native_payload for r in sources[REGULATIONS_GOV_REFRESH_RELEASE_KEY]
             if r.native_payload["id"] == cisa.source_value)
    previous = "National Protection and Programs Directorate"
    if (
        hold["reason"] != "noCounterpartInHeldFRRoster"
        or any(row["object"] == cisa.org for row in view.bridges)
        or any(r.native_payload["name"] in (cisa.pref_label, previous)
               or r.native_payload.get("short_name") in ("CISA", "NPPD") for r in sources[FR_REFRESH_RELEASE_KEY])
        or alias["fr_resource"] != dhs.org or regs["parent"] != dhs.source_value
        or cisa.parent_org != FH_ORG_PREFIX + str(fh["fhdeptindagencyorgid"])
        or fh["status"] != "ACTIVE" or fh["fhorgtype"] != "Sub-Tier"
        or not (regs["name"] == cisa.pref_label == fh["fhorgname"] == alias["target_publisher_name"])
    ):
        raise ValueError("CISA identity or parent changed. Reconcile the Federal Register and FH evidence.")
    history, = fh["fhorgnamehistory"]
    passage = f"The {previous} of the Department shall, on and after November 16, 2018, be known as the"
    # The reviewed passage ends just before the statutory name. Verify that name in the retained original.
    statute = _read("research/evidence/agency-alias-records-2026-11-08/raw/usc-6-652.htm",
                    record["sha256"], 63_429, _ROOT)
    if (
        history["fhorgname"] != cisa.pref_label or history["effectivedate"] != "2018-11-16 00:00"
        or record["citation"] != "6 U.S.C. 652" or record["passage"] != passage
        or f"{passage} &quot;{cisa.pref_label}&quot;.".encode() not in statute
    ):
        raise ValueError("CISA redesignation disagrees with 6 U.S.C. 652(a)")
    return [{
        "resource_iri": cisa.org, "name": cisa.pref_label, "regulations_gov_code": cisa.source_value,
        "parent": dhs.org, "former_name": previous, "renamed_on": history["effectivedate"][:10],
        "alias_id": alias["alias_id"], "source_url": record["url"], "source_sha256": record["sha256"],
    }]
