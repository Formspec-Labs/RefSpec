# Vendored dependencies

`spicy_docs-0.85.0+readers.20261228.3-py3-none-any.whl` and
`spicy_docs_citations-1.2.3+ss.kew8.20261228.3-py3-none-any.whl` supply shared source readers,
shared citation grammar / identifier shapes / URN minting, executive-order
field parsing, and bounded U.S. Code acquisition with validated archive member
delivery.

- `spicy_docs-0.85.0+readers.20261228.3-py3-none-any.whl`
  SHA-256: `3bc0a65d4efb113a24470d752ec426bbffed5dab9edb327ab2316f5521d18969`.
- `spicy_docs_citations-1.2.3+ss.kew8.20261228.3-py3-none-any.whl`
  SHA-256: `d60fb0c0760ac1da84d1284437ed867b3b62dfccfc341a74a01887ba7a1bc9b0`.
- `spicy_docs_persons-0.1.3-py3-none-any.whl`
  SHA-256: `edfd752a569c642afefd73ef749f652a1ddde93a1fd2b0d19c9b6e080347b5f7`
  (zero-dependency pure-stdlib person name normalization, canonical nickname table, and closed-roster mention/speaker linker with `NIL`/`AMBIGUOUS` abstention; SpicyDocs commit `b671cf418cd8c8755cd030ac0910392a79b5b15f`).
- Provider source: SpicyDocs commit `55acf82d9a2f99acc50804ffa2f2927b858ea538`
  (2026-12-28.3 release: fixes CFR reverse-title U.S.C. misclassification, restores unclaimed reverse CFR title-only fallback and plural CFR range-end refusals, restores `_parse_authority_citation` compatibility shim, plus 2027/120th Congress bounds),
  with `rulespec-artifacts==1.1.4` and `spicy-docs-citations==1.2.3+ss.kew8.20261228.3` selected via `[tool.uv] override-dependencies`. The Agenda producer reads executive orders
  through the shared field API, and the eCFR authority-note reader preserves
  the distinction between a U.S. Code title and its historical Appendix.

Superseded SpicyDocs `0.85.0+readers.20261203.5` (SHA-256
`f8521e9bd57b89fcc086eac779483d818cabc141eba7ee709c9cf9098b5f6f43`, SpicyDocs
`223f0999f043ba7ed6ccc0e6548cba545f4ca8df`, with SpicyDocs Citations `1.2.3`
SHA-256 `c43bff00d97ca80940691be91ecbb8d8bdb1db16f07c65f4a45d9e0b14e36ed9` and
SpicyDocs Persons `0.1.0` SHA-256
`c5c6735d504dc026cdcb160c8e6ac87749f542d60c603316f272ef83cec983b8`, SpicyDocs
`38d87f6a7da284dfe7555f3962f97d477b34f2c1`), `0.85.0+readers.20261127.1` (SHA-256
`e9b90612537f0bf9c2277c1d6c5656e063d1609df1ea9c6153de319ae8ee737c`, SpicyDocs
`32941222503d5e46a50433656276967369ed8802`), intermediate `20261129.2` /
`20261130.3` / `20261201.2.1` (with SpicyDocs Citations `0.2.1`) / `20261202.10.0`
(with SpicyDocs Citations `1.0.0`) / `20261202.11` (with SpicyDocs Citations
`1.1.0`) / `20261202.12` (with SpicyDocs Citations `1.1.1`) / `20261202.13`
(with SpicyDocs Citations `1.2.0`) / `20261203.1` (SHA-256
`c84638ec78ee274f2caa1c13c1602d8ca80409cea1a0df5ba2d54018d0536915`, with SpicyDocs
Citations `1.2.1` SHA-256
`24bd788afbfe32a1cd79d673e4b3a163a498e71667f97833026e27f2c66ad88c`, SpicyDocs
`a12bd0ec9f0c48f37141c685523d6ede2ce16259`) / `20261203.2` (SHA-256
`eb6b9740e04b43b26ae3edeae2ec919c95accba2bb9a38d66516971ce4ad43c8`, with SpicyDocs
Citations `1.2.2` SHA-256
`177a8bbe503d544019fe6634de72c01b4987bfd8c25fe2f6ee67913be1241914`, SpicyDocs
`c42b3123846121836f3a38bab7e8593fd5885369`) / `20261203.4` (SHA-256
`7f1792cef787e0f38686bc73dd64f4bebb6b3d8077f25845a744230266705484`, SpicyDocs
`28d74f90ed281c80d5e01d7a565ad4cb37dd8275`) wheels were removed when
`0.85.0+readers.20261228.3` was pinned.
RefSpec 0.1.0.dev10 retains snapshot acceptance, normalization and interpretation.
Its title cache records original HTTP facts; its corpus and annual tools process
validated members without reopening ZIPs. See [U.S. Code inputs](../docs/uscode-acquisition.md).

