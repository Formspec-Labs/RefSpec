"""Seal the agency registry view (REF-072, schema 1.5 by REF-081): the one agency pin SpicyRegs and congressional-tech read.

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
from refspec.atlas.parquet_artifact import file_sha256
from refspec.atlas.parquet_view import (
    AGENCY_REGISTRY_VIEW_SCHEMA_VERSION,
    MANIFEST_FILE,
    read_pinned_agency_registry_manifest,
    seal_agency_registry_view,
    verify_agency_registry_view,
)
from refspec.atlas.v3_source_data import RegistryMappingRelease, RegistryRelease

try:
    from tools import analyze_agency_roster_identifiers as census
except ImportError:  # Direct execution places tools/ on sys.path.
    import analyze_agency_roster_identifiers as census

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "output" / "agency-registry-view"
# The sealed view the design note names (plans/agency-registry-design.md section 8).
LEGACY_1_4_MANIFEST_SHA256 = "sha256:c89935debe320e35aaf748ea0519457c1618b49e13d79ddb33cbc30051b5a118"

VIEW_MANIFEST_SHA256 = "sha256:af8fefebc786f04c33ac4b19229e64be74cbb35f8331297790013e4be700b823"


def build_release(rosters: tuple[RegistryRelease, ...] | None = None, *, include_fr_batch_2: bool = True) -> RegistryMappingRelease:
    """The agency-registry release, rebuilt from the five pinned rosters."""

    return entity.load_agency_registry_mapping_release(
        rosters or census.load_five_agency_rosters(ROOT),
        entity.agency_registry_batches(include_fr_batch_2=include_fr_batch_2),
    )


def build_view(output: Path, *, schema_version: str = AGENCY_REGISTRY_VIEW_SCHEMA_VERSION) -> str:
    """Seal the view at ``output`` and return its manifest's sha256."""

    rosters = census.load_five_agency_rosters(ROOT)
    release = build_release(rosters, include_fr_batch_2=schema_version == AGENCY_REGISTRY_VIEW_SCHEMA_VERSION)
    seal_agency_registry_view(output, release, rosters, schema_version=schema_version)
    return file_sha256(output / MANIFEST_FILE)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="directory to seal the view into")
    parser.add_argument("--schema-version", choices=("1.4", AGENCY_REGISTRY_VIEW_SCHEMA_VERSION),
                        default=AGENCY_REGISTRY_VIEW_SCHEMA_VERSION, help="select the legacy or current view to build")
    parser.add_argument("--check", action="store_true", help="rebuild in a scratch directory and compare the pin")
    parser.add_argument("--verify", type=Path, help="verify the view in this directory against the release")
    parser.add_argument("--expected-manifest-sha256", help="the pin --verify checks the view's manifest against")
    args = parser.parse_args(argv)
    if args.verify is not None:
        if not args.expected_manifest_sha256:
            parser.error("--verify needs --expected-manifest-sha256")
        manifest, _ = read_pinned_agency_registry_manifest(
            args.verify, expected_manifest_digest=args.expected_manifest_sha256,
        )
        rosters = census.load_five_agency_rosters(ROOT)
        verify_agency_registry_view(
            args.verify,
            expected_manifest_digest=args.expected_manifest_sha256,
            release=build_release(
                rosters, include_fr_batch_2=manifest["schemaVersion"] == "1.5",
            ),
            rosters=rosters,
        )
        print(f"agency registry view is its release's: {args.expected_manifest_sha256}")
        return 0
    if args.check:
        with tempfile.TemporaryDirectory() as scratch:
            digest = build_view(Path(scratch) / "view", schema_version=args.schema_version)
        expected = LEGACY_1_4_MANIFEST_SHA256 if args.schema_version == "1.4" else VIEW_MANIFEST_SHA256
        if digest != expected:
            raise SystemExit(f"agency registry view manifest {digest} is not the pinned {expected}")
        print(f"agency registry view is current: {digest}")
        return 0
    print(build_view(args.output, schema_version=args.schema_version))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
