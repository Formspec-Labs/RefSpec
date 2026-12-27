"""Group the records that name one thing into ideas, from the files that write.py made.

    uv run --with orjson python deploy/explorer/data/ideas.py SITE_DATA

build.py runs this last. It needs only the built data, so it can also add ideas to a
folder that is already built.

An idea starts from a Library of Congress heading, because most published matches lead
there. It takes the records its publishers match to it, and the Federal Register topics
that reviewers matched to it. Lists that publish no matches join when they use the same
words, and the site says so. The same word can mean another thing, as "Mints" and "MINT" do,
so such a record gives an idea no definition and no links to other ideas. An idea is kept when four lists hold it or when regulations
are filed under it.

Under the version folder, in a folder of its own so that a new grouping never meets an old cache:
  <n>    ideas, 64 a file, those in the most lists first
  k/<n>  hash -> idea number, for each address ("lcsh/sh85027699"), English name
         ("=coffee") and name in another language ("~kahvi")
  paths  puzzles, each a shortest walk from one idea to another
"""

import gzip
import random
import re
import sys
from collections import defaultdict, deque
from hashlib import sha256
from pathlib import Path

import numpy as np
import orjson
from text import fold, place
from write import pack

IDEAS_PER_FILE = 64
KEY_FILES = 64
LISTS_NEEDED = 4

CENTER = "lcsh"
TOPIC = "fr-topic"
# These publish no match to the library headings, so the same words must do.
BY_WORDS = ["crs-subject", "gao-topic", "nasa", "osti", "gcmd", "icpsr", "elsst", "gemet"]
ENGLISH = [CENTER, "mesh", "eurovoc", "gemet", "nasa", "osti", "icpsr", "elsst", TOPIC, "crs-subject", "gao-topic",
           "nalt", "agrovoc", "homosaurus", "gcmd", "aat", "wikidata"]  # fmt: skip
FOREIGN = ["ndl", "gnd", "rameau", "bne", "bncf", "yso"]
SHELVES = [CENTER, "mesh", "eurovoc", "gemet", "nasa", "osti", "icpsr", "elsst"]
NEAR = [("w", "broader", 12), ("v", "narrower", 36), ("s", "related", 24)]

# Ideas most people know, to start and end a puzzle.
FAMOUS = """Coffee|Volcanoes|Jazz|Bees|Bankruptcy|Pirates|Sleep|Moon|Chocolate|Democracy|Honey|Penguins|Happiness|Tea
Robots|Dinosaurs|Marriage|Hurricanes|Beer|Opera|Taxation|Cats|Gravity|Chess|Refugees|Bridges|Wine|Dreams|Lightning
Horses|Inflation (Finance)|Whales|Television|Bread|Magic|Railroads|Tornadoes|Friendship|Gold|Cancer|Bicycles|Memory
Earthquakes|Toys|Photography|Slavery|Sugar|Influenza|Music|Rice|Cotton|Sharks|Tattooing|Salt|Glaciers|Telescopes"""


def clean(name):
    """A name without the marks its list adds: "Caffè <Rubiacee>", "~ bridges"."""
    return re.sub(r"\s*<[^>]*>", "", name).removeprefix("~ ").strip() or name


class Held:
    """The records of the lists that ideas draw on, by number."""

    def __init__(self, folder, manifest):
        self.slugs = [entry["slug"] for entry in manifest["lists"]]
        self.number = {slug: n for n, slug in enumerate(self.slugs)}
        wanted = {self.number[s] for s in (*ENGLISH, *FOREIGN) if s in self.number}
        self.rows, self.at = [], {}
        for n in range(len(manifest["firsts"])):
            for row in orjson.loads(gzip.decompress((folder / f"d/{n}.bin").read_bytes())):
                if row["l"] in wanted:
                    self.at[row["l"], row["k"]] = len(self.rows)
                    self.rows.append({k: row[k] for k in "lkncpdae" if k in row})

    def name(self, i):
        """What to call an idea: "Air pollution", where the heading is "Air--Pollution"."""
        return self.rows[i].get("plain") or self.rows[i]["n"]

    def slug(self, i):
        return self.slugs[self.rows[i]["l"]]

    def key(self, i):
        return f"{self.slug(i)}/{self.rows[i]['k']}"

    def links(self, i, group):
        found = (n for g, _, near in self.rows[i].get("e", ()) if g == group for n in near)
        return [self.at[n[0], n[1]] for n in found if (n[0], n[1]) in self.at]

    def reviewed(self, i, link):
        """Broader and narrower matches between topics and headings. Publishers' own can run the wrong way round."""
        group = {"broader": "wider", "narrower": "tighter"}.get(link)
        ends = {CENTER, TOPIC}
        return [j for j in self.links(i, group) if {self.slug(i), self.slug(j)} == ends] if group else []

    def regulations(self, i):
        return sum(len(near) for g, _, near in self.rows[i].get("e", ()) if g == "regulations")

    def others(self, i):
        return [a[0] for a in self.rows[i].get("a", ()) if "," not in a[0] and "--" not in a[0]]