Python 3.12, PyArrow 25.0.1 and DuckDB 1.5.5 or later remain unchanged. Existing
sealed artifacts are unchanged; comparing a new writer to older Parquet bytes
requires a row comparison. RefSpec selects SpicyDocs 0.85.0+readers.20261228.3,
SpicyDocs Citations 1.2.3+ss.kew8.20261228.3, SpicyDocs Persons 0.1.3, and Rulespec Artifacts 1.1.4. Sibling pins move on their own schedule, so read
each repository's `pyproject.toml` rather than a list here; SpicySearch vendors
RefSpec in optional groups only, and its runtime does not depend on RefSpec.

**What 0.31.0 adds for RefSpec.** The canonical citation grammar, identifier
shapes and `urn:rkaf` minting (`spicy_docs.interpretation.citation_grammar`,
`identifier_shapes` with `normalize_docket_references`, and `iri_minting`),
ported from RefSpec's own modules, and the Unified Agenda field-path projection
(`spicy_docs.sources.unified_agenda.projection`), moved from
`unified_agenda_editions`. RefSpec does not import these yet: the switch moves
expectations and Unified Agenda counts, so it waits for a rebuild (see
[PLAN.md](../PLAN.md)). The only new `Requires-Dist` against 0.26.6 is the
unused `courtlistener-local` extra.

**What 0.36.0 changes for RefSpec.** Its `Requires-Dist` equals 0.31.0's. Of
the modules RefSpec imports, four changed: `sources.uscode` now ships OLRC
Table III's `iter_table3_chain`, and an act without a Table III page is a
retried transport failure that keeps the dropped body rather than a refusal;
`sources.zyte` moved its shared provider rules into `transport.provider_api`,
with the names RefSpec imports unchanged; `transport.credentials` makes `CREDENTIAL_PARAMETERS`
public and lets `scrub_credential` take several keys; `reading.zip_archive`
gains an optional per-member observer. The Unified Agenda and Federal Register
Topics receipts hash unchanged modules, so their producer blocks do not move;
a rebuilt U.S. Code source-credit receipt records new digests for
`sources.uscode` and `reading.zip_archive`. Since 0.31.0 the grammar, shapes and
minters RefSpec has not yet imported changed too (`identifier_shapes` most),
and the table contracts gained cross-table references; RefSpec imports neither
`spicy_docs.interpretation` nor `spicy_docs.schemas`.

**What 0.39.2 changes for RefSpec.** Nothing it imports. Since 0.36.0
SpicyDocs changed bill families, citations, SAM extracts, bill-version codes and
three bill-table descriptions; 0.39.2 is 0.39.1's code requiring Rulespec
Artifacts 1.1.2 exactly, its only `Requires-Dist` change.

**What 0.42.0 changes for RefSpec.** Of the modules it imports, only
`sources.uscode` changed: 0.40.0 removed OLRC Table III's `iter_table3_chain`,
which RefSpec never imported, and reads an act's absence from the bulk file
(`read_table3_bulk_archive`) instead of the chain of pages. A rebuilt U.S. Code
source-credit receipt therefore records a new digest for `sources.uscode`; the
Unified Agenda and Federal Register Topics receipts hash unchanged modules. The
new `federal_register` table contract is in `spicy_docs.schemas`, which RefSpec
does not import. The `Requires-Dist` set is unchanged.

**What 0.44.0 changes for RefSpec.** Nothing it imports. Since 0.42.0 SpicyDocs
added per-column types to its table contracts, the typed `document_attributes`
and `docket_attributes` contracts with their projections, and the
`fec_committee_history` contract with the FEC committee master reader, all under
`spicy_docs.schemas` and `spicy_docs.sources.fec`, which RefSpec does not
import. Every module RefSpec imports has the same bytes, so no receipt's
producer digest moves. The `Requires-Dist` set is unchanged.

