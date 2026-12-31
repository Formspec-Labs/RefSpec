"""Rank the records and write the files the explorer reads."""

import gzip
import re
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from heapq import nsmallest

import numpy as np
import orjson
from lcsh_subdivisions import is_lcsh_subdivision_or_untraced
from read import official
from text import place, tokens

FORMAT = 3
MANIFEST_FILE = f"manifest-{FORMAT}.json"
NAMES_PER_FILE = 256
RECORD_BYTES = 160_000
WORD_BYTES = 48_000
KEY_FILES = 2048
BROWSE_ROWS = 500
LCSH_CODE = re.compile(r"sh\d{8,10}")
SUBDIVISION = "LCSH subdivision"

GROUP_ORDER = [
    "use", "usedfor", "parent", "children", "same", "close", "wider", "tighter", "nearby", "group",
    "broader", "narrower", "related", "members", "subjects", "regulations", "writes", "writtenby", "authority", "allows", "spans", "spanned", "cites", "citedby", "cfrtitles", "writers",
    "accounts", "holders", "runby", "forms", "changed", "changedby", "ended", "endedby", "restored", "restoredby",
]  # fmt: skip
# When two lists are linked twice, only the strongest wording is shown.
CROSS = ["same", "close", "wider", "tighter", "nearby"]

# Lists whose records come in named groups.
GROUPED = {
    "bill-status",
    "unified-agenda",
    "regsgov-type",
    "cra-form",
    "crs-subject",
    "assistance",
    "contract-notice",
    "grants",
    "spending-code",
    "budget-code",
    "fec",
    "opm",
    "ferc",
}
# How much a list matters to someone typing into the search box.
WEIGHT = {
    "eo": 5,
    "omb-form": 2,
    "agency": 14,
    "law": 9,
    "usc-title": 9,
    "cfr-title": 9,
    "id": 9,
    "cfr": 5,
    "usc": 3,
    "fast": 2,
    "lcsh": 6,
}
COLLECTION_WEIGHT = {"agencies": 5, "laws": 7, "regulations": 6, "subjects": 6, "codes": 6, "world": 0, "ids": 9}


def join_links(records):
    """Both ends of every link, strongest wording first, as record -> group -> links."""
    rank = {g: i for i, g in enumerate(CROSS)}
    found = [None] * len(records.rows)
    for a, b, out, back, source in records.edges:
        if a == b:
            continue
        for here, there, group in ((a, b, out), (b, a, back)):
            links = found[here] = found[here] or {}
            slot = (there, "x" if group in rank else group)
            held = links.get(slot)
            if held is None:
                links[slot] = (group, (source,))
            else:
                best = min(held[0], group, key=rank.get) if group in rank else group
                links[slot] = (best, tuple(sorted({*held[1], source})))
    return found


def pack(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(data, 9, mtime=0))


def varints(numbers):
    """Gaps between rising numbers, seven bits a byte."""
    gaps = np.diff(numbers, prepend=0).astype(np.uint32)
    out = bytearray()
    for gap in gaps.tolist():
        while gap > 127:
            out.append(gap & 127 | 128)
            gap >>= 7
        out.append(gap)
    return bytes(out)


def law_riders(row):
    """Only suppress names cited inside the act. Its opening page can carry several whole-law titles."""
    names = row["x"].get("names", ())
    act = row["x"].get("act")
    page = re.fullmatch(r"(\d+) Stat\. (\d+)", act[1] or "") if act else None
    # As in read.own_name, use the first cited page when the act has no published start.
    start = tuple(map(int, page.groups())) if page else min((tuple(p) for _, _, p in names if p), default=None)
    if not start:
        return set()
    # Some older omnibus laws cite every division on the opening page. Look
    # for separate Code titles, since two names of one law can cite different
    # sections in the same title (the Tunney Act, 15 USC 1 and 16).
    opening = defaultdict(set)
    for name, places, cite in names:
        if cite and tuple(cite) == start:
            opening[name].update(title for title, _ in places)
    filed = [titles for titles in opening.values() if titles]
    divided = len(filed) > 1 and not set.intersection(*filed)
    primary = opening.get(row["label"], set())
    riders, whole = set(), set()
    for name, _, cite in names:
        later = cite and cite[0] == start[0] and cite[1] > start[1]
        separate = divided and cite and tuple(cite) == start and primary.isdisjoint(opening[name])
        if later or separate:
            riders.add(name)
        else:
            whole.add(name)
    return riders - whole