def plain(heading, names):
    """A heading's name in ordinary order, when another list uses just the same words: "Kidneys--Diseases"."""
    for name in names:
        if "--" not in name and "," not in name and sorted(fold(name).split()) == sorted(fold(heading).split()):
            return name[:1].upper() + name[1:].lower()
    return None


def group(held):
    """Each idea as its records: (record, how it matched), the heading first."""
    named = defaultdict(list)
    for i, row in enumerate(held.rows):
        if held.slug(i) in BY_WORDS:
            named[held.slug(i), fold(row["n"])].append(i)

    ideas, taken = {}, set()
    for i, row in enumerate(held.rows):
        if held.slug(i) != CENTER or "e" not in row:
            continue
        found = defaultdict(list)
        for how in ("same", "close"):
            for other in held.links(i, how):
                if held.slug(other) in ENGLISH or held.slug(other) in FOREIGN:
                    found[held.slug(other)].append((other, how))
        # One of several headings with the same name is not one plain idea, unless a reviewer chose it.
        if "p" in row and TOPIC not in found:
            continue
        if "--" in row["n"]:
            row["plain"] = plain(
                row["n"], (held.rows[m]["n"] for s in ENGLISH for m, how in found.get(s, ()) if how == "same")
            )
            if not row["plain"] and TOPIC in found:
                row["plain"] = held.rows[found[TOPIC][0][0]]["n"]
            if not row["plain"]:
                continue
        words = fold(held.name(i))
        for slug in BY_WORDS:
            if slug not in found and (slug, words) in named:
                found[slug] = [(named[slug, words][0], "words")]
        if len(found) >= LISTS_NEEDED or TOPIC in found:
            ideas[i] = found
            taken.update(t for t, _ in found.get(TOPIC, ()))
    # A topic with no heading that means the same is an idea of its own.
    for t in range(len(held.rows)):
        if held.slug(t) == TOPIC and t not in taken and held.regulations(t):
            ideas[t] = {}

    def size(i):
        return -len(ideas[i]), held.name(i), held.key(i)

    def fit(words, member):
        """A library abroad may match several of its headings. The one that most headings here lead to is the usual word."""
        i, how = member
        name = held.rows[i]["n"]
        if held.slug(i) in FOREIGN:
            return how != "same", -len(held.links(i, "same")), len(name)
        return fold(name) != words, 0, len(name)

    result = []
    for i in sorted(ideas, key=size):
        words, members = fold(held.name(i)), [(i, "")]
        for slug in (*ENGLISH, *FOREIGN):
            best = sorted(ideas[i].get(slug, ()), key=lambda member: fit(words, member))
            members += best[: 3 if slug == TOPIC or slug in FOREIGN else 1]
        result.append(members)
    return result


def neighbors(held, ideas):
    """The ideas one step away from each, by the links inside any of its lists that a publisher or a reviewer matched."""
    ideas = [[(i, how) for i, how in members if how != "words"] for members in ideas]
    owner = {members[0][0]: n for n, members in enumerate(ideas)}
    # A record that several ideas share belongs to the one that uses its own words.
    for exact in (True, False):
        for n, members in enumerate(ideas):
            words = fold(held.name(members[0][0]))
            for i, how in members[1:]:
                if held.slug(i) not in FOREIGN and (fold(held.rows[i]["n"]) == words if exact else how == "same"):
                    owner.setdefault(i, n)
    result = []
    for n, members in enumerate(ideas):
        near, seen = {}, {n, None}
        for letter, link, most in NEAR:
            # A topic comes first, because it leads to regulations.
            for steps in (held.reviewed, held.links):
                found = {owner.get(j) for i, _ in members for j in steps(i, link)} - seen
                near[letter] = (near.get(letter, []) + sorted(found))[:most]
                seen |= found
        result.append(near)
    return result


def walk(near, start, end, most):
    """A shortest walk, or None when it takes more than `most` steps."""
    before, queue = {start: None}, deque([(start, 0)])
    while queue:
        here, steps = queue.popleft()
        if here == end:
            path = [end]
            while before[path[-1]] is not None:
                path.append(before[path[-1]])
            return path[::-1]
        if steps < most:
            for there in (n for letter, _, _ in NEAR for n in near[here][letter]):
                if there not in before:
                    before[there] = here
                    queue.append((there, steps + 1))
    return None


