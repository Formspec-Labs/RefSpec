import gzip
import os
import struct
from collections import defaultdict
from hashlib import sha256
from itertools import pairwise
from pathlib import Path

import graph_csr_export as graph
import ideas
import orjson
import pytest
from ideas import (
    Held,
    add_ideas,
    describe,
    filed,
    group,
    names,
    neighbors,
    plain,
    puzzles,
    rollup,
    rule_count,
    second_names,
    subjects,
    titled,
    walk,
)
from lcsh_subdivisions import is_lcsh_subdivision_or_untraced
from text import fold, place
from write import FORMAT, MANIFEST_FILE, pack

from refspec.atlas.vocabulary_pack_build import _iterative_tarjan_sccs

HEADINGS = [
    ("Kidneys--Diseases", ["renal disorder", "Kidney Diseases"], "Kidney diseases"),
    ("Air--Pollution", ["AIR POLLUTION"], "Air pollution"),
    ("Books--Prices", ["Books--Prices", "Prices, Books"], None),
    ("Coffee--Taxation", ["Coffee"], None),
]


@pytest.mark.parametrize(("heading", "names", "want"), HEADINGS)
def test_a_divided_heading_takes_a_plain_name_only_with_the_same_words(heading, names, want):
    assert plain(heading, names) == want


def test_walks_are_shortest_and_give_up_after_the_most_steps():
    links = [[1, 2], [3], [4], [4], []]
    near = [{"w": dict.fromkeys(to)} for to in links]
    near[2]["w"][4] = "Bridge"  # A longer all-direct walk must still lose.
    assert walk(near, 0, 4, 5) == [0, 2, 4]
    assert walk(near, 0, 4, 1) is None
    assert walk(near, 4, 0, 5) is None
    assert walk(near, 0, 0, 0) == [0]


def test_direct_links_beat_a_quieter_route_even_when_the_paths_rejoin_before_the_end():
    near = [
        {"w": {1: None, 2: None}},
        {"v": {3: "Bridge"}},
        {"s": {3: None, 4: None, 5: None}},
        {"w": {6: None}},
        {},
        {},
        {},
    ]
    assert walk(near, 0, 6, 3) == [0, 2, 3, 6]
    near[1]["v"][3] = None
    assert walk(near, 0, 6, 3) == [0, 1, 3, 6]


def test_walk_breaks_equal_cost_ties_by_the_whole_path_instead_of_discovery_order():
    near = [{"s": dict.fromkeys(to)} for to in ([2, 1], [4], [3], [5], [5], [])]
    assert walk(near, 0, 5, 3) == [0, 1, 4, 5]


def test_rice_to_beer_prefers_barley_and_malt_in_both_directions():
    # Both routes start Rice -> Grain. The published Beverages -> Beer edge skips Fermented Beverages.
    rice, grain, food, beverages, barley, malt, beer, extra = range(8)
    near = [{"w": {}, "v": {}, "s": {}} for _ in range(8)]
    for child, parent in [
        (rice, grain),
        (grain, food),
        (beverages, food),
        (barley, grain),
        (malt, beer),
        (extra, food),
    ]:
        near[child]["w"][parent] = near[parent]["v"][child] = None
    near[barley]["s"][malt] = near[malt]["s"][barley] = None
    expected = [rice, grain, barley, malt, beer]
    for via in ("Fermented Beverages", None):  # Even with direct links, Food is the broader hub.
        near[beer]["w"][beverages] = near[beverages]["v"][beer] = via
        assert walk(near, rice, beer, 4, both=True) == expected
        assert walk(near, beer, rice, 4, both=True) == expected[::-1]
        assert puzzles(near, {"rice": rice, "beer": beer}) == [expected[::-1], expected]


def sample(tmp_path, records):
    """Make a one-shard site with real wire rows. Links refer to records by address."""
    slugs = list(dict.fromkeys(k.split("/")[0] for k in records))
    manifest = {"version": "v", "format": FORMAT, "avgLength": 1, "lists": [{"slug": s} for s in slugs], "firsts": [0]}
    rows = []
    for key, (name, links, *fields) in records.items():
        slug, local = key.split("/")
        row = {"l": slugs.index(slug), "k": local, "n": name, **(fields[0] if fields else {})}
        for kind, targets in links.items():
            near = []
            for target in targets.split():
                other, address = target.split("/")
                near.append([slugs.index(other), address, records[target][0], 0])
            row.setdefault("e", []).append([kind, [0], near])
        rows.append(row)
    (tmp_path / MANIFEST_FILE).write_bytes(orjson.dumps(manifest))
    pack(tmp_path / "v/d/0.bin", orjson.dumps(rows))
    return Held(tmp_path / "v", manifest)


def described(held):
    groups = group(held)
    near = neighbors(held, groups)

    def label(n):
        i = groups[n][0][0]
        return [held.key(i), held.name(i)]

    return {held.key(m[0][0]): describe(held, m, near[n], label) for n, m in enumerate(groups)}


def old_exclusion(row, found):
    return "p" in row and "fr-topic" not in found


def test_heading_and_subdivision_are_not_decided_by_display_parent_or_review(tmp_path):
    # Raw MADS 150 versus 180: sh00006614 says "Use as a topical subdivision under ethnic groups."
    pairs = [
        ("Philosophy", "sh85100849", "sh99005065"),
        ("Medicine", "sh85083064", "sh00006614"),
        ("Art", "sh85007461", "sh99001934"),
    ]
    records = {key: (key, {}) for key in ("mesh/a", "eurovoc/a", "nalt/a", "agrovoc/a", "fr-topic/a")}
    for name, heading, subdivision in pairs:
        for key in (heading, subdivision):
            records["lcsh/" + key] = name, {"same": "mesh/a eurovoc/a nalt/a agrovoc/a"}
    for key in ("sh00003124", "sh00002512", "sh00000015-781"):
        records["lcsh/" + key] = key, {"close": "fr-topic/a"}
    for display in (False, True):
        for _, heading, subdivision in pairs:
            for key in (heading, subdivision):
                label, links = records["lcsh/" + key][:2]
                fields = {"p": "under Humanities"} if display == (key == heading) else {}
                assert old_exclusion(fields, links) == (display == (key == heading))
                records["lcsh/" + key] = label, links, fields
        assert set(described(sample(tmp_path, records))) == {"lcsh/" + key for _, key, _ in pairs}
    assert not old_exclusion({"p": "under Humanities"}, {"fr-topic"})
    assert not is_lcsh_subdivision_or_untraced("sh00002850-781")  # deprecated, no collection


