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
         ("=coffee"), second meaning ("?medicine") and name in another language ("~kahvi", in kf/ if split)
  paths  puzzles, each a shortest walk from one idea to another
  graph  compact links and bridge names in the same order as the ideas
"""

import gzip
import math
import random
import re
import shutil
import sys
from collections import Counter, defaultdict
from functools import cache
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import orjson
from agrovoc_links import add_definitions, reconcile_related
from graph_csr_export import check_graph_size, pack_ideas_csr
from lcsh_subdivisions import is_lcsh_subdivision_or_untraced
from text import fold, place
from write import MANIFEST_FILE, pack

from refspec.atlas.vocabulary_pack_build import _iterative_tarjan_sccs

IDEAS_PER_FILE = 64
KEY_FILES = 64
SPLIT_KEYS_AT = 2_300_000
LISTS_NEEDED = 4
HIERARCHY_BRIDGE_MODE = "derived_ancestors"  # or "bridge_promote", "direct_only"

CENTER = "lcsh"
TOPIC = "fr-topic"
# These publish no match to the library headings, so the same words must do.
BY_WORDS = ["crs-subject", "gao-topic", "nasa", "osti", "gcmd", "icpsr", "elsst", "gemet"]
ENGLISH = [CENTER, "mesh", "eurovoc", "gemet", "nasa", "osti", "icpsr", "elsst", TOPIC, "crs-subject", "gao-topic",
           "nalt", "agrovoc", "homosaurus", "gcmd", "aat", "wikidata"]  # fmt: skip
FOREIGN = ["ndl", "gnd", "rameau", "bne", "bncf", "yso"]
SHELVES = [CENTER, "mesh", "eurovoc", "gemet", "nasa", "osti", "icpsr", "elsst"]
AUTHORITY = {slug: rank for rank, slug in enumerate((CENTER, "mesh", "eurovoc", "gemet", TOPIC))}
QUALIFIED = re.compile(r"([^()]+) \(([^()]+)\)")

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
        wanted = {self.number[s] for s in (*ENGLISH, *FOREIGN, "eurovoc-group", "fr-thesaurus") if s in self.number}
        redirects = defaultdict(list)
        self.rows, self.at, self.parts = [], {}, []
        cfr = self.number.get("cfr")
        for n in range(len(manifest["firsts"])):
            for row in orjson.loads(gzip.decompress((folder / f"d/{n}.bin").read_bytes())):
                if row["l"] == cfr and "s" not in row:
                    self.parts.append({k: row.get(k) for k in "knc"})
                if row["l"] in wanted:
                    self.at[row["l"], row["k"]] = len(self.rows)
                    self.rows.append({k: row[k] for k in "lkndaes" if k in row})
                    slug = self.slugs[row["l"]]
                    if slug in (TOPIC, "fr-thesaurus"):
                        redirects[slug, fold(row["n"])].append(self.rows[-1])
        # "See" names transfer only when both lists have one record for the label.
        for (slug, words), rows in redirects.items():
            topics = redirects.get((TOPIC, words), ())
            if slug == "fr-thesaurus" and words and len(rows) == len(topics) == 1 and "a" in rows[0]:
                topics[0].setdefault("a", []).extend(rows[0]["a"])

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
        """Broader and narrower matches between topics and headings. Publishers' own can run the wrong way round (REF-107)."""
        slug = self.slug(i)
        if slug not in (CENTER, TOPIC):
            return []
        group = {"broader": "wider", "narrower": "tighter"}[link]
        target = TOPIC if slug == CENTER else CENTER
        return [j for j in self.links(i, group) if self.slug(j) == target]

    def regulations(self, i):
        return {part[1] for g, _, near in self.rows[i].get("e", ()) if g == "regulations" for part in near}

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
    if HIERARCHY_BRIDGE_MODE not in ("derived_ancestors", "bridge_promote", "direct_only"):
        raise ValueError(f"Unknown hierarchy bridge mode: {HIERARCHY_BRIDGE_MODE}")
    named = {}
    for i, row in enumerate(held.rows):
        if held.slug(i) in BY_WORDS:
            named.setdefault((held.slug(i), fold(row["n"])), i)

    def matches(i, *, promote=False):
        row = held.rows[i]
        found = defaultdict(list)
        for how in ("same", "close"):
            for other in held.links(i, how):
                if held.slug(other) in ENGLISH or held.slug(other) in FOREIGN:
                    found[held.slug(other)].append((other, how))
        # Only exact matches compose. Keep the provenance even if GEMET uses the same words.
        for eurovoc, how in found.get("eurovoc", ()):
            if how == "same":
                for j in held.links(eurovoc, "same"):
                    if held.slug(j) == "gemet":
                        found["gemet"].append((j, "derived_2hop"))
        if "--" in row["n"]:
            row["plain"] = plain(
                row["n"], (held.rows[m]["n"] for s in ENGLISH for m, how in found.get(s, ()) if how == "same")
            )
            if not row["plain"] and TOPIC in found:
                row["plain"] = held.rows[found[TOPIC][0][0]]["n"]
            if not row["plain"] and not promote:
                return {}
        words = fold(held.name(i))
        for slug in BY_WORDS:
            if slug not in found and (slug, words) in named:
                found[slug] = [(named[slug, words], "words")]
        return found

    ideas = {}
    for i, row in enumerate(held.rows):
        if held.slug(i) != CENTER or "e" not in row or is_lcsh_subdivision_or_untraced(row["k"]):
            continue
        found = matches(i)
        if len(found) >= LISTS_NEEDED or TOPIC in found:
            ideas[i] = found
    if HIERARCHY_BRIDGE_MODE == "bridge_promote":
        children = Counter(parent for i in ideas for parent in set(held.links(i, "broader")))
        for i, count in children.items():
            if count < 2 or i in ideas or held.slug(i) != CENTER:
                continue
            if not is_lcsh_subdivision_or_untraced(held.rows[i]["k"]):
                ideas[i] = matches(i, promote=True)
    # A topic with no heading that means the same is an idea of its own.
    taken = {t for found in ideas.values() for t, _ in found.get(TOPIC, ())}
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
        return fold(name) != words, len(name)

    result = []
    for i in sorted(ideas, key=size):
        words, members = fold(held.name(i)), [(i, "")]
        for slug in (*ENGLISH, *FOREIGN):
            best = sorted(ideas[i].get(slug, ()), key=lambda member: fit(words, member))
            # Retain both ends of every exact EuroVoc -> GEMET path, even when two paths meet.
            if slug in ("eurovoc", "gemet"):
                exact = {}
                for j, how in best:
                    if how in ("same", "derived_2hop"):
                        exact.setdefault(j, how)
                members.extend(exact.items() if exact else best[:1])
            else:
                members += best[: 3 if slug == TOPIC or slug in FOREIGN else 1]
        result.append(members)
    return result


