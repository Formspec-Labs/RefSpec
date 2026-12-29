# Which act a Code section is part of, and what the house's rules say

Fetched on 2026-12-29 with `scripts/fetch.py`.

| File | What it holds |
| --- | --- |
| `credits.tsv.xz` | The first law in the source credit of 50,973 U.S. Code sections. From the House's XML of release point 119-102, the same file that `headings.parquet` in `usc-names-and-rewrites-2026-12-26` came from. |
| `short-titles.tsv.xz` | The 10,551 places in the Code that say what an act may be cited as, in the House's words, with the section each stands in or under. From the same XML, by `scripts/short_titles.py`. |
| `names.tsv` | Names that a Claude model checked: acts that are one title of a larger law, acts that the House's index lacks or files under another name, and the other name most people use. `source` says where each stands. A row with no name drops an index name that looks like it names only one title of its law. |
| `rules.json.xz` | The text of 20 CFR parts from the eCFR of 2026-12-21, as lines. |
| `house.tsv` | Each line that the front page's house shows, with the rule it describes and words of that rule. |

`tools/build_section_laws.py` makes `src/refspec/resources/section_laws` from the first three. `deploy/explorer/data/short_titles.py` reads
how much of its law each short title covers.
`deploy/explorer/data/test_house.py` checks that every quote is in its rule and every line is the one on the page.

The short title notes were read on Cornell's copy of the Code (law.cornell.edu/uscode/text) on 2026-12-29, because the
House's site can't be reached from the cloud. Four names rest on the House's index alone, and their rows say so.

**Checked by sample:** the names from `short-titles.tsv.xz`. The changes were compared with the names before, all renamed
whole laws and all names used outside the title that prints them were read, and 45 of the other groups.

**Not checked:** the names that the House's index gives a whole law were compared with the credits but not read one by
one. 3,823 of the 33,220 sections belong to a law with no name here, and those keep the law's number.
