<!-- markdownlint-disable MD013 -->

# Regeneration inputs, and the staging ground they came home from

**Doctrine reversed 2026-08-31 by REF-055** (`docs/decisions.md`): corpora
was a temporary staging ground, and everything RefSpec-shaped came home to
this repo's own gitignored `output/` tree — with every reference re-pointed
and every byte digest-verified across the move. The win is **anchoring**
(a checkout plus its `output/` rebuilds with no outside path), not
durability: the corpora copies stay in place as the second copy until
`output/` gains a manifest gate of its own. This page's original preamble
asserted the opposite doctrine and is superseded; the rows below carry the
per-path state. The intake ledger's §4
([`plans/2026-08-31-refspec-intake-ledger.md`](../plans/2026-08-31-refspec-intake-ledger.md))
is likewise superseded by REF-055.

This is not the [research-input register](research-inputs.md), which pins the
editor's-draft portfolio baseline. This page is operational: what a rebuild
reads, and what is lost if a path below is moved or deleted.

## The register

| Corpus path (under `~/Work/corpora/`) | Contents | RefSpec relationship |
| --- | --- | --- |
| `_salvage-2026-08-28/refspec-output/` | original 302k-row act index, ~120 dated Zyte/Wayback/bulk registry captures, GAO execution receipts, claim releases, view pins, vocabulary portfolio | outputs and pins with no or expensive regeneration |
| `_salvage-2026-08-28/refspec-output/ecfr-title-xml-2026-08-24` | 773M, 52 files, manifest + fetch log | refetchable but **not re-pinnable**: a refetch is a different capture day — **came home to `output/ecfr-title-xml-2026-08-24/` (top-level, the established convention its readers already hardcoded) on 2026-08-31**; corpora copy left in place, byte-verified against `manifest.json` (49 fetched titles, reserved [35], 0 holes, 810,674,584 bytes match exactly) |
| `_salvage-2026-08-28/refspec-output/usc-annual-2026-08-24` | 2.1G, 73 files — 32 zips per the fetch log (31 annual XHTML editions 1994–2024, which carry no USLM, plus the one USLM member); the rest are listings, oracle parquets and fetch scripts; all 32 zips re-hashed clean 2026-08-31 | the one USLM member, `xml_uscAll_119-102.zip` (108MB, sha256 `55c8d195…`, the same bytes the frozen artifact's receipt pins), feeds `tools/build_usc_source_credits.py` (intake ledger §1.4; the ledger's "2.1G feeds the parser" claim measured wrong 2026-08-31) — **came home to `output/usc-annual-2026-08-24/` (top-level, matching every existing reader in `research/evidence/usc-section-oracle-2026-08-24/` and `usc-regeneration-2026-08-31/`) on 2026-08-31**; corpora copy left in place, byte-verified (32/32 zips, 73/73 files match) |
| `/Users/mikewolfd/Work/spicy-stack/RefSpec/output/atlas-3.1-full-2026-08-21d` | retained final legacy development Atlas | complete local readable result; not independently qualified. Earlier local full `21`, `21b`, `21c` retain manifests, construction summaries and producer/acceptance reports after generated packs/accounting retirement. |
| `/Users/mikewolfd/Work/spicy-stack/RefSpec/output/atlas-3.1-parquet-search-view-2026-08-21d` | retained final legacy compact search view | current `tools/pinned_inputs.json` and RefSpec tests pin this exact view (manifest SHA256 `33961f3acac41c60cfaadb75e004bd0723c7e35758926c3dd6d50e77053ea092`). Older local `20`, `21b`, `21c` retain historical manifests after table retirement; their view IDs remain historical subjects, not aliases for `21d`. The prior standalone SpicySearch-test and shared-inode warning is historical; current named files had nlink=1 in the October cleanup audit. `17` was outside that audit. |
| `_preserved-2026-08-27/vocabulary-atlas` | 8 atlas versions incl. hand-audited v5-audited | lineage evidence |
| `_preserved-2026-08-27/fused-concept-registry-v1` | 513,236-concept fusion incl. LLM-minted terms | lineage evidence, 15+ downstream citations |
| `_preserved-2026-08-27/spicy-regs-output-complete/agency-crosswalk-2026-08-02/` | sealed agency-crosswalk artifact + receipt (tier histogram over 715,080 FR-docket-link rows) | reference data behind `registry/agency_crosswalk`; **the receipt came home 2026-08-31** to `output/registry-real-data-sources/rin-ontology-revision-candidate/receipt.json` beside the three inputs it pins — the sealed artifact tables stay here as the second copy |
| `_preserved-2026-08-27/rin-ontology-revision-candidate/` | the sealed crosswalk's four input parquets | **already partially lost, and worse than first recorded** (full sweep 2026-08-31): `fr_docket_links.parquet` was overwritten after the 2026-08-02 build (893,766 rows vs the pinned 715,080), the original bytes were found **nowhere under ~/Work** (all twenty copies hashed across both output trees carry the overwritten digest; 36 manifests pin a digest no file satisfies), the correct pin sat unread the whole time in `ontology-dataset-manifest.json`'s `.inputs.sources` block in the same directory, and the 2026-08-27 tree-wide SHA256SUMS **ratified** the corrupted digest as truth. Recorded in `agency_crosswalk.AGENCY_CROSSWALK_REGENERATION_STATUS` — **the three intact inputs (`federal_register.parquet`, `dockets.parquet`, `documents.parquet`) came home to `output/registry-real-data-sources/rin-ontology-revision-candidate/` on 2026-08-31**, byte-verified against `AGENCY_CROSSWALK_INPUT_DIGESTS`; `fr_docket_links.parquet` stayed behind here, its story unchanged |
| `_nuggets-2026-08-27/` | archived spicy-regs source + sweep receipts | **came home 2026-08-31**: the digest-pinned tarballs, sweep receipts and `invariants.py` are committed at `research/evidence/spicy-regs-nuggets-2026-08-27/`; the corpora copy is now the second copy. Evidence and reference — never a payload |
| `refspec-registry-unified-agenda-parquet/` | receipted export of `registry/unified_agenda_parquet.py` | durable pin; regenerable; fine where it sits |