def owners(held, ideas):
    """Prefer a member's own wording, then an exact match. A unique reviewed topic can also be close."""
    owner = {members[0][0]: n for n, members in enumerate(ideas)}
    topics = defaultdict(set)
    exact = {}
    for n, members in enumerate(ideas):
        words = fold(held.name(members[0][0]))
        for i, how in members[1:]:
            slug = held.slug(i)
            if slug in FOREIGN:
                continue
            if slug == TOPIC:
                topics[i].add(n)
            if fold(held.name(i)) == words and (slug != TOPIC or how != "close"):
                owner.setdefault(i, n)
            if how in ("same", "derived_2hop"):
                exact.setdefault(i, n)
    for i, n in exact.items():
        owner.setdefault(i, n)
    for i, choices in topics.items():
        if len(choices) == 1:
            owner.setdefault(i, next(iter(choices)))
    return owner


def repair_cycles(parents):
    """Keep the strongest directions first, testing reachability only inside cyclic components."""
    graph = {n: list(above) for n, above in enumerate(parents)}
    for component in _iterative_tarjan_sccs(graph):
        inside = set(component)
        edges = sorted(
            (rank, via is not None, child, parent)
            for child in component
            for parent, (rank, via) in parents[child].items()
            if parent in inside
        )
        kept = defaultdict(list)
        for _, _, child, parent in edges:
            # Reject exactly those edges that would close a loop of stronger links.
            seen, stack = set(), [parent]
            while stack and child not in seen:
                here = stack.pop()
                if here not in seen:
                    seen.add(here)
                    stack.extend(kept[here])
            if child in seen:
                del parents[child][parent]
            else:
                kept[child].append(parent)


