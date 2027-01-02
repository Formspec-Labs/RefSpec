"""Read and fail-closed validate the canonical Agency Rulemaking Posture registry (ss-7ntd)."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from datetime import date
from hashlib import sha256
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

SCHEMA_VERSION = "agency-rulemaking-posture.v1"
DEFAULT_DATA_PATH = (
    Path(__file__).resolve().parents[1] / "resources" / "rulemaking_posture" / "agency_rulemaking_posture.v1.json"
)

REGISTRY_TABLES = frozenset({"agency-registry-organizations", "agency-registry-components"})
BRANCHES = frozenset({"executive", "independent_regulatory", "independent_establishment", "judicial", "legislative"})
COLLECTOR_TYPES = frozenset(
    {
        "fdms_regulations_gov",
        "off_fdms_agency_portal",
        "email_only",
        "judicial_branch_portal",
        "statutory_guidance_only",
        "mixed_fdms_and_off_fdms",
    }
)
INDEXED_STATUSES = frozenset(
    {
        "indexed_fdms",
        "partial_withheld",
        "not_indexed_yet",
        "exempt_non_fdms",
        "guidance_only_off_fdms",
    }
)
OIRA_POSTURES = frozenset(
    {
        "covered",
        "eo12866_3b_exempt_eo14215_expanded",
        "exempt_fed_monetary_policy",
        "exempt_statutory",
        "exempt_judicial_branch",
        "exempt_foreign_military_affairs",
        "exempt_moa_2023",
        "treasury_omb_moa_conditional",
        "exempt_legislative_branch",
        "partial_sub_office_exempt",
    }
)
SUBMIT_TARGET_KINDS = frozenset(
    {
        "regulations_gov",
        "reginfo_omb_30day",
        "agency_portal",
        "email_only_per_notice",
    }
)

# Official federal HTTPS hostnames allowed outside .gov/.mil (USPS Postal Explorer).
ALLOWED_NON_GOV_HOSTS = frozenset({"pe.usps.com"})

_POSTURE_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_FR_IRI_RE = re.compile(r"^urn:ref:federal-register-agency:[0-9]+$")
_FH_IRI_RE = re.compile(r"^urn:ref:federal-hierarchy-org:[0-9]+$")
_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.(?:gov|mil)$")
_RIN_PREFIX_RE = re.compile(r"^[0-9]{4}-$")
_SECRET_QUERY_RE = re.compile(r"(?i)(?:^|&)(?:api[_-]?key|token|signature|access[_-]?token)=")
_HOME_PATH_RE = re.compile(r"(?:/Users/|/home/|(?<![A-Za-z0-9])~/)")

REQUIRED_FIELDS = frozenset(
    {
        "posture_id",
        "agency_registry_table",
        "agency_resource_iri",
        "agency_slug",
        "parent_resource_iri",
        "agency_code",
        "regulations_gov_code",
        "org_name",
        "sub_office_name",
        "current_successor_iris",
        "search_aliases",
        "branch",
        "cabinet_domain",
        "collector_type",
        "indexed_status",
        "fdms_participant",
        "oira_exempt",
        "oira_posture",
        "cra_exempt",
        "submit_target_kind",
        "exemption_basis",
        "portal_url",
        "comment_email",
        "rin_prefixes",
        "docket_id_hints",
        "state_delegation_flag",
        "state_delegation_note",
        "morning_pi_parent_tag_only",
        "has_airworthiness_noise_toggle",
        "routine_noise_note",
        "sub_regulatory_portals",
        "scope_note",
        "source_urls",
        "verified_as_of",
    }
)


class RulemakingPostureError(ValueError):
    """Raised when the Agency Rulemaking Posture registry fails validation."""


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise RulemakingPostureError(f"Duplicate JSON key: {key!r}")
        result[key] = value
    return result


def _validate_https_gov_url(url: object, label: str) -> str:
    if not isinstance(url, str) or not url.strip():
        raise RulemakingPostureError(f"{label}: URL must be a non-empty string, got {url!r}")
    if _HOME_PATH_RE.search(url):
        raise RulemakingPostureError(f"{label}: URL leaks local home path: {url!r}")
    parsed = urlsplit(url)
    if parsed.scheme != "https":
        raise RulemakingPostureError(f"{label}: URL must use https://, got {url!r}")
    if "@" in parsed.netloc or not parsed.hostname:
        raise RulemakingPostureError(f"{label}: URL must not include credentials and must have a host: {url!r}")
    host = parsed.hostname.lower().rstrip(".")
    if not (host.endswith((".gov", ".mil")) or host in ALLOWED_NON_GOV_HOSTS):
        raise RulemakingPostureError(f"{label}: URL host must be .gov, .mil, or allowlisted federal host: {url!r}")
    if parsed.query and _SECRET_QUERY_RE.search(parsed.query):
        raise RulemakingPostureError(f"{label}: URL must not carry credential query parameters: {url!r}")
    return url


def _require_str(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise RulemakingPostureError(f"{label}: expected non-empty string, got {value!r}")
    if _HOME_PATH_RE.search(value):
        raise RulemakingPostureError(f"{label}: value leaks local home path: {value!r}")
    return value


def _optional_str(value: object, label: str) -> str | None:
    if value is None:
        return None
    return _require_str(value, label)


def _require_bool(value: object, label: str) -> bool:
    if not isinstance(value, bool):
        raise RulemakingPostureError(f"{label}: expected bool, got {value!r}")
    return value


def _require_str_list(value: object, label: str, *, allow_empty: bool = True) -> list[str]:
    if not isinstance(value, list):
        raise RulemakingPostureError(f"{label}: expected list, got {type(value).__name__}")
    if not allow_empty and not value:
        raise RulemakingPostureError(f"{label}: list must not be empty")
    items = [_require_str(item, f"{label}[{i}]") for i, item in enumerate(value)]
    if len(set(items)) != len(items):
        raise RulemakingPostureError(f"{label}: contains duplicate entries")
    return items


def _require_enum(value: object, allowed: frozenset[str], label: str) -> str:
    text = _require_str(value, label)
    if text not in allowed:
        raise RulemakingPostureError(f"{label}: {text!r} not in {sorted(allowed)}")
    return text


def validate_posture_row(raw: Mapping[str, Any], source_sha256: str) -> dict[str, Any]:
    """Validate one posture record against structural, URL, and cross-field rules."""
    if not isinstance(raw, Mapping):
        raise RulemakingPostureError(f"Row must be an object, got {type(raw).__name__}")
    missing = REQUIRED_FIELDS - raw.keys()
    extra = raw.keys() - REQUIRED_FIELDS
    if missing or extra:
        raise RulemakingPostureError(
            f"Row {raw.get('posture_id')!r} field mismatch: missing={sorted(missing)}, extra={sorted(extra)}"
        )

    posture_id = _require_str(raw["posture_id"], "posture_id")
    if not _POSTURE_ID_RE.fullmatch(posture_id):
        raise RulemakingPostureError(f"Invalid posture_id: {posture_id!r}")
    ctx = f"posture[{posture_id}]"

    table = _require_enum(raw["agency_registry_table"], REGISTRY_TABLES, f"{ctx}.agency_registry_table")
    iri = _require_str(raw["agency_resource_iri"], f"{ctx}.agency_resource_iri")
    slug = _optional_str(raw["agency_slug"], f"{ctx}.agency_slug")
    if table == "agency-registry-organizations":
        if not _FR_IRI_RE.fullmatch(iri):
            raise RulemakingPostureError(f"{ctx}.agency_resource_iri must be an FR agency IRI, got {iri!r}")
        if slug is None or not _SLUG_RE.fullmatch(slug):
            raise RulemakingPostureError(f"{ctx}.agency_slug must be a valid slug for FR org rows, got {slug!r}")
    else:
        if not _FH_IRI_RE.fullmatch(iri):
            raise RulemakingPostureError(f"{ctx}.agency_resource_iri must be an FH org IRI, got {iri!r}")
        if slug is not None:
            raise RulemakingPostureError(f"{ctx}.agency_slug must be null for component rows, got {slug!r}")

    parent_iri = _optional_str(raw["parent_resource_iri"], f"{ctx}.parent_resource_iri")
    if parent_iri is not None and not _FR_IRI_RE.fullmatch(parent_iri):
        raise RulemakingPostureError(f"{ctx}.parent_resource_iri must be an FR agency IRI, got {parent_iri!r}")

    agency_code = _require_str(raw["agency_code"], f"{ctx}.agency_code")
    regs_code = _optional_str(raw["regulations_gov_code"], f"{ctx}.regulations_gov_code")
    org_name = _require_str(raw["org_name"], f"{ctx}.org_name")
    sub_office = _optional_str(raw["sub_office_name"], f"{ctx}.sub_office_name")
    successors = _require_str_list(raw["current_successor_iris"], f"{ctx}.current_successor_iris")
    for succ in successors:
        if not _FR_IRI_RE.fullmatch(succ):
            raise RulemakingPostureError(f"{ctx}.current_successor_iris invalid FR IRI: {succ!r}")
    aliases = _require_str_list(raw["search_aliases"], f"{ctx}.search_aliases")

    branch = _require_enum(raw["branch"], BRANCHES, f"{ctx}.branch")
    cabinet_domain = _require_str(raw["cabinet_domain"], f"{ctx}.cabinet_domain")
    collector_type = _require_enum(raw["collector_type"], COLLECTOR_TYPES, f"{ctx}.collector_type")
    indexed_status = _require_enum(raw["indexed_status"], INDEXED_STATUSES, f"{ctx}.indexed_status")
    fdms_participant = _require_bool(raw["fdms_participant"], f"{ctx}.fdms_participant")
    oira_exempt = _require_bool(raw["oira_exempt"], f"{ctx}.oira_exempt")
    oira_posture = _require_enum(raw["oira_posture"], OIRA_POSTURES, f"{ctx}.oira_posture")
    cra_exempt = _require_bool(raw["cra_exempt"], f"{ctx}.cra_exempt")
    submit_target_kind = _require_enum(raw["submit_target_kind"], SUBMIT_TARGET_KINDS, f"{ctx}.submit_target_kind")
    exemption_basis = _optional_str(raw["exemption_basis"], f"{ctx}.exemption_basis")

    portal_url = raw["portal_url"]
    if portal_url is not None:
        portal_url = _validate_https_gov_url(portal_url, f"{ctx}.portal_url")

    comment_email = _optional_str(raw["comment_email"], f"{ctx}.comment_email")
    if comment_email is not None and not _EMAIL_RE.fullmatch(comment_email):
        raise RulemakingPostureError(f"{ctx}.comment_email must be a .gov/.mil address, got {comment_email!r}")

    rin_prefixes = _require_str_list(raw["rin_prefixes"], f"{ctx}.rin_prefixes")
    for prefix in rin_prefixes:
        if not _RIN_PREFIX_RE.fullmatch(prefix):
            raise RulemakingPostureError(f"{ctx}.rin_prefixes must match ####-, got {prefix!r}")
    docket_hints = _require_str_list(raw["docket_id_hints"], f"{ctx}.docket_id_hints")

    state_flag = _optional_str(raw["state_delegation_flag"], f"{ctx}.state_delegation_flag")
    state_note = _optional_str(raw["state_delegation_note"], f"{ctx}.state_delegation_note")
    if (state_flag is None) != (state_note is None):
        raise RulemakingPostureError(f"{ctx}: state_delegation_flag and state_delegation_note must be set together")

    morning_pi_parent = _require_bool(raw["morning_pi_parent_tag_only"], f"{ctx}.morning_pi_parent_tag_only")
    ad_noise = _require_bool(raw["has_airworthiness_noise_toggle"], f"{ctx}.has_airworthiness_noise_toggle")
    routine_note = _optional_str(raw["routine_noise_note"], f"{ctx}.routine_noise_note")
    if ad_noise and routine_note is None:
        raise RulemakingPostureError(f"{ctx}: has_airworthiness_noise_toggle requires routine_noise_note")

    raw_portals = raw["sub_regulatory_portals"]
    if not isinstance(raw_portals, list):
        raise RulemakingPostureError(f"{ctx}.sub_regulatory_portals must be a list")
    portals: list[dict[str, str]] = []
    seen_portal_urls: set[str] = set()
    for i, entry in enumerate(raw_portals):
        plabel = f"{ctx}.sub_regulatory_portals[{i}]"
        if not isinstance(entry, Mapping) or set(entry.keys()) != {"label", "url", "doc_types", "note"}:
            raise RulemakingPostureError(f"{plabel}: must have exact keys label, url, doc_types, note")
        purl = _validate_https_gov_url(entry["url"], f"{plabel}.url")
        if purl in seen_portal_urls:
            raise RulemakingPostureError(f"{plabel}: duplicate portal URL {purl!r}")
        seen_portal_urls.add(purl)
        portals.append(
            {
                "label": _require_str(entry["label"], f"{plabel}.label"),
                "url": purl,
                "doc_types": _require_str(entry["doc_types"], f"{plabel}.doc_types"),
                "note": _require_str(entry["note"], f"{plabel}.note"),
            }
        )

    scope_note = _require_str(raw["scope_note"], f"{ctx}.scope_note")
    raw_sources = _require_str_list(raw["source_urls"], f"{ctx}.source_urls", allow_empty=False)
    source_urls = [_validate_https_gov_url(u, f"{ctx}.source_urls[{i}]") for i, u in enumerate(raw_sources)]

    verified_as_of = _require_str(raw["verified_as_of"], f"{ctx}.verified_as_of")
    try:
        date.fromisoformat(verified_as_of)
    except ValueError as exc:
        raise RulemakingPostureError(f"{ctx}.verified_as_of is not ISO YYYY-MM-DD: {verified_as_of!r}") from exc

    # Cross-field consistency invariants (fail closed on contradictions).
    if oira_exempt and not exemption_basis:
        raise RulemakingPostureError(f"{ctx}: oira_exempt=True requires exemption_basis")
    if oira_exempt and oira_posture == "covered":
        raise RulemakingPostureError(f"{ctx}: oira_exempt=True cannot have oira_posture='covered'")
    if not oira_exempt and oira_posture not in {
        "covered",
        "partial_sub_office_exempt",
        "treasury_omb_moa_conditional",
    }:
        raise RulemakingPostureError(f"{ctx}: oira_exempt=False conflicts with oira_posture={oira_posture!r}")
    if cra_exempt and not exemption_basis:
        raise RulemakingPostureError(f"{ctx}: cra_exempt=True requires exemption_basis")
    if submit_target_kind == "email_only_per_notice":
        if comment_email is None:
            raise RulemakingPostureError(f"{ctx}: email_only_per_notice requires comment_email")
        if fdms_participant:
            raise RulemakingPostureError(f"{ctx}: email_only_per_notice cannot set fdms_participant=True")
    if submit_target_kind == "regulations_gov" and not fdms_participant:
        raise RulemakingPostureError(f"{ctx}: regulations_gov submit target requires fdms_participant=True")
    if submit_target_kind == "agency_portal" and portal_url is None:
        raise RulemakingPostureError(f"{ctx}: agency_portal submit target requires portal_url")
    if fdms_participant and collector_type in {"off_fdms_agency_portal", "email_only", "judicial_branch_portal"}:
        raise RulemakingPostureError(f"{ctx}: fdms_participant=True conflicts with collector_type={collector_type!r}")
    if not fdms_participant and collector_type in {"fdms_regulations_gov", "mixed_fdms_and_off_fdms"}:
        raise RulemakingPostureError(f"{ctx}: fdms_participant=False conflicts with collector_type={collector_type!r}")
    if branch == "judicial" and not (oira_exempt and cra_exempt and not fdms_participant):
        raise RulemakingPostureError(f"{ctx}: judicial branch posture must be FDMS/OIRA/CRA exempt")

    return {
        "posture_id": posture_id,
        "agency_registry_table": table,
        "agency_resource_iri": iri,
        "agency_slug": slug,
        "parent_resource_iri": parent_iri,
        "agency_code": agency_code,
        "regulations_gov_code": regs_code,
        "org_name": org_name,
        "sub_office_name": sub_office,
        "current_successor_iris": successors,
        "search_aliases": aliases,
        "branch": branch,
        "cabinet_domain": cabinet_domain,
        "collector_type": collector_type,
        "indexed_status": indexed_status,
        "fdms_participant": fdms_participant,
        "oira_exempt": oira_exempt,
        "oira_posture": oira_posture,
        "cra_exempt": cra_exempt,
        "submit_target_kind": submit_target_kind,
        "exemption_basis": exemption_basis,
        "portal_url": portal_url,
        "comment_email": comment_email,
        "rin_prefixes": rin_prefixes,
        "docket_id_hints": docket_hints,
        "state_delegation_flag": state_flag,
        "state_delegation_note": state_note,
        "morning_pi_parent_tag_only": morning_pi_parent,
        "has_airworthiness_noise_toggle": ad_noise,
        "routine_noise_note": routine_note,
        "sub_regulatory_portals": portals,
        "scope_note": scope_note,
        "source_urls": source_urls,
        "verified_as_of": verified_as_of,
        "source_sha256": source_sha256,
    }


def validate_against_agency_registry(
    rows: Sequence[Mapping[str, Any]],
    organizations: Sequence[Mapping[str, Any]],
    components: Sequence[Mapping[str, Any]],
) -> None:
    """Verify 100% FK and attribute parity against agency-registry-organizations and components."""
    orgs_by_iri = {str(r["resource_iri"]): r for r in organizations}
    comps_by_iri = {str(r["resource_iri"]): r for r in components}
    for row in rows:
        pid = row["posture_id"]
        table = row["agency_registry_table"]
        iri = row["agency_resource_iri"]
        if table == "agency-registry-organizations":
            org = orgs_by_iri.get(iri)
            if org is None:
                raise RulemakingPostureError(f"posture[{pid}]: {iri!r} missing from agency-registry-organizations")
            if row["agency_slug"] != org["slug"]:
                raise RulemakingPostureError(
                    f"posture[{pid}]: slug {row['agency_slug']!r} != registry {org['slug']!r}"
                )
            if row["parent_resource_iri"] != org.get("parent"):
                raise RulemakingPostureError(
                    f"posture[{pid}]: parent {row['parent_resource_iri']!r} != registry {org.get('parent')!r}"
                )
            if row["org_name"] != org["name"]:
                raise RulemakingPostureError(
                    f"posture[{pid}]: org_name {row['org_name']!r} != registry {org['name']!r}"
                )
            reg_codes = list(org.get("regulations_gov_codes") or ())
            if row["regulations_gov_code"] is not None and row["regulations_gov_code"] not in reg_codes:
                raise RulemakingPostureError(
                    f"posture[{pid}]: regulations_gov_code {row['regulations_gov_code']!r} not in {reg_codes!r}"
                )
            if row["regulations_gov_code"] is None and reg_codes:
                raise RulemakingPostureError(
                    f"posture[{pid}]: missing regulations_gov_code; registry lists {reg_codes!r}"
                )
            expected_succ = sorted(str(s) for s in (org.get("current_successors") or ()))
            actual_succ = sorted(row["current_successor_iris"])
            if actual_succ != expected_succ:
                raise RulemakingPostureError(
                    f"posture[{pid}]: current_successor_iris {actual_succ!r} != registry {expected_succ!r}"
                )
            for succ in actual_succ:
                if succ not in orgs_by_iri:
                    raise RulemakingPostureError(
                        f"posture[{pid}]: successor {succ!r} missing from agency-registry-organizations"
                    )
        else:
            comp = comps_by_iri.get(iri)
            if comp is None:
                raise RulemakingPostureError(f"posture[{pid}]: {iri!r} missing from agency-registry-components")
            if row["parent_resource_iri"] != comp.get("parent"):
                raise RulemakingPostureError(
                    f"posture[{pid}]: component parent {row['parent_resource_iri']!r} != {comp.get('parent')!r}"
                )
            if row["parent_resource_iri"] not in orgs_by_iri:
                raise RulemakingPostureError(
                    f"posture[{pid}]: component parent {row['parent_resource_iri']!r} missing from orgs"
                )
            if row["org_name"] != comp["name"]:
                raise RulemakingPostureError(
                    f"posture[{pid}]: component org_name {row['org_name']!r} != {comp['name']!r}"
                )
            if row["regulations_gov_code"] != comp.get("regulations_gov_code"):
                raise RulemakingPostureError(
                    f"posture[{pid}]: component regulations_gov_code {row['regulations_gov_code']!r} "
                    f"!= {comp.get('regulations_gov_code')!r}"
                )
            if row["current_successor_iris"]:
                raise RulemakingPostureError(f"posture[{pid}]: component rows cannot declare current_successor_iris")


def read_rulemaking_posture(
    path: Path | None = None,
    *,
    organizations: Sequence[Mapping[str, Any]] | None = None,
    components: Sequence[Mapping[str, Any]] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Load, validate, and return ``(metadata, rows)`` from the posture JSON registry."""
    source_path = Path(path) if path is not None else DEFAULT_DATA_PATH
    raw_bytes = source_path.read_bytes()
    if _HOME_PATH_RE.search(raw_bytes.decode("utf-8")):
        raise RulemakingPostureError(f"{source_path}: contains local home path leak")
    source_sha256 = sha256(raw_bytes).hexdigest()
    doc = json.loads(raw_bytes.decode("utf-8"), object_pairs_hook=_reject_duplicate_keys)
    if not isinstance(doc, dict) or doc.get("schemaVersion") != SCHEMA_VERSION:
        raise RulemakingPostureError(f"{source_path}: expected schemaVersion {SCHEMA_VERSION!r}")
    if "oiraMeetingsThrough" not in doc or not isinstance(doc["oiraMeetingsThrough"], str):
        raise RulemakingPostureError(f"{source_path}: missing oiraMeetingsThrough")
    date.fromisoformat(doc["oiraMeetingsThrough"])
    entries = doc.get("entries")
    if not isinstance(entries, list) or not entries:
        raise RulemakingPostureError(f"{source_path}: entries must be a non-empty list")

    rows: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for entry in entries:
        row = validate_posture_row(entry, source_sha256)
        pid = row["posture_id"]
        if pid in seen_ids:
            raise RulemakingPostureError(f"Duplicate posture_id: {pid!r}")
        seen_ids.add(pid)
        rows.append(row)

    rows.sort(key=lambda r: r["posture_id"])

    # Enforce unambiguous lookup precedence for shared agency IRIs / Regulations.gov codes.
    seen_agency_codes: dict[str, str] = {}
    default_by_iri: dict[tuple[str, str], str] = {}
    default_by_regs_code: dict[str, str] = {}
    for row in rows:
        pid = row["posture_id"]
        code = row["agency_code"]
        if code in seen_agency_codes:
            raise RulemakingPostureError(
                f"Duplicate agency_code {code!r} across posture rows {seen_agency_codes[code]!r} and {pid!r}"
            )
        seen_agency_codes[code] = pid
        if row["sub_office_name"] is None:
            iri_key = (row["agency_registry_table"], row["agency_resource_iri"])
            if iri_key in default_by_iri:
                raise RulemakingPostureError(
                    f"Duplicate org-default row (sub_office_name is None) for {iri_key!r}: "
                    f"{default_by_iri[iri_key]!r} and {pid!r}"
                )
            default_by_iri[iri_key] = pid
            regs_code = row["regulations_gov_code"]
            if regs_code is not None:
                if regs_code in default_by_regs_code:
                    raise RulemakingPostureError(
                        f"Duplicate org-default row for regulations_gov_code {regs_code!r}: "
                        f"{default_by_regs_code[regs_code]!r} and {pid!r}"
                    )
                default_by_regs_code[regs_code] = pid

    for row in rows:
        if row["sub_office_name"] is not None:
            iri_key = (row["agency_registry_table"], row["agency_resource_iri"])
            if iri_key not in default_by_iri:
                raise RulemakingPostureError(
                    f"posture[{row['posture_id']}]: sub-office row requires an org-default row "
                    f"(sub_office_name is None) for {iri_key!r}"
                )

    if (organizations is None) != (components is None):
        raise RulemakingPostureError("Provide both organizations and components together for FK validation")
    if organizations is not None and components is not None:
        validate_against_agency_registry(rows, organizations, components)

    metadata = {
        "schemaVersion": doc["schemaVersion"],
        "oiraMeetingsThrough": doc["oiraMeetingsThrough"],
        "agencyRegistryViewSha256": doc.get("agencyRegistryViewSha256"),
        "source_sha256": source_sha256,
    }
    return metadata, rows