# Familiar subjects from the house. Only feature a part while it is in force.
CFR_EXAMPLES = ("16-1512", "21-1030", "16-1507", "21-135", "7-1215", "47-79", "16-1750", "7-1214")


def examples(name, found, records, number):
    if name == "cfr":
        featured = [
            i
            for part in CFR_EXAMPLES
            if (i := records.keys.get(f"cfr/{part}")) is not None and not records.rows[i].get("status")
        ]
        if featured:
            return featured
    return nsmallest(8, found, key=number.get)


def write(records, lists, sources, out, meta):
    rows = records.rows
    links = join_links(records)
    slugs = list(lists)
    list_number = {s: i for i, s in enumerate(slugs)}

    # A name that repeats within a list needs its parent beside it to make sense.
    subdivisions = {
        i for i, r in enumerate(rows) if r["list"] == "lcsh" and is_lcsh_subdivision_or_untraced(r["local"])
    }
    repeats = Counter((r["list"], r["label"]) for i, r in enumerate(rows) if i not in subdivisions)
    for i, row in enumerate(rows):
        if i in subdivisions:
            row["part"] = row.get("part") or SUBDIVISION
        elif repeats[row["list"], row["label"]] > 1 and not row.get("part"):
            above = [
                (group != "broader", rows[other]["label"])
                for (other, _), (group, _) in (links[i] or {}).items()
                if group in ("broader", "parent", "runby")
            ]
            row["part"] = f"under {min(above)[1]}" if above else None

    def score(i):
        row = rows[i]
        base = WEIGHT.get(row["list"], COLLECTION_WEIGHT[lists[row["list"]]["collection"]])
        size = len(links[i] or ()) + len(row["x"].get("laws", ())) + min(len(row["x"].get("sections", ())), 300) // 4
        words = row["label"].count(" ") + 2 * row["label"].count("--")
        penalty = (4 if row.get("status") else 0) + (8 if i in subdivisions else 0)
        return base + np.log2(1 + min(size, 512)) - 0.4 * words - penalty

    scores = [score(i) for i in range(len(rows))]
    order = sorted(range(len(rows)), key=lambda i: (-scores[i], rows[i]["list"], rows[i]["local"]))
    number = {row: n for n, row in enumerate(order)}
    jobs = ThreadPoolExecutor(4)
    todo = []

    def emit(name, data):
        todo.append(jobs.submit(pack, out / name, data))

    emit("lists.bin", bytes(list_number[rows[i]["list"]] for i in order))
    for start in range(0, len(order), NAMES_PER_FILE):
        block = [
            [
                rows[i]["local"],
                rows[i]["label"],
                list_number[rows[i]["list"]],
                rows[i]["code"],
                len(links[i] or ()),
                rows[i].get("part"),
                rows[i].get("status"),
            ]
            for i in order[start : start + NAMES_PER_FILE]
        ]
        emit(f"t/{start // NAMES_PER_FILE}.bin", orjson.dumps(block))

    between, firsts, block, size = Counter(), [0], [], 0
    group_at = {g: n for n, g in enumerate(GROUP_ORDER)}
    for n, i in enumerate(order):
        row = rows[i]
        grouped = defaultdict(list)
        for (other, _), (group, source) in (links[i] or {}).items():
            grouped[group, source].append(other)
            if row["list"] != rows[other]["list"]:
                between[row["list"], rows[other]["list"]] += 1
        edges = []
        for (group, source), others in sorted(grouped.items(), key=lambda g: (group_at[g[0][0]], g[0][1])):
            others.sort(key=lambda o: (rows[o]["label"].casefold(), rows[o]["local"]))
            edges.append(
                [
                    group,
                    list(source),
                    [
                        [list_number[rows[o]["list"]], rows[o]["local"], rows[o]["label"], rows[o]["code"] or 0]
                        for o in others
                    ],
                ]
            )
        item = {
            "l": list_number[row["list"]], "k": row["local"], "n": row["label"], "c": row["code"], "p": row.get("part"),
            "d": row.get("about"), "o": row.get("notes"), "s": row.get("status"), "g": row.get("lang"), "u": official(row, lists),
            "a": [list(a) for a in dict.fromkeys(map(tuple, row["alts"]))], "m": row["also"] if row["list"] == "mesh" else None,
            "e": edges, "x": row["x"],
        }  # fmt: skip
        data = orjson.dumps({k: v for k, v in item.items() if v or k == "l"})
        if block and size + len(data) > RECORD_BYTES:
            emit(f"d/{len(firsts) - 1}.bin", b"[" + b",".join(block) + b"]")
            firsts.append(n)
            block, size = [], 0
        block.append(data)
        size += len(data)
    emit(f"d/{len(firsts) - 1}.bin", b"[" + b",".join(block) + b"]")

    tests = [[r["local"], r["label"], r["x"]["pattern"], r["x"]["examples"]] for r in rows if r["list"] == "id"]
    emit("ids.bin", orjson.dumps(sorted(tests, key=lambda t: t[1].casefold())))

    print("  words and keys")
    postings, hashes = defaultdict(lambda: ([], [])), []
    lengths = bytearray((len(order) + 1) // 2)
    total_length = 0
    for n, i in enumerate(order):
        row = rows[i]
        primary = {row["label"], row["code"] or "", *row["also"]}
        riders = law_riders(row) - primary if row["list"] == "law" else set()
        primary.update(a[0] for a in row["alts"] if a[0] not in riders)
        secondary = riders.union(row.get("partof", ())) - primary
        # A Federal Register short name can conflict with the same Regulations.gov code.
        # Keep the agency searchable, but let the code's own record lead.
        if (
            row["list"] == "agency"
            and row["code"]
            and (records.key(i), f"regsgov/{row['code']}") in records.blocked_pairs
        ):
            primary.discard(row["code"])
            secondary.add(row["code"])
        part = row.get("part") or ""
        preferred, other = set(), set(tokens(part.removeprefix("under "))) if part and part != SUBDIVISION else set()
        for marker, names, words in (("=", primary, preferred), ("~", secondary, other)):
            for text in names:
                split = tokens(text)
                if text == row["label"]:
                    length = min(15, max(1, len(split)))
                    lengths[n // 2] |= length << (4 * (n % 2))
                    total_length += length
                if split:
                    hashes.append((*place(marker + " ".join(split)), n))
                # Authority numbers and unrelated riders remain exact-only.
                if row["list"] == "lcsh":
                    if text != row["code"]:
                        words.update(word for word in split if not LCSH_CODE.fullmatch(word))
                elif text not in riders:
                    words.update(split)
        hashes.append((*place(f"{row['list']}/{row['local']}"), n))
        for word in preferred:
            postings[word][0].append(n)
        for word in other - preferred:
            postings[word][1].append(n)
    emit("len.bin", bytes(lengths))
    table = np.unique(np.array(hashes, dtype=np.uint32).reshape(-1, 3), axis=0)
    table = table[np.argsort(table[:, 0] % KEY_FILES, kind="stable")]
    cuts = np.searchsorted(table[:, 0] % KEY_FILES, np.arange(1, KEY_FILES))
    for shard, part in enumerate(np.split(table, cuts)):
        emit(f"k/{shard}.bin", part.astype("<u4").tobytes())
    starts, head, body, size = [], [], [], 0

    def flush():
        if head:
            top = orjson.dumps(head)
            emit(f"w/{len(starts) - 1}.bin", len(top).to_bytes(4, "little") + top + b"".join(body))

    for word in sorted(postings):
        primary, secondary = postings[word]
        first = varints(primary) if primary else b""
        second = varints(secondary) if secondary else b""
        if not head or size > WORD_BYTES:
            flush()
            starts.append(word)
            head, body, size = [], [], 0
        entry = [word, len(primary) + len(secondary), len(first)]
        if second:
            entry.append(len(second))
        head.append(entry)
        body.extend((first, second))
        size += len(first) + len(second) + len(word) + 8
    flush()

    print("  lists")
    members = defaultdict(list)
    for i, row in enumerate(rows):
        members[row["list"]].append(i)
    by_code = {name for name, entry in lists.items() if entry["collection"] == "codes"} | {
        "usc-title",
        "cfr-title",
        "usc",
        "cfr",
    }

    def natural(text):
        return [(0, int(p), "") if p.isdigit() else (1, 0, p.casefold()) for p in re.findall(r"\d+|\D+", text or "")]

    described = []
    for name, entry in lists.items():
        found = members[name]
        if name in by_code:
            found.sort(
                key=lambda i: (
                    rows[i].get("part") or "",
                    natural(rows[i]["code"] or rows[i]["label"]),
                    rows[i]["label"],
                )
            )
        else:
            found.sort(key=lambda i: (rows[i].get("part") or "", rows[i]["label"].casefold()))
        pages = []
        for start in range(0, len(found), BROWSE_ROWS):
            page = [
                [rows[i]["local"], rows[i]["label"], rows[i]["code"], rows[i].get("part"), len(links[i] or ())]
                for i in found[start : start + BROWSE_ROWS]
            ]
            pages.append((page[0][2] if name in by_code and page[0][2] else page[0][1])[:40])
            emit(f"b/{name}/{len(pages) - 1}.bin", orjson.dumps(page))
        roots = []
        for i in found:
            inside = Counter(g for (o, _), (g, _) in (links[i] or {}).items() if rows[o]["list"] == name)
            if inside["narrower"] and not inside["broader"] and not inside["use"]:
                roots.append((inside["narrower"], i))
        roots.sort(key=lambda r: (-r[0], rows[r[1]]["label"]))
        top = sorted(roots[:200], key=lambda r: rows[r[1]]["label"].casefold())
        emit(
            f"b/{name}/roots.bin",
            orjson.dumps([[rows[i]["local"], rows[i]["label"], rows[i]["code"], n] for n, i in top]),
        )
        described.append({
            **{k: entry[k] for k in ("slug", "collection", "rights", "publisher", "name", "about", "source", "date")},
            "count": len(found), "pages": pages, "roots": len(roots),
            "parts": len({rows[i].get("part") for i in found}) if name in GROUPED else 0,
            "defined": sum(bool(rows[i].get("about")) for i in found),
            "best": [[rows[i]["local"], rows[i]["label"], rows[i]["code"]] for i in examples(name, found, records, number)],
        })  # fmt: skip
    for job in todo:
        job.result()
    pairs = {}
    for (a, b), count in between.items():
        pairs[min(a, b), max(a, b)] = max(count, pairs.get((min(a, b), max(a, b)), 0))
    return {
        **meta,
        "count": len(rows),
        "avgLength": total_length / len(rows) if rows else 1,
        "links": sum(len(found or ()) for found in links) // 2,
        "names": sum(1 + len(r["alts"]) for r in rows),
        "firsts": firsts,
        "words": starts,
        "lists": described,
        "sources": [list(s) for s in sources],
        "between": sorted(([list_number[a], list_number[b], n] for (a, b), n in pairs.items()), key=lambda p: -p[2]),
    }