def puzzles(near, numbers):
    """Pairs three to five steps apart. No idea starts two of them or appears in more than three."""
    known = [n for name in re.split(r"[|\n]", FAMOUS) if (n := numbers.get(fold(name))) is not None]
    dice, used, found = random.Random(7), defaultdict(int), []
    for start in known:
        for end in dice.sample(known, len(known)):
            if start == end or used[end] > 2 or used[start] > 2:
                continue
            path = walk(near, start, end, 5)
            if path and len(path) > 3:
                used[start] += 1
                used[end] += 1
                found.append(path)
                break
    return sorted(found, key=len)


def names(held, ideas):
    """Name -> idea. An idea's own name comes first, then its records' names, then their other names."""
    english, foreign = {}, {}
    for n, members in enumerate(ideas):
        english.setdefault(fold(held.name(members[0][0])), n)
    for n, members in enumerate(ideas):
        for i, _ in members[1:]:
            into = foreign if held.slug(i) in FOREIGN else english
            into.setdefault(fold(clean(held.rows[i]["n"])), n)
    # The heading's own other names are the most exact: MeSH files "Bigfoot" under mythical animals, too.
    for exact in (True, False):
        for n, members in enumerate(ideas):
            for i, how in members[:1] if exact else members[1:]:
                if held.slug(i) not in FOREIGN and held.slug(i) != "wikidata" and how not in ("close", "words"):
                    for name in held.others(i):
                        english.setdefault(fold(name), n)
    english.pop("", None)
    foreign.pop("", None)
    return english, foreign


def describe(held, members, near, label):
    top = held.name(members[0][0])
    idea = {"k": held.key(members[0][0]), "n": top}
    idea["m"] = [[held.rows[i]["l"], held.rows[i]["k"], clean(held.rows[i]["n"]), how] for i, how in members]
    words = fold(top)
    for i, how in members:
        row = held.rows[i]
        if how == "words" or held.slug(i) == "wikidata":
            continue
        if len(row.get("d", "")) > 20 and (how == "same" or fold(row["n"]) == words):
            idea["d"] = [row["d"], row["l"]]
            break
    shelves = []
    for i, how in members:
        if held.slug(i) in SHELVES:
            above = held.links(i, "broader") or held.links(i, "group")
            above = [clean(held.name(j)) for j in above if "--" not in held.name(j)]
            if above:
                shelves.append([held.rows[i]["l"], above[:4], *(["words"] if how == "words" else [])])
    idea["f"] = shelves
    idea["r"] = sum(held.regulations(i) for i, _ in members if held.slug(i) == TOPIC)
    idea |= {letter: [label(n) for n in found] for letter, found in near.items()}
    return {k: v for k, v in idea.items() if v}


def add_ideas(out):
    """Write the ideas beside the records of a built data folder, and name them in its manifest."""
    manifest = orjson.loads((out / "manifest-2.json").read_bytes())
    folder = out / manifest["version"]
    held = Held(folder, manifest)
    ideas = group(held)
    near = neighbors(held, ideas)
    english, foreign = names(held, ideas)

    def label(n):
        i = ideas[n][0][0]
        return [held.key(i), held.name(i)]

    described = [orjson.dumps(describe(held, members, near[n], label)) for n, members in enumerate(ideas)]
    files = {
        str(start // IDEAS_PER_FILE): b"[" + b",".join(described[start : start + IDEAS_PER_FILE]) + b"]"
        for start in range(0, len(described), IDEAS_PER_FILE)
    }
    files["paths"] = orjson.dumps([[label(n) for n in path] for path in puzzles(near, english)])
    texts = {held.key(members[0][0]): n for n, members in enumerate(ideas)}
    texts |= {f"={name}": n for name, n in english.items()} | {f"~{name}": n for name, n in foreign.items()}
    table = np.array(sorted((*place(text), n) for text, n in texts.items()), dtype="<u4")
    for shard in range(KEY_FILES):
        files[f"k/{shard}"] = table[table[:, 0] % KEY_FILES == shard].tobytes()

    stamp = sha256()
    for name in sorted(files):
        stamp.update(name.encode() + files[name])
    at = f"ideas-{stamp.hexdigest()[:8]}"
    for name, data in files.items():
        pack(folder / at / f"{name}.bin", data)
    manifest["ideas"] = {"at": at, "count": len(ideas), "perFile": IDEAS_PER_FILE, "keyFiles": KEY_FILES}
    (out / "manifest-2.json").write_bytes(orjson.dumps(manifest))
    print(f"{len(ideas):,} ideas with {len(texts):,} names and addresses, in {at}")


if __name__ == "__main__":
    add_ideas(Path(sys.argv[1]))
