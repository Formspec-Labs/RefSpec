# Four approved Federal Register succession events

This candidate adds the owner-approved events for Federal Register agency IDs
31, 198, 452, and 568. The decisions are dated November 30, 2026. The candidate
also carries the existing FR200 decision so the registry can resolve the FR198
lineage through FR200 to FR625.

## Reproduce the candidate and review sheet

Run these commands from the root of this checkout. Set `roster_root` to a
RefSpec checkout with the five pinned agency roster snapshots. The producer
verifies each source in [the evidence manifest](evidence/manifest.json) before
admitting the report through the existing registry loader.

```sh
roster_root="$PWD"
output="$(mktemp -d)"
export PYTHONPATH="$PWD/src:$PWD"
python plans/agency-succession-four/admit.py \
  "$roster_root" "$output/agency-registry-succession-batch-candidates.json"
cp plans/agency-succession-four/decisions.json "$output/agency-registry-succession-batch-decisions.json"
python - "$output" <<'PY'
import json
from pathlib import Path
import sys

from refspec.atlas.v3_registry_alignments_entity import load_decisions
from tools import assemble_agency_registry_succession_batch as succession

output = Path(sys.argv[1])
report = json.loads((output / succession.REPORT_JSON.name).read_bytes())
decisions = load_decisions(output / succession.DECISIONS_JSON.name, report)
sheet = succession.render_adjudication_sheet(report, decisions)
(output / succession.ADJUDICATION_MARKDOWN.name).write_text(sheet, encoding="utf-8")
PY
```

The loader admits 14 registry events. The candidate JSON has SHA-256
`8cc64fa8043cb1316d32cc4dc0b60035387ec372bd19128dbe1364c892d9ed23`. The review
sheet lists both FR568 recipients under one decision. The original sealed batch
remains available through the ordinary registry producer.
