# RefSpec explorer

A public site for looking up everything RefSpec holds. It has no server: the
data is a folder of small gzip files that the page reads as it needs them.

| Part | What it does |
| --- | --- |
| `data/` | Python. Reads the Atlas and RefSpec's other holdings, then writes the data files. |
| `app/` | TypeScript, Preact and Vite. The site. |
| `text-cases.json` | Search text examples that both sides must agree on. |

## Build

`data/build.py` takes the inputs that `data/inputs.json` pins by SHA-256 and
stops when a file does not match. They are not in the repository.

| Option | Input |
| --- | --- |
| `--atlas` | A folder with the full Atlas Parquet tables |
| `--newer` | A folder with a later, smaller Atlas view, for records the full one lacks |
| `--release` | The published RefSpec bundle |
| `--counties` | The county succession view |

```sh
# From the repository root. About four minutes and 6 GB of memory.
uv run --with orjson python deploy/explorer/data/build.py \
  --atlas ATLAS --newer NEWER --release RELEASE --counties COUNTIES.json --out SITE_DATA

cd deploy/explorer/app
npm ci
EXPLORER_DATA=SITE_DATA npm run dev     # try it
EXPLORER_DATA=SITE_DATA npm run build   # dist/ holds the whole site
```

`data/ideas.py SITE_DATA` runs last. It needs only the built data, so it can also
add ideas to a folder that is already built, in about half a minute.

`data/ties.py SITE_DATA` runs after it in the same way. It writes the one file that the
connection page and the map need, in about 20 seconds.

`--without LIST` leaves a list out, for example one whose license does not fit
the site. ICPSR and UMTHES are CC BY-NC.

## Publish the data to R2

From the repository root, point `--data-dir` at the finished build. It must
contain one `manifest-<N>.json` and the version directory that manifest names.
The dry run checks paths, headers, gzip files and the readback plan offline.

```sh
uv run --frozen python deploy/explorer/publish_r2.py --data-dir SITE_DATA --dry-run
```

Check the destination and version. Set `R2_ENDPOINT`, `R2_ACCESS_KEY_ID` and
`R2_SECRET_ACCESS_KEY` in the publisher's environment. Run one publisher at
a time against the same manifest.

```sh
uv run --frozen python deploy/explorer/publish_r2.py --data-dir SITE_DATA --publish
```

The defaults are `--bucket spicy-regs`, `--prefix refspec-explorer`,
`--public-base https://data.spicygov.ai/refspec-explorer/` and `--workers 8`.
When changing the destination, set the matching public URL too.

1. The publisher creates versioned files with a one-year immutable cache lifetime.
   On HTTP 412 it reads back the existing file and continues only if its SHA-256 matches.
2. It verifies `lists.bin`, the referenced ties, graph and paths files, and up to
   eight other files by SHA-256. Only then does it replace the manifest with
   `Cache-Control: no-cache`.
3. It fetches the public manifest and `lists.bin` over HTTPS and checks their
   bytes and cross-origin access from `https://ref.formspec.org`. Serve `.bin`
   as `application/octet-stream` without `Content-Encoding`. The app decompresses
   each file itself, so browser decompression would make the second pass fail.

If the public check fails, the manifest has already changed. Hold the app
deploy, inspect the two public responses and correct the problem. To restore
the previous version, rerun the publisher with its saved build.

## Deploy the static app to GitHub Pages

Before deploying, confirm that `app/src/data.ts` uses `DATA_BASE` from
`src/config.ts` for both the manifest and shards, and that its manifest number
matches the published format. A reader fixed to `/data/` cannot use an app-only build.

```sh
cd deploy/explorer/app
npm ci
node --test build.test.ts
VITE_DATA_BASE=https://data.spicygov.ai/refspec-explorer/ npm run build
test ! -e dist/data
```

Keep `dist/` under **1.5 MB** (1,500,000 bytes). The build test checks this
limit and verifies that Vite omits the data directory. Publish the contents
of `dist/` with `.nojekyll` and the `CNAME` for `ref.formspec.org` as **one
orphan commit** on `gh-pages` for each release. Give that commit no parent
so the branch cannot accumulate old bundles. Keep all versioned data in R2.

With `VITE_DATA_BASE` unset, local development serves `EXPLORER_DATA` at
`/data/` and a build copies that folder into `dist/data/` when it contains
a `manifest-*.json` file.

## The same data as tables

`data/tables.py` turns the laws, Code sections, CFR parts, executive orders, control numbers and the links between them into plain tables, with the
readers that build the site. [The DDK catalog](../ddk/README.md) publishes them, so a change to a reader changes the
next release too. The tables need only this checkout. REF-100 and REF-102 in `docs/decisions.md` have the reasons.

## Keep the regulations current

`data/cfr/` holds every CFR part, its place, its notes on the law it rests on, and the subjects of
the parts that the Federal Register's index lacks. `data/cfr.py` keeps it in step with the eCFR.
Run it where www.ecfr.gov and www.federalregister.gov can be reached.

```sh
cd deploy/explorer/data
python cfr.py check       # a minute: which parts are new, gone, renamed or moved
python cfr.py fetch RAW   # about 900 MB
python cfr.py write RAW   # then read `git diff`, build and publish
```

- A new part takes its subjects from the newest final rule that lists them for that part. A few rules list none, and the page then shows none.
- A number the eCFR prints as "XXX" or "[Reserved]", or a range of parts, is not a part in force. Some "XXX" parts have published rules that do not apply yet, so `check` reports them when they start.
- A part that has left keeps its page, because older rules cite it. The page says so, no agency writes it, and the connection finder ignores it.
- `check` does not see a changed authority note. `write` does.