def test_old_filter_differences_on_published_records():
    """Freeze both sets of changed verdicts against the data tree from a15dbb4ed."""
    if not (data := os.getenv("EXPLORER_HISTORY") or os.getenv("EXPLORER_DATA")):
        pytest.skip("Needs the published d/ shards")
    folder = Path(data) / "c5812b938ab7"
    if not folder.is_dir():
        pytest.skip("Needs the 2026-12-28 publication")
    manifest = orjson.loads((Path(data) / "manifest-2.json").read_bytes())
    slugs = [entry["slug"] for entry in manifest["lists"]]
    differences = defaultdict(list)
    for path in (folder / "d").glob("*.bin"):
        for row in orjson.loads(gzip.decompress(path.read_bytes())):
            if slugs[row["l"]] != "lcsh" or "e" not in row:
                continue
            found = {slugs[j] for how, _, ends in row["e"] if how in ("same", "close") for j, *_ in ends}
            old = old_exclusion(row, found)
            if old != is_lcsh_subdivision_or_untraced(row["k"]):
                differences[old].append(row["k"])
    assert {
        old: (len(keys), sha256("\n".join(sorted(keys)).encode()).hexdigest()) for old, keys in differences.items()
    } == {
        True: (4453, "5bf0e97f87f80a41969cf887d86db3005317e33f10a08ee908cf5f25f75c30aa"),
        False: (2853, "ba05613fadec028baccf6ba428cca967cdc21ad44aac0e8e1affdb5e8ac27e4d"),
    }


def test_primary_names_beat_member_names_and_untrusted_aliases(tmp_path):
    held = sample(
        tmp_path,
        {
            "lcsh/a": ("Inflationary universe", {"same": "wikidata/a mesh/a fr-topic/a", "close": "eurovoc/b"}),
            "wikidata/a": ("Inflation", {}, {"a": [["Dubious"]]}),
            "mesh/a": ("Arts", {}, {"a": [["Inflation"], ["Agency"]]}),
            "eurovoc/b": ("Agency", {}, {"a": [["Unverified"]]}),
            "fr-topic/a": ("Cosmology", {}),
            "lcsh/b": ("Inflation (Finance)", {"same": "fr-topic/b", "broader": "lcsh/finance"}),
            "lcsh/finance": ("Finance", {}),
            "fr-topic/b": ("Economics", {}),
            "lcsh/c": ("Agency (Law)", {"same": "fr-topic/c", "broader": "lcsh/law"}),
            "lcsh/law": ("Commercial law", {}),
            "lcsh/roman": ("Agency (Roman law)", {}),
            "fr-topic/c": ("Contracts", {}),
            "lcsh/d": ("Art", {"same": "fr-topic/d nalt/d"}),
            "nalt/d": ("Art", {}),
            "fr-topic/d": ("Fine art", {}),
            "lcsh/e": ("Pointer (Dog breed)", {"same": "fr-topic/e", "close": "gnd/e wikidata/e"}),
            "gnd/e": ("Pointer", {}),
            "wikidata/e": ("Pointer", {}),
            "fr-topic/e": ("Dogs", {}),
            "lcsh/f": ("Arts", {"same": "fr-topic/f"}),
            "fr-topic/f": ("Humanities", {}),
        },
    )
    groups = group(held)
    english, foreign = names(held, groups)
    assert [held.key(groups[english[name]][0][0]) for name in ("inflation", "agency", "art")] == [
        "lcsh/b",
        "lcsh/c",
        "lcsh/d",
    ]
    assert not {"dubious", "unverified", "pointer"} & english.keys()
    assert "pointer" not in foreign


def test_colliding_headings_keep_all_addresses_and_link_to_each_other_by_status_then_rank(tmp_path):
    retired = "Retired by its publisher"
    records = {
        "lcsh/sh00006119": ("Industries", {"same": "fr-topic/a mesh/a"}, {"s": retired}),
        "mesh/a": ("Industry", {}),
        "fr-topic/a": ("A", {}),
        "lcsh/sh85065960": ("Industries", {"same": "fr-topic/b"}),
        "fr-topic/b": ("B", {}, {"s": retired}),  # Only the root determines the Idea's status.
        "lcsh/other": ("Industry", {"same": "fr-topic/c"}),
        "fr-topic/c": ("C", {}),
        "fr-topic/plain": ("Truth in lending", {"regulations": "cfr/1"}),
        "fr-topic/hyphen": ("Truth-in-lending", {"regulations": "cfr/34 cfr/226 cfr/1026"}),
        "fr-topic/alone": ("Other", {"regulations": "cfr/1"}, {"s": retired}),
        **{f"cfr/{i}": (str(i), {}) for i in (1, 34, 226, 1026)},
    }
    sample(tmp_path, records)
    add_ideas(tmp_path)
    info = orjson.loads((tmp_path / MANIFEST_FILE).read_bytes())["ideas"]
    folder = tmp_path / "v" / info["at"]
    rows = orjson.loads(gzip.decompress((folder / "0.bin").read_bytes()))
    index = {
        (a, b): n
        for shard in (folder / "k").glob("*.bin")
        for a, b, n in struct.iter_unpack("<III", gzip.decompress(shard.read_bytes()))
    }
    assert len(rows) == info["count"] == 6
    assert all(index[place(row["k"])] == n for n, row in enumerate(rows))
    old, active, other, alone, plain, hyphen = rows
    assert old["st"] == alone["st"] == retired
    assert "st" not in active and "also" not in alone
    assert rows[index[place("=industry")]] is active
    assert rows[index[place("=truth in lending")]] is plain
    for peers in ([active, other, old], [plain, hyphen]):
        for row in peers:
            assert row["also"] == [
                [peer["k"], peer["n"], peer.get("r", 0), peer.get("st", "")] for peer in peers if peer is not row
            ]
    assert plain["also"] == [["fr-topic/hyphen", "Truth-in-lending", 3, ""]]


