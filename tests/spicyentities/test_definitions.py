"""Check installed definitions, their authorities, and safe downstream sync."""

import json
import os
import re
import shutil
import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

import pytest

from refspec.spicyentities import (
    BILL_DEFINITION,
    BIOGUIDE_DEFINITION,
    CANONICAL_BILL_DEFINITION,
    DEFINITIONS_DIR,
    EXPECTED_DEFINITION_NAMES,
    WIKIDATA_BIOGUIDE_ID,
    definition_concept_urn,
    definition_path,
    list_definitions,
    load_all_definitions,
    load_definition,
    normalize_definition_name,
    sync_definitions_to,
)

FIXTURES = Path(__file__).with_name("fixtures")
REPO = Path(__file__).resolve().parents[2]


def test_definitions_bundle_rebuild_and_standalone_consumer(tmp_path: Path) -> None:
    tool = REPO / "tools/definitions_bundle.py"
    name = "definitions-bundle.v1.json"
    inputs = sorted(DEFINITIONS_DIR.glob("*.json"))
    source = {path.stem: json.loads(path.read_bytes()) for path in inputs}
    first, second = tmp_path / "first", tmp_path / "second"
    for dest in (first, second):
        subprocess.run([sys.executable, tool, "build", dest], check=True)
    bundle = first / name
    data = bundle.read_bytes()
    assert len(data) < 200_000 and data == (second / name).read_bytes()
    assert json.loads(data) == {"schemaVersion": 1, "definitions": source}
    digest = sha256(data).hexdigest()
    for dest in (first, second):
        assert (dest / f"{name}.sha256").read_bytes() == f"{digest}  {name}\n".encode()

    # Isolated Python without site packages or a checkout on the import path.
    verify = [sys.executable, "-IS", tool, "check", bundle, "--sha256", digest]
    subprocess.run([*verify, *inputs], cwd=tmp_path, check=True)
    county = tmp_path / "county-fips-2022.json"
    county.write_text(json.dumps(source["county-fips-2022"], indent=4), encoding="utf-8")
    subprocess.run([*verify, county], cwd=tmp_path, check=True)
    # Uppercase hex digests verify identically after normalization.
    subprocess.run(
        [sys.executable, "-IS", tool, "check", bundle, "--sha256", digest.upper(), county],
        cwd=tmp_path,
        check=True,
    )
    missing_version = tmp_path / "missing-version.json"
    missing_version_bytes = json.dumps({"definitions": source}).encode()
    missing_version.write_bytes(missing_version_bytes)
    bad_version = subprocess.run(
        [
            sys.executable,
            "-IS",
            tool,
            "check",
            missing_version,
            "--sha256",
            sha256(missing_version_bytes).hexdigest(),
            county,
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert bad_version.returncode and "schemaVersion" in bad_version.stderr and "KeyError" not in bad_version.stderr
    for bad_payload, expected_msg in (
        ({"schemaVersion": True, "definitions": source}, "Unsupported definitions bundle version"),
        ({"schemaVersion": 1.0, "definitions": source}, "Unsupported definitions bundle version"),
        ({"schemaVersion": 1}, "Definitions bundle is missing definitions object"),
        ({"schemaVersion": 1, "definitions": []}, "Definitions bundle is missing definitions object"),
    ):
        bad_bundle = tmp_path / "bad-bundle.json"
        bad_bytes = json.dumps(bad_payload).encode()
        bad_bundle.write_bytes(bad_bytes)
        failed = subprocess.run(
            [
                sys.executable,
                "-IS",
                tool,
                "check",
                bad_bundle,
                "--sha256",
                sha256(bad_bytes).hexdigest(),
                county,
            ],
            cwd=tmp_path,
            capture_output=True,
            text=True,
        )
        assert failed.returncode and expected_msg in failed.stderr and "KeyError" not in failed.stderr
    county.write_text(json.dumps(source["county-fips-2020"]), encoding="utf-8")
    drift = subprocess.run([*verify, county], cwd=tmp_path, capture_output=True, text=True)
    assert drift.returncode and county.name in drift.stderr
    bundle.write_bytes(data + b"\n")
    tamper = subprocess.run([*verify, *inputs], cwd=tmp_path, capture_output=True, text=True)
    assert tamper.returncode and "SHA-256" in tamper.stderr


def test_packaged_definition_shapes_and_examples() -> None:
    definitions = load_all_definitions()
    assert tuple(definitions) == list_definitions() == EXPECTED_DEFINITION_NAMES
    assert len(definitions) == 119
    concepts = set()
    for name, definition in definitions.items():
        assert definition["logicalType"] == "string"
        assert definition["description"].strip()
        pattern = re.compile(definition["logicalTypeOptions"]["pattern"])
        assert definition["examples"]
        assert all(pattern.fullmatch(value) for value in definition["examples"]), name
        for authority in definition.get("authoritativeDefinitions", ()):
            assert authority["type"] == "canonicalUrl"
            assert authority["url"].startswith("https://")
        concept = definition_concept_urn(definition)
        assert concept is not None and concept.startswith("urn:ddk:") and concept not in concepts
        concepts.add(concept)


def test_wikidata_congress_member_authority() -> None:
    capture = json.loads((FIXTURES / "wikidata-bioguide-P1157.json").read_bytes())
    assert capture["meta"] == [{"id": "P1157", "name": "US Congress Bio ID"}]
    (member_id,) = capture["rows"]["Q809210"]["P1157"]
    assert member_id["str"] == "S001045"
    assert re.fullmatch(BIOGUIDE_DEFINITION["logicalTypeOptions"]["pattern"], member_id["str"])
    assert WIKIDATA_BIOGUIDE_ID == "https://www.wikidata.org/entity/P1157"
    assert BIOGUIDE_DEFINITION == load_definition("bioguide-id")
    assert {"type": "canonicalUrl", "url": WIKIDATA_BIOGUIDE_ID} in BIOGUIDE_DEFINITION["authoritativeDefinitions"]
    assert {"vendor": "ddk", "property": "exactMatch", "value": [WIKIDATA_BIOGUIDE_ID]} in (
        BIOGUIDE_DEFINITION["customProperties"]
    )

    assert BILL_DEFINITION is CANONICAL_BILL_DEFINITION
    assert BILL_DEFINITION == load_definition("bill-id")
    assert WIKIDATA_BIOGUIDE_ID not in json.dumps(BILL_DEFINITION)
    assert BILL_DEFINITION["authoritativeDefinitions"] == [
        {"type": "canonicalUrl", "url": "https://github.com/unitedstates/congress/wiki/bills"},
    ]
    assert {"vendor": "ddk", "property": "closeMatch", "value": ["https://schema.org/legislationIdentifier"]} in (
        BILL_DEFINITION["customProperties"]
    )


def test_definition_lookup(tmp_path: Path) -> None:
    assert normalize_definition_name(" rin.json ") == "rin"
    assert definition_path("rin.json") == DEFINITIONS_DIR / "rin.json"
    with pytest.raises(FileNotFoundError):
        definition_path("missing")
    (tmp_path / "rin.json").symlink_to(DEFINITIONS_DIR / "rin.json")
    with pytest.raises(FileNotFoundError):
        definition_path("rin", definitions_dir=tmp_path)


@pytest.mark.parametrize("name", ["", "..", "../rin", "nested/rin", "RIN", "rin.json.json"])
def test_invalid_definition_name(name: str) -> None:
    with pytest.raises(ValueError):
        normalize_definition_name(name)


def test_sync_copies_prunes_and_keeps_unchanged_files(tmp_path: Path) -> None:
    target = tmp_path / "nested" / "definitions"
    copies = sync_definitions_to(target)
    assert copies == tuple(target / f"{name}.json" for name in EXPECTED_DEFINITION_NAMES)
    assert all(path.read_bytes() == (DEFINITIONS_DIR / path.name).read_bytes() for path in copies)
    stats = {path: path.stat() for path in copies}
    (target / "obsolete.json").write_bytes(b"obsolete")
    (target / "README.txt").write_bytes(b"keep")
    assert sync_definitions_to(target, prune_extra=True) == copies
    assert set(target.iterdir()) == {*copies, target / "README.txt"}
    assert all(
        (path.stat().st_ino, path.stat().st_mtime_ns) == (stats[path].st_ino, stats[path].st_mtime_ns)
        for path in copies
    )
    assert sync_definitions_to(target, names=["rin", "rin.json"], prune_extra=True) == (target / "rin.json",)
    assert {path.name for path in target.iterdir()} == {"rin.json", "README.txt"}


@pytest.mark.parametrize("conflict", ["entry", "pruned", "directory", "ancestor", "file", "parent", "traversal"])
def test_sync_preflight_keeps_existing_files(tmp_path: Path, conflict: str) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    outside_file = outside / "rin.json"
    outside_file.write_bytes(b"outside")
    target = tmp_path / "target"
    target.mkdir()
    early = target / "bill-id.json"
    early.write_bytes(b"original")
    obsolete = target / "obsolete.json"
    obsolete.write_bytes(b"keep until sync succeeds")

    destination = target
    match = "symlink|non-regular|non-directory"
    if conflict == "entry":
        (target / "rin.json").symlink_to(outside_file)
    elif conflict == "pruned":
        (target / "stale.json").symlink_to(outside / "missing")
    elif conflict == "directory":
        (target / "rin.json").mkdir()
    elif conflict == "ancestor":
        link = tmp_path / "link"
        link.symlink_to(outside, target_is_directory=True)
        destination = link / "missing" / "definitions"
    elif conflict == "file":
        destination = early
    elif conflict == "parent":
        destination = early / "definitions"
    else:
        destination = target / "missing" / ".." / "definitions"
        match = "parent traversal"

    before = set(target.iterdir())
    with pytest.raises(ValueError, match=match):
        sync_definitions_to(destination, names=["bill-id", "bioguide-id", "rin"], prune_extra=True)
    assert set(target.iterdir()) == before
    assert early.read_bytes() == b"original"
    assert obsolete.read_bytes() == b"keep until sync succeeds"
    assert outside_file.read_bytes() == b"outside"
    assert set(outside.iterdir()) == {outside_file}


def test_sync_refuses_link_as_destination(tmp_path: Path) -> None:
    link = tmp_path / "link"
    target = tmp_path / "real"
    target.mkdir()
    link.symlink_to(target, target_is_directory=True)
    with pytest.raises(ValueError, match="symlink"):
        sync_definitions_to(link)
    assert not list(target.iterdir())


def test_sync_removes_temporary_file_when_replace_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    existing = tmp_path / "rin.json"
    existing.write_bytes(b"original")

    def fail_replace(*args, **kwargs):
        raise OSError("injected replacement failure")

    monkeypatch.setattr(os, "replace", fail_replace)
    with pytest.raises(OSError, match="injected replacement failure"):
        sync_definitions_to(tmp_path, names=["rin"], prune_extra=True)
    assert list(tmp_path.iterdir()) == [existing]
    assert existing.read_bytes() == b"original"


def test_slice1_wheel_install_and_excluded_surfaces(tmp_path: Path) -> None:
    uv = shutil.which("uv")
    assert uv is not None, "uv is required to verify the RefSpec wheel"
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    subprocess.run(
        [uv, "build", "--offline", "--wheel", "--out-dir", str(tmp_path)],
        cwd=REPO,
        env=env,
        check=True,
    )
    site_packages = tmp_path / "site-packages"
    (wheel,) = tmp_path.glob("refspec-*.whl")
    resource_prefix = "refspec/resources/spicyentities/"
    module_prefix = "refspec/spicyentities/"
    with ZipFile(wheel) as archive:
        members = {name for name in archive.namelist() if not name.endswith("/")}
        expected_resources = {f"{resource_prefix}definitions/{name}.json" for name in EXPECTED_DEFINITION_NAMES}
        assert {name for name in members if name.startswith(resource_prefix)} == expected_resources
        assert {name for name in members if name.startswith(module_prefix)} == {
            module_prefix + file for file in ("__init__.py", "definitions.py", "keys.py")
        }
        for name in EXPECTED_DEFINITION_NAMES:
            assert archive.read(f"{resource_prefix}definitions/{name}.json") == definition_path(name).read_bytes()
        archive.extractall(site_packages)

    subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            """
from pathlib import Path

import refspec.spicyentities as entities

root = Path.cwd() / "site-packages"
assert Path(entities.__file__).resolve().is_relative_to(root)
assert entities.SPICYENTITIES_ROOT.is_relative_to(root)
assert tuple(entities.load_all_definitions()) == entities.EXPECTED_DEFINITION_NAMES
# The catalog's build machinery and name-slug minting never ship in the wheel.
excluded = (
    "build_seed_release", "write_catalog_declarations", "SeedCatalogBackend",
    "resolve_docspec_binary", "_definition_outputs", "_slugify_entity_token",
    "VOCAB_DIR", "CIVIC_VOCAB_PATH", "CATALOG_PROJECT_PATH", "WIKIDATA_BILL_ID",
)
for module in (entities, entities.keys, entities.definitions):
    assert not [name for name in excluded if hasattr(module, name)]
for key_cls in (entities.PersonKey, entities.OrganizationKey, entities.GovernmentUnitKey):
    assert not hasattr(key_cls, "from_slug")

# The ported shared keys ride in the wheel.
assert entities.GovernmentUnitKey("gov_unit:000000000000001a").uri == "https://id.spicygov.ai/gov_unit/000000000000001a"
assert entities.PersonKey("person:abc").uri == "urn:spicyentities:person:abc"
assert entities.UeiKey.parse("YLQMY5SGNE55").uri == "urn:ref:sam-entity:uei:YLQMY5SGNE55"
assert entities.NpiKey.parse("1245319599").uri == "urn:ref:nppes-provider:1245319599"
assert entities.LdaLobbyistIdKey.parse("15922").canonical_id == "15922"
assert entities.CourtListenerPersonIdKey.parse("1492").canonical_id == "1492"
assert entities.CourtListenerDocketIdKey.parse("73613631").canonical_id == "73613631"
assert entities.StateAbbrKey.parse("CT").is_eavs_unit is True
assert entities.StateFipsKey.parse("09").state_abbr == "CT"
assert entities.CountyFips2020Key.parse("09001").is_ct_legacy_county is True
assert entities.CountyFips2022Key.parse("09110").is_ct_planning_region is True
assert entities.CtTownFipsKey.parse("0919004720").vintage_era == "planning_region_2022"
assert entities.Cd118Key.parse("0101").congress == 118
assert entities.Cd119Key.parse("1198").is_nonvoting_delegate is True
assert entities.Cd120Key.parse("17ZZ").is_water_only is True
assert entities.Zcta5Key.parse("00601").zcta3 == "006"
assert entities.OcdDivisionIdKey.parse("ocd-division/country:us/state:al/cd:2").country == "us"
for geo_or_docket_cls in (
    entities.CourtListenerDocketIdKey,
    entities.StateAbbrKey,
    entities.StateFipsKey,
    entities.CountyFips2020Key,
    entities.CountyFips2022Key,
    entities.CtTownFipsKey,
    entities.Cd118Key,
    entities.Cd119Key,
    entities.Cd120Key,
    entities.Zcta5Key,
    entities.OcdDivisionIdKey,
):
    assert not hasattr(geo_or_docket_cls, "uri")
    assert not hasattr(geo_or_docket_cls, "from_slug")
assert entities.ScdbJusticeIdKey.parse("118").canonical_id == "118"
assert entities.SenateNominationIdKey.parse("119-pn-730-68").part_number == 68
assert entities.CongressionalInstitutionIdKey.parse("us-senate").uri == "urn:ref:congressional-institution:us-senate"
assert entities.FaraRegIdKey.parse("7812").canonical_id == "7812"
assert entities.OfacUidKey.parse("4632").canonical_id == "4632"
assert entities.SamExclusionIdKey.parse("46f774dc-79c1-4a03-b480-21a39b3069c8").canonical_id == "46f774dc-79c1-4a03-b480-21a39b3069c8"
assert entities.CmsPacIdKey.parse("0840777934").uri == "urn:ref:cms-pac-id:0840777934"
assert entities.CmsCcnKey.parse("077229").uri == "urn:ref:cms-ccn:077229"
assert entities.GleifRaEntityKey.parse("RA000744|US|35444").ra_code == "RA000744"
assert entities.IsoBicKey.parse("CHASUS33XXX").is_branch is True
assert entities.IsoMicKey.parse("XNYS").canonical_id == "XNYS"
assert entities.SecCrdNumberKey.parse("104518").uri == "urn:sec:crd:104518"
assert entities.SecAdvFileNumberKey.parse("802-74518").adviser_type == "ERA"
assert entities.DotgovDomainKey.parse("cisa.gov").canonical_id == "cisa.gov"
assert entities.OcdPersonIdKey.parse("ocd-person/00018a08-3a14-4d62-9214-2d845f5080f1").canonical_id.startswith("ocd-person/")
assert entities.OcdOrganizationIdKey.parse("ocd-organization/11112222-3333-4444-8555-666677778888").canonical_id.startswith("ocd-organization/")
assert entities.FccFrnKey.parse("0001234567").canonical_id == "0001234567"
assert entities.EpaFrsIdKey.parse("110000350174").canonical_id == "110000350174"
assert entities.EpaTriFacilityIdKey.parse("77536DXNLL2401S").canonical_id == "77536DXNLL2401S"
assert entities.EpaFifraRegNoKey.parse("67702-6-11204").base_epa_reg_no == "67702-6"
for epa_cls in (
    entities.EpaFrsRegistryIdKey, entities.EpaNpdesIdKey, entities.EpaPwsidKey,
    entities.EpaOrisplKey, entities.EpaFifraRegNoKey, entities.EpaGhgrpIdKey, entities.EpaSemsSiteIdKey,
):
    assert epa_cls.scheme in entities.NON_MERGE_KEY_SYSTEMS
    example = entities.load_definition(epa_cls.scheme)["examples"][0]
    assert epa_cls.parse(example).canonical_id == example
assert entities.StateCharterIdKey.parse("US-CT|0001234").charter_number == "0001234"
assert entities.NassAkAgAreaKey.parse("02010").area_name == "Aleutian Islands"
assert entities.NassPrAgRegionKey.parse("72001").region_name == "Utuado"
assert entities.OshaActivityNrKey.parse("11494119").canonical_id == "11494119"
assert entities.WhdCaseIdKey.parse("1428484").canonical_id == "1428484"
assert entities.OflcCaseNumberKey.parse("G-100-12345-123456").canonical_id == "G-100-12345-123456"
assert entities.NlrbCaseNumberKey.parse("01-CA-315875").canonical_id == "01-CA-315875"
assert entities.OlmsFileNumberKey.parse("000-197").canonical_id == "000-197"
assert "nlrb-case-number" in entities.NON_MERGE_KEY_SYSTEMS
assert entities.FsisEstNumberKey.parse("M17D+P7613+V17D").grants == ("M17D", "P7613", "V17D")
for usda_cls in (entities.NassAkAgAreaKey, entities.NassPrAgRegionKey, entities.FsisEstNumberKey):
    assert not hasattr(usda_cls, "uri")
    assert not hasattr(usda_cls, "from_slug")
bridge = entities.RegulatoryLegislativeBridgeKey.parse("ACF-2026-0595:119-hr-1:subject_reference")
assert bridge.uri.endswith("ACF-2026-0595:119-hr-1:subject_reference")

copies = entities.sync_definitions_to("synced")
assert tuple(path.stem for path in copies) == entities.EXPECTED_DEFINITION_NAMES
for path in copies:
    assert path.read_bytes() == entities.definition_path(path.stem).read_bytes()

key = entities.FederalRegisterDocKey.parse("96-32865", publication_date="1996-12-27")
assert (key.canonical_id, key.publication_date) == ("96-32865", "1996-12-27")
assert key.uri == "urn:rkaf:us:frdoc-legacy:96-32865:1996-12-27"
assert key.product_uri == "urn:federalregister:document:96-32865:1996-12-27"
for day in ("2010-01-06", "2010-12-10"):
    key = entities.FederalRegisterDocKey.parse("2010-31094", publication_date=day)
    assert (key.canonical_id, key.publication_date) == ("2010-31094", day)
    assert key.is_refused_collision and key.minted_uri is None
    for attribute in ("uri", "product_uri"):
        try:
            getattr(key, attribute)
        except entities.KeyErrorDiagnostic as error:
            assert error.code == "KEY-FRDOC-COLLISION"
        else:
            raise AssertionError(attribute)
""",
        ],
        cwd=tmp_path,
        env={**env, "PYTHONPATH": str(site_packages)},
        check=True,
    )


