import gzip
import random
import struct
import subprocess
from collections import deque
from itertools import pairwise
from pathlib import Path

import graph_csr_export as graph
import orjson
import pytest

# Same fixture as fastGraph.test.ts. Row 5 is intentionally disconnected.
IDEAS = [
    {"k": "a", "n": "Cacao", "w": [["b", "Plants", "Café"]], "s": [("c", "Cocoa")]},
    {"k": "b", "n": "Plants", "v": [("a", "Cacao", "Café"), ["d", "Chocolate"]]},
    {"k": "c", "n": "Cocoa", "w": [["e", "Food"]], "s": [["a", "Cacao"]]},
    {"k": "d", "n": "Chocolate", "w": [["b", "Plants"], ["e", "Food"]]},
    {"k": "e", "n": "Food", "v": [["c", "Cocoa"], ["d", "Chocolate"]]},
    {"k": "f", "n": "雪"},
]
OFFSETS = [0, 2, 4, 6, 8, 10, 10]
TARGETS = [1, 2, 0, 3, 4, 0, 1, 4, 2, 3]
META = [12, 2, 13, 1, 0, 2, 0, 0, 1, 1]
LABELS = {"keys": list("abcdef"), "names": [row["n"] for row in IDEAS], "via": ["Café"]}


def test_wire_bytes_and_gzip_round_trip(tmp_path):
    raw = graph.pack_ideas_csr(IDEAS)
    tail = orjson.dumps(LABELS)
    assert raw == struct.pack("<8s5I27II", b"RFGR0001", 1, 6, 10, 1, 0, *OFFSETS, *TARGETS, *META, len(tail)) + tail
    folder = tmp_path / "ideas"
    path = graph.write_ideas_csr(folder, IDEAS)
    assert path == folder / "graph.csr.bin"
    gz = path.read_bytes()
    assert gzip.decompress(gz) == raw
    assert graph.write_ideas_csr(folder, IDEAS).read_bytes() == gz
    assert graph.unpack_ideas_csr(graph.pack_ideas_csr([]))["offsets"].tolist() == [0]


@pytest.mark.parametrize("compact", [False, True])
def test_round_trip_preserves_indices_kinds_and_bridges(compact):
    raw = graph.pack_ideas_csr(IDEAS)
    csr = graph.unpack_ideas_csr(graph._compact(raw) if compact else raw)
    assert (csr["num_nodes"], csr["num_edges"], csr["num_via_strings"]) == (6, 10, 1)
    assert {k: csr[k] for k in LABELS} == LABELS
    assert csr["offsets"].tolist() == OFFSETS
    assert csr["targets"].tolist() == TARGETS
    assert csr["edge_meta"].tolist() == META
    assert graph.shortest_path_csr(csr, 0, 3) == [(0, -1, None), (1, 0, "Café"), (3, 1, None)]
    assert graph.shortest_path_csr(csr, 3, 0) == [(3, -1, None), (1, 0, None), (0, 1, "Café")]
    assert graph.shortest_path_csr(csr, 0, 3, allow_derived=False) == [
        (0, -1, None),
        (2, 2, None),
        (4, 0, None),
        (3, 1, None),
    ]
    assert graph.shortest_path_csr(csr, 0, 3, max_hops=2, allow_derived=False) is None
    assert graph.shortest_path_csr(csr, 5, 5, max_hops=0) == [(5, -1, None)]
    assert graph.shortest_path_csr(csr, 5, 0) is None
    with pytest.raises(IndexError):
        graph.shortest_path_csr(csr, -1, 2)
    with pytest.raises(ValueError):
        graph.shortest_path_csr(csr, 2, 2, max_hops=-1)


def test_budget_never_drops_edges_or_overwrites_a_working_graph(tmp_path, monkeypatch):
    assert graph._MAX_BYTES == 420_000
    # Many reciprocal edges make the short form smaller even on this tiny test.
    rows = [{"k": str(i), "n": str(i)} for i in range(120)]
    for i, row in enumerate(rows):
        row["s"] = [[r["k"], r["n"]] for j, r in enumerate(rows) if i != j and (i * j) % 7 == 1]
    raw = graph.pack_ideas_csr(rows)
    monkeypatch.setattr(graph, "_MAX_BYTES", len(gzip.compress(raw, 9, mtime=0)))
    path = graph.write_ideas_csr(tmp_path, rows)
    gz = path.read_bytes()
    assert len(gz) < graph._MAX_BYTES
    assert gzip.decompress(gz) == graph._compact(raw)
    monkeypatch.setattr(graph, "_MAX_BYTES", 1)
    with pytest.raises(ValueError, match="budget"):
        graph.write_ideas_csr(tmp_path, rows)
    with pytest.raises(ValueError, match="losslessly"):
        graph.write_ideas_csr(tmp_path, [*IDEAS[:-1], {**IDEAS[-1], "s": [["a", "Cacao"]]}])
    assert path.read_bytes() == gz