def test_bare_headings_beat_aliases_only_for_a_single_supported_sense(tmp_path):
    targets = {
        "Fines": ("Fines (Penalties)", "Penalties"),
        "Warrants": ("Warrants (Law)", "Search warrants"),
        "Black holes": ("Black holes (Astronomy)", "Gravity"),
        "Operating systems": ("Operating systems (Computers)", "Software"),
        "Deep space": ("Deep space (Astronomy)", "Space travel"),
    }
    records = {
        "lcsh/other": ("Other", {"same": "mesh/other fr-topic/other"}),
        "mesh/other": ("Something else", {}, {"a": [[name] for name in targets]}),
        "fr-topic/other": ("Miscellany", {}),
        "lcsh/roman": ("Fines (Penalties) (Roman law)", {}),
        "lcsh/a": ("Hot springs (Geology)", {"close": "fr-topic/a"}),
        "lcsh/b": ("Hot spring (Resorts)", {"close": "fr-topic/b"}),
        "lcsh/c": ("Gas giants (Astronomy)", {"close": "fr-topic/c"}),
        "lcsh/filtered": ("Gas giant (Fiction)", {}),
        "lcsh/d": ("White papers (Government)", {"close": "fr-topic/d"}),
        "lcsh/bare": ("White paper", {}),
        "lcsh/e": ("Green lights (Signals)", {"close": "fr-topic/e"}),
        "lcsh/primary": ("Green light", {"close": "fr-topic/f"}),
        **{f"fr-topic/{k}": (k, {}) for k in "abcdef"},
    }
    for i, (name, topic) in enumerate(targets.values()):
        records[f"lcsh/{i}"] = name, {"close": f"fr-topic/{i}"}
        records[f"fr-topic/{i}"] = topic, {}
    held = sample(tmp_path, records)
    groups = group(held)
    english, _ = names(held, groups)
    for bare, (name, _) in targets.items():
        assert english[fold(bare)] == english[fold(name)]
    assert not {"hot spring", "gas giant", "white paper"} & english.keys()
    assert held.key(groups[english["green light"]][0][0]) == "lcsh/primary"


@pytest.mark.parametrize(("first", "second"), [("same", "same"), ("same", "close"), ("close", "same")])
def test_only_two_exact_matches_can_supply_gemet_links_and_definition(tmp_path, first, second):
    definition = "The science and practice of caring for patients."
    held = sample(
        tmp_path,
        {
            "lcsh/a": ("Medicine", {first: "eurovoc/e", "close" if first == "same" else "same": "fr-topic/a"}),
            "fr-topic/a": ("Medicine", {}),
            "eurovoc/e": ("Medicine", {second: "gemet/g", "group": "eurovoc-group/h"}),
            "eurovoc-group/h": ("2841 health", {}),
            "gemet/g": ("Medicine (practice)", {"broader": "gemet/b"}, {"d": definition}),
            "lcsh/b": ("Health", {"same": "gemet/b fr-topic/b"}),
            "gemet/b": ("Health", {}),
            "fr-topic/b": ("Health", {}),
            "nasa/n": ("Medicine", {"related": "lcsh/b"}, {"d": "Word match only, never use this.", "a": [["Wrong"]]}),
        },
    )
    result = described(held)
    assert set(result) == {"lcsh/a", "lcsh/b"}
    row = result["lcsh/a"]
    assert [held.number["eurovoc"], ["2841 health"]] in row["f"]
    assert "wrong" not in names(held, group(held))[0]
    assert "s" not in row
    if first == second == "same":
        assert [held.number["gemet"], "g", "Medicine (practice)", "derived_2hop"] in row["m"]
        assert row["d"] == [definition, held.number["gemet"], "Medicine (practice)"]
        assert row["w"] == [["lcsh/b", "Health"]]
    else:
        assert "w" not in row and "d" not in row
        assert all(m[3] != "derived_2hop" for m in row["m"])


def test_reviewed_topics_keep_unique_redirects_neighbors_and_distinct_parts(tmp_path):
    records = {
        "lcsh/a": ("Eggs", {"close": "fr-topic/eggs", "same": "fr-topic/shell"}),
        "lcsh/b": ("Poultry", {"same": "fr-topic/b"}),
        "fr-topic/eggs": ("Eggs and egg products", {"related": "fr-topic/b", "regulations": "cfr/1 cfr/2"}),
        "fr-topic/shell": ("Shell eggs", {"regulations": "cfr/2 cfr/3"}),
        "fr-topic/b": ("Poultry", {"related": "fr-topic/eggs"}),
        "fr-thesaurus/1": ("Shell egg", {}, {"a": [["Table eggs"]]}),
        "cfr/1": ("One", {}),
        "cfr/2": ("Two", {}),
        "cfr/3": ("Three", {}),
    }
    held = sample(tmp_path, records)
    result = described(held)
    assert result["lcsh/a"]["r"] == 3
    assert result["lcsh/a"]["s"] == [["lcsh/b", "Poultry"]]
    assert result["lcsh/b"]["s"] == [["lcsh/a", "Eggs"]]
    english, _ = names(held, group(held))
    assert english["egg and egg product"] == english["table egg"] == english["egg"]
    records["lcsh/c"] = "Food", {"close": "fr-topic/eggs"}
    for other in ("fr-topic/other", "fr-thesaurus/other"):
        held = sample(tmp_path, records | {other: ("Shell Eggs", {})})
        english, _ = names(held, group(held))
        assert "egg and egg product" not in english and "table egg" not in english
        assert "s" not in described(held)["lcsh/b"]


