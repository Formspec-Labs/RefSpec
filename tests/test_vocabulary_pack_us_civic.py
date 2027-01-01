"""Compile and serve the civic profile without changing its source view."""

from __future__ import annotations

import json
import re
import sqlite3
import subprocess
import sys
from contextlib import closing
from dataclasses import replace
from importlib.metadata import version
from pathlib import Path
from shutil import copytree

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from test_atlas_vocabulary_pack import S_EURO, S_FR, _write_compact_fixture

from refspec.atlas import us_civic_pack
from refspec.atlas.parquet_artifact import file_sha256
from refspec.atlas.parquet_tables import AGENCY_REGISTRY_ORGANIZATION_ROLE, agency_registry_table_relative_path
from refspec.atlas.parquet_view import AtlasParquetViewError
from refspec.atlas.us_civic_pack import (
    ACTS,
    AGENCIES,
    US_CIVIC_AGENCY_VIEW_VERSION,
    agency_cards,
    agency_successions,
    popular_act_cards,
)
from refspec.atlas.vocabulary_pack import AtlasVocabularyPack, build_vocabulary_pack
from refspec.atlas.vocabulary_protocols import LookupPolicy, VocabularyInputError, VocabularyPackError
from refspec.registry.term_explanation import explain_term
from tools import build_agency_registry_view as view_tool
from tools.build_refspec_release_bundle import ReleaseBundleError, assert_portable_metadata, build_release_bundle

FISHER_ROSTER_IDS = (
    "urn:ref:ecfr-agency:national-endowment-for-the-humanities",
    *(f"urn:ref:test:fisher-roster:{index}" for index in range(1, 32)),
)
EXTRA_LABELS = (
    ("urn:ref:test:fiscal", "Fiscal"),
    ("urn:ref:test:asylum", "Asylum"),
    ("urn:ref:test:fns", "FNS"),
    ("urn:ref:ecfr-agency:national-endowment-for-the-arts", "National Endowment for the Arts"),
    ("urn:ref:federal-hierarchy-org:100241110", "National Endowment for the Arts"),
    ("urn:ref:federal-hierarchy-org:300000252", "National Endowment for the Arts"),
    ("urn:ref:opm-ehri-agency-subelement:AH01", "National Endowment for the Arts"),
    ("urn:ref:test:unrelated-nea", "National Endowment for the Arts"),
    ("urn:ref:test:lawsuit", "Lawsuit"),
    ("urn:ref:test:chips-active", "CHIPS active"),
    ("urn:ref:test:plasma", "Plasma technology"),
    ("urn:ref:test:budget-act", "Budget Act"),
    ("urn:ref:test:medicare-active-enrollment", "Medicare Active Enrollment"),
    *((resource, "Fisher") for resource in FISHER_ROSTER_IDS),
    ("urn:ref:test:fisheries-register", "Fisheries Register"),
)


@pytest.fixture(scope="module")
def published_civic(tmp_path_factory):
    root = tmp_path_factory.mktemp("civic-release")
    source, pin = _write_compact_fixture(
        root / "atlas", extra_fr_labels=EXTRA_LABELS,
        extra_fr_definitions={"urn:ref:test:plasma": "Medicare active"},
    )
    agency = root / "view"
    agency_digest = view_tool.build_view(agency, schema_version=US_CIVIC_AGENCY_VIEW_VERSION)
    pack = root / "civic.sqlite"

    def add_fisher_alias(*args):
        data = agency_cards(*args)
        data.cards = [
            replace(card, aliases=(*card.aliases, "Fisher")) if card.id == "urn:ref:federal-register-agency:589" else card
            for card in data.cards
        ]
        kind, _, *bridge = next(
            row for row in data.projections if row[:2] == ("rosterResource", FISHER_ROSTER_IDS[0])
        )
        data.projections.extend((kind, resource, *bridge) for resource in FISHER_ROSTER_IDS[1:])
        return data

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(us_civic_pack, "agency_cards", add_fisher_alias)
        manifest = build_vocabulary_pack(
            source, pack, trusted_manifest_digest=pin, pack_profile="us-civic-core",
            agency_registry_view=agency, agency_registry_manifest_digest=agency_digest,
        )
    return pack, manifest, agency, agency_digest