def _refspec_props(definition: dict, prop: str) -> list[str]:
    return [
        p["value"]
        for p in definition.get("customProperties", ())
        if p.get("vendor") == "refspec" and p.get("property") == prop
    ]


def test_identifier_scheme_registry_fields() -> None:
    """Every identifier definition states its multiplicity; attributes state none.

    `once_per_entity` marks the merge-safe keys (an entity holds at most one
    current value and a value names at most one entity); `multiple` marks the
    schemes the merge guards must never treat as sufficient on their own.
    """
    definitions = load_all_definitions()
    for name, definition in definitions.items():
        kinds = [
            p["value"]
            for p in definition.get("customProperties", ())
            if p.get("vendor") == "ddk" and p.get("property") == "conceptKind"
        ]
        multiplicity = _refspec_props(definition, "multiplicity")
        if kinds == ["identifier"]:
            assert len(multiplicity) == 1 and multiplicity[0] in {"once_per_entity", "multiple"}, name
        else:
            assert kinds == ["attribute"] and not multiplicity, name
        for resolver in _refspec_props(definition, "resolver"):
            assert resolver.startswith("https://") and "$1" in resolver, name

    # The merge-guard anchors the design review named, pinned explicitly.
    for safe in (
        "bioguide-id",
        "cd-118",
        "cd-119",
        "cd-120",
        "cms-pac-id",
        "congressional-institution-id",
        "county-fips-2020",
        "county-fips-2022",
        "courtlistener-docket-id",
        "courtlistener-person-id",
        "fara-reg-id",
        "fcc-frn",
        "fjc-nid",
        "gov-unit-id",
        "ipeds-unitid",
        "lei",
        "nass-ak-ag-area",
        "nass-pr-ag-region",
        "npi",
        "ocd-division-id",
        "ocd-organization-id",
        "ocd-person-id",
        "ofac-uid",
        "pacer-pcl-court-id",
        "scdb-justice-id",
        "sec-adv-file-number",
        "sec-cik",
        "sec-crd-number",
        "sldl",
        "sldu",
        "state-abbr",
        "state-charter-id",
        "state-fips",
        "thomas-committee-id",
        "uei",
        "wikidata-qid",
        "zcta5",
    ):
        assert _refspec_props(definitions[safe], "multiplicity") == ["once_per_entity"], safe
    # Phase 2 evidence: LDA House IDs collide upstream (ss-cx8b); Bioguide re-issues
    # retired IDs (ss-azfz); ICPSR changes on party switch; page titles rename;
    # LDA lobbyist IDs repeat across filings and Senate nominations are event-keys (REF-086);
    # CT towns span two 10-digit COUSUB GEOIDs across legacy counties and 2022+ Planning Regions.
    for unsafe in (
        "ballotpedia-title",
        "bioguide-previous-id",
        "census-cog-id",
        "cms-ccn",
        "ct-town-fips",
        "ct-witness-appearance-key",
        "dotgov-domain",
        "ein",
        "epa-frs-id",
        "epa-tri-facility-id",
        "fec-candidate-id",
        "federal-hierarchy-org-id",
        "federal-register-document-number",
        "fpds-agency-code",
        "fsis-est-number",
        "gleif-ra-entity-id",
        "house-committee-code",
        "house-history-id",
        "icpsr-id",
        "iso-bic",
        "iso-mic",
        "lcnaf-id",
        "lda-client-id",
        "lda-lobbyist-id",
        "lda-registrant-id",
        "omb-agency-bureau-code",
        "sam-exclusion-id",
        "sec-series-id",
        "senate-nomination-id",
        "wikipedia-title",
    ):
        assert _refspec_props(definitions[unsafe], "multiplicity") == ["multiple"], unsafe
    # The schemes whose values are reused or shared say so.
    for noted in (
        "ballotpedia-title",
        "bioguide-id",
        "bioguide-previous-id",
        "cd-118",
        "cd-119",
        "cd-120",
        "census-cog-id",
        "cms-ccn",
        "cms-pac-id",
        "congressional-institution-id",
        "county-fips-2020",
        "county-fips-2022",
        "courtlistener-docket-id",
        "courtlistener-person-id",
        "ct-town-fips",
        "ct-witness-appearance-key",
        "dotgov-domain",
        "ein",
        "epa-frs-id",
        "epa-tri-facility-id",
        "fara-reg-id",
        "fcc-frn",
        "federal-hierarchy-org-id",
        "fjc-court-id",
        "fjc-nid",
        "fsis-est-number",
        "gleif-ra-entity-id",
        "house-committee-code",
        "icpsr-id",
        "ipeds-unitid",
        "iso-bic",
        "iso-mic",
        "lcnaf-id",
        "lda-client-id",
        "lda-lobbyist-id",
        "lda-registrant-id",
        "nass-ak-ag-area",
        "nass-pr-ag-region",
        "ocd-division-id",
        "ocd-organization-id",
        "ocd-person-id",
        "ofac-uid",
        "sam-exclusion-id",
        "scdb-justice-id",
        "sec-adv-file-number",
        "sec-crd-number",
        "senate-nomination-id",
        "sldl",
        "sldu",
        "state-abbr",
        "state-charter-id",
        "state-fips",
        "uei",
        "wikipedia-title",
        "zcta5",
    ):
        assert _refspec_props(definitions[noted], "usageNote"), noted

    # Ratified ADJUDICATION D8 Amendment (2026-12-23): lda-registrant-id stays multiple and names all 4 House collisions.
    lda_reg_note, = _refspec_props(definitions["lda-registrant-id"], "usageNote")
    for token in ("37155", "39431", "39636", "40030", "2026-12-23", "ADJUDICATION D8 Amendment"):
        assert token in lda_reg_note, token


