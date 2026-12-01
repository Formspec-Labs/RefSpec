# Registry evidence follow-up, November 29, 2026

These findings record the November 29 baseline. See the [current release plan](../../PLAN.md) for subsequent gate results and owner decisions.

The electronic Code of Federal Regulations (eCFR) and Executive Order
readers passed focused publisher-source audits. The complete direct audit
finished with eight test failures. The source manifest still declares ten
blockers. The seven deferred agency cases have dated evidence for owner
review.

## Registry qualification

`ecfr.read_text` consumed the retained July 31, 2026 publisher response for
Title 1, Part 18 (15,270 bytes, SHA-256
`32ec60511131ff9f3ac87d2bc6168b9b2dff1df5f177916e8df546f07ae86583`).
Its execution receipt records 144 parsed nodes with that same input digest.
The XML root is `DIV5 N="18" TYPE="PART" VOLUME="1"`. After the authority and
source notes, the first section is `DIV8 N="18.1" TYPE="SECTION"` and begins
with “Original and copies required.” Its native title ancestry is absent, so
the address reader refuses to infer a title. The text test compares the source
map and each native node's text with the XML. [eCFR response](https://www.ecfr.gov/api/versioner/v1/full/2026-07-31/title-1.xml?part=18)

The manifest moved from 80 to 81 modules with publisher inputs after eCFR
qualification and to 82 after Executive Order qualification. The blocked
count moved from 12 to 11 to 10. Thirteen modules have no applicable
publisher inputs. These counts describe manifest declarations.
[Source manifest](registry-real-data-audit-2026-08-03/sources.json)

Eleven missing inputs were restored from the original publishers and verified
against their existing length and digest pins. These are four OCLC FAST
subject-heading change files and seven GovInfo printed U.S. Code titles
(1994 Title 31, 1996 Title 10, 2006 Title 46, 2010 Title 51, 2011 Title 41,
2014 Title 54, and 2017 Title 34). The exact file names and digests appear in
the work scratch directory's `pinned-recovery.log`.

The central raw archive held all five remaining captures. The two eCFR and
two Federal Register requests had returned different bytes, and the November
14 Congress.gov glossary request returned HTTP 403. The retained originals
matched all five expected lengths and SHA-256 digests. They were restored to
the registry’s ignored input directory. A preflight found all 383 declared
file placements present.

| Restored capture | File under `output/registry-real-data-sources/` |
| --- | --- |
| eCFR Title 1 structure | `ecfr-title-1-structure-2026-07-31.json` |
| eCFR title list | `ecfr-titles-zyte.json` |
| Federal Register 2026-15493 | `federal-register-document-2026-15493-zyte.json` |
| Federal Register 96-32865 | `federal-register-document-96-32865-zyte.json` |
| Congress.gov legislative glossary | `congress-legislative-glossary-20261114.html` |

The tracked audit summary remains the prior snapshot. The focused gate
verified the eCFR module using a current execution receipt and rejected that
receipt when the publisher digest or the parsed node count was removed.
The focused registry, eCFR, Executive Order and succession tests recorded
103 passes and the existing audit-summary expected failure. The restored
OCLC files also passed the native snapshot test, which checks all four
change-file counts and the 441,127 resulting records.

After the archive restore, the focused real-data checks passed for the
Congress.gov glossary and the Code of Federal Regulations subject registry.
The glossary ran 19 tests and read all 117 entries. The subject registry ran
44 tests using its restored eCFR and Federal Register responses.

### Complete direct audit

The pinned Python 3.12.9 venv ran
`tools/verify_registry_audit.py --require-real-data` serially across 105 test
files. It finished with 3,235 tests, 3,227 passed, 8 failed, 0 errors, and
0 skipped. Pytest and the auditor both exited 1. The auditor retained its
JUnit report and raw execution receipts in scratch. The direct failures
stopped it before the real-data gate evaluated the receipts or wrote its
consolidated summary. Full-suite execution was outside this run.

Two test inputs outside the registry source manifest caused the direct
failures.

- The OPM PLUM test required `OPM-PLUM-all-data-20260804.csv`. The central raw
  archive supplied the exact 2,737,270-byte export at SHA-256 `4caa6f28…`.
  It was placed at the previously empty pinned path. Its focused test then
  exited 0 with one pass. The 105-file result above is the original run.
