# SAM.gov and Office of Personnel Management agency matches

The Explorer adds **222 SAM.gov identities** and **245 Office of Personnel
Management (OPM) identities** to the Federal Agency Registry. A `same` link
identifies an organization. The separate Treasury links show a fiscal grouping.
They cannot establish who administers an account.

Reviewed December 28–29, 2026 against the [Explorer input pins](../../../deploy/explorer/data/inputs.json).

## Identity coverage

| Records with an agency match | Registry alone | Added | Combined |
| --- | ---: | ---: | ---: |
| SAM Federal Hierarchy organizations | 45 | 222 | 267 / 907 |
| Distinct agencies reached from SAM | 41 | 222 | 263 |
| OPM codes | 8 | 245 | 253 / 798 |
| OPM departments and independent agencies | 0 | 133 | 133 / 182 |
| OPM subelements with a direct match | 8 | 112 | 120 / 616 |
| OPM subelements with a direct match or a matched parent | 8 | 593 | 601 / 616 |
| Distinct agencies reached from OPM | 8 | 242 | 250 |

OPM has 28 matched two-character codes and 105 ending in `00`. Only Energy
(`DN`, `DN00`), Armed Forces Retirement Home (`RH`, `RH00`) and State
(`ST`, `ST00`) accept two codes. Each pair has identical OPM labels.
The loader rejects new SAM collisions and preserves both approved filings
for each of Federal Register agencies 588, 589, 591 and 600.

[The audit](unmatched-audit.tsv) lists 640 SAM records and 545 OPM codes
without a direct match. Some OPM codes still reach a matched parent.

## Treasury accounts before and after the correction

The August 22 Atlas contains 3,581 Treasury Account Symbols. Its 85,462 SAM
links cover 3,543 symbols. Each link means the two publishers share a Common
Government-wide Accounting Classification (CGAC) agency identifier. The
[Atlas reader](../../../src/refspec/atlas/v3_registry_rosters.py) explicitly sets
`administrationClaimed` to false. All 85,462 original links remain in place.

| SAM identities used | Rule | Distinct symbols on agencies | Agency–account pairs |
| --- | --- | ---: | ---: |
| Original 45 | Copy every SAM account | 1,676 | 2,858 |
| Original 45 | Apply both level checks and fiscal review | 784 | 784 |
| 268 at `f888e3bcb` | Copy every SAM account | 3,478 | 30,753 |
| 267 after review | Apply both level checks and fiscal review | 3,248 | 3,248 |

The correction removes **27,505 pairs**. The dropped Board of Governors filing
had no accounts. With the same checks on both sets of identities, the 222 new
SAM matches add **2,464 pairs**. Each symbol appears once across 104 agencies.

1. Exclude agencies with a registry parent. This removes 25,615 pairs.
2. Exclude SAM sub-tiers even when the Federal Register lists the target at the
   top level. This removes another 1,182 pairs. Atlas records a parent for all
   738 SAM sub-tiers. The other 169 SAM records are departments or independent
   agencies. The House filing `500048627` is a sub-tier with 78 congressional
   accounts under `000`, including Senate accounts. The Medicare commission
   filing `300000886` carries `048` but has zero account links in this Atlas.
3. Count every remaining SAM root that lists the symbol, including roots
   without an agency match. Withhold unreviewed shared groups. For reviewed
   groups require the exact SAM and registry identities in
   [`SHARED_CGAC`](../../../deploy/explorer/data/agency_crosswalks.py). Check
   the FAST Book title and symbol exceptions below. This removes 708 more
   pairs. Existing direct links take precedence.

| Agency | Retained symbols | Agency | Retained symbols |
| --- | ---: | --- | ---: |
| Agriculture | 308 | Defense | 337 |
| Health and Human Services | 268 | Treasury | 293 |
| Interior | 268 | Labor | 55 |
| Commerce | 105 | Energy | 111 |
| Executive Office of the President | 44 | Postal Service | 10 |

The Mint, Forest Service, Legal Services Corporation, Postal Regulatory
Commission, Pension Benefit Guaranty Corporation, Peace Corps, Trade and
Development Agency, House and Medicare commission receive zero copied accounts.
Their identity links remain.

### What the publishers show

