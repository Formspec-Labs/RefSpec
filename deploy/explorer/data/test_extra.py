from collections import defaultdict

import pytest
from extra import read_forms, read_orders
from read import Records

from refspec.registry.omb_inventory import agency_codes


@pytest.fixture(scope="module")
def linked():
    """The orders and forms, and record -> group -> record -> (kind, who says it) for the links they start."""
    records, sources = Records(), defaultdict(lambda: len(sources))
    for slug in {code.agency for code in agency_codes().values()} - {""}:
        records.add("agency", slug, slug)
    read_orders(records, sources)
    read_forms(records, sources)
    named = {number: source for source, number in sources.items()}
    found = defaultdict(lambda: defaultdict(dict))
    for a, b, group, _, source in records.edges:
        found[records.rows[a]["local"]][group][records.rows[b]["local"]] = named[source][:2]
    return records, found


def test_an_order_has_its_title_and_what_later_orders_did(linked):
    records, found = linked
    order = records.at("eo/10340")
    assert order["x"]["president"] == "Harry S. Truman" and "archives.gov" in order["uri"]
    assert records.at("eo/14144")["uri"] == "https://www.federalregister.gov/executive-order/14144"
    assert found["13526"]["ended"]["12958"] == ("stated", "Office of the Federal Register")
    assert records.at("eo/12958")["status"] == "Revoked or replaced"
    # Order 13470 amended 12333, which still stands. 14171 put 13957 back in force after 14003 had revoked it.
    assert "12333" in found["13470"]["changed"] and not records.at("eo/12333").get("status")
    assert "13957" in found["14003"]["ended"] and "13957" in found["14171"]["restored"]
    assert not records.at("eo/13957").get("status")


def test_an_order_from_before_the_title_tables_is_only_a_number(linked):
    records, _ = linked
    assert records.at("eo/7523")["label"] == "Executive Order 7523" and not records.at("eo/7523")["x"]


def test_a_form_leads_to_its_agency_and_says_how(linked):
    records, found = linked
    assert found["1615-0047"]["runby"] == {
        "u-s-citizenship-and-immigration-services": ("stated", "Office of Information and Regulatory Affairs")
    }
    # The latest request decides, not the digits that start the number.
    assert found["0693-0103"]["runby"].keys() == {agency_codes()["0693"].agency}
    old = next(row for row in records.rows if row["list"] == "omb-form" and row["status"])
    assert {kind for kind, _ in found[old["local"]]["runby"].values()} <= {"rule"}


def test_an_office_that_the_federal_register_lacks_is_named_on_the_form(linked):
    records, found = linked
    for row in records.rows:
        if row["list"] == "omb-form":
            code = row["x"].get("office")
            assert bool(code) or found[row["local"]]["runby"]
