"""Validate SAM.gov and OPM identities and limit which Treasury accounts follow a SAM match."""

from __future__ import annotations

import csv
import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterable, Mapping
from pathlib import Path

__all__ = [
    "BASIS_SOURCES",
    "CROSSWALK_DIR",
    "CROSSWALK_FILES",
    "OPM_AGENCY_MATCHES",
    "REQUIRED_COLUMNS",
    "REVIEWED",
    "SAM_ORG_MATCHES",
    "UNMATCHED_AUDIT",
    "account_matches",
    "account_symbol",
    "audit_crosswalk_rows",
    "opm_parent",
    "read_agency_crosswalks",
    "read_crosswalk",
]

ROOT = Path(__file__).resolve().parents[3]
CROSSWALK_DIR = ROOT / "research/evidence/agency-crosswalks-2026-12-28"
SAM_ORG_MATCHES = CROSSWALK_DIR / "sam-org-matches.tsv"
OPM_AGENCY_MATCHES = CROSSWALK_DIR / "opm-agency-matches.tsv"
UNMATCHED_AUDIT = CROSSWALK_DIR / "unmatched-audit.tsv"
CROSSWALK_FILES: tuple[Path, ...] = (SAM_ORG_MATCHES, OPM_AGENCY_MATCHES)
REVIEWED = "2026-12-28"

REQUIRED_COLUMNS: tuple[str, ...] = (
    "source_key",
    "source_name",
    "agency_key",
    "agency_name",
    "basis",
    "evidence_note",
)

BASIS_SOURCES: Mapping[str, tuple[str, str, str]] = {
    "unique_fiscal_code_and_name": (
        "rule",
        "A unique USAspending contracts code (FPDS) and the official agency name agree.",
        REVIEWED,
    ),
    "unique_fiscal_code_and_verified_alias": (
        "review",
        "RefSpec (fiscal code + verified registry alias)",
        REVIEWED,
    ),
    "unique_fiscal_code_and_parent_context": (
        "review",
        "RefSpec (fiscal code + parent agency)",
        REVIEWED,
    ),
    "unique_fiscal_code_and_reviewed_variant": (
        "review",
        "RefSpec (fiscal code + reviewed name variant)",
        REVIEWED,
    ),
    "exact_official_name": (
        "rule",
        "Exact or normalized official agency name match.",
        REVIEWED,
    ),
    "verified_alias": (
        "review",
        "RefSpec (verified registry alias)",
        REVIEWED,
    ),
    "verified_alias_with_parent": (
        "review",
        "RefSpec (verified registry alias + parent agency)",
        REVIEWED,
    ),
    "parent_disambiguated_name": (
        "review",
        "RefSpec (parent-disambiguated name)",
        REVIEWED,
    ),
    "reviewed_publisher_variant": (
        "review",
        "RefSpec (reviewed name variant)",
        REVIEWED,
    ),
}


def read_crosswalk(path: Path) -> list[dict[str, str]]:
    """Read a crosswalk TSV, requiring the exact canonical header and non-empty fields."""
    with path.open(encoding="utf8", newline="") as file:
        reader = csv.DictReader(file, delimiter="\t")
        if tuple(reader.fieldnames or ()) != REQUIRED_COLUMNS:
            raise SystemExit(f"{path} header {tuple(reader.fieldnames or ())} does not match {REQUIRED_COLUMNS}")
        rows = list(reader)
    for idx, row in enumerate(rows, start=2):
        if None in row:
            raise SystemExit(f"{path}:{idx} has surplus columns")
        for col in REQUIRED_COLUMNS:
            val = row.get(col)
            if val is None or not val.strip():
                raise SystemExit(f"{path}:{idx} has empty required field {col!r}")
            if "\n" in val or "\r" in val:
                raise SystemExit(f"{path}:{idx} has embedded newline in {col!r} (possible unclosed quote)")
    return rows