@pytest.mark.parametrize("mode", ["derived_ancestors", "bridge_promote", "direct_only"])
def test_filtered_parent_policy_preserves_direct_edges_and_reverses(tmp_path, monkeypatch, mode):
    monkeypatch.setattr(ideas, "HIERARCHY_BRIDGE_MODE", mode)
    held = sample(
        tmp_path,
        {
            "lcsh/a": ("Chocolate", {"same": "fr-topic/a", "broader": "lcsh/m lcsh/sh00006614"}),
            "lcsh/b": ("Cocoa butter", {"same": "fr-topic/b", "broader": "lcsh/m lcsh/p lcsh/sh00006614"}),
            "lcsh/m": ("Cocoa products", {"broader": "lcsh/m2"}),
            "lcsh/m2": ("Plant foods", {"broader": "lcsh/p lcsh/m"}),
            "lcsh/p": ("Plant products", {"same": "fr-topic/p", "broader": "lcsh/r"}),
            "lcsh/r": ("Products", {"same": "fr-topic/r"}),
            "lcsh/sh00006614": ("Medicine", {}),
            **{f"fr-topic/{i}": (i, {}) for i in "abpr"},
        },
    )
    result = described(held)
    assert "lcsh/sh00006614" not in result and "lcsh/m2" not in result
    assert ["lcsh/p", "Plant products"] in result["lcsh/b"]["w"]
    assert ["lcsh/b", "Cocoa butter"] in result["lcsh/p"]["v"]
    if mode == "derived_ancestors":
        assert result["lcsh/a"]["w"] == [["lcsh/p", "Plant products", "Cocoa products"]]
        assert ["lcsh/a", "Chocolate", "Cocoa products"] in result["lcsh/p"]["v"]
    elif mode == "bridge_promote":
        assert result["lcsh/a"]["w"] == [["lcsh/m", "Cocoa products"]]
        assert len(result["lcsh/m"]["v"]) == 2
    else:
        assert "lcsh/m" not in result and "w" not in result["lcsh/a"]


def test_mesh_bridge_and_lower_authority_cycle_repair(tmp_path):
    held = sample(
        tmp_path,
        {
            "lcsh/a": ("A", {"same": "fr-topic/a mesh/a", "broader": "lcsh/b"}),
            "lcsh/b": ("B", {"same": "fr-topic/b mesh/b"}),
            "lcsh/c": ("C", {"same": "fr-topic/c mesh/c"}),
            "mesh/a": ("A", {}),
            "mesh/b": ("B", {"broader": "mesh/a mesh/m"}),
            "mesh/m": ("Missing", {"broader": "mesh/c"}),
            "mesh/c": ("C", {}),
            "fr-topic/a": ("A", {}),
            "fr-topic/b": ("B", {}),
            "fr-topic/c": ("C", {"broader": "fr-topic/a"}),
        },
    )
    result = described(held)
    assert result["lcsh/a"]["w"] == [["lcsh/b", "B"]]
    assert result["lcsh/b"]["w"] == [["lcsh/c", "C", "Missing"]]
    assert result["lcsh/c"]["v"] == [["lcsh/b", "B", "Missing"]]
    assert "w" not in result["lcsh/c"] and "v" not in result["lcsh/a"]
    near = neighbors(held, group(held))
    assert not _iterative_tarjan_sccs({n: list(row["w"]) for n, row in enumerate(near)})


def test_direct_mesh_witness_keeps_the_derived_lcsh_direction_without_a_via(tmp_path):
    # If both directions were ranked as MeSH, the earlier A -> B would win.
    held = sample(
        tmp_path,
        {
            "lcsh/a": ("A", {"same": "fr-topic/a mesh/a"}),
            "lcsh/b": ("B", {"same": "fr-topic/b mesh/b", "broader": "lcsh/m"}),
            "lcsh/m": ("Missing", {"broader": "lcsh/a"}),
            "mesh/a": ("A", {"broader": "mesh/b"}),
            "mesh/b": ("B", {"broader": "mesh/a"}),
            "fr-topic/a": ("A", {}),
            "fr-topic/b": ("B", {}),
        },
    )
    result = described(held)
    assert result["lcsh/b"]["w"] == [["lcsh/a", "A"]]
    assert result["lcsh/a"]["v"] == [["lcsh/b", "B"]]
    assert "w" not in result["lcsh/a"] and "v" not in result["lcsh/b"]


def test_every_kept_child_has_a_way_back_even_at_large_hubs(tmp_path):
    records = {"lcsh/h": ("Hub", {"same": "fr-topic/h"}), "fr-topic/h": ("Hub", {})}
    for i in range(130):
        records[f"lcsh/{i}"] = str(i), {"broader": "lcsh/h", "same": f"fr-topic/{i}"}
        records[f"fr-topic/{i}"] = str(i), {}
    result = described(sample(tmp_path, records))
    assert len(result["lcsh/h"]["v"]) == 130
    assert all(result[k]["w"] == [["lcsh/h", "Hub"]] for k, _ in result["lcsh/h"]["v"])


def test_puzzles_ignore_one_way_shortcuts_and_never_revisit_an_idea():
    near = [{"w": dict.fromkeys(links)} for links in ([1, 3], [0, 2], [1, 3], [2])]
    paths = puzzles(near, {"coffee": 0, "jazz": 3})
    assert paths
    for path in paths:
        assert len(path) == len(set(path)) == 4
        assert all(j in near[i]["w"] and i in near[j]["w"] for i, j in pairwise(path))


