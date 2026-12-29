"""The Explorer's Ideas graph, in describe() order. No index depends on a label sort.

RFGR0001 is little endian. After the header come u32 row offsets (with sentinel),
targets, edge metadata, and a byte-counted UTF-8 JSON object. A step describes the
edge INTO its node. Bits 0..1 select w/v/s, bit 2 marks a bridge, and bits 3..31
index the bridge name (one-based). Empty rows have equal consecutive offsets.

For large symmetric graphs RFGC0001 is a lossless transport for RFGR0001. It
stores each wider link and each sideways pair once (lower index first), as u16
degrees, targets, and metadata. Its header counts stored links. Expansion restores
the omitted links and the original row order before either reader runs a query.
"""

import gzip
import math
from pathlib import Path
from struct import Struct
from tempfile import TemporaryDirectory

import numpy as np
import orjson

_HEADER = Struct("<8s5I")
_LENGTH = Struct("<I")
_MAGIC = b"RFGR0001"
_COMPACT = b"RFGC0001"
_MAX_BYTES = 420_000
_KINDS = "wvs"


def _strings(values, count, field):
    if not isinstance(values, list) or len(values) != count or not all(isinstance(s, str) and s for s in values):
        raise ValueError(f"Invalid {field} in Ideas graph")
    if field != "names" and len(set(values)) != count:
        raise ValueError(f"Duplicate {field} in Ideas graph")


def pack_ideas_csr(ideas_list, *, compact=False) -> bytes:
    """Pack directed edges. Compact transport requires exact reciprocal links."""
    keys = [idea["k"] for idea in ideas_list]
    names = [idea["n"] for idea in ideas_list]
    count = len(keys)
    _strings(keys, count, "keys")
    _strings(names, count, "names")
    index = {key: n for n, key in enumerate(keys)}
    via = {}
    offsets, targets, meta = [0], [], []
    for idea in ideas_list:
        for kind, letter in enumerate(_KINDS):
            for link in idea.get(letter, ()):
                if not isinstance(link, (list, tuple)) or len(link) not in (2, 3):
                    raise ValueError("Expected [key, name] or [key, name, via]")
                key, name = link[:2]
                if not isinstance(key, str) or key not in index or names[index[key]] != name:
                    raise ValueError(f"Unknown or inconsistent Idea neighbor {key!r}")
                word = kind
                if len(link) == 3:
                    bridge = link[2]
                    if not isinstance(bridge, str) or not bridge:
                        raise ValueError("Invalid via name")
                    word |= 4 | (via.setdefault(bridge, len(via) + 1) << 3)
                targets.append(index[key])
                meta.append(word)
        offsets.append(len(targets))

    tail = orjson.dumps({"keys": keys, "names": names, "via": list(via)})
    blob = b"".join(
        (
            _HEADER.pack(_MAGIC, 1, count, len(targets), len(via), 0),
            np.asarray(offsets, dtype="<u4").tobytes(),
            np.asarray(targets, dtype="<u4").tobytes(),
            np.asarray(meta, dtype="<u4").tobytes(),
            _LENGTH.pack(len(tail)),
            tail,
        )
    )
    return _compact(blob) if compact else blob


def _expand(degrees, targets, meta):
    """Recreate w/v/s groups in one pass over links, in ascending source order."""
    rows = [([], [], []) for _ in degrees]
    e = 0
    for source, degree in enumerate(degrees):
        for _ in range(degree):
            dest, word = int(targets[e]), int(meta[e])
            kind = word & 3
            if dest == source or kind == 1 or (kind == 2 and dest < source):
                raise ValueError("Invalid compact Idea link")
            rows[source][kind].append((dest, word))
            reverse = word | 1 if kind == 0 else word
            rows[dest][reverse & 3].append((source, reverse))
            e += 1
    offsets, out, words = [0], [], []
    for groups in rows:
        for group in groups:
            for dest, word in group:
                out.append(dest)
                words.append(word)
        offsets.append(len(out))
    return tuple(np.asarray(a, dtype="<u4") for a in (offsets, out, words))


