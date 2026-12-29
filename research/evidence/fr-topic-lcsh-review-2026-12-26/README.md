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

## Independent protocol v2 review, 2026-12-29

The [new crosswalk](admitted-v2.tsv) admits **876 search-only pairs** for 818 Federal
Register topics and [withholds 296](disagreements-v2.tsv). It leaves the historical
review and the Explorer input above unchanged. Of the 1,006 historical matches, 862
survive. Fourteen additional pairs qualify from the blind answers.

| Result from topic to heading | Admitted | Withheld after agreement |
| --- | ---: | ---: |
| `exactMatch` | 470 | 6 |
| `closeMatch` | 204 | 6 |
| `broadMatch` | 87 | 2 |
| `narrowMatch` | 115 | 1 |
| `relatedMatch` | 0 | 0 |

The other 281 withheld pairs have no adjudicated relation. Across all 296 refusals,
145 had conflicting verdicts, 128 lacked independent support, 18 failed the authority
check, four had no blind vote for that ID, and one retained a prior scope exclusion.
Each pair has one refusal reason. The [bundle](crosswalk-bundle-v2.json) also retains
321 suggestions that could not resolve to a unique authorized heading.

### What the judges saw

Ten fresh, read-only OpenAI Codex sessions used `gpt-6.2-sol` with medium reasoning
and the fast service tier. Each session ran outside the checkout with only its brief
and one packet. The runner supplied both files verbatim on standard input and
disabled memory, shell tools, web search, apps and delegation. No judge called a tool.
The [topic answers](answers/first-round-nonanthropic.jsonl) cover rows 1–1,092.
The [pair answers](answers/settling-round-nonanthropic.jsonl) cover rows 1–223.

Two reasons ran to 15 words. Fresh sessions answered only pair rows 19 and 177
again. Row 19 stayed `unrelated`. Row 177 changed from `related` to `broader` and
remains withheld under either answer. The [control receipt](controls-v2.json)
retains the discarded lines, prompt and response hashes, session IDs, elapsed times
and token counts. The CLI reported 510,735 input tokens and 66,036 output tokens
including retries. It supplied no billed amount. Historical model names come from
the original review. Its files identify the reviewer and packet but provide no
model versions or session IDs.

### Control results

| Planted check | Correct | What counted |
| --- | ---: | --- |
| Foreign candidates | 23/24 | No listed pick |
| Random pairs | 16/16 | `unrelated` or `insufficient_evidence` |
| Best candidates removed | 22/24 | A choice the same judge made on the ordinary row for this topic |
| Previously agreed pairs | 23/23 | A mappable relation, with direction checked separately in the fold |

The [scorecard](controls-v2.json) uses `removedHistoricalSameJudge` (22/24).
Replaying the sealed answers with this rule reproduced the [original counts](#planted-checks)
of 22/24 for A and 21/24 for B. A listed pick counts by heading ID. The scorer
trims and lowercases each `missing` suggestion and uses its unique authorized ID
when available. Otherwise it compares the normalized text. A match requires a
choice shared by both answers. An unchosen candidate such as Virgins on row 873
earns no credit.

The OpenAI judge repeated an authorized ID on 20/24 rows
(`removedSameJudgeAuthorizedLcshId`) and recovered a dropped ID on 18/24
(`removedExactDroppedId`). Two more rows repeated unresolved labels.
Row 616 matched “Pacific Islands (Trust Territory)” on row 108, and row 873
matched “United States Virgin Islands” on row 521. These repeats count only
toward reviewer consistency. They supply no mapping evidence.

Both 95% thresholds passed. The specified negative-control measure was 39/40
(97.50% specificity). Conventional precision was 45/46 (97.83%). Recall was 45/47
(95.74%). In [row 488](blind/packet-4.md#488-christmas-trees), the reviewer selected
Forest products despite also supplying Christmas trees. Any planted pick counts as
a false positive. The two misses were Education of disadvantaged (680) and Executive
orders (724). Pair 2, Employment, stays in the answers. Its record on line 517795 reads
`180  $xEmployment` and belongs to `collection_Subdivisions`. The 2026-12-28 exclusion
removes it from positive recall.

### How to audit the decisions

[The fold](fold_v2.py) groups all explicit votes by topic and heading ID. It includes
the repeated agreed pairs. Foreign, removed and random controls contribute no mapping
votes. A topic omission supplies no verdict. A proposed missing label must resolve
exactly and uniquely. The fold requires an Anthropic and an OpenAI answer to the
same packet row and brief, with different actors, groups, providers, models and
responses. It then applies the [universal rule](../../../plans/relation-adjudicating-gate-v2-design.md#agreement-rule-v2)
to the complete set, including dissent from the other round.

All 24 historical `weaker` rows fail. For example, topic row 794 proposes Cocoa
as narrower than Cacao products. Both answers to pair 114 say `near_same`.
That disagreement licenses no predicate. Forty pairs have at least one `related`
vote. Every one also has another verdict. Unanimous `related` would record
`skos:relatedMatch` with `rkaf:notEligible` and emit no mapping.

Two historical `both` rows illustrate why the fold resolves letters before counting
votes. All three reviewers picked `i` (Labeling) in row 911 and `d` (Waste disposal)
in row 1025. Lines 5178 and 4477 identify both as MARC 180 subdivisions. The
historical replacements, Labels and Refuse and refuse disposal, were different
letters. Neither received those votes.

Pair 175 retains the 2026-12-28 exclusion separately from its `closeMatch` vote.
The rules in row 930 include aviation insurance. The Library limits `sh85067046`
on line 313875 to government life insurance for military personnel and directs
general coverage to Insurance--War risks. Line 313671 confirms that distinction.
The general heading `sh85066826` qualifies.

The original verifier checked all 800 distinct admitted IDs against the pinned
Library file, including exact labels, authority type and collection exclusions.
787 had MARC 150 and 13 had MARC 151. The admitted crosswalk has zero SKOS S46
conflicts within exact-match components and zero hierarchy cycles. The full Atlas
still needs its separate cross-release checks.

### Reproduce and integrate

From this directory, set `REFSPEC_LCSH_MADSRDF_PATH` to the pinned
`lcsh-subjects-madsrdf-2026-08-06.jsonld.gz` beside the pinned
`federal-register-topics-zyte.json`. With the dependencies cached, run

```sh
uv run --frozen --offline --with orjson==3.13.0 python -B fold_v2.py --check
```

This reconstructs the judge prompts and responses, checks the source IDs and labels,
and compares all four rebuilt outputs byte for byte. It feeds the sealed verifier
the admitted headings in memory. The check uses the recorded run metadata, makes
no model calls and writes no files. Omit `--check` to regenerate the files.

The [subject adapter](../../../src/refspec/atlas/v3_registry_alignments_subject.py)
exposes `load_fr_topic_lcsh_mapping_release()` for `fr-topic-lcsh-adjudicated-2026-12`.
Use resource ID `fr-topic-lcsh-adjudicated`, module
`refspec.atlas.v3_registry_alignments_subject`, ring `subject`, kind and intended use
`mappingReference`, and disposition `mappingAssertionsOnly`.

The subject group can load the review explicitly with
`only_keys={"fr-topic-lcsh-adjudicated-2026-12"}`. The release stays outside the
default group. The [full producer](../../../tools/generate_atlas_v3_full.py)
rejects `twoMachineAdjudication` until it can emit Atlas 3.1 comparison contexts,
independent proof records, model lineages and bundled artifacts. Integration must
supply that proof set, register the release key in the default group, and add the descriptor
and index row. The offline review alone does not establish Atlas publication.