def test_published_graph_matches_walk_including_bridges_and_survives_a_failed_rebuild(tmp_path, monkeypatch):
    held = sample(
        tmp_path,
        {
            "lcsh/a": ("Chocolate", {"same": "fr-topic/a", "broader": "lcsh/m"}),
            "lcsh/m": ("Cocoa products", {"broader": "lcsh/b"}),
            "lcsh/b": ("Food", {"same": "fr-topic/b", "related": "lcsh/c"}),
            "lcsh/c": ("Nutrition", {"same": "fr-topic/c"}),
            "lcsh/d": ("Jazz", {"same": "fr-topic/d"}),
            **{f"fr-topic/{i}": (i, {}) for i in "abcd"},
        },
    )
    monkeypatch.setattr(ideas, "KEY_FILES", 2)
    add_ideas(tmp_path)
    manifest = tmp_path / MANIFEST_FILE
    before = manifest.read_bytes()
    info = orjson.loads(before)["ideas"]
    assert info["graph"] == "graph"
    folder = tmp_path / "v" / info["at"]
    packed = (folder / "graph.bin").read_bytes()
    raw = gzip.decompress(packed)
    assert raw.startswith(b"RFGC0001") and len(packed) <= graph._MAX_BYTES
    stamp = sha256()
    for path in sorted(folder.rglob("*.bin")):
        stamp.update(str(path.relative_to(folder).with_suffix("")).encode() + gzip.decompress(path.read_bytes()))
    assert info["at"] == f"ideas-{stamp.hexdigest()[:8]}"

    csr = graph.unpack_ideas_csr(raw)
    groups = group(held)
    near = neighbors(held, groups)
    assert csr["keys"] == [held.key(m[0][0]) for m in groups]
    assert csr["via"] == ["Cocoa products"]
    for a in range(len(groups)):
        for b in range(len(groups)):
            route = walk(near, a, b, 12)
            expected = [(a, -1, None)] if route else None
            for src, dest in pairwise(route or []):
                kind = next(k for k, edges in near[src].items() if dest in edges)
                expected.append((dest, "wvs".index(kind), near[src][kind][dest]))
            assert graph.shortest_path_csr(csr, a, b) == expected

    monkeypatch.setattr(graph, "_MAX_BYTES", len(packed))
    add_ideas(tmp_path)
    assert manifest.read_bytes() == before and (folder / "graph.bin").read_bytes() == packed
    monkeypatch.setattr(graph, "_MAX_BYTES", len(packed) - 1)
    with pytest.raises(ValueError, match="budget"):
        add_ideas(tmp_path)
    assert manifest.read_bytes() == before and (folder / "graph.bin").read_bytes() == packed


def test_key_budget_splits_only_foreign_names_and_removes_stale_folders(tmp_path, monkeypatch):
    sample(
        tmp_path,
        {
            "lcsh/a": ("Coffee", {"same": "fr-topic/a gnd/a"}),
            "fr-topic/a": ("Coffee", {}),
            "gnd/a": ("Kaffee", {}),
        },
    )
    monkeypatch.setattr(ideas, "KEY_FILES", 2)
    folder = tmp_path / "v"
    (folder / "ideas-old").mkdir()
    (folder / "ideas-not-a-directory").touch()
    monkeypatch.setattr(ideas, "SPLIT_KEYS_AT", 1)
    add_ideas(tmp_path)
    info = orjson.loads((tmp_path / MANIFEST_FILE).read_bytes())["ideas"]
    assert info["foreignKeyFiles"] == info["keyFiles"] == 2
    assert not (folder / "ideas-old").exists() and (folder / "ideas-not-a-directory").is_file()

    def hashes(directory):
        return {
            (a, b)
            for shard in (folder / info["at"] / directory).glob("*.bin")
            for a, b, _ in struct.iter_unpack("<III", gzip.decompress(shard.read_bytes()))
        }

    assert hashes("k") == {place("lcsh/a"), place("=coffee")}
    assert hashes("kf") == {place("~kaffee")}
    old = folder / info["at"]
    monkeypatch.setattr(ideas, "SPLIT_KEYS_AT", 2_300_000)
    add_ideas(tmp_path)
    info = orjson.loads((tmp_path / MANIFEST_FILE).read_bytes())["ideas"]
    assert "foreignKeyFiles" not in info and not old.exists()
    assert place("~kaffee") in hashes("k") and not hashes("kf")


@pytest.mark.parametrize("failure", ["shard", "manifest"])
def test_failed_rebuild_keeps_the_published_manifest_and_shards(tmp_path, monkeypatch, failure):
    sample(tmp_path, {"lcsh/a": ("Coffee", {"same": "fr-topic/a"}), "fr-topic/a": ("Coffee", {})})
    monkeypatch.setattr(ideas, "KEY_FILES", 2)
    add_ideas(tmp_path)
    manifest = tmp_path / MANIFEST_FILE
    before = manifest.read_bytes()
    old = tmp_path / "v" / orjson.loads(before)["ideas"]["at"]
    published = {p: p.read_bytes() for p in old.rglob("*.bin")}
    monkeypatch.setattr(ideas, "KEY_FILES", 3)  # new content hash
    replace = Path.replace

    def interrupt(path, target):
        if (failure == "manifest" and target == manifest) or (failure == "shard" and target.name == "paths.bin"):
            raise OSError("interrupted")
        return replace(path, target)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", interrupt)
        with pytest.raises(OSError, match="interrupted"):
            add_ideas(tmp_path)
    assert manifest.read_bytes() == before
    assert all(p.read_bytes() == data for p, data in published.items())
    add_ideas(tmp_path)
    new = tmp_path / "v" / orjson.loads(manifest.read_bytes())["ideas"]["at"]
    assert not old.exists() and (new / "k/2.bin").is_file()