def neighbors(held, ideas):
    """Merge verified links first, then emit both directions from the same surviving edge."""
    ideas = [[(i, how) for i, how in members if how != "words"] for members in ideas]
    owner = owners(held, ideas)
    parents = [{} for _ in ideas]
    related = [set() for _ in ideas]

    @cache
    def nearest(start):
        """Breadth first within one vocabulary. Stop at the first level containing kept ideas."""
        slug = held.slug(start)
        seen, level = {start}, {start}
        while level:
            level = {j for i in level for j in held.links(i, "broader") if held.slug(j) == slug} - seen
            if found := {owner[j] for j in level if j in owner}:
                return found
            seen.update(level)
        return set()

    def add(child, parent, slug, via=None):
        if child == parent:
            return
        rank = AUTHORITY.get(slug, len(AUTHORITY))
        prior = parents[child].get(parent)
        if prior is not None:
            # A direct witness removes the display qualifier, never the stronger source's vote.
            if prior[1] is None or (via is not None and prior < (rank, via)):
                via = prior[1]
            rank = min(rank, prior[0])
        parents[child][parent] = rank, via

    for n, members in enumerate(ideas):
        for i, _ in members:
            slug = held.slug(i)
            if slug == TOPIC and owner.get(i) != n:
                continue
            for link in ("broader", "narrower"):
                for j in held.reviewed(i, link) + held.links(i, link):
                    if j in owner:
                        child, parent = (n, owner[j]) if link == "broader" else (owner[j], n)
                        add(child, parent, TOPIC if held.slug(j) != slug else slug)
                    elif (
                        HIERARCHY_BRIDGE_MODE == "derived_ancestors"
                        and link == "broader"
                        and slug in (CENTER, "mesh")
                        and held.slug(j) == slug
                    ):
                        for parent in nearest(j):
                            add(n, parent, slug, held.name(j))
            for j in held.links(i, "related"):
                if j in owner and owner[j] != n:
                    related[n].add(owner[j])
                    related[owner[j]].add(n)

    repair_cycles(parents)
    reconcile_related(held, ideas, parents, related)
    result = [{"w": {}, "v": {}, "s": {}} for _ in ideas]
    for child, above in enumerate(parents):
        for parent in sorted(above):
            via = above[parent][1]
            result[child]["w"][parent] = result[parent]["v"][child] = via
    for n, others in enumerate(related):
        result[n]["s"] = dict.fromkeys(sorted(others))
    return result


NEARBY = 5
ROLLED = 5
LINKING = {"and", "for", "in", "of", "the", "with"}
PHRASE = 6
TITLES = 40


