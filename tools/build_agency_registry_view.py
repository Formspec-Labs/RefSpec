"""Seal the agency registry view (REF-072; schema 1.5 by REF-081, 1.6 by REF-083, 1.7 by REF-084): the one agency pin SpicyRegs and congressional-tech read.

Builds ``agency-registry-2026-09-26`` -- FR batches 1 and 2, the succession batch, and alias batches 1 and 2 -- from the five pinned agency rosters and seals it with
``seal_agency_registry_view()``: the four asserted tables (bridges, events,
non-emissions, aliases), the derived current successors and organizations (all
472 pinned FR agencies), REF-038's projection and abstentions, and their
manifest. The manifest's sha256 is the pin a consumer
vendors the view by; ``--check`` rebuilds the view in a scratch directory and
refuses a manifest that is not the pinned one, and ``--verify`` checks a view
already on disk against a pin and against the release rebuilt here.
"""

from __future__ import annotations

import argparse
import tempfile
from pathlib import Path

from refspec.atlas import v3_registry_alignments_entity as entity
from refspec.atlas.parquet_view import (
    AGENCY_REGISTRY_VIEW_SCHEMA_VERSION,
    _read_agency_registry_manifest,
    seal_agency_registry_view,
    verify_agency_registry_view,
)
from refspec.atlas.v3_registry_rosters import load_agency_roster_refresh
from refspec.atlas.v3_source_data import RegistryMappingRelease, RegistryRelease
from refspec.registry.infrastructure.artifact_serialization import canonical_json_bytes, sha256_digest

try:
    from tools import analyze_agency_roster_identifiers as census
except ImportError:  # Direct execution places tools/ on sys.path.
    import analyze_agency_roster_identifiers as census

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "output" / "agency-registry-view"
# The sealed view the design note names (plans/agency-registry-design.md section 8).
LEGACY_1_4_MANIFEST_SHA256 = "sha256:c89935debe320e35aaf748ea0519457c1618b49e13d79ddb33cbc30051b5a118"

# REF-081's standalone View 1.5 and REF-083's View 1.6, kept verifiable beside 1.7.
LEGACY_1_5_MANIFEST_SHA256 = "sha256:af8fefebc786f04c33ac4b19229e64be74cbb35f8331297790013e4be700b823"
LEGACY_1_6_MANIFEST_SHA256 = "sha256:82fc41f5fec7527d7c8a2e60909f69fd7030d049643623035c184268f300e40e"
VIEW_MANIFEST_SHA256 = "sha256:999a68abff9dce2d5f1c91088166c0dedbc9ae0488e16c54fa14642ee115b036"
LEGACY_1_7_MANIFEST_SHA256 = "sha256:e7e58a2263847dc11a09f7c787d10792058fa9a2a273f53b9c96563a4d427ade"
PINS = {
    "1.4": LEGACY_1_4_MANIFEST_SHA256,
    "1.5": LEGACY_1_5_MANIFEST_SHA256,
    "1.6": LEGACY_1_6_MANIFEST_SHA256,
    "1.7": LEGACY_1_7_MANIFEST_SHA256,
    AGENCY_REGISTRY_VIEW_SCHEMA_VERSION: VIEW_MANIFEST_SHA256,
}
#: The views that read the two rosters recaptured 2026-12-05 beside REF-038's five.
REFRESHED_VERSIONS = frozenset({"1.6", "1.7", "1.8"})


def load_rosters(schema_version: str = AGENCY_REGISTRY_VIEW_SCHEMA_VERSION) -> tuple[RegistryRelease, ...]:
    """REF-038's five pinned rosters, and for 1.6 onward the two refreshed rosters beside them."""

    rosters = census.load_five_agency_rosters(ROOT)
    return (*rosters, *load_agency_roster_refresh(ROOT)) if schema_version in REFRESHED_VERSIONS else rosters


def build_release(
    rosters: tuple[RegistryRelease, ...] | None = None, *, schema_version: str = AGENCY_REGISTRY_VIEW_SCHEMA_VERSION,
) -> RegistryMappingRelease:
    """The agency-registry release a schema version is sealed from, rebuilt from the pinned rosters."""

    return entity.load_agency_registry_mapping_release(
        rosters or load_rosters(schema_version),
        entity.agency_registry_batches(
            include_fr_batch_2=schema_version in {"1.5", "1.6"},
            include_view_1_6=schema_version == "1.6",
            include_view_1_7=schema_version in {"1.7", "1.8"},
        ),
    )


def build_view(
    output: Path,
    *,
    schema_version: str = AGENCY_REGISTRY_VIEW_SCHEMA_VERSION,
    deep_verify: bool = False,
) -> str:
    """Seal the view at ``output`` and return its manifest's sha256."""

    rosters = load_rosters(schema_version)
    release = build_release(rosters, schema_version=schema_version)
    manifest = seal_agency_registry_view(
        output, release, rosters, schema_version=schema_version, deep_verify=deep_verify
    )
    return sha256_digest(canonical_json_bytes(manifest))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="directory to seal the view into")
    parser.add_argument("--schema-version", choices=tuple(PINS),
                        default=AGENCY_REGISTRY_VIEW_SCHEMA_VERSION, help="select the legacy or current view to build")
    parser.add_argument("--check", action="store_true", help="rebuild in a scratch directory and compare the pin")
    parser.add_argument("--verify", type=Path, help="verify the view in this directory against the release")
    parser.add_argument("--expected-manifest-sha256", help="the pin --verify checks the view's manifest against")
    parser.add_argument(
        "--deep-verify",
        "--audit",
        dest="deep_verify",
        action="store_true",
        help="re-read, rebuild, and diff every written Parquet row before promoting the sealed view",
    )
    args = parser.parse_args(argv)
    if args.verify is not None:
        if not args.expected_manifest_sha256:
            parser.error("--verify needs --expected-manifest-sha256")
        manifest = _read_agency_registry_manifest(args.verify, args.expected_manifest_sha256)
        version = str(manifest.get("schemaVersion"))
        rosters = load_rosters(version)
        verify_agency_registry_view(
            args.verify,
            expected_manifest_digest=args.expected_manifest_sha256,
            release=build_release(rosters, schema_version=version),
            rosters=rosters,
        )
        print(f"agency registry view is its release's: {args.expected_manifest_sha256}")
        return 0
    if args.check:
        with tempfile.TemporaryDirectory() as scratch:
            digest = build_view(
                Path(scratch) / "view",
                schema_version=args.schema_version,
                deep_verify=args.deep_verify,
            )
        expected = PINS[args.schema_version]
        if digest != expected:
            raise SystemExit(f"agency registry view manifest {digest} is not the pinned {expected}")
        print(f"agency registry view is current: {digest}")
        return 0
    print(build_view(args.output, schema_version=args.schema_version, deep_verify=args.deep_verify))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
