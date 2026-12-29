"""Extract Explorer evidence from the pinned FAO N-Triples and held Atlas resources."""

import argparse
import csv
import hashlib
import io
import json
import re
from collections import defaultdict
from pathlib import Path
from zipfile import ZipFile

import duckdb
from rdflib.plugins.parsers.ntriples import unquote

ROOT = Path(__file__).resolve().parents[1]
EXPLORER = ROOT / "deploy/explorer/data"
EVIDENCE = ROOT / "research/evidence/agrovoc-skos-2026-12-04"
SHA256 = "ea97e6408fdf9f747ebd5de6fe535779658e5eaa4d3ff34384a75f875d8e696a"

FAO = b"<http://aims.fao.org/aos/agrovoc/"
AGR = b"<http://aims.fao.org/aos/agrontology#"
SKOS = b"<http://www.w3.org/2004/02/skos/core#"
RDF = b"<http://www.w3.org/1999/02/22-rdf-syntax-ns#"
SUBPROPERTY = b"<http://www.w3.org/2000/01/rdf-schema#subPropertyOf>"
RELATED = SKOS + b"related>"
CONCEPT = FAO + b"c_"
XDEF = FAO + b"xDef_"
PROPERTY = re.compile(re.escape(AGR) + rb"([A-Za-z][A-Za-z0-9]*)>")


def verify(source, digest):
    if hashlib.file_digest(source, "sha256").hexdigest() != digest:
        raise ValueError(f"Wrong SHA-256 for {source.name}")
    source.seek(0)


def related_properties(children):
    """Follow only Agrontology declarations from skos:related, even when declared last."""
    names = {RELATED: "related"}
    pending = [RELATED]
    while pending:
        for child in children.get(pending.pop(), ()):
            if child not in names and (match := PROPERTY.fullmatch(child)):
                names[child] = match[1].decode()
                pending.append(child)
    return names


def read_dump(lines):
    """Read the pinned one-triple-per-line layout. Never search inside literal text for links."""
    concepts, matches, relations = set(), [], []
    children = defaultdict(set)
    definitions, values, notes = [], {}, []
    prefixes = (CONCEPT, AGR, XDEF)
    for line in lines:
        if not line.startswith(prefixes):
            continue
        subject, predicate, obj = line.rstrip().removesuffix(b" .").split(b" ", 2)
        if subject.startswith(AGR):
            if predicate == SUBPROPERTY:
                children[obj].add(subject)
            continue
        if subject.startswith(XDEF):
            if predicate == RDF + b"value>" and obj.endswith(b'"@en'):
                values[subject] = obj
            continue
        if predicate == RDF + b"type>" and obj == SKOS + b"Concept>":
            concepts.add(subject)
        elif predicate == SKOS + b"exactMatch>" and obj.startswith(b"<"):
            matches.append((subject, obj[1:-1].decode()))
        elif obj.startswith(CONCEPT) and (predicate == RELATED or predicate.startswith(AGR)):
            relations.append((subject, predicate, obj))
        elif predicate in (SKOS + b"definition>", SKOS + b"scopeNote>"):
            if obj.startswith(XDEF):
                definitions.append((subject, predicate, obj))
            elif obj.endswith(b'"@en'):
                notes.append((subject, predicate, subject, obj))

    properties = related_properties(children)
    print(f"{len(concepts)} concepts, {len(properties) - 1} Agrontology subproperties of skos:related")
    notes.extend((a, p, d, values[d]) for a, p, d in definitions if d in values)
    return (
        [(a, iri) for a, iri in matches if a in concepts],
        [(a, properties[p], b) for a, p, b in relations if p in properties and a in concepts and b in concepts],
        notes,
    )


def held_keys(resources, candidates):
    """Join full IRIs before shortening them to the Explorer's local addresses."""
    pin = json.loads((EXPLORER / "inputs.json").read_bytes())["atlas"]["resources.parquet"]
    with resources.open("rb") as source:
        verify(source, pin)
    with (EXPLORER / "lists.tsv").open() as source:
        slugs = {
            "urn:ref:atlas-resource-scheme:" + row["scheme"]: row["slug"]
            for row in csv.DictReader(source, delimiter="\t")
            if row["slug"] in {"agrovoc", "lcsh", "nalt", "eurovoc", "gnd"}
        }
    with duckdb.connect(config={"threads": 2}) as db:
        rows = db.execute(
            "SELECT id, scheme FROM read_parquet(?) WHERE id IN (SELECT unnest(?))",
            [str(resources), sorted(candidates)],
        ).fetchall()
    return {iri: f"{slugs[scheme]}/{iri.rsplit('/', 1)[1]}" for iri, scheme in rows if scheme in slugs}


def local(iri):
    return iri[len(FAO) : -1].decode()


def tables(matches, relations, notes, held):
    exact = {(local(a), held[iri]) for a, iri in matches if iri in held}
    lcsh = {(a, key) for a, key in exact if key.startswith("lcsh/")}
    direct = {a for a, _ in lcsh}
    mapped = {a for a, _ in exact} | {key.split("/")[1] for key in held.values() if key.startswith("agrovoc/")}
    links = {(local(a), p, local(b)) for a, p, b in relations if local(a) in mapped and local(b) in mapped}
    texts = {
        (local(a), p[len(SKOS) : -1].decode(), local(source), " ".join(unquote(obj[1:-4].decode()).split()))
        for a, p, source, obj in notes
        if local(a) in direct
    }
    return {
        "agrovoc-lcsh-exact.tsv": (("concept", "heading"), lcsh),
        "agrovoc-bridges.tsv": (("concept", "endpoint"), exact - lcsh),
        "agrovoc-related.tsv": (("subject", "predicate", "object"), links),
        "agrovoc-definitions.tsv": (("concept", "predicate", "source", "text"), texts),
    }


def extract(archive, resources, out):
    with archive.open("rb") as source:
        verify(source, SHA256)
        with ZipFile(source) as zipped, zipped.open("agrovoc_lod.nt") as nt:
            matches, relations, notes = read_dump(io.BufferedReader(nt, buffer_size=1 << 20))
    candidates = {iri for _, iri in matches}
    candidates.update(iri[1:-1].decode() for a, _, b in relations for iri in (a, b))
    evidence = tables(matches, relations, notes, held_keys(resources, candidates))
    out.mkdir(parents=True, exist_ok=True)
    for name, (header, rows) in evidence.items():
        path = out / name
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
            writer.writerow(header)
            writer.writerows(sorted(rows))
        print(name, len(rows), path.stat().st_size, hashlib.sha256(path.read_bytes()).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("resources", type=Path)
    parser.add_argument("--out", type=Path, default=EVIDENCE)
    args = parser.parse_args()
    extract(args.archive, args.resources, args.out)
