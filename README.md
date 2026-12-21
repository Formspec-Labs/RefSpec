# RefSpec

RefSpec turns public-sector vocabularies — EuroVoc, the Library of Congress
Subject Headings, the Federal Register Thesaurus, and ~50 other government
term lists — into **one verified, immutable data product** (the "Atlas") that
other software can trust without trusting this repository.

The idea in four verbs:

1. **Build** — adapters read each publisher's exact, digest-pinned source
   bytes (SKOS, PDFs, APIs, spreadsheets) and construct one canonical RDF
   distribution plus a Parquet view for serving.
2. **Prove** — one independent validator checks the built artifact against
   the published contract (SHACL shapes and the [rkaf](docs/decisions.md)
   ontology): every label, identifier, cross-vocabulary mapping, and piece
   of evidence, once, at build time.
3. **Sign** — the release is sealed with a detached signature that binds the
   manifest *and* the acceptance receipt, so verifying the seal proves the
   checks actually ran on these exact bytes.
4. **Serve** — consumers (chiefly SpicySearch) verify the seal in under a
   second and read the Parquet view. Nobody re-derives anything, imports
   this source tree, or queries a RefSpec service.

Everything else in the repo exists to make those four verbs trustworthy: a
sealed conformance corpus, a source-fidelity auditor that compares the Atlas
back to the publishers' own bytes, and a
[decision ledger](docs/decisions.md) recording why each piece exists.

**Status:** Unpublished editor's draft. No W3C endorsement claimed.

