.PHONY: qualify-atlas-release fetch-pinned-inputs pinned-inputs-present build-derived build-atlas-umthes build-atlas-agency build-agency-registry-view test-full-atlas seal-distribution verify-distribution-seal generate check-generated lint lint-rdf-strict test test-package test-slow test-json-binding test-atlas-v3 \
	atlas-v3-fixtures contract-dev \
	audit-atlas-v3-source-fidelity audit-registry-inventory audit-registry-real-data \
	release-atlas-federal-register-thesaurus verify-atlas-federal-register-thesaurus \
	determinism-atlas-federal-register-thesaurus benchmark-atlas-shacl-scale \
	stage-atlas-mapping-topology

# Require an explicit builder generation selector for each audit: a default
# silently audits whatever build is on disk (the retired 2026-08-07 ring-audit
# tree did exactly that).
ATLAS_V3_AUDIT_ROOT ?=
ATLAS_V3_AUDIT_SOURCE_ROOT ?= output/registry-real-data-sources
# Space-separated comparison names. Empty means the whole registry. A scoped run
# reports the construction units it left out as not evaluated (scoped out); it
# never counts them covered, and it never marks them failed.
ATLAS_V3_AUDIT_ONLY ?=
# Beside the distribution, never inside it. A distribution validates its own
# membership as a closed set, so a receipt written into that directory makes
# the audited artifact fail its own walk -- which is exactly what happened.
ATLAS_V3_AUDIT_RECEIPT ?= $(ATLAS_V3_AUDIT_ROOT:/=)-source-fidelity-receipt.json

generate:
	python3 tools/generate_model.py
	uv run python tools/generate_crs_source_concept_releases.py --write
	uv run python tools/generate_resource_catalog.py --write
	uv run python tools/generate_atlas_index.py --write
	uv run python tools/generate_atlas_v3_registry_coverage.py --write
	uv run python tools/generate_atlas_v3_registry_descriptors.py --write
# Position mirrors the `--check` line in check-generated. This builder has no
# `--write` flag: writing is what it does unless `--check` is passed.
	uv run python tools/build_registry_source_manifest.py
	uv run --no-project --with-requirements bindings/atlas/3.1/requirements.txt \
		python bindings/atlas/3.1/tools/build_fixtures.py

# The prerequisite first makes the gitignored Atlas 3.0 case tree the one the
# committed `fixtures-receipt.json` pins, so the last step compares the builder
# with the receipt's tree, not with whatever an earlier checkout left on disk
# (which used to fail here as "fixtures differ"); on a warm tree the receipt
# answers in ~0.5s. Four test modules read case directories directly.
check-generated: atlas-v3-fixtures
	python3 tools/generate_model.py --check
	uv run python tools/generate_crs_source_concept_releases.py --check
	uv run python tools/generate_resource_catalog.py --check
	uv run python tools/generate_atlas_index.py --check
	uv run python tools/generate_atlas_v3_registry_coverage.py --check
	uv run python tools/generate_atlas_v3_registry_descriptors.py --check
	uv run python tools/build_registry_source_manifest.py --check
	uv run --no-project --with-requirements bindings/atlas/3.1/requirements.txt \
		python bindings/atlas/3.1/tools/build_fixtures.py --check

# `test-atlas-v3` is deliberately absent. `test-slow` already runs the
# identical command inside
# tests/test_atlas_v3_binding.py::test_atlas_v3_binding_and_sealed_corpus_pass,
# which additionally pins the exact case, schema and descriptor counts the
# bare target only exit-codes. Listing both would run the full corpus
# twice for ~37s each (36.65s measured 2026-08-23, one subprocess run in
# isolation) -- proving the same thing twice. That test is `@pytest.mark.slow`,
# so `test-package`'s `-m "not slow"` does NOT run it -- only `test-slow` (`-m
# slow`, below) does, which is why `test-slow` has to be a prerequisite of
# `test` too, not just `test-package`. (2026-08-23 through 2026-08-31 `test`
# listed only `test-package`, which quietly dropped both the corpus and the
# rest of the slow tier from `make test`; this line and `test-slow` in the
# prerequisite list are the fix.) Keep the standalone `test-atlas-v3` target
# for binding work; do not re-add it to `test`.
# Order matters here beyond taste: `check-generated` materializes the
# gitignored Atlas 3.0 case tree (see that rule), and `test-package` and
# `test-slow` both read it. Make runs these left to right, so a cold checkout
# is healed before pytest collects. The targets that can be run on their own
# take `atlas-v3-fixtures` as a prerequisite so they do not depend on that
# ordering.
test: lint lint-rdf-strict check-generated audit-registry-inventory test-json-binding test-package test-slow