# Each row lists destination indices. (index, word) overrides the direct w
# edge. 12/13 are derived w/v edges, while 2 is an ordinary sideways link.
TIES = {
    "direct beats a cheaper bridge": ([[(1, 12), (2, 2)], [3], [3, 4, 5], [], [], []], [0, 2, 3]),
    "avoid a hub": ([[1, 2], [3, 4, 5], [3], [], [], []], [0, 2, 3]),
    # Degrees (1, 3) beat (4, 1) unless the meeting node is charged twice.
    "meeting counted once": ([[1, 2], [3], [4, 6, 7, 8], [5, 6, 7], [5], [], [], [], []], [0, 1, 3, 5]),
    "reverse meeting counted once": ([[1, 2, 9], [3, 6, 7], [4], [5], [5, 6, 7, 8], [], [], [], [], []], [0, 1, 3, 5]),
    "later forward parent": ([[1, 2], [(3, 13)], [3], [4], [5], [], [5]], [0, 2, 3, 4, 5]),
    "later reverse parent": ([[1, 2, 3], [4], [], [], [(5, 12), 6], [7], [7], []], [0, 1, 4, 6, 7]),
    "cheaper prefix at merge": ([[1, 2], [3, 7, 8], [3], [4], [5], [], [5], [], []], [0, 2, 3, 4, 5]),
    "cheaper suffix at merge": ([[1, 2, 3], [4], [], [], [5, 6], [7, 8, 9], [7], [], [], []], [0, 1, 4, 6, 7]),
    "full prefix at crossing": ([[2, 1], [4], [3], [5], [6], [7], [7], []], [0, 1, 4, 6, 7]),
    "full prefix at merge": ([[2, 1], [4], [3], [5], [5], [6], [7], [], [7]], [0, 1, 4, 5, 6, 7]),
    "suffix at merge": ([[1, 2, 3], [4], [], [], [5, 6], [8], [7], [9], [9], []], [0, 1, 4, 5, 8, 9]),
    "mixed incoming kinds": ([[2, 1], [(3, 2)], [3], []], [0, 1, 3]),
    # Both products of (2 + degree) are 75. Per-node floors give 6378 vs 6377.
    "floor before summing": (
        [[1, 2], [3], [4, 6, 7], [5, *range(6, 28)], [5, *range(6, 18)], *[[] for _ in range(23)]],
        [0, 2, 4, 5],
    ),
}
TWO_BRIDGES = [[(1, 12), (2, 12)], [(3, 13)], [(3, 2)], []]


def pack_links(links):
    rows = [{"k": str(i), "n": str(i)} for i in range(len(links))]
    for row, destinations in zip(rows, links, strict=True):
        for entry in destinations:
            dest, word = (entry, 0) if isinstance(entry, int) else entry
            link = [str(dest), str(dest)] + (["Bridge"] if word & 4 else [])
            row.setdefault("wvs"[word & 3], []).append(link)
    return graph.pack_ideas_csr(rows)


@pytest.mark.parametrize(("links", "expected"), TIES.values(), ids=TIES)
def test_best_shortest_path(links, expected):
    csr = graph.unpack_ideas_csr(pack_links(links))
    path = graph.shortest_path_csr(csr, 0, expected[-1], max_hops=len(expected) - 1)
    assert [index for index, _, _ in path] == expected
    assert all(via is None for _, _, via in path)
    assert graph.shortest_path_csr(csr, 0, expected[-1], allow_derived=False) == path


def test_one_bridge_beats_two_even_when_both_routes_need_a_bridge():
    csr = graph.unpack_ideas_csr(pack_links(TWO_BRIDGES))
    assert graph.shortest_path_csr(csr, 0, 3) == [(0, -1, None), (2, 0, "Bridge"), (3, 2, None)]
    assert graph.shortest_path_csr(csr, 0, 3, allow_derived=False) is None


def test_python_and_browser_agree_on_every_step_in_both_modes():
    # One Node process reads the actual Python bytes. Compare all directions,
    # including unreachable nodes, zero-hop routes, kind and via metadata.
    blobs = [pack_links(links) for links, _ in TIES.values()]
    raw = graph.pack_ideas_csr(IDEAS)
    blobs.extend([pack_links(TWO_BRIDGES), raw, graph._compact(raw)])
    expected = []
    for blob in blobs:
        csr = graph.unpack_ideas_csr(blob)
        indices = range(csr["num_nodes"])
        for allow in (True, False):
            for a in indices:
                for b in indices:
                    path = graph.shortest_path_csr(csr, a, b, allow_derived=allow)
                    expected.append([list(step) for step in path] if path else None)
    script = """
        import { readFileSync } from 'node:fs';
        import { parseIdeasCsr } from './src/fastGraph.ts';
        const actual = [];
        for (const bytes of JSON.parse(readFileSync(0, 'utf8'))) {
          const g = parseIdeasCsr(Uint8Array.from(bytes));
          for (const allowDerived of [true, false]) {
            for (let a = 0; a < g.numNodes; a++) for (let b = 0; b < g.numNodes; b++) {
              const path = g.shortestPath(a, b, { allowDerived });
              actual.push(path?.map(s => [s.index, s.kind === null ? -1 : 'wvs'.indexOf(s.kind), s.via ?? null]) ?? null);
            }
          }
        }
        process.stdout.write(JSON.stringify(actual));
    """
    result = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        cwd=Path(__file__).resolve().parents[1] / "app",
        input=orjson.dumps([list(blob) for blob in blobs]),
        capture_output=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr
    assert orjson.loads(result.stdout) == expected