def subjects(held, ideas, near):
    """For each idea: the topics that its regulations are filed under, and other topics to try when it has none.

    A topic counts as the idea's own when it is matched to the heading, or when the Federal Register's thesaurus sends
    the heading there, as in "Vaccines, see Immunization". Others are one step up, or else what a publisher relates to it.
    Links that skip a heading ("via") are left out, because they lead from salt to gemstones. Two steps up led medicine to
    Scientists, so a topic that far counts only when two routes meet there, as for hearing aids and Medical devices, or
    when the step between shares a word with either end: chickens, Poultry, Poultry and poultry products. One kind of neighbor stays: a thing under the same wider idea with a name
    that holds this one, as Pets are "companion dogs" too.
    """
    see = defaultdict(set)
    for i in range(len(held.rows)):
        if held.slug(i) == TOPIC and held.regulations(i):
            for name in held.others(i):
                see[fold(name)].add(i)
    own, sent, called = [], [], []
    for members in ideas:
        words = fold(held.name(members[0][0]))
        own.append(own_topics(held, members))
        sent.append(see.get(words, set()) - own[-1])
        kept = [i for i, how in members if how in ("", "same") and held.slug(i) not in FOREIGN]
        called.append({f" {fold(name)} " for i in kept for name in held.others(i)} if own[-1] else set())

    def above(n):
        return [m for m, via in near[n]["w"].items() if via is None]

    def rows(found, *mark):
        ranked = sorted((len(held.regulations(i)), held.name(i), held.key(i), held.rows[i]["k"]) for i in found)
        return [[key, name, count, *mark] for count, name, _, key in ranked]

    for n, members in enumerate(ideas):
        if own[n] or sent[n]:
            yield rows(own[n]) + rows(sent[n], 1), []
            continue
        parents, words = above(n), f" {fold(held.name(members[0][0]))} "
        kin, found = set(), {i for m in parents for i in own[m]}
        if not found:
            beside = {k for m in parents for k, via in near[m]["v"].items() if via is None}
            kin = {i for k in beside if any(words in name for name in called[k]) for i in own[k]}
            routes = defaultdict(set)
            for m, via in near[n]["w"].items():
                for i in own[m] if via else ():
                    routes[i].add(m)
                step = set(fold(held.name(ideas[m][0][0])).split()) - LINKING
                for far in above(m) if via is None else ():
                    for i in own[far]:
                        routes[i].add((m, far))
                        if step & {*words.split(), *fold(held.name(i)).split()}:
                            found.add(i)
            found |= {i for i, ways in routes.items() if len(ways) > 1}
            found -= kin
        if not found and not kin:
            found = {i for m in near[n]["s"] for i in own[m]}
        yield [], (rows(kin) + rows(found))[:NEARBY]


def titled(held, ideas, parts, own):
    """For each idea, the regulations whose title has one of its names, with the name that it has. It is the way from
    "drones" to "unmanned aircraft". A single word counts only when it is the heading,
    because other names such as "Regulation" for Social control fit too much. Where the thing has topics of its own
    (`own`), another name needs a second list to agree: only the Library calls household appliances "Household goods",
    and regulations use that for a mover's load."""
    holding = defaultdict(list)
    for part in parts:
        words = fold(part["n"]).split()
        for phrase in {" ".join(words[a:b]) for a in range(len(words)) for b in range(a + 1, min(len(words), a + PHRASE) + 1)}:
            holding[phrase].append(part)
    for n, members in enumerate(ideas):
        found, top = {}, held.name(members[0][0])
        said = defaultdict(set)
        for i, _how in members if own[n] else ():
            for name in (held.name(i), *held.others(i)) if held.slug(i) not in FOREIGN else ():
                said[fold(clean(name))].add(held.slug(i))
        for i, how in members:
            if how in ("close", "words") or held.slug(i) in FOREIGN:
                continue
            for name in (held.name(i), *held.others(i)):
                words = fold(clean(name))
                if said and words != fold(top) and len(said[words]) < 2:
                    continue
                if " " in words or name == top:
                    for part in holding.get(words, ()):
                        found.setdefault(part["k"], [part["k"], part["n"], part["c"], clean(name)])
        yield list(found.values())[:TITLES]


def walk(near, start, end, most, *, both=False):
    """Among shortest walks prefer fewer derived links, then less connected stops, then lower ranks."""
    if start == end:
        return [start]
    seen = {start}
    layer = {start: (0, 0, [start])}
    for _ in range(most):
        following = {}
        for here, (derived, cost, path) in layer.items():
            groups = near[here].values()
            # Charge a stop only on departure, so neither endpoint counts.
            if here != start:
                cost += math.floor(math.log2(2 + sum(map(len, groups))) * 1024)
            for group in groups:
                for there, via in group.items():
                    if there in seen or (both and not any(here in back for back in near[there].values())):
                        continue
                    candidate = (derived + (via is not None), cost, [*path, there])
                    if there not in following or candidate < following[there]:
                        following[there] = candidate
        # Every route of this length can improve a stop before we expand it.
        if end in following:
            return following[end][2]
        if not following:
            break
        seen.update(following)
        layer = following
    return None


def puzzles(near, numbers):
    """Pairs three to five steps apart. No idea starts two of them or appears in more than three."""
    known = [n for name in re.split(r"[|\n]", FAMOUS) if (n := numbers.get(fold(name))) is not None]
    dice, used, found = random.Random(7), defaultdict(int), []
    for start in known:
        for end in dice.sample(known, len(known)):
            if start == end or used[end] > 2 or used[start] > 2:
                continue
            path = walk(near, start, end, 5, both=True)
            if path and len(path) > 3:
                used[start] += 1
                used[end] += 1
                found.append(path)
                break
    return sorted(found, key=len)