def test_fiscal_codes_are_namespaced_and_shared_codes_are_attributes() -> None:
    """GB1 (REF-083): CGAC, FREC, OMB agency and Treasury codes are shared department-level codes,
    so they are attributes, never merge keys; every fiscal code says to store it namespaced,
    because a bare 3-digit value collides across lists (EPA is OMB 020 and CGAC 068; CGAC 020 is Treasury)."""

    definitions = load_all_definitions()
    attributes = ("cgac", "frec", "omb-agency-code", "treasury-agency-code", "fjc-court-id")
    for name in attributes:
        assert [p["value"] for p in definitions[name]["customProperties"] if p["property"] == "conceptKind"] == [
            "attribute"
        ]
    for name in (
        "cgac",
        "frec",
        "omb-agency-code",
        "treasury-agency-code",
        "fpds-agency-code",
        "omb-agency-bureau-code",
    ):
        (note,) = _refspec_props(definitions[name], "usageNote")
        assert "never store a bare code" in note and "urn:ref:" in note, name
    same_digits = re.compile(definitions["cgac"]["logicalTypeOptions"]["pattern"])
    assert same_digits.fullmatch("020") and re.fullmatch(
        definitions["omb-agency-code"]["logicalTypeOptions"]["pattern"], "020"
    )


