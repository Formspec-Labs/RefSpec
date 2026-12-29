"""Exercise the package directly, including the DDK consumer and the checkout-only county reader."""

import json
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from deploy.ddk import sources
from deploy.explorer.data import tables as explorer_tables
from refspec.atlas.v3_registry_alignments_civic import load_civic_policy_spine_mapping_records
from refspec.atlas.v3_registry_alignments_subject import load_fr_topic_lcsh_mapping_release
from refspec.civic import counties, records, subjects, tables
from refspec.civic.cfr import EXPLORER_DATA, REPO_ROOT
from refspec.text_norm import iterative_tarjan_sccs

ROOT = Path(__file__).resolve().parents[1]


def test_ddk_and_county_builder_leave_the_import_path_alone():
    script = """
import sys
sys.path.insert(0, sys.argv[1])
before = sys.path.copy()
import sources
from refspec.civic import tables
assert sources.read_tables is tables.read_tables
assert any(code == "02201" for code, *_ in tables.county_rows())
assert sys.path == before
assert not {"tables", "read", "cfr", "build_county_succession_view"} & sys.modules.keys()
"""
    subprocess.run([sys.executable, "-c", script, str(ROOT / "deploy/ddk")], check=True)


def test_record_addresses_follow_explorer_word_boundaries():
    assert REPO_ROOT == ROOT
    assert EXPLORER_DATA == ROOT / "deploy/explorer/data"
    cases = json.loads((EXPLORER_DATA.parent / "text-cases.json").read_bytes())
    for text, tokens in cases["tokens"]:
        assert records.slug(text) == ("-".join(tokens) or "x")
    assert records.slug("…") == "x"


def test_county_records_and_table_use_the_same_verified_changes(tmp_path, monkeypatch):
    builder = counties.load_script(ROOT / "tools/build_county_succession_view.py")
    assert explorer_tables.VIEW_PIN == builder.VIEW_PIN
    assert explorer_tables.build_county_view is builder.build
    payload = builder.build()
    path = tmp_path / "counties.json"
    path.write_bytes(payload)
    held = records.Records()
    counties.read_counties(path, {"sha256": builder.VIEW_PIN, "bytes": len(payload)}, held)
    assert tables.county_rows is counties.county_rows
    rows = list(tables.county_rows())
    assert {row["local"] for row in held.rows} == {code for code, *_ in rows}
    for code, name, _, _, events in rows:
        row = held.at("county/" + code)
        assert row["label"] == name
        assert {e["date"] for e in row["x"]["events"]} == {e["effective_on"] for e in events}
    monkeypatch.setattr(builder, "build", lambda: payload + b" ")
    with pytest.raises(ValueError, match="County succession view changed"):
        list(tables.county_rows())


def test_subject_headings_publish_the_atlas_v2_review():
    pins = {pin.path.name: pin.sha256 for pin in load_fr_topic_lcsh_mapping_release().inputs}
    assert pins[subjects.MATCHES.name] == subjects.MATCHES_SHA256
    assert pins[subjects.HEADING_BUNDLE.name] == subjects.HEADING_BUNDLE_SHA256
    rows = tables.as_table(tables.heading_rows(), tables.SCHEMAS["subject-headings"])
    assert rows.num_rows == 876
    assert len(set(rows["topic_resource"].to_pylist())) == 818
    assert set(rows["match_basis"].to_pylist()) == {"Anthropic and OpenAI blind cross-model agreement (REF-092 v2)"}


def test_civic_spine_table_agrees_with_the_atlas_review():
    fields = [field.name for field in tables.SCHEMAS["civic-hub-policy-spine"]]
    rows = [dict(zip(fields, row, strict=True)) for row in tables.civic_spine_rows()]
    assert len(rows) == len({row["candidate_id"] for row in rows}) == 1166
    assert Counter(row["relation"] for row in rows) == {
        "exactMatch": 131,
        "closeMatch": 19,
        "broadMatch": 16,
        "narrowMatch": 1000,
    }
    assert {row["match_basis"] for row in rows} == {"OpenAI and Google Gemini blind cross-model agreement (REF-112)"}
    assert {row["eligibility"] for row in rows} == {"rkaf:searchOnly"}
    release = load_civic_policy_spine_mapping_records(subjects.SPINE_BUNDLE.parent)
    by_id = {mapping.evidence[0].native_payload["candidate"]: mapping for mapping in release["mappings"]}
    assert by_id.keys() == {row["candidate_id"] for row in rows}
    for row in rows:
        mapping = by_id[row["candidate_id"]]
        payload = mapping.evidence[0].native_payload
        assert (row["source_resource"], row["relation"], row["target_resource"]) == (
            mapping.subject,
            mapping.predicate.rsplit("#", 1)[1],
            mapping.object,
        )
        for side in ("source", "target"):
            assert (row[f"{side}_scheme"], row[f"{side}_label"]) == (payload[side]["scheme"], payload[side]["label"])