def test_a_thing_leads_to_its_own_topics_or_else_to_wider_ones(tmp_path):
    held = sample(
        tmp_path,
        {
            "lcsh/beast": ("Animals", {"same": "fr-topic/beast"}),
            "lcsh/home": ("Domestic animals", {"broader": "lcsh/beast", "same": "fr-topic/home"}),
            "lcsh/dogs": ("Dogs", {"broader": "lcsh/home", "same": "fr-topic/dogs"}),
            "lcsh/pets": ("Pets", {"broader": "lcsh/home", "same": "fr-topic/pets"}, {"a": [["Companion dogs"]]}),
            "lcsh/cows": ("Livestock", {"broader": "lcsh/home", "same": "fr-topic/cows"}),
            "lcsh/calf": ("Calves", {"broader": "lcsh/cows", "same": "fr-topic/calf"}),
            "lcsh/spore": ("Cryptogams", {"broader": "lcsh/beast", "same": "fr-topic/calf"}),
            "lcsh/mold": ("Fungi", {"broader": "lcsh/spore", "same": "fr-topic/calf"}),
            "lcsh/bird": ("Birds", {"broader": "lcsh/fowl", "same": "fr-topic/bird"}),
            "lcsh/hen": ("Hens", {"broader": "lcsh/bird", "same": "fr-topic/hen"}),
            "lcsh/fowl": ("Birds and eggs", {"same": "fr-topic/fowl"}),
            "fr-topic/bird": ("Birds", {}),
            "fr-topic/hen": ("Hens", {}),
            "fr-topic/fowl": ("Birds and eggs", {"regulations": "cfr/1"}),
            "lcsh/shots": ("Vaccines", {"broader": "lcsh/beast", "same": "fr-topic/shots"}),
            "fr-topic/beast": ("Animals", {"regulations": "cfr/1 cfr/2"}),
            "fr-topic/home": ("Domestic animals", {}),
            "fr-topic/dogs": ("Dogs", {}),
            "fr-topic/pets": ("Pets", {"regulations": "cfr/3"}),
            "fr-topic/cows": ("Livestock", {"regulations": "cfr/1 cfr/2 cfr/3"}),
            "fr-topic/calf": ("Calves", {}),
            "fr-topic/shots": ("Vaccines", {}),
            "fr-topic/immune": ("Immunization", {"regulations": "cfr/1"}, {"a": [["Vaccines"]]}),
            **{f"cfr/{n}": (str(n), {}) for n in range(1, 4)},
        },
    )
    ideas = group(held)
    found = dict(zip((held.key(m[0][0]) for m in ideas), subjects(held, ideas, neighbors(held, ideas)), strict=True))
    animals, pets, cows = ["beast", "Animals", 2], ["pets", "Pets", 1], ["cows", "Livestock", 3]
    assert found["lcsh/pets"] == ([pets], [])  # Its own is enough.
    assert found["lcsh/calf"] == ([], [cows])  # One step up.
    assert found["lcsh/hen"] == ([], [["fowl", "Birds and eggs", 1]])  # Two steps up, but named for the first one.
    # Pets are also called companion dogs. Livestock beside them says nothing of dogs. Domestic animals are Animals.
    assert found["lcsh/dogs"] == ([], [pets, animals])
    assert found["lcsh/mold"] == ([], [])  # Two steps up by one route, with no word in common.
    assert found["lcsh/shots"] == ([["immune", "Immunization", 1, 1]], [])  # The thesaurus sends Vaccines there.


def test_a_regulation_is_found_by_another_name_in_its_title(tmp_path):
    held = sample(
        tmp_path,
        {
            "lcsh/drone": ("Drone aircraft", {"same": "fr-topic/drone"}, {"a": [["Unmanned aircraft"], ["Pilotless"]]}),
            "fr-topic/drone": ("Drone aircraft", {}),
            "cfr/14-107": ("Small unmanned aircraft systems", {}, {"c": "14 CFR Part 107"}),
            "cfr/14-1": ("Pilotless rules", {}, {"c": "14 CFR Part 1"}),  # One word of another name is too loose.
            "cfr/14-2": ("Drone aircraft", {}, {"c": "14 CFR Part 2", "s": "Removed"}),
        },
    )
    named = ["14-107", "Small unmanned aircraft systems", "14 CFR Part 107", "Unmanned aircraft"]
    ideas = group(held)
    assert list(titled(held, ideas, held.parts, [[]])) == [[named]]
    # With a subject of its own, one list's word for it is not enough.
    assert list(titled(held, ideas, held.parts, [["drone"]])) == [[]]


def test_a_bare_name_leads_to_the_heading_that_claims_it_when_regulations_are_filed_there(tmp_path):
    held = sample(
        tmp_path,
        {
            "lcsh/goats": ("Kids (Goats)", {"broader": "lcsh/goat", "same": "fr-topic/young"}),
            "lcsh/goat": ("Goats", {"same": "fr-topic/goat"}),
            "lcsh/child": ("Children", {"same": "fr-topic/child"}, {"a": [["Kids (Children)"]]}),
            "lcsh/drugs": ("Drugs", {"same": "fr-topic/drugs"}, {"a": [["Medicine"], ["Remedies"]]}),
            "lcsh/care": ("Medicine", {"same": "fr-topic/care"}),
            "fr-topic/young": ("Young goats", {}),
            "fr-topic/goat": ("Goats", {}),
            "fr-topic/child": ("Children", {"regulations": "cfr/1"}),
            "fr-topic/drugs": ("Drugs", {"regulations": "cfr/1"}),
            "fr-topic/care": ("Medicine", {}),
            "cfr/1": ("One", {}),
        },
    )
    ideas = group(held)
    english = names(held, ideas)[0]
    own = [topics for topics, _ in subjects(held, ideas, neighbors(held, ideas))]
    second = {name: held.name(ideas[n][0][0]) for name, n in second_names(held, ideas, english, own).items()}
    assert "kid" not in english  # Two headings claim it, so a text never marks it.
    assert second == {"kid": "Children", "medicine": "Drugs"}  # Remedies already lead to Drugs.


def rolled(held, groups=None):
    groups = groups or group(held)
    keys = (held.key(members[0][0]) for members in groups)
    return dict(zip(keys, rollup(held, groups, neighbors(held, groups)), strict=True))


def old_rule_count(held, members):
    """rule_count() as it was before ideas led to their neighbors, to show that an idea's own count did not move."""
    return len({part for i, _ in members if held.slug(i) == "fr-topic" for part in held.regulations(i)})