def test_civic_profile_serves_registry_successor_and_approved_roster_handles(published_civic):
    path, manifest, _, _ = published_civic
    assert S_FR in manifest.schemes
    assert S_EURO not in manifest.schemes
    with AtlasVocabularyPack.open(path, trusted_pack_digest=manifest.pack_sha256) as pack:
        for text, fr_id in (
            ("FNS", 200), ("Food and Nutrition Service", 200), ("Bureau of the Fiscal Service", 196),
            ("National Endowment for the Arts", 588),
        ):
            hits = pack.lookup_sync(text, limit=5, schemes=(AGENCIES,))
            hit = hits[0]
            assert hit["id"] == f"urn:ref:federal-register-agency:{fr_id}"
            assert hit["scheme"] == AGENCIES
            if fr_id == 200:
                (transition,) = pack.agency_change_events_sync(applies_to=hit["id"])
                assert transition["effectiveDate"] == "2026-06-24"
                assert transition["successor"]["label"] == "Food and Nutrition Administration"
                assert hit["agencySuccessors"] == [{**transition["successor"], "effectiveDate": transition["effectiveDate"]}]
        (nea,) = pack.agency_projections_sync(
            source_value_kind="rosterResource", source_value="urn:ref:opm-ehri-agency-subelement:AH01",
        )
        assert nea["org"] == "urn:ref:federal-register-agency:588"
        assert pack.agency_projections_sync(
            source_value_kind="rosterResource",
            source_value="urn:ref:ecfr-agency:united-states-international-development-cooperation-agency",
        ) == []
        for term in ("FERC CP26-20-000", "Docket No. CP26-20-000"):
            explanation = explain_term(term)
            assert explanation.ferc_docket_prefix.definition == "Certificates for Interstate Natural Gas Pipeline Companies"
            result = pack.lookup_with_meta_sync(term)
            assert result["termExplanation"] == explanation.statement
            assert result["tier"] == "identifier"
        assert all(hit["scheme"] != AGENCIES for hit in pack.lookup_sync("FERC CP26-20-000", schemes=(S_FR,)))
        # ZZ is a published tracking prefix, not an unknown code.
        assert pack.lookup_with_meta_sync("FERC ZZ26-20-000")["tier"] == "identifier"
        refused = pack.lookup_with_meta_sync("FERC ZX26-20-000")
        assert refused["concepts"] == [] and refused["unexplainedReason"] == "ferc_docket_prefix_unknown"


def test_civic_exact_omb_inventory_lookup(published_civic):
    with AtlasVocabularyPack.open(published_civic[0]) as pack:
        hit = pack.lookup_with_meta_sync("OMB Control Number 0693-0103", limit=1)
        assert hit["tier"] == "identifier" and hit["concepts"] == []
        assert "2 requests" in hit["termExplanation"]
        assert len(hit["ombInventory"]["requests"]) == 2
        miss = pack.lookup_with_meta_sync("OMB Control Number 9999-9999")
        assert miss["unexplainedReason"] == "omb_control_number_not_in_inventory"
        assert miss["ombInventory"]["report_date"] == "2026-11-29"
        mixed = ["0693-0103", "OMB Control Number 0693-0103", "FERC ZX26-20-000", "Medicare"]
        assert pack.lookup_batch_with_meta_sync(mixed) == [pack.lookup_with_meta_sync(q) for q in mixed]
        assert "ombInventory" not in pack.lookup_with_meta_sync("0693-0103")
        assert "ombInventory" not in pack.lookup_with_meta_sync("OMB Control Number 0693-0103", schemes=(S_FR,))


