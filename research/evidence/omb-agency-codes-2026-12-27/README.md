# The agency behind an OMB control number

The first four digits of a control number are an agency code, and each request in OIRA's inventory names one too.

| File | Holds |
| --- | --- |
| `AGY_AGENCY_LIST.xml` | OIRA's own list of 448 codes with names, fetched on 2026-12-27 from `https://www.reginfo.gov/public/do/XMLViewFileAction?f=AGY_AGENCY_LIST.xml`. SHA-256 `596f5a534a6f5fdf7a1c115b8a153b885e762a0a5a5e48397e479165927ff566` |
| `matches.tsv` | For each code that a control number uses, the Federal Register's agency |

`tools/build_omb_agencies.py` joins the two into the resource that `refspec.registry.omb_inventory.agency_codes` reads.

A Claude model made the matches, by name, and read each against both lists. No person has approved them one by one. `match` is `same` when the code and the agency are
one office, and `part` when the Federal Register does not list the office, so the match is the agency responsible for its work.
Codes such as "Departmental and Others" are the department itself.

Four codes have no match. The National Gallery of Art (3100) and Grants.gov (4040) are not on the Federal Register's
list. 3200 and 3312 stand for "Other Independent Agencies" and "Other Temporary Commissions".

A code is not always the agency of today. OIRA renames a code when an agency is renamed, and a form can move: 53
control numbers have requests under two codes. A reader should take the latest request's code, and the number's own
prefix only where no request is held.

Specific-office overrides reviewed on 2026-12-28 (RefSpec#44):

- `0584` (`Food and Nutrition Service`) maps to `food-and-nutrition-administration` (`same`), matching the 50 active
  requests after the 2026 rename (`event:fr200`). Forty-one of the 91 numbers under `0584` appear only in the 2001
  inventory, before that rename.
- `0608` (`Economic and Statistical Analysis`) maps to `economic-analysis-bureau` (`same`), `0712` (`US Marine Corps`)
  to `navy-department` (`part`), `0915` (`Health Services Administration`) to
  `health-resources-and-services-administration` (`same`), and `1293` (`Veterans' Employment and Training`) to
  `veterans-employment-and-training-service` (`same`).
- `1515` (`Customs Revenue Function`) maps to `customs-service` (`same`); all 98 numbers under `1515` in this inventory
  appear only in the 2001 list, prior to the 2003 transfer into Homeland Security / CBP (`1651`).

OIRA lists `0750` as Defense Acquisition Regulations Council (DARC). All eight active requests
under that code name the Defense Federal Acquisition Regulation Supplement. They now lead to
the Defense Acquisition Regulations System (Federal Register agency 97). The match stays
`part` so the explorer also shows the Council's own name. The separate `9000` entry names
DOD/GSA/NASA (FAR) and leads to the Federal Acquisition Regulation System (agency 539).
