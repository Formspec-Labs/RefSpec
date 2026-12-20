"""Read the pinned county-change view without loading a registry or any county population."""

from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path

from refspec.atlas.agency_projection import current_successor_rows
from refspec.input_pin import read_verified_file_pin


def read_county_view(path: Path, *, sha256: str, byte_length: int) -> dict:
    """Use a caller's independently selected pin. Raw Census sources are only needed for rebuilding."""
    payload = read_verified_file_pin(path, expected_sha256=sha256, expected_byte_length=byte_length)
    view = json.loads(payload)
    if view["schemaVersion"] != "1.0" or view["recordType"] != "CountySuccessionView":
        raise ValueError("Expected CountySuccessionView 1.0")
    return view


def county_successors(
    view: dict, *, as_of: date, known_at: datetime,
) -> list[dict[str, str]]:
    """One pair per reachable replacement of a retired county code at both requested dates.

    A change may be known long after its effective date. Boundary adjustments of
    continuing counties never retire their identifiers. Empty results supply no
    successor information and cannot confirm that an arbitrary code is valid.
    """
    if known_at.utcoffset() is None:
        raise ValueError("known_at must include a time zone")
    edges = [
        {"originals": [event["original"]], "result": code}
        for event in view["events"]
        if date.fromisoformat(event["effective_on"]) <= as_of
        and datetime.fromisoformat(event["recorded_at"]) <= known_at
        for code in event["results"]
    ]
    return list(current_successor_rows(edges))
