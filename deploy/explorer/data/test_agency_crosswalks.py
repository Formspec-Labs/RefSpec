"""Crosswalk checks run offline, including the production loader and the pre-gate account oracle."""

import csv
import json
import re
import shutil
from collections import Counter, defaultdict
from functools import cache
from hashlib import sha256

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from agency_crosswalks import (
    CROSSWALK_DIR,
    CROSSWALK_FILES,
    OPM_AGENCY_MATCHES,
    REQUIRED_COLUMNS,
    SAM_ORG_MATCHES,
    UNMATCHED_AUDIT,
    audit_crosswalk_rows,
    read_agency_crosswalks,
    read_crosswalk,
)
from extra import read_closures, read_forms
from read import ROOT, Records, link_agencies, read_atlas_links, read_registry

from refspec.civic import writers
from refspec.registry import federal_hierarchy_complete as fh
from refspec.registry import federal_register_native_controls as fr
from refspec.registry import treasury_tas_fast_book as treasury

FIXTURES = ROOT / "tests/fixtures"
LISTS = {name: {"date": "2026-08-15", "publisher": name} for name in ("sam-org", "opm-agency")}
USDA = "agency/agriculture-department"
DHS = "agency/homeland-security-department"
SAM_USDA = "sam-org/100006809"
FOREST = "sam-org/100013241"
CISA = "sam-org/500044551"
FR_IRI = "urn:ref:federal-register-agency:"
SAM_IRI = "urn:ref:federal-hierarchy-org:"
OPM_IRI = "urn:ref:opm-ehri-agency-subelement:"


def _sources():
    # Number distinct sources without importing the site's orjson writer.
    sources = defaultdict(lambda: len(sources))
    return sources


def _row(source=SAM_USDA, target=USDA, **changes):
    return {
        "source_key": source,
        "source_name": "AGRICULTURE, DEPARTMENT OF",
        "agency_key": target,
        "agency_name": "Agriculture Department",
        "basis": "exact_official_name",
        "evidence_note": "Test match.",
        **changes,
    }


