# Civic Hub Policy Spine, December 2026

**Protocol v2 gate passed.** Codex and Gemini covered all 32 packets.
The fold admitted 1,285 search-only mappings and withheld 2,247 pairs.
The strict verifier confirmed the source endpoints, control scores, and
SKOS integrity. [Admission table](admitted-v2.tsv) · [Withheld pairs](disagreements-v2.tsv)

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
| Agency Registry View 1.9 endpoints | 224 | Distinct roster identifiers named in approved bridges, aliases, or change events |

The CRS entity release has 478 observations, including 177 organization
names. The original estimate allocated 124 organization candidates, 45
congressional entities, and eight international organizations. The 45 count
covers the 21 House, 20 Senate, and four joint committees. The same source carries seven legislative support
organizations. The list includes Architect of the Capitol, Congressional Budget Office,
Congressional Research Service, Government Accountability Office,
Government Publishing Office, Library of Congress, and Medicare Payment
Advisory Commission. The three international organizations are the European
Union, Organization of American States, and United Nations. The remaining
122 names are candidates for review. The fold uses the verified partition.
The original estimate stays in the byte-identical packet key.
[GAO's legislative branch audit](https://www.gao.gov/products/gao-07-516)

The captured CRS organizations page places `European Union` between
`Equal Employment Opportunity Commission (EEOC)` and `Executive Office of the
President`. It places `U.S. International Development Finance Corporation`
and `U.S. International Trade Commission` near `U.S. Postal Service`,
`U.S. Sentencing Commission`, and `United Nations`. Those distinct entries
show why a label containing “International” cannot support deferring a U.S.
agency. [Exact deferred rows](deferred-entities.tsv)

The GAO list includes the captured Science and Technology taxonomy page.
[REF-060](../../../docs/decisions.md#ref-060-gaos-browse-page-is-a-list-not-the-vocabulary-boundary)

The Library of Congress Subject Headings (LCSH) loader and verifier reopen
the pinned August 6, 2026 MADS/RDF capture. Line 1 identifies ActionScript as
an authority and MARC 150 heading in `collection_LCSHAuthorizedHeadings`.
Line 3 has the same collection membership for the MARC 151 geographic
heading Trail Creek Watershed (Jackson County, Or.). Line 1,867 identifies
“Effect of logging on” as MARC 180 and lists
`collection_Subdivisions` and `collection_TopicSubdivisions`. It has no
authorized-heading membership. The shortlists accept authorized MARC 150
and 151 records and exclude standalone subdivisions and untraced references.

## Review and controls

The offline generator scores token overlap using BM25, publisher labels,
and a small synonym list. It uses eight candidates for each Federal Register
and agency row and ten for each LCSH row. It keeps agency predecessors and
successors as separate source records. All 142 hubs appear on both topic
tracks, and all 122 remaining CRS organization names appear on the agency
track. Candidate pools reflect lexical retrieval and can miss valid targets.

The 406 primary rows contain 3,532 candidate pairs. Another 78 rows contain
planted probes. Judge A ran `openai/gpt-6.2-sol` in one sandboxed, read-only
directory per packet. The operator supplied Judge B's
`google/gemini-4-neon-high` responses from eight isolated, read-only sessions,
each given its four blind packets and the brief. The operator attested that
those sessions had zero access to the key or Codex answers. The import
checked every staged packet and the brief byte for byte against the original
seal, pinned all eight raw exports, and validated every verdict. Each Gemini
receipt identifies its batch conversation and packet. Its timestamp comes
from the local raw export's modification time.

Each judge returned 4,206 verdicts across 484 rows. Six packets repeat a
source because controls reuse source terms. A judge could notice repeated
terms even though the packet contains no control flags.

| Result | Precision | Specificity | Recall | Congressional admissions |
| --- | ---: | ---: | ---: | ---: |
| Codex | 100% | 100% | 100% | 0/10 |
| Gemini | 100% | 100% | 100% | 0/10 |
| Two-family fold | 100% | 100% | 100% | 0/10 |

All three results recovered 16/16 positive controls and admitted 0/62
negative controls. The strict `unrelated` diagnostic covers the 26 random
negative probes. Codex gave that verdict on 21, Gemini on 24, and both
judges gave it on 21. The fold recorded two unanimous `related` results on
those probes as ineligible. The original Codex-only report counted five
`related` verdicts as false positives. The revised gate measures mapping
admission and preserves the stricter rubric as a separate diagnostic.
[Control report](controls-v2.json)

| Target track | Exact | Close | Broad | Narrow | Admitted | Withheld |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Federal Register Topics | 36 | 8 | 11 | 328 | 383 | 753 |
| LCSH | 33 | 11 | 2 | 780 | 826 | 594 |
| Agency Registry | 76 | 0 | 0 | 0 | 76 | 900 |
| Total | 145 | 19 | 13 | 1,108 | 1,285 | 2,247 |

The withheld pairs include 427 unanimous `related` results. The 826 LCSH
mappings resolve to 725 distinct authorized headings. The two topic tracks
cover 137 of the 142 reviewed hubs, and the 76 agency links cover 46 of the
122 reviewed CRS organization names. The verifier found
zero deferred entities among admitted endpoints, zero S46 conflicts, and
zero S27 cycles.

## Reproduce and verify

Run from the RefSpec worktree root. The defaults use this checkout's
`output/registry-real-data-sources`. Set `CIVIC_SPINE_SOURCE_ROOT` when
the Federal Register and LCSH captures live elsewhere. Set
`CIVIC_SPINE_ROSTER_ROOT` to a RefSpec checkout with the pinned OPM workbook
and roster inputs when this worktree lacks them. The generator checks the
source pins before building packets.

```sh
module=research.evidence.cross-branch-policy-spine-2026-12
uv run --frozen python -m "$module.verify_spine"
```

Run `build_packets` to regenerate the original packet bytes. To reseal
the supplied Gemini exports, give `run_adjudication --judge gemini-neon-high`
the raw exports through `--batch-dir` and the judge's staged input directory
through `--blind-dir`. The verifier reopens the endpoint sources, checks
candidate counts, and recomputes the fold and control report from both
judges' retained answers.

## Atlas handoff

`load_civic_policy_spine_mapping_records` checks the pinned bundle,
admitted table, and deferred entity list. It returns 1,285 typed
`RegistryMapping` records with `mappingAssertionsOnly` and
`mappingReference` metadata, and checks the relation agreement and SKOS
integrity before returning them.

Atlas 3.1's current producer explicitly refuses the
`twoMachineAdjudication` warrant. A producer needs to emit the relation
comparison, resolver proofs, model lineage, and sealed request and response
artifacts. The existing producer also requires mappings within one semantic
ring. LDA is in the value ring and the topic endpoints are in the subject
ring. Organization-to-organization SKOS claims need a binding decision
because the current entity-ring mapping predicate set is different. Those
producer and binding requirements apply even after a successful review
run. [Protocol v2 design](../../../plans/relation-adjudicating-gate-v2-design.md)