[Browse RefSpec in Data Design Kit](https://ddk.spicygov.ai/?catalog=refspec&dataset=agency-projection&tab=Data)
for federal agencies, civic vocabulary terms, identifier definitions and U.S. Code references.
The [catalog guide](deploy/ddk/README.md) explains the selected releases and how to follow
agency identifiers into other public catalogs.

### Share identifier definitions

Run `make definitions-bundle` to write `definitions-bundle.v1.json` and a detached
`.sha256` checksum to `output/definitions/`. CI includes both in the
`refspec-definitions` artifact. The JSON contains `schemaVersion` 1 and a
`definitions` object keyed by [definition file stem](src/refspec/resources/spicyentities/definitions/).
It preserves the complete Open Data Contract Standard (ODCS) properties, including
the identifier, pattern, examples and source links. It contains no entity rows.

Pin the reviewed SHA-256 in the consuming project. To check matching local files,
use the [standalone checker](tools/definitions_bundle.py) with the Python standard
library. It verifies the pinned bytes and compares the full JSON value of each
named definition. A missing or changed definition fails the check.

```sh
python3 -IS tools/definitions_bundle.py check definitions-bundle.v1.json \
    --sha256 "$PIN" definitions/state-abbr.json definitions/county-fips-2022.json
```

Credit Formspec Labs LLC for the [RefSpec identifier definitions](https://github.com/Formspec-Labs/RefSpec)
under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

## Quick start

```sh
make test        # lint + generated-artifact checks + full suite (~2 min)
make test-atlas-v3   # the sealed conformance corpus (~30 s)

# Build, validate, and verify a real bounded release (~15 s):
make release-atlas-federal-register-thesaurus
make verify-atlas-federal-register-thesaurus
```

Tests are offline and standalone — no sibling checkouts, no network, no
mutable databases.

## The artifact

An Atlas distribution is a closed set of files: an `atlas-manifest.json`
pinning every member by digest, zstd-compressed canonical N-Quads packs
(sorted, byte-reproducible — two builds of the same inputs are
byte-identical), an acceptance receipt, and a source-accounting ledger. A
Parquet view (one table per record kind) is emitted from the same build and
covered by the same seal. The
[Atlas binding](bindings/atlas/3.1/README.md) is the normative consumer
contract; its validator deliberately imports nothing from this package, so a
consumer can copy that one directory and verify a distribution offline.

The full builder selects complete retained generations through one local
pointer. Consumers pin it once before reading sibling artifacts; see
[generation selection](docs/atlas-generation-selection.md). Existing real
output directories remain intact and require a fresh selection path for a new build.

## Who owns what

The optional [`AtlasVocabularyPack`](docs/vocabulary-pack.md) compiles a
verified Atlas 3.1 `parquet-view` (or legacy compact `parquet-search-view`)
into a sealed, read-only SQLite FTS5 + graph `v3` pack (`WITHOUT ROWID`,
precomputed neutral structural priors, `sid_by_rid_u16`, and optional
`agency_change_events` / `agency_projections` tables) served through
stdlib-only dependency-injection protocols
([`refspec.atlas.vocabulary_protocols`](src/refspec/atlas/vocabulary_protocols.py),
[REF-078](docs/decisions.md)).
It provides sub-millisecond concept lookup (exact, field-weighted BM25,
diacritic-symmetric normalization, gated zero-ML spelling recovery with
abstention), exact label resolution preserving canonical `Label.id`
([REF-025](docs/decisions.md)), native SKOS relations, opt-in
[REF-035](docs/decisions.md) `MappingAssertion` crosswalks, opt-in derived
relations, an optional memory-mapped `.vpack` Tier-1 semantic sidecar
(`flat_f16` / `binary_i8` / `ivf_i8`, packaged behind the optional
`refspec[vectors]` extra), cryptographic pack+sidecar sealing
(`refspec-distribution-seal-3`), and declarative two-layer Atlas release
profiles (`--profile core-regulatory` vs `--profile bibliographic-crosswalk`)
— with zero vendor SQL DDL or database pool coupling.

RefSpec owns vocabulary acquisition, release validation, crosswalk evidence,
and Atlas publication. Publishers stay authoritative for their sources.
Rulespec owns the shared semantic contract (the rkaf ontology and its
constraints, consumed here as a versioned package). SpicySearch owns search
and serving. Products exchange only published, digest-pinned files —
never source trees or live databases
([REF-024](docs/decisions.md)).

## Where things are

| | |
|---|---|
| Consumer contract | [`bindings/atlas/3.1/`](bindings/atlas/3.1/README.md) |
| Builder | `tools/generate_atlas_v3_full.py` |
| Independent validator | `bindings/atlas/3.1/tools/validate.py` |
| Seal | `src/refspec/seal.py` + [design](docs/seal-design.md) |
| Source-fidelity auditor | `tools/verify_atlas_source_fidelity.py` |
| Publisher adapters | `src/refspec/registry/` |
| Pinned legislative glossary reference | [`docs/congress-legislative-glossary.md`](docs/congress-legislative-glossary.md) |
| Decision ledger (why) | [`docs/decisions.md`](docs/decisions.md) |
| Active plan (what's next) | [`plans/validation-cost-reset-plan.md`](plans/validation-cost-reset-plan.md) |
| US/EU landscape context | [`ATLAS_US_EU_COMPARISON.md`](ATLAS_US_EU_COMPARISON.md) |

## Refresh the U.S. Code structure tables

Use the installed SpicyDocs readers to build candidate oracle tables from
retained files:

```sh
uv run --frozen python tools/build_usc_structure.py \
  --corpus /path/to/xml_uscAll_119-102.zip \
  --release-point 119-102 \
  --annual 2012=/path/to/2012.zip \
  --annual 2024=/path/to/2024.zip \
  --output output/usc-structure-candidate
```

The new directory contains the existing six table schemas and a receipt with
input/member/output digests and selected scope. RefSpec retains its section
normalization, appendix filters and bracketed-stub attestation policy. The tool
does not fetch sources or adopt the outputs: existing oracle pins stay unchanged.
Each corpus title must state the requested release and native title identity. Annual
files retain their stated year while table rows keep the requested archive year,
including publisher-carried historical appendices. The v2 receipt records the
release selection and 1 GiB aggregate expansion limit per archive. A refusal
leaves no candidate output. Only supplied annual editions are included.
Dated research scripts remain historical reproduction evidence; this is the
maintained refresh command.
The shared parser also fixes a proven source-reading error: subtitle paths such
as `/stI/ch1` describe chapters, not section `tI` with subsection `ch1`. Candidate
subsection tables remove 364 such false rows from retained release point 119-102;
the exact correction set remains test evidence. Existing sealed tables remain
unchanged until a separately reviewed adoption.

## What the seal does and does not prove

Verifying a seal proves the distribution's bytes are exactly what passed the
independent validator's 13 acceptance gates. It does **not** prove the
captures were complete (leg 1) or that the Atlas faithfully transcribes the
publishers (leg 2) — leg 2 is the fidelity auditor's job, run on a schedule,
not at read time:

```sh
make audit-atlas-v3-source-fidelity ATLAS_V3_AUDIT_ROOT=<generation-selector>
```

The auditor reads the publishers' pinned bytes with stock parsers, converts
Atlas evidence back into publisher-shaped claims, and fails in both
directions — an unhandled publisher claim and an unowned Atlas claim are
each findings. Coverage is per-build, read from the receipt; uncovered units
are explicit failures, never assumed matches.

## History

Atlas 1.0/2.0 and the earlier RefSpec editor's-draft machinery are retired;
git history is the archive and the
[decision ledger](docs/decisions.md) records each retirement
(REF-015 through REF-028). Dated research lives under
[`research/`](research/README.md), nonnormative.

## License

The original implementation, schemas, test fixtures and executable examples use
[Apache 2.0](LICENSE). The original specification and profile prose in
`spec/`, `profiles/` and `bindings/` use [CC BY 4.0](LICENSE-SPEC).
Credit Formspec Labs LLC, link to the source and license, and identify changes.

See [NOTICE](NOTICE) for third-party credits. Upstream vocabularies, source
records, research captures and bundled dependencies retain their own terms.
Check the relevant publisher's terms before redistributing an Atlas dataset.