def naive_distances(links, start, allow):
    queue, distances = deque([start]), {start: 0}
    while queue:
        source = queue.popleft()
        for dest, (_, via) in links[source].items():
            if dest not in distances and (allow or via is None):
                distances[dest] = distances[source] + 1
                queue.append(dest)
    return distances


def test_directed_bidirectional_search_agrees_with_naive_bfs_at_each_cutoff():
    # One-way arcs, cycles, repeated via names, competing paths and an empty row.
    rng = random.Random(912)
    rows = [{"k": str(i), "n": str(i)} for i in range(30)]
    links = [{} for _ in rows]
    for i, row in enumerate(rows[:-1]):
        for dest in rng.sample(range(len(rows)), rng.randrange(1, 7)):
            kind = rng.randrange(3)
            via = rng.choice([None, None, "Intermediate", "橋"])
            links[i][dest] = kind, via
            row.setdefault("wvs"[kind], []).append([str(dest), str(dest)] + ([via] if via else []))
    csr = graph.unpack_ideas_csr(graph.pack_ideas_csr(rows))
    for allow in (True, False):
        for start in range(len(rows)):
            distances = naive_distances(links, start, allow)
            for goal in range(len(rows)):
                for limit in (0, 1, 3, 12):
                    path = graph.shortest_path_csr(csr, start, goal, max_hops=limit, allow_derived=allow)
                    if distances.get(goal, limit + 1) > limit:
                        assert path is None
                        continue
                    assert path[0] == (start, -1, None) and path[-1][0] == goal
                    assert len(path) == distances[goal] + 1
                    for (src, _, _), (dest, kind, via) in pairwise(path):
                        assert links[src][dest] == (kind, via)
                        assert allow or via is None


def test_every_truncation_and_trailing_data_fail_closed():
    raw = graph.pack_ideas_csr(IDEAS)
    for data in (raw, graph._compact(raw)):
        for size in range(len(data)):
            with pytest.raises(ValueError):
                graph.unpack_ideas_csr(data[:size])
        with pytest.raises(ValueError):
            graph.unpack_ideas_csr(data + b"\x00")


@pytest.mark.parametrize(
    ("at", "value"),
    [
        (0, 0),
        (8, 2),
        (12, 0xFFFFFFFF),
        (16, 9),
        (20, 0),
        (24, 1),  # header
        (28, 1),
        (36, 1),
        (52, 9),
        (56, 6),  # first offset, decrease, sentinel, target
        (96, 3),
        (96, 4),
        (96, 8),
        (96, 20),
        (136, 0),  # kind, flag, bridge IDs, byte length
    ],
)
def test_bad_words_fail_closed(at, value):
    data = bytearray(graph.pack_ideas_csr(IDEAS))
    struct.pack_into("<I", data, at, value)
    with pytest.raises(ValueError):
        graph.unpack_ideas_csr(bytes(data))


def test_corrupt_compact_degrees_and_noncanonical_edges_fail_closed():
    raw = graph._compact(graph.pack_ideas_csr(IDEAS))
    for pos, value in [(28, 3), (40, 6), (40, 0), (50, 1), (50, 3)]:
        data = bytearray(raw)
        struct.pack_into("<H", data, pos, value)
        with pytest.raises(ValueError):
            graph.unpack_ideas_csr(bytes(data))


@pytest.mark.parametrize(
    "tail",
    [
        b"\xff",
        b"\xef\xbb\xbf" + orjson.dumps(LABELS),
        b"[]",
        b"{}",
        *(
            orjson.dumps(LABELS | change)
            for change in [{"keys": ["a"] * 6}, {"names": [1] * 6}, {"via": []}, {"keys": "abcdef"}, {"extra": True}]
        ),
    ],
)
def test_corrupt_label_tables_fail_closed(tail):
    data = graph.pack_ideas_csr(IDEAS)[:136] + struct.pack("<I", len(tail)) + tail
    with pytest.raises(ValueError):
        graph.unpack_ideas_csr(data)


def test_inconsistent_source_rows_fail_closed():
    with pytest.raises(ValueError, match="Duplicate"):
        graph.pack_ideas_csr(IDEAS * 2)
    for link in [["missing", "Plants"], ["b", "Different"], ["b"], ["b", "Plants", ""], ["b", "Plants", "x", "y"]]:
        with pytest.raises(ValueError):
            graph.pack_ideas_csr([{**IDEAS[0], "w": [link]}, *IDEAS[1:]])