INCOME = {
    "lcsh/income": ("Income", {"same": "fr-topic/income"}),
    "lcsh/wages": ("Wages", {"broader": "lcsh/income", "same": "fr-topic/wages"}),
    "lcsh/pensions": ("Pensions", {"broader": "lcsh/income", "same": "fr-topic/pensions", "close": "fr-topic/retire"}),
    "lcsh/leisure": ("Leisure", {"broader": "lcsh/income", "same": "fr-topic/leisure"}),
    "fr-topic/income": ("Income", {}),
    "fr-topic/wages": ("Wages", {"regulations": "cfr/1 cfr/2 cfr/3 cfr/4"}),
    "fr-topic/pensions": ("Pensions", {"regulations": "cfr/4 cfr/5"}),
    "fr-topic/retire": ("Retirement", {"regulations": "cfr/5 cfr/6"}),
    "fr-topic/leisure": ("Leisure", {}),
    **{f"cfr/{n}": (str(n), {}) for n in range(1, 7)},
}


def test_narrower_leads_preserve_own_counts_graph_and_keys(tmp_path, monkeypatch):
    held = sample(tmp_path, INCOME)
    groups = group(held)
    found = rolled(held, groups)
    # Pensions has two topics that share part 5. It counts once.
    wages, pensions = ["lcsh/wages", "Wages", 4, "v"], ["lcsh/pensions", "Pensions", 3, "v"]
    assert found == {"lcsh/income": [wages, pensions], "lcsh/wages": [], "lcsh/pensions": [], "lcsh/leisure": []}

    def published():
        info = orjson.loads((tmp_path / MANIFEST_FILE).read_bytes())["ideas"]
        folder = tmp_path / "v" / info["at"]
        rows = {row["k"]: row for row in orjson.loads(gzip.decompress((folder / "0.bin").read_bytes()))}
        keys = {path.name: path.read_bytes() for path in (folder / "k").glob("*.bin")}
        assert len(keys) == info["keyFiles"]
        return rows, (folder / "graph.bin").read_bytes(), keys

    with monkeypatch.context() as before:
        before.setattr(ideas, "rollup", lambda _held, groups, _near: ([] for _ in groups))
        add_ideas(tmp_path)
        old_rows, old_graph, old_keys = published()
    add_ideas(tmp_path)
    rows, graph_bytes, keys = published()
    assert graph_bytes == old_graph and keys == old_keys
    assert {key: {k: v for k, v in row.items() if k != "nr"} for key, row in rows.items()} == old_rows
    assert rows["lcsh/income"]["nr"] == [wages, pensions] and "r" not in rows["lcsh/income"]
    assert all("nr" not in rows[key] for key in ("lcsh/wages", "lcsh/pensions", "lcsh/leisure"))
    # Each number is the one on the other idea's own page, and no idea's own count moved.
    assert all(rows[key]["r"] == count for row in rows.values() for key, _, count, _ in row.get("nr", ()))
    for members in groups:
        assert rows[held.key(members[0][0])].get("r", 0) == old_rule_count(held, members) == rule_count(held, members)


def test_a_direct_narrower_idea_with_only_a_near_match_topic_keeps_its_rules_but_is_not_a_lead(tmp_path):
    held = sample(
        tmp_path,
        INCOME
        | {
            "lcsh/tips": ("Tips", {"broader": "lcsh/income", "close": "fr-topic/gratuities"}),
            "fr-topic/gratuities": ("Gratuities", {"regulations": "cfr/6"}),
        },
    )
    rows = described(held)
    assert ["lcsh/tips", "Tips"] in rows["lcsh/income"]["v"]
    assert rows["lcsh/tips"]["r"] == 1
    assert [(held.slugs[list_no], how) for list_no, _, _, how in rows["lcsh/tips"]["m"]] == [
        ("lcsh", ""),
        ("fr-topic", "close"),
    ]
    assert [key for key, *_ in rolled(held)["lcsh/income"]] == ["lcsh/wages", "lcsh/pensions"]


def test_a_record_that_joined_by_its_words_alone_brings_no_regulations(tmp_path):
    held = sample(tmp_path, INCOME)
    groups = group(held)
    leisure = next(members for members in groups if held.key(members[0][0]) == "lcsh/leisure")
    leisure.append((held.at[held.number["fr-topic"], "wages"], "words"))
    # The one difference from the old count, which no list makes today: topics never join by words.
    assert old_rule_count(held, leisure) == 4
    assert filed(held, leisure) == set() and rule_count(held, leisure) == 0
    assert [row[1] for row in rolled(held, groups)["lcsh/income"]] == ["Wages", "Pensions"]


def test_a_link_that_skips_a_heading_leads_to_no_regulations_in_either_direction(tmp_path):
    held = sample(
        tmp_path,
        {
            "lcsh/salt": ("Salt", {"same": "fr-topic/salt", "broader": "lcsh/minerals"}),
            "lcsh/minerals": ("Minerals", {"broader": "lcsh/gems"}),
            "lcsh/gems": ("Gemstones", {"same": "fr-topic/gems"}),
            "lcsh/rock": ("Rock salt", {"same": "fr-topic/rock", "broader": "lcsh/salt"}),
            "fr-topic/salt": ("Salt", {}),
            "fr-topic/gems": ("Gemstones", {"regulations": "cfr/1 cfr/2"}),
            "fr-topic/rock": ("Rock salt", {"regulations": "cfr/3"}),
            **{f"cfr/{n}": (str(n), {}) for n in range(1, 4)},
        },
    )
    assert described(held)["lcsh/salt"]["w"] == [["lcsh/gems", "Gemstones", "Minerals"]]
    assert rolled(held) == {
        "lcsh/salt": [["lcsh/rock", "Rock salt", 1, "v"]],
        "lcsh/gems": [],
        "lcsh/rock": [],
    }
    # Nor is Gemstones a topic to try for salt, by that one route.
    groups = group(held)
    salt = next(n for n, members in enumerate(groups) if held.key(members[0][0]) == "lcsh/salt")
    assert list(subjects(held, groups, neighbors(held, groups)))[salt] == ([], [])


