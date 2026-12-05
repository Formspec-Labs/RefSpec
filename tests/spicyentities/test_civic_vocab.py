"""The shared civic vocabulary parses strictly and maps to no defunct terms."""

from __future__ import annotations

from pathlib import Path

import pytest
from rdflib import RDF, RDFS, Graph, URIRef
from rdflib.plugins.parsers.notation3 import BadSyntax

CIVIC_VOCAB_PATH = Path(__file__).resolve().parents[2] / "src" / "refspec" / "resources" / "vocab" / "civic.ttl"


def test_civic_vocabulary_parses_strictly_in_rdflib_and_optional_pyoxigraph() -> None:
    assert CIVIC_VOCAB_PATH.is_file()
    raw_bytes = CIVIC_VOCAB_PATH.read_bytes()
    malformed = raw_bytes + b"\n<urn:broken> <urn:predicate> [ .\n"

    try:
        import pyoxigraph  # type: ignore[import-not-found]
    except ImportError:
        pyoxigraph = None
    if pyoxigraph is not None:
        triples = list(pyoxigraph.parse(input=raw_bytes, format=pyoxigraph.RdfFormat.TURTLE, lenient=False))
        assert len(triples) >= 15
        with pytest.raises(SyntaxError):
            list(pyoxigraph.parse(input=malformed, format=pyoxigraph.RdfFormat.TURTLE, lenient=False))

    graph = Graph()
    graph.parse(data=raw_bytes.decode("utf-8"), format="turtle")
    assert len(graph) >= 15
    with pytest.raises(BadSyntax):
        Graph().parse(data=malformed.decode("utf-8"), format="turtle")
    ns = "urn:spicyentities:vocab:"
    for cls_name in ("CivicPerson", "CivicOrganization", "RegulatoryLegislativeBridge"):
        assert (URIRef(ns + cls_name), RDF.type, RDFS.Class) in graph
    for prop_name in ("authorizingBill", "statutoryAuthority"):
        assert (URIRef(ns + prop_name), RDF.type, RDF.Property) in graph

    # The urn:ddk:vocab: terms this file once skos:exactMatch'd no longer exist;
    # the vocabulary must reference nothing in that namespace.
    for triple in graph:
        for term in triple:
            assert not str(term).startswith("urn:ddk:vocab"), triple