- Agriculture `100006809` is a SAM `Department/Ind. Agency`. Forest Service
  `100013241` is its `Sub-Tier`. Both carry `012` and 312 symbols. In the
  [Treasury FAST Book](../../../tests/fixtures/treasury_tas_fast_book/fast-book-part-ii-iii-2026-07-31.xlsx),
  `012X2002` names the Rural Housing Voucher Account. The agency column for
  `012X2002.003` also says Agriculture, but its title names the Office of
  Federal Housing Enterprise Oversight at Housing and Urban Development.
  Keep the first. Withhold the second, two forfeiture titles naming Justice
  and Treasury, and a high-risk pool whose title leaves the agency uncertain.
- Defense `100000000` lists `097`, `096`, `017`, `021` and `057` in
  `cgaclist`. Its same-name child `300000404` lists only `097`. The parent
  preserves all 337 symbols, including the 111 on that child.
- Under `020` both durations of `0151` name the Corporation for Public
  Broadcasting and both durations of `0501` name Legal Services. The 24
  symbols in `HELD_TAS` also cover the pension corporation (`016`), postal
  commission (`018`), boundary commission (`019`) and separate cultural
  institutions (`033`).
- Under `011` require the account title to end with the Executive Office name.
  The agency column alone would include Peace Corps and trade accounts,
  even “Peach Corps, Mexico” on `011X7840.128`. For `362` keep only
  `362X5026`, “Registry Fees, Appraisal Subcommittee”, on the subcommittee.
  For `511` keep only `511 1734` on Court Services. All 15 `049` accounts
  belong to the National Science Foundation grouping.

## How the identity decisions were checked

The pinned registry release
(`abe73d03fd798e9acd3a49339a69c63b68d1528a889b24f97024cd08626d154c`)
has 473 organizations, 73 bridges, 157 aliases, 2,161 fiscal-code rows
and 30 non-emissions. Only 29 aliases marked `same` qualify. The 726 unique
Federal Procurement Data System (FPDS) codes identify SAM filings. CGAC
and financial reporting codes provide context under REF-083. [USAspending](../../../tests/fixtures/usaspending_agency_codes/agency-codes-2026-09-17.csv)
supplies names and filing levels.

| Evidence basis | SAM | OPM |
| --- | ---: | ---: |
| Unique FPDS code and name | 194 | 0 |
| Unique FPDS code and reviewed variant | 19 | 0 |
| Unique FPDS code and parent context | 2 | 0 |
| Unique FPDS code and verified alias | 2 | 0 |
| Exact or normalized official name | 3 | 232 |
| Reviewed publisher variant | 1 | 4 |
| Verified alias | 1 | 2 |
| Verified alias with parent | 0 | 3 |
| Parent-disambiguated name | 0 | 4 |

- The registry marks “board of governors of federal reserve system” as
  `partOf` Federal Register 188. OPM separates `FRBG` from `FR`. Hold SAM
  `300000543` and its child `300000600`. Hold `LL11` because no reviewed
  identifier ties “FUTURE OF THE NAVY COMMISSION” to Federal Register 623.
- Prefer the filing selected by the registry's `levelDisambiguated` rule.
  Appraisal Subcommittee `500049350` and child `500049351` have the same name
  and neither has a registry fiscal code. Keep the root. The audit records
  82 twins without the selected code, 29 twins of existing bridges and
  three children of uncoded roots.
- The loader applies registry exclusions including CISA under DHS (REF-088),
  the Udall Foundation pair and deferred agencies 258 and 568. The eCFR
  Export-Import Bank refusal affects only that pair. The audit retains
  separate reasons for the U.S. section of the boundary commission, the HHS
  Program Support Center filings and Smithsonian subset `SM03`.
- Two SAM filings say `OFFICE OF OPERATIONS`. Agriculture's `100525711` has
  code `12B4`. General Services' `100525516` has `4719`. Only the first
  matches Agriculture's office. Historical matches retain the original
  agency and name successors in the notes.
- The TSVs preserve labels. `DNFE` ends in a period. `LG00` puts reporting
  history after the name without a `NOTE:` marker.

## Verification and integration

[The tests](../../../deploy/explorer/data/test_agency_crosswalks.py) use the
checked-in publisher files and approved decisions. They compare the prior
account rule with the corrected result, pin the exact removed pairs and
exercise malformed inputs and prohibited matches through the production
loader. The OPM label digest covers the sorted code, tab, preferred label
and newline for each of the 790 codes outside the eight existing bridges.

During T2A integration, import `CROSSWALK_FILES` from `agency_crosswalks`
and include `*CROSSWALK_FILES` in `build_version()` in
`deploy/explorer/data/build.py`. This branch leaves that file unchanged.
The export covers both match TSVs. The unmatched audit does not drive builds.