# Make the Atlas 3.0 case tree the one `fixtures-receipt.json` pins. The tree is
# generated and gitignored, so it survives a checkout of another commit; until
# 2026-09-27 this target built it only when `valid/` was missing, and the suite
# at another commit read the old commit's cases. `--materialize` hashes the tree
# on disk once (~0.5s warm) and rebuilds only when that digest is not the
# receipt's (~20s), proving the rebuild against the receipt before replacing
# the tree. Anything that reads `bindings/atlas/3.1/fixtures/valid|invalid`
# should depend on this.
atlas-v3-fixtures:
	uv run --no-project --with-requirements bindings/atlas/3.1/requirements.txt \
		python bindings/atlas/3.1/tools/build_fixtures.py --materialize

# First, because it is the cheapest gate in the pipeline (~1s against ~1.7min).
# The rule set is stated in pyproject.toml and the ruff version is pinned there.
#
# `ruff format --check` is deliberately not wired: 144 of 438 files disagree with
# its style today, so adding it would reformat a third of the tree in exchange
# for no failure class this gate does not already catch. Adopting it later is a
# one-shot reformat commit plus one line here, not a decision to defer forever.
# Puts every pinned input tools/pinned_inputs.json lists under output/, fetched
# from R2 by digest and verified; needs the read-only REFSPEC_R2_* credentials
# only when something is missing. `--check` verifies without downloading.
fetch-pinned-inputs:
	uv run python tools/fetch_pinned_inputs.py

lint:
	uv run ruff check .

# The wire's second reader. Every other RDF gate in this repository is rdflib
# reading what rdflib wrote, which cannot catch a defect rdflib is willing to
# round-trip -- and the oxigraph spike found two such classes in shipped bytes.
# This parses the one RDF artifact in git with pyoxigraph in strict mode, and
# sweeps any distribution named by ATLAS_RDF_STRICT_ROOTS (os.pathsep-separated
# roots, absent by default: distributions are gitignored). Kept beside `lint`
# rather than inside it so `lint` stays the ~1s ruff gate; both run in CI.
lint-rdf-strict:
	uv run python tools/lint_rdf_strict.py

# Fast drift check: does the committed registry manifest still describe the code?
# This is the failure class that silently accumulates as registry modules are added.
audit-registry-inventory:
	uv run python tools/verify_registry_audit.py

# The real-data gate. It runs the suite, claim-export real-data tests included,
# and rejects any registry module whose publisher evidence is unproven.
audit-registry-real-data:
	uv run python tools/verify_registry_audit.py \
		--run-tests --run-all-tests --require-real-data \
		--output research/evidence/registry-real-data-audit-2026-08-03/summary.json

# `-n auto` fans the suite across every core. Verified to produce the exact
# same pass/fail/skip set as a serial run, test id for test id; no test needed
# a serial exemption. Drop the flag to debug -- bare `uv run pytest -q` still
# works and is easier to read when something breaks.
# Wall-clock budget (plans/validation-cost-reset-plan.md check regime and its
# "Budget gate re-spec" open item). Measured twice on a quiet Apple M4 Pro (14
# cores), 2026-08-23, right after the slow-marking pass below moved the
# artifact-reading and corpus tests out of this tier: 124s and 123s
# (123.04s and 122.69s inside pytest). The 60s target was always aspirational
# and was never once measured here, even at this tier's smallest; honestly
# the target is the measured floor, so it moves to 130s -- a few seconds of
# slack over both runs so ordinary noise does not WARN, not a return to an
# unreached number. The old 120s (2x margin) FAIL line was re-measured at
# 112-140s on identical trees and flipped red nondeterministically, so the
# hard FAIL threshold is 240s -- a runaway guard, not a margin on the target.
# Against today's ~123s floor that is already close to 2x headroom (it was
# ~1.17x over the old 205s baseline this tier carried before the slow-marking
# pass), so 240s stays rather than tightens: two quiet-machine runs are not
# the repeated measurement the 112-140s spread came from, and shrinking the
# guard on that little evidence would risk the same nondeterministic flip.
# Every tier reads the pinned inputs (`make fetch-pinned-inputs`). This checks
# presence and size only, so it costs nothing on each run; the fetch is what
# verifies digests, when it places a file.
pinned-inputs-present:
	uv run python tools/fetch_pinned_inputs.py --present