## Keep orders, forms and new laws current

These live in RefSpec itself, so the site, the release and other readers get the same rows. Each command stops when a
source says something it cannot explain. `make check-generated` fails when a resource no longer matches its evidence.

| What | Steps, from the repository root |
| --- | --- |
| Executive orders | `python tools/build_executive_orders.py fetch`, then `git diff`. Needs www.federalregister.gov. |
| Agency codes of forms | Save OIRA's list over the copy in `research/evidence/omb-agency-codes-2026-12-27`, add a match for any new code there, then `python tools/build_omb_agencies.py`. |
| Laws that GovInfo lacks so far | `scripts/recent.py` in `research/evidence/public-laws-2026-12-27` |

After `fetch`, update the pins of both files in `tools/build_registry_source_manifest.py` and `AS_OF` in the reader.

## Test

```sh
cd deploy/explorer/app && EXPLORER_DATA=SITE_DATA npm test
uv run --with orjson --with pytest pytest --noconftest deploy/explorer/data
```

## Data files

`manifest-<N>.json` names a version folder and describes every list. The number
identifies the data format, so older readers keep their own manifest. Records are
numbered with the best first, so a search result is a list of numbers that is
already in order.

| Files | Hold |
| --- | --- |
| `t/` | One line for each record, 256 to a file |
| `d/` | Whole records with their links |
| `k/` | Hashes of record addresses, exact names and codes, each with its record number |
| `w/` | Words, each with the numbers of the records that use it |
| `b/` | Pages of each list in order |
| `ideas-*/` | Ideas, name indexes, saved Path puzzles and the compact subject graph in `graph.bin` |
| `ties-*.bin` | Every CFR part in force with its agencies, laws and subjects, in one file |
| `ids.bin`, `lists.bin` | ID formats, and the list each record is in |

The Path page loads `graph.bin` when someone picks subjects or asks for a hint.
The graph uses the same subject numbers as the Idea files. The builder checks that
it can restore every link and bridge name and stops if the gzip file exceeds
420,000 bytes. Older snapshots still offer the saved puzzles.

## How two records connect

`app/src/connect.ts` answers "How are these two connected?" It looks for a direct link, then a chain of agency
changes, then a regulation that both lead to, then anything else that both name. It does not look for the
shortest chain, because length alone says little. These are shares of random pairs, measured on 2026-12-26:

| Pair | Joined within 4 links | One regulation leads to both |
| --- | --- | --- |
| Agency and law | 13% | 1% |
| Agency and subject | 64% | 4% |
| Law and subject | 15% | 2% |
| Two subjects | 92% | 7% |

When the lists show only a possible connection or none at all, the page can also
ask the live DDK catalog for paths of up to four hops. It sends the two catalog
record keys only when both have a known mapping. The page shows these paths
separately because catalog links alone do not establish legal authority.

- A law leads to the regulations that cite it, and to those that cite a U.S. Code section it wrote or changed. A law printed only as a note under a section does not count.
- An agency leads to the regulations of the offices inside it.
- `read_laws` and `read_authorities` decide what a law is called and which regulations rest on it. REF-095 in `docs/decisions.md` has the rules. "Et seq." and ranges are never read as more than they say.
- `read_enacted` lists every public law since 1957. To add the newest laws, follow `research/evidence/public-laws-2026-12-27/README.md`, and fetch `standing.tsv`'s source again too. REF-098 says why a law can have no link to the Code.
- `read_moves` follows a law through a title that Congress rewrote. REF-096 and REF-097 have the rules. To cover another rewrite, add its table to `research/evidence` and its years to `REWRITES`. After Congress renumbers sections, rebuild `standing.tsv` there first, or a law can lead to a number that now belongs to another section.
- `read_references` links a Code section to the sections its text cites, and `read_authorities` links a regulation to the others in its note. Neither counts as resting on the same law, so the finder uses such a link only between the two records themselves. REF-099 has the rules.
- `data/pages.py` finds the law on a page of the Statutes at Large, for notes that cite a law only by its page. It gives no law when its two sources disagree or put two laws on the page.
- `data/ties.py` marks what is too common to count between two records, such as the Freedom of Information Act. Without that, 26% of random pairs of regulations share something. With it, 2.5% do.

## Rules for pages

- Lead with the answer to the question, then what it connects to, then where it came from.
- Every link says who states it. On a record page, a match between lists that only a rule supports stays closed until someone opens it.
- An idea gathers the records that name one thing, including matches that RefSpec made because two lists use the same words. The page says how each record was matched. A record matched only by its words gives the idea no definition and no links.
- Federal Register topics join by reviewed matches only. See the evidence for [Library of Congress headings](../../research/evidence/fr-topic-lcsh-review-2026-12-26/README.md) and [agencies and places](../../research/evidence/fr-topic-entity-links-2026-12-28/README.md). If the build says a record was renamed, review that match again.
- The links under "Ask in their words" lead to other sites' search pages. Open each one after a change, because those sites move them.
- A regulation's writer is the agency the eCFR names. `research/evidence/ecfr-agency-parts-2026-12-26/` holds that list and the review that matched its agencies to the Federal Register's.
- The Library of Congress publishes some broader and narrower matches the wrong way round, so the site never says which side is broader.
- The look is about 70% DDK and 30% SpicyGov, with RefSpec's own logo and its ink and marigold colors. `app/src/style.css` holds all of it.
