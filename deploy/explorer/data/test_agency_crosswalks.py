"""Crosswalk checks run offline, including the production loader and the pre-gate account oracle."""

import csv
import json
import re
from collections import Counter, defaultdict
from functools import cache
from hashlib import sha256

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import writers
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
from build import Sources
from extra import read_closures, read_forms
from read import ROOT, Records, link_agencies, read_atlas_links, read_registry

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
        read_agency_crosswalks(r, Sources(), paths={"sam-org": _write(tmp_path / "bad.tsv", *rows)})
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
        "agency-registry-aliases",
        "agency-registry-events",
        "agency-registry-lcnaf-links",
    ):
        pq.write_table(pa.table({"empty": pa.array([], type=pa.string())}), folder / f"{name}.parquet")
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
        read_registry(db, folder, r, Sources())
    return r


@pytest.mark.parametrize("without", ["sam-org", "opm-agency", "agency"])
def test_without_does_not_restore_excluded_records_or_invent_regulations_codes(registry, without):
    r = _registry_records(registry, without)
    assert without not in r.lists and "regsgov" not in r.lists
    assert all(row["list"] != without for row in r.rows)
    assert (r.at(CISA) is None) == (without == "sam-org")
    existing, added = {"sam-org": (8, 245), "opm-agency": (45, 222), "agency": (0, 0)}[without]
    assert sum(group == "same" for _, _, group, *_ in r.edges) == existing
    assert read_agency_crosswalks(r, Sources()) == added


def test_without_agency_keeps_the_form_office_and_ecfr_writer(monkeypatch):
    r, sources = Records(), Sources()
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
        read_agency_crosswalks(r, Sources(), paths={"sam-org": _write(tmp_path / "sam.tsv", fault)})
    assert r.edges == before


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
        read_agency_crosswalks(r, Sources(), paths={child.split("/")[0]: _write(tmp_path / "bad.tsv", *entries)})
    assert r.edges == before


def test_crosswalks_validate_both_lists_before_emitting_any_edges(registry, tmp_path):
    r = _registry_records(registry)
    before = r.edges.copy()
    bad = _write(tmp_path / "opm.tsv", _row("opm-agency/AG", source_name="Renamed"))
    with pytest.raises(SystemExit, match="opm-agency/AG is"):
        read_agency_crosswalks(r, Sources(), paths={"sam-org": SAM_ORG_MATCHES, "opm-agency": bad})
    assert r.edges == before


def test_conflicting_parents_cannot_hide_a_conflation(registry, tmp_path):
    r = _registry_records(registry)
    _edge(r, FOREST, SAM_USDA, "parent", "children")
    _edge(r, FOREST, "sam-org/100011942", "parent", "children")
    with pytest.raises(SystemExit, match="conflicting parents"):
        read_agency_crosswalks(r, Sources(), paths={"sam-org": _write(tmp_path / "bad.tsv", _row(FOREST))})


def test_opm_direct_and_parent_coverage(registry):
    r, sources = _registry_records(registry, without="sam-org"), Sources()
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
    assert read_agency_crosswalks(r, Sources(), paths=paths) == 0
    _edge(r, SAM_USDA, DHS)
    for edges in (r.edges, r.edges[::-1], r.edges[1:]):
        r.edges = edges
        with pytest.raises(SystemExit, match="already links to"):
            read_agency_crosswalks(r, Sources(), paths=paths)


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


def _old_pairs(r):
    """Original link_agencies rule from f888e3bcb, independent of the new filters."""
    same, accounts = defaultdict(set), defaultdict(set)
    for a, b, group, _, _ in r.edges:
        if group == "accounts" and r.rows[b]["list"] == "treasury-account":
            accounts[a].add(b)
        elif group == "same":
            same[a].add(b)
            same[b].add(a)
    result = set()
    for index in same:
        matches = {i for i in same[index] if r.rows[i]["list"] == "agency"}
        if r.rows[index]["list"] == "sam-org" and len(matches) == 1:
            (agency,) = matches
            for account in accounts[index] - accounts[agency]:
                result.add((agency, account))
                accounts[agency].add(account)
    return result


def _agency_accounts(r):
    return [(i, j) for i, j, group, *_ in r.edges if group == "accounts" and r.rows[i]["list"] == "agency"]


def _pair_digest(r, pairs):
    lines = sorted(f"{r.key(i)}\t{r.key(j)}\n" for i, j in pairs)
    return sha256("".join(lines).encode()).hexdigest()