# The tiers are one function, conftest.tier_of, selected with `--tier`
# (REF-071); CI calls these targets rather than spelling the selection out. The
# slow and full-Atlas tiers load large real corpora in every worker -- one test
# once reached 14.4 GiB, and `-n auto` on a 14-core, 48 GB host froze it on
# 2026-09-23 -- so they run on a capped worker count; the fast tier stays auto.
# CI raises the runaway guard, because a hosted runner is not this machine and
# the job's own timeout is its guard.
SLOW_WORKERS ?= 4
PYTEST_ARGS ?=
TEST_PACKAGE_FAIL_SECONDS ?= 240

# The release this tier reads is also verified against its committed pins
# (~2.4s measured 2026-09-27). The build alone never compared them, so the
# pins went stale at a5a0aa2b (2026-08-14) and stayed stale for six weeks.
#
# `--dist loadgroup` keeps each `xdist_group` on one worker and deals every
# other test out as `--dist load` does. The one group is
# conftest.LCSH_RELEASE_GROUP: the consolidated LCSH release costs 70-90 s
# and 4 GB per worker that loads it, and without the group two workers could
# each pay it. Main at cd78e476 happened to load it once (its tests all on
# one worker, 2 of 2 runs); the bounded red-path branch's added tests moved
# them onto two, which is when the double load appeared. Measured 2026-09-28
# on that branch, interleaved at the same load: the fast tier took 132-152 s
# of pytest time with two loads, 103-119 s with one, and the grouped worker
# (86-97 s busy) was never the busiest. Grouping makes one load a guarantee
# rather than an accident of the test count.
test-package: atlas-v3-fixtures pinned-inputs-present release-atlas-federal-register-thesaurus verify-atlas-federal-register-thesaurus
	@start=$$(date +%s); \
	uv run pytest -q -n auto --dist loadgroup --tier fast $(PYTEST_ARGS); \
	status=$$?; \
	end=$$(date +%s); \
	elapsed=$$((end - start)); \
	if [ "$$status" -ne 0 ]; then exit "$$status"; fi; \
	if [ "$$elapsed" -gt $(TEST_PACKAGE_FAIL_SECONDS) ]; then \
		echo "test-package budget FAIL: took $${elapsed}s, exceeds the $(TEST_PACKAGE_FAIL_SECONDS)s runaway-guard budget" >&2; \
		exit 1; \
	elif [ "$$elapsed" -gt 130 ]; then \
		echo "test-package budget WARN: took $${elapsed}s, over the 130s target (within the $(TEST_PACKAGE_FAIL_SECONDS)s fail budget)" >&2; \
	fi

# The slow tier `test-package` excludes: registry alignment/vocabulary tests
# that read or derive from a large pinned real source (module-scoped fixtures
# that would otherwise pin a whole xdist worker to one cluster for the rest of
# the run), the sealed-corpus/rebuild-cache subprocess tests in
# tests/test_atlas_v3_binding.py, and -- since 2026-08-23 -- the
# artifact-reading and corpus-scale tests in test_unified_agenda_parquet.py,
# test_unified_agenda_editions.py, test_usc_section_oracle.py,
# test_usc_disposition_tables.py, test_usc_act_index.py and
# test_identifier_shapes.py (158 tests). Each of those six files keeps its
# small synthetic-fixture tests in the fast tier. Since REF-071 every test that
# reads a derived artifact is `reads_built_artifact` and runs here, after
# `make build-derived` -- including
# test_the_entry_point_verifies_the_artifact_against_its_receipt, which the fast
# tier used to keep and now cannot, having no artifact to read.
# `audit-registry-real-data` runs every tier but `full_atlas`
# (tools/verify_registry_audit.py's run_full_test_suite), so this tier
# duplicates no coverage against that audit --
# it gives the slow half of the suite a target that can be run and measured on
# its own, AND (as a prerequisite of `test`, above) is what makes `make test`
# complete: it is the only thing that runs the sealed Atlas 3.1 conformance
# corpus (test_atlas_v3_binding_and_sealed_corpus_pass) and the rest of the
# slow-marked tests once `test-package` stopped covering them. Without this
# target wired into `test`, a developer can break the binding validator and
# still get a green `make test`.
test-slow: atlas-v3-fixtures pinned-inputs-present build-derived
	uv run pytest -q -n $(SLOW_WORKERS) --tier slow $(PYTEST_ARGS)

