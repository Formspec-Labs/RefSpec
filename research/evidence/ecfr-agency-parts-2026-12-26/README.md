# Which agency writes each CFR part

The eCFR's agency list says which chapters each agency writes. Its structure files say which parts
each chapter holds. Together they name a writer for 8,316 of the 8,317 parts in force on
2026-12-22. The one without is 2 CFR part 1900, in the Agency for Global Media's chapter XIX, which
the agency list leaves out.

| File | Holds |
| --- | --- |
| `fetch.jsonl` | Address, size, SHA-256 and time of each file fetched on 2026-12-26 |
| `structure.tsv` | Every title, subtitle, chapter and subchapter in force, with the parts directly under it |
| `blind/` | What the reviewers saw |
| `key/` | The agency behind each option and row. No reviewer saw it |
| `verdicts/` | Each reviewer's answers |
| `review.jsonl` | The agreed answers and the separately marked FAR attribution below |
| `derive.py` | Rebuilds `structure.tsv` and `review.jsonl` |

The agency list was the same, byte for byte, as the copy of 2026-08-15 that RefSpec already pins at
`tests/fixtures/cfr_list_of_subjects/ecfr-agencies-2026-08-15.json`.

The explorer now reads each part's place from `deploy/explorer/data/cfr/parts.tsv` (REF-094), which
leaves out numbers without rules. `structure.tsv` stays as the record of what this review used.

## The review

The eCFR and the Federal Register each list agencies, under different names. Matching them takes
judgment, so two reviewers did it apart. Both were Claude models, one Opus and one Sonnet. Neither
saw the other's answers, the addresses that suggest a match, or the earlier decisions.

1. **Same agency?** Each of the 316 eCFR agencies came with four Federal Register agencies of
   similar name, the one with the same address if there was one, and an unrelated one, in random
   order. The reviewers agreed on every row: 261 matches and 55 without one. Hidden among the rows
   were 18 matches and one refusal that the owner had decided before. Both reviewers gave all 19
   the same answer as the owner.
2. **Whose rules?** The 55 without a match, and four whose headings raised a question, came with
   the whole Federal Register list of 473. The reviewers agreed on 58 of 59. They found no match
   that round 1 had missed, and placed 41 offices or sets of rules under the agency they belong to.
   They differed on whether the FAA stands behind the Office of Commercial Space Transportation's
   rules. Its rules stay with that office, as the eCFR says.

The Food and Nutrition Service's chapter has been headed "Food and Nutrition Administration" since
2026-06-24, though the agency list keeps the old name. Both reviewers placed its rules with the new
agency.

## Federal Acquisition Regulation, 2026-12-28

The eCFR lists the Federal Acquisition Regulatory Council under `federal-acquisition-regulation`
for title 48, chapter 1 only. The chapter heading reads “Federal Acquisition Regulation”.
Chapter 2 begins the separate Defense Acquisition Regulations System. Both reviewers distinguished
the Council from the System (round 1 row 253 and round 2 row 39).

The Federal Register lists the Federal Acquisition Regulation System as FAR (agency 539).
OIRA calls the joint entry for code 9000 “DOD/GSA/NASA (FAR)”. RefSpec links the 51 parts in
force in chapter 1 to that entry as `writer`, leaving `same` empty. The `basis` field identifies
this later decision. The original verdicts stand.