def _write(path, *entries):
    with path.open("w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=REQUIRED_COLUMNS, delimiter="\t")
        writer.writeheader()
        writer.writerows(entries)
    return path


def _edge(records, a, b, group="same", back="same"):
    records.edges.append((records.keys[a], records.keys[b], group, back, 0))


def _decisions():
    """Read the approved SAM and OPM pairs from the registry's three decision batches."""
    for batch in (1, 2, 5):
        path = ROOT / f"plans/agency-registry-batch-{batch}-decisions.json"
        for key, decision in json.loads(path.read_text())["decisions"].items():
            pair = re.fullmatch(
                r"(?:batch2|same):fr(\d+):(fh|federal-hierarchy-org|opm-ehri-agency-subelement):(.+)", key
            )
            if pair and decision["answer"] == "yes":
                yield int(pair[1]), "sam-org" if pair[2] != "opm-ehri-agency-subelement" else "opm-agency", pair[3]


def test_crosswalk_files_cover_every_build_input_and_partition_both_rosters():
    assert set(CROSSWALK_FILES) == set(CROSSWALK_DIR.glob("*.tsv")) - {UNMATCHED_AUDIT}
    with UNMATCHED_AUDIT.open(encoding="utf8") as file:
        unmatched = list(csv.DictReader(file, delimiter="\t"))
    reasons = {row["source_key"]: row["reason"] for row in unmatched}
    assert len(reasons) == len(unmatched) == 1185
    assert "partOf FR 188" in reasons["sam-org/300000543"]
    assert reasons["sam-org/500049351"].endswith("sam-org/500049350")
    assert "opm-agency/LL11" in reasons
    assert set(_opm_labels()) >= {"DN", "DN00", "FR", "FRBG", "LL11"}
    assert {
        CISA,
        "sam-org/300000070",
        "sam-org/100525516",
        "sam-org/300000224",
        "opm-agency/GW00",
        "opm-agency/SM03",
    } <= reasons.keys()
    for kind, path, counts in (
        ("sam-org", SAM_ORG_MATCHES, (45, 222, 640)),
        ("opm-agency", OPM_AGENCY_MATCHES, (8, 245, 545)),
    ):
        rows = audit_crosswalk_rows(read_crosswalk(path), source_list=kind)
        old = {f"{k}/{code}" for _, k, code in _decisions() if k == kind}
        new = {r["source_key"] for r in rows}
        held = {r["source_key"] for r in unmatched if r["list"] == kind}
        assert (len(old), len(new), len(held)) == counts
        assert len(old | new | held) == sum(counts)
        by_target = defaultdict(list)
        for row in rows:
            by_target[row["agency_key"]].append(row)
        duplicates = [group for group in by_target.values() if len(group) > 1]
        assert len(duplicates) == (0 if kind == "sam-org" else 3)
        for group in duplicates:
            assert len({row["source_name"] for row in group}) == 1


@pytest.mark.parametrize(
    ("change", "error"),
    [
        (lambda text: text.replace("source_key", "source"), "header"),
        (lambda text: text.replace("Test match.", "  "), "empty required field 'evidence_note'"),
        (lambda text: text.replace("\tTest match.", ""), "empty required field 'evidence_note'"),
        (lambda text: text.replace("Test match.", "Test match.\textra"), "surplus columns"),
    ],
)
def test_malformed_tsv(tmp_path, change, error):
    path = _write(tmp_path / "bad.tsv", _row())
    path.write_text(change(path.read_text()))
    with pytest.raises(SystemExit, match=error):
        read_crosswalk(path)


@pytest.mark.parametrize(
    ("rows", "error"),
    [
        ([_row("opm-agency/AG")], "Expected sam-org/"),
        ([_row(target="ecfr-agency/agriculture")], "Expected agency/"),
        ([_row(basis="fuzzy_guess")], "Unknown crosswalk basis"),
        ([_row(), _row(target=DHS)], "Duplicate source_key"),
        ([_row(), _row("sam-org/another")], "Duplicate agency_key"),
        ([_row(source_name="Old name")], "sam-org/100006809 is 'AGRICULTURE, DEPARTMENT OF'"),
        ([_row(agency_name="Old name")], "agency/agriculture-department is 'Agriculture Department'"),
        ([_row("sam-org/missing")], "sam-org/missing is None"),
        ([_row(target="agency/missing")], "agency/missing is None"),
    ],
)
def test_invalid_crosswalk_stops_before_emission(tmp_path, rows, error):
    r = Records()
    r.add("sam-org", "100006809", "AGRICULTURE, DEPARTMENT OF")
    r.add("agency", "agriculture-department", "Agriculture Department")
    with pytest.raises(SystemExit, match=error):
        read_agency_crosswalks(r, _sources(), paths={"sam-org": _write(tmp_path / "bad.tsv", *rows)})
    assert not r.edges


@pytest.fixture(scope="module")
def registry(tmp_path_factory):
    """Real non-emissions plus the minimum release tables to exercise read_registry."""
    folder = tmp_path_factory.mktemp("registry")

    def table(name, rows):
        pq.write_table(pa.Table.from_pylist(rows), folder / f"agency-registry-{name}.parquet")

    for name in (
        "agency-projection",
        "agency-projection-unresolved",
        "agency-registry-fiscal-codes",
        "agency-registry-events",
        "agency-registry-lcnaf-links",
    ):
        pq.write_table(pa.table({"empty": pa.array([], type=pa.string())}), folder / f"{name}.parquet")
    table("aliases", list(_aliases()))
    held = pq.read_table(FIXTURES / "agency_registry_view_1_2/tables/agency-registry-non-emissions.parquet").to_pylist()
    table("non-emissions", [*held, dict(held[0], item_id="batch2:fr258", subject=FR_IRI + "258", subject_value=None)])
    table(
        "organizations",
        [
            {
                "resource_iri": FR_IRI + str(a.agency_id),
                "fr_id": a.agency_id,
                "name": a.name,
                "slug": a.slug,
                "short_name": a.short_name,
                "parent": FR_IRI + str(a.parent_id) if a.parent_id else None,
            }
            for a in _agencies()
        ],
    )
    table(
        "components",
        [
            {
                "resource_iri": SAM_IRI + "500044551",
                "parent": FR_IRI + "227",
                "regulations_gov_code": "CISA",
                "former_name": "National Protection and Programs Directorate",
                "renamed_on": "2018-11-16",
                "name": "Cybersecurity and Infrastructure Security Agency",
            }
        ],
    )
    table(
        "bridges",
        [
            {
                "subject": FR_IRI + str(agency),
                "object": (SAM_IRI if kind == "sam-org" else OPM_IRI) + code,
                "relation": "v3#sameEntityAs",
                "decision": {"decided_on": "2026-12-05"},
            }
            for agency, kind, code in _decisions()
        ],
    )
    return folder


def _aliases():
    """Use the reviewed decisions, including aliases with no SAM or OPM identifier."""
    for suffix in ("", "-2"):
        batch = f"agency-registry-alias-batch{suffix}"
        decisions = json.loads((ROOT / f"plans/{batch}-decisions.json").read_bytes())["decisions"]
        for row in json.loads((ROOT / f"plans/{batch}-candidates.json").read_bytes())["aliases"]:
            decision = decisions[row["alias_id"]]
            assert decision["content_digest"] == row["content_digest"]
            effect = row["answer_effects"][decision["answer"]]
            if effect["outcome"] == "alias":
                yield {
                    "alias_id": row["alias_id"],
                    "fr_resource": (row["fr_record"] or {}).get("resource_iri"),
                    "fr_relation": effect.get("fr_relation"),
                    "target": (row["target"] or {}).get("resource_iri"),
                    "name_key": row["name_key"],
                    "reasoning": row["reasoning"],
                    "records": [],
                }


def _agencies():
    payload = (FIXTURES / "federal_register_native_controls/fr-agencies-2026-12-05.json").read_bytes()
    return fr.parse_agencies_roster(payload, agencies_pin=fr.FR_AGENCIES_2026_12_05).records


@cache
def _opm_labels():
    """Pin all 790 labels outside the eight registry approvals to the Atlas preferred labels."""
    with UNMATCHED_AUDIT.open(encoding="utf8") as file:
        held = [row for row in csv.DictReader(file, delimiter="\t") if row["list"] == "opm-agency"]
    names = {
        row["source_key"].split("/")[1]: row["source_name"] for row in [*held, *read_crosswalk(OPM_AGENCY_MATCHES)]
    }
    lines = "".join(f"{code}\t{names[code]}\n" for code in sorted(names))
    assert sha256(lines.encode()).hexdigest() == "618ef7cfef67b7b90200ec9cda36278000bfb49b2b47bc49f8a7e87b0d9b0a6b"
    return names


def _registry_records(folder, without=None):
    r = Records()
    if without != "agency":
        r.add("agency", "227", "Homeland Security Department", ids=[FR_IRI + "227"])
    if without != "sam-org":
        for org in _roster():
            r.add("sam-org", org.fhorgid, org.name.strip(), ids=[SAM_IRI + org.fhorgid])
    if without != "opm-agency":
        for code, name in _opm_labels().items():
            r.add("opm-agency", code, name, ids=[OPM_IRI + code])
        for _, kind, code in _decisions():
            if kind == "opm-agency":
                r.add(kind, code, code, ids=[OPM_IRI + code])
    with duckdb.connect() as db:
        read_registry(db, folder, r, _sources())
    return r


@pytest.mark.parametrize("without", ["sam-org", "opm-agency", "agency"])
def test_without_does_not_restore_excluded_records_or_invent_regulations_codes(registry, without):
    r = _registry_records(registry, without)
    assert without not in r.lists and "regsgov" not in r.lists
    assert all(row["list"] != without for row in r.rows)
    assert (r.at(CISA) is None) == (without == "sam-org")
    existing, added = {"sam-org": (8, 245), "opm-agency": (45, 222), "agency": (0, 0)}[without]
    assert sum(group == "same" for _, _, group, *_ in r.edges) == existing
    assert read_agency_crosswalks(r, _sources()) == added


def test_without_agency_keeps_the_form_office_and_ecfr_writer(monkeypatch):
    r, sources = Records(), _sources()
    read_closures(r)
    read_forms(r, sources)
    assert r.at("omb-form/1615-0126")["x"]["office"] == "U.S. Citizenship and Immigration Services"
    assert not r.edges

    # Chapter V normally resolves from the eCFR Defense record to the registry's Army record.
    parts, refs, review = writers.load()
    part = next(p for p in parts if (p["title"], p["part"]) == ("32", "507"))
    monkeypatch.setattr(writers, "load", lambda: ([part], refs, review))
    r.add("ecfr-agency", "defense-department", "Department of Defense")
    r.add("cfr", "32-507", part["heading"])
    writers.read_writers(r, sources)
    assert "agency" not in r.lists
    assert [edge[:3] for edge in r.edges] == [
        (r.keys["ecfr-agency/defense-department"], r.keys["cfr/32-507"], "writes")
    ]


@pytest.mark.parametrize(
    ("source", "target", "error"),
    [
        (CISA, DHS, "Blocked non-emission"),
        (CISA, USDA, "Blocked non-emission source"),
        ("sam-org/300000070", "agency/morris-k-udall-and-stewart-l-udall-foundation", "Blocked non-emission pair"),
        ("sam-org/100525439", "agency/international-development-cooperation-agency", "Blocked non-emission agency"),
        ("sam-org/another", DHS, "Duplicate agency_key"),
    ],
)
def test_loader_obeys_release_exclusions_and_existing_bridges(registry, tmp_path, source, target, error):
    r = _registry_records(registry)
    if r.at(source) is None:
        r.add("sam-org", "another", "Another")
    fault = _row(source, target, source_name=r.at(source)["label"], agency_name=r.at(target)["label"])
    before = r.edges.copy()
    with pytest.raises(SystemExit, match=error):
        read_agency_crosswalks(r, _sources(), paths={"sam-org": _write(tmp_path / "sam.tsv", fault)})
    assert r.edges == before


@pytest.mark.parametrize(
    ("source", "target", "error"),
    [
        ("sam-org/300000543", "federal-reserve-system", "Blocked partOf alias"),
        ("sam-org/300000600", "federal-reserve-system", "Blocked partOf alias"),
        ("opm-agency/FRBG", "federal-reserve-system", "Blocked partOf alias"),
        ("opm-agency/LL11", "federal-reserve-system", "Blocked non-emission source"),
        ("opm-agency/LL11", "national-commission-on-the-future-of-the-navy", "Blocked non-emission source"),
        ("sam-org/300000421", "defense-department", "Blocked non-emission pair"),
        ("opm-agency/AFGS", "air-force-department", "Blocked non-emission pair"),
    ],
)
def test_replanting_reviewed_exclusions_with_pinned_labels_fails(registry, tmp_path, source, target, error):
    r = _registry_records(registry)
    agency = f"agency/{target}"
    entry = _row(source, agency, source_name=r.at(source)["label"], agency_name=r.at(agency)["label"])
    before = r.edges.copy()
    with pytest.raises(SystemExit, match=error):
        read_agency_crosswalks(r, _sources(), paths={source.split("/")[0]: _write(tmp_path / "bad.tsv", entry)})
    assert r.edges == before


def test_alias_check_preserves_word_order_and_is_scoped_to_its_agency(registry, tmp_path):
    r = _registry_records(registry)
    assert len(r.blocked_alias_names) == 91
    label = "Board of Governors of the Federal Reserve System."
    r.add("sam-org", "board", label)
    target = "agency/federal-reserve-system"
    entry = _row("sam-org/board", target, source_name=label, agency_name=r.at(target)["label"])
    with pytest.raises(SystemExit, match="Blocked partOf alias"):
        read_agency_crosswalks(r, _sources(), paths={"sam-org": _write(tmp_path / "board.tsv", entry)})
    # The System itself remains a valid identity even though the Board is only part of it.
    assert read_agency_crosswalks(r, _sources()) == 467
    assert any((i, j, g) == (r.keys["opm-agency/FR"], r.keys[target], "same") for i, j, g, *_ in r.edges)


@pytest.mark.parametrize("direction", ["parent", "children", "opm-prefix"])
def test_loader_rejects_forest_service_as_usda_before_link_agencies(registry, tmp_path, direction):
    r = _registry_records(registry)
    child, parent = FOREST, SAM_USDA
    if direction == "opm-prefix":
        child, parent = "opm-agency/AG11", "opm-agency/AG"
    elif direction == "parent":
        _edge(r, child, parent, "parent", "children")
    else:
        _edge(r, parent, child, "children", "parent")
    assert r.at(child)["label"] == "FOREST SERVICE"
    entries = [_row(child, source_name="FOREST SERVICE"), _row(parent, source_name=r.at(parent)["label"])]
    if direction == "children":
        _edge(r, USDA, parent)
        entries.pop()
    before = r.edges.copy()
    with pytest.raises(SystemExit, match="Sub-bureau"):
        read_agency_crosswalks(r, _sources(), paths={child.split("/")[0]: _write(tmp_path / "bad.tsv", *entries)})
    assert r.edges == before


def test_crosswalks_validate_both_lists_before_emitting_any_edges(registry, tmp_path):
    r = _registry_records(registry)
    before = r.edges.copy()
    bad = _write(tmp_path / "opm.tsv", _row("opm-agency/AG", source_name="Renamed"))
    with pytest.raises(SystemExit, match="opm-agency/AG is"):
        read_agency_crosswalks(r, _sources(), paths={"sam-org": SAM_ORG_MATCHES, "opm-agency": bad})
    assert r.edges == before


def test_conflicting_parents_cannot_hide_a_conflation(registry, tmp_path):
    r = _registry_records(registry)
    _edge(r, FOREST, SAM_USDA, "parent", "children")
    _edge(r, FOREST, "sam-org/100011942", "parent", "children")
    with pytest.raises(SystemExit, match="conflicting parents"):
        read_agency_crosswalks(r, _sources(), paths={"sam-org": _write(tmp_path / "bad.tsv", _row(FOREST))})


def test_opm_direct_and_parent_coverage(registry):
    r, sources = _registry_records(registry, without="sam-org"), _sources()
    assert read_agency_crosswalks(r, sources) == 245
    link_agencies(r, sources, LISTS)
    direct = set()
    for i, j, group, *_ in r.edges:
        if group == "same":
            direct.add(i if r.rows[i]["list"] == "opm-agency" else j)
    sub = {
        i
        for i, row in enumerate(r.rows)
        if row["list"] == "opm-agency" and len(row["local"]) == 4 and not row["local"].endswith("00")
    }
    indirect = {i for i, j, group, *_ in r.edges if group == "parent" and j in direct}
    assert len(sub) == 616
    assert (len(direct), len(direct - sub), len(direct & sub), len((direct | indirect) & sub)) == (253, 133, 120, 601)


def test_existing_expected_target_does_not_mask_another_target(tmp_path):
    r = Records()
    r.add("sam-org", "100006809", "AGRICULTURE, DEPARTMENT OF")
    r.add("agency", "agriculture-department", "Agriculture Department")
    r.add("agency", "homeland-security-department", "Homeland Security Department")
    paths = {"sam-org": _write(tmp_path / "sam.tsv", _row())}
    _edge(r, USDA, SAM_USDA)
    assert read_agency_crosswalks(r, _sources(), paths=paths) == 0
    _edge(r, SAM_USDA, DHS)
    for edges in (r.edges, r.edges[::-1], r.edges[1:]):
        r.edges = edges
        with pytest.raises(SystemExit, match="already links to"):
            read_agency_crosswalks(r, _sources(), paths=paths)


@cache
def _roster():
    folder = FIXTURES / "federal_hierarchy_complete"
    return fh.parse_complete_roster(
        [(folder / f"fh-orgs-all-page-{i}.json").read_bytes() for i in range(5)],
        (folder / "fh-orgs-total-dept.json").read_bytes(),
        (folder / "fh-orgs-total-subtier.json").read_bytes(),
    ).records


def _add_sam_links(r):
    """Rebuild SAM parent and account statements from the same published inputs as Atlas."""
    pin = treasury.FAST_BOOK_PART_II_III_2026_07_31
    book = treasury.parse_fast_book_workbook(FIXTURES / "treasury_tas_fast_book" / pin.filename, pin=pin)
    accounts = defaultdict(set)
    for entry in book.accounts:
        tas = entry.treasury_account_symbol
        local = tas.replace(" ", "_")
        if not r.at(f"treasury-account/{local}"):
            r.add("treasury-account", local, f"{entry.agency_name} — {entry.account_title}", code=tas)
        accounts[entry.agency_identifier].add(r.keys[f"treasury-account/{local}"])
    for org in _roster():
        key = f"sam-org/{org.fhorgid}"
        if org.org_type == "Sub-Tier":
            _edge(r, key, f"sam-org/{org.parent_fhorgid}", "parent", "children")
        for code in org.cgac_codes:
            r.edges.extend((r.keys[key], i, "accounts", "holders", 0) for i in accounts[code])


# Freeze 056174002 independently of the production fiscal rules and title review.
OLD_SHARED_CGAC = {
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
OLD_HELD_TAS = {
    "012X2002.003", "012X5410", "012X5411", "012X6320",  # HUD, Justice, Treasury, high-risk pool
    "016 4204", "016X4204", "016X6110",  # Pension Benefit Guaranty Corporation
    "018 0200",  # Postal Regulatory Commission
    "019 1069", "019X1069", "019X1078",  # International Boundary and Water Commission
    "020 0151", "020X0151", "020 0501", "020X0501",  # public broadcasting and legal services
    "033 0200", "033X0200", "033X0201",  # National Gallery of Art
    "033X0301", "033 0302", "033X0302", "033 0303", "033X0303", "033 0400",  # Kennedy and Wilson centers
}  # fmt: skip


def _prior_account_matches(sam, agency, account, *, shared):
    """Limit a top-level match to its reviewed Treasury grouping, never a claim of administration."""
    symbol = account["code"] or account["local"].replace("_", " ")
    cgac = symbol[:3]
    if symbol in OLD_HELD_TAS or cgac in {"000", "009", "010", "048"}:
        return False
    if cgac not in OLD_SHARED_CGAC:
        return not shared
    if (sam["local"], agency["local"]) != OLD_SHARED_CGAC[cgac]:
        return False
    if cgac == "011":
        # The agency column also covers Peace Corps, USTDA and foreign assistance.
        return account["label"].endswith((", Executive Office of the President", ", Executive Office of President"))
    if cgac == "511":
        return symbol == "511 1734"
    if cgac == "362":
        return symbol == "362X5026"
    return True


def _old_pairs(r, *, reviewed=False):
    """Original copy rule from f888e3bcb, optionally with the checks from 056174002."""
    children = set()
    same, accounts = defaultdict(set), defaultdict(set)
    for a, b, group, _, _ in r.edges:
        if group == "parent":
            children.add(a)
        elif group == "children":
            children.add(b)
        elif group == "accounts" and r.rows[b]["list"] == "treasury-account":
            accounts[a].add(b)
        elif group == "same":
            same[a].add(b)
            same[b].add(a)
    claims = Counter()
    for index, held in accounts.items():
        if index not in children and r.rows[index]["list"] == "sam-org":
            claims.update(held)
    result = set()
    for index in same:
        matches = {i for i in same[index] if r.rows[i]["list"] == "agency"}
        if r.rows[index]["list"] == "sam-org" and len(matches) == 1:
            (agency,) = matches
            if reviewed and (index in children or agency in children):
                continue
            for account in accounts[index] - accounts[agency]:
                if reviewed and not _prior_account_matches(
                    r.rows[index], r.rows[agency], r.rows[account], shared=claims[account] > 1
                ):
                    continue
                result.add((agency, account))
                accounts[agency].add(account)
    return result


def _agency_accounts(r):
    return [(i, j) for i, j, group, *_ in r.edges if group == "accounts" and r.rows[i]["list"] == "agency"]


def _pair_digest(r, pairs):
    lines = sorted(f"{r.key(i)}\t{r.key(j)}\n" for i, j in pairs)
    return sha256("".join(lines).encode()).hexdigest()


def test_publisher_accounts_before_and_after_crosswalks(registry):
    r, sources = _registry_records(registry), _sources()
    _add_sam_links(r)
    before = _old_pairs(r)
    assert (len(before), len({j for _, j in before})) == (2858, 1676)
    cut = len(r.edges)
    link_agencies(r, sources, LISTS)
    baseline = set(_agency_accounts(r))
    assert len(baseline) == 791 and baseline <= before
    assert _pair_digest(r, before - baseline) == "c5f883fd902b1fbae3b21b09d501f85dc9acdb0b1c8a722e6ec2715345bb58c2"
    del r.edges[cut:]

    assert read_agency_crosswalks(r, sources) == 467
    assert read_agency_crosswalks(r, sources) == 0
    old = _old_pairs(r)
    assert (len(old), len({j for _, j in old})) == (30753, 3478)
    prior = _old_pairs(r, reviewed=True)
    assert _pair_digest(r, old - prior) == "c7abd02fe21c2e2fb4596fe3d6208c3f51cad06c9fdefed7228d9c660eeca8da"
    link_agencies(r, sources, LISTS)
    actual = _agency_accounts(r)
    assert len(actual) == len({j for _, j in actual}) == 3228
    assert baseline <= set(actual) <= old
    # Freeze every intended difference from the old rule. A swap at equal counts must fail.
    assert _pair_digest(r, old - set(actual)) == "7ee20ca70d6590fad3179ae4a99dfe6183809a2f6468a09cc38c1c31ea8b5539"
    parented = {a for a, _, group, *_ in r.edges if group == "parent"}
    under_foundation = {
        "national-endowment-for-the-arts": {"417 0100", "417X0100", "417X0101", "417X0400", "417X8040"},
        "national-endowment-for-the-humanities": {"418 0200", "418X0200", "418X8050"},
        "institute-of-museum-and-library-services": {"474 0301", "474X0301", "474X8080"},
    }
    children = defaultdict(set)
    for i, j in actual:
        if i in parented:
            children[r.rows[i]["local"]].add(r.rows[j]["code"])
    assert children == under_foundation
    assert set(actual) - prior == {(i, j) for i, j in actual if i in parented}
    counts = Counter(r.rows[i]["local"] for i, _ in actual)
    assert len(counts) == 107
    expected = {
        "agriculture": 308,
        "defense": 336,
        "health-and-human-services": 268,
        "treasury": 291,
        "interior": 266,
        "labor": 54,
        "commerce": 102,
        "energy": 107,
        "homeland-security": 177,
        "transportation": 271,
        "justice": 94,
        "veterans-affairs": 74,
    }
    assert {k: counts[k + "-department"] for k in expected} == expected
    assert counts["postal-service"] == 10 and counts["executive-office-of-the-president"] == 44
    assert not counts.keys() & {
        "united-states-mint",
        "forest-service",
        "legal-services-corporation",
        "postal-regulatory-commission",
        "pension-benefit-guaranty-corporation",
        "peace-corps",
        "trade-and-development-agency",
        "u-s-house-of-representatives",
        "national-bipartisan-commission-on-future-of-medicare",
        "federal-financial-institutions-examination-council",
    }
    assert {r.rows[j]["code"] for _, j in prior - set(actual)} == {
        "013 4421", "013X5521", "013X8609", "014X0118", "014X5141",
        "015 0100", "015X0104", "015 1061", "015X6078", "015X6866", "015X8591", "016X5155",
        "019 1082", "019X1082", "019 1087", "020X0165", "020X1701",
        "024X0813", "024X5391", "028X6724", "036X0165", "036 0169", "036X0169",
        "050X4068", "069X0301", "070X6157.006", "089 0212", "089X0212", "089X6430", "089X6432", "097 0104",
    }  # fmt: skip
    assert not {r.rows[j]["code"] for _, j in actual} & {
        "012X2002.003",
        "020X0151",
        "020 0151",
        "016X4204",
        "018 0200",
        "011X0101",
        "011X1001",
        "011X7840.128",
    }
    assert (r.keys[USDA], r.keys["treasury-account/012X2002"]) in actual
    assert (r.keys[DHS], r.keys["treasury-account/070X6157.005"]) in actual


def test_subtiers_alone_never_supply_accounts_even_for_dual_filings(registry):
    r = _registry_records(registry)
    _add_sam_links(r)
    read_agency_crosswalks(r, _sources())
    subtiers = {r.keys[f"sam-org/{org.fhorgid}"] for org in _roster() if org.org_type == "Sub-Tier"}
    matches = [(i, j) if i in subtiers else (j, i) for i, j, g, *_ in r.edges if g == "same" and {i, j} & subtiers]
    assert (len(subtiers), len(matches), len({j for _, j in matches})) == (738, 149, 148)
    r.edges = [edge for edge in r.edges if edge[2] != "accounts" or edge[0] in subtiers]
    assert _old_pairs(r)
    link_agencies(r, _sources(), LISTS)
    assert not _agency_accounts(r)


@pytest.mark.parametrize(
    ("fault", "keep"),
    [
        ("none", True),
        ("umbrella", True),
        ("parent direct", False),
        ("parent via SAM", False),
        ("shared code only", False),
        ("sub-tier", False),
        ("shared", False),
        ("unbridged claimant", False),
        ("already direct", False),
    ],
)
def test_account_gate_independent_of_edge_order(fault, keep):
    r = Records()
    for kind, local in [
        ("agency", "root"),
        ("agency", "another"),
        ("sam-org", "one"),
        ("sam-org", "two"),
        ("treasury-account", "999X0001"),
        ("treasury-account", "999X0002"),
    ]:
        r.add(kind, local, local)
    account = "treasury-account/999X0001"
    _edge(r, "agency/root", "sam-org/one")
    _edge(r, "sam-org/one", account, "accounts", "holders")
    if fault in {"umbrella", "parent direct", "parent via SAM", "shared code only"}:
        _edge(r, "agency/another", "agency/root", "children", "parent")
    if fault == "parent direct":
        _edge(r, "agency/another", account, "accounts", "holders")
    if fault == "parent via SAM":
        _edge(r, "agency/another", "sam-org/two")
        _edge(r, "sam-org/two", account, "accounts", "holders")
    if fault == "shared code only":
        _edge(r, "sam-org/two", "treasury-account/999X0002", "accounts", "holders")
    if fault == "sub-tier":
        _edge(r, "sam-org/one", "sam-org/two", "parent", "children")
    if fault in {"shared", "unbridged claimant"}:
        _edge(r, "sam-org/two", account, "accounts", "holders")
        if fault == "shared":
            _edge(r, "sam-org/two", "agency/another")
    if fault == "already direct":
        _edge(r, "agency/root", account, "accounts", "holders")
    old = _old_pairs(r)
    assert len(old) == {"shared": 2, "parent via SAM": 2, "already direct": 0}.get(fault, 1)
    prior = _old_pairs(r, reviewed=True)
    assert prior == (old if fault == "none" else set())
    original = r.edges.copy()
    for order in (original, original[::-1]):
        r.edges = order.copy()
        link_agencies(r, _sources(), LISTS)
        added = {(i, j) for i, j, group, *_ in r.edges[len(order) :] if group == "accounts"}
        assert added == (old if keep else set())
        assert len(_agency_accounts(r)) == int(keep or fault in {"already direct", "parent direct"})


def _atlas_tables(db):
    db.execute("CREATE TABLE resources(id VARCHAR, scheme VARCHAR)")
    db.execute(
        "CREATE TABLE statements(subject VARCHAR, object VARCHAR, predicate VARCHAR, statement_type VARCHAR, asserted_at VARCHAR)"
    )
    db.execute(
        "CREATE TABLE derived(subject VARCHAR, object VARCHAR, predicate VARCHAR, generated_at VARCHAR, derivation_rule VARCHAR)"
    )


def test_registry_keeps_shipping_and_security_separate_and_explains_transfers(registry, tmp_path):
    folder = shutil.copytree(registry, tmp_path / "registry")
    shipping = FR_IRI + "369"
    nsa = "urn:ref:regulations-gov-agency:NSA"
    pq.write_table(pa.table({"source_value": ["NSA"], "org": [shipping]}), folder / "agency-projection.parquet")
    transfer = {
        "event_id": "event:fr510",
        "effective_date": "1999-10-01",
        "originals": [FR_IRI + "510"],
        "result": FR_IRI + "476",
        "functions_taken": None,
        "date_basis": "internal deadline review",
        "reasoning": "internal transfer review",
        "public_records": [{"citation": "Section 1301", "url": None}],
    }
    pq.write_table(pa.Table.from_pylist([transfer]), folder / "agency-registry-events.parquet")
    records, sources = Records(), _sources()
    records.add("agency", "369", "National Shipping Authority", ids=[shipping])
    records.add("regsgov", "NSA", "National Security Agency/central Security Service", ids=[nsa], code="NSA")
    lists = {slug: {"scheme": slug, "slug": slug} for slug in ("agency", "regsgov")}
    with duckdb.connect() as db:
        read_registry(db, folder, records, sources)
        _atlas_tables(db)
        for iri, slug in [(shipping, "agency"), (nsa, "regsgov")]:
            db.execute("INSERT INTO resources VALUES (?, ?)", [iri, "urn:ref:atlas-resource-scheme:" + slug])
        for here, there in [(shipping, nsa), (nsa, shipping)]:
            db.execute(
                "INSERT INTO statements VALUES (?, ?, 'https://refspec.org/ns/atlas/v3#sameEntityAs', 'MappingAssertion', '2026-12-05')",
                [here, there],
            )
        read_atlas_links(db, records, lists, sources)
    assert ("agency/national-shipping-authority", "regsgov/NSA") in records.blocked_pairs
    assert "different agency" in records.at("regsgov/NSA")["x"]["unmatched"]
    assert not any(group == "same" for _, _, group, *_ in records.edges)
    assert not records.at("agency/national-shipping-authority")["x"]["codes"]
    (story,) = records.rows[records.ids[FR_IRI + "510"]]["x"]["events"]
    assert story["date"] == "1999-10-01" and "deadline" in story["basis"]
    assert "Secretary of State" in story["why"][0]
    assert story["records"] == [["Section 1301", None]]


def test_atlas_loads_matches_before_account_and_regulations_links(monkeypatch, tmp_path):
    r, sources = Records(), _sources()
    r.add("sam-org", "100006809", "AGRICULTURE, DEPARTMENT OF")
    r.add("agency", "agriculture-department", "Agriculture Department", x={"codes": []})
    r.add("treasury-account", "012X0100", "General account")
    r.add("regsgov", "USDA", "USDA")
    _edge(r, SAM_USDA, "treasury-account/012X0100", "accounts", "holders")
    _edge(r, "regsgov/USDA", SAM_USDA)
    monkeypatch.setattr("refspec.civic.crosswalks.SAM_ORG_MATCHES", _write(tmp_path / "sam.tsv", _row()))
    with duckdb.connect() as db:
        _atlas_tables(db)
        read_atlas_links(
            db, r, {"sam-org": dict(LISTS["sam-org"], scheme="federal-hierarchy", slug="sam-org")}, sources
        )
    assert _agency_accounts(r) == [(r.keys[USDA], r.keys["treasury-account/012X0100"])]
    assert r.at(USDA)["x"]["codes"] == [["Regulations.gov", "USDA"]]


def test_unclosed_quote_in_crosswalk_tsv_fails_closed(tmp_path):
    broken = tmp_path / "broken.tsv"
    broken.write_text(
        "\t".join(REQUIRED_COLUMNS) + "\n"
        'sam-org/1\tA\tagency/a\tA\texact_official_name\t"unclosed note\n'
        "sam-org/2\tB\tagency/b\tB\texact_official_name\tsecond row\n"
    )
    with pytest.raises(SystemExit, match="embedded newline"):
        read_crosswalk(broken)


def test_alias_key_inversion_handles_trailing_of():
    from agency_crosswalks import _alias_keys
    from agency_crosswalks import name_key as local_name_key

    from refspec.atlas.agency_projection import name_key as atlas_name_key

    assert "federal reserve bank of new york" in set(_alias_keys("NEW YORK, FEDERAL RESERVE BANK OF"))
    assert "board of governors of federal reserve system" in set(
        _alias_keys("FEDERAL RESERVE SYSTEM, BOARD OF GOVERNORS")
    )
    for sample in (
        "U. S. Fish and Wildlife Service",
        "Board of Governors of the Federal Reserve System",
        "Office of the United States Trade Representative (USTR)",
        "Federal Reserve Bank of New York",
        "Food & Drug Administration of America",
    ):
        assert local_name_key(sample) == atlas_name_key(sample)
