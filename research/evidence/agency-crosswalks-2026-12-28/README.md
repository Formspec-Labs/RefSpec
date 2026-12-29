# Agency Crosswalks: SAM.gov (`sam-org`) and OPM (`opm-agency`) to Federal Agency Registry

Evidence date: `2026-12-28`

This directory holds fail-closed crosswalk tables connecting SAM.gov Federal
Hierarchy organizations (`sam-org`, 907 records) and OPM workforce agency codes
(`opm-agency`, 798 records: 31 two-character, 151 `*00`, 616 four-character
subelements) to the Federal Agency Registry (`agency`, 473 organizations).

## Pinned Inputs

- Atlas Parquet view (`2026-08-22`): `output/parquet-view/tables/` (`resources.parquet`, `labels.parquet`, `statements.parquet`)
- Agency Registry release `abe73d03fd798e9acd3a49339a69c63b68d1528a889b24f97024cd08626d154c`:
  `agency-registry-organizations.parquet` (473), `agency-registry-aliases.parquet` (157; only the 29 `fr_relation == "same"` rows are used),
  `agency-registry-bridges.parquet` (73 existing: 45 `sam-org`, 8 `opm-agency`, 18 `ecfr-agency`, 2 `regsgov`),
  `agency-registry-fiscal-codes.parquet` (2,161: 726 unique `fpds-agency-code`, 726 `cgac`, 709 `frec`),
  `agency-registry-non-emissions.parquet` (30).
- Corroborating publisher capture: `tests/fixtures/usaspending_agency_codes/agency-codes-2026-09-17.csv` (used to verify publisher spelling variants and subtier names).

## Measured Impact (Before -> After)

| Metric | Before (Registry Bridges) | Added Here | After |
| --- | ---: | ---: | ---: |
| `sam-org` records bridged | 45 / 907 | +223 | 268 / 907 |
| Distinct `agency/` bridged to `sam-org` | 41 | +223 | 264 |
| Distinct Treasury accounts reached via `sam-org` | 1,676 / 3,581 | +1,802 | 3,478 / 3,581 |
| `(agency, treasury-account)` pairs | 2,858 | +27,895 | 30,753 |
| `opm-agency` records bridged (all) | 8 / 798 | +246 | 254 / 798 |
| `opm-agency` top-level (`2-char` / `*00`) bridged | 0 / 182 | +133 (28 2-char, 105 `*00`) | 133 / 182 |
| `opm-agency` subelements (`4-char` non-`*00`) directly bridged | 8 / 616 | +113 | 121 / 616 |
| `opm-agency` subelements reaching `agency/` (direct or `parent`+`same`) | 8 / 616 | +594 | 602 / 616 |
| Distinct `agency/` bridged to `opm-agency` | 8 | +243 | 251 |

Exact `basis` counts:
- `sam-org-matches.tsv` (223 rows): `unique_fiscal_code_and_name` (194), `unique_fiscal_code_and_reviewed_variant` (20), `exact_official_name` (3), `unique_fiscal_code_and_parent_context` (2), `unique_fiscal_code_and_verified_alias` (2), `verified_alias` (1), `reviewed_publisher_variant` (1).
- `opm-agency-matches.tsv` (246 rows): `exact_official_name` (232), `reviewed_publisher_variant` (5), `parent_disambiguated_name` (4), `verified_alias_with_parent` (3), `verified_alias` (2).
- `unmatched-audit.tsv` (1,183 rows): 639 unbridged `sam-org` + 544 unbridged `opm-agency` (exact partition: 268 + 639 = 907; 254 + 544 = 798).

## Rules & Non-Emission Exclusions