# These OPM department codes and their 00 forms have identical publisher labels.
OPM_TWINS = {
    "agency/energy-department": {"opm-agency/DN", "opm-agency/DN00"},
    "agency/armed-forces-retirement-home": {"opm-agency/RH", "opm-agency/RH00"},
    "agency/state-department": {"opm-agency/ST", "opm-agency/ST00"},
}

# The Navy commission filing has no reviewed identifier tying it to FR 623
# or any other agency. This is a review hold, separate from registry aliases.
HELD_SOURCES = {"opm-agency/LL11"}


# Reviewed FAST Book groups shared by independent SAM roots, including roots
# without an agency bridge. Never pick a winner by filing order or bridge count.
SHARED_CGAC = {
    "011": ("100041854", "executive-office-of-the-president"),
    "016": ("100012049", "labor-department"),
    "018": ("300000018", "postal-service"),
    "019": ("100012062", "state-department"),
    "020": ("100013311", "treasury-department"),
    "033": ("100076256", "smithsonian-institution"),
    "049": ("100011765", "national-science-foundation"),
    "362": ("500049350", "appraisal-subcommittee-of-the-federal-financial-institutions-examination-council"),
    "511": ("300000084", "court-services-and-offender-supervision-agency-for-the-district-of-columbia"),
}
# The title names a different organization or leaves the department uncertain.
# Keep the exact symbol, including its duration and subaccount, as published.
HELD_TAS = {
    "012X2002.003", "012X5410", "012X5411", "012X6320",  # HUD, Justice, Treasury, high-risk pool
    "013 4421", "013X8609", "013X5521",  # FirstNet and International Trade Commission
    "014X0118", "014X5141",  # National Indian Gaming Commission
    "015 0100", "015X0104", "015X6078",  # Foreign Claims Settlement Commission
    "015 1061", "015X6866", "015X8591",  # Parole Commission, Court Services, Ounce of Prevention Council
    "016 4204", "016X4204", "016X6110",  # Pension Benefit Guaranty Corporation
    "016X5155",  # Panama Canal Commission
    "018 0200",  # Postal Regulatory Commission
    "019 1069", "019X1069", "019X1078",  # International Boundary and Water Commission
    "019 1082", "019X1082", "019 1087",  # American sections and international fisheries commissions
    "020 0151", "020X0151", "020 0501", "020X0501",  # public broadcasting and legal services
    "020X0165", "020X1701",  # Committee on Foreign Investment and D.C. National Guard
    "024X0813", "024X5391",  # Postal Service benefits under OPM
    "028X6724",  # Health and Human Services under Social Security
    "033 0200", "033X0200", "033X0201",  # National Gallery of Art
    "033X0301", "033 0302", "033X0302", "033 0303", "033X0303", "033 0400",  # Kennedy and Wilson centers
    "036X0165", "036 0169", "036X0169",  # joint Defense and Veterans Affairs funds
    "050X4068",  # Securities Investor Protection Corporation
    "069X0301",  # Surface Transportation Board
    "070X6157.006",  # Treasury under Homeland Security
    "089 0212", "089X0212", "089X6430", "089X6432",  # Federal Energy Regulatory Commission
    "097 0104",  # Court of Appeals for the Armed Forces
}  # fmt: skip


def account_symbol(account):
    return account["code"] or account["local"].replace("_", " ")


def account_matches(sam, agency, account, *, shared):
    """Limit a top-level match to its reviewed Treasury grouping, never a claim of administration."""
    symbol = account_symbol(account)
    cgac = symbol[:3]
    if symbol in HELD_TAS or cgac in {"000", "009", "010", "048"}:
        return False
    if cgac not in SHARED_CGAC:
        return not shared
    if (sam["local"], agency["local"]) != SHARED_CGAC[cgac]:
        return False
    if cgac == "011":
        # The agency column also covers Peace Corps, USTDA and foreign assistance.
        return account["label"].endswith((", Executive Office of the President", ", Executive Office of President"))
    if cgac == "511":
        return symbol == "511 1734"
    if cgac == "362":
        return symbol == "362X5026"
    return True