def test_agency_dedupe_precedes_small_candidate_limit(published_civic):
    with AtlasVocabularyPack.open(published_civic[0]) as pack:
        hits = pack.lookup_sync("National Endowment for the Arts", limit=2, group_identical_labels=False)
        assert [hit["id"] for hit in hits] == ["urn:ref:federal-register-agency:588", "urn:ref:test:unrelated-nea"]
        hits = pack.lookup_sync("National Endowment for the Arts", limit=2, schemes=(S_FR,), group_identical_labels=False)
        assert [hit["id"] for hit in hits] == [
            "urn:ref:ecfr-agency:national-endowment-for-the-arts", "urn:ref:test:unrelated-nea",
        ]


@pytest.mark.parametrize(("query", "correction"), [("Fisher", None), ("Fishre", "fisher")])
@pytest.mark.parametrize(("schemes", "agency"), [(None, "urn:ref:federal-register-agency:589"), ((S_FR,), FISHER_ROSTER_IDS[0])])
def test_many_agency_aliases_do_not_suppress_prefix_fallback(published_civic, query, correction, schemes, agency):
    with AtlasVocabularyPack.open(published_civic[0]) as pack:
        result = pack.lookup_with_meta_sync(query, limit=2, schemes=schemes, group_identical_labels=False)
    assert result["correctedQuery"] == correction
    assert [hit["id"] for hit in result["concepts"]] == [agency, "urn:ref:test:fisheries-register"]


@pytest.mark.parametrize(("schemes", "agency"), [
    (None, "urn:ref:federal-register-agency:588"),
    ((S_FR,), "urn:ref:ecfr-agency:national-endowment-for-the-arts"),
])
def test_agency_dedupe_precedes_spelling_exact_limit(published_civic, schemes, agency):
    with AtlasVocabularyPack.open(
        published_civic[0], lookup_policy=LookupPolicy(enable_soft_or_fallback=False),
    ) as pack:
        result = pack.lookup_with_meta_sync(
            "National Endwoment for the Arts", limit=2, schemes=schemes, group_identical_labels=False,
        )
    assert result["correctedQuery"] == "national endowment for the arts"
    assert [hit["id"] for hit in result["concepts"]] == [agency, "urn:ref:test:unrelated-nea"]


def test_agency_dedupe_keeps_unrelated_exact_match_and_calls_reranker(published_civic):
    path, _, _, _ = published_civic
    seen = []

    class Reranker:
        def rerank(self, *, query, candidates, limit):
            assert query == "National Endowment for the Arts"
            seen.extend((item["id"], item["_matchReason"]) for item in candidates)
            return sorted(candidates, key=lambda item: item["id"] != "urn:ref:test:unrelated-nea")[:limit]

    with AtlasVocabularyPack.open(path, candidate_reranker=Reranker()) as pack:
        hits = pack.lookup_sync("National Endowment for the Arts", limit=2, group_identical_labels=False)
        assert [hit["id"] for hit in hits] == ["urn:ref:test:unrelated-nea", "urn:ref:federal-register-agency:588"]
    assert ("urn:ref:test:unrelated-nea", "exact_preferred") in seen
    assert ("urn:ref:federal-register-agency:588", "exact_preferred") in seen
    assert all(resource != "urn:ref:opm-ehri-agency-subelement:AH01" for resource, _ in seen)


def test_civic_typo_and_nonsense_queries(published_civic):
    with AtlasVocabularyPack.open(published_civic[0]) as pack:
        result = pack.lookup_with_meta_sync("medciare")
        assert result["correctedQuery"] == "medicare"
        assert result["concepts"][0]["label"] == "Medicare"
        assert pack.lookup_sync("asylum")[0]["label"] == "Asylum"
        for query in ("plonk", "snark", "plonk asylum flarnok", "plonk asylum"):
            assert pack.lookup_sync(query) == []


def test_civic_prefixes_require_four_characters_and_label_evidence(published_civic):
    with AtlasVocabularyPack.open(published_civic[0]) as pack:
        for query in ("law", "CHIPS Act", "federal heal"):
            assert pack.lookup_sync(query, schemes=(S_FR,)) == []
        assert [hit["label"] for hit in pack.lookup_sync("flood insur", schemes=(S_FR,))] == ["Flood insurance"]


