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

`--without LIST` leaves a list out, for example one whose license does not fit
the site. ICPSR and UMTHES are CC BY-NC.

## Test

```sh
cd deploy/explorer/app && EXPLORER_DATA=SITE_DATA npm test
uv run --with orjson --with pytest pytest --noconftest deploy/explorer/data
```

## Data files

`manifest.json` names a version folder and describes every list. Records are
numbered with the best first, so a search result is a list of numbers that is
already in order.

| Files | Hold |
| --- | --- |
| `t/` | One line for each record, 256 to a file |
| `d/` | Whole records with their links |
| `k/` | Hashes of record addresses, exact names and codes, each with its record number |
| `w/` | Words, each with the numbers of the records that use it |
| `b/` | Pages of each list in order |
| `ideas-*/` | Ideas, the hashes of their names in every language, and the Path puzzles |
| `ids.bin`, `lists.bin` | ID formats, and the list each record is in |

## Rules for pages

- Lead with the answer to the question, then what it connects to, then where it came from.
- Every link says who states it. On a record page, a match between lists that only a rule supports stays closed until someone opens it.
- An idea gathers the records that name one thing, including matches that RefSpec made because two lists use the same words. The page says how each record was matched.
- Federal Register topics join by reviewed matches only, from `research/evidence/fr-topic-lcsh-review-2026-12-26`. If the build says a record was renamed, review that match again.
- The links under "Ask in their words" lead to other sites' search pages. Open each one after a change, because those sites move them.
- A regulation's writer is the agency the eCFR names. `research/evidence/ecfr-agency-parts-2026-12-26/` holds that list and the review that matched its agencies to the Federal Register's.
- The Library of Congress publishes some broader and narrower matches the wrong way round, so the site never says which side is broader.
- The look is about 70% DDK and 30% SpicyGov, with RefSpec's own logo and its ink and marigold colors. `app/src/style.css` holds all of it.