# The complete Atlas topology: the full producer prebuild and its deep
# compiled-output validation (~10 GB, tens of minutes each). One worker; local
# work, like `test-slow` -- CI runs only `test-package` (REF-071).
test-full-atlas: pinned-inputs-present
	uv run pytest -q -n 1 --tier full-atlas $(PYTEST_ARGS)

test-json-binding:
	uv run --no-project --with-requirements bindings/json/1.0/requirements.txt \
		python bindings/json/1.0/tools/validate.py

test-atlas-v3: atlas-v3-fixtures
	uv run --no-project --with-requirements bindings/atlas/3.1/requirements.txt \
		python bindings/atlas/3.1/tools/validate.py

audit-atlas-v3-source-fidelity:
	@test -n "$(ATLAS_V3_AUDIT_ROOT)" || { echo "ATLAS_V3_AUDIT_ROOT must name a builder generation selector" >&2; exit 2; }
	@set -e; audit_distribution=$$(uv run --frozen python -m refspec.atlas.generation "$(ATLAS_V3_AUDIT_ROOT)" --artifact distribution); \
	only_flags=""; \
	for comparison in $(ATLAS_V3_AUDIT_ONLY); do \
		only_flags="$$only_flags --only $$comparison"; \
	done; \
	uv run --with-requirements bindings/atlas/3.1/requirements.txt \
		python tools/verify_atlas_source_fidelity.py \
		--distribution "$$audit_distribution" \
		--source-root "$(ATLAS_V3_AUDIT_SOURCE_ROOT)" \
		$$only_flags \
		--output "$(ATLAS_V3_AUDIT_RECEIPT)"

# ---------------------------------------------------------------------------
# Release job. Not `test`, not `check-generated`, not continuous integration:
# every target below reads a gitignored capture and writes a distribution.
# ---------------------------------------------------------------------------

# One bounded Atlas 3.0 distribution carrying one governed scheme. The build is
# always cold -- neither reuse path may compare a bounded distribution against
# the whole code-declared topology -- and the identity is derived from the
# source accounting, so the same source bytes rebuild the same tree byte for
# byte and the manifest digest below stays an external pin rather than a
# reading of whatever happens to be on disk. The manifest binds the contract
# digest, so a change to any contract file -- the generated registry coverage
# and descriptors included -- moves both pins; `make contract-dev` prints the
# new pair to record in the same commit, and `make test-package` fails until then.
# Editing a registry module or its test moves neither: the index digest those
# two proofs carry covers placement, not the bytes of the files it cites
# (REF-073). This release's own adapter recipe still does, on purpose.
ATLAS_FR_RELEASE_KEY ?= federal-register-thesaurus-2025
ATLAS_FR_RELEASE_ROOT ?= output/atlas-3.1-federal-register-thesaurus-2025-04-01
ATLAS_FR_RELEASE_SOURCE_ROOT ?= output/registry-real-data-sources
ATLAS_FR_RELEASE_MANIFEST_SHA256 ?= 82849145f517850c652e34150ff6a1e73f01d89ca9e042bdd9b25d00eb33bc50
# The served Parquet view is a separate sealed artifact with its own external
# pin; the seal payload binds both digests, and the view manifest names this
# distribution manifest back.
ATLAS_FR_RELEASE_VIEW_SHA256 ?= 89ba922698e2ace7e3691fd301f8631cad25c037814bfad4a0048c2444071ff6
# Beside the distribution, never inside it, for the reason stated above the
# source-fidelity receipt.
ATLAS_FR_RELEASE_RECEIPT ?= $(ATLAS_FR_RELEASE_ROOT)-verification-receipt.json

