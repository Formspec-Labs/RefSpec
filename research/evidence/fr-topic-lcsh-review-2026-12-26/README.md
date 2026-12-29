# Federal Register topics matched to Library of Congress headings, 2026-12-26

A blind review of all 1,044 Federal Register topics against the Library of Congress Subject
Headings (LCSH). RefSpec reviewed these matches (REF-036). The blind review and authority
audit yielded 1,002 matches for 898 topics. The [follow-up review](#follow-up-coverage)
raised that to 1,006 matches for 902 topics. `unmatched.tsv` lists the 66 topics that
still have neither a heading nor a reviewed [agency or place link](../fr-topic-entity-links-2026-12-28/README.md).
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
   disputed. The first pass kept a pair when the new answer agreed with a first-round answer.
   The 2026-12-28 audit below describes the additional directional matches and exclusions.

| Relation, read from the topic | Matches |
| --- | ---: |
| `exactMatch` | 502 |
| `closeMatch` | 258 |
| `narrowMatch` (the heading is one part of the topic) | 141 |
| `broadMatch` (the heading contains the topic) | 105 |

753 topics have an exact or close match. The `agreed` column distinguishes 855 first-round
agreements (`both`), 123 agreements after settling (`settled`), 24 directional matches
(`weaker`), and four narrower headings from the follow-up (`followup`). The explorer reads
all of them (REF-092), and the release carries them as `subject-headings` (REF-105). No
Atlas mapping release does.

## Recheck on 2026-12-28

The prior file contained 986 rows. We removed eight and added 24. Seven topics lost their
only match, and six previously unmatched topics gained one.

### Which records can stand alone?

None of the six labels below has an exact match in `collection_LCSHAuthorizedHeadings`
in the 2026-08-06 MADS/RDF file. The table lists every record with that authoritative
label. A dash means the file has no such record.

| Label | Subdivision (MARC 180) | Untraced reference (MARC 150) |
| --- | --- | --- |
| Charitable contributions | sh99004967 | sh85022654 |
| Employment | sh99005236 | — |
| Fees | sh00005654 | — |
| Security measures | sh99005297 | — |
| Additives | sh99002117 | sh85000820 |
| Standards | sh00007508 | sh85127314 |

For example, line 517795 has `sh99005236`, `180  $xEmployment`, membership in
`collection_Subdivisions` and the note “Use as a topical subdivision under classes of
persons and ethnic groups.” The name alone would have let it through. On line 247877,
`150  $aAdditives` looks like a topic, but `sh85000820` belongs to
`collection_UntracedReference`. Color additives retains its separate narrower match
to Coloring matter in food. The other five topics now appear in `unmatched.tsv`.

Two more topics moved to `unmatched.tsv`. The Library of Congress records for
[Economic statistics](https://id.loc.gov/authorities/subjects/sh85040845.marcxml.xml)
and [Government employees](https://id.loc.gov/authorities/subjects/sh85056061.marcxml.xml)
both have a 150 label, but [MARC 008/09](https://www.loc.gov/marc/authority/ad008.html)
marks them as traced references (`c`). Field 260 directs readers to use
`Economic conditions--Statistics` under places and `Officials and employees` under
jurisdictions. It also allows `Government employees` under specific subjects. The pinned
records on lines 287885 and 302953 belong only to `collection_LCSH_General`.
Both Federal Register topics remain available as separate ideas in the explorer.

At the end of that audit, 911 distinct IDs qualified for `verified-headings.tsv`. The verifier requires
`collection_LCSHAuthorizedHeadings` for every ID. To reproduce the check from this directory, run

```sh
uv run --with orjson python verify_headings.py /path/to/lcsh-subjects-madsrdf-2026-08-06.jsonld.gz | diff - verified-headings.tsv
```

### How the disputed pairs were counted

Of 183 disputed pairs, 123 have an ordinary settled match in the file. For the 28 disagreements
over direction or proximity, we used the directional answer when the other round said
`near_same`. Each pair number below refers to `key.json` and `answers/settling-round.jsonl`.

| Decision | Pair numbers |
| --- | --- |
| `broadMatch` (11) | 1, 60, 77, 81, 150, 168, 169, 176, 181, 188, 199 |
| `narrowMatch` (13) | 8, 28, 74, 79, 86, 97, 104, 114, 124, 129, 139, 213, 223 |
| Withheld because reviewer B and the settling reviewer gave opposite directions | 37, 43, 210, 220 |

For example, pair 114 links Cacao products to Cocoa as a narrower match. The note on
`sh85027619` (line 274731) describes the commercial product and directs works on the tree
to Cacao. Pairs 168 and 199 lead from Government property management to Government property
and from Grants administration to Grants-in-aid. These are broader search links. They do
not establish that all grants are intergovernmental grants.

The other 32 omissions include all 26 `related` verdicts, one `unrelated` (193), one
`insufficient_evidence` (58) and four previously excluded pairs (119, 175, 182, 196).
The original packets, answers and key remain unchanged.

## Follow-up coverage

The rechecked file had 146 unmatched topics. Four now have narrower LCSH links. The
original packets and answers supplied the regulation examples. In the pinned Library of
Congress MADS/RDF file, `verify_headings.py` checks each heading's authoritative label,
authority type, MARC tag and membership in `collection_LCSHAuthorizedHeadings`.
[`verified-headings.tsv`](verified-headings.tsv) records tag 150 for all four.

| Federal Register topic | Narrower LCSH heading | Scope in the source |
| --- | --- | --- |
| Fees | `sh85141551` User charges | Line 388304 names `User fees` and `Fees and charges (User charges)` as variants. The packet includes rules titled “User fees” and “Certification program for access to the Death Master File.” The link covers fees for a service. |
| Government employees | `sh85026387` Civil service | Line 273502 limits the heading to career government service and sends readers looking for broader government employment to jurisdiction-specific headings. The topic gives “Civil service system” as another name. |
| Motor vehicle pollution | `sh85010310` Automobiles--Motors--Exhaust gas | Line 257337 lists `Automobile emissions` as a variant. The topic covers vehicle emissions, fuels and nonroad engines. The heading covers automobile exhaust. |
| Motor vehicle safety | `sh85010362` Automobiles--Safety measures | Line 257389 cites accident prevention and narrower automobile safety headings. The topic also covers other vehicles. The similarly worded motor vehicle heading is specifically for congresses. |

The audit kept the six authority exclusions above and the settling decisions for Lawn darts,
Marketing agreements, Relocation assistance, and Equal access to justice. The remaining
topic decisions are in the [follow-up evidence](../fr-topic-entity-links-2026-12-28/README.md#topics-without-a-link).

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
- Agencies and places can have separate Explorer links from the follow-up. The reviewed LCSH
  evidence covers the subject authority file. Many agency and place names belong to the name file.
- Ten candidates and two suggestions for each topic do not prove that no better heading exists.

## Files

| File | Holds |
| --- | --- |
| `matches.tsv`, `unmatched.tsv` | The result |
| `verified-headings.tsv`, `verify_headings.py` | Checked IDs, MARC tags and line numbers, and the source check that produces them |
| `blind/` | The briefs and packets exactly as reviewers saw them |
| `answers/` | Every answer with its reason |
| `key.json` | What each row and letter stood for, and which rows were planted |