def _old_cycles(rows):
    """Frozen DDK cycle check. Called only after the row-level checks would pass."""
    adjacency = defaultdict(list)
    for row in rows:
        for orig in row["originals"]:
            adjacency[orig.strip()].append(row["result"].strip())
    nodes = sorted(set(adjacency) | {dst for dsts in adjacency.values() for dst in dsts})
    adj = {n: sorted(set(adjacency.get(n, ()))) for n in nodes}
    index_counter = 0
    indices = {}
    lowlink = {}
    on_stack = set()
    stack = []
    cycles = []
    for root in nodes:
        if root in indices:
            continue
        call_stack = [(root, 0)]
        indices[root] = lowlink[root] = index_counter
        index_counter += 1
        stack.append(root)
        on_stack.add(root)
        while call_stack:
            node, nbr_i = call_stack[-1]
            nbrs = adj[node]
            if nbr_i < len(nbrs):
                call_stack[-1] = (node, nbr_i + 1)
                nbr = nbrs[nbr_i]
                if nbr not in indices:
                    indices[nbr] = lowlink[nbr] = index_counter
                    index_counter += 1
                    stack.append(nbr)
                    on_stack.add(nbr)
                    call_stack.append((nbr, 0))
                elif nbr in on_stack:
                    lowlink[node] = min(lowlink[node], indices[nbr])
            else:
                call_stack.pop()
                if call_stack:
                    parent = call_stack[-1][0]
                    lowlink[parent] = min(lowlink[parent], lowlink[node])
                if lowlink[node] == indices[node]:
                    comp = []
                    while True:
                        member = stack.pop()
                        on_stack.remove(member)
                        comp.append(member)
                        if member == node:
                            break
                    if len(comp) > 1 or node in adj[node]:
                        cycles.append(sorted(comp))
    return cycles


def test_ddk_cycle_verdicts_and_diagnostics_match_the_original_on_real_and_mutated_events():
    assert sources.iterative_tarjan_sccs is iterative_tarjan_sccs
    path = ROOT / "tests/fixtures/agency_registry_view_1_2/tables/agency-registry-events.parquet"
    events = pq.read_table(path).to_pylist()
    assert not _old_cycles(events)

    def edge(a, b):
        return {"originals": [a], "result": b}

    first = events[0]
    reverse = edge(first["result"], first["originals"][0])
    loop = [edge("z", "y"), edge("y", "x"), edge(" x ", "z")]
    for additions in ([], [first, first], [reverse], loop, [*loop, reverse, reverse], [*loop, edge("x", "sink")]):
        rows = [*events, *additions]
        if cycles := _old_cycles(rows):
            with pytest.raises(ValueError) as error:
                sources.validate_agency_registry_events(rows)
            assert str(error.value) == f"agency-registry-events contains cycle(s): {cycles}"
        else:
            sources.validate_agency_registry_events(rows)


@pytest.mark.parametrize(
    ("originals", "result", "message"),
    [
        (["a"], " ", "invalid/empty result"),
        ("a", "b", "missing originals sequence"),
        ([], "b", "missing originals sequence"),
        (["a", None], "b", "invalid/empty original"),
        (["a", " b "], "b", "violates original ∩ resulting == empty"),
    ],
)
def test_ddk_rejects_malformed_events_before_checking_cycles(originals, result, message):
    with pytest.raises(ValueError, match=message):
        sources.validate_agency_registry_events([{"event_id": "test", "originals": originals, "result": result}])
