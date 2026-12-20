# County succession candidate for ss-3z3v

This view maps historical Census county codes to one or more successors.
It carries dates, sources and Connecticut town assignments. It makes no
claim about government bodies, grants, residents or parcel boundaries.

Run from the RefSpec root with a fresh output path.

```sh
uv run python tools/build_county_succession_view.py --check
uv run python tools/build_county_succession_view.py --output county-succession-v1.json
python3 tools/independent_county_succession.py county-succession-v1.json \
  --sha256 sha256:70b903178cdce1bb2bd82bfab8891dad524200899ffc86095f7e660613784b34
```

Consumers pin the 24,757-byte file using that digest with
`refspec.atlas.county_succession.read_county_view`. Pass a date and an
offset-aware observation time to `county_successors`. The walk preserves
each historical code and returns a row for each terminal replacement.
An empty result establishes no replacement. Look up active codes in a
separate vintage-specific roster.

The effective date follows the notice except for Connecticut's statistical
reference year, which uses January 1. The observation time records acquisition,
so this evidence cannot answer what earlier releases had already reported.
The view covers code retirements and substantial changes in the retained
Census change notices for 2000 onward. Spelling corrections, local annexations
outside the notices and later vintages require separate evidence.

## Raw visual review on 2026-12-20

Each `.gz` beside this note expands to the original publisher bytes.
[The source manifest](sources.json) records their file names, URLs, timestamps,
SHA-256 digests and lengths before and after compression. The images below
show line-numbered excerpts of those originals. They retain publisher markup
and wrap wide records. Line numbers count physical lines from one.

* [Census changes](changes.png) covers `county-changes.2000.html` lines
  2267–70, 2274–81 and 2304–07 and `county-changes.2010.html` lines
  2263–64, 2268–79 and 2281–93. The May 19, 2008 entry groups the parts
  of former 02201 together. The more specific Wrangell creation entry
  dates Meyers Chuck to June 1, so that successor appears on June 1.
  York and Newport News exchanged territory and retained both codes.
  The Alaska transfers in 2013 also preserve the codes. The view keeps
  these adjustments outside the successor walk. The population estimates
  describe affected parts and supply no allocation weights.
* [Connecticut notices and crosswalk](ct.png) covers `county-changes.html`
  lines 2136 and 2259–61, `2022-12063.htm` lines 31–43 and 141–43,
  and `ct_cou_to_cousub_crosswalk.txt` lines 1–7, 10–14, 164–65,
  178–79 and 182–90. The notice dates the statistical reference change
  to 2022 and states that the former counties ceased governmental functions
  in 1960. The crosswalk retains the town code and changes the county
  prefix. Fairfield County reaches several regions. Records such as
  line 12 explicitly say “County subdivisions not defined” and use
  zero identifiers with class Z9. The view records their line numbers
  separately. Only actual towns substantiate county-to-region links.
  Never infer that a region and a former county are the same entity.

Visual sampling is bounded to these excerpts. Two separate readers checked
all town rows and the dated replacement pairs. They do not validate every
geographic fact, local legal succession or publication status.
