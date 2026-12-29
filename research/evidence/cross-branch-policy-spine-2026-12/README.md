# Civic Hub Policy Spine, December 2026

**The revised civic spine admits 1,166 mappings.** The fold quarantined
all four links in the “Animals” S46 contradiction and verified the
remaining graph with no S46 conflicts, hierarchy cycles, or S27 conflicts.
The `mapping_admission_v2_related_not_eligible` controls passed with 15/15
recall after the documented Law control exclusion. The unmasked result
remains 15/16 (93.75%). [Admitted mappings](admitted-v2.tsv) ·
[Withheld pairs](disagreements-v2.tsv) · [Control report](controls-v2.json)

## Source scope

| Source | Verified scope | Treatment |
| --- | ---: | --- |
| Congressional Research Service (CRS) Policy Areas | 32 | Federal Register and Library of Congress shortlists |
| Government Accountability Office (GAO) Topics | 31 | Federal Register and Library of Congress shortlists |
| Lobbying Disclosure Act (LDA) General Issue Codes | 79 | Federal Register and Library of Congress shortlists |
| CRS geographic entities | 301 | Deferred |
| CRS congressional entities | 52 | Deferred |
| CRS international organizations | 3 | Deferred |
| Remaining CRS organizations | 122 | Agency shortlist |
| Federal Register Topics | 1,044 | Publisher thesaurus collection |
| Agency Registry View 1.9 endpoints | 224 | Distinct roster IDs named in approved bridges, aliases, or change events |

