"""Offline exact lookup in dated OIRA inventory reports."""

from __future__ import annotations

import bz2
import csv
import hashlib
import json
import re
from dataclasses import dataclass
from functools import cache
from importlib.resources import files
from types import MappingProxyType

SOURCE_URL = "https://www.reginfo.gov/public/do/PRAXML?type=inventory"
SOURCE_SHA256 = "sha256:6c541fda851a125fde79d8ec4b95663615feb757d1945d5072fcd349065161bf"
SOURCE_BYTES = 104_886_624
REPORT_DATE = "2026-11-29"
RESOURCE = "resources/omb_inventory/2026-11-29/requests.json.bz2"
RESOURCE_SHA256 = "sha256:1cd0460391528d60bed1f1f6eb3e2b950f365722aba1b1e6dcb4cdc56d15cba5"

HISTORICAL_REPORT_DATE = "2001-01-03"
HISTORICAL_INDEX_URL = "https://clintonwhitehouse4.archives.gov/textonly/library/omb/OMBINV.html"
HISTORICAL_RESOURCE = "resources/omb_inventory/2001-01-03/control-numbers.txt"
HISTORICAL_RESOURCE_SHA256 = "sha256:078c541928a463cb0096f9ab3dd0f3e833cb82c3999a9f627449f69ce3fa9ac6"

# OIRA's codes for agencies, each with the Federal Register's agency. tools/build_omb_agencies.py makes it.
AGENCY_REPORT_DATE = "2026-12-27"
AGENCY_RESOURCE = "resources/omb_inventory/2026-12-27/agencies.tsv"

# USCIS prints "OMB No.1615-0047" on Form I-9 and "OMB No. 1615-0040" on Form I-765.
_OMB_CONTROL = re.compile(
    r"OMB\s+(?:Control\s+)?(?:Number(?:\s*:\s*|\s+)|No\.\s*:?\s*)([0-9]{4}-[0-9]{4})",
    re.ASCII | re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class InventoryCollection:
    title: str
    instrument_urls: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class InventoryRequest:
    reference: str
    agency_code: str
    title: str
    status: str | None
    concluded_date: str
    expiration_date: str
    collections: tuple[InventoryCollection, ...]


@dataclass(frozen=True, slots=True)
class InventoryLookup:
    control_number: str
    requests: tuple[InventoryRequest, ...]
    history_url: str
    publisher: str
    report_date: str
    source_url: str
    source_sha256: str
    source_bytes: int


@cache
def _directory() -> dict:
    payload = files("refspec").joinpath(RESOURCE).read_bytes()
    if "sha256:" + hashlib.sha256(payload).hexdigest() != RESOURCE_SHA256:
        raise ValueError("OMB inventory resource digest mismatch")
    return json.loads(bz2.decompress(payload))


def lookup_omb_control_number(text: str) -> InventoryLookup | None:
    """Read an explicitly labeled number. An empty request list is scoped to this report."""
    match = _OMB_CONTROL.fullmatch(text.strip())
    if match is None:
        return None
    number = match[1]
    directory = _directory()
    requests = tuple(
        InventoryRequest(
            **row["request"],
            collections=tuple(InventoryCollection(title, tuple(urls)) for title, urls in row["collections"]),
        )
        for row in directory["numbers"].get(number, ())
    )
    # Publisher history navigation uses the control number. The XML's own URLs
    # belong to collection instruments and are retained separately above.
    history = f"https://www.reginfo.gov/public/do/PRAOMBHistory?ombControlNumber={number}"
    return InventoryLookup(number, requests, history, **directory["source"])


@dataclass(frozen=True, slots=True)
class AgencyCode:
    """``agency`` is the Federal Register's slug. ``match`` is "same", or "part" when the Federal Register does not list
    the office and the match is the department it belongs to. Both are empty for a code that nothing matches."""

    code: str
    name: str
    acronym: str
    agency: str
    match: str


@cache
def agency_codes() -> MappingProxyType[str, AgencyCode]:
    text = files("refspec").joinpath(AGENCY_RESOURCE).read_text("utf8")
    return MappingProxyType({row["code"]: AgencyCode(**row) for row in csv.DictReader(text.splitlines(), delimiter="\t")})


def control_number_codes() -> set[str]:
    """Every agency code that a request carries or a control number starts with."""
    held = _directory()["numbers"]
    asked = {row["request"]["agency_code"] for rows in held.values() for row in rows}
    return asked | {number[:4] for number in held.keys() | _historical_numbers()}


@cache
def _historical_numbers() -> frozenset[str]:
    payload = files("refspec").joinpath(HISTORICAL_RESOURCE).read_bytes()
    if "sha256:" + hashlib.sha256(payload).hexdigest() != HISTORICAL_RESOURCE_SHA256:
        raise ValueError("historical OMB inventory resource digest mismatch")
    return frozenset(payload.decode("ascii").splitlines())


def lookup_omb_inventory_membership(text: str, *, report_date: str) -> bool | None:
    """Read listed membership on a pinned report date.

    False means absent from the named report. None means the text does not
    name an explicitly labeled control number. Other dates are unavailable.
    """
    match = _OMB_CONTROL.fullmatch(text.strip())
    if match is None:
        return None
    if report_date == REPORT_DATE:
        return match[1] in _directory()["numbers"]
    if report_date == HISTORICAL_REPORT_DATE:
        return match[1] in _historical_numbers()
    raise ValueError(f"OMB inventory is unavailable for report date {report_date!r}")