def _columns(blob, count, edges, compact):
    width = 2 if compact else 4
    size = count if compact else count + 1
    end = _HEADER.size + width * (size + 2 * edges)
    if end + 4 > len(blob) or _LENGTH.unpack_from(blob, end)[0] != len(blob) - end - 4:
        raise ValueError("Invalid Ideas byte length")
    words = np.frombuffer(blob, f"<u{width}", count=size + 2 * edges, offset=_HEADER.size)
    return words[:size], words[size : size + edges], words[size + edges :], end


def _compact(blob):
    """Only use the short form if expanding it reproduces every original byte."""
    _, _, count, edges, bridges, _ = _HEADER.unpack_from(blob)
    offsets, targets, meta, end = _columns(blob, count, edges, False)
    sources = np.repeat(np.arange(count), np.diff(offsets))
    kinds = meta & 3
    keep = (kinds == 0) | ((kinds == 2) & (sources < targets))
    degrees = np.bincount(sources[keep], minlength=count)
    columns = degrees, targets[keep], meta[keep]
    if count > 65536 or any(col.max(initial=0) > 65535 for col in columns):
        raise ValueError("Ideas graph exceeds compact field widths")
    restored = b"".join(col.tobytes() for col in _expand(*columns))
    if restored != blob[_HEADER.size : end]:
        raise ValueError("Ideas graph cannot be compacted losslessly")
    header = _HEADER.pack(_COMPACT, 1, count, int(keep.sum()), bridges, 0)
    return header + b"".join(col.astype("<u2").tobytes() for col in columns) + blob[end:]


def unpack_ideas_csr(blob: bytes) -> dict:
    """Check all lengths before allocating by header counts or indexing any row."""
    if len(blob) < _HEADER.size:
        raise ValueError("Truncated Ideas header")
    magic, version, count, edges, bridges, reserved = _HEADER.unpack_from(blob)
    if magic not in (_MAGIC, _COMPACT) or version != 1 or reserved or bridges > edges:
        raise ValueError("Invalid Ideas header")
    compact = magic == _COMPACT
    if compact and (count > 65536 or bridges > 8191):
        raise ValueError("Invalid compact Ideas header")
    offsets, targets, meta, end = _columns(blob, count, edges, compact)
    if np.any(targets >= count):
        raise ValueError("Invalid Idea target")
    if np.any((meta & 3) == 3) or np.any((meta >> 3) > bridges) or np.any(((meta & 4) != 0) != (meta >= 8)):
        raise ValueError("Invalid Ideas edge metadata")

    if compact:
        if offsets.sum() != edges:
            raise ValueError("Invalid compact Ideas degrees")
        offsets, targets, meta = _expand(offsets, targets, meta)
        edges *= 2
    if offsets[0] != 0 or offsets[-1] != edges or np.any(offsets[:-1] > offsets[1:]):
        raise ValueError("Invalid Ideas row offsets")

    labels = orjson.loads(blob[end + 4 :])
    if not isinstance(labels, dict) or labels.keys() != {"keys", "names", "via"}:
        raise ValueError("Invalid Ideas label table")
    for field, size in (("keys", count), ("names", count), ("via", bridges)):
        _strings(labels[field], size, field)

    # Retain the original edge word when walking backwards, including its direction.
    incoming = [[] for _ in range(count)]
    for source in range(count):
        for e in range(offsets[source], offsets[source + 1]):
            incoming[targets[e]].append((source, int(meta[e])))
    return {
        "num_nodes": count,
        "num_edges": edges,
        "num_via_strings": bridges,
        "offsets": offsets,
        "targets": targets,
        "edge_meta": meta,
        "incoming": incoming,
        "node_cost": [math.floor(math.log2(2 + int(deg)) * 1024) for deg in np.diff(offsets)],
        **labels,
    }