def test_house_committee_code_admits_published_lcnaf_system_codes() -> None:
    """congress.gov publishes 95 defunct committees with their LCNAF id as systemCode (GOV-B, G1 4a): the
    grammar admits them as published, and every such code is also a valid lcnaf-id; thomas ids stay out."""

    code = re.compile(load_definition("house-committee-code")["logicalTypeOptions"]["pattern"])
    lcnaf = re.compile(load_definition("lcnaf-id")["logicalTypeOptions"]["pattern"])
    for value in ("hsju00", "hlvc00", "htzt00", "sp2k00", "n81038422", "n88030116", "nb2015015976"):
        assert code.fullmatch(value), value
    for value in ("n81038422", "n88030116"):
        assert lcnaf.fullmatch(value)
    for value in ("HSAG15", "hsag", "hsju0", "x81038422", "n8103842"):
        assert not code.fullmatch(value), value


def test_bioguide_pattern_is_a_superset_of_wikidata_p1157_constraint() -> None:
    """Our structural grammar accepts every P1157-conformant value.

    P1157's format constraint, captured 2026-12-04 from
    Special:EntityData/P1157.json (retained in the research artifacts as
    downloads/wikidata-P1157-entitydata-2026-12-04.json), is the data-derived
    `[A-Z]00[01]\\d{3}`. Ours is `[A-Z][0-9]{6}`: looser on digits 2-4 on
    purpose, so a hypothetical 2,000th member under one letter still parses.
    The superset claim is over ASCII values (all real P1157 values are ASCII);
    re.ASCII keeps Python's \\d from admitting Unicode digits our [0-9] rejects.
    """
    p1157_constraint = re.compile(r"[A-Z]00[01]\d{3}", re.ASCII)
    ours = re.compile(BIOGUIDE_DEFINITION["logicalTypeOptions"]["pattern"])
    samples = [
        f"{letter}00{fourth}{tail:03d}" for letter in ("A", "M", "Z") for fourth in (0, 1) for tail in (0, 1, 197, 999)
    ]
    for value in samples:
        assert p1157_constraint.fullmatch(value)
        assert ours.fullmatch(value), value
    # And the deliberate divergence: structurally valid, beyond today's data.
    assert ours.fullmatch("B002000") and not p1157_constraint.fullmatch("B002000")


