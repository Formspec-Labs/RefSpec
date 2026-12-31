# RefSpec in Data Design Kit

[Open the public catalog](https://ddk.spicygov.ai/?catalog=refspec&dataset=agency-projection&tab=Data)
and select **Environmental Protection Agency**. The record shows the Regulations.gov
code, the reviewed relationship and its evidence. **Related data** opens the
connected datasets. A DDK client can also follow a key to matching records with
`catalog_row_action` and `follow_relationship`.

## What the 56-table catalog covers

- [The US civic core release](https://data.spicygov.ai/refspec/releases/abe73d03fd798e9acd3a49339a69c63b68d1528a889b24f97024cd08626d154c/release.json)
  supplies Agency Registry View 1.9 and the SQLite vocabulary pack. DDK writes separate
  ZSTD Parquet files with page indexes. Fiscal row locators point to the USAspending
  CSV and keep the original data row number. Agency histories use reader wording
  and retain their evidence. On `agency-projection`, use `fr_resource` to join
  to the Federal Register, directly or through a unique same-agency link. The
  original `org` stays available. The join leaves out the conflicting NSA match
  and codes with no approved counterpart. The vocabulary export restores
  full resource, label, source and statement identifiers from the pack.
  The **Vocabulary mappings** preset selects mapping assertions. Derived
  relations retain their own type and rule. `CrossRingRelationAssertion` rows
  link CFR parts to their Federal Register topics. See [Atlas](../../docs/atlas-parquet-view.md)
  for the complete logical record format and the limits on search expansion.
- [The U.S. Code section index](../../research/evidence/usc-section-oracle-2026-08-24/)
  covers release point 119-102 and the annual editions for 1994–2024.
  In [the Act index](../../portfolio/distributions/usc-act-index-2026-08-22/receipt.json),
  the Act classifications use release point 119-73 and the popular names use
  119-102. Follow `table3_key` from a popular name or classification to `laws`.
  A law can have several names and many sections. Links to `usc-oracle-sections`
  select the current entry for a number. The table retains other statuses,
  including repealed entries for numbers that Congress reused.
- The [shared RefSpec readers](../../src/refspec/civic/tables.py) supply nineteen tables built from the checkout.
  They cover laws, U.S. Code sections, CFR parts, executive orders, form control numbers and county changes.
  AI models matched agencies in `ecfr-agencies`, `cfr-part-agencies` and `omb-agency-codes`,
  subjects in `subject-headings`, and selected act-name overrides and drops in `usc-section-laws`
  (82 names, 51 drops) and `laws` (13 whole-law overrides, the same 51 drops).
  When a dropped index name may cover only one title, both tables can still use a whole-law name from the U.S. Code.
  The FAR chapter attribution is a later RefSpec decision recorded in `match_basis`.
- `cfr-subjects` links 72 parts missing from the subject index through 369 assignments from final rules.
  Follow `topic_resource` to the Federal Register topic in `atlas-concepts`. `subject-headings` holds the separate
  blind review of Library of Congress headings. Its 876 matches cover 818 Federal Register topics (REF-092 v2).
- `county-succession` covers 37 county and county-equivalent codes. Look up either end of a change
  by its five-digit code. The 32 replacement links preserve splits, including Connecticut's
  change from counties to planning regions. The builder verifies the committed Census files in memory.
- [The shared property definitions](../../src/refspec/resources/spicyentities/definitions/)
  supply identifier rules. Each row includes the complete definition and its file digest.

## Civic tables built from local inputs

| Table | Records and links |
| --- | --- |
| `naics` | 2,125 codes from the Census Bureau's 2022 North American Industry Classification System workbook. |
| `naics-hierarchy` | The immediate parent and sector for each code. The workbook puts Manufacturing sector `31-33` directly before Food Manufacturing subsector `311` and industry group `3111`. RefSpec links `311` to the printed sector range and `3111` to `311`. |
| `psc` | 2,344 active Product and Service Codes from the April 2025 workbook. |
| `fec-codes` | 129 Federal Election Commission codes. Use both `kind` and `code` to identify a record. Version 2 uses null for a missing `description`. Version 1 uses an empty string. |
| `usc-titles` | 53 United States Code titles, numbered 1 through 52 and 54. Each `usc-section-names` record links to its title. |
| `agency-crosswalks` | 467 AI-reviewed matches from SAM.gov and Office of Personnel Management entries to Federal Register agencies. Each row carries the basis and evidence for the match. |
| `fr-topic-entity-links` | 76 AI-reviewed matches from Federal Register topics to agencies and places. All 76 topics and 22 agency targets are in the pinned civic pack. The 54 EuroVoc and Medical Subject Headings place targets resolve in the full Atlas. |
| `civic-hub-policy-spine` | 1,166 AI-reviewed search links from congressional policy areas and organization names, Government Accountability Office topics and lobbying disclosure issue codes (REF-112). Follow `source_resource` to the source in `atlas-concepts`. Follow `concept_resource` for 368 topic links and 74 agency links. Use the full Atlas for the 722 links to 649 Library of Congress headings and the two unmatched workforce records. |

The industry hierarchy uses code prefixes and sector ranges and records the rule version, edition
and workbook digest. In the pinned DDK pack, `atlas-concepts` includes the Treasury account scheme
and two retained SAM.gov agency endpoints. The full SAM.gov and workforce rosters are in
Explorer's static data. Live list search checks each result's scheme before showing it.

The public [DDK pointer](https://data.spicygov.ai/ddk-catalogs/refspec/current.json)
selects a catalog independently of the upstream RefSpec release. The catalog
lists immutable Parquet versions and their SHA-256 digests. Supporting files
and derived tables have content-addressed paths under `ddk-catalogs/refspec/`.
The viewer supports structured reads, filters, and live `ddk-search-graph-v2`
full-text search (`POST /api/search`), exact-key resolution (`POST /api/resolve`),
and graph neighbor lookups (`POST /api/graph`) for the `refspec` catalog. The
static explorer in `deploy/explorer/` calls these endpoints when reachable and
falls back immediately to its bundled ~330 KB gzip search and ties graph when
offline.

## Follow agency IDs in the civic pack

Join `concept_resource` to `atlas-concepts.resource` in both tables. Keep
`agency-projection.org` and `civic-hub-policy-spine.target_resource` when
citing the original review. A shared label, parent or successor does not
establish identity. The export follows only a listed Federal Register ID or
a unique, approved `sameEntityAs` bridge.

- In `agency-projection`, 18 of 321 codes use 17 IDs from other rosters.
  ACL, ADF, CRB, DOE, DOL, EAB, FR, HHSIG, ICEB, IIO, LOC, OFR, PRC and USDAIG
  have approved bridges. FR and OFR both name the Office of the Federal Register.
  The four codes below keep their exact civic records and have no `fr_resource`.
  Separately, both join keys are empty for NSA because the agency name conflicts
  with the National Shipping Authority.
- Of the 76 congressional organization links, 44 point directly to the Federal
  Register. Approved bridges resolve all 26 SAM.gov and four eCFR targets.
  The [unmatched roster review](../../research/evidence/agency-crosswalks-2026-12-28/unmatched-audit.tsv)
  found no verified counterpart for the Interagency Council on Homelessness
  (`HW00`) or the Commission on International Religious Freedom (`ZP00`).
  Their workforce IDs stay available for full Atlas searches. All links remain
  search-only, including the 30 with approved agency bridges.

| Code | Civic record | Registry decision |
| --- | --- | --- |
| CISA | Federal Hierarchy 500044551 | Homeland Security is its parent. CISA has a separate component record. |
| EIB | eCFR `export-import-bank` | The registry declined this bridge and retained USEIB for Federal Register 151. |
| MEXICO | eCFR `international-boundary-and-water-commission-united-states-and-mexico` | The U.S. section is only part of the binational commission. |
| MKU | Federal Hierarchy 300000070 | The registry held the proposed match to agency 296 for evidence of a statutory rename. |

## Count related terms

The [Atlas binding](../../bindings/atlas/3.1/README.md) preserves each
publisher statement. For example, on printed page 88 of the
[2025 thesaurus](https://www.archives.gov/files/federal-register/cfr/thesaurus-4-1-2025.pdf),
National grasslands lists Natural resources and Public lands under “See also.”
On page 104, Public lands lists National forests and National parks but omits
National grasslands. The [topics API](https://www.federalregister.gov/api/v1/topics.json)
also lists this pair in one direction.

DDK adds 109 reverse links for the thesaurus and 125 for the topics API under
[SKOS rule S23](https://www.w3.org/TR/skos-reference/#S23). The resulting
3,112 directed rows represent 1,556 pairs. Filter `skos:related` rows to
`NativeRelationAssertion` to recover all 2,878 original statements. DDK marks
the inverses as `DerivedRelation`, copies the original date bounds and prefixes
the source statement ID with `urn:refspec:ddk:skos-related-inverse:`.

## How records connect

| RefSpec field | Peer field | Example |
| --- | --- | --- |
| `agency-projection.source_value` | SpicyGov and SpicyRegs `agency-stats.agency_code` | `EPA` |
| `agency-registry-organizations.slug` | SpicyEntities `organization-crosswalk.agency_id` | `environmental-protection-agency` |
| `agency-anchors.anchor` | Congressional Tech `organizations.anchor` | `fr_agency:145` |

RefSpec imports each catalog at its own public lock in [peers.json](peers.json).
These links compare identifiers across releases. A match does not establish
that the peer used this edition of RefSpec. The SpicyRegs statistics table
uses live external data, so counts can change under the same catalog lock.
Historical agencies keep their own IDs. Follow the explicit successor table
for changes, including splits. A missing match is a possible outcome.

## Build and check

Run from this directory. `uv` installs RefSpec from the checkout and adds the
DDK dependencies from [requirements.txt](requirements.txt). The catalog imports
its shared table readers through `refspec.civic`. Keep the cache across builds
and choose a new output directory for each run.

Put `2-6-digit_2022_Codes.xlsx` and `PSC-April-2025-wayback.xlsx` in
`output/registry-real-data-sources/` at the repository root or set
`REFSPEC_REGISTRY_SOURCES` to the directory holding both. The catalog build
checks both workbooks against the registry pins.

```sh
alias ddk='uv run --with-requirements requirements.txt --with pytest python'
ddk publish.py --cache "$CACHE" --output "$WORK/rehearsal"
REFSPEC_DDK_CACHE="$CACHE" ddk -m pytest --confcutdir=. -q test_catalog.py
```

To write just the seven civic Parquet tables, use the same environment
variable or pass the directory explicitly.

```sh
ddk civic_lists.py --civic-sources-dir "$CIVIC_SOURCES" --output "$WORK/civic-lists"
```

The first build fetches missing release members and peer metadata. Reuse
matching originals under `$CACHE/release/` and the exact DDK output sets under
`$CACHE/peers/<alias>/`. A changed digest stops the build. For a new edition,
review the input manifest, table shapes and [field links](catalog.py). Update
the observation timestamp and the peer URLs and locks together. Recheck each
target against the registered viewer and inspect unresolved or ambiguous matches.

## Publish

For a replacement, save the current pointer and its ETag together. Supply
`--prior "$SAVED_POINTER" --prior-etag "$ETAG"` to **both** the rehearsal and
publication commands. Omit these flags only when the pointer is absent.
Review the rehearsal receipt and the public catalog report before publishing.

```sh
unset SPICYGOV_RAW_ROOT R2_ALLOW_SHRINK R2_MIN_SIZE_RATIO
ddk publish.py --cache "$CACHE" --output "$WORK/selected" \
  --prior "$SAVED_POINTER" --prior-etag "$ETAG" --publish "$REHEARSED_LOCK_SHA256"
```

Publication reads `R2_ENDPOINT`, `R2_ACCESS_KEY_ID` and `R2_SECRET_ACCESS_KEY`
from the environment. The adapter writes only inside the RefSpec catalog prefix
in the `spicy-regs` bucket. DDK checks public readback before and after
conditionally updating the pointer. On an interrupted run, check the live
pointer and lock before retrying. Preserve old releases for rollback.

For a new viewer, append [registration.json](registration.json) to the existing
`DDK_CATALOG_REGISTRATIONS` array and preserve the other Worker bindings. An
existing registration follows the pointer. Confirm the RefSpec imports in
[the public ontology](https://ddk.spicygov.ai/api/ontology), read records and
follow each example above. A peer that changes locks needs a fresh reviewed
RefSpec catalog before row navigation resumes.

*Authored by an AI agent acting on mikewolfd's behalf.*