def test_named_laws_keep_capture_provenance_and_use_verified_publisher_anchors(tmp_path, monkeypatch):
    source, pin = _write_compact_fixture(tmp_path / "atlas", extra_fr_labels=EXTRA_LABELS)
    rows = [
        ("CHIPS Act of 2022", "117-167", "A"),
        ("CHIPS and Science Act of 2022", "117-167", None),
        ("Unmapped Act", "117-168", None),
    ]
    names = tmp_path / "popular-names.parquet"
    pq.write_table(pa.Table.from_pylist([
        {"name": label, "table3_key": law, "division": division, "see_also": None,
         "usc_title": None, "usc_section": None, "statutes_at_large_volume": None, "statutes_at_large_page": None}
        for label, law, division in rows
    ]), names)
    monkeypatch.setattr(us_civic_pack, "_pinned_digests", lambda _: {"test": file_sha256(names)})
    path = tmp_path / "civic.sqlite"
    manifest = build_vocabulary_pack(
        source, path, trusted_manifest_digest=pin, pack_profile="us-civic-core", usc_popular_names_parquet=names,
    )
    collection = "https://uscode.house.gov/popularnames/popularnames.html"
    with AtlasVocabularyPack.open(path, trusted_pack_digest=manifest.pack_sha256) as pack:
        for query, anchor, definition in (
            ("CHIPS Act", "#CHIPSActof2022", "117-167 division A"),
            ("CHIPS and Science Act", "#CHIPSandScienceActof2022", "117-167"),
            ("Unmapped Act", "", "117-168"),
        ):
            result = pack.lookup_with_meta_sync(query, schemes=(ACTS,))
            assert result["tier"] == "exact"
            concept = result["concepts"][0]
            assert concept["definition"] == definition
            assert concept["sourceRecord"] == "https://uscode.house.gov/popularnames/popularnames.htm"
            assert concept["release"] == f"{ACTS}:retained"
            assert concept["provenance"]["manifestDigest"] == pin
            assert concept["publisherUrl"] == collection + anchor
        assert "publisherUrl" not in pack.lookup_sync("Asylum", schemes=(S_FR,))[0]


@pytest.mark.parametrize(("query", "labels"), [
    ("medciare act", []),
    ("medciare active", ["Medicare Active Enrollment"]),
])
def test_civic_spelling_fallback_requires_four_characters_and_label_evidence(published_civic, query, labels):
    with AtlasVocabularyPack.open(published_civic[0]) as pack:
        assert [hit["label"] for hit in pack.lookup_sync(query, schemes=(S_FR,))] == labels


def test_civic_agencies_follow_offshore_drilling_oversight_to_today(published_civic):
    """MMS split through BOEMRE into BOEM and BSEE, which merged into MMA (REF-083, carried since REF-090)."""

    def fr(number):
        return f"urn:ref:federal-register-agency:{number}"

    with AtlasVocabularyPack.open(published_civic[0]) as pack:
        for former in (289, 568, 575, 576):
            seen, frontier = set(), {fr(former)}
            while frontier:
                seen |= frontier
                frontier = {
                    event["successor"]["id"] for agency in frontier
                    for event in pack.agency_change_events_sync(applies_to=agency) if event.get("successor")
                } - seen
            assert fr(627) in seen, former


def test_a_merger_gives_each_former_agency_one_succession():
    def fr(number):
        return f"urn:ref:federal-register-agency:{number}"

    # The registry has a row for each former agency, because each row names the functions it gave up.
    merger = {
        "event_id": "event:fr575+fr576", "effective_date": "2026-07-10", "originals": [fr(575), fr(576)],
        "result": fr(627), "result_publisher_name": "Marine Minerals Administration", "public_records": [],
    }
    successions = agency_successions([
        {**merger, "functions_taken": "offshore energy"}, {**merger, "functions_taken": "safety"},
    ])
    assert [(row[0], row[1], row[7]) for row in successions] == [
        ("event:fr575+fr576:575:627", fr(575), fr(627)),
        ("event:fr575+fr576:576:627", fr(576), fr(627)),
    ]