def check_graph_size(size: int) -> None:
    if size > _MAX_BYTES:
        raise ValueError(f"Ideas graph exceeds the download budget ({size} bytes)")


def write_ideas_csr(ideas_dir: Path, ideas_list) -> Path:
    """Write deterministic gzip beside the Idea shards."""
    blob = pack_ideas_csr(ideas_list)
    data = gzip.compress(blob, 9, mtime=0)
    if len(data) >= _MAX_BYTES:
        data = gzip.compress(_compact(blob), 9, mtime=0)
        check_graph_size(len(data))
    path = ideas_dir / "graph.csr.bin"
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=ideas_dir) as staging:
        pending = Path(staging) / path.name
        pending.write_bytes(data)
        pending.replace(path)
    return path


def shortest_path_csr(
    csr, start: int, goal: int, *, max_hops: int = 12, allow_derived: bool = True
) -> list[tuple[int, int, str | None]] | None:
    """Return (index, incoming kind, via) steps, starting with (start, -1, None).

    Among shortest routes minimize bridges, then the integer degree cost of
    intermediate nodes, then the full sequence of Idea indices from start to goal.
    """
    if not 0 <= start < csr["num_nodes"] or not 0 <= goal < csr["num_nodes"]:
        raise IndexError("Idea index out of bounds")
    if max_hops < 0:
        raise ValueError("Negative hop limit")
    offsets, targets, meta = csr["offsets"], csr["targets"], csr["edge_meta"]

    def outgoing(n):
        for e in range(offsets[n], offsets[n + 1]):
            yield int(targets[e]), int(meta[e])

    def step(n, word):
        return n, word & 3, csr["via"][(word >> 3) - 1] if word & 4 else None

    first = (start, -1, None)
    if start == goal:
        return [first]

    # The two search trees stay disjoint. Parents on the goal side point
    # toward the goal, but always carry the original forward edge word.
    parent = {start: (start, 0), goal: (goal, 0)}

    def earlier_prefix(a, b):
        # Equal-depth prefixes first differ just below their common ancestor.
        while parent[a][0] != parent[b][0]:
            a, b = parent[a][0], parent[b][0]
        return a < b

    def route(a, b, crossing):
        steps = []
        while a != start:
            prev, word = parent[a]
            steps.append(step(a, word))
            a = prev
        steps.append(first)
        steps.reverse()
        steps.append(step(b, crossing))
        while b != goal:
            b, word = parent[b]
            steps.append(step(b, word))
        return steps

    # A partial route pays for each node it enters, excluding its root.
    # Joining across an edge therefore charges each intermediate exactly once.
    left, right = {start: (0, 0)}, {goal: (0, 0)}
    closed = set()
    for _ in range(max_hops):
        if not left or not right:
            break
        forward = len(left) <= len(right)
        frontier, other = (left, right) if forward else (right, left)
        closed.update(frontier)
        following = {}
        best = None
        for here, (bridges, cost) in frontier.items():
            links = outgoing(here) if forward else csr["incoming"][here]
            for there, word in links:
                derived = (word >> 2) & 1
                if there in closed or (derived and not allow_derived):
                    continue
                if there in other:
                    extra, rest = other[there]
                    score = bridges + derived + extra, cost + rest
                    a, b = (here, there) if forward else (there, here)
                    if best is not None:
                        prior, best_a, best_b, _ = best
                        if score > prior:
                            continue
                        if score == prior and not (earlier_prefix(a, best_a) if a != best_a else b < best_b):
                            continue
                    best = score, a, b, word
                    continue

                score = bridges + derived, cost + csr["node_cost"][there]
                previous = following.get(there)
                if previous == score:
                    old = parent[there][0]
                    # In reverse the next hop is the first possible difference.
                    if not (earlier_prefix(here, old) if forward else here < old):
                        continue
                elif previous is not None and previous < score:
                    continue
                following[there] = score
                parent[there] = here, word

        if best is not None:
            return route(*best[1:])
        if forward:
            left = following
        else:
            right = following
    return None