- Seven Unified Agenda tests required
  `output/registry-real-data-sources/public-law-roster/public-law-roster.csv`.
  Both the pinned-input manifest and the retained Unified Agenda receipt
  require SHA-256
  `d8563364d385db25c156fac85d77ab16f01700e0a8b6cf90bfe995c55ba210f3`.
  The pinned length is 475,953 bytes. The central archive holds all 63
  source pages. A scratch replay verified their pins and parsed 21,039
  records, matching the retained page receipt. The tested CSV
  serializations failed to reproduce the pinned digest on that first attempt.

The October 24 source-mapping archive supplied the exact CSV. The restore
checked its decompressed length and full SHA-256, installed it atomically,
and rechecked the installed bytes. A separate parser reproduced the same
bytes from the 63 pinned Congress.gov pages. Congresses 57–81 contributed
zero rows in these captures. Congresses 82–119 supplied 21,047 table rows
and 21,039 distinct law numbers. The CSV header reads
`congress,law,date,stat_volume`. Rows sort numerically by Congress and law,
dates use `MM/DD/YYYY`, and all 21,040 lines end in CRLF.

Three volume values explain the first replay's mismatch after sorting.
For PL 88-217 and PL 91-181 the page lists two volumes. The CSV carries the
first populated volume, 77 and 83 respectively. For PL 91-696 the row names
S.3418 and gives December 25, 1970. Its link contains
`/94/statute/STATUTE-89/STATUTE-84-Pg2080-1.pdf`, while the visible label
reads `84 Stat. 2080-1`. The historical CSV carries 89. Reading the volume
directory for linked Statutes citations, and the visible citation when the PDF
link instead wraps the law number in Congresses 118–119, reproduced the pin.
This establishes the historical encoding and preserves the source discrepancy.

Six of the seven named tests passed after restoration. The downstream Public
Law correction check and the separate table-integrity check also passed.
The remaining test, `test_the_receipt_names_the_code_that_wrote_it`, now
reaches the producer comparison. All six oracle digests match. Ten module
digests changed since the recorded producer commit `99bcb513`, and the
current producer tracks three additional modules. A scratch rebuild using the
60 maintained editions passed integrity and producer provenance. It retained
every prior key, added seven legal-authority keys, and changed 1,413 matched
rows across three tables. The actions table was byte-identical. These
substantive changes are under independent source review before any decision
to adopt and repin the candidate.

A diagnostic pass over the retained execution receipts found six issues.
Four modules recorded no successful production call
(`citation_grammar.py`, `identifier_shapes.py`, `iri_minting.py`, and
`oversight_report_types.py`). The Government Accountability Office topic
reader lacked substantive output in the same execution as its pinned input.
The U.S. Code disposition reader lacked execution receipts for eight pinned
PDFs. These are diagnostics from the retained receipts. The ten source
declarations below are a separate inventory of open evidence requirements.

### Declared source blockers

The ten declarations below remain open after the restores. All 383
manifested file placements resolve to 351 existing paths, including all 16
restored files. The preflight rehashed the 16 files against the current
manifest and verified their lengths.

