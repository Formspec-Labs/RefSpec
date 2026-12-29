# FAO AGROVOC links for Explorer Ideas

AGROVOC connects grapes to raisins and goat milk to goat cheese. The FAO
data also connects the cacao tree to chocolate in two steps. **Explorer
still needs five steps from Cacao to Chocolate.** The Library of Congress
links the tree and the beans to the corresponding records only as close
matches. Using those as identities would change what the publishers said.

## Source and reproduction

The Food and Agriculture Organization of the United Nations (FAO) publishes
[AGROVOC](https://www.fao.org/agrovoc/) as linked open data. FAO licenses
[the English content](https://www.fao.org/agrovoc/maintenance) under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). RefSpec selected
statements, shortened identifiers, removed duplicate rows, sorted the data
and normalized whitespace in English text. FAO supplies the statements.
RefSpec decides which links appear between Ideas.

- The [publisher's data dump](https://agrovoc.fao.org/latestAgrovoc/agrovoc_lod.nt.zip)
  changes in place. The scheme's `dcterms:modified` is `2026-12-04T07:05:37Z`.
- The retained ZIP has SHA-256 `ea97e6408fdf9f747ebd5de6fe535779658e5eaa4d3ff34384a75f875d8e696a`.
  It contains `agrovoc_lod.nt` with 42,121 typed AGROVOC concepts.
- [Explorer's input pins](../../../deploy/explorer/data/inputs.json) identify
  the Atlas resources and statements used to check the matches.

From the repository root, run the following with those files available.

```sh
uv run python tools/extract_agrovoc_skos_evidence.py \
  output/registry-real-data-sources/agrovoc-lod-2026-12-04.nt.zip \
  output/parquet-view/tables/resources.parquet
```

The extractor checks both input digests before writing. Use `--out DIR` to
compare a fresh extraction with these files. [The Explorer reader](../../../deploy/explorer/data/agrovoc_links.py)
checks each table's SHA-256 before use and exports `AGROVOC_EVIDENCE_FILES`
for the site build.

## What the tables preserve

The extractor compares full identifiers before shortening them. Each `c_…`
or `xDef_…` follows `http://aims.fao.org/aos/agrovoc/`. Other addresses use
the list names in [lists.tsv](../../../deploy/explorer/data/lists.tsv).

| File | Data rows | Contents |
| --- | ---: | --- |
| `agrovoc-lcsh-exact.tsv` | 1,100 | FAO exact matches to held Library of Congress Subject Headings (LCSH) |
| `agrovoc-bridges.tsv` | 12,645 | FAO exact matches to 7,649 National Agricultural Library Thesaurus (NALT), 3,541 German Integrated Authority File (GND) and 1,455 EuroVoc subjects |
| `agrovoc-related.tsv` | 10,984 | Directed statements between 4,567 concepts with held records or exact matches, including 1,210 `skos:related` and 9,774 statements using 60 Agrontology predicates |
| `agrovoc-definitions.tsv` | 462 | 380 English definitions and 82 scope notes for 411 concepts with direct LCSH matches |

The four files total 647,743 bytes. The relation table preserves direction
and predicate, including two self-links. It collapses 516 repeated triples.
Explorer skips self-links and combines reciprocal statements into one pair.
Definitions can point to a separate node. For example, `c_1582` links to
five definitions. The English `rdf:value` belongs to `xDef_28171133`.
The site uses definitions only where an Idea lacks one. Scope notes remain
available for review.

### Which predicates count

The extractor follows the dump's `rdfs:subPropertyOf` declarations back
from `skos:related` through the FAO Agrontology namespace only. Twelve
properties link directly and 135 reach it in total. These statements
from the dump show why a direct-only check would miss crop links.

```nt
<http://aims.fao.org/aos/agrontology#produces> <http://www.w3.org/2000/01/rdf-schema#subPropertyOf> <http://aims.fao.org/aos/agrontology#causativeRelationship> .
<http://aims.fao.org/aos/agrontology#isUsedToMake> <http://www.w3.org/2000/01/rdf-schema#subPropertyOf> <http://aims.fao.org/aos/agrontology#causativeRelationship> .
<http://aims.fao.org/aos/agrontology#causativeRelationship> <http://www.w3.org/2000/01/rdf-schema#subPropertyOf> <http://www.w3.org/2004/02/skos/core#related> .
```

The same chain covers `isSourceOf`, `isDerivedFrom`, `isProducedBy` and
`isMadeFrom`. The dump supplies no such chain for `hasIngredient` or
`isIngredientOf`. A matching local name alone never qualifies a predicate.

## Why the cacao path stops

These are the relevant statements with the namespaces shortened. Reading
both the preferred label and the target of each match distinguishes the
tree, beans, finished food and product category.

```text
c_7713    skos:prefLabel    "Theobroma cacao"@en
c_7713    skos:exactMatch   gnd/4163032-4, nalt/27566
c_7713    produces          c_1711
c_7713    isSourceOf        c_331527
c_331527  skos:prefLabel    "cocoa products"@en
c_331527  skos:exactMatch   nalt/25531
c_331527  skos:narrower     c_1711
c_1711    skos:prefLabel    "cocoa beans"@en
c_1711    skos:exactMatch   nalt/20754, gnd/4307580-0
c_1711    isUsedToMake      c_1582
c_1582    skos:prefLabel    "chocolate"@en
c_1582    skos:exactMatch   lcsh/sh85024603, nalt/25530, gnd/4053168-5
```

Atlas holds `gnd/4163032-4`, but `lcsh/sh85018593` (Cacao) points to it
with `skos:closeMatch`. The Cacao beans heading `lcsh/sh86006278` likewise
uses `closeMatch` for both bean records and has no Idea. Atlas lacks
`nalt/27566` and `nalt/25531`. The separate Federal Register Idea
`fr-topic/019fc4eb-9000-7380-a299-48d21adb6127` (Cacao products) has
no exact path to `c_331527`. Cocoa (`lcsh/sh85027619`) matches EuroVoc
5078, which has no FAO exact match here. Chocolate has an exact match
in both directions. A shorter path would need additional evidence for
the tree and a usable intermediate Idea.

## How Explorer selects links

Explorer keeps its existing Ideas and parent links. Each end of an FAO
association needs a unique Idea through a direct exact match in either
direction or two publisher exact matches through one held EuroVoc, GND or
NALT record. [REF-104](../../../docs/decisions.md#ref-104--a-page-says-who-made-a-match-and-a-shared-word-is-not-one)
rules out borrowing links from shared words. Excluding the AGROVOC list
also excludes its links and definitions.

The following exact matches remain in the evidence. Their surrounding
definitions, scope notes or parent headings show why Explorer withholds
them. The exclusions apply to the specific concept and heading together.

| FAO concept | LCSH | Evidence from each side |
| --- | --- | --- |
| `c_14093` | `sh85117635` | FAO places satellites under equipment and uses them for remote sensing. The Library files this heading under Solar system and separates Artificial satellites (`sh85008203`). |
| `c_28588` | `sh85133722` | Chocolate uses tempering through `usesProcess`. The Library gives all three parents as heat treatment or annealing of metals and steel. |
| `c_29483` | `sh2002000839` | FAO names adenylate cyclase and describes cyclic AMP. The Library names guanylate cyclase and separately holds adenylate cyclase at `sh85000855`. |
| `c_35126` | `sh85136889` | FAO places transcription under genetic processes. The Library places it under writing and copying. |
| `c_3823` | `sh85064799` | FAO's scope note covers incorporation of material into soil. The Library places incorporation under corporation law. |
| `c_6111` | `sh85104929` | FAO describes population dynamics including births and deaths. The Library files population transfers under migration and minorities. |
| `c_7118` | `sh85123693` | FAO's scope note describes preserving products with smoke. The Library files smoking under tobacco use. |

After cycle repair, the Simple Knowledge Organization System (SKOS) S27
check removes associations between any ancestor and descendant. Explorer
also keeps a more specific existing association when both broader
categories would otherwise gain a shortcut. For example, Barley links to
Malt, so the new Grain to Alcoholic beverages pair stays in the evidence.

## Snapshot check

Rebuilding Ideas from a temporary copy of `origin/gh-pages` at
`ff25d91bd3f7be2b2d0b9462ee2c75b3ff17eeaa` kept all 21,148 Idea keys
in order and all 36,919 parent links. Of 1,154 candidate pairs after the
scope and identity checks, 401 were hierarchy pairs, 29 already existed
and 25 had more specific links. That left **699 new pairs** and 273 new
definitions. An independent join against the pinned `statements.parquet`
using only `skos:exactMatch` reproduced the set of new pairs. Two builds
with different Python hash seeds produced the same manifest and all 397
files in `ideas-cf6b4dcf` matched byte for byte.

| Measure | Published | Rebuilt |
| --- | ---: | ---: |
| Undirected associations | 1,093 | 1,628 |
| Associations between ancestors and descendants | 164 | 0 |
| Isolated Ideas | 1,349 | 1,336 |
| Directed cycles, one-way parents, subdivision roots | 0 each | 0 each |
| Compressed `graph.bin` bytes | 343,319 | 345,354 |

| Shortest route in the full Idea graph | Hops before | Hops after |
| --- | ---: | ---: |
| Cacao → Chocolate | 5 | 5 |
| Cocoa → Chocolate | 2 | 2 |
| Cacao products → Chocolate | 1 | 1 |
| Coffee → Tea | 2 | 2 |
| Coffee → Coffee beans | No bean Idea | No bean Idea |
| Grapes → Wine | 1 | 1 |
| Milk → Cheese | 1 | 1 |
| Wheat → Bread | 3 | 3 |
| Honey → Bees | 4 | 4 |
| Grapes → Raisins | 3 | 1 |
| Honey → Nectar | 3 | 1 |
| Coffee → Caffeine | 4 | 1 |
| Goat milk → Goat cheese | 3 | 1 |
| Camels → Camel milk | 7 | 1 |
| Cottonseed → Cottonseed oil | 2 | 1 |

The five steps still run through Malvaceae, Cotton, Plant fibers and
Plant products. Cocoa reaches Chocolate through Cacao products.
Milk and Cheese already have a parent link, so Explorer suppresses the
additional FAO association between them. The rebuilt graph's SHA-256 is
`e61c561a7b7d40df0af37b2ce0f8a51625520a7bc32632079639c9273424e993`.

The 88 Python tests passed with the original graph above and the
`a15dbb4ed` record shards for the older subdivision check. All 86 app
tests passed against the rebuilt snapshot.