# The builder retains every generation it selects, but these gate inputs
# (the FR release here, UMTHES and agency below) are disposable and rebuilt cold
# on every run. Each target first drops only the builder-owned selection of its
# root -- selector symlink, generation store, stale temp links -- instead of
# accumulating a generation per run. A real directory (a pre-selection release,
# or any mistyped root) is left for the builder to refuse; nothing else under
# the root is touched, and a root is never removed wholesale.
clear_selection = if [ -L "$(1)/distribution" ]; then rm -rf "$(1)/.distribution.generations" "$(1)/distribution" "$(1)"/.distribution.*.selecting; fi

# Bare `uv run`, i.e. the PROJECT environment -- deliberately, and it must stay
# that way. The builder imports RefSpec package code, so it is a project tool,
# not a binding consumer; `--with-requirements bindings/atlas/3.1/requirements.txt`
# used to be layered here and silently pinned a DIFFERENT rdflib (7.6.0) than
# the release workflow's bare `uv run` (7.5.0). Same tree, two entry points,
# two manifest digests. One environment is the only way the external pin below
# means anything. The validator invocations elsewhere in this file keep
# `--no-project --with-requirements` for the opposite reason: they must prove a
# consumer can verify offline with no RefSpec package code at all.
release-atlas-federal-register-thesaurus:
	@$(call clear_selection,$(ATLAS_FR_RELEASE_ROOT))
	uv run python tools/generate_atlas_v3_full.py \
		--only-release "$(ATLAS_FR_RELEASE_KEY)" \
		--output "$(ATLAS_FR_RELEASE_ROOT)/distribution"

# Every derived artifact the suite reads, built from the pinned inputs
# (`make fetch-pinned-inputs`): the Federal Register Thesaurus release with its
# Parquet view (seconds; the fast tier reads it), the Unified Agenda Parquet
# artifact (189 s measured 2026-09-22), the EuroVoc/GEMET claim releases, and
# the bounded UMTHES and agency distributions with the agency registry view
# (below). The slow tier reads all of them; its tests fail, not skip, when one
# is missing.
# The claim exporter refuses to replace a release, so a checkout that already
# holds one exports beside it and swaps, keeping one previous generation.
CLAIM_RELEASES_ROOT ?= output/registry-claim-releases

build-derived: release-atlas-federal-register-thesaurus build-atlas-umthes build-atlas-agency build-agency-registry-view
	uv run python -m refspec.registry.unified_agenda_parquet
	rm -rf "$(CLAIM_RELEASES_ROOT).building"
	uv run python tools/export_registry_claim_releases.py --output-root "$(CLAIM_RELEASES_ROOT).building"
	rm -rf "$(CLAIM_RELEASES_ROOT).previous"
	if [ -d "$(CLAIM_RELEASES_ROOT)" ]; then mv "$(CLAIM_RELEASES_ROOT)" "$(CLAIM_RELEASES_ROOT).previous"; fi
	mv "$(CLAIM_RELEASES_ROOT).building" "$(CLAIM_RELEASES_ROOT)"

# The bounded distributions the independent source-fidelity tests read, each a
# cold build of pinned inputs: the complete UMTHES slice (~16 s measured
# 2026-09-27; test_atlas_provenance_repair, test_atlas_asserted_facts_equivalence,
# test_atlas_parquet_sample_scan) and the agency registry with the rosters,
# Treasury accounts and CFR titles its endpoints need (~81 s), which
# test_atlas_independent_adapters compares with the registry's own sealed view.
ATLAS_UMTHES_ROOT ?= output/atlas-3.1-umthes-2026-09-27
ATLAS_AGENCY_ROOT ?= output/atlas-3.1-agency-2026-09-27
ATLAS_AGENCY_RELEASES = agency-registry-2026-09-26 ecfr-cfr-titles ecfr-agencies-roster-2026-08-15 \
	federal-hierarchy-orgs-complete-2026-08-15 federal-register-agencies-roster-2026-08-15 \
	opm-ehri-agency-subelement-2026-08-04 regulations-gov-agencies-roster-2026-08-16 \
	treasury-fast-book-accounts-parts-ii-iii-2026-07
AGENCY_REGISTRY_VIEW_ROOT ?= output/agency-registry-view

