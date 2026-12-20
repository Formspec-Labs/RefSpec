"""County change releases retain the old codes, the evidence and non-equivalence."""

import json
import shutil
from datetime import UTC, date, datetime

import pytest

from refspec.atlas.county_succession import county_successors, read_county_view
from refspec.registry.infrastructure.artifact_serialization import canonical_json_bytes, sha256_digest
from tools import build_county_succession_view as tool
from tools.independent_county_succession import check

KNOWN = datetime(2026, 12, 20, 17, tzinfo=UTC)


def test_seal_and_rebuild(tmp_path):
    payload = tool.build()
    assert tool.build() == payload
    check(payload, tool.VIEW_PIN)
    path = tmp_path / "view"
    path.write_bytes(payload)
    view = read_county_view(path, sha256=tool.VIEW_PIN, byte_length=len(payload))
    assert view["ctUndefinedLines"] and len(view["ctTowns"]) == 169
    assert view["currentSuccessors"] == county_successors(view, as_of=date(2026, 12, 20), known_at=KNOWN)
    path.write_bytes(payload[:-1] + b" ")
    with pytest.raises(ValueError, match="input pin differs"):
        read_county_view(path, sha256=tool.VIEW_PIN, byte_length=len(payload))
    copy = tmp_path / "raw"
    shutil.copytree(tool.EVIDENCE, copy)
    (copy / (tool.CROSSWALK + ".gz")).write_bytes(b"bad source")
    with pytest.raises(ValueError, match="input pin differs"):
        tool.build(copy)


def test_walk_uses_effective_day_and_knowledge_date():
    view = json.loads(tool.build())

    def replacements(code, day):
        rows = county_successors(view, as_of=date.fromisoformat(day), known_at=KNOWN)
        return {row["successor"] for row in rows if row["original"] == code}

    assert not replacements("51515", "2013-06-30")
    assert replacements("51515", "2013-07-01") == {"51019"}
    assert replacements("02261", "2019-01-02") == {"02063", "02066"}
    assert replacements("02201", "2008-05-31") == {"02130", "02198"}
    assert replacements("02201", "2008-06-01") == {"02130", "02198", "02275"}
    assert not replacements("08001", "2026-12-20")
    assert not replacements("09001", "2021-12-31")
    assert replacements("09001", "2022-01-01") == {"09120", "09140", "09190"}
    assert not county_successors(view, as_of=date.max, known_at=datetime(2026, 12, 19, tzinfo=UTC))
    with pytest.raises(ValueError, match="time zone"):
        county_successors(view, as_of=date.max, known_at=KNOWN.replace(tzinfo=None))
    view["events"].append({**view["events"][0], "original": "51005", "results": ["51560"]})
    with pytest.raises(ValueError, match="cycle"):
        county_successors(view, as_of=date.max, known_at=KNOWN)


@pytest.mark.parametrize(("field", "change"), [
    ("events", {"owl:sameAs": "51005"}),
    ("events", {"sources": [{"file": "county-changes.2000.html", "lines": [2267, 2268]}]}),
    ("events", {"kind": "rename"}), ("ctTowns", {"after": "0919008070"}),
    ("currentSuccessors", {"successor": "00000"}), ("adjustments", {"results": ["01001"]}),
])
def test_independent_reader_refuses_resealed_mutations(field, change):
    view = json.loads(tool.build())
    view[field][0].update(change)
    payload = canonical_json_bytes(view)
    with pytest.raises(ValueError, match="Wrong|differs"):
        check(payload, sha256_digest(payload))