def test_civic_pack_and_bundle_refuse_the_previous_agency_view(published_civic, tmp_path):
    pack, manifest, _, _ = published_civic
    old = tmp_path / "view-1.5"
    old_digest = view_tool.build_view(old, schema_version="1.5")
    with pytest.raises(VocabularyPackError, match="requires Agency Registry View 1.9"):
        agency_cards(old, old_digest, {})
    with pytest.raises(ReleaseBundleError, match="requires Agency Registry View 1.9"):
        build_release_bundle(tmp_path / "bundle", pack=pack, pack_digest=manifest.pack_sha256,
                             agency_view=old, agency_digest=old_digest)


def test_agency_cards_read_authenticated_snapshot_not_replacement(published_civic, tmp_path, monkeypatch):
    _, _, agency, pin = published_civic
    copy = tmp_path / "view"
    copytree(agency, copy)
    member = copy / agency_registry_table_relative_path(AGENCY_REGISTRY_ORGANIZATION_ROLE)
    baseline = agency_cards(copy, pin, {}).cards
    authenticate = us_civic_pack.read_pinned_agency_registry_tables

    def swap_after_authentication(*args, **kwargs):
        result = authenticate(*args, **kwargs)
        member.unlink()
        member.write_bytes(b"replacement")
        return result

    monkeypatch.setattr(us_civic_pack, "read_pinned_agency_registry_tables", swap_after_authentication)
    assert agency_cards(copy, pin, {}).cards == baseline
    with pytest.raises(AtlasParquetViewError, match="table bytes differ"):
        agency_cards(copy, pin, {})


def test_federal_docket_lookup_runs_without_third_party_imports(published_civic):
    pack_path, _, _, _ = published_civic
    src = Path(__file__).resolve().parents[1] / "src"
    code = f"""
import sys
sys.path.insert(0, {str(src)!r})
from refspec.atlas.vocabulary_pack import AtlasVocabularyPack
with AtlasVocabularyPack.open({str(pack_path)!r}) as pack:
    result = pack.lookup_with_meta_sync("FERC CP26-20-000")
    assert result["tier"] == "identifier"
    assert "Interstate Natural Gas Pipeline" in result["termExplanation"]
"""
    subprocess.run([sys.executable, "-I", "-S", "-B", "-c", code], check=True)


def test_refuse_unpinned_supplement_and_profile_override(published_civic, tmp_path):
    _, manifest, agency, _ = published_civic
    kwargs = {"trusted_manifest_digest": manifest.source_manifest_digest, "pack_profile": "us-civic-core"}
    with pytest.raises(VocabularyInputError, match="fixed scheme allowlist"):
        build_vocabulary_pack(agency, tmp_path / "pack", schemes=(S_EURO,), **kwargs)
    with pytest.raises(VocabularyInputError, match="manifest digest must be supplied"):
        build_vocabulary_pack(agency, tmp_path / "pack", agency_registry_view=agency, **kwargs)


def test_popular_names_use_unique_publisher_crossrefs_and_keep_citations(tmp_path, monkeypatch):
    from refspec.atlas import us_civic_pack

    def row(name, *, target=None, law=None, title=None, section=None, division=None):
        return {"name": name, "see_also": target, "table3_key": law, "usc_title": title, "usc_section": section, "division": division,
                    "statutes_at_large_volume": None, "statutes_at_large_page": None}

    path = tmp_path / "popular-names.parquet"
    rows = [
        row("Alpha Act", law="12-34", division="B"), row("Alpha Act", title="12", section="34"),
        row("ALPHA", target="Alpha Act"), row("ALPHA", target="Alpha Act"),
        row("Ambiguous", target="Alpha Act"), row("Ambiguous", target="Other Act"),
        row("Other Act", law="12-34"),
        row("Clean Air Act of 1970", law="12-35"),
        row("Alpha Act of 2001", law="12-36"),
        row("Water Act of 2000", law="12-37"), row("Water Act of 2001", law="12-38"),
    ]
    pq.write_table(pa.Table.from_pylist(rows), path)
    pin = file_sha256(path)
    monkeypatch.setattr(us_civic_pack, "_pinned_digests", lambda _: {"test": pin})
    digest, cards = popular_act_cards(path)
    assert digest == pin
    assert [(c.scheme, c.label, c.aliases, c.citations) for c in cards] == [
        (ACTS, "Alpha Act", ("ALPHA",), ("12 U.S.C. 34",)), (ACTS, "Alpha Act of 2001", (), ()),
        (ACTS, "Clean Air Act of 1970", ("Clean Air Act",), ()), (ACTS, "Other Act", (), ()),
        (ACTS, "Water Act of 2000", (), ()), (ACTS, "Water Act of 2001", (), ()),
    ]
    assert cards[0].definition == "12-34 division B; 12 U.S.C. 34"
    path.write_bytes(path.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="pin differs"):
        popular_act_cards(path)