def test_ref086_person_scheme_patterns_match_identically_in_duckdb_re2_and_python() -> None:
    """All four REF-086 scheme regexes compile cleanly in DuckDB RE2 and agree with Python re."""
    import duckdb

    cases = {
        "org-id": (
            [
                "org:3m-company",
                "org:550e8400-e29b-41d4-a716-446655440000",
                "ref_org:0123456789abcdef",
                "ref_org:abc-123",
            ],
            [
                "",
                "org:",
                "ref_org:",
                "person:abc",
                "ref_person:0123456789abcdef",
                "org:BAD",
                "ref_org:bad_id",
            ],
        ),
        "person-id": (
            [
                "person:nancy-pelosi",
                "person:550e8400-e29b-41d4-a716-446655440000",
                "ref_person:0123456789abcdef",
                "ref_person:abc-123",
            ],
            [
                "",
                "person:",
                "ref_person:",
                "org:epa",
                "ref_org:0123456789abcdef",
                "person:BAD",
                "ref_person:bad_id",
            ],
        ),
        "lda-lobbyist-id": (
            ["1", "15922", "156021"],
            ["", "0", "01", "-1", " 1", "1 ", "1\n", "12a", "١٢٣"],
        ),
        "courtlistener-person-id": (
            ["1", "1492", "8543", "16242"],
            ["", "0", "01492", "-5", " 1492", "1492 ", "1492\n", "person:1492"],
        ),
        "scdb-justice-id": (
            ["1", "3", "9", "63", "75", "78", "111", "118"],
            ["", "0", "-99", "01", " 118", "118 ", "118\n", "KBJackson"],
        ),
        "senate-nomination-id": (
            ["108-pn-1", "108-pn-1019-1", "117-pn-1783", "119-pn-730-68"],
            [
                "",
                "117-PN-1783",
                " 117-pn-1783",
                "117-pn-1783 ",
                "117-pn-1783\n",
                "0-pn-1",
                "117-pn-0",
                "117-pn-01",
                "117-pn-1-0",
                "117-pn-1-00",
                "117-pn-1-01",
                "PN1783",
                "117-hr-1",
            ],
        ),
    }
    con = duckdb.connect()
    try:
        for name, (positives, negatives) in cases.items():
            pattern = load_definition(name)["logicalTypeOptions"]["pattern"]
            compiled = re.compile(pattern)
            for value in positives:
                py_hit = bool(compiled.fullmatch(value))
                re2_hit = bool(con.execute("SELECT regexp_full_match(?, ?)", [value, pattern]).fetchone()[0])
                assert py_hit is True and re2_hit is True, (name, value)
            for value in negatives:
                py_hit = bool(compiled.fullmatch(value))
                re2_hit = bool(con.execute("SELECT regexp_full_match(?, ?)", [value, pattern]).fetchone()[0])
                assert py_hit is False and re2_hit is False, (name, value)
    finally:
        con.close()