The CRS entity release has 478 observations, including 177 organization
names. The 52 congressional entities include 21 House, 20 Senate, and four
joint committees, plus seven legislative support organizations. The three
international organizations are the European Union, Organization of American
States, and United Nations. The original estimate of 124 candidate
organizations, 45 congressional entities, and eight international
organizations is retained in the key alongside the observed counts.
[Exact deferred rows](deferred-entities.tsv) · [GAO legislative branch audit](https://www.gao.gov/products/gao-07-516)

The 32 policy areas use the Atlas producer's `loc-cgpa` namespace and
include their published CRS definitions. The GAO capture includes the
Science and Technology taxonomy page. Among 1,187 distinct candidate Library
of Congress Subject Headings (LCSH), 109 carry scope notes. In the pinned
MADS/RDF capture, line 59 identifies Multimedia (Art) as a MARC 150 authority
in `collection_LCSHAuthorizedHeadings` and gives a scope note distinguishing
it from Mixed media (Art). The verifier checks the authorized MARC 150 and 151
records and scope notes against the capture. [REF-060](../../../docs/decisions.md#ref-060-gaos-browse-page-is-a-list-not-the-vocabulary-boundary)

## Controls and review evidence

The blind packets contain 406 primary rows and 78 planted controls. Judge A
ran `openai/gpt-6.2-sol` in separate read-only packet directories. Judge B's
operator reported that the six revised `google/gemini-4-neon-high` sessions saw
only their assigned hub packets and the brief. The importer verified the
22 staged hub packets and the brief against the sealed bytes, checked all
six export hashes, and sealed one receipt per packet. The ten existing
agency receipts for each judge and all ten agency packets were preserved
byte for byte. Gemini receipt timestamps come from the export files.

| Gemini hub batch | Packets | Conversation | Raw export SHA-256 |
| --- | --- | --- | --- |
| A | Federal Register 01–04 | `5d738422-b9b8-4c6e-8778-b3c73e5a6eee` | `00bde97a7619e6306dff180f3867078e8668955e7a6b43c21c63e40b6cd77138` |
| B | Federal Register 05–08 | `0a64eb2b-5161-4ac8-881f-1f32b23b259d` | `e8b0032a4db70b437b12c6fa5a74e82b7005eff005acf8cd12970c11a2af4e28` |
| C | Federal Register 09–11 | `5fef7e50-02c2-402c-a8cc-eca9157765fa` | `4d2045ebf4dbedee6251bba73fe7633f747d16312af9fde7be4370997433da50` |
| D | LCSH 01–04 | `e6c5fb49-79ad-417a-8109-c24859dbe355` | `160e518ff2598325b665eb0cc90794dca018972232a93dcdde4976073b1444d3` |
| E | LCSH 05–08 | `5693f7e6-5b79-4825-9625-c3a70d7f67d7` | `666e4ee7d325f943adce7c3bf3589210fefebc74312cf3d3d13344b895031439` |
| F | LCSH 09–11 | `daad730f-ade5-4c33-8821-af0d23978f70` | `a2ae580de47bd4ad0c2c74aa7d41b715e25508d8a1455bbc0b961ab148430253` |


The audit found five ablation controls whose removed targets appeared in
sibling packets in the original Gemini sessions. One target appeared in two
siblings, for six exposures overall. The operator supplied new single-packet
exports for all five affected controls.

| Replaced Gemini packet | Single-packet conversation |
| --- | --- |
| `fr-topic-03.json` | `66025033-572c-491d-b7a9-2fd2327e3049` |
| `fr-topic-05.json` | `3a2fadc7-8d2f-4ed2-9142-600c712e0651` |
| `fr-topic-06.json` | `b07ce660-71a8-40cf-97bf-6c5bb4ac9e3a` |
| `fr-topic-07.json` | `9c2e1efa-a64c-4272-806d-4ebe506e4329` |
| `lcsh-08.json` | `53e476ff-5289-40d4-ae5a-afab333d1a0f` |

The importer verified the five raw export digests and replaced their receipts
in place. All 17 other hub receipts and 10 agency receipts are byte-identical.
The verifier checks each control against its own packet and all inputs visible
to its judge session. It includes the original sibling inputs for retained
Gemini batch receipts, even when a sibling's receipt has been replaced. The
final audit found zero exposures across both judges.

Both judges called CRS Law and Federal Register Military law `related`
in `fr-topic-06.json:r11:c`. The original positive label expected a strict
narrower relation. The pinned CRS definition states:

> Primary focus of measure is matters affecting civil actions and administrative remedies, courts and judicial administration, general constitutional issues, dispute resolution, including mediation and arbitration. Measures concerning specific constitutional amendments may fall under the policy area relevant to the subject matter of the amendment (e.g., Education). Measures concerning criminal procedure and law enforcement may fall under Crime and Law Enforcement policy area.

Military law includes military criminal justice and discipline, which fall
outside the civil and general legal scope CRS describes. After the reviews,
the fold excluded this one pair from the positive-control denominator. The
key, packet, and both verdicts remain intact. The verifier checks the
exclusion against the pinned definition. Each judge and the fold scored
100% mapping precision and specificity, with 0/62 negative mappings, zero
negative abstentions, and 0/10 congressional admissions. The original strict
random-unrelated diagnostic was 23/26 for Codex, 24/26 for Gemini, and 22/26
for both judges together. [Control report](controls-v2.json)

## Admitted mappings and graph quarantine

| Target track | Exact | Close | Broad | Narrow | Admitted | Withheld |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Federal Register Topics | 35 | 7 | 11 | 315 | 368 | 768 |
| LCSH | 20 | 12 | 5 | 685 | 722 | 698 |
| Agency Registry | 76 | 0 | 0 | 0 | 76 | 900 |
| Total | 131 | 19 | 16 | 1,000 | 1,166 | 2,366 |

Both revised judges returned `related` for CRS Commerce and LCSH Commerce
at `lcsh-04.json:r05:g`. The new packet gives the CRS definition covering
business and industry policy and the Library of Congress scope note covering
domestic and foreign trade. The former run emitted an exact match for this
pair. The revised pair is `relatedMatch`, marked `rkaf:notEligible`.

In the provisional graph, exact matches `fr-topic-01-r10-h`,
`fr-topic-05-r07-c`, and `lcsh-11-r05-i` connect CRS Animals to LCSH Animals
through the Federal Register and LDA terms. The CRS-to-LCSH broad match
`lcsh-02-r07-d` conflicts with that exact-match component under S46.
The `relatedMatch` verdicts for Animals--Wintering and Germfree animals
(`lcsh-02-r07-f` and `lcsh-02-r07-j`) also conflict under S27. The LDA Animals
term is in the same exact-match component and has narrower mappings to those
headings (`lcsh-11-r05-j` and `lcsh-11-r05-e`).
[W3C SKOS integrity conditions](https://www.w3.org/TR/skos-reference/#semantic-relations)

The fixed quarantine withholds all four links in the S46 contradiction
under `skos_s46_component_conflict_withheld`. Their original relations and
both judges' validations remain in the bundle with `rkaf:notEligible`.
Removing that full set breaks the conflicting exact-match component and
resolves the two S27 overlaps. The strict verifier still checks every
remaining admitted mapping and association. The release pins authenticate
the bundle and the 1,166 admissions. The Atlas loader refuses any attempt
to promote a quarantined candidate.

## Reproduce and verify

Run from the RefSpec worktree root with the project environment active.
The defaults use this checkout's
`output/registry-real-data-sources`. Set `CIVIC_SPINE_SOURCE_ROOT` for an
external Federal Register and LCSH capture directory and
`CIVIC_SPINE_ROSTER_ROOT` for a checkout with the pinned agency roster inputs.

```sh
python3 research/evidence/cross-branch-policy-spine-2026-12/verify_spine.py
```

The default verifier authenticates the pinned bundle and both pinned tables,
rebuilds the packet key, and recomputes the control and graph decisions from
both families' receipts. It exits 0 for the revised, quarantined graph.

Atlas 3.1's current producer also requires separate work to emit
`twoMachineAdjudication` proof records. Its same-ring requirements affect
mappings from LDA value-ring records to subject-ring terms, and its entity
predicate set needs a decision before taking organization SKOS claims.
[Protocol v2](../../../plans/relation-adjudicating-gate-v2-design.md)
