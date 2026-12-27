# Sections of the U.S. Code that cite each other

`references.parquet` has one row for each pair of sections where the text of the first cites the second, with the
number of times. The Office of the Law Revision Counsel of the House marked every one of these citations as a link in
its XML edition of the Code. Nothing here is recognized from prose. The explorer reads this file (REF-099).

| Count | What |
| --- | --- |
| 87,586 | References in the text of the Code, the same number as in `uslm-reference-edges-2026-08-07` |
| 115 | Left out: a section citing itself |
| 3 | Left out: one end is in a title's appendix, or in no section |
| 87,468 | References kept, between 60,452 pairs of sections |

Source: `https://uscode.house.gov/download/releasepoints/us/pl/119/102/xml_uscAll@119-102.zip`, SHA-256
`55c8d19543c4a972a33e33532b592ac3984c83fdcb04de9f5a64ef1f8483d300`. It is not in the repository. The script checks
each title in it against the digest and count in the August manifest. It takes about 15 seconds:

```sh
uv run python research/evidence/usc-section-references-2026-12-27/scripts/references.py xml_uscAll_119-102.zip
```

## What it does not hold

- **Unmarked citations.** The House marks about 83% of the citations in title 42 and 9% of those in title 26. A
  section with no row here may still cite others.
- **Notes and source credits.** Those are the editors' words, or laws that never became part of a section.
- **Whole chapters and titles, and the middle of a range.** "Sections 261 to 264 of this title" gives no row.
  A printed range such as 16 U.S.C. 461-467 is kept as one target, which is not a section.

## Check of the links

For each of the 90,660 links to a section that sit outside notes, credits and tables of contents, the printed text was
compared with the address. The section number is the same in all of them, and so is the title wherever the text names one.