def opm_parent(records, code):
    """Use the same department for validation and for the later parent edge."""
    if len(code) != 4 or code.endswith("00"):
        return None
    prefix = f"opm-agency/{code[:2]}"
    return records.keys.get(prefix + "00", records.keys.get(prefix))


def name_key(text: str) -> str:
    """Keep parity with refspec.atlas.agency_projection.name_key without importing pymarc."""
    folded = unicodedata.normalize("NFKC", text).casefold().replace("&", " and ")
    folded = " ".join(re.sub(r"[^a-z0-9]+", " ", re.sub(r"\([^)]*\)", " ", folded)).split())
    return " ".join(re.sub(r"\b(the|u s|us|united states|of america)\b", " ", folded).split())


def _alias_keys(label):
    """Keep the publisher's word order and also try 'System, Board' / 'New York, Bank of'."""
    name = label.partition("NOTE:")[0].replace("¿", ",")
    yield name_key(name)
    head, comma, tail = name.partition(",")
    if comma:
        tail_clean = tail.strip()
        tail_lower = tail_clean.lower()
        if tail_lower.endswith((" of", " of the")):
            yield name_key(f"{tail_clean} {head}")
        else:
            yield name_key(f"{tail_clean} of {head}")


def audit_crosswalk_rows(
    rows: Iterable[Mapping[str, str]],
    *,
    source_list: str,
    blocked_pairs: Iterable[tuple[str, str]] = (),
    blocked_alias_names: Iterable[tuple[str, str]] = (),
    blocked_agencies: Iterable[str] = (),
    blocked_sources: Iterable[str] = (),
    parent_of_source: Mapping[str, str] | None = None,
    source_to_agency: Mapping[str, str] | None = None,
) -> list[Mapping[str, str]]:
    """Fail closed on duplicate keys, non-emissions, unknown bases, or sub-bureau parent conflation."""
    blocked_pair_set = set(blocked_pairs)
    blocked_names = set(blocked_alias_names)
    blocked_agency_set = set(blocked_agencies)
    blocked_source_set = set(blocked_sources)
    prefix = f"{source_list}/"
    seen: dict[str, str] = {}
    checked: list[Mapping[str, str]] = []
    for row in rows:
        source_key = row["source_key"]
        agency_key = row["agency_key"]
        basis = row["basis"]
        if not source_key.startswith(prefix) or source_key == prefix:
            raise SystemExit(f"Expected {prefix}* source_key, got {source_key!r}")
        if not agency_key.startswith("agency/") or agency_key == "agency/":
            raise SystemExit(f"Expected agency/* agency_key, got {agency_key!r}")
        if source_key in seen:
            raise SystemExit(f"Duplicate source_key {source_key!r} (maps to {seen[source_key]!r} and {agency_key!r})")
        if basis not in BASIS_SOURCES:
            raise SystemExit(f"Unknown crosswalk basis {basis!r} for {source_key!r}")
        if not row.get("evidence_note", "").strip():
            raise SystemExit(f"Empty evidence_note for {source_key!r}")
        if (agency_key, source_key) in blocked_pair_set:
            raise SystemExit(f"Blocked non-emission pair ({agency_key!r}, {source_key!r})")
        if any((agency_key, key) in blocked_names for key in _alias_keys(row["source_name"])):
            raise SystemExit(f"Blocked partOf alias {source_key!r} for {agency_key!r}")
        if agency_key in blocked_agency_set:
            raise SystemExit(f"Blocked non-emission agency {agency_key!r} referenced by {source_key!r}")
        if source_key in blocked_source_set:
            raise SystemExit(f"Blocked non-emission source {source_key!r}")
        seen[source_key] = agency_key
        checked.append(row)

    existing = source_to_agency or {}
    resolved = {**existing, **seen}
    by_agency = defaultdict(set)
    for source, agency in resolved.items():
        if source.startswith(prefix):
            by_agency[agency].add(source)
    for source, agency in seen.items():
        if source in existing and existing[source] != agency:
            raise SystemExit(f"{source} already links to {existing[source]}, conflicting with {agency}")
        parent = (parent_of_source or {}).get(source)
        if parent == agency or resolved.get(parent) == agency:
            raise SystemExit(f"Sub-bureau {source!r} cannot be marked same as parent {agency!r} (via {parent!r})")
    for agency in dict.fromkeys(seen.values()):
        matches = by_agency[agency]
        if len(matches) > 1 and matches != OPM_TWINS.get(agency):
            raise SystemExit(f"Duplicate agency_key {agency!r} for {sorted(matches)}")
    return checked