def qualified_heads(held, ideas):
    """Find a single general sense, checking even LCSH headings that didn't become ideas."""

    def within(specific, general):
        return specific == general or specific.endswith(" " + general)

    candidates, contested = {}, set()
    for n, members in enumerate(ideas):
        root = members[0][0]
        if held.slug(root) == CENTER and (match := QUALIFIED.fullmatch(held.name(root))):
            head = fold(match[1])
            if head in candidates:
                contested.add(head)
            candidates[head] = n, fold(match[2])

    # A more specific field (Roman law) supports the general one (Law). An
    # independent sense or a bare heading elsewhere in the catalog rules it out.
    for i, row in enumerate(held.rows):
        if held.slug(i) != CENTER or "--" in row["n"]:
            continue
        base, _, field = row["n"].partition(" (")
        head = fold(base)
        if head not in candidates or is_lcsh_subdivision_or_untraced(row["k"]):
            continue
        # Additional qualifiers narrow the first one, as in Fines (Penalties) (Roman law).
        sense = fold(field.partition(")")[0])
        if not within(sense, candidates[head][1]):
            contested.add(head)

    for head, (n, field) in candidates.items():
        if head in contested:
            continue
        members = ideas[n]
        # Exact English labels already qualify in names(). For an otherwise
        # unsupported single word require a filing topic (Search warrants)
        # or the field in a broader heading (Commercial law).
        topics = [fold(held.name(i)) for i, _ in members if held.slug(i) == TOPIC]
        broader = [fold(held.name(i)) for i in held.links(members[0][0], "broader") if held.slug(i) == CENTER]
        if (
            " " in head
            or any(topic == field or within(topic, head) for topic in topics)
            or any(within(parent, field) for parent in broader)
        ):
            yield head, n


def own_topics(held, members):
    """An idea's topics that regulations are filed under. A record that joined by its words alone is not one of them."""
    return {i for i, how in members if held.slug(i) == TOPIC and how != "words" and held.regulations(i)}


def filed(held, members):
    """The CFR parts filed under an idea's own topics. A part that two of them hold is there once."""
    return {part for i in own_topics(held, members) for part in held.regulations(i)}


def rule_count(held, members):
    return len(filed(held, members))


def rollup(held, ideas, near):
    """List up to five direct narrower ideas with regulations under a starting topic or a same-concept match.

    Each row holds the child's address, name, page count and direction ("v"). Rank by page count and list each
    distinct set of regulations once. A child reached through a skipped heading is ineligible.
    """
    parts = [frozenset(filed(held, members)) for members in ideas]
    eligible = [own_topics(held, ((i, how) for i, how in members if how in ("", "same"))) for members in ideas]
    labels = [(held.name(members[0][0]), held.key(members[0][0])) for members in ideas]
    for n, links in enumerate(near):
        shown, rows = {parts[n]}, []
        direct = (m for m, via in links["v"].items() if via is None and eligible[m])
        for m in sorted(direct, key=lambda m: (-len(parts[m]), labels[m])):
            if parts[m] in shown:
                continue
            shown.add(parts[m])
            name, key = labels[m]
            rows.append([key, name, len(parts[m]), "v"])
            if len(rows) == ROLLED:
                break
        yield rows


def primary_names(held, ideas):
    """Keep every address, with active headings first and rank breaking ties."""
    by_name = defaultdict(list)
    for n, members in enumerate(ideas):
        by_name[fold(held.name(members[0][0]))].append(n)

    english, also = {}, {}
    for words, ranks in by_name.items():
        if len(ranks) > 1:
            labels = {}
            for n in ranks:
                root = ideas[n][0][0]
                labels[n] = [held.key(root), held.name(root), rule_count(held, ideas[n]), held.rows[root].get("s", "")]
            ranks.sort(key=lambda n: bool(labels[n][3]))
            for n in ranks:
                also[n] = [labels[other] for other in ranks if other != n]
        english[words] = ranks[0]
    return english, also