_LEGACY_LOCAL_PATH = re.compile(
    r"""file://|/(?:Users|tmp|private)/|(?:^|[\s"'=:(])(?:[A-Z]:[\\/]|\\\\|/(?!/))""", re.IGNORECASE
)
_PREVIOUS_URI_OR_LOCAL_PATH = re.compile(
    r"""(?:https?://|urn:)(?:\[[a-f0-9:.]+\]|[^\s<>"'()\[\]{},;])+"""
    r"""|(?P<local>file://|(?<![\w./\\~%+-])(?:[A-Z]:[\\/]|\\\\|/))""",
    re.IGNORECASE,
)
_PATH_SCAN_DIVERGENCES = frozenset({"note: .../opt/secret/file", "see https://example.org/a;/b"})
_PORTABILITY_DIVERGENCES = frozenset({
    "[/opt/data/pack.sqlite]", "note: [/opt/secret/file]", "details{/srv/secret}", "note,/etc/hosts",
    "http://example.org/tmp/pack", "[https://example.org/private/resource]", "releases/tmp/example",
    "note: .../opt/secret/file",
    "https://example.org, [/opt/secret/file]",
    "docs: <https://example.org/a>[/opt/secret/file]",
})


def _legacy_has_local_path(value, *, previous=False):
    if isinstance(value, dict):
        return any(_legacy_has_local_path(item, previous=previous) for pair in value.items() for item in pair)
    if isinstance(value, (list, tuple)):
        return any(_legacy_has_local_path(item, previous=previous) for item in value)
    if not isinstance(value, str):
        return False
    if value.lstrip().startswith(('"', "{", "[")):
        try:
            decoded = json.loads(value, object_pairs_hook=list)
        except ValueError:
            pass
        else:
            return _legacy_has_local_path(decoded, previous=previous)
    text = value.replace(r"\/", "/")
    if previous:
        return any(match.lastgroup == "local" for match in _PREVIOUS_URI_OR_LOCAL_PATH.finditer(text))
    return _LEGACY_LOCAL_PATH.search(text) is not None


@pytest.mark.parametrize("path", [
    "/home/build/pack", "/tmp/pack", "/private/build/pack", "file:///pack", "/var/build/file",
    "C:\\Users\\me\\file", "started at /opt/bin/path", "\\\\host\\share",
    "[/opt/data/pack.sqlite]", "(/var/lib/foo)", "path=/etc/hosts", '["/srv/x"]',
    "note: [/opt/secret/file]", "details{/srv/secret}", "note,/etc/hosts",
    "https://example.org, [/opt/secret/file]", "note: .../opt/secret/file",
    "docs: <https://example.org/a>[/opt/secret/file]",
])
def test_release_metadata_notices_nested_developer_paths(path):
    for payload in (path, {"nested": [path]}, {path: 1}):
        assert _legacy_has_local_path(payload) == (path not in _PORTABILITY_DIVERGENCES)
        assert _legacy_has_local_path(payload, previous=True) == (path not in _PATH_SCAN_DIVERGENCES)
        with pytest.raises(ReleaseBundleError, match="absolute local path"):
            assert_portable_metadata(payload)


