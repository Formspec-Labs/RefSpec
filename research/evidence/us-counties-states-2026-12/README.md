# Census state and county rosters

The roster contains 60 state and area codes. The Election Administration and
Voting Survey (EAVS) covers 56 of them. Those 56 jurisdictions contain 3,235
active county codes in the 2022 geography, including 91 in the five territories.

## Reproduce and verify

Run from the repository root.

```sh
uv run --frozen python tools/build_county_roster.py --check
```

The check authenticates the manifest, compressed files and original bytes
before parsing them. It also compares the state and county keys with two
digests measured from the EAVS dimensions. Each digest covers the sorted,
concatenated ASCII codes of fixed width, including leading zeros. To compare
the sets directly, set `REFSPEC_EAVS_CLC_DIR` to an EAVS checkout with the
Parquet dimensions under `data/enriched/companions/dimensions` and run
`uv run --frozen pytest tests/test_counties_roster.py`. The build reads no
sibling files. Use `--output rosters.json` in place of `--check` to write a
new file after verification.

## Where the rows came from

[The manifest](sources.json) records the URLs, acquisition times, byte counts,
digests and terms for the three original Census captures. Requests used
`RefSpec-Civic-Builder/1.0 (+https://ref.formspec.org)`. Each gzip file
expands to the unmodified response body. Row digests identify those original
bytes.

* The 2020 national state file has 57 rows, including the U.S. Minor Outlying
  Islands. The [Census companion table](https://www.census.gov/library/reference/code-lists/ansi.html)
  in `ansi.html.gz`, lines 6622–6672, lists area name, state code, abbreviation
  and status. Its three status 3 entries supply Federated States of Micronesia
  (64, FM), Marshall Islands (68, MH) and Palau (70, PW). The table defines
  status 3 as independent nations in free association. It supplies no national
  standard codes for them. All 60 rows use the 2020 state code vintage.
* The national county file has 3,235 data rows. Lines 311–318 are the eight
  former Connecticut counties. Line 3233 puts Midway Islands (74300) between
  Yauco Municipio in Puerto Rico and St. Croix Island in the Virgin Islands.
  Its state code 74 puts it outside EAVS. Removing those nine rows and adding
  nine planning regions leaves the total unchanged.
* The [existing Connecticut crosswalk](../county-succession-2026-12-20/sources.json)
  supplies both the new county codes and mixed-case names. Its quoted header
  spans lines 1–5. In line 6, `09|001|Fairfield County|120|Greater Bridgeport Planning Region`
  precedes the town codes and name for Bridgeport. Line 13 places Shelton
  from the same former county in region 140. The old county and either
  region cover different areas. The national standard and class fields
  describe towns, so both county fields remain null for the nine regions.

The national county file distinguishes Fairfax County from Fairfax city.
The following excerpts retain the field order and neighboring records
(lines 2850–2852, 2917–2919 and 2926–2928).

```text
STATE|STATEFP|COUNTYFP|COUNTYNS|COUNTYNAME|CLASSFP|FUNCSTAT
VA|51|057|01480118|Essex County|H1|A
VA|51|059|01480119|Fairfax County|H1|A
VA|51|061|01480120|Fauquier County|H1|A

VA|51|199|01480182|York County|H1|A
VA|51|510|01498415|Alexandria city|C7|F
VA|51|520|01498416|Bristol city|C7|F

VA|51|595|01498422|Emporia city|C7|F
VA|51|600|01789070|Fairfax city|C7|F
VA|51|610|01498423|Falls Church city|C7|F
```

Only `CLASSFP` equal to `C7` sets the independent city flag. The two Fairfax
records therefore carry different codes and classifications.

## Explorer and catalog use

Load the existing change history and call `read_state_roster(records)`
before `read_county_roster(records, sources)` in the shared Explorer build.
Pass the shared source index so the writer attributes links correctly.
The county reader returns its own index for a standalone geography build.
County records point to their state through `parent`. The 21 active codes
that also occur in the 37-row change history use `related` links to their
own history records. These links make no claim of equivalence across vintages.

The DDK fragment supplies both tables and their catalog metadata. Every
county resolves to a state. A missing history row means the selected change
notices do not cover that code.
