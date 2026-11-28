"""Compile and serve the civic profile without changing its source view."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from test_atlas_vocabulary_pack import S_EURO, S_FR, _write_compact_fixture

from refspec.atlas.us_civic_pack import ACTS, AGENCIES, popular_act_cards
from refspec.atlas.vocabulary_pack import AtlasVocabularyPack, build_vocabulary_pack
from refspec.atlas.vocabulary_protocols import VocabularyInputError, VocabularyPackError
from refspec.registry.term_explanation import explain_term
from tools import build_agency_registry_view as view_tool
from tools.build_refspec_release_bundle import ReleaseBundleError, assert_portable_metadata, build_release_bundle


@pytest.fixture(scope="module")
def published_civic(tmp_path_factory):
    root = tmp_path_factory.mktemp("civic-release")
    source, pin = _write_compact_fixture(root / "atlas")
    agency = root / "view"
    agency_digest = view_tool.build_view(agency)
    pack = root / "civic.sqlite"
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
            (hit,) = pack.lookup_sync(text, limit=5)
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
    subprocess.run([sys.executable, "-I", "-S", "-c", code], check=True)


def test_refuse_unpinned_supplement_and_profile_override(published_civic, tmp_path):
    _, manifest, agency, _ = published_civic
    kwargs = {"trusted_manifest_digest": manifest.source_manifest_digest, "pack_profile": "us-civic-core"}
    with pytest.raises(VocabularyInputError, match="fixed scheme allowlist"):
        build_vocabulary_pack(agency, tmp_path / "pack", schemes=(S_EURO,), **kwargs)
    with pytest.raises(VocabularyInputError, match="manifest digest must be supplied"):
        build_vocabulary_pack(agency, tmp_path / "pack", agency_registry_view=agency, **kwargs)


def test_popular_names_use_unique_publisher_crossrefs_and_keep_citations(tmp_path, monkeypatch):
    from refspec.atlas import us_civic_pack
    from refspec.atlas.parquet_artifact import file_sha256

    def row(name, *, target=None, law=None, title=None, section=None, division=None):
        return {"name": name, "see_also": target, "table3_key": law, "usc_title": title, "usc_section": section, "division": division,
                    "statutes_at_large_volume": None, "statutes_at_large_page": None}

    path = tmp_path / "popular-names.parquet"
    rows = [
        row("Alpha Act", law="12-34", division="B"), row("Alpha Act", title="12", section="34"),
        row("ALPHA", target="Alpha Act"), row("ALPHA", target="Alpha Act"),
        row("Ambiguous", target="Alpha Act"), row("Ambiguous", target="Other Act"),
        row("Other Act", law="12-34"),
    ]
    pq.write_table(pa.Table.from_pylist(rows), path)
    pin = file_sha256(path)
    monkeypatch.setattr(us_civic_pack, "_pinned_digests", lambda _: {"test": pin})
    digest, cards = popular_act_cards(path)
    assert digest == pin
    assert [(c.scheme, c.label, c.aliases, c.citations) for c in cards] == [
        (ACTS, "Alpha Act", ("ALPHA",), ("12 U.S.C. 34",)), (ACTS, "Other Act", (), ()),
    ]
    assert cards[0].definition == "12-34 division B; 12 U.S.C. 34"
    path.write_bytes(path.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="pin differs"):
        popular_act_cards(path)


@pytest.mark.parametrize("path", [
    "/Users/mike/pack", "/tmp/pack", "/private/build/pack", "file:///pack", "/var/build/file",
    "C:\\Users\\me\\file", "started at /opt/bin/path", "\\\\host\\share",
])
def test_release_metadata_notices_nested_developer_paths(path):
    for payload in ({"nested": [path]}, {path: 1}):
        with pytest.raises(ReleaseBundleError, match="absolute local path"):
            assert_portable_metadata(payload)


def test_bundle_is_content_addressed_pinned_and_idempotent(published_civic, tmp_path):
    from refspec.atlas.parquet_artifact import file_sha256

    pack, manifest, agency, agency_digest = published_civic
    target = tmp_path / "bundle"
    kwargs = {"pack": pack, "pack_digest": manifest.pack_sha256, "agency_view": agency, "agency_digest": agency_digest}
    pointer = build_release_bundle(target, **kwargs)
    assert pointer == build_release_bundle(target, **kwargs)
    assert pointer == json.loads((target / "latest.json").read_text())
    assert pointer["releaseVersion"] == "0.1.0.dev28"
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