def read_agency_crosswalks(records, sources, *, paths: Mapping[str, Path] | None = None) -> int:
    """Validate both files against the loaded registry and Atlas before adding any links."""
    targets = paths if paths is not None else {"sam-org": SAM_ORG_MATCHES, "opm-agency": OPM_AGENCY_MATCHES}
    if "agency" not in records.lists or records.lists.isdisjoint(targets):
        return 0

    rows = records.rows
    existing, parents = {}, {}
    blocked_pairs = records.blocked_pairs.copy()

    def remember_parent(child, parent):
        if parents.setdefault(child, parent) != parent:
            raise SystemExit(f"{child} has conflicting parents {parents[child]} and {parent}")

    for a, b, group, _, _ in records.edges:
        if group == "same":
            if rows[a]["list"] == "agency":
                a, b = b, a
            if rows[a]["list"] in targets and rows[b]["list"] == "agency":
                source, agency = records.key(a), records.key(b)
                if existing.setdefault(source, agency) != agency:
                    raise SystemExit(f"{source} already links to conflicting agencies {existing[source]} and {agency}")
        elif group in ("parent", "children"):
            if group == "children":
                a, b = b, a
            if rows[a]["list"] in targets:
                child, parent = records.key(a), records.key(b)
                if rows[b]["list"] == "agency":
                    # A registry component can also have a SAM parent.
                    blocked_pairs.add((parent, child))
                elif rows[b]["list"] == rows[a]["list"]:
                    remember_parent(child, parent)

    pending = []
    for source_list, path in targets.items():
        if source_list not in records.lists:
            continue
        entries = read_crosswalk(path)
        if source_list == "opm-agency":
            for entry in entries:
                source = entry["source_key"]
                parent = opm_parent(records, source.removeprefix("opm-agency/"))
                if parent is not None:
                    remember_parent(source, records.key(parent))
        audit_crosswalk_rows(
            entries,
            source_list=source_list,
            source_to_agency=existing,
            parent_of_source=parents,
            blocked_pairs=blocked_pairs,
            blocked_alias_names=records.blocked_alias_names,
            blocked_agencies=records.blocked_agencies,
            blocked_sources=records.blocked_sources | HELD_SOURCES,
        )
        for entry in entries:
            for side in ("source", "agency"):
                key, name = entry[f"{side}_key"], entry[f"{side}_name"]
                row = records.at(key)
                actual = row["label"] if row else None
                if actual != name:
                    raise SystemExit(f"{key} is {actual!r}, expected {name!r}. Review the crosswalk again.")
            if entry["source_key"] not in existing:
                pending.append((records.keys[entry["source_key"]], records.keys[entry["agency_key"]], entry["basis"]))
    for source, agency, basis in pending:
        records.edges.append((source, agency, "same", "same", sources[BASIS_SOURCES[basis]]))
    if pending:
        print(f"  {len(pending):,} verified sam-org/opm-agency crosswalk links added")
    return len(pending)
