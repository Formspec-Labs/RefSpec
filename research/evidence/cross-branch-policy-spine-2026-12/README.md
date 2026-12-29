# Civic Hub Policy Spine, December 2026

**Release held.** Codex completed all 32 blind packets. Its control precision
was 76.19%, below the 95% floor. Google rejected the installed Gemini CLI's
Code Assist sign-in with `UNSUPPORTED_CLIENT`. Google also documents that
requests for `gemini-2.5-pro` now route to Gemini 3.8 Flash. The run contains
one judge's evidence and zero admitted mappings. [Google release notes](https://aistudio.google.com/docs/changelog#12-01-2026)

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
names. The requested 45 congressional rows count the 21 House, 20 Senate,
and four joint committees. The same source carries seven legislative support
organizations. The list includes Architect of the Capitol, Congressional Budget Office,
Congressional Research Service, Government Accountability Office,
Government Publishing Office, Library of Congress, and Medicare Payment
Advisory Commission. The three international organizations are the European
Union, Organization of American States, and United Nations. The remaining
122 names are candidates for review. [GAO's legislative branch audit](https://www.gao.gov/products/gao-07-516)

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
the planted probes. The runner supplies only the brief and one packet in a
fresh, read-only working directory. The macOS sandbox blocks access to the
worktree, the configured source roots, and other judge directories. The
packet and response digests in the Codex receipts identify all 484 rows and
4,206 verdicts. Primary and control rows use the same shape and shuffled
letters. Six packets repeat a source because controls
reuse source terms. A judge could notice repeated terms even though the
packet contains no control flags.

| Result | Precision | Recall | Congressional control mappings |
| --- | ---: | ---: | ---: |
| Codex, 32 of 32 packets | 76.19% | 100% | 0 |
| Gemini, 0 of 32 packets | Unmeasured | Unmeasured | Unmeasured |
| Two-family fold | Unmeasured | Unmeasured | Unmeasured |

The ablation probes require recovery of a specified narrower alternative
after the top-ranked candidate is removed. Codex recovered all 16. The
protocol requires `unrelated` on random negatives. Codex used `related`
on five of those probes. Those responses count against control precision
even though `related` cannot license a mapping. Some sampled pairs have
plausible associations, such as the Export-Import Bank and the Commerce
Department. The recorded score preserves the original rubric and control
draw. [Control report](controls-v2.json)

The fold withheld all 3,532 primary pairs for missing independent review.
It recorded zero exact, close, broad, narrow, or adjudicated-related
agreements. [Withheld pairs](disagreements-v2.tsv) · [Admission table](admitted-v2.tsv)

## Reproduce and verify

Run from the RefSpec worktree root. The defaults use this checkout's
`output/registry-real-data-sources`. Set `CIVIC_SPINE_SOURCE_ROOT` when
the Federal Register and LCSH captures live elsewhere. Set
`CIVIC_SPINE_ROSTER_ROOT` to a RefSpec checkout with the pinned OPM workbook
and roster inputs when this worktree lacks them. The generator checks the
source pins before building packets.

```sh
module=research.evidence.cross-branch-policy-spine-2026-12
uv run --frozen python -m "$module.build_packets"
uv run --frozen python -m "$module.verify_spine" --allow-blocked
```

The verifier reopens the endpoint sources, checks candidate counts, and
recomputes the fold and control report from the retained answers. The strict
verifier and the fold both exit with an error for this run. The
`--allow-blocked` flag checks the held evidence without granting admission.
The real graph has zero admitted edges. Negative tests exercise cycles,
conflicts across transitive exact-match components, and forbidden endpoints.

## Atlas handoff

`load_civic_policy_spine_mapping_records` requires an external SHA-256 pin
for a passed bundle and checks the bundle's admitted-table pin. Its output
uses `mappingAssertionsOnly`, `mappingReference`, and the typed
`RegistryMapping` records. It refuses this bundle.

Atlas 3.1's current producer explicitly refuses the
`twoMachineAdjudication` warrant. A producer needs to emit the relation
comparison, resolver proofs, model lineage, and sealed request and response
artifacts. The existing producer also requires mappings within one semantic
ring. LDA is in the value ring and the topic endpoints are in the subject
ring. Organization-to-organization SKOS claims need a binding decision
because the current entity-ring mapping predicate set is different. Those
producer and binding requirements apply even after a successful review
run. [Protocol v2 design](../../../plans/relation-adjudicating-gate-v2-design.md)