- **Tier 1 (unique fiscal code):** Every `fpds-agency-code` in `agency-registry-fiscal-codes.parquet` attaches 1-to-1 to a single `sam-org` record. Across 159 same-name parent/child SAM pairs, 158 carry identical Treasury account lists (the sole exception is `100000000 DEPT OF DEFENSE` with 337 TAS vs child `300000404` with 111 TAS); 130 hold fiscal codes on the parent only, 22 on the child only, and 7 on neither. Following `agency_registry_codes.py`'s `levelDisambiguated` rule, this crosswalk emits only the canonical fiscal-code holder (or the root when neither holds a code), leaving redundant twins in `unmatched-audit.tsv` (`82` non-fiscal twin + `29` twin of existing bridge + `2` uncoded child).
- **Tier 2 (official name, verified alias, parent context):** Exact/normalized official names (stripping OPM `. NOTE: ...` reporting boilerplate where present, normalizing `U.S.`/`US`/`Dept.`/`Department of`/word-order inversions), the 29 `fr_relation == "same"` aliases from `agency-registry-aliases.parquet` (never `partOf` aliases or rejected `alias:*` strings), explicit parent-disambiguated generic names (e.g., OIGs, USDA OCFO), and 21 SAM / 4 OPM raw-source-verified publisher variants.
- **No parent-child conflation or cross-branch mismatch:** Sub-bureaus never map `same` to their parent agency, and every child match checks parent-chain consistency (e.g., `opm-agency/ARCE` under `AR` resolves inside `defense-department`, the ancestor of `army-department`).
- **Explicit exclusions:**
  - `same:fr296:fh:300000070` (`heldForStatutoryRenameBasis`) and parallel `opm-agency/EO00` (Morris K. Udall Foundation)
  - `no-fr-bridge:regs:CISA` (`sam-org/500044551`)
  - `batch2:fr258` (`sam-org/100525439`) and `batch2:fr568` (`opm-agency/IN23`)
  - `same:fr255:ecfr` scope lesson: `opm-agency/GW00`, `sam-org/300000545`, `sam-org/300000693` (U.S. Section of binational IBWC)
  - Parent mismatches: `sam-org/100525516` (GSA Office of Operations, `4719` != USDA `100525711`, `12B4`), `sam-org/300000224` (GSA legacy ISOO, `4710` != NARA `100525283`, `8852`)
  - Ambiguous duplicate FPDS under same parent: `sam-org/100525281` (`7565`, `USER SELECTABLE=FALSE`) and `sam-org/300000292` (`7555`, `USER SELECTABLE=TRUE`), both HHS Program Support Center with identical 268 TAS
  - Subset/subunit OPM codes: `opm-agency/SM03` (`EXCEPT UNITS ADMINISTERED UNDER SEPARATE BOARDS OF TRUSTEES`), `opm-agency/HFHA` (agency-proper subelement under `HF`), `opm-agency/HB01` (office under `HB`), `opm-agency/IN06` (`INDIAN AFFAIRS` omitting `Bureau of`), `opm-agency/EC00` (unparented `OFFICE OF ADMINISTRATION`).
  - Note: `same:fr151:ecfr:export-import-bank` rejected only the eCFR bridge for FR 151, not `sam-org/100140118` (`FPDS=8300`) or `opm-agency/EB00`.
- **Historical records:** Five matched `sam-org` records (`100076645`, `100129390`, `300000023`, `300000067`, `300000502`) and five `opm-agency` records (`AG30`, `CX00`, `IN26`, `IN27`, `TR35`) match the historical registry record carrying the same name (never its successor); successor links are noted in `evidence_note`.

## Raw-Source Specimens

- `sam-org/100000000`: label `DEPT OF DEFENSE`, `FPDS=9700`, `CGAC=097`, `TOPTIER=TRUE` -> `agency/defense-department` (337 TAS vs child `300000404`'s 111).
- `sam-org/100525516` vs `sam-org/100525711`: both labeled `OFFICE OF OPERATIONS`; parent `100006688` (GSA, `FPDS=4719`) ruled out, parent `100006809` (USDA, `FPDS=12B4`) matched to `agency/operations-office`.
- `opm-agency/SM03`: label `SMITHSONIAN INSTITUTION (EXCEPT UNITS ADMINISTERED UNDER SEPARATE BOARDS OF TRUSTEES)`; restricted subset excluded because `opm-agency/SM` already bridges the whole institution.
- `opm-agency/GW00`: label `INTERNATIONAL BOUNDARY AND WATER COMMISSION, U.S. SECTION`; excluded per the withdrawn `same:fr255:ecfr` U.S. Section precedent.

## Integration Note

`deploy/explorer/data/agency_crosswalks.py` exports `CROSSWALK_FILES = (SAM_ORG_MATCHES, OPM_AGENCY_MATCHES)`. During integration, add `*CROSSWALK_FILES` to `build_version()`'s stamp file list in `deploy/explorer/data/build.py`. `read.py` calls `read_agency_crosswalks(records, sources)` immediately before `link_agencies(records, sources, lists)`.