def test_wave2_scheme_patterns_match_identically_in_duckdb_re2_and_python() -> None:
    """All four Wave 2 scheme regexes compile cleanly in DuckDB RE2 and agree with Python re."""
    import duckdb

    congress_fx = json.loads((FIXTURES / "congressional-institution-ids-sample.json").read_bytes())
    fara_fx = json.loads((FIXTURES / "fara-reg-ids-sample.json").read_bytes())
    ofac_fx = json.loads((FIXTURES / "ofac-uids-sample.json").read_bytes())
    sam_excl_fx = json.loads((FIXTURES / "sam-exclusion-ids-sample.json").read_bytes())

    cases = {
        "congressional-institution-id": (
            list(congress_fx["valid_ids"].keys()),
            list(congress_fx["invalid_examples"]),
        ),
        "fara-reg-id": (
            list(fara_fx["valid_ids"].values()),
            list(fara_fx["invalid_ids"]),
        ),
        "ofac-uid": (
            list(ofac_fx["valid_ids"].values()),
            list(ofac_fx["invalid_ids"]),
        ),
        "sam-exclusion-id": (
            list(sam_excl_fx["valid_ids"].values()),
            list(sam_excl_fx["invalid_ids"]),
        ),
    }
    con = duckdb.connect()
    try:
        for name, (positives, negatives) in cases.items():
            pattern = load_definition(name)["logicalTypeOptions"]["pattern"]
            compiled = re.compile(pattern)
            for value in positives:
                py_hit = bool(compiled.fullmatch(value))
                re2_hit = bool(con.execute("SELECT regexp_full_match(?, ?)", [value, pattern]).fetchone()[0])
                assert py_hit is True and re2_hit is True, (name, value)
            for value in negatives:
                py_hit = bool(compiled.fullmatch(value))
                re2_hit = bool(con.execute("SELECT regexp_full_match(?, ?)", [value, pattern]).fetchone()[0])
                assert py_hit is False and re2_hit is False, (name, value)
    finally:
        con.close()


def test_wave3_scheme_patterns_match_identically_in_duckdb_re2_and_python() -> None:
    """All 13 Wave 3 scheme regexes compile cleanly in DuckDB RE2 and agree with Python re."""
    import duckdb

    fixture_map = {
        "cms-pac-id": "cms-pac-ids-sample.json",
        "cms-ccn": "cms-ccns-sample.json",
        "gleif-ra-entity-id": "gleif-ra-entity-ids-sample.json",
        "iso-bic": "iso-bics-sample.json",
        "iso-mic": "iso-mics-sample.json",
        "sec-crd-number": "sec-crd-numbers-sample.json",
        "sec-adv-file-number": "sec-adv-file-numbers-sample.json",
        "dotgov-domain": "dotgov-domains-sample.json",
        "ocd-person-id": "ocd-person-ids-sample.json",
        "ocd-organization-id": "ocd-organization-ids-sample.json",
        "fcc-frn": "fcc-frns-sample.json",
        "epa-frs-id": "epa-frs-ids-sample.json",
        "epa-tri-facility-id": "epa-tri-facility-ids-sample.json",
    }
    con = duckdb.connect()
    try:
        for name, fixture_name in fixture_map.items():
            fx = json.loads((FIXTURES / fixture_name).read_bytes())
            pattern = load_definition(name)["logicalTypeOptions"]["pattern"]
            compiled = re.compile(pattern)
            for value in fx["valid_ids"].values():
                py_hit = bool(compiled.fullmatch(value))
                re2_hit = bool(con.execute("SELECT regexp_full_match(?, ?)", [value, pattern]).fetchone()[0])
                assert py_hit is True and re2_hit is True, (name, value)
            for value in fx["invalid_ids"]:
                py_hit = bool(compiled.fullmatch(value))
                re2_hit = bool(con.execute("SELECT regexp_full_match(?, ?)", [value, pattern]).fetchone()[0])
                assert py_hit is False and re2_hit is False, (name, value)
    finally:
        con.close()


