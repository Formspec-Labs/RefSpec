# Federal Register topics matched to Library of Congress headings, 2026-12-26

A blind review of all 1,044 Federal Register topics against the Library of Congress Subject
Headings (LCSH). No publisher states these matches (REF-036). `matches.tsv` holds 987
matches for 899 topics, and `unmatched.tsv` lists the 145 topics left without one.
`deploy/explorer/data/subjects.py` reads `matches.tsv`. The decision is REF-092.

## How it was done

1. **Candidates.** A word search over 514,837 headings gave each topic up to ten. It used the
   topic's name and its other names in the Federal Register Thesaurus, the headings' own
   other names, and terms that publishers already match to a heading.
2. **First round.** Two reviewers, each spread over eight parallel sessions, judged every topic
   alone. They saw the topic, its other names, the titles of up to four rules filed under it, and
   the candidates in random order. They did not see how a candidate was found, any score, its
   place in the hierarchy, or another answer. They could name a heading that the search missed.
   It counts only if LCSH has it. Reviewer A was Claude Opus and reviewer B was Claude Sonnet.
3. **Agreement.** The rule is the one in `plans/relation-adjudicating-gate-v2-design.md`: the same
   relation from both, or `same` with `near_same`, which gives `closeMatch`.
4. **Settling round.** 183 pairs had no agreement and belonged to a topic with no agreed exact or
   close match. Two fresh Opus sessions judged each pair on its own, without knowing that it was
   disputed. A pair is kept when the new answer agrees with a first-round answer under the same
   rule. 126 were kept and 57 refused.
5. **Subdivisions.** Some LCSH records exist only to follow another heading ("Airports--Security
   measures"). Three matches to those were dropped because the topic has a full heading, and an
   exact match to one is recorded as close.

| Relation, read from the topic | Matches |
| --- | ---: |
| `exactMatch` | 504 |
| `closeMatch` | 263 |
| `narrowMatch` (the heading is one part of the topic) | 124 |
| `broadMatch` (the heading contains the topic) | 96 |

759 topics have an exact or close match. The `agreed` column says `both` for the 863 matches
from the first round and `settled` for the other 124.

## Planted checks

| Check | Rows | Result |
| --- | ---: | --- |
| Another topic's candidates | 24 | Neither reviewer picked any. Both named the right heading unaided in 21. |
| Best candidates removed | 24 | Reviewers recovered a heading they had chosen elsewhere in 22 (A) and 21 (B). |
| Random pairs, settling round | 16 | All called unrelated. |
| Pairs already agreed, settling round | 24 | 20 confirmed. 3 differed on the relation, and "Disability benefits" to "Disability insurance" was called only related. |

The four agreed pairs that the third reviewer saw differently stay as first agreed, because the
other agreed pairs did not get a third look.

## Limits

- All reviewers are Claude models, so they can share a blind spot. The gate's plan asks for two
  model families, and none other was available. No person has checked the matches.
- Most unmatched topics are countries, states and agencies. The Library of Congress keeps those in
  its name file, which RefSpec does not hold for them.
- Ten candidates and two suggestions for each topic do not prove that no better heading exists.

## Files

| File | Holds |
| --- | --- |
| `matches.tsv`, `unmatched.tsv` | The result |
| `blind/` | The briefs and packets exactly as reviewers saw them |
| `answers/` | Every answer with its reason |
| `key.json` | What each row and letter stood for, and which rows were planted |