## The in-repo counterpart

The same doctrine covers evidence already inside the repository: sixteen of
the 32 Executive Order gap numbers (1,173 corpus rows, EO 12866 among them)
resolve **only** from Wayback captures whose bytes exist nowhere but the
committed `research/evidence/investigations-2026-08-24/inv-eo`/`inv-eo-gap`
directories, sha256-manifested. Those directories are pinned publisher
evidence, not prunable research
(see [`research/investigations-mined-2026-08-31.md`](../research/investigations-mined-2026-08-31.md)).

## What the 2026-08-31 durability sweep established

Every register path was re-hashed against its own manifests the same day
this page was written (2,354 entries, ~14 GB): **one true mismatch** (the
`fr_docket_links` row above), zero other losses — every other absence
resolves to a build-time `/tmp` path, a remote-snapshot record, or three
in-repo research files manifested but never committed
(`inv-frvol/analysis.duckdb`, `inv-frvol/raw/govinfo_fr_2020-12-31.pdf`,
`inv-initialisms/raw/popularnames.htm`). The structural findings that
outlive the sweep:

- `vocabulary-atlas`, `fused-concept-registry-v1` and
  `rin-ontology-revision-candidate` have **no manifest under their own
  registered path**; they verify only by proxy against an undeclared
  duplicate copy under `spicy-regs-output-complete/` (different inodes,
  ~9.4 GB duplicated). The register's durability there depends on a
  manifest that names a different directory.
- The two 1.6 GB dense-index `.npz` files in `fused-concept-registry-v1`
  and the 69-file Ladybug projection carry **no digest in any manifest**.
- The overwrite lesson, stated as a rule: verification must read
  `.inputs.sources` blocks, not just `.artifacts`; a tree-wide manifest
  must **refuse to record a digest another manifest already pins
  differently** (that is how a detectable regression became a ratified
  one); and this sweep should re-run on a schedule, not once.

## The rule

A path in this register is an input, not an archive. Before moving, renaming,
or pruning one: find every receipt, test, or builder flag that names it (the
SpicySearch search-view pins above are the known sharpest edge), re-point
them first, and record the move here in the same change.

## November 30 historical replay

From RefSpec, run `uv run python tools/build_usc_popular_names.py --output /tmp/popular-replay --verify output/usc-act-index-2026-08-22`. The builder reads the retained August 31 HTML capture. The comparison checks parsed fields and reports each derived-key difference.

For the crosswalk, use the Federal Register Parquet identified by `sourceSha256` in the replay receipt. With DuckDB 1.4.4, select rows through July 22, 2026 inclusive (`publication_date <= '2026-07-22'`) and write them to a scratch `federal_register.parquet`. Run `build_fr_docket_links` from the recorded SpicyRegs docket-links commit on that directory. Run the recorded crosswalk commit’s `tools/build_agency_crosswalk_artifact.py` with this reconstructed file as `--fr-docket-links` and the three original inputs under `output/registry-real-data-sources/rin-ontology-revision-candidate/`. Compare the SHA-256 of each output to the receipt. The link producer can vary row order among ties. The observed reconstruction reproduces all five sealed output files.

[Replay receipt](../research/evidence/registry-historical-replay-2026-11-30.json)
