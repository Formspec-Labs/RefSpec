# U.S. Code section names, and where rewritten titles put old sections

The Office of the Law Revision Counsel of the House publishes everything here. The explorer
reads three files: `headings.parquet`, `former-sections.tsv` and `standing.tsv` (REF-097).

| File | Holds | Made by |
| --- | --- | --- |
| `headings.parquet` | Status, number and heading of 61,121 sections, through Public Law 119-102 | `scripts/headings.py` |
| `standing.tsv` | For 16,966 sections of the titles that Congress enacted as law: the law that first wrote the section, its number then, and the laws that renumbered it | `scripts/standing.py` |
| `former-sections.tsv` | Table I: each old section or range, and each place its text went | `scripts/table1.py` |
| `usctable1.html.xz` | Table I as fetched on 2026-12-26 | |

Sources:

- `https://uscode.house.gov/download/releasepoints/us/pl/119/102/xml_uscAll@119-102.zip`, SHA-256
  `55c8d19543c4a972a33e33532b592ac3984c83fdcb04de9f5a64ef1f8483d300`, the file behind
  `usc-section-oracle-2026-08-24`. It is not in the repository.
- `https://uscode.house.gov/tables/usctable1.html`, 1,743,432 bytes, SHA-256
  `ec136506dba0247c54601eb04a1285640f6d45adc04f39abe64762ac73db28b6`, current through the 2024
  main edition.

## Reading Table I

A cell such as "733 (words after semicolon), 734" names sections 733 and 734. Whatever the script
cannot place, or the table gives as repealed, eliminated, omitted, a note or only "See", becomes a
row without a new section. So text that is not accounted for shows as missing, never as moved.
`--unread` prints the 120 cells that it does not fully read. Most name the acts of the former
Appendix to Title 5 (FACA, the Inspector General Act and the Ethics in Government Act) by their own
sections. Those are not followed.

Six titles (31, 41, 46, 49, 51 and 54) also have a table that RefSpec had already read from a
printed edition. They agree on 2,747 of the 2,768 old sections that both name. The other 21:

- 5 because Table I says "Transfer to 15 U.S.C. 1546", which this script leaves unplaced.
- 5 because the older table counts a section such as 1607a-2 as part of 1607a.
- 4 because Table I sends "11, 11a, 12, 13" of title 41 to "6301 to 6304" and the older table pairs them.
- 1 where the sources differ: 16 U.S.C. 458a went to 104908 in the 2014 edition and 104905 in Table I.
- 6 where only one of the two shows some text as lost, or names one more place.

The explorer uses the older tables for those six titles.

## Why `standing.tsv` matters

A section number can be emptied and used again. Table I sends the Army's old section 1b of title 10
to 3062, which since 2021 is a section on contract regulations. The Army's section is 7062 now. The
source credit of 7062 says so: "Aug. 10, 1956, ch. 1041, 70A Stat. 166, § 3062 ... renumbered § 7062".
324 credits are worded in ways that the script does not read, and those sections count as unknown.
