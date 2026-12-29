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
| Original 45 | Current checks | 791 | 791 |
| 268 at `f888e3bcb` | Copy every SAM account | 3,478 | 30,753 |
| 267 at `056174002` | Exclude every registry child and apply the first title review | 3,248 | 3,248 |
| 267 after review | Current checks | 3,228 | 3,228 |

The Explorer now shows **3,228 distinct symbols across 107 agencies**.
The second review withheld 31 more symbols and restored 11. Compared with
copying every SAM account, the checks remove 27,525 pairs. The Board of
Governors filing dropped from the identity list had no accounts. Under
the same checks, the 222 added SAM matches contribute 2,437 pairs.

1. Start with SAM departments and independent agencies. The pinned Atlas
   gives all 738 sub-tiers a parent, leaving 169 roots. Excluding sub-tier
   copies removes 26,786 distinct pairs. The 149 matched sub-tier filings
   reach 148 registry agencies. With the roots' account links removed, those
   filings produce zero copies, including on the three dual filings below.
2. Count each root once per fiscal code, even without an agency match.
   For shared codes, require the exact SAM and registry pair in
   [`SHARED_CGAC`](../../../deploy/explorer/data/agency_crosswalks.py).
   This excludes 605 pairs on other roots. A registry child also needs a
   dedicated code that its parent does not share. Direct links take precedence.
3. For the Executive Office of the President, keep only titles ending in
   the office's name. That excludes 75 symbols under `011`, including Peace
   Corps and trade accounts. Keep only `511 1734` for Court Services, excluding
   four more, and `362X5026` for the Appraisal Subcommittee. Withhold the 55
   exact symbols below. The fiscal and title checks together remove 739 pairs.

| Agency | Retained symbols | Agency | Retained symbols |
| --- | ---: | --- | ---: |
| Defense | 336 | Agriculture | 308 |
| Treasury | 291 | Transportation | 271 |
| Health and Human Services | 268 | Interior | 266 |
| Homeland Security | 177 | Energy | 107 |
| Commerce | 102 | Justice | 94 |
| State | 91 | Veterans Affairs | 74 |
| Labor | 54 | Executive Office of the President | 44 |
| Social Security Administration | 20 | Office of Personnel Management | 15 |
| Postal Service | 10 | Securities and Exchange Commission | 5 |

### Why the three registry children qualify

The Federal Register groups all three under the National Foundation on the
Arts and the Humanities (342). The foundation has no SAM root or accounts.
Each child has both a SAM root and a sub-tier with the same name and code.
Only the root supplies links. No other matched SAM root has a registry parent.

| Agency | SAM root | Excluded sub-tier | Restored symbols |
| --- | --- | --- | --- |
| National Endowment for the Arts | `100241110` | `300000252` | `417 0100`, `417X0100`, `417X0101`, `417X0400`, `417X8040` |
| National Endowment for the Humanities | `100171765` | `300000253` | `418 0200`, `418X0200`, `418X8050` |
| Institute of Museum and Library Services | `300000036` | `300000248` | `474 0301`, `474X0301`, `474X8080` |

Agriculture (`100006809`) and its Forest Service sub-tier (`100013241`) both
list 312 symbols under `012`. Only Agriculture gets copies, and four titles
are withheld. Defense (`100000000`) lists five codes, `097`, `096`, `017`,
`021` and `057`. Its same-name sub-tier (`300000404`) lists only `097`.
The root supplies 336 of the 337 symbols after the court exclusion below.

The Mint, Legal Services Corporation, Postal Regulatory Commission, Pension
Benefit Guaranty Corporation, Peace Corps and Trade and Development Agency
retain their identities and receive zero copies. The same holds for the
House sub-tier (`500048627`, 78 congressional accounts under `000`) and the
Medicare commission sub-tier (`300000886`, no accounts under `048`).

### FAST Book title review

We compared the [Treasury FAST Book](../../../tests/fixtures/treasury_tas_fast_book/fast-book-part-ii-iii-2026-07-31.xlsx)
agency and title fields for all 3,248 previously linked symbols and the 11
restored symbols. The review checked department names, abbreviations, boards,
commissions and other organizations against the SAM and Federal Register
rosters. A hold suppresses the agency copy only. It does not assign the
account to the organization named in the title. The Surface Transportation
Board still links to `472 0301` and the International Trade Commission to
`034X0100` and `034X6340` through their own codes.

- Part II rows 2341–2342 both list Homeland Security. The title of
  `070X6157.005` ends in “Homeland Security”. The next subaccount,
  `070X6157.006`, ends in “United States Coast Guard, Treasury Department”.
  Keep the first and withhold the second. In `070X6698`, “Treasury Bonds”
  describes collateral, so that link stays.
