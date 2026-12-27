# Every public law since 1957

The explorer reads `laws.tsv.xz`, `recent.tsv` and `placements.tsv` (REF-098, REF-103). Before, it knew a public law only
if the House's Table III placed it in the U.S. Code or the House's index gave it a popular name.

| File | Holds | Made by |
| --- | --- | --- |
| `laws.tsv.xz` | 18,700 public laws, 85-1 to 119-162: date, Statutes at Large page, title and GovInfo's ID | `scripts/laws.py` |
| `recent.tsv` | Public Laws 119-144, 119-155, 119-163 and 119-164, which GovInfo has not published yet: date, titles and the bill's page | `scripts/recent.py` |
| `placements.tsv` | 1,024 places in the Code of Public Laws 119-70 and 119-74 to 119-163 | `scripts/placements.py` |
| `tbl119pl_2nd.html.xz` | The House's classification table as fetched on 2026-12-27 | |
| `sources.tsv` | SHA-256, size and address of each file read | |

Sources, fetched on 2026-12-27:

- GovInfo's metadata for volumes 71 to 138 of the Statutes at Large, and for each law of late 2024 to 2026
  that is not in a volume yet. The files are 100 MB and not in the repository.
- `https://uscode.house.gov/classification/tbl119pl_2nd.html`, prepared by the House on 2026-12-17.

## What was checked

- **No gaps.** Each Congress from the 85th to the 118th has every number from 1 to its last. In the 119th,
  GovInfo had no page for 119-144, 119-155 and 119-163. `recent.tsv` has those and 119-164 from
  the status files of their bills. 119-155 has only a short title, because Congress changed its text and the file
  still gives the first text's official title. When GovInfo publishes a law, its row in `laws.tsv.xz` takes over.
- **Pages.** Table III states the volume of 9,170 of these laws. It agrees for 9,167. The other three are 87-845,
  93-107 and 98-47, where the House's file gives a different volume.
- **Code links.** Of the newly read laws, 118 name a section and title of the Code in their own title and have a
  place in Table III. The two agree for 96. The other 22 name an old number. The ones read are sections that have
  since been renumbered, such as 38 U.S.C. 358, now 1158.
- **Laws that the House does not list.** The House's site has no Table III page for any of 61 of them picked at random.

## Mistakes in the source

- GovInfo's entry for 123 Stat. 2085 prints "Public Law 110-78". The law is 111-78, as that entry's own law tag says.
- 59 dates do not fit the order of the law numbers, such as 1941 for a law of 2008. They are left empty. A few
  may be right.
- The titles of older laws were read by machine from print, so a few have misread letters ("flve-year").
- A title is GovInfo's. For some laws it is a name instead of the official title.