def names(held, ideas, primary=None):
    """Primary English headings win over all aliases. Foreign labels have a separate fallback index."""
    english = primary if primary is not None else primary_names(held, ideas)[0]
    foreign = {}
    fallback = defaultdict(set)

    def trusted(i, how):
        return how not in ("close", "words") and held.slug(i) != "wikidata"

    bare = dict(qualified_heads(held, ideas))
    for n, members in enumerate(ideas):
        root = held.name(members[0][0])
        head = fold(match[1]) if (match := QUALIFIED.fullmatch(root)) else None
        for i, how in members[1:]:
            if held.slug(i) in FOREIGN:
                # The foreign libraries publish even translations such as Kaffee as close matches.
                words = fold(clean(held.name(i)))
                # Don't let the foreign fallback silently undo the bare-name check.
                if words != head or bare.get(words) == n:
                    foreign.setdefault(words, n)
            elif trusted(i, how):
                english.setdefault(fold(clean(held.name(i))), n)
            elif held.slug(i) == TOPIC and how == "close" and held.regulations(i):
                # The House uses reviewed filing terms such as "Eggs and egg products" to reach Eggs.
                fallback[fold(held.name(i))].add(n)
    for words, n in bare.items():
        english.setdefault(words, n)
    # Another heading can claim the bare name too, as "Kids (Children)" does with "Kids (Goats)".
    for n, members in enumerate(ideas):
        for name in short(held, members):
            if english.get(name, n) != n and bare.get(name) == english[name]:
                del english[name]
    # The heading's own other names are the most exact: MeSH files "Bigfoot" under mythical animals, too.
    for exact in (True, False):
        for n, members in enumerate(ideas):
            for i, how in members[:1] if exact else members[1:]:
                if held.slug(i) not in FOREIGN and trusted(i, how):
                    for name in held.others(i):
                        english.setdefault(fold(name), n)
    for words, choices in fallback.items():
        if len(choices) == 1:
            english.setdefault(words, next(iter(choices)))
    english.pop("", None)
    foreign.pop("", None)
    return english, foreign


def short(held, members):
    """Names that a heading gives itself in brackets: "Planes (Airplanes)" under Airplanes."""
    top = fold(held.name(members[0][0]))
    for name in held.others(members[0][0]):
        if (match := QUALIFIED.fullmatch(name)) and fold(match[2]) == top:
            yield fold(match[1])


def second_names(held, ideas, english, own):
    """Where a name can also mean a thing with regulations: "medicine" is another name for Drugs. For a name that leads
    to no idea, or to one without topics of its own. They stay apart from the names that mark words in a text."""
    found = {}
    for n, members in enumerate(ideas):
        if not own[n]:
            continue
        kept = [i for i, how in members if how in ("", "same", "derived_2hop") and held.slug(i) not in FOREIGN]
        for name in {*short(held, members), *(fold(clean(a)) for i in kept for a in (held.name(i), *held.others(i)))}:
            first = english.get(name)
            if name and first != n and (first is None or not own[first]):
                found.setdefault(name, n)
    return found


def describe(held, members, near, label, also=None):
    root = members[0][0]
    top = held.name(root)
    idea = {"k": held.key(root), "n": top, "st": held.rows[root].get("s"), "also": also}
    idea["m"] = [[held.rows[i]["l"], held.rows[i]["k"], clean(held.rows[i]["n"]), how] for i, how in members]
    words = fold(top)
    for i, how in members:
        row = held.rows[i]
        if how == "words" or held.slug(i) == "wikidata":
            continue
        if len(row.get("d", "")) > 20 and (how in ("same", "derived_2hop") or fold(row["n"]) == words):
            idea["d"] = [row["d"], row["l"]]
            if fold(row["n"]) != words:
                idea["d"].append(row["n"])
            break
    shelves = []
    for i, how in members:
        if held.slug(i) in SHELVES:
            above = held.links(i, "broader") or held.links(i, "group")
            above = [clean(held.name(j)) for j in above if "--" not in held.name(j)]
            if above:
                shelves.append([held.rows[i]["l"], above[:4], *(["words"] if how == "words" else [])])
    idea["f"] = shelves
    idea["r"] = rule_count(held, members)
    for letter, links in near.items():
        idea[letter] = [label(n) + ([via] if via else []) for n, via in links.items()]
    return {k: v for k, v in idea.items() if v}


