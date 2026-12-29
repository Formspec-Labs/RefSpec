"""FAO evidence, exact joins and the repaired Idea hierarchy."""

import gzip
import os
import sys
from hashlib import sha256
from pathlib import Path

import agrovoc_links as links
import orjson
import pytest
from graph_csr_export import unpack_ideas_csr
from test_ideas import described, sample

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools"))
import extract_agrovoc_skos_evidence as extract


def test_wrong_archive_stops_before_parsing_or_writing(tmp_path):
    archive = tmp_path / "agrovoc.zip"
    archive.write_bytes(b"wrong publisher bytes")
    with pytest.raises(ValueError, match="Wrong SHA-256 for .*agrovoc.zip"):
        extract.extract(archive, tmp_path / "absent.parquet", tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_held_resources_and_exported_rows_are_pinned(tmp_path, monkeypatch):
    resources = tmp_path / "resources.parquet"
    resources.write_bytes(b"other snapshot")
    with pytest.raises(ValueError, match="Wrong SHA-256"):
        extract.held_keys(resources, set())
    assert sum(file.stat().st_size for file in links.EVIDENCE.iterdir() if file.is_file()) < 2_000_000
    for path in links.AGROVOC_EVIDENCE_FILES:
        assert list(links.rows(path.name))
    monkeypatch.setattr(links, "EVIDENCE", tmp_path)
    name = "agrovoc-related.tsv"
    (tmp_path / name).write_text("subject\tpredicate\tobject\nc_1\tfake\tc_2\n")
    with pytest.raises(ValueError, match="Wrong SHA-256"):
        list(links.rows(name))


def test_only_typed_concepts_and_declared_agrontology_paths_to_related():
    fao = "http://aims.fao.org/aos/agrovoc/"
    agr = "http://aims.fao.org/aos/agrontology#"
    skos = "http://www.w3.org/2004/02/skos/core#"
    rdf = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
    sub = "http://www.w3.org/2000/01/rdf-schema#subPropertyOf"
    beans, food, unknown = (fao + key for key in ("c_1", "c_2", "c_3"))
    rogue = "https://example.org/agrontology#produces"
    triples = [
        (beans, rdf + "type", skos + "Concept"),
        (food, rdf + "type", skos + "Concept"),
        (beans, skos + "related", food),
        (food, agr + "isMadeFrom", beans),
        (food, agr + "undeclared", beans),
        (food, agr + "cycle", beans),
        (food, skos + "relatedMatch", beans),
        (food, skos + "broader", beans),
        (food, rogue, beans),
        (food, skos + "related", unknown),
        (food, agr + "crossNamespace", beans),
        (rogue, sub, skos + "related"),
        (agr + "crossNamespace", sub, rogue),
        (agr + "cycle", sub, agr + "cycle"),
        (agr + "isMadeFrom", sub, agr + "causativeRelationship"),
        (agr + "causativeRelationship", sub, skos + "related"),
        (beans, skos + "exactMatch", "https://example.org/held"),
        (food, skos + "closeMatch", "https://example.org/held"),
        (food, skos + "definition", fao + "xDef_1"),
    ]
    lines = [f"<{a}> <{p}> <{b}> .\n".encode() for a, p, b in triples]
    lines += [
        f'<{fao}xDef_1> <{rdf}value> "Hot\\nchocolate"@en .\n'.encode(),
        f'<{fao}xDef_1> <{rdf}value> "Chocolat"@fr .\n'.encode(),
        f'<{food}> <{skos}scopeNote> "See also cocoa."@en .\n'.encode(),
    ]
    result = extract.read_dump(lines)
    held = {"https://example.org/held": "nalt/1", food: "agrovoc/c_2"}
    tables = extract.tables(*result, held)
    assert tables["agrovoc-related.tsv"][1] == {("c_1", "related", "c_2"), ("c_2", "isMadeFrom", "c_1")}
    assert tables["agrovoc-bridges.tsv"][1] == {("c_1", "nalt/1")}
    assert not tables["agrovoc-definitions.tsv"][1]
    wrong_namespace = {"https://other.org/held": "nalt/1", food: "agrovoc/c_2"}
    assert not extract.tables(*result, wrong_namespace)["agrovoc-related.tsv"][1]
    lines.append(f"<{food}> <{skos}exactMatch> <http://id.loc.gov/authorities/subjects/sh2> .\n".encode())
    held["http://id.loc.gov/authorities/subjects/sh2"] = "lcsh/sh2"
    direct = extract.tables(*extract.read_dump(reversed(lines)), held)
    assert direct["agrovoc-definitions.tsv"][1] == {
        ("c_2", "definition", "xDef_1", "Hot chocolate"),
        ("c_2", "scopeNote", "c_2", "See also cocoa."),
    }


CHOCOLATE = "lcsh/sh85024603"


def test_cacao_needs_both_exact_joins_to_reach_chocolate_in_two_steps(tmp_path):
    cacao, beans = "lcsh/sh85018593", "lcsh/sh86006278"
    # Give the bean heading a place in this fixture even though it has no published Idea.
    records = {
        cacao: ("Cacao", {"same": "fr-topic/a", "close": "gnd/4163032-4"}),
        beans: ("Cacao beans", {"same": "fr-topic/b", "close": "nalt/20754"}),
        CHOCOLATE: ("Chocolate", {"same": "fr-topic/c agrovoc/c_1582"}),
        "gnd/4163032-4": ("Kakaobaum", {}),
        "nalt/20754": ("cocoa beans", {}),
        "agrovoc/c_1582": ("chocolate", {}),
        **{f"fr-topic/{k}": (k, {}) for k in "abc"},
    }
    assert not any("s" in row for row in described(sample(tmp_path, records)).values())
    for key in (beans, cacao):
        matches = records[key][1]
        matches["same"] += " " + matches.pop("close")
        result = described(sample(tmp_path, records))
        assert result[CHOCOLATE]["s"] == [[beans, "Cacao beans"]]
        assert ("s" in result[cacao]) == (key == cacao)
    assert result[cacao]["s"] == [[beans, "Cacao beans"]]


@pytest.mark.parametrize("via", ["agrovoc/c_1711", "nalt/20754", "gnd/4307580-0"])
def test_only_exact_paths_add_reciprocal_links(tmp_path, via):
    # Plant an exact match to the beans in a small site. The real LC mappings are close.
    records = {
        CHOCOLATE: ("Chocolate", {"same": "fr-topic/a"}),
        "lcsh/beans": ("Cocoa beans", {"same": f"fr-topic/b {via}"}),
        "fr-topic/a": ("A", {}),
        "fr-topic/b": ("B", {}),
        "agrovoc/c_1582": ("chocolate", {}),
        via: ("beans", {}),
    }
    result = described(sample(tmp_path, records))
    assert result[CHOCOLATE]["s"] == [["lcsh/beans", "Cocoa beans"]]
    assert result["lcsh/beans"]["s"] == [[CHOCOLATE, "Chocolate"]]
    records["lcsh/beans"] = ("beans", {"same": "fr-topic/b", "close": via})
    assert "s" not in described(sample(tmp_path, records))[CHOCOLATE]


def test_ambiguous_absent_and_excluded_endpoints_supply_no_links(tmp_path):
    records = {
        CHOCOLATE: ("Chocolate", {"same": "fr-topic/a"}),
        "fr-topic/a": ("A", {}),
        "agrovoc/unknown": ("Chocolate", {}),
        "nalt/20754": ("Cocoa beans", {}),
        "lcsh/a": ("First", {"same": "fr-topic/b nalt/20754"}),
        "lcsh/b": ("Second", {"same": "fr-topic/b nalt/20754"}),
        "fr-topic/b": ("B", {}),
    }
    assert "s" not in described(sample(tmp_path, records))[CHOCOLATE]
    del records["lcsh/b"], records["agrovoc/unknown"]
    held = sample(tmp_path, records)
    result = described(held)
    assert "s" not in result[CHOCOLATE]
    links.add_definitions(held, list(result.values()))
    assert "d" not in result[CHOCOLATE]
    del records["lcsh/a"], records["nalt/20754"]
    records["agrovoc/c_1582"] = ("chocolate", {})
    held = sample(tmp_path, records)
    result = described(held)
    assert "s" not in result[CHOCOLATE]
    links.add_definitions(held, list(result.values()))
    text, source, credit = result[CHOCOLATE]["d"]
    assert text.startswith("Chocolate is produced from cocoa nibs")
    assert source == held.number["agrovoc"] and credit == "AGROVOC c_1582, CC BY 4.0"
    original = result[CHOCOLATE]["d"] = ["Primary definition", 0]
    links.add_definitions(held, list(result.values()))
    assert result[CHOCOLATE]["d"] == original


def test_scope_conflicts_remain_evidence_only(tmp_path):
    records = {
        CHOCOLATE: ("Chocolate", {"same": "fr-topic/a"}),
        "lcsh/sh85133722": ("Tempering", {"same": "fr-topic/b nalt/25532"}),
        "lcsh/sh2002000839": ("Guanylate cyclase", {"same": "fr-topic/c agrovoc/c_29483"}),
        "nalt/25532": ("tempering", {}),
        "agrovoc/c_29483": ("adenylate cyclase", {}),
        **{f"fr-topic/{k}": (k, {}) for k in "abc"},
    }
    held = sample(tmp_path, records)
    result = described(held)
    links.add_definitions(held, list(result.values()))
    assert ["c_1582", "usesProcess", "c_28588"] in links.rows("agrovoc-related.tsv")
    assert "s" not in result[CHOCOLATE]
    assert "d" not in result["lcsh/sh2002000839"]


def test_existing_specific_association_prevents_only_the_broad_shortcut(tmp_path):
    records = {
        "lcsh/grain": ("Grain", {"same": "fr-topic/a eurovoc/5360"}),
        "lcsh/drinks": ("Alcoholic beverages", {"same": "fr-topic/b nalt/6109"}),
        "lcsh/barley": ("Barley", {"same": "fr-topic/c", "broader": "lcsh/grain", "related": "lcsh/malt"}),
        "lcsh/malt": ("Malt", {"same": "fr-topic/d", "broader": "lcsh/beer"}),
        "lcsh/beer": ("Beer", {"same": "fr-topic/e", "broader": "lcsh/drinks"}),
        "eurovoc/5360": ("cereals", {}),
        "nalt/6109": ("alcoholic beverages", {}),
        "agrovoc/other": ("other", {}),
        **{f"fr-topic/{k}": (k, {}) for k in "abcde"},
    }
    result = described(sample(tmp_path, records))
    assert "s" not in result["lcsh/grain"] and "s" not in result["lcsh/drinks"]
    assert result["lcsh/malt"]["s"] == [["lcsh/barley", "Barley"]]
    del records["lcsh/barley"][1]["related"]
    assert described(sample(tmp_path, records))["lcsh/grain"]["s"] == [["lcsh/drinks", "Alcoholic beverages"]]


def old_related(parents, related):
    """Original neighbors() check from e9754cc19, before the transitive S27 guard."""
    result = [{"w": {}, "v": {}, "s": {}} for _ in parents]
    for child, above in enumerate(parents):
        for parent in sorted(above):
            via = above[parent][1]
            result[child]["w"][parent] = result[parent]["v"][child] = via
    for n, others in enumerate(related):
        result[n]["s"] = dict.fromkeys(sorted(others - result[n]["w"].keys() - result[n]["v"].keys()))
    return [set(row["s"]) for row in result]


def test_s27_removes_only_ancestor_pairs_from_both_sides(tmp_path):
    held = sample(tmp_path, {"lcsh/a": ("A", {})})
    # The last node shares a parent with node 0. Every possible pair starts related.
    parents = [dict.fromkeys(row, (0, None)) for row in ([1, 2], [3], [3], [4], [], [1])]
    related = [set(range(6)) - {n} for n in range(6)]
    old = old_related(parents, related)
    links.reconcile_related(held, [], parents, related)
    removed = {(a, b) for a, row in enumerate(old) for b in row - related[a] if a < b}
    assert removed == {(0, 3), (0, 4), (1, 4), (2, 4), (3, 5), (4, 5)}
    assert related == [{5}, {2}, {1, 5}, set(), set(), {0, 2}]


def test_s27_applies_to_fao_after_cycle_repair(tmp_path):
    records = {
        CHOCOLATE: ("Chocolate", {"same": "fr-topic/a", "broader": "lcsh/m"}),
        "lcsh/m": ("Middle", {"same": "fr-topic/b", "broader": "lcsh/beans"}),
        "lcsh/beans": ("Beans", {"same": "fr-topic/c agrovoc/c_1711"}),
        "agrovoc/c_1711": ("Cocoa beans", {}),
        "fr-topic/a": ("A", {}),
        "fr-topic/b": ("B", {}),
        "fr-topic/c": ("C", {"broader": "fr-topic/a"}),
    }
    result = described(sample(tmp_path, records))
    assert result[CHOCOLATE]["w"] == [["lcsh/m", "Middle"]]
    assert result["lcsh/m"]["w"] == [["lcsh/beans", "Beans"]]
    assert "w" not in result["lcsh/beans"] and not any("s" in row for row in result.values())


def test_published_s27_divergences(tmp_path):
    """Freeze every intentional removal from origin/gh-pages at ff25d91bd."""
    data = os.getenv("EXPLORER_HISTORY") or os.getenv("EXPLORER_DATA", "")
    path = Path(data) / "3fb932f09c3c/ideas-d8f50c28/graph.bin"
    if not path.is_file():
        pytest.skip("Needs the original 2026-12-28 Ideas graph")
    graph = unpack_ideas_csr(gzip.decompress(path.read_bytes()))
    parents = [{int(n): (0, None) for n, word in row if word & 3 == 1} for row in graph["incoming"]]
    related = [{int(n) for n, word in row if word & 3 == 2} for row in graph["incoming"]]
    old = old_related(parents, related)
    links.reconcile_related(sample(tmp_path, {"lcsh/a": ("A", {})}), [], parents, related)
    keys = graph["keys"]
    assert all(row <= old[i] and all(i in related[j] for j in row) for i, row in enumerate(related))
    removed = sorted(tuple(sorted((keys[i], keys[j]))) for i, row in enumerate(old) for j in row - related[i] if i < j)
    assert len(removed) == 164
    assert (
        sha256(orjson.dumps(removed)).hexdigest() == "a7ce3ed5125bde78aa3d5d3b46522ead78a1dd57c10c5f95fb2bf774c2ff0ddc"
    )