- Rows 407–408 both list Agriculture. The title of `012X2002.003` names
  Housing and Urban Development. The base symbol `012X2002` names the Rural
  Housing Voucher Account at the Rural Housing Service. Only the base stays.
- Rows 2913–2914 name the [Federal Energy Regulatory Commission](https://www.ferc.gov/what-ferc-does)
  in both salary accounts. Rows 3017–3018 use only “FERC” in the deposit
  titles. The agency column says Energy in all four rows.
- The [First Responder Network Authority](https://firstnet.gov/about),
  [National Indian Gaming Commission](https://www.nigc.gov/biographies/chief-of-staff/)
  and [Foreign Claims Settlement Commission](https://www.justice.gov/fcsc/about-commission)
  each describe their independence within a department. The
  [Civilian Board of Contract Appeals](https://www.gsa.gov/directives-library/application-of-gsa-policies-to-the-cbca)
  is a component of General Services, so both `047 0610` and
  `047X0610` stay.
- The review also withholds joint funds, named interagency bodies and titles
  that leave the organization uncertain. For example, `036 0169` and
  `036X0169` name Defense and Veterans Affairs. The [Court of Appeals for
  the Armed Forces](https://uscode.house.gov/us/usc/t10/s941/) sits in
  Defense for administrative purposes only.
- The review covers federal organizations. A payment to a local recipient,
  such as the District of Columbia Water and Sewer Authority on `020X1796`,
  or the word “interagency” in a program name does not by itself identify
  a second federal agency.

The complete `HELD_TAS` set follows. A space and an `X` identify different
symbols. The review also preserves subaccount suffixes.

| Organization or ambiguity in the title | Withheld symbols |
| --- | --- |
| Housing oversight, Justice, Treasury and a high-risk pool under Agriculture | `012X2002.003`, `012X5410`, `012X5411`, `012X6320` |
| First Responder Network Authority and [International Trade Commission](https://www.usitc.gov/press_room/about_usitc.htm) | `013 4421`, `013X8609`, `013X5521` |
| National Indian Gaming Commission | `014X0118`, `014X5141` |
| Foreign Claims Settlement Commission | `015 0100`, `015X0104`, `015X6078` |
| [Parole Commission](https://uscode.house.gov/us/usc/t18/partIII.html), [Court Services](https://www.csosa.gov/2025/08/04/csosa-celebrates-25-years/) and [Ounce of Prevention Council](https://uscode.house.gov/us/usc/t34/s12131/) | `015 1061`, `015X6866`, `015X8591` |
| Pension Benefit Guaranty Corporation and Panama Canal Commission | `016 4204`, `016X4204`, `016X6110`, `016X5155` |
| Postal Regulatory Commission | `018 0200` |
| International Boundary and Water Commission, American sections of international commissions and fisheries commissions | `019 1069`, `019X1069`, `019X1078`, `019 1082`, `019X1082`, `019 1087` |
| Public broadcasting, Legal Services, Committee on Foreign Investment and [D.C. National Guard](https://dc.ng.mil/About-Us/) | `020 0151`, `020X0151`, `020 0501`, `020X0501`, `020X0165`, `020X1701` |
| Postal Service benefits under OPM | `024X0813`, `024X5391` |
| Health and Human Services under Social Security | `028X6724` |
| National Gallery of Art and the Kennedy and Wilson centers | `033 0200`, `033X0200`, `033X0201`, `033X0301`, `033 0302`, `033X0302`, `033 0303`, `033X0303`, `033 0400` |
| Joint Defense and Veterans Affairs funds | `036X0165`, `036 0169`, `036X0169` |
| Securities Investor Protection Corporation (separate SAM root `300000033`, code `576`) | `050X4068` |
| [Surface Transportation Board](https://www.stb.gov/about-stb/) | `069X0301` |
| Treasury under Homeland Security | `070X6157.006` |
| Federal Energy Regulatory Commission | `089 0212`, `089X0212`, `089X6430`, `089X6432` |
| Court of Appeals for the Armed Forces | `097 0104` |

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

- The loader rejects all 121 `partOf` aliases as evidence of identity with
  their parent. For 30 rows, it checks the source identifier. For the other
  91, it checks the registry's [name key](../../../src/refspec/atlas/agency_projection.py)
  in publisher and inverted order. “FEDERAL RESERVE SYSTEM, BOARD OF GOVERNORS”
  becomes “board of governors of federal reserve system”, a component of
  Federal Register 188. This excludes SAM `300000543`, its child `300000600`
  and OPM `FRBG` from that match. OPM `FR` still identifies the System.
- OPM `LL11` says “FUTURE OF THE NAVY COMMISSION”. It has no `partOf`
  alias. The loader separately holds that filing because no reviewed
  identifier connects it to Federal Register 623 or another agency.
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