def key_files(texts, directory="k"):
    shards = [[] for _ in range(KEY_FILES)]
    for text, n in texts.items():
        first, second = place(text)
        shards[first % KEY_FILES].append((first, second, n))
    return {f"{directory}/{i}": np.asarray(sorted(rows), dtype="<u4").tobytes() for i, rows in enumerate(shards)}


def compressed_size(files):
    return sum(len(gzip.compress(data, 9, mtime=0)) for data in files.values())


def add_ideas(out):
    """Write the ideas beside the records of a built data folder, and name them in its manifest."""
    manifest = orjson.loads((out / MANIFEST_FILE).read_bytes())
    folder = out / manifest["version"]
    held = Held(folder, manifest)
    ideas = group(held)
    near = neighbors(held, ideas)
    primary, also = primary_names(held, ideas)
    english, foreign = names(held, ideas, primary)

    def label(n):
        i = ideas[n][0][0]
        return [held.key(i), held.name(i)]

    described = [describe(held, members, near[n], label, also.get(n)) for n, members in enumerate(ideas)]
    add_definitions(held, described)
    leads = list(subjects(held, ideas, near))
    named = titled(held, ideas, held.parts, [own for own, _ in leads])
    extra = zip(leads, named, rollup(held, ideas, near), strict=True)
    for idea, ((own, others), parts, rolled) in zip(described, extra, strict=True):
        idea |= {k: v for k, v in (("t", own), ("o", others), ("p", parts), ("nr", rolled)) if v}
    files = {"graph": pack_ideas_csr(described, compact=True)}
    for start in range(0, len(described), IDEAS_PER_FILE):
        files[str(start // IDEAS_PER_FILE)] = orjson.dumps(described[start : start + IDEAS_PER_FILE])
    del described
    files["paths"] = orjson.dumps([[label(n) for n in path] for path in puzzles(near, english)])
    texts = {held.key(members[0][0]): n for n, members in enumerate(ideas)}
    texts.update((f"={name}", n) for name, n in english.items())
    texts.update((f"?{name}", n) for name, n in second_names(held, ideas, english, [own for own, _ in leads]).items())
    translations = {f"~{name}": n for name, n in foreign.items()}
    info = {"count": len(ideas), "perFile": IDEAS_PER_FILE, "keyFiles": KEY_FILES, "graph": "graph"}
    keys = key_files(texts | translations)
    if compressed_size(keys) > SPLIT_KEYS_AT:
        keys = key_files(texts)
        if compressed_size(keys) >= 2_500_000:
            raise ValueError("English Idea keys exceed the /read download budget")
        files |= key_files(translations, "kf")
        info["foreignKeyFiles"] = KEY_FILES
    files |= keys

    stamp = sha256()
    for name in sorted(files):
        stamp.update(name.encode() + files[name])
    at = f"ideas-{stamp.hexdigest()[:8]}"
    # Replace even same-hash shards atomically. A failed rebuild must leave
    # the currently published manifest and every file it names readable.
    with TemporaryDirectory(dir=out) as staging:
        temp = Path(staging) / "shard.bin"
        for name, data in files.items():
            target = folder / at / f"{name}.bin"
            pack(temp, data)
            if name == "graph":
                check_graph_size(temp.stat().st_size)
            target.parent.mkdir(parents=True, exist_ok=True)
            temp.replace(target)
        manifest["ideas"] = {"at": at, **info}
        pending = Path(staging) / MANIFEST_FILE
        pending.write_bytes(orjson.dumps(manifest))
        pending.replace(out / pending.name)
    for old in folder.glob("ideas-*"):
        if old.name != at and old.is_dir() and not old.is_symlink():
            shutil.rmtree(old)
    print(f"{len(ideas):,} ideas with {len(texts) + len(translations):,} names and addresses, in {at}")


if __name__ == "__main__":
    add_ideas(Path(sys.argv[1]))