| Module | Evidence still required |
| --- | --- |
| `act_resolution.py` | The raw U.S. Code Popular Names HTML pinned at `50687ac0…`. The retained 11,101,663-byte recapture hashes to `65c5185e…`. The reader uses pinned derived act and source-credit indexes. [Recapture record](usc-regeneration-2026-08-31/README.md#the-16-bytes-accounted-for) |
| `agency_crosswalk.py` | The original 715,080-row `fr_docket_links.parquet` pinned at `b3409f0a…`. The retained stabilization copy hashes to `e55cc0ab…` and has 893,766 rows. The other three sealed inputs are retained. [Preservation record](../../docs/regeneration-inputs.md#the-register) |
| `hand_validated_interpretations.py` | An audit treatment for the committed witnesses and human adjudications under REF-058. The module has no independent publisher input by design. |
| `term_explanation.py` | An independently pinned publisher input for the module under its current audit role. The SEC evidence gap is described below. |
| `unified_agenda_parquet.py` | A raw-to-derived check that binds the receipt to the Parquet reader. `unified_agenda_editions.py` already covers the publisher editions. |
| `usc_act_index.py` | A verified acquisition URL for the retained Office of the Law Revision Counsel (OLRC) Table III release-point 119-73 ZIP. The retained bytes have a digest pin. |
| `usc_section_oracle.py` | Registry manifest entries and current receipt evidence for the 32 retained archives, one USLM release-point ZIP and 31 annual XHTML ZIPs. |
| `uscode_cache.py`, `uslm.py`, `xml_text.py` | An independently pinned publisher input for each of the three modules. |

## Executive Orders

The archived derivation verified its source digests and regenerated all six
derived CSVs byte for byte in scratch. The 6,147 roster records also matched
the runtime reader's source verdicts. The 1939 disposition table contributed
286 records. Its entry for Executive Order 8284 lists the Librarian Emeritus
of the Library of Congress, a November 13 signature and publication at 4 FR
4603 on November 17. The preceding order has its own publication citation.
The following order says it was never received for publication. The rendered
Federal Register page shows the President's signature block, number 8284,
and a separate November 15 filing date.
[National Archives table](eo-roster-2026-08-31/raw/nara-eo-1939.html#8284) ·
[Federal Register scan](eo-roster-2026-08-31/raw/govinfo-FR-1939-11-17.pdf#page=1)

The focused real-data gate now admits `eo_roster.py`. It verifies the
archived derivation script before running it. The replay verifies and records
each of its 136 input paths, lengths, and digests, including two National
Archives pages preserved by the Wayback Machine. The November 1939 GovInfo
scan corroborates the order. The replay uses the National Archives table for
that row.

| Replayed CSV | Records |
| --- | ---: |
| `nara-codification-index-numbers.csv` | 4,162 |
| `nara-order-probe.csv` | 109 |
| `fr-api-numbers.csv` | 1,531 |
| `gap-numbers.csv` | 223 |
| `nara-disposition-1939.csv` | 286 |
| `roster.csv` | 6,147 |

The receipt compares all six output digests with the archived pins and
links the replayed roster to the 255,242-byte buffer the reader actually
loaded from `derived/roster.csv`. The test compares every runtime verdict,
window, and source with the replay. A verified load must have digest
`967ad595326ea37bb368357f7da6253fe292123e305c95c346bf152254e20c9d`.

The focused command exited 0 with 48 passes. The same command exited 1 for a
missing retained capture, a one-byte change to a retained capture, and an
omitted source mapping. The tests also reject receipt evidence with missing
raw reads, missing replay outputs, a changed reader path or digest, or a
single routing verdict. The eCFR regression gate exited 0 with 41 passes.
The scratch directory holds the focused receipt, refusal logs, and replay
files under `eo-gate-checks-r3e6qyv2/`.

```sh
uv run python tools/verify_registry_audit.py --module eo_roster.py \
  --require-real-data --scratch-dir "$scratch_dir" \
  --output "$scratch_dir/eo-focused-accepted.json"
```

[Archived derivation](eo-roster-2026-08-31/README.md)

## SEC release identifiers under REF-070

The SEC's indexed Administrative Proceedings listing identifies the November
23 David Williams order with Securities Act release `33-11456`, Exchange Act
release `34-106959` and proceeding file `3-22793`. The SEC's separate
administrative summary identifies the same respondent and proceeding. The
prior direct requests for the index and order received HTTP 403. The SEC
documents the Federal Register API as another official source for SEC
materials published in the Register. Two API queries for November 23–29,
using the exact proceeding number and the respondent plus company name,
each returned zero records. The responses are retained in scratch.
[SEC administrative summary](https://www.sec.gov/enforcement-litigation/administrative-proceedings/33-11456-s) ·
[SEC order listing](https://www.sec.gov/enforcement-litigation/administrative-proceedings) ·
[SEC data resources](https://www.sec.gov/data-research/sec-data-resources)

Routing remains blocked. It needs an authorized capture of the SEC index
pages for a stated window and a linked order specimen. Check the surrounding
index row, all release series and numbers, the order header and the actual
link in each case. One order may carry several release numbers and a
separate proceeding number.
[REF-070](../../docs/decisions.md#ref-070-a-handed-term-is-answerable-only-where-a-directory-of-instances-exists-and-the-top-families-are-blocked-on-acquisition)

## Seven succession cases for owner review

The Federal Register IDs come from the digest-verified August 15 roster.
The evidence below supports proposed dates and recipients. The owner
adjudication files continue to record the previously approved decisions.
[Held Federal Register roster](../../tests/fixtures/federal_register_native_controls/fr-agencies-2026-08-15.json) ·
[Deferred cases](../../plans/agency-registry-batch-2-adjudication.md#b-defer-to-the-succession-batch)

| Original | What the official source establishes | Remaining decision or dependency |
| --- | --- | --- |
| FR 198 Food and Consumer Service | The summary and dates on printed page 9721 put the renamed Food and Nutrition Service (FR 200) into the 7 CFR chapter II heading effective November 25, 1997. April 27, 1998 applies to the rest of the rule. [63 FR 9721](https://www.govinfo.gov/content/pkg/FR-1998-02-26/pdf/98-4949.pdf) | Review `198 → 200` with the 1997 date. The accepted `200 → 625` event then supplies the later step. Any separate 1994 reverse event would require modeling the earlier FNS separately to avoid a cycle. |
| FR 258 International Development Cooperation Agency | Sections 6561–6562 date abolition to April 1, 1999, exempt the Agency for International Development (FR 6) and Overseas Private Investment Corporation (FR 397), allocate funds to State (FR 476), transfer oversight functions concerning the investment corporation to the aid administrator, and return other authorities to their pre-1979 holders. Executive Order 13118 also transfers specified delegations and states when they take effect. [22 U.S.C. ch. 74](https://www.govinfo.gov/content/pkg/USCODE-2024-title22/html/USCODE-2024-title22-chap74.htm) · [64 FR 16595](https://www.govinfo.gov/content/pkg/FR-1999-04-05/html/99-8547.htm) | Review State and the aid agency as scoped recipients. Trace the statutory reversion separately before calling the endpoint list complete. The investment corporation's exemption does not make it a direct recipient. |
| FR 140 Energy Research Office | The source credit and amendment note for 42 U.S.C. § 7139 record Public Law 105-245, § 309(a), enacted October 7, 1998, changing the Office of Energy Research name to Office of Science. [42 U.S.C. § 7139](https://uscode.house.gov/us/usc/119-120/t42/s7139/) | The roster uses the short name OER. No exact Office of Science endpoint appeared in the five held rosters. The event needs a qualified endpoint. |
| FR 568 Ocean Energy Management, Regulation, and Enforcement Bureau | The rule's background and dates on printed page 64432 put the remaining bureau split into Ocean Energy Management (FR 575) and Safety and Environmental Enforcement (FR 576) on October 1, 2011. The former Minerals Revenue Management component transferred its functions to the Office of Natural Resources Revenue (FR 586) on October 1, 2010. The rule describes the bureau continuing through the later split. [76 FR 64432](https://www.govinfo.gov/content/pkg/FR-2011-10-18/pdf/2011-22675.pdf) | Review the two-result 2011 event. Keep the 2010 transfer as scoped evidence. The pinned roster has no Minerals Revenue Management record. A scratch replay of the released dated lookup showed that treating the 2010 transfer as full succession of FR 568 would hide both actual 2011 successor organizations. |
| FR 452 Resolution Trust Corporation | The Federal Deposit Insurance Corporation (FR 164) says it succeeded as conservator or receiver when the trust terminated December 31, 1995. Corporate assets went to the separate resolution fund that it manages. The notice calls January 1 the first day after termination. [61 FR 53494](https://www.govinfo.gov/content/pkg/FR-1996-10-11/html/96-25726.htm) | Review the termination date and scope the relation to those functions and the fund-management role. |
| FR 31 Arms Control and Disarmament Agency | Section 6511 abolishes the agency on April 1, 1999. Section 6512 transfers the agency's and director's functions to the Secretary of State (FR 476). The source credit gives the separate October 21, 1998 enactment date. [22 U.S.C. ch. 74](https://www.govinfo.gov/content/pkg/USCODE-2024-title22/html/USCODE-2024-title22-chap74.htm) | Review `31 → 476` effective April 1, 1999. |
| FR 290 Mines Bureau | The January 26, 1996 appropriations law funds transfers to the Bureau of Land Management (FR 275), Geological Survey (FR 212), and Department of Energy (FR 136). The Title 30 transfer note limits the later Energy transfer to stated functions and facilities. Geological Survey testimony describes the 1996 minerals-information transfer. The National Institute for Occupational Safety and Health describes taking up mining safety research and the Pittsburgh and Spokane laboratories. [Public Law 104-99](https://www.govinfo.gov/content/pkg/PLAW-104publ99/html/PLAW-104publ99.htm) · [Title 30 transfer note](https://www.govinfo.gov/content/pkg/USCODE-2024-title30/html/USCODE-2024-title30.htm) · [Geological Survey testimony](https://www.govinfo.gov/content/pkg/CHRG-112hhrg66924/html/CHRG-112hhrg66924.htm) · [Institute account](https://archive.cdc.gov/www_cdc_gov/niosh/enews/enewsv8n5.html) | Distinguish funding, closure, and effective transfer dates. Resolve each recipient's exact scope and the missing institute endpoint. |

The official captures, digests, and rendered pages reviewed for this record
are in the work scratch directory's `publisher/` and `render/` folders.
