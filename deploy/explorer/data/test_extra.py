from collections import defaultdict

import pytest
from extra import STARTS, read_control_numbers, read_forms, read_orders, read_other_names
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
        # Four later orders each replaced it for one place, and it is too old to have a note of its own.
        ("6910", "Revoked or replaced, at least in part"),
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


def test_forms_use_the_reviewed_office_for_the_latest_request_or_historical_prefix(linked):
    _, found = linked
    offices = {
        "0584": "food-and-nutrition-administration",
        "0608": "economic-analysis-bureau",
        "0712": "navy-department",
        "0915": "health-resources-and-services-administration",
        "1293": "veterans-employment-and-training-service",
        "1515": "customs-service",
    }
    checked = defaultdict(int)
    for number, requests, code, before in read_control_numbers():
        if code not in offices or (code == "0584" and not requests):
            continue
        if code == "1515":
            assert before and not requests
        assert found[number]["runby"].keys() == {offices[code]}
        checked[code] += 1
    assert checked == {"0584": 50, "0608": 22, "0712": 13, "0915": 75, "1293": 8, "1515": 98}


def test_an_office_that_the_federal_register_lacks_is_named_on_the_form(linked):
    records, found = linked
    for row in records.rows:
        if row["list"] == "omb-form":
            code = row["x"].get("office")
            assert bool(code) or found[row["local"]]["runby"]


def test_oira_urls_retain_the_collection_and_source_without_inventing_a_scheme(linked):
    from extra import HELD_ON, RUNS, instrument_urls

    urls = [
        " https://example.gov/form ",
        "https://example.gov/form",
        "http://example.gov/another",
        "",
        "comments.ustr.gov ",
        "//example.gov",
        "javascript:alert(1)",
        "data:text/html,xyz",
        "https:///missing",
        "http://[invalid",
        "https://example.gov:bad",
        "https://user@example.gov/",
        "https://example.gov /form",
        "https://example.gov\n/form",
        "https://example.gov\\@elsewhere/",
    ]
    requests = [{"collections": [["Form", urls], ["Instructions", ["https://example.gov/form"]]]}]
    assert list(instrument_urls(requests)) == [
        ["Form", "https://example.gov/form"],
        ["Form", "http://example.gov/another"],
        ["Instructions", "https://example.gov/form"],
    ]
    records, _ = linked
    forms = [row["x"] for row in records.rows if row["list"] == "omb-form" and "urls" in row["x"]]
    assert all(x["urlsSource"] == [RUNS, HELD_ON] for x in forms)
    assert (len(forms), sum(len(x["urls"]) for x in forms)) == (1246, 4639)
    assert "urls" not in records.at("omb-form/0350-0015")["x"]
    assert records.at("omb-form/0420-0564")["x"]["urls"][0] == [
        "Online Donation Form",
        "https://www.peacecorps.gov/donate/peace-corps-fund/",
    ]


def test_past_approval_dates_do_not_change_oira_status(linked):
    records, _ = linked
    flagged = {row["local"]: row["x"]["requests"][0][1] for row in records.rows if row["x"].get("pastApprovalDate")}
    assert flagged == {
        "0925-0757": None,
        "2577-0255": "Active",
        "3046-0046": None,
        "3133-0196": None,
        "3206-0277": None,
    }
    assert not records.at("omb-form/1615-0126")["x"].get("pastApprovalDate")


def test_agency_codes_and_accounts_follow_only_reviewed_identity_links():
    from read import link_agencies

    records, sources = Records(), defaultdict(lambda: len(sources))
    lists = {k: {"date": "2026-08-15", "publisher": k} for k in ("ecfr-agency", "sam-org", "fcc-office")}

    def add(key):
        records.add(*key.split("/"), key)
        return records.keys[key]

    labor, department, office = map(add, ["agency/labor", "ecfr-agency/labor", "sam-org/office"])
    dol, cisa, mma = map(add, ["regsgov/DOL", "regsgov/CISA", "regsgov/MMA"])
    marine, sam = map(add, ["agency/marine-minerals-administration", "sam-org/labor"])
    account, direct = map(add, ["treasury-account/a", "treasury-account/b"])
    records.rows[marine]["x"]["codes"] = [["Treasury (CGAC)", "123"]]
    fcc, bureau = map(add, ["agency/federal-communications-commission", "fcc-office/space"])
    ambiguous, other = map(add, ["regsgov/XXX", "sam-org/other"])
    records.edges = [
        (dol, department, "same", "same", 0),
        (department, labor, "same", "same", 0),
        (office, cisa, "same", "same", 0),
        (office, labor, "parent", "children", 0),
        (marine, mma, "same", "same", 0),
        (labor, sam, "same", "same", 0),
        (sam, account, "accounts", "holders", 0),
        (sam, direct, "accounts", "holders", 0),
        (labor, direct, "accounts", "holders", 0),
        (ambiguous, department, "same", "same", 0),
        (ambiguous, other, "same", "same", 0),
        (other, marine, "same", "same", 0),
    ]
    before = len(records.edges)
    link_agencies(records, sources, lists)
    added = {(a, b, group): list(sources)[s] for a, b, group, _, s in records.edges[before:]}
    assert added.keys() == {
        (dol, labor, "same"),
        (labor, account, "accounts"),
        (bureau, fcc, "parent"),
    }
    assert added[dol, labor, "same"][0] == "rule"
    assert added[bureau, fcc, "parent"][0] == "stated"
    assert "via SAM.gov" in added[labor, account, "accounts"][1]
    assert records.rows[labor]["x"]["codes"] == [["Regulations.gov", "DOL"]]
    assert records.rows[marine]["x"]["codes"] == [["Treasury (CGAC)", "123"], ["Regulations.gov", "MMA"]]
    assert not {cisa, ambiguous} & {a for a, _, _ in added}


def test_opm_subelements_use_the_listed_department_without_linking_duplicate_departments():
    from read import link_agencies

    records, sources = Records(), defaultdict(lambda: len(sources))
    codes = ["AF", "AF02", "LC00", "LCCO", "DN", "DN00", "DNFE", "ST", "ST00", "RH", "RH00", "GAGP"]
    for code in codes:
        records.add("opm-agency", code, code)
    link_agencies(records, sources, {"opm-agency": {"date": "2026-08-04"}})

    # The former lookup only used XX00. Keep those links when both spellings exist.
    old = set()
    for code in codes:
        parent = code[:2] + "00"
        if len(code) == 4 and parent in codes and parent != code:
            old.add((code, parent))
    assert old == {("LCCO", "LC00"), ("DNFE", "DN00")}
    assert {(codes[a], codes[b]) for a, b, *_ in records.edges} == old | {("AF02", "AF")}
    assert len(records.edges) == 3
    for _, _, out, back, source in records.edges:
        assert (out, back) == ("parent", "children")
        kind, why, date = list(sources)[source]
        assert (kind, date) == ("rule", "2026-08-04")
        assert "first two characters" in why and "ending in 00" not in why