**What 0.45.0 changes for RefSpec.** Nothing it imports or reads. 0.45.0 moves
the Regulations.gov document policy from 1.2 to 1.3 (a volatile tie goes to the
newest S3 write, evidence packs v2, and 1.2 document releases are refused) and
gives the Mirrulations reader each object's `last_modified`, in
`spicy_docs.sources.regulations_gov`, `sources.mirrulations`, `source_native`,
`releases` and `schemas`. RefSpec imports none of them and replays no SpicyDocs
release: its only Regulations.gov bytes are SpicyRegs Parquet snapshots pinned
by digest (the sealed agency crosswalk's `dockets.parquet` and
`documents.parquet`), which a test reads with PyArrow and the Atlas build
refuses as a substrate. Every SpicyDocs module RefSpec's imports load has the
same bytes, so no receipt's producer digest moves; the `Requires-Dist` set is
unchanged.

**What 0.46.0 changes for RefSpec.** Nothing it imports or reads. 0.46.0 adds
the `at-joined/1` member-key spelling (the identity's components in contract
order joined by `@`, each non-empty and free of `@`, refused per row rather
than escaped) and declares it on the `bill_sections` and
`fec_committee_history` contracts, and splits the Mirrulations keyed download
into `download_keyed()` -- four files under `spicy_docs.schemas` and
`spicy_docs.sources.mirrulations`, none of which RefSpec imports (the
fifty-eight modules its imports load are byte-identical to 0.44.0's, so no
receipt's producer digest moves). The `Requires-Dist` set is unchanged.

**What 0.47.0 through 0.50.0 change for RefSpec.** Nothing it imports or
reads. 0.47.0 appends `bill_sections.congress`; 0.50.0 (0.48.x and 0.49.0
were never released) adds the `bill_cosponsors` and
`member_party_affiliations` tables, inserts columns mid-table in `comments`,
`documents` and `house_communications`, leads the `document_citations`
identity with `document_kind`, and spells the bill citation `target_rule`
`bill_number:<basis>` under `CITATION_RULE_SET_VERSION` `fffaef3303b1`. All of
it is in `spicy_docs.schemas`, `interpretation`, `sources.congress.bill_status`,
`sources.legislators`, `sources.regulations_gov` and new `reading` and
`sources.gao` modules; RefSpec imports none of them, and the fifty-eight
modules its imports load are byte-identical to 0.46.0's, so no receipt's
producer digest moves. RefSpec reads no SpicyDocs table contract: its
Regulations.gov and Federal Register Parquet inputs are snapshots pinned by
digest and read by column name. The `Requires-Dist` set is unchanged.

The `acquisition` extra supplies explicit Topics and U.S. Code HTTP routes.
Imports remain offline. The `pdf-pypdf` extra supplies shared PDF page reading
(`refspec.pdf_text.pdf_page_texts`: the GAO, GNIS, FERC and RISC captures).
USLM/eCFR formatting, Unicode positions and section interpretation stay here.

PAR07 compares the complete CFR preservation record and its three accepted
file digests against the frozen reader. Thirty files without fixity remain
available upstream. Source pins, first-path field selection and identifier
values stay unchanged; bounded XML rejects DTDs and excessive depth. The
separate SpicyDocs byte comparer checks selected file consistency, not authenticity.

This wheel is vendored for reproducible installation and is not published to
an index. Earlier qualification covers all 7,767 FR topic rows and 241,726
Agenda records. Sealed data remains unchanged. Topics runs now retain separate producer receipts,
and source-credit receipts include installed reader hashes. RefSpec retains PDF
text folding and interpretation.

Prior U.S. Code structure corrections remain unadopted candidates. CFR authority
observations retain actual scope; the existing authority cache is unchanged.

`rulespec_conformance-0.2.0rc20-py3-none-any.whl` is vendored into this repo
because CI runners have no `~/Work/rulespec` checkout and `ci.yml` runs
`uv sync --frozen`: a path source outside the repository cannot resolve
there. Vendoring the wheel keeps `uv lock`/`uv sync` hermetic and lets
`[tool.uv.sources]` point at a file that is always present.

This is interim, not a design choice: it lasts until a package index (a
private index or an internal registry) exists for `rulespec-conformance`,
at which point the vendored files and the `[tool.uv.sources]` entries in
`pyproject.toml` should be deleted in favor of normal version constraints.

**Source of truth**: rc20 is built from the rulespec repository's annotated
tag `v0.2.0-pre.20` (tag object `dd8e1e4b`, commit `3b906b10`), pushed to
`github.com/Formspec-Labs/rulespec`. Its SHA-256 digest is
`302bfe6289435fa2848983fe6b63840a45583f2a282e9640e760437dcb058a9c`. It replaces
rc19 (`v0.2.0-pre.19`, commit `52d80cc1`, digest
`bb1e2fd674b8863be8022b2bafe4093279194c8dde7aa2c6ce0a6a28ec48e218`) with clean
Apache 2.0 / CC BY 4.0 license metadata and `NOTICE` files (removing the
pre-release placeholder license text). rc18 came from tag `v0.2.0-pre.18`
(commit `a519d06b`, digest `ed11ab4a…`). It carries the one shared
platform artifact protocol, its common fixtures, and the source-item schema
used by SpicyRegs, DocSpec, and SpicySearch.

**rc18 was re-cut and the version string did not move.** Until 2026-09-04
the vendored rc18 was built from the local unmerged branch
`feat/us-frdoc-x-space` at `3e439a3`, digest
`bd4816dac509ed0a9686fc94104d8463d6e05c53b8e2ce74e9d1ea9a67b76977`, and this
file called it a provisional pin for exactly that reason: a branch moves
under its own name. The tag released that work, so the wheel was rebuilt
from the tag -- SAME version string, DIFFERENT bytes. `0.2.0rc18` therefore
does not identify these bytes; the digest does, and `uv.lock` records it.
The superseded digest must not come back. A tag is immutable, so the pin is
no longer provisional; what would make it provisional again is vendoring
from a branch, a worktree, or any other ref that can be repointed.

**Built from a published tag is not the same as a published package.**
`rulespec-conformance` is on no index. These bytes were built here, from
that tag, and committed. That is what
`profiles/rulespec-dependency.json` means by
`releaseAvailability: localUnpublished`, and why
`publication-release-manifest.schema.json` holds such a release to
`deploymentClass: developmentOnly`: a consumer cannot obtain this dependency
from a publisher, only rebuild it from source. The tag changed where the
bytes come from, not whether anyone else can get them, so that field stays
`localUnpublished` until an index exists -- the same event that deletes this
directory.

**Why a second wheel.** `rulespec_artifacts-1.1.4-py3-none-any.whl` is
vendored alongside it because rc20, like rc19, declares a `rulespec-artifacts>=1.0.11`
floor where rc16 and rc17 declared a hard `==1.0.9`, so 1.0.9 no longer
satisfies it. That dependency arrived with the shared platform-artifact
protocol. RefSpec now uses its bounded local blob writer for BILLSTATUS
captures. The package is also required by rulespec-conformance, and `rulespec-artifacts` is on no index either, so it
is vendored on the same interim terms and should be deleted at the same
time. Version 1.1.4 is built from `v0.2.0-pre.20` (`3b906b10`) with clean
Apache 2.0 / CC BY 4.0 license metadata and `NOTICE`; its SHA-256 digest is
`43c92c680cf6eec5e220fcf82db9046bdf380b934fb77167adea6757902c8e13`.
It supersedes Rulespec Artifacts 1.1.3 (digest
`c551f489c54ef912fdc33fb056d37e5f079bbeb1a8cb4e6f6e52844aecb333ca`) and 1.1.2 (built from Rulespec commit
`23d5f2d98973b2a7f1bf7ce4c9c7a786a4f369ab`, SHA-256
`7d547cd432b1d533b93dcfd3802e4a0e179de6e89301fd6faa8bb917b99830ef`, which
added opt-in DocumentCapture v2 and v1 checker fixes after 1.0.14). The
bounded local blob writer and public exports remain.

**What rc19 changed in the contract.** The context declares `oa:XPathSelector`,
already a bound Core selector class, and the release version; no space widened.
Its m2 release fixtures are re-stamped for the recompiled `source-fragment` and
`ai-lineage` schemas, and its platform fixtures name `rulespec-artifacts` 1.1.0.

**What rc17 and rc18 changed in the contract.** Two additions, no widening of
an existing space, so nothing previously valid changed meaning.

rc17 added `rkaf:us-frdoc-legacy` for pre-2010 Federal Register document
numbers, spelled `urn:rkaf:us:frdoc-legacy:{NN-N..N}:{YYYY-MM-DD}`. It is
DATE-QUALIFIED by construction, because the bare number does not identify a
document on its own -- `00-111` names two -- so the publication date is part
of the identity rather than metadata beside it.

rc18 added `rkaf:us-frdoc-x` for the X family, spelled
`urn:rkaf:us:frdoc-x:X{YY}-{seq}{MMDD}` and taking NO date qualifier, because
that form encodes its own publication date: read right-anchored, the last four
digits are the month and day and the remainder is the sequence, and it agrees
with `publication_date` on 4,400 of 4,400 corpus rows. The `{5,7}` tail is
capacity rather than data fit -- a fixed-width `{5}` would have refused
`X09-101207` on day one, one of 206 six-digit numbers a five-digit shape
silently filtered out of its own census. See REF-064 and REF-065 in
`docs/decisions.md`.

**What rc16 changed in the contract.** Two US lexical spaces widened, both
strict supersets, so no previously valid identifier changed meaning:
`rkaf:us-frdoc` accepts a three- to five-digit sequence (was five exactly),
and a `rkaf:us-cfr` part may carry a single lowercase letter or a
hyphen-number suffix (was digits only). `rkaf:us-rin` is unchanged. See
REF-054 in `docs/decisions.md`.

**Bumping the contract**: when rulespec ships a new contract revision,
replace the wheel file with the new build, update the version in this file's
name and in `pyproject.toml`'s `[tool.uv.sources]` entry, then run `uv lock`
to re-resolve; do not hand-edit `uv.lock`. Update the digests above in the
same commit -- `tests/test_rulespec_dependency_pin_drift.py` compares them
against the bytes actually in this directory, so a stale one fails the suite
rather than sitting here for days, which is how the 2026-09-04 re-cut was
found. Check the new wheel's `Requires-Dist` against the previous one before
locking: an added dependency that is on no index has to be vendored too,
which is how the second wheel above arrived.

**What 0.53.0 changes for RefSpec.** The imported XML reader adds optional
byte positions and a separate span parser; its existing calls keep their
behavior. MODS adds access-ID properties without changing its default element
bound. Zyte records unencoded Content-Length and rejects ambiguous lengths;
provider read failures become the provider's own error without raw exception
chaining. These modules change their source hashes, so new capture receipts
record the new implementation. Existing sealed data and binding versions stay
unchanged. Qualification evidence is retained in
`~/Work/corpora/claude-recovery-20260930/refspec-provider-comparison.json` and
`refspec-provider.diff` beside it.

**What 0.54.0 changes for RefSpec.** The SpicyDocs modules RefSpec calls are
byte-identical to 0.53.0's: the U.S. Code readers, the CFR agency roster and
subject index, the pypdf reader, PREMIS and Zyte. Importing every `spicy_docs`
name RefSpec mentions in `src/`, `tools/`, `tests/` and `bindings/` (24
modules) loads 61, and 11 of them differ. `sources.cfr.models` is the one
RefSpec imports directly, for `CfrSourceError`, which is unchanged; the module
adds the annual package id and its inverse. The rest load with their packages:
the extraction package (Docling as the default recognition stack and the
body-text derivation version), the annual CFR granule ids,
`sources.govinfo.uslm` (a law's last Statutes page) and
`sources.uscode.classification` (a row's page cell). Their source hashes move,
so new capture receipts record the new implementation. Existing sealed data
and binding versions stay unchanged.

**What 0.85.0+readers.20261127.1 changes for RefSpec.** Built from SpicyDocs
`32941222503d5e46a50433656276967369ed8802` (adding `is_proposed_usc_section` and
`ActRelativeCitation.enclosing_section` in `spicy_docs.interpretation.citation_grammar`,
plus RefSpec refusal-parity hardening in `sources.cfr.ecfr`, `sources.cbo`,
`sources.source_domains`, and `sources.uscode.{table3,popular_names}`). Enables
RefSpec to cut over its duplicated `citation_grammar`, `identifier_shapes`,
`iri_minting`, eCFR titles, CBO cost estimates, XSD/OpenAPI source-domain, and
OLRC Table III / Popular Names raw parsers onto `spicy_docs` while retaining
RefSpec's authoritative domain ownership and error contracts. In `Requires-Dist`,
the `acquisition` extra adds `warcio==1.7.5` (published on PyPI); core
dependencies (`rulespec-artifacts==1.1.2`, `jsonschema>=4.23`) are unchanged.