def test_the_same_regulations_under_two_ideas_are_listed_once(tmp_path):
    held = sample(
        tmp_path,
        {
            "lcsh/stock": ("Livestock", {"same": "fr-topic/stock"}),
            "lcsh/cud": ("Ruminants", {"same": "fr-topic/cud"}),
            "lcsh/goats": ("Goats", {"broader": "lcsh/stock lcsh/cud", "same": "fr-topic/flock"}),
            "lcsh/sheep": ("Sheep", {"broader": "lcsh/stock lcsh/cud", "same": "fr-topic/flock"}),
            "lcsh/cattle": ("Cattle", {"broader": "lcsh/stock lcsh/cud", "same": "fr-topic/cattle"}),
            "lcsh/herds": ("Herds", {"broader": "lcsh/cud", "same": "fr-topic/cud"}),
            "fr-topic/stock": ("Livestock", {}),
            "fr-topic/cud": ("Ruminants", {"regulations": "cfr/9"}),
            "fr-topic/flock": ("Sheep and goats", {"regulations": "cfr/1 cfr/2"}),
            "fr-topic/cattle": ("Cattle", {"regulations": "cfr/2 cfr/3 cfr/4"}),
            **{f"cfr/{n}": (str(n), {}) for n in (1, 2, 3, 4, 9)},
        },
    )
    found = rolled(held)
    # Goats and Sheep are filed under one topic, so the second adds no regulation. Part 2 is also Cattle's.
    below = [["lcsh/cattle", "Cattle", 3, "v"], ["lcsh/goats", "Goats", 2, "v"]]
    assert found["lcsh/stock"] == found["lcsh/cud"] == below
    # Herds has just the regulations of Ruminants. The remaining ideas have no narrower leads.
    assert all(not found[f"lcsh/{name}"] for name in ("goats", "sheep", "cattle", "herds"))


def test_rollup_caps_direct_narrower_leads_and_excludes_wider_related_bridged_and_transitive_links(tmp_path):
    records = {
        "lcsh/law": ("Law", {"same": "fr-topic/law"}),
        "lcsh/top": ("Procedure", {"broader": "lcsh/law", "same": "fr-topic/top"}),
        "lcsh/mid": ("Hearings", {"broader": "lcsh/top", "same": "fr-topic/mid", "related": "lcsh/appeals"}),
        "lcsh/appeals": ("Appeals", {"same": "fr-topic/appeals"}),
        "lcsh/bridge": ("Cases", {"broader": "lcsh/mid"}),
        "lcsh/cases": ("Civil cases", {"broader": "lcsh/bridge", "same": "fr-topic/cases"}),
        "fr-topic/law": ("Law", {}),
        "fr-topic/top": ("Procedure", {"regulations": "cfr/1 cfr/2 cfr/3"}),
        "fr-topic/mid": ("Hearings", {"regulations": "cfr/7 cfr/8"}),
        "fr-topic/appeals": ("Appeals", {"regulations": "cfr/7"}),
        "fr-topic/cases": ("Civil cases", {"regulations": "cfr/8"}),
        **{f"cfr/{n}": (str(n), {}) for n in range(1, 9)},
    }
    for n in range(1, 7):
        records[f"lcsh/{n}"] = f"Kind {n}", {"broader": "lcsh/mid", "same": f"fr-topic/{n}"}
        records[f"fr-topic/{n}"] = f"Kind {n}", {"regulations": " ".join(f"cfr/{part}" for part in range(1, n + 1))}
    held = sample(tmp_path, records)
    kinds = [[f"lcsh/{n}", f"Kind {n}", n, "v"] for n in range(6, 0, -1)]
    found = rolled(held)
    assert found["lcsh/mid"] == kinds[:5]
    assert found["lcsh/top"] == [["lcsh/mid", "Hearings", 2, "v"]]
    assert found["lcsh/law"] == [["lcsh/top", "Procedure", 3, "v"]]
    del records["lcsh/6"], records["lcsh/5"], records["lcsh/3"]
    held = sample(tmp_path, records)
    # Leave room under the cap and show that all forbidden candidates are present in the graph and have rules.
    rows = described(held)
    mid = rows["lcsh/mid"]
    assert mid["w"] == [["lcsh/top", "Procedure"]]
    assert mid["s"] == [["lcsh/appeals", "Appeals"]]
    assert ["lcsh/cases", "Civil cases", "Cases"] in mid["v"]
    assert all(rows[f"lcsh/{key}"]["r"] > 0 for key in ("top", "appeals", "cases", "1"))
    found = rolled(held)
    assert found["lcsh/mid"] == [kinds[2], kinds[4], kinds[5]]
    assert found["lcsh/top"] == [["lcsh/mid", "Hearings", 2, "v"]]  # Kind 1 is a grandchild with different rules.
    assert found["lcsh/1"] == []


def test_no_count_of_an_ideas_own_regulations_moved_on_published_records():
    """Point EXPLORER_DATA at built data. Every idea keeps its count, and every row repeats its neighbor's."""
    if not (data := os.getenv("EXPLORER_DATA")) or not (Path(data) / MANIFEST_FILE).is_file():
        pytest.skip("Needs built explorer data")
    manifest = orjson.loads((Path(data) / MANIFEST_FILE).read_bytes())
    held = Held(Path(data) / manifest["version"], manifest)
    groups = group(held)
    parts = [frozenset(filed(held, members)) for members in groups]
    assert list(map(len, parts)) == [old_rule_count(held, members) for members in groups]
    at = {held.key(members[0][0]): n for n, members in enumerate(groups)}
    near = neighbors(held, groups)
    found = list(rollup(held, groups, near))
    assert len(groups) > 20_000 and any(found)
    for n, rows in enumerate(found):
        # No two rows, and no row and the idea itself, stand for the same regulations.
        assert len({parts[n], *(parts[at[key]] for key, *_ in rows)}) == len(rows) + 1 <= ideas.ROLLED + 1
        for key, name, count, letter in rows:
            m = at[key]
            assert letter == "v" and m in near[n]["v"] and near[n]["v"][m] is None
            assert name == held.name(groups[m][0][0]) and 0 < count == len(parts[m])
            assert any(
                how in ("", "same") and held.slug(i) == "fr-topic" and held.regulations(i) for i, how in groups[m]
            )
