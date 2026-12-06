"""Facade over spicy-docs' GovInfo package grammars for RefSpec consumers.

The GovInfo collection grammars live in ``spicy_docs.sources.govinfo.bodies``
and some are module-private there. This module is the one place RefSpec reads
them, so typed keys and registry code never import private spicy-docs symbols
directly; a rename upstream breaks exactly one import site.
"""

from __future__ import annotations

from spicy_docs.sources.govinfo.bodies import _GRAMMARS, GovInfoBodySourceError, _collection_of, parse_package_id

__all__ = [
    "GovInfoBodySourceError",
    "collection_of",
    "known_collections",
    "parse_package_id",
]


def known_collections() -> frozenset[str]:
    """Collection codes whose package IDs spicy-docs parses with a full grammar."""
    return frozenset(_GRAMMARS)


def collection_of(package_id: str) -> str | None:
    """The leading collection code of a package ID, when spicy-docs recognizes one."""
    return _collection_of(package_id)