build-atlas-umthes:
	@$(call clear_selection,$(ATLAS_UMTHES_ROOT))
	uv run python tools/generate_atlas_v3_full.py \
		--only-release umthes-gemet-endpoints-2026-08-15 \
		--output "$(ATLAS_UMTHES_ROOT)/distribution"

build-atlas-agency:
	@$(call clear_selection,$(ATLAS_AGENCY_ROOT))
	uv run python tools/generate_atlas_v3_full.py \
		$(foreach key,$(ATLAS_AGENCY_RELEASES),--only-release $(key)) \
		--output "$(ATLAS_AGENCY_ROOT)/distribution"

# The independent Atlas audit replays View 1.4; Wave 1 builds 1.5 separately.
AGENCY_REGISTRY_VIEW_AUDIT_SCHEMA ?= 1.4
# The view refuses to replace a directory, so the rebuild starts empty.
build-agency-registry-view:
	rm -rf "$(AGENCY_REGISTRY_VIEW_ROOT)"
	uv run python tools/build_agency_registry_view.py --output "$(AGENCY_REGISTRY_VIEW_ROOT)" --schema-version "$(AGENCY_REGISTRY_VIEW_AUDIT_SCHEMA)"

# The determinism gate, in the miniature that runs in 6.4s measured (both
# builds plus the comparison, 2026-08-13): build the same bounded release twice,
# into two scratch roots, and require the two trees to be byte-identical. It is the weekly reproducible-rebuild control
# (docs/seal-design.md section 4) shrunk to a size that can run beside a commit
# instead of beside a release, and it fails on the failure it is built for --
# a builder that leaks wall-clock time, a set iteration order, an absolute path
# or a dict ordering into the bytes it signs. Whole trees, not just the manifest
# digest: the manifest covers its declared members, not the served Parquet view
# or the generation report beside it.
#
# Reads the pinned publisher captures ($(ATLAS_FR_RELEASE_SOURCE_ROOT), the
# 2025-04-01 thesaurus PDF) and the portfolio managed release in this repo's
# own gitignored output/ (came home 2026-08-31), so it belongs in this
# release section and NOT in `make test`:
# hosted CI runners have neither. ci.yml carries the same target behind a
# presence check that skips with a notice.
ATLAS_FR_DETERMINISM_ROOT ?= output/atlas-3.1-federal-register-thesaurus-determinism

determinism-atlas-federal-register-thesaurus:
	rm -rf "$(ATLAS_FR_DETERMINISM_ROOT)-a" "$(ATLAS_FR_DETERMINISM_ROOT)-b"
	$(MAKE) release-atlas-federal-register-thesaurus \
		ATLAS_FR_RELEASE_ROOT="$(ATLAS_FR_DETERMINISM_ROOT)-a"
	$(MAKE) release-atlas-federal-register-thesaurus \
		ATLAS_FR_RELEASE_ROOT="$(ATLAS_FR_DETERMINISM_ROOT)-b"
	uv run python tools/compare_build_trees.py \
		"$(ATLAS_FR_DETERMINISM_ROOT)-a/distribution" "$(ATLAS_FR_DETERMINISM_ROOT)-b/distribution"

# The staging gate to run BEFORE any full build. The Federal Register release is
# one source unit whose key is already a valid pack-path token, so a build
# bounded to it exercises neither cross-release ownership nor the unit-key /
# pack-token distinction -- `eurovoc-4.24` owns `packs/sources/eurovoc-4-24/`,
# and conflating the two survived a green FR staging artifact and failed the
# ~25-minute full build. These units cost about a minute and cover what
# the single-unit artifact cannot: two dotted keys, one path-safe key, one
# mapping unit and every endpoint dependency it declares -- REF-040's
# `lcsh-subjects-consolidated-2026-08-06` replaces the retired
# `lcsh-eurovoc-alignment-endpoints-2026-08-06` as the endpoint
# `eurovoc-lcsh-alignment-20240711` depends on. `fast-lcsh-adopted-2026-08-15`
# is deliberately absent: it only loads paired with
# `lcsh-external-links-mappings-2026-08-15` (SKOS S27 reconciliation refuses
# one without the other), which in turn needs every `lc-external-target-
# endpoints-*` release its ~792K external-authority targets resolve against --
# a full-corpus dependency this ~1-minute gate cannot afford. That pairing is
# exercised by the full build instead.
ATLAS_MAPPING_STAGE_ROOT ?= output/atlas-3.1-mapping-topology-staging