@pytest.mark.parametrize("value", [
    "http://example.org/tmp/pack", "[https://example.org/private/resource]", "urn:example:demo",
    "2026-11-28", "application/json", "agency-registry-view/tables/organizations.parquet",
    "releases/123", "releases/tmp/example", "http://[::1]/etc/hosts",
    "see https://example.org/a;/b",
])
def test_release_metadata_allows_portable_values(value):
    assert _legacy_has_local_path(value) == (value in _PORTABILITY_DIVERGENCES)
    assert _legacy_has_local_path(value, previous=True) == (value in _PATH_SCAN_DIVERGENCES)
    assert_portable_metadata(value)
    assert_portable_metadata({"note": f"see [{value}] for details"})


def test_bundle_is_content_addressed_pinned_and_idempotent(published_civic, tmp_path):
    pack, manifest, agency, agency_digest = published_civic
    target = tmp_path / "bundle"
    kwargs = {"pack": pack, "pack_digest": manifest.pack_sha256, "agency_view": agency, "agency_digest": agency_digest}
    pointer = build_release_bundle(target, **kwargs)
    assert pointer == build_release_bundle(target, **kwargs)
    assert pointer == json.loads((target / "latest.json").read_text())
    view_manifest = json.loads((agency / "view-manifest.json").read_text())
    for payload in (pointer, view_manifest):
        assert not _legacy_has_local_path(payload)
        assert not _legacy_has_local_path(payload, previous=True)
        assert_portable_metadata(payload)

    assert pointer["releaseVersion"] == version("refspec")
    release = target / pointer["releasePath"]
    assert file_sha256(release / "release.json") == pointer["releaseManifestSha256"]
    for member in pointer["members"]:
        file = release / member["path"]
        assert (file_sha256(file), file.stat().st_size) == (member["sha256"], member["byteLength"])
    link = tmp_path / "unsafe"
    link.symlink_to(pack)
    with pytest.raises(VocabularyPackError, match="symlink"):
        build_release_bundle(target, **{**kwargs, "pack": link})

    leaked = tmp_path / "leaked.sqlite"
    leaked.write_bytes(pack.read_bytes())
    with closing(sqlite3.connect(leaked)) as con, con:
        con.execute("INSERT INTO pack_meta VALUES ('source_path', '/mnt/test/input.parquet')")
    with pytest.raises(ReleaseBundleError, match="absolute local path"):
        build_release_bundle(target, **{**kwargs, "pack": leaked, "pack_digest": file_sha256(leaked)})
    assert pointer == json.loads((target / "latest.json").read_text())


@pytest.mark.parametrize(("key", "value", "message"), [
    ("scheme_labels_json", r'{"urn:ref:test":"\/private\/tmp\/leak"}', "absolute local path"),
    ("schemes_json", r'["\u002fprivate\u002ftmp\u002fleak"]', "absolute local path"),
    ("extra", r'"\/private\/tmp\/leak"', "absolute local path"),
    ("languages_json", '{"en":true}', "must be a JSON list"),
    ("supplemental_sha256_json", '{"agencyRegistryView":"one","agencyRegistryView":"two"}', "not valid JSON"),
])
def test_bundle_refuses_nonportable_or_malformed_pack_json(published_civic, tmp_path, key, value, message):
    pack, _, agency, agency_digest = published_civic
    candidate = tmp_path / "pack.sqlite"
    candidate.write_bytes(pack.read_bytes())
    with closing(sqlite3.connect(candidate)) as con, con:
        con.execute("INSERT OR REPLACE INTO pack_meta VALUES (?, ?)", (key, value))
    with pytest.raises(ReleaseBundleError, match=message):
        build_release_bundle(tmp_path / "bundle", pack=candidate, pack_digest=file_sha256(candidate),
                             agency_view=agency, agency_digest=agency_digest)


