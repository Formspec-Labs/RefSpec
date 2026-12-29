"""What the house says of each rule stands on words of that rule, as the eCFR printed them on 2026-12-21."""

import csv
import json
import lzma
import re

from read import ACT_NAMES, ROOT

HOUSE = ROOT / "deploy/explorer/app/src/house.tsx"


def test_every_line_in_the_house_has_the_words_of_its_rule():
    parts = json.loads(lzma.decompress(ACT_NAMES.with_name("rules.json.xz").read_bytes()))["parts"]
    with ACT_NAMES.with_name("house.tsv").open(encoding="utf8") as file:
        rows = list(csv.DictReader(file, delimiter="\t", quoting=csv.QUOTE_NONE))
    shown = re.findall(r"name: '([^']+)', topic: '[^']+', lead: '([^']+)',(?: law: '[^']+',)? says: '([^']+)'", HOUSE.read_text("utf8"))
    assert {(name, says) for name, _, says in shown} == {(row["thing"], row["line"]) for row in rows}
    assert len(shown) == HOUSE.read_text("utf8").count("says: '") == 18
    for row in rows:
        assert any(row["quote"] in line for line in parts[row["part"]]), row["rule"]
    # The ban on small parts is in 16 CFR 1500, which leaves the test for them to part 1501.
    assert {name for name, lead, _ in shown if (name, lead) not in {(r["thing"], r["part"]) for r in rows}} == {"Toys"}