def test_wave4_scheme_patterns_match_identically_in_duckdb_re2_and_python() -> None:
    """Wave 4 state-charter-id regex compiles cleanly in DuckDB RE2 and agrees with Python re."""
    import duckdb

    fx = json.loads((FIXTURES / "state-charter-ids-sample.json").read_bytes())
    pattern = load_definition("state-charter-id")["logicalTypeOptions"]["pattern"]
    compiled = re.compile(pattern)
    con = duckdb.connect()
    try:
        for value in fx["valid_ids"].values():
            py_hit = bool(compiled.fullmatch(value))
            re2_hit = bool(con.execute("SELECT regexp_full_match(?, ?)", [value, pattern]).fetchone()[0])
            assert py_hit is True and re2_hit is True, value
        for value in fx["invalid_ids"]:
            py_hit = bool(compiled.fullmatch(value))
            re2_hit = bool(con.execute("SELECT regexp_full_match(?, ?)", [value, pattern]).fetchone()[0])
            assert py_hit is False and re2_hit is False, value
        for key_name, value in fx["parser_semantic_rejections"].items():
            if key_name == "note":
                continue
            py_hit = bool(compiled.fullmatch(value))
            re2_hit = bool(con.execute("SELECT regexp_full_match(?, ?)", [value, pattern]).fetchone()[0])
            assert py_hit is True and re2_hit is True, value
    finally:
        con.close()


def test_epa_tri_w_pos5_trifd_duckdb_re2_parity() -> None:
    """Post-2009 EPA TRI-MEweb 'W'-at-position-5 TRIFDs match identically in Python re and DuckDB RE2."""
    import duckdb

    pattern = load_definition("epa-tri-facility-id")["logicalTypeOptions"]["pattern"]
    assert pattern == "^[0-9]{4}[0-9A-Z][A-Z0-9]{10}$"
    compiled = re.compile(pattern)
    con = duckdb.connect()
    try:
        for valid in ("0096WMLNSDCALLE", "3131WLDCST881HD", "77536DXNLL2401S"):
            assert bool(compiled.fullmatch(valid)) is True
            assert bool(con.execute("SELECT regexp_full_match(?, ?)", [valid, pattern]).fetchone()[0]) is True
        for invalid in ("0096wMLNSDCALLE", "009W0MLNSDCALLE", "ABCDE1234567890"):
            assert bool(compiled.fullmatch(invalid)) is False
            assert bool(con.execute("SELECT regexp_full_match(?, ?)", [invalid, pattern]).fetchone()[0]) is False
    finally:
        con.close()


def test_civic_geography_and_court_patterns_match_identically_in_duckdb_re2_and_python() -> None:
    """Civic geography and CourtListener regexes agree between DuckDB RE2 and Python re."""
    import duckdb

    cases = {
        "gov-unit-id": (
            ["gov_unit:0123456789abcdef"],
            ["gov_unit:0123456789ABCDEF", "gov_unit:0123456789abcde", "org:0123456789abcdef"],
        ),
        "state-abbr": (
            ["AL", "CA", "CT", "DC", "PR", "FM", "AA"],
            ["", "al", "Ca", " CA", "CA ", "CA\n", "USA", "12", "C1", "ΑΒ"],
        ),
        "state-fips": (
            ["01", "09", "48", "72", "78"],
            ["", "1", "9", "001", " 01", "01 ", "01\n", "CA", "١٢"],
        ),
        "county-fips-2020": (
            ["01001", "09001", "09015", "46113", "48201", "51515"],
            ["", "1001", "010010", " 01001", "01001 ", "01001\n", "0100a", "٠١٠٠١"],
        ),
        "county-fips-2022": (
            ["01001", "09110", "09190", "46102", "48201", "51019"],
            ["", "1001", "091100", " 09110", "09110 ", "09110\n", "0911a", "٠٩١١٠"],
        ),
        "ct-town-fips": (
            ["0900104720", "0901588190", "0911001080", "0919086370"],
            ["", "900104720", "0100104720", "090010472", "09001047200", " 0900104720", "0900104720\n", "٠٩٠٠١٠٤٧٢٠"],
        ),
        "cd-118": (
            ["0101", "0200", "0902", "1198", "17ZZ", "33ZZ", "7298"],
            ["", "902", "01", "17zz", "09Zz", " 0101", "0101 ", "0101\n", "01010", "01AA", "٠١٠١"],
        ),
        "cd-119": (
            ["0102", "0200", "0902", "1198", "09ZZ", "17ZZ", "7298"],
            ["", "902", "01", "17zz", " 0102", "0102 ", "01020", "01AA", "٠١٠٢"],
        ),
        "cd-120": (
            ["0102", "0200", "0902", "1198", "09ZZ", "17ZZ", "7298"],
            ["", "902", "01", "17zz", " 0102", "0102 ", "01020", "01AA", "٠١٠٢"],
        ),
        "sldu": (
            ["01001", "0200A", "25D40", "50CHN"],
            ["00A", "0200U", "25D00", "50A-1", "09ZZZ", "２５D01"],
        ),
        "sldl": (
            ["01001", "2401C", "2701A", "50A-1", "50C25", "50YO2"],
            ["0A", "50-A1", "50a-1", "50A-0", "50A-B", "50C26", "55ZZZ", "2701C"],
        ),
        "census-cog-id": (
            ["01100100100000", "090000226350"],
            ["011001001", "01100100100001", "09000022635", "016001100001", "０10000226085"],
        ),
        "zcta5": (
            ["00601", "01001", "20746", "99501"],
            ["", "601", "1001", "20746-1234", " 20746", "20746 ", "20746\n", "2074X", "٢٠٧٤٦"],
        ),
        "ocd-division-id": (
            [
                "ocd-division/country:us",
                "ocd-division/country:us/state:vt",
                "ocd-division/country:us/district:dc",
                "ocd-division/country:us/state:al/cd:2",
                "ocd-division/country:us/state:ak/cd:at-large",
                "ocd-division/country:us/state:ca/county:los_angeles",
                "ocd-division/country:us/state:ma/place:st._john~test",
                "ocd-division/country:us/state:ny/place:new_york/council_district:36",
                "ocd-division/country:us/state:wa/sub-precinct:12",
            ],
            [
                "",
                "ocd-jurisdiction/country:us/state:al/government",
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
            ],
        ),
        "courtlistener-court-id": (
            ["nmd", "txctapp13A", "txctapp13B", "A-1", "a" * 32],
            ["", "-nmd", "txctapp13_A", "txctapp13/A", "a" * 33, "nmd\n"],
        ),
        "courtlistener-docket-id": (
            ["1", "1001069", "73613631"],
            ["", "0", "01", "073613631", "-1", "+1", " 1", "1 ", "1\n", "1.0", "1a", "ACF-2026-0595", "١٢"],
        ),
    }
    con = duckdb.connect()
    try:
        for name, (positives, negatives) in cases.items():
            pattern = load_definition(name)["logicalTypeOptions"]["pattern"]
            compiled = re.compile(pattern)
            for value in positives:
                py_hit = bool(compiled.fullmatch(value))
                re2_hit = bool(con.execute("SELECT regexp_full_match(?, ?)", [value, pattern]).fetchone()[0])
                assert py_hit is True and re2_hit is True, (name, value)
            for value in negatives:
                py_hit = bool(compiled.fullmatch(value))
                re2_hit = bool(con.execute("SELECT regexp_full_match(?, ?)", [value, pattern]).fetchone()[0])
                assert py_hit is False and re2_hit is False, (name, value)
    finally:
        con.close()