def test_bundle_requires_pinned_passing_eval_for_exact_sidecar(published_civic, tmp_path):
    import numpy as np

    from refspec.atlas.vocabulary_vectors import build_semantic_sidecar_from_arrays

    pack, manifest, agency, agency_digest = published_civic
    sidecar = tmp_path / "pack.vpack"
    built = build_semantic_sidecar_from_arrays(
        pack, sidecar, vectors_f16=np.array([[1, 0]], dtype=np.float16), rids_per_vector=[[1]], model_id="fixture",
    )
    receipt = tmp_path / "eval.json"
    target = tmp_path / "bundle"
    kwargs = {
        "pack": pack, "pack_digest": manifest.pack_sha256, "agency_view": agency, "agency_digest": agency_digest,
        "sidecar": sidecar, "sidecar_digest": built.sidecar_sha256,
    }
    good = {
        "paired": {"verdict": "KEEP"}, "gates_passed": True,
        "pack_sha256": manifest.pack_sha256, "sidecar_sha256": built.sidecar_sha256,
    }
    with pytest.raises(ReleaseBundleError, match="requires a pinned evaluation receipt"):
        build_release_bundle(target, **kwargs)
    for changes, message in (
        ({"paired": {"verdict": "KILL"}}, "must show KEEP and passing gates"),
        ({"gates_passed": 1}, "must show KEEP and passing gates"),
        ({"pack_sha256": "different"}, "does not bind"),
        ({"sidecar_sha256": "different"}, "does not bind"),
    ):
        receipt.write_text(json.dumps({**good, **changes}))
        with pytest.raises(ReleaseBundleError, match=message):
            build_release_bundle(target, **kwargs, sidecar_eval_receipt=receipt,
                                 sidecar_eval_receipt_digest=file_sha256(receipt))
        assert not (target / "latest.json").exists()
    stale_digest = file_sha256(receipt)
    receipt.write_text(json.dumps(good))
    with pytest.raises(ReleaseBundleError, match="pin differs"):
        build_release_bundle(target, **kwargs, sidecar_eval_receipt=receipt, sidecar_eval_receipt_digest=stale_digest)
    pin = file_sha256(receipt)
    release = build_release_bundle(target, **kwargs, sidecar_eval_receipt=receipt, sidecar_eval_receipt_digest=pin)
    assert file_sha256(target / release["releasePath"] / "vpack-eval-receipt.json") == pin


def test_bundle_avoids_rehashing_agency_view_and_staged_sidecar(published_civic, tmp_path, monkeypatch):
    import numpy as np

    from refspec.atlas import vocabulary_vectors as vv
    from refspec.atlas.vocabulary_vectors import build_semantic_sidecar_from_arrays
    from tools import build_refspec_release_bundle as bundle_tool

    pack, manifest, agency, agency_digest = published_civic
    sidecar = tmp_path / "pack.vpack"
    built = build_semantic_sidecar_from_arrays(
        pack, sidecar, vectors_f16=np.array([[1, 0]], dtype=np.float16), rids_per_vector=[[1]], model_id="fixture",
    )
    receipt = tmp_path / "eval.json"
    receipt.write_text(json.dumps({
        "paired": {"verdict": "KEEP"}, "gates_passed": True,
        "pack_sha256": manifest.pack_sha256, "sidecar_sha256": built.sidecar_sha256,
    }))
    receipt_pin = file_sha256(receipt)

    pinned_sources: list[Path] = []
    orig_pinned = bundle_tool._pinned_member

    def spy_pinned(source: Path, digest: str, target: Path | None = None) -> int:
        pinned_sources.append(source)
        return orig_pinned(source, digest, target)

    monkeypatch.setattr(bundle_tool, "_pinned_member", spy_pinned)
    monkeypatch.setattr(vv, "_sha256_mmap", lambda _mm: pytest.fail("staged .vpack must not be re-hashed on open"))

    target = tmp_path / "bundle-single-pass"
    pointer = build_release_bundle(
        target,
        pack=pack,
        pack_digest=manifest.pack_sha256,
        agency_view=agency,
        agency_digest=agency_digest,
        sidecar=sidecar,
        sidecar_digest=built.sidecar_sha256,
        sidecar_eval_receipt=receipt,
        sidecar_eval_receipt_digest=receipt_pin,
    )
    assert not any(path.is_relative_to(agency) for path in pinned_sources)
    release_dir = target / pointer["releasePath"]
    for member in pointer["members"]:
        file = release_dir / member["path"]
        assert (file_sha256(file), file.stat().st_size) == (member["sha256"], member["byteLength"])