def test_publisher_accounts_before_and_after_crosswalks(registry):
    r, sources = _registry_records(registry), Sources()
    _add_sam_links(r)
    before = _old_pairs(r)
    assert (len(before), len({j for _, j in before})) == (2858, 1676)
    cut = len(r.edges)
    link_agencies(r, sources, LISTS)
    baseline = set(_agency_accounts(r))
    assert len(baseline) == 784 and baseline <= before
    assert _pair_digest(r, before - baseline) == "9475741bb82f0cc71f46cdc1e2327bf581c7e2fff95fb2ff7614d10c7bf0faa0"
    del r.edges[cut:]

    assert read_agency_crosswalks(r, sources) == 467
    assert read_agency_crosswalks(r, sources) == 0
    old = _old_pairs(r)
    assert (len(old), len({j for _, j in old})) == (30753, 3478)
    link_agencies(r, sources, LISTS)
    actual = _agency_accounts(r)
    assert len(actual) == len({j for _, j in actual}) == 3248
    assert baseline <= set(actual) <= old
    # Freeze every intended difference from the old rule. A swap at equal counts must fail.
    assert _pair_digest(r, old - set(actual)) == "c7abd02fe21c2e2fb4596fe3d6208c3f51cad06c9fdefed7228d9c660eeca8da"
    parented = {a for a, _, group, *_ in r.edges if group == "parent"}
    assert not any(i in parented for i, _ in actual)
    counts = Counter(r.rows[i]["local"] for i, _ in actual)
    assert len(counts) == 104
    expected = {
        "agriculture": 308,
        "defense": 337,
        "health-and-human-services": 268,
        "treasury": 293,
        "interior": 268,
        "labor": 55,
        "commerce": 105,
        "energy": 111,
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


@pytest.mark.parametrize(
    ("fault", "keep"),
    [
        ("none", True),
        ("bureau", False),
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
    ]:
        r.add(kind, local, local)
    account = "treasury-account/999X0001"
    _edge(r, "agency/root", "sam-org/one")
    _edge(r, "sam-org/one", account, "accounts", "holders")
    if fault == "bureau":
        _edge(r, "agency/another", "agency/root", "children", "parent")
    if fault == "sub-tier":
        _edge(r, "sam-org/one", "sam-org/two", "parent", "children")
    if fault in {"shared", "unbridged claimant"}:
        _edge(r, "sam-org/two", account, "accounts", "holders")
        if fault == "shared":
            _edge(r, "sam-org/two", "agency/another")
    if fault == "already direct":
        _edge(r, "agency/root", account, "accounts", "holders")
    old = _old_pairs(r)
    assert len(old) == {"shared": 2, "already direct": 0}.get(fault, 1)
    original = r.edges.copy()
    for order in (original, original[::-1]):
        r.edges = order.copy()
        link_agencies(r, Sources(), LISTS)
        added = {(i, j) for i, j, group, *_ in r.edges[len(order) :] if group == "accounts"}
        assert added == (old if keep else set())
        assert len(_agency_accounts(r)) == int(keep or fault == "already direct")


def test_atlas_loads_matches_before_account_and_regulations_links(monkeypatch, tmp_path):
    r, sources = Records(), Sources()
    r.add("sam-org", "100006809", "AGRICULTURE, DEPARTMENT OF")
    r.add("agency", "agriculture-department", "Agriculture Department", x={"codes": []})
    r.add("treasury-account", "012X0100", "General account")
    r.add("regsgov", "USDA", "USDA")
    _edge(r, SAM_USDA, "treasury-account/012X0100", "accounts", "holders")
    _edge(r, "regsgov/USDA", SAM_USDA)
    monkeypatch.setattr("agency_crosswalks.SAM_ORG_MATCHES", _write(tmp_path / "sam.tsv", _row()))
    with duckdb.connect() as db:
        db.execute("CREATE TABLE resources(id VARCHAR, scheme VARCHAR)")
        db.execute(
            "CREATE TABLE statements(subject VARCHAR, object VARCHAR, predicate VARCHAR, statement_type VARCHAR, asserted_at VARCHAR)"
        )
        db.execute(
            "CREATE TABLE derived(subject VARCHAR, object VARCHAR, predicate VARCHAR, generated_at VARCHAR, derivation_rule VARCHAR)"
        )
        read_atlas_links(
            db, r, {"sam-org": dict(LISTS["sam-org"], scheme="federal-hierarchy", slug="sam-org")}, sources
        )
    assert _agency_accounts(r) == [(r.keys[USDA], r.keys["treasury-account/012X0100"])]
    assert r.at(USDA)["x"]["codes"] == [["Regulations.gov", "USDA"]]
