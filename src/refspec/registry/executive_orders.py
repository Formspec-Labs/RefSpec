"""Executive orders by number: title, signing date, president, and what later orders did to them.

The table runs from order 7532 of January 1937, where the National Archives' title tables start. An earlier order has no
official title table, and :mod:`refspec.registry.eo_roster` answers only whether its number is known. A number that is
missing here is not thereby absent: the roster decides that.

``tools/build_executive_orders.py`` makes the resource from ``research/evidence/executive-orders-2026-12-27``.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from functools import cache
from importlib.resources import files
from types import MappingProxyType

RESOURCE = "resources/executive_orders"
AS_OF = "2026-12-25"  # The newest Federal Register file. The Archives' pages are from 2026-12-27.


@dataclass(frozen=True, slots=True)
class ExecutiveOrder:
    order: str
    title: str
    signed: str
    president: str
    cite: str
    url: str


@dataclass(frozen=True, slots=True)
class OrderChange:
    """``change`` is "ended" when the later order revoked or replaced the whole earlier one, "restored" when it put a
    revoked order back in force, and "changed" for all else, such as an amendment or a revocation in part."""

    later: str
    earlier: str
    change: str


def _read(name: str, kind: type) -> list:
    text = files("refspec").joinpath(RESOURCE, name).read_text("utf8")
    return [kind(**row) for row in csv.DictReader(text.splitlines(), delimiter="\t")]


@cache
def executive_orders() -> MappingProxyType[str, ExecutiveOrder]:
    return MappingProxyType({order.order: order for order in _read("orders.tsv", ExecutiveOrder)})


@cache
def order_changes() -> tuple[OrderChange, ...]:
    return tuple(_read("changes.tsv", OrderChange))


def _place(order: str) -> tuple[int, str]:
    digits = order.partition("-")[0]
    return int(digits), order


@cache
def orders_ended() -> frozenset[str]:
    """Orders that a later one revoked or replaced as a whole, and that none has put back in force since."""
    last = {}
    for link in sorted(order_changes(), key=lambda link: _place(link.later)):
        if link.change != "changed":
            last[link.earlier] = link.change
    return frozenset(order for order, change in last.items() if change == "ended")