stage-atlas-mapping-topology:
	rm -rf "$(ATLAS_MAPPING_STAGE_ROOT)"
	uv run python tools/generate_atlas_v3_full.py \
		--only-release eurovoc-4.24 \
		--only-release eurovoc-domains-4.24 \
		--only-release lcsh-subjects-consolidated-2026-08-06 \
		--only-release eurovoc-lcsh-alignment-20240711 \
		--only-release fast-topical-current \
		--only-release unified-agenda-priority-category \
		--only-release gao-cra-priority-of-regulation \
		--only-release unified-agenda-gao-cra-priority-2026-08-15 \
		--output "$(ATLAS_MAPPING_STAGE_ROOT)/distribution"
	@set -e; selected=$$(uv run --frozen python -m refspec.atlas.generation "$(ATLAS_MAPPING_STAGE_ROOT)/distribution"); \
	uv run --no-project --with-requirements bindings/atlas/3.1/requirements.txt \
		python bindings/atlas/3.1/tools/validate.py \
		--distribution "$$selected/distribution"

# The contract-iteration inner loop, ~45s. Edit the ontology, the shapes, a
# schema or the conformance corpus, then run this one target: it re-derives the
# fixture corpus if the receipt says it is stale, proves the whole binding
# against it, builds one bounded real distribution, smoke-parses that, verifies
# it end to end against the publisher PDF, and prints the two digests the
# release pins carry. Four commands that were always run in this order, and one
# of them (the digests) was always read off the tree by hand afterwards.
#
# Its own scratch root, never $(ATLAS_FR_RELEASE_ROOT): this loop runs while the
# contract is in motion, so it must not overwrite the release artifact that the
# external pins and the seal describe. Its two expected digests are read off the
# tree it just built, deliberately -- mid-iteration there is no pin to check
# against yet, and surfacing the new ones is the point.
# `verify-atlas-federal-register-thesaurus` stays the gate that checks the
# release artifact against the committed pins.
ATLAS_CONTRACT_DEV_ROOT ?= output/atlas-3.1-contract-dev

contract-dev: atlas-v3-fixtures
	uv run --no-project --with-requirements bindings/atlas/3.1/requirements.txt \
		python bindings/atlas/3.1/tools/build_fixtures.py --check
	$(MAKE) test-atlas-v3
	rm -rf "$(ATLAS_CONTRACT_DEV_ROOT)"
	$(MAKE) release-atlas-federal-register-thesaurus \
		ATLAS_FR_RELEASE_ROOT="$(ATLAS_CONTRACT_DEV_ROOT)"
	@set -e; selected=$$(uv run --frozen python -m refspec.atlas.generation "$(ATLAS_CONTRACT_DEV_ROOT)/distribution"); \
	uv run --no-project --with-requirements bindings/atlas/3.1/requirements.txt \
		python bindings/atlas/3.1/tools/validate.py \
		--smoke "$$selected/distribution" --quiet; \
	manifest_sha256=$$(shasum -a 256 "$$selected/distribution/atlas-manifest.json" | cut -d' ' -f1); \
	view_sha256=$$(shasum -a 256 "$$selected/parquet-view/view-manifest.json" | cut -d' ' -f1); \
	uv run --with-requirements bindings/atlas/3.1/requirements.txt \
		python tools/verify_federal_register_thesaurus_distribution.py \
		--distribution "$$selected/distribution" \
		--expected-manifest-sha256 "$$manifest_sha256" \
		--parquet-view "$$selected/parquet-view" \
		--expected-view-manifest-sha256 "$$view_sha256" \
		--source-root "$(ATLAS_FR_RELEASE_SOURCE_ROOT)" \
		--output "$(ATLAS_CONTRACT_DEV_ROOT)-verification-receipt.json" >/dev/null; \
	echo; \
	echo "contract-dev: bounded artifact rebuilt and verified."; \
	echo "  ATLAS_FR_RELEASE_MANIFEST_SHA256 ?= $$manifest_sha256"; \
	echo "  ATLAS_FR_RELEASE_VIEW_SHA256 ?= $$view_sha256"