def test_census_geography_and_docket_definitions_authorities_and_ring_isolation() -> None:
    """Census-backed definitions link census_geo_codes authorities and carry zero bulk rows (REF-030)."""
    from refspec.spicyentities import CENSUS_GEOID_GUIDANCE_URL, CENSUS_TIGER_GEOGRAPHY_AUTHORITY_URI

    census_geoid_schemes = (
        "state-fips",
        "county-fips-2020",
        "county-fips-2022",
        "ct-town-fips",
        "cd-118",
        "cd-119",
        "cd-120",
        "sldu",
        "sldl",
        "zcta5",
    )
    for stem in census_geoid_schemes:
        defn = load_definition(stem)
        urls = {entry["url"] for entry in defn["authoritativeDefinitions"]}
        assert CENSUS_GEOID_GUIDANCE_URL in urls, stem
        assert len(defn["examples"]) <= 6, stem
    ct_urls = {entry["url"] for entry in load_definition("ct-town-fips")["authoritativeDefinitions"]}
    assert CENSUS_TIGER_GEOGRAPHY_AUTHORITY_URI in ct_urls

    cd120_urls = {entry["url"] for entry in load_definition("cd-120")["authoritativeDefinitions"]}
    assert (
        "https://www2.census.gov/programs-surveys/decennial/rdo/mapping-files/2027/120-congressional-district-befs/"
        in cd120_urls
    )
    assert all("120th-congressional-district-files.html" not in url for url in cd120_urls)

    ocd_urls = {entry["url"] for entry in load_definition("ocd-division-id")["authoritativeDefinitions"]}
    assert "https://open-civic-data.readthedocs.io/en/latest/data/division.html" in ocd_urls
    assert "https://open-civic-data.readthedocs.io/en/latest/proposals/0002.html" in ocd_urls
    assert all("docs.opencivicdata.org" not in url for url in ocd_urls)

    docket_defn = load_definition("courtlistener-docket-id")
    assert _refspec_props(docket_defn, "resolver") == ["https://www.courtlistener.com/docket/$1/"]
    docket_note = " ".join(_refspec_props(docket_defn, "usageNote"))
    assert "insufficient" in docket_note and "court_docket_groups" in docket_note

    state_note = " ".join(_refspec_props(load_definition("state-abbr"), "usageNote"))
    assert "ANSI/ISO" in state_note and "USPS Pub 28" in state_note
    zcta_note = " ".join(_refspec_props(load_definition("zcta5"), "usageNote"))
    assert "unique single-organization ZIP" in zcta_note


def test_usda_scheme_patterns_match_identically_in_duckdb_re2_and_python() -> None:
    """All three USDA scheme regexes are RE2-clean, agree between DuckDB RE2 and Python re, and isolate NASS geo."""
    import duckdb

    fixture_map = {
        "nass-ak-ag-area": "nass-ak-ag-areas-sample.json",
        "nass-pr-ag-region": "nass-pr-ag-regions-sample.json",
        "fsis-est-number": "fsis-est-numbers-sample.json",
    }
    con = duckdb.connect()
    try:
        for name, fixture_name in fixture_map.items():
            fx = json.loads((FIXTURES / fixture_name).read_bytes())
            defn = load_definition(name)
            pattern = defn["logicalTypeOptions"]["pattern"]
            # RE2-clean guard: no shorthand classes or lookarounds.
            for forbidden in ("\\d", "\\w", "\\s", "(?=", "(?!", "(?<=", "(?<!"):
                assert forbidden not in pattern, (name, forbidden)
            compiled = re.compile(pattern)
            for value in fx["valid_ids"].values():
                py_hit = bool(compiled.fullmatch(value))
                re2_hit = bool(con.execute("SELECT regexp_full_match(?, ?)", [value, pattern]).fetchone()[0])
                assert py_hit is True and re2_hit is True, (name, value)
            for value in fx["invalid_ids"]:
                py_hit = bool(compiled.fullmatch(value))
                re2_hit = bool(con.execute("SELECT regexp_full_match(?, ?)", [value, pattern]).fetchone()[0])
                assert py_hit is False and re2_hit is False, (name, value)
    finally:
        con.close()

    # Zero concept URN collisions with Census county definitions or us-counties.
    census_county_concepts = {
        definition_concept_urn(load_definition("county-fips-2020")),
        definition_concept_urn(load_definition("county-fips-2022")),
        "urn:ddk:geography:concept:county-geoid",
        "urn:ddk:geography:concept:us-counties",
    }
    for stem in ("nass-ak-ag-area", "nass-pr-ag-region", "fsis-est-number"):
        defn = load_definition(stem)
        concept = definition_concept_urn(defn)
        assert concept == f"urn:ddk:usda:concept:{stem}"
        assert concept not in census_county_concepts

    ak_note = " ".join(_refspec_props(load_definition("nass-ak-ag-area"), "usageNote"))
    assert "02010" in ak_note and "02020" in ak_note and "02170" in ak_note
    assert "county-fips-2020" in ak_note and "county-fips-2022" in ak_note
    pr_note = " ".join(_refspec_props(load_definition("nass-pr-ag-region"), "usageNote"))
    assert "Utuado" in pr_note and "Adjuntas" in pr_note and "Aguadilla" in pr_note and "us-counties" in pr_note
    fsis_note = " ".join(_refspec_props(load_definition("fsis-est-number"), "usageNote"))
    assert "NON_MERGE_KEY_SYSTEMS" in fsis_note and "M1234+P1234" in fsis_note
