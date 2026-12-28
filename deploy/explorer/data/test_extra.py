from collections import defaultdict

import pytest
from extra import STARTS, read_forms, read_orders, read_other_names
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


@pytest.mark.parametrize(
    ("order", "status"),
    [
        # Order 12534 says that it revokes the committee this one set up. This order's own note says it was revoked.
        ("12332", "Revoked or replaced"),
        # Two orders each revoked a part, "together" all of it.
        ("12050", "Revoked or replaced"),
        # Both notes say superseded, next to an earlier line that says in part.
        ("11671", "Revoked or replaced"),
        # The later order says in part. This order's own note says revoked in part, and superseded.
        ("12773", "Revoked or replaced"),
        # The later order says in part, and nothing in this order's own note does. It stays open.
        ("8016", None),
    ],
)
def test_an_order_is_revoked_when_its_own_note_says_so(linked, order, status):
    assert linked[0].at(f"eo/{order}").get("status") == status


def test_the_latest_request_comes_first(linked):
    records, found = linked
    request = records.at("omb-form/1615-0126")["x"]["requests"][0]
    assert request == ["202302-1615-004", "Active", "2023-10-25", "2026-11-30"]
    # Every request held for this one is another agency's to use the credit union regulator's form.
    assert found["3133-0196"]["runby"] == {
        "national-credit-union-administration": ("rule", STARTS),
    }


def test_the_search_box_knows_the_names_that_other_lists_use():
    records = Records()
    agency = records.keys[f"agency/{records.add('agency', 'energy-department', 'Energy Department')['local']}"]
    records.add("ecfr-agency", "energy-department", "Department of Energy")
    records.edges.append((records.keys["ecfr-agency/energy-department"], agency, "same", "same", 0))
    # The Regulations.gov code NSA is linked to an agency that the Federal Register lists beside the one of that name.
    security, shipping = (
        records.keys[f"agency/{records.add('agency', local, name)['local']}"]
        for local, name in (("nsa", "National Security Agency"), ("shipping", "National Shipping Authority"))
    )
    records.add("regsgov", "NSA", "National Security Agency")
    records.edges.append((records.keys["regsgov/NSA"], shipping, "same", "same", 0))
    records.add("law", "104-191", "Health Insurance Portability and Accountability Act of 1996")
    for year in (1946, 1980):
        records.add("law", str(year), f"Foreign Service Act of {year}")
    about = "The Health Insurance Portability and Accountability Act (HIPAA) and the Foreign Service Act (FSA)"
    records.add("omb-form", "0938-1", "Privacy", about=about)
    read_other_names(records)
    assert records.rows[agency]["also"] == ["Department of Energy"]
    assert not records.rows[shipping]["also"] and not records.rows[security]["also"]
    assert records.at("law/104-191")["also"] == ["HIPAA"]
    assert not records.at("law/1946")["also"] and not records.at("law/1980")["also"]


def test_a_form_leads_to_its_agency_and_says_how(linked):
    records, found = linked

    def sources(local):
        form = records.keys[f"omb-form/{local}"]
        return {source for a, _, group, _, source in records.edges if a == form and group == "runby"}

    old = next(row["local"] for row in records.rows if row["list"] == "omb-form" and row["status"])
    # OIRA states the first form's code. The second number has only its digits. One reader matched both codes to agencies.
    assert len(sources("1615-0047")) == len(sources(old)) == 2
    assert len(sources("1615-0047") & sources(old)) == 1
    assert found["0693-0103"]["runby"].keys() == {agency_codes()["0693"].agency}


def test_an_office_that_the_federal_register_lacks_is_named_on_the_form(linked):
    records, found = linked
    for row in records.rows:
        if row["list"] == "omb-form":
            code = row["x"].get("office")
            assert bool(code) or found[row["local"]]["runby"]