# The shapes-change scale gate. Times the SHACL phase alone against a built
# distribution and fails past 3x the recorded baseline
# (tools/atlas-shacl-scale-baseline.json). It exists because constraint cost is
# emergent: the Jena spike measured each of one node shape's constraints fast at
# 29.3M quads and the shape whole at 40x that, so no reading of a shapes diff
# predicts its cost. Release tier by weight, not by principle -- the number that
# matters is measured at release scale, and the runner sized for it is where it
# belongs (release.yml's acceptance job runs it there).
ATLAS_SHACL_BENCH_ROOT ?= $(ATLAS_FR_RELEASE_ROOT)/distribution

benchmark-atlas-shacl-scale:
	@set -e; distribution=$$(uv run --frozen python -m refspec.atlas.generation "$(ATLAS_SHACL_BENCH_ROOT)" --artifact distribution); \
	REFSPEC_ATLAS_VALIDATION_MODE=audit uv run python tools/benchmark_atlas_shacl_scale.py \
		--distribution "$$distribution"

# Reads both ends and compares them: the exact publisher PDF, whose occurrence
# ledger is the only place the source-side count exists, and the published
# bytes, counted from the authenticated Parquet tables rather than from the
# producer's own receipt inside the artifact.
verify-atlas-federal-register-thesaurus:
	@set -e; selected=$$(uv run --frozen python -m refspec.atlas.generation "$(ATLAS_FR_RELEASE_ROOT)/distribution"); \
	uv run --with-requirements bindings/atlas/3.1/requirements.txt \
		python tools/verify_federal_register_thesaurus_distribution.py \
		--distribution "$$selected/distribution" \
		--expected-manifest-sha256 "$(ATLAS_FR_RELEASE_MANIFEST_SHA256)" \
		--parquet-view "$$selected/parquet-view" \
		--expected-view-manifest-sha256 "$(ATLAS_FR_RELEASE_VIEW_SHA256)" \
		--source-root "$(ATLAS_FR_RELEASE_SOURCE_ROOT)" \
		--output "$(ATLAS_FR_RELEASE_RECEIPT)"

# The fourth verb. `seal-distribution` is the ceremony step and is the ONLY
# part of build -> prove -> sign -> serve that this repository cannot perform
# on its own: the signer key is deliberately offline, so SEAL_KEY must be
# supplied by whoever holds it. The tool refuses to sign a distribution that
# carries no acceptance receipt, because the seal binds the acceptance digest
# precisely so a consumer can tell "signed" from "signed AND proven".
#
#   make seal-distribution SEAL_ROOT=output/atlas-3.1-full-<date> SEAL_KEY=~/path/to/key
#   make verify-distribution-seal SEAL_ROOT=output/atlas-3.1-full-<date>
#
# `verify-distribution-seal` needs no key and checks the signature, all three
# bound digests, closed membership and every pinned byte against
# docs/seal-allowed-signers.
SEAL_ROOT ?=
SEAL_SIGNER ?= atlas-release@refspec
SEAL_ALLOWED_SIGNERS ?= docs/seal-allowed-signers

seal-distribution:
	@test -n "$(SEAL_ROOT)" || { echo "SEAL_ROOT must name a release root whose distribution is a builder generation selector" >&2; exit 2; }
	@test -n "$(SEAL_KEY)" || { echo "SEAL_KEY is required (the offline signing key); nothing was signed"; exit 2; }
	uv run --no-sync python tools/seal_distribution.py mint \
		--selection "$(SEAL_ROOT)/distribution" \
		--private-key "$(SEAL_KEY)" \
		--signer-identity "$(SEAL_SIGNER)"

verify-distribution-seal:
	@test -n "$(SEAL_ROOT)" || { echo "SEAL_ROOT must name a release root whose distribution is a builder generation selector" >&2; exit 2; }
	uv run --no-sync python tools/seal_distribution.py verify \
		--selection "$(SEAL_ROOT)/distribution" \
		--allowed-signers "$(SEAL_ALLOWED_SIGNERS)"

# Full artifact qualification consumes explicit trusted manifests. It does not
# rebuild the distribution or replace the bounded producer prebuild test tier.
ATLAS_QUALIFICATION_ARGS ?=
qualify-atlas-release:
	uv run --frozen python tools/qualify_atlas_release.py $(ATLAS_QUALIFICATION_ARGS)
