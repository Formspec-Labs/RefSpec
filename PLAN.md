# RefSpec plan

**Read first:** [AGENTS.md](AGENTS.md) for working doctrine, the
[decision ledger](docs/decisions.md) for why anything is the way it is.
Longer-running plan detail is in [plans/](plans/) — start with
[validation-cost-reset-plan.md](plans/validation-cost-reset-plan.md) and read
its CONTINUATION header.

## Current status — 2026-11-30

### Release complete

The public [offline installer for Linux x86-64](https://data.spicygov.ai/refspec/releases/2026-11-30.1/refspec-0.1.0.dev30-spicygov.2-linux-x86_64.zip) installs with CPython 3.12. Extract the ZIP and follow its README. An isolated Linux container installed it with networking disabled, verified the four Agenda tables, and returned the dated findings for agencies 140, 258 and 290. The public download matched SHA-256 `bf0abe28414efb8a161d8c9d3928e58eafa0986b39e4e3930554817384ab24d4`. [Public readback](research/evidence/offline-installer-2026-11-30.json)

SpicyDocs merged the portable evidence paths at `0f0606f0`. The full local check passed 20,304 tests, and the upstream check passed. RefSpec release source `f090808a` pins the public wheels. [SpicyDocs PR 72](https://github.com/mikewolfd/spicy-docs/pull/72)

Historical input recovery is closed. The rebuilt inputs reproduce the released lookup results. The August hashes below document the original inputs. [Replay measurements and source pins](research/evidence/registry-historical-replay-2026-11-30.json) · [Reproduction steps](docs/regeneration-inputs.md#november-30-historical-replay)

The rebuilt HTML, docket links, and derived tables are available in the local rebuild directory. The [verification receipt](research/evidence/registry-rebuilt-inputs-2026-11-30.json) records the input digests and comparisons with the frozen outputs.

| Historical input | Verified result | Original input recorded in August |
|---|---|---|
| U.S. Code Popular Names HTML | All 20,865 parsed entries match. Four derived keys differ in punctuation and agree after lookup normalization. | 11,101,679-byte HTML, SHA-256 `50687ac0116114b1d16ce59460f6092539cb00977c0c428e574a874b81e018b4`. |
| Federal Register docket links | Two retained Federal Register snapshots independently yield 715,080 links through July 22. All five August 2 crosswalk output files match byte for byte. | 82,748,978-byte Parquet, SHA-256 `b3409f0ada792a8c9534edcf87c290a8b39e482e4803f08656bfa9de4504fd45`. |

### Delivered and verified

The [SpicyGov release download](https://data.spicygov.ai/refspec/releases/2026-11-30.1/refspec-data-2026-11-30.1.zip) returned HTTP 200 and matched SHA-256 `0e2c0c3cd129c7de1cef5e707f5dd1e3a0a429e9d54714f8160b048880912052`. It includes the registry, dated agency history, evidence for human-reviewed interpretations, and the Agenda tables. The private Linux wheel bundle installs with CPython 3.12 on x86-64.

SpicyGov’s hosted `lookup_agency` passed ten dated checks after all five container instances reached image `sha256:dbd68abf531267038e8107f2423ad090632c40d7bd3138c824a1b52adef1e21e`. A March 30, 1996 Mines Bureau lookup returns three dated transfers and the closure, with the whole-agency successor unresolved. The deployed service passed its financial known-value query and error recovery with all 71 views compatible. [Image qualification](https://github.com/mikewolfd/spicy-regs/actions/runs/46455527170)

[SpicyRegs PR 363](https://github.com/mikewolfd/spicy-regs/pull/363) merged at `5c4d2339360ec20fa9801e37bee1d2af0c7f8f2f`. All eight unit-test groups, lint, join checks and the data dictionary check passed. The separate live dictionary integration check reported the same ten receipt descriptions on the base revision and the PR revision. [Main CI run](https://github.com/mikewolfd/spicy-regs/actions/runs/46455784968)

The content-addressed RefSpec input bucket returned “specified key does not exist” for both remaining historical digests. The retained SpicyGov docket generation manifests also yielded no match. [Historical pins and recapture evidence](research/evidence/registry-follow-up-2026-11-29.md)

The local release branch `codex/refspec-spicygov-20261130` reproduced all four Agenda files from a clean Git checkout. Source commit `ab5e7ccf8c4b3054ca2482fbe0ba532fac10880d` and the installed wheel produced identical module, reference, source and output hashes. The release-branch registry gate passed 179 tests, including a fresh October 2025 publisher XML replay checked against the selected action rows. The primary checkout retains the previous canonical producer and tables.

The September 26 OLRC capture recorded a successful GET and the same 14,966,992-byte ZIP as the August input. It establishes the distribution URL for those bytes.

SpicyDocs merged the parser fix at `bcd1e8b1`. Seven regression cases
reproduced the defect. All 228 grammar tests passed after the fix. The full
local repository check recorded 20,304 passed, four skipped and 51
deselected. GitHub checks passed on the pull request and on merged main.
The merged parser matches the selected wheel byte for byte (SHA-256
`5be37b1538730bd8857a4f29eaa72d60d44489792d60c698f738e4963ca733e5`).
Upstream’s `unified_agenda.records` and `unified_agenda.projection`
have different digests from the selected receipt. The upstream-based build
therefore has its own producer receipt.
[SpicyDocs PR #71](https://github.com/mikewolfd/spicy-docs/pull/71) · [Merged-main check](https://github.com/mikewolfd/spicy-docs/actions/runs/46450202972)

### November 30 closure checks

Local `main` includes the registry and approved succession handoffs at
`b0983d42`. The registry candidate at `84a468c8` passed its twelve
affected real-data gates with 1,329 direct tests and zero skips. The
additional term-router gate binds the public OMB lookup for `0581-0006`
to the original November 29 inventory XML. It returned the publisher’s
request identifier, title and agency code. All 94 direct tests passed.
The verifier rejected a changed input digest and a detached execution
receipt. The committed eCFR regression also passed the 41-test direct
gate on the primary checkout. At that checkpoint five rows in the generated manifest were
open. They covered the Popular Names source, agency crosswalk originals,
curated-witness policy, Agenda producer adoption and the Table III
acquisition URL.

The approved succession loader on local `main` reproduced the reviewed
candidate byte for byte. Six renderer tests passed. The joint replay
verified the four effective dates and both FR568 recipients. The
separate committed disposition reader passed its 68-test publisher replay.
The owner subsequently approved the scoped FR140, FR258 and FR290 decisions. The four approved cases
are available through the explicit admission command.
[Admission command](plans/agency-succession-four/README.md)

The registry inventory passed. Initial reruns of the six receipt gaps
passed all 1,092 direct tests and reproduced each evidence refusal.
Three public SpicyDocs facades and the oversight report reader emit no
successful call receipt in these runs. The GAO topic detail has a
pinned input and parsed output but no recorded collection count. The
U.S. Code disposition consumer uses derived tables, leaving the eight
publisher PDF inputs absent from its execution receipts.

Five receipt repairs passed their real-data gates in private scratch.
The tests measure delegated calls, the published oversight report types,
and the single parsed GAO topic against its own page digest. The
Executive Order replay also passed. The combined private registry
candidate passed eight real-data gates with 1,105 direct tests and no
skips. Its built wheel verified all 7,649 historical OMB control numbers
and preserved the modern request identifiers. The U.S. Code cache verified the
exact Title 1 ZIP and its XML. The USLM and shared XML readers also used
the exact member and mapped 3,212 nodes each. Their two gates passed 72
tests, and the verifier rejected changed archive and member pins.

All nine U.S. Code disposition tables now reproduce byte for byte from
the eight original PDFs. The remaining Title 49 front-matter table
required the retained Poppler 26.06.0 and PyArrow 23.0.0. Its 3,102 rows
and sealed digest matched. The normal real-data audit passed 68 tests,
recording each PDF and Parquet digest with a measured reader lookup.
It rejected an omitted table, a changed source or output pin, and a
lookup detached from its evidence. Use the fastest available Apple
Silicon machine if publisher research needs OCR. These checks used
publisher text and rendered page checks.

The U.S. Code section oracle now has 32 archive pins in the private
manifest. The audit hashes the retained archives and their recorded
generation files, then exercises all six pinned tables with the current
reader. The receipt names the historical row-by-row reproduction as
the derivation evidence. The file checks rejected a missing ZIP, altered
ZIP bytes, an altered reproduction record, and a missing Parquet.

The user-selected original Agenda package set passed offline on Linux
x86-64. The installed checks read the four exact tables, reproduced a
source-backed citation, accepted the original receipt and refused a
missing reference. Both Agenda source snapshots have local lint patches
with preserved behavior. Adopting source with a changed digest requires
a new producer receipt. RuleSpec source and wheel checks passed. A
private digest-pinned wheelhouse can carry the exact bytes for release
review once its destination is approved.
The local Linux handoff contains all 43 exact wheels, the four selected
tables with their receipt, and all six lookup references. All 58
manifest members matched the retained bytes.
The selected wheel carries Agenda producer `24e271cd`. The committed
registry source carries `36d5f1ba`, and the registry working copy carries
`36e67dc4`. The selected receipt belongs to the first of these.

All 60 retained publisher editions matched the selected receipt, and the current
reader parsed 3,954 records from the October 2025 edition. The source
registry gate still needs the adopted producer, its six references and a
matching receipt.

The curated interpretation reader passed all 93 current witness tests.
Its manifest still needs a policy for human adjudications backed by
committed witnesses. The known Popular Names and agency crosswalk source
files did not resurface in a scoped local scan. The Table III archive
has an exact byte pin and still needs its original acquisition URL.

The RefSpec dev28 release and its SpicyRegs rollout are complete. RefSpec #4
merged at `41f965e4`, shipping the lexical `us-civic-core` vocabulary pack,
Agency Registry View 1.5, and the release bundler. SpicyRegs #352 merged at
`af216894` and records the hosted image pin. Live readback confirmed 12 tools,
compatibility with all 71 Federal Election Commission views, and working
concept lookup and identifier explanation. [RefSpec release PR](https://github.com/Formspec-Labs/RefSpec/pull/4) · [SpicyRegs release PR](https://github.com/mikewolfd/spicy-regs/pull/352) · [Vocabulary pack guide](docs/vocabulary-pack.md)

The outstanding registry work includes source acquisition and qualification
for unresolved identifier families. The owner approved four agency
succession cases, and a local sealed view passed with their exact decisions.
Three further cases still need owner review. [Batch 2 decisions](plans/agency-registry-batch-2-adjudication.md#b-defer-to-the-succession-batch)

The structural registry check passed for the 106-module manifest. The eCFR
text reader verified 144 parsed nodes against the retained July 31 Title 1,
Part 18 publisher response. With Executive Orders and the OIRA inventory
admitted, the manifest lists 83 modules with publisher inputs, 10 blocked,
and 13 where publisher inputs do not apply. Eleven exact captures were
restored from OCLC and GovInfo, and five more from the retained raw archive.
All 383 earlier placements and the new OIRA original are present.
The complete direct audit finished with 3,227 passed and 8 failed across
105 files, exit 1. The failures exposed two additional test inputs outside
the source manifest. The pinned OPM PLUM export was restored and its focused
test passed. The exact 475,953-byte Public Law roster was restored from an
October archive and independently reproduced from all 63 pinned pages. Six of
the seven affected tests now pass. The remaining test finds ten changed and
three newly tracked producer modules in the Unified Agenda build receipt
comparison. All six oracle digests match. A scratch rebuild from the 60
maintained edition pins passed integrity and the previously failing
provenance test. Every retained logical key matched. The candidate adds
seven legal-authority keys and changes values in three tables. Independent
source review held the candidate. It confirmed 32 newly wrong, unsupported,
or incomplete legal-authority results and left 231 ambiguous export-control
readings unverified. The shared parser candidate fixed repeated title
markers and malformed range endpoints. RefSpec rebuilt all 60 pinned
editions with the repaired grammar in scratch and verified 800,581
authority rows. The five canonical outputs retain their previous digests.
A separate current SpicyDocs candidate built with the CI-pinned tool,
matched all 613 installed source and resource files, and passed 537
packaged citation tests. Both reported examples passed via RefSpec's
normal citation entry point. The local wheel has not been adopted.
The downstream producer repair rebuilt all 60 editions in scratch.
It preserves note scope on 28 rows, records both successors from the full
printed pinpoint list on two rows, withholds dispositions for 231 ambiguous
export-control readings, and corrects six act labels. Compared with the
verified grammar repair it changes 960 legal rows and keeps every key.
The other three tables are byte-identical. Three consumer tests still
disagree with the new aggregate counts. Independent source review held
the candidate for 328 keys. Four historical ranges publish successors
outside the printed bounds, 47 amendment rows mix clauses or lose a
section, and 277 ordinary rows omit their separate printed notes. An
isolated rebuild passed the receipt verifier and 195 focused checks.
An exact XML readback confirmed all 328 cases. The rebuild held four
unsupported range endpoints, restored 277 omitted notes, and fixed all
47 amendment cases. Compared with the prior scratch build it adds 291
keys, removes zero, and changes 814 existing legal rows. All three other
tables match byte for byte. The wider audit traced all 1,105 changes
to the source, including 14 more printed notes. The audit found six
Appendix markers misread as range endpoints and nine paired Executive
Order citations with incomplete or incorrect section lists. The
publisher XML also supports explicit section assignments on 15
amendment rows that the scratch build leaves empty. A fresh isolated
rebuild passed its receipt verifier and 199 focused checks. Independent
readback matched all 800,872 legal keys and the hashes of the three
other tables. The review confirmed the original 328 source checks,
the Appendix scope corrections, and the nine paired Executive Order
citations. It found a further printed section, §7(b), in nine editions.
The candidate cleared it from the adjacent CFR row and still omitted
it from Executive Order 12580. A separate replay recovered all 15
explicit amendment sections across 202 distinct texts, with no
other assignment changes. The third build combined both repairs.
All 209 focused tests passed, and the full 60-edition rebuild
passed the receipt verifier. Compared with the second candidate, it
changes exactly 24 stated sections and retains all 800,872 legal keys.
Exact publisher readback confirms the 15 amendments and nine Executive
Order sections. Independent readback confirmed all 24 assignments and
the three adjacent citations that must keep their own sections. The
other three tables match byte for byte. The stated-act census now checks
all 17 source-backed reclassifications. The CFR note census now rebuilds
coverage from each filing's own published CFR references and verifies
the archived notes against their receipt. The sealed build passes nine
of 12 consumer checks. The three open checks cover historical ranges.
Independent review matched all changed CFR note verdicts to the pinned
reader. It also confirmed that historical whole-range results include
printed statutory note entries under the existing rules. Two malformed
filings still publish a historical answer for a standalone §49 while
leaving their printed range unread. A narrowly scoped refusal is in
local verification.
A separate audit confirmed 33 misassigned
citation sections in 17 fields using alternative amendment wording.
The focused replay verified 70 corrections against original editions,
including 11 literal law names and 26 individual assignments the source
leaves unpaired. The malformed-range refusal changed exactly two rows in
a replay of 1,775 candidates and controls. The fourth build combined
both repairs and passed independent receipt and source verification.
It changed exactly 72 reviewed rows, preserved the previous 24 fixes and
all 800,872 legal keys, and left the other three tables byte-identical.
All 213 focused RefSpec tests and 11 shared parser tests passed.
After the source-backed historical test updates, all 12 consumer checks
passed against the sealed fourth artifact. The broader module gate has
started against the candidate and pinned publisher data. Its first
failure compares the prior artifact's 800,579 total with the verified
800,872 keys in the new build. The full run passed 165 of 177 Parquet tests,
plus the 60-edition publisher readback. The maintained publisher-owner
gate also passed all ten tests with clean receipts. The twelve first
failing Parquet assertions all match historical canonical values. One
assertion still expects the published Appendix range to stop at its
first section. A source-backed tests-only pass clears 11 of the 12
failed functions in scratch and still passes all 12 on the retained
canonical artifact. The remaining check exposes a producer defect in
the October 2025 filing `7100-AG96`. Its explicitly numbered-law
section 4012 also appears on preceding U.S. Code citations. A one-thread
replay identified the same issue in ten publisher fields. The verified
patch removes 87 copied sections and preserves all ten numbered-law
assignments. The fifth build sealed that exact change. Independent comparison
found all 800,872 legal keys unchanged, preserved the earlier repairs,
and matched all three other tables byte for byte. All 12 scoped consumer
checks passed. The full isolated Agenda and publisher gate passed all
179 tests with zero failures or skips. A uniquely labelled local
SpicyDocs wheel matched every shared producer pin, passed the actual
fifth-artifact verifier and passed a source-backed ownership test.
The held released wheel reports grammar drift in the same verifier.
The paired local RefSpec and SpicyDocs wheels also verified all 15
producer modules with the six exact external inputs. Both imports
resolved from the install target. Release adoption remains open.
Pinned uv accepted the local lock offline. A real solve reproduced
all 57 package names and 213 registry artifact pins. The six lock
changes describe the two local wheels. The locked dry run also
exercised the optional vectors group.
A clean Python 3.12 environment installed all 42 frozen runtime
dependencies offline and the exact RefSpec wheel. The installed
verifier matched the fifth build to its receipt with all six external
inputs in place. A separate vectors install added NumPy 2.5.2 and
passed the same verifier. Dependency checks passed in both environments.
The primary Agenda edits match the archived starting patch byte for
byte. A rehearsal on scratch copies of the exact current primary
files reproduced the qualified fifth producer, tests and fixture.
Both patches applied and the installed verifier passed. Seventeen
unrelated primary edits were preserved. The source and package
patches are ready for the chosen combined release source.
A local combined wheel now verifies the fifth Agenda tables with the
current primary package sources. Both clean frozen installs passed.
Installed OMB inventory, term explanation, and civic vocabulary lookups
passed, including a two-request result across agencies and a dated miss.
The historical tables still match their own receipt. The verifier finds
13 producer module differences between that receipt and the combined install. The
November 30 selection for release review is the verified combined package,
its paired SpicyDocs wheel, and the sealed fifth tables. The release
review binds those exact artifacts and the six required reference
inputs. The final distribution version and release execution remain
open.
The selected manifest seals the two wheel files, four Parquet tables,
the fifth receipt, and all six required reference inputs. A fresh
scratch read with the selected wheels passed the maintained verifier.
The verifier refused a missing table control.

Keep the selected package pair scoped to the RefSpec review. SpicyRegs
builds its own Agenda table from publisher XML through SpicyDocs. On two
exact editions, all 9,090 ordered record keys and 18 other columns matched
with the selected wheel. It lost 251 parent values, 32 populated child
lists, 1,014 populated deadline lists, and 8,075 explicit empty deadline
lists. The wheel also omits modules used by SpicyRegs for legal references
and Congressional Budget Office data. A separate scratch wheel applied the
Agenda citation repair to the exact SpicyDocs source that SpicyRegs uses.
It preserved all 9,090 normalized rows and both malformed-input refusals,
restored the module imports, and passed the selected RefSpec citation
sample. Adopting that wheel in RefSpec needs a newly pinned package and
producer receipt. The first dependency check exposed two additional
requirements. The corrected isolated install uses the exact RuleSpec
Artifacts 1.1.3 and `inflate64` artifacts pinned by SpicyRegs. Its offline
lock check, frozen install, dependency check, and named Agenda and OMB
consumer probes passed. The normal producer then authenticated all 60 editions
under that installed pair. All four new Parquet files match the selected
baseline byte for byte across 241,726 actions, 671,959 timetable rows,
445,087 Code of Federal Regulations references, and 800,872 legal authorities.
The new receipt passed the installed verifier without producer drift. The
watchdog recorded a 170.5-second run, 6.77 GiB peak resident memory and an
empty process group at exit. The chosen release-review pair remains pinned
above. The alternate pair is qualified for separate package review.
Installed dependency checks qualified the alternate pair on macOS ARM64.
Both package selections produced identical Federal Register artifact and
Parquet digests and rejected the damaged inputs. The alternate SpicyDocs
IRS reader decoded both supported ZIP compression methods and rejected
corrupt checksums. All seven RefSpec console entry points loaded without
the optional native decoder. The initial offline Intel check stopped because
the exact wheel was absent. The two locked wheels are now retained and
passed offline target staging for Intel macOS and Linux x86-64. An offline
Linux x86-64 container under emulation loaded the exact compiled extension
on CPython 3.12.12. On Intel macOS under Rosetta, the signed Python Software
Foundation CPython 3.12.10 framework loaded its exact compiled extension
from private scratch. Both runs decoded the known method-9 member with
the expected bytes and checksum, detected the truncated stream, and
verified protected input digests before and after. The reviewed RuleSpec
wheel distribution path remains open.
The alternate frozen export identifies 44 required distributions for
each x86-64 target. The audited paths contain five exact compatible
wheel archives per target. The lock includes compatible wheels for the
remaining packages. Four require additional target-specific binary
archives in the audited scope. The exact RuleSpec Artifacts 1.1.3 wheel
matches the copy tracked in SpicyRegs.
The full Linux x86-64 offline installation passed with all 44 locked
packages. The run exercised seven installed console entry points,
the five native extensions, maintained Agenda and OMB examples, and
the selected Agenda artifact against its receipt. The verifier
reported the two known producer-module differences. The same 44-distribution
installation and maintained controls passed on macOS x86-64 under Rosetta
with exact target binary wheels. Both target runs cleaned up the private
runtime and verified the selected artifact pins.

The canonical tables and sealed summary
retain their prior snapshots pending adoption. The isolated fifth install has passed the verifier.
[Registry source manifest](research/evidence/registry-real-data-audit-2026-08-03/sources.json) ·
[Direct audit evidence](research/evidence/registry-follow-up-2026-11-29.md#complete-direct-audit) ·

The Executive Order reader passed its focused real-data gate, exit 0 with
48 tests passed. The replay verified 136 retained publisher responses and
reproduced all six archived CSVs in scratch. The receipt ties the replay to
the exact canonical roster buffer the reader parsed and to all 6,147
matching verdicts. Missing, drifted, and unmapped sources each exited 1.
The 1939 National Archives table accounts for 286 records, including EO 8284.
The Federal Register scan confirms the November 13 signature and publication
on page 4603.
[Executive Order qualification](research/evidence/registry-follow-up-2026-11-29.md#executive-orders)

For REF-070, the SEC Administrative Proceedings index shows release numbers
`33-11456` and `34-106959` on the same order for proceeding `3-22793`. A local
capture attempt received HTTP 403 from both the index and the order. The next
acquisition should retain the index pages for a stated date window and a
linked order specimen, then verify each series and number against its actual
document link. Preserve multiple release numbers per order and the separate
proceeding number. SEC routing remains blocked on that source capture.
[SEC index](https://www.sec.gov/enforcement-litigation/administrative-proceedings) · [SEC order](https://www.sec.gov/files/litigation/admin/2026/33-11456.pdf)

The SEC identifies the Federal Register API as an official alternate for
its published Federal Register material. Queries for the proceeding and
the respondent and company returned zero records for November 23–29.
The SEC also publishes an Administrative Proceedings feed and an older
XML archive. Direct November 30 reads of the current feed, legacy feed,
and 2013 download each returned HTTP 403. The retained receipts identify
the refusal pages. Routing still needs admissible publisher bytes.
[SEC feeds](https://www.sec.gov/files/about/secrss.shtml) · [SEC archive data](https://www.sec.gov/data-research/sec-markets-data/sec-administrative-proceedings-2009-through-2013)
Two indexed views of the official chronology agreed on 13 entries for
November 23–29. Both put `33-11456` and `34-106959` on one David Williams
order. The indexed order header confirms the two release series and the
separate proceeding number `3-22793`. A further documented archive route
failed at DNS. Qualification still needs the original index HTML and linked
order PDF to verify the link and exact publisher bytes.
[Official chronology](https://www.sec.gov/enforcement-litigation/administrative-proceedings?order=field_publish_date&page=187&sort=asc)

A browser check followed the rendered SEC index link to the official
order and confirmed both release numbers and proceeding number. Both
direct downloads still returned HTTP 403. The refusal receipts preserve
the raw acquisition boundary.
Dated official evidence is available for all seven succession cases.
On November 30 the owner approved the four cases in a single review packet. It covers
the abolished Arms Control and Disarmament Agency, the 1997 Food and
Consumer Service rename, the Resolution Trust Corporation succession, and
both results of the 2011 ocean-energy bureau split. The packet preserves
the accepted FR 200 event and decision bytes. The existing dated lookup
returns both successors from October 1, 2011 and keeps the earlier revenue
transfer as context. The local renderer now displays both results and
their functions under one event decision. Six focused tests passed in
the primary checkout, including byte-for-byte regeneration of the
existing sheet. The four new decisions match the reviewed event digests
and preserve the prior Food and Nutrition Service decision. The maintained
loader, view builder and authenticated Parquet reader passed against the
local candidate. The release has fourteen events, up from ten, and retains
both results of the ocean-energy split. All four effective-date checks
passed. The release checker rejected a missing decision, a stale decision
and a wrong view manifest digest. The original released view rebuilt to
its existing pin. Local integration landed at `b0983d42`. Publication awaits owner authorization.

The private succession candidate at `ec7eb501` packages the four
decisions, retained publisher evidence, and the split renderer. The
two-commit patch reproduced its tree from the released base. All six
focused tests passed, and the sealed view verified 14 events and 20
result rows. Admission refused altered publisher bytes before writing
output.

Three verified source supplements are ready for scoped review. The
Office of Science memo distinguishes the October 7 statutory rename
from DOE's October 28 confirmation of the `SC` routing symbol. The
original OPIC delegation confirms its listed functions and consultation
condition. The Bureau of Mines chronology distinguishes temporary
management, statutory vesting, personnel transfer and organizational
transfer.
For development cooperation, the source audit traced all 20 citation
groups in the 1979 plan. The 1999 law assigns the specified funds to
State and the former director’s investment-corporation oversight functions
to the U.S. Agency for International Development. The investment
corporation retained its earlier operating delegation. The owner can
review the two named transfers with those scopes. An unrestricted
succession still needs an owner decision on scope and treatment of the
other authorities. The isolated draft separates the April 1, 1999
abolition, the two transfers authorized by section 1412, and preservation
of section 1-6 of the earlier delegation. It passed 30 scope checks and
ordinary lookup controls without changing the whole-agency result. The later source supplement verifies the original delegation. The
post-abolition consultation role and residual recipients remain open.

For Energy Research Office, the 1998 law identifies
the Office of Science and the Department of Energy publishes its
organization code `SC`. The five held rosters still lack that office.
The current release accepts a distinct successor record from a
qualified Federal Register roster. Using `SC` from DOE instead needs
an admitted DOE organization source and support for a dated event
between the two publishers' records.
An isolated draft binds DOE's Office of Science code `SC` to its retained
organization source and the statutory rename to October 7, 1998. Its
explicit draft reader resolves the Office of Energy Research before that
date and DOE `SC` from that date. The ordinary Federal Register lookup
keeps FR 140 and its existing routing behavior. The release guard refused
the cross-publisher endpoint, and the decision validator refused missing
approval. The draft also distinguishes `SC-1`, the director's office, from
the Office of Science and the separate Office of Science and Technology
Policy. Production use needs an admitted DOE source and owner-reviewed
support for cross-publisher dates.
For the Bureau of Mines, Interior's orders establish the transfers of
selected minerals information and analysis to the Geological Survey on
November 13, 1995, Alaska public-land mineral assessment to the Bureau
of Land Management on January 19, 1996, and Helium Operations to that
bureau on March 12, 1996. The source record dates the operational
closure to March 30. The April Energy law limits the transfer to
specified functions and sites and leaves the exact date to the Office
of Management and Budget. The September law vests only the mine health
and safety research in Health and Human Services. The institute that
took up the work in October has no exact record in the five held
rosters. The three order-based transfers are ready for separate owner
review. The current succession format gives all results one effective
date. Three separate order-date events for the same agency also
produce one decision key. Giving those events distinct keys in a
scratch replay still made the dated lookup follow the first transfer as
the full succession, omitting both later transfers to the Bureau of Land
Management. Release needs to preserve each transfer's function and date
while keeping the original organization available through later dates.
A 12-date scratch replay passed all three boundaries when the test
selected the function before calling the maintained date walker. The
current model refuses keeping the original among its results, and the
civic-pack adapter drops function text from existing split events.
Release needs a reviewed function-transfer record and a reader that
applies the date for the selected function. Operational closure is a
separate dated fact.
An isolated candidate now writes three source-pinned function transfers
and a separate closure fact. The draft reader passed 48 function-and-date
checks. It kept the two Bureau of Land Management transfers distinct and
returned an unresolved destination for other functions after closure. The
ordinary dated responses and unconditional routing matched the held view.
Release admission refused the unadjudicated draft. Owner decisions and
verification of the published reader, civic pack and public API remain open.
[SEC alternate and succession evidence](research/evidence/registry-follow-up-2026-11-29.md)

The November 29 OIRA Current Inventory Report now provides a pinned source
for an OMB control-number lookup limited to that report. The retained XML
contains 10,780 requests under 8,637 control numbers and 31,504 collection
titles. Fifty-four numbers appear on multiple requests. A lookup must keep
those requests distinct and report a miss only within the captured inventory.
The integrated lookup retains all request and collection entries in a
599,273-byte resource. The combined package and registry qualification passed
117 tests with one expected failure against the older sealed summary. The
primary checkout matched all 15 verified candidate files and passed the
manifest check and the six OIRA source tests. Historical coverage and a
release remain open. [Publisher XML Reports](https://www.reginfo.gov/public/do/PRAXML)

The National Archives holds six original pages from OIRA's January 3,
2001 inventory. The parser reconciled 7,649 distinct control numbers
across 103 agency sections to the government-wide total, including 32
explicitly empty sections. The proposed package lookup checks membership
on that exact date. It refuses unavailable dates and digest drift.

The public action history and linked request detail verify a historical
approval for `1545-1945`, request `201804-1545-007`, on March 28, 2019,
with two collections. The same capture shows zero recorded conclusions
from January 1 through March 27. A January 2003 OMB memo records a transfer
case in which an old and new control number could both remain valid while
the inventory listed only the new number. Historical inventory lookup
needs a dated, scope-defined roster and applicable transfer mappings.
[OIRA action history](https://www.reginfo.gov/public/do/PRAOMBHistory?ombControlNumber=1545-1945) · [Linked request](https://www.reginfo.gov/public/do/PRAViewICR?ref_nbr=201804-1545-007)

## Current state (2026-11-27)

`main` at `755673a1` (plus Wave 1) ships **RefSpec `0.1.0.dev26`** (`b382ca63`)
with vendored **SpicyDocs `0.85.0+readers.20261127.1`** (`9111932a`):

- **SpicyDocs shared-reader cutover (`b382ca63`..`e672e3b6`, including
  `9111932a`):** delegated `citation_grammar`, `identifier_shapes`,
  `iri_minting`, eCFR titles, CBO feed, XSD/OpenAPI enums, OLRC Table III,
  Popular Names, and Unified Agenda continuations to `spicy-docs` (`-6,715`
  net lines across 28 files, `+927 / -7,642`), completing REF-024 parity.
- **Atlas Vocabulary Pack v3, `seal-3`, and OOD calibration (`10115786`,
  `2dfcf27e`, `91b5a8bb`, `4e4e85e1`, `12435bd2`, `724e9580`):** shipped the
  hardened read-only SQLite `AtlasVocabularyPack` v3 (zero-dep Tier-0 core;
  optional `[vectors]` extra for `.vpack` sidecars), `seal-3` pack signing
  requiring `pack_id`, the REF-078 serving pack boundary, and unsupervised
  centered-covariance EVT OOD calibration with strict-majority soft-OR
  abstention (`0/18` false positives on OOD probes).
- **Core Regulatory Atlas 3.1 profile validated end-to-end (`755673a1`):**
  fixed EuroVoc `publisherAssertion` standing (`dataset.mapping-standing`) and
  closed-world `endpointResolution` payload validation
  (`dataset.mapping-predicate-translation`) with producer prebuild parity and
  four new sealed conformance corpus cases; standalone
  `bindings/atlas/3.1/tools/validate.py` exits `0`.
- **FERC docket-prefix routing (Wave 1, `feat/ferc-term-explanation-and-plan-sync`):**
  packaged the captured, visually attested 95-row June 2025 FERC Docket Prefix
  List (`c32efae9…`, 77 active / 18 discontinued) offline under
  `src/refspec/resources/ferc_docket_prefixes/2025-06/docket-prefixes.json` and
  routed FERC docket identifiers in `refspec.registry.term_explanation`
  (`kind="ferc_docket"`) with strict refusal on unknown prefixes, bare
  prefixes, ambiguous/compound inputs, and non-FERC agency collisions.
- **Parked / open:** `test_registry_audit_snapshot_is_current_and_honest_about_open_gaps`
  remains a parked strict xfail pending an owner-authorized
  `make audit-registry-real-data` run (details preserved below). The remaining
  REF-070 unanswered identifier families (EPA FRL, SEC release, FAA
  airworthiness, SEC rule filing, OMB control) stay blocked on acquisition and
  unrouted. Push discipline is unchanged: commits stay local until explicit
  owner instruction.

## Atlas refresh (2026-09-27, fixed 2026-09-28)

`lane/atlas-refresh-fixed` carries the refresh as reviewed, rewritten commits
over dev22 (`2b30e432`): the per-language preferred-label shape,
source-fidelity verifier 16 (independent payload, transformation, PDF and
agency comparisons), bounded accounting and sorting, the phase guard and one
qualification target shared with the release job, served-byte checks for
explorer candidates, and the audit refactor. The slow tier builds everything
it reads (`make build-derived`) from pinned inputs, including the agency
review's 20 primary sources. It merged as `380308ee` and ships in dev23
(below).

Release stays blocked: no candidate has completed qualification (the
standalone audit stops at its 30 GiB guard), and `make
stage-atlas-mapping-topology` exits 2 on `main` and on the branch. See the
[refresh record](research/atlas-refresh-2026-09-27/README.md) for findings,
measurements, retained evidence, known costs and these blockers, and the
[repair proposal](plans/atlas-refresh-repair-plan-2026-09-27.md) for the
acceptance criteria. Nothing was published; the August artifact is intact.

## State as of 2026-09-17 (historical)

Branch `main`, tree clean, at `0.1.0.dev11` pinning the vendored SpicyDocs
0.20.0 wheel. dev8→dev11 (2026-09-14→16) completed the shared-reader
adoption: U.S. Code/USLM (`1bc39535`, `1ffeb5ba`), Unified Agenda
(`5d71a26c`), CFR metadata (`cf0f3e7b`), GovInfo/PREMIS (`6cf579bf`),
publisher tables (`7f0d5614`), PDF/XML sharing (`4fe282c1`, `bd045e8f`),
BILLSTATUS publication through shared storage (`2c84fe0b`), and archive
readers for acquisition and builds (`daa59e25`, re-pinned `d4a22979`).
Unified Agenda rebuild #16 (`fd22acdf`) ran on those readers with every delta
attributed shape-by-shape in the updated pins. The 2026-09-07 gate note is
superseded; run `make test` rather than trusting either line.

**Pushes need the owner's own words.** On 2026-09-17, on Mike's words, `main`
(dev11 and rebuild #16) was pushed to origin. Until the next such instruction,
commits sit unpushed deliberately — do not push them because they are here;
ask. For the count, ask git
rather than this file — `git rev-list --count origin/main..HEAD` — because a
number written here goes stale on the next commit, including the commit that
updates this line.

## SpicyDocs 0.31.0 repin (in progress, 2026-09-24)

Step 1, on `wt/repin-0.31.0`: the pin (dev15), B14 (the Zyte transport from
`spicy_docs.sources.zyte`) and B21 (readers SpicyDocs already ships, adopted
only where agreement was measured). Step 2 needs the Unified Agenda rebuild:
import the grammar, shapes and minters from SpicyDocs, keeping RefSpec's
modules as test oracles; three expectations move and seven Unified Agenda
count pins re-adjudicate. Sequence and measurements: SpicyDocs
`docs/research/consolidation-path-2026-09-22.md`, rows B14 and B21.

The pin moved to SpicyDocs 0.36.0 (dev16), 0.39.2 (dev17), 0.42.0 (dev18),
0.44.0 (dev20), 0.46.0 (dev21) and 0.50.0 (dev22, 2026-09-28), which changes
nothing RefSpec imports or reads (vendor/README.md); SpicyRegs pins 0.50.0 too,
and a consumer still on 0.46.0 (DocSpec, SpicySearch, Engine) and RefSpec do
not resolve one SpicyDocs until that consumer moves. Step 2's
moves were measured against 0.31.0, and `identifier_shapes`, `citation_grammar`
and `iri_minting` changed since, so they need measuring again before the switch.

REF-024 amended 2026-09-24 (the minters live in SpicyDocs): step 2 also adds a test holding `_FR_COLLISION_TABLE`'s verdicts equal to SpicyDocs' `_FR_COLLISION_VERDICTS` and points `test_the_minted_spaces_are_the_contract_verbatim` at SpicyDocs' `IDENTIFIER_SPACES`.

Not switched in step 1, each with why (B21 moved only the PDF page reads):

- eCFR titles: real bytes agree 50/50, but SpicyDocs' `parse_ecfr_titles` accepts three of the four mutations RefSpec refuses (extra top-level field, reserved title with dates, active title without); waits for SpicyDocs to take those refusals and a new wheel.
- CBO feed: 1,058/1,058 items agree, but the refusals are disjoint (RefSpec alone refuses reordered children, an empty description, a missing bill number; SpicyDocs alone a duplicate item and a key off its position); waits for SpicyDocs to refuse the union.
- Source-domain parsers: `xsd_documented_options` refuses 2 of the 20 Unified Agenda lists RefSpec reads (RFA_REQUIRED, TTBL_ACTION), and `openapi_schema_enum` agrees on the 3 real enums but differs on all 5 mutations tried (it accepts a blank member); waits for SpicyDocs.
- HTML and XML: the registry's `HTMLParser` subclasses and `ElementTree` parses call the stdlib parsers SpicyDocs wraps; `read_html_events` and `parse_xml` return events and trees of another shape, so each is a parser port with its own oracle and mutation battery, not a re-point.
- PDF: the Federal Register thesaurus (positioned, font-tagged text) and the NRC APS guides (document-information dates) need pypdf features the shared reader does not expose; `tools/verify_atlas_source_fidelity.py` keeps its own reads as the independent verifier.
- Unified Agenda projection: collapses whitespace where RefSpec strips (4,748 records differ, scout 2026-09-24); waits for the step-2 rebuild.
- OLRC Table III and popular names: independent parsers (B15), switched at the step-2 rebuild; SpicyDocs 0.40.0 removed `iter_table3_chain` and reads an act's absence from the bulk file (`read_table3_bulk_archive`).

## REF-038 reverse lookup (dev19, 2026-09-26)

`reverse_agency_projection()` reads the agency projection backwards for
spicy-regs decision 56, under an amendment to REF-038: an organization resolves
only where one code selects it. 311 of the 321 codes reverse; five
organizations are ambiguous, two codes each. It asserts nothing, so no Atlas
build or view changes; nothing is open here.

## RefSpec 0.1.0.dev21 (2026-09-27)

dev21 carries agency registry batch 1 (REF-072): the owner's 26 decisions as
the `agency-registry-2026-09-26` release (13 bridges, 9 change events, 4
recorded non-emissions), its own sealed view and `current_agency_successors()`;
`build_agency_projection()` still reads REF-038 alone. With it: the slow tier
compares the whole-graph ledger after its writer stamps it (`19b348be`); the
Federal Register thesaurus pins, re-recorded and verified by `make test-package`
(`4108e8b8`); a suite that ignores an inherited git repository, and a fixture
case tree rebuilt whenever it is not the receipt's; SpicyDocs 0.46.0. Open:
batch 2 (register-only agencies) and the later succession batch, which as built
cannot be an events-only release ([design, section 7](plans/agency-registry-design.md)).

## RefSpec 0.1.0.dev22 (2026-09-28)

dev22 carries the owner's contract-digest decision (REF-073): the atlas
index's digest covers placement, not the bytes of the modules and tests it
cites (those have their own `evidenceDigest`), so a registry code edit no
longer moves the Atlas contract or the Federal Register thesaurus pins; the
pins moved once for the change and were re-recorded. With it: SpicyDocs
0.50.0, which changes nothing RefSpec imports or reads. The slow and
full-Atlas tiers are left to the operator on this commit, the slow tier now
including the end-to-end pin test REF-073 adds.

## RefSpec 0.1.0.dev23 (2026-09-29)

dev23 carries the three branches merged since dev22. The atlas-refresh fix
round (`380308ee`, above): source-fidelity verifier 16 with the S27
relation-record provenance check, bounded accounting, one qualification
budget that writes its receipts when the budget ends or a signal arrives,
evidence pruned to what the checks read, and the 20 primary agency sources
pinned; the contract pair moved to `5344028b...`/`c792a2f9...` for the
preferred-label shapes and the new conformance cases. The registry
follow-ups F1-F7 (`cd78e476`): same-entity closure through `sameEntityAs`
chains, change-event negatives with a fail-fast fallback, an agency registry
view that states its release's evidence and a verifier that compares the two
both ways, the parent map derived once per roster, and `original_parents` in
view schema 1.1 (manifest `c7dc9310...`); the pair moved to
`1c14dc75...`/`e6c5d30b...`. The bounded red-path SHACL fallback
(`ef6fc361`): one engine run on `sh:targetNode`-retargeted shapes replaces
the whole-graph fallback, which stays as the test oracle (the agency red
path went from 255 s to 34 s in the merge review), the fast tier loads LCSH
once, and REF-072 records the pass decision, its risk and the audit-mode
bound. The version bump moves neither the contract pair nor the view
manifest. SpicyDocs stays 0.50.0; the next re-vendor takes 0.53.0 with the
rest of the stack. The slow tier passed on this source tree (`dcd24ce2`);
the owner skipped the full-Atlas tier.

## Merged, and the one parked item

The Unified Agenda receipt rebuild (move five of the SpicySearch v14 batch)
is merged: the artifact was rebuilt in place per
[the runbook](docs/unified-agenda-rebuild-runbook.md) with all four tables
byte-identical and only the receipt's producer block moved, and the strict
xfail that named the stale receipt is gone. `git log --grep 'stale receipt'`
on main finds the commit and its digests.

`test_registry_audit_snapshot_is_current_and_honest_about_open_gaps` stays a
STRICT xfail: it fails the moment the thing it documents is fixed, forcing its
own deletion in the same commit. It is not a bug. The registry audit summary
is behind the source manifest (`term_explanation` joined the registry). It is
PARKED, not forgotten: no consumer build needs it, regenerating it rewrites a
tracked evidence artifact (an action needing the owner's own words to whoever
performs it), and the run is the direct module tests, serial, under the shared
measurement lock (`compositions/measurement.lock` in the SpicySearch checkout,
whose AGENTS.md states the rule), so it runs in any quiet window in which no
lane needs that lock. The marker carries the exact command, what is predictable
about the result, and three traps for whoever runs it; read the marker first.

## The one live next action, which is not this lane's

**Capture FERC's docket-prefix PDF.** ~~It is the highest-value unblock this
repository found: 51,015 distinct docket strings, 6.5% of all references in
the Federal Register's docket field, and today a person handed
"Docket No. CP26-20-000" gets nothing. The exact URL, digest, byte count, row
count and field shape — plus the reason the page that returned 403 is the
WRONG page — are in REF-070. It is acquisition work, and the router it feeds
is already written.~~ — **The capture landed (bytes pinned 2026-08-03, digest
`c32efae9…` in `ferc_elibrary_codes.py`; page-by-page attestation in
`research/evidence/ferc-pdf-attestation-2026-08-21/`; parsed into the atlas
with a 95-row count guard). What remains open is the other half of REF-070's
premise: a person handed "Docket No. CP26-20-000" still gets nothing, because
the routing verdict said DO NOT extend while acquisition was pending. The
acquisition landed, so that extension is unblocked — an owner decision, not a
capture.**

**Do not extend `term_explanation` to a fifth identifier shape before an
acquisition lands.** The reasoning is in that module's own docstring, under a
heading addressed to whoever is about to: a family is answerable only where we
hold a directory of INSTANCES, and every unanswered family is blocked upstream
of routing. Surveyed 2026-09-07, verdict DO NOT BUILD, and the survey
overturned its own proposer. *(The condition named here is now met for FERC
docket prefixes: the 95-row directory is captured and parsed; the survey's
blocker was the acquisition, not the shape. An extension is an owner decision,
not a rebuild of this verdict.)*

## Lineage

The Atlas 3.0 bounded-build plan that used to occupy this file is at
[plans/atlas-3.0-lineage.md](plans/atlas-3.0-lineage.md), superseded
2026-08-12 (REF-026/027/028) and moved 2026-09-07 — a superseded document
should not hold the name every "read the plan first" instruction resolves to.

## SpicyDocs 0.53.0 adoption (local, 2026-09-30)

The recovery branch prepares RefSpec dev24 on the released SpicyDocs 0.53.0
wheel so DocSpec, Search and Engine can resolve one provider version. The
loaded-provider comparison and exact module diff are retained under
`~/Work/corpora/claude-recovery-20260930/`. The standard `make test-package`
gate and lint passed; see `refspec-package-gate.log` and `refspec-lint.log`
in that evidence directory. The existing registry-audit expected failure is
listed in `tests/allowed_skips.json`. Slow and full-Atlas qualification were
not rerun. No binding, sealed artifact, publication or remote branch has moved.

## FNS → FNA succession (dev25, 2026-10-04)

`review/fna-succession-dev25` prepares RefSpec dev25 with the four commits of
`chaos/2026-10-03-fns-fna-succession`, cherry-picked onto dev24 (`0d928093`),
which was already their base: the trees are identical. The owner accepted
`event:fr200` on 2026-10-03: FR 200 (Food and Nutrition Service) became FR 625
(Food and Nutrition Administration) effective 2026-06-24, 91 FR 37779. The
decision binds to the event's content digest `3e163e87...`. The
`agency-registry-2026-09-26` release reads batch 1, then the succession batch:
27 = 13 bridges + 10 events + 4 non-emissions, `sourceReleaseDigest`
`dc639b30...`. The agency registry view is schema 1.2 with the derived
current-successors table (manifest `0b39812d...`); see
[the design, section 8](plans/agency-registry-design.md). The version bump
moves no digest. The bounded gates, the slow tier (446 passed, three workers)
and its skip check pass on this tree; the full-Atlas tier did not run. It
ships in dev25, released on SpicyDocs 0.54.0 (below); nothing is uploaded to a
package index.

## SpicyDocs 0.54.0 adoption (dev25, 2026-10-04)

dev25 moves to the released SpicyDocs 0.54.0 wheel (release commit
`ae2c71e`), so DocSpec, Search and Engine can resolve one provider version
again. The SpicyDocs modules RefSpec calls are byte-identical to 0.53.0's;
the vendor README lists the eleven loaded modules that differ and why none
changes a sealed artifact or binding version. Because the pin changed, the
bounded gates, the registry and contract checks, the slow tier and its skip
check ran again on this tree and passed, moving no digest; the full-Atlas tier
did not run. dev25 is released from this tree.
