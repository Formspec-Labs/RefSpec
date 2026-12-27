"""What a regulation's authority note and a Code section's own text cite."""

import re

import duckdb
import pytest
from build import Sources
from cfr import PARTS, read_rows
from extra import BY_PAGE, MISPRINT, cited_orders, closed_up, read_authorities, read_orders
from pages import Pages
from read import REFERENCES, Records, in_quotes, read_code_sections, read_laws, read_references

# The pattern that `cited_orders` replaced, kept to compare the two.
OLD_ORDER = re.compile(r"\b(?:E\.\s?O\.?|Executive Orders?\.?|EO)\s*(?:Nos?\.\s*)?(\d{1,2},\d{3}|\d{4,5})(?!\d)")


def old_orders(text):
    return {number.replace(",", "") for number in OLD_ORDER.findall(text)}


@pytest.fixture(scope="module")
def notes():
    return {f"{r['title']}-{r['part']}": closed_up(r["authority"]) for r in read_rows(PARTS) if r["authority"]}


@pytest.fixture(scope="module")
def pages():
    return Pages.read()


@pytest.fixture(scope="module")
def links():
    """Every link from an authority note or a Code section, as address -> kind -> address -> sources."""
    db, records, sources = duckdb.connect(), Records(), Sources()
    read_code_sections(db, records, read_laws(db, records))
    read_references(db, records, sources)
    read_orders(records, sources)
    read_authorities(records, sources)
    names, said = {index: key for key, index in records.keys.items()}, list(sources)
    found = {}
    for a, b, out, back, source in records.edges:
        for here, there, kind in ((a, b, out), (b, a, back)):
            found.setdefault(names[here], {}).setdefault(kind, {}).setdefault(names[there], []).append(said[source])
    return found


def test_the_shared_reader_finds_every_order_the_old_pattern_did(notes):
    changed = {}
    for part, note in notes.items():
        old, new = old_orders(note), cited_orders(note)
        if old != new:
            changed[part] = (sorted(old - new), sorted(new - old))
    assert changed == {
        "5-9301": ([], ["12600", "13392"]),  # "Exec. Order 12600"
        "22-64": ([], ["12048"]),  # "Executive Orders 11034 and 12048"
        "34-84": ([], ["12549", "12689"]),  # "E.O.s 12549 and 12689"
        "45-32": ([], ["12988", "13808"]),  # "E.O. 12866, 12988, 13808"
    }


@pytest.mark.parametrize(
    ("note", "orders"),
    [
        ("E.O. 11246, 3 CFR, 1964-1965 Comp., p. 339", {"11246"}),
        ("Executive Order. 12,600, 52 FR 23781", {"12600"}),
        ("E.O. 10530, 19 FR 2709, 1954-1958 Comp.", {"10530"}),
        ("EO 1311, 42 U.S.C. 1302", {"1311"}),
        ("GEO 12345; sec. 12345; Secretary's Order 12-71", set()),
        ("E.O. 123456", set()),
        ("E.O. 12,60", set()),
        ("E.O. 12600-1", {"12600"}),
    ],
)
def test_an_order_is_read_only_from_its_own_number(note, orders):
    assert cited_orders(note) == orders


@pytest.mark.parametrize(
    ("volume", "page", "law"),
    [
        (80, 379, "89-554"),  # Inside the law that enacted title 5
        (63, 390, "1949:288"),  # Section 205(c) of the Federal Property and Administrative Services Act of 1949
        (49, 1967, "1936:831"),  # The first page of the Oklahoma Indian Welfare Act
        (60, 237, None),  # Another act ends on the first page of the Administrative Procedure Act
        (80, 5, None),  # Three laws begin here
        (69, 666, None),  # One act ends here and the next begins
        (100, 3400, None),  # The two lists disagree
        (84, 2086, None),  # A reorganization plan, printed after the laws
        (12, 1, None),
    ],
)
def test_a_page_stands_for_a_law_only_when_no_other_could_be_on_it(pages, volume, page, law):
    assert pages.law(volume, page) == law


def test_the_two_lists_of_pages_agree(pages):
    agree = differ = 0
    for volume in pages.starts:
        for key, held in pages.acts.get(volume, {}).items():
            for page in held:
                here, _, first = pages.around(volume, page)
                if len(here) == 1 and not first and min(held) < page < max(held):
                    agree, differ = agree + (here == [key]), differ + (here != [key])
    assert agree > 20_000
    assert differ < agree / 200


def test_a_misprinted_law_number_is_set_right_only_when_its_page_settles_it(pages, notes):
    meant = {(part, *pair) for part, note in notes.items() for pair in pages.cited(note)[1].items()}
    assert meant == {
        ("8-103", "112-45", "112-54"),
        ("12-615", "103-399", "100-399"),
        ("12-628", "103-399", "100-399"),
        ("17-145", "98-502", "93-502"),
        ("22-1503", "95-533", "96-533"),
        ("25-124", "103-402", "103-412"),
        ("29-1625", "99-502", "99-592"),
        ("49-303", "105-159", "106-159"),
        ("49-575", "104-414", "106-414"),
    }


@pytest.mark.parametrize(
    "note",
    [
        "Pub. L. 89-80, 79 Stat. 254",  # The last page of 89-80, where 89-81 begins
        "Pub. L. 110-279, 122 Stat. 2602",  # Off by two pages, where the law before begins
        "Pub. L. 90-247, 88 Stat. 559",  # The page of a law that changed it
        "Pub. L. 101-649, 104 Stat. 4878",  # A misprinted page
        "Pub. L. 111-203, 124 Stat. 1326",
        "86 Stat. 815, Pub. L. 92-500",  # The page before the law begins, where another one does
    ],
)
def test_a_law_number_beside_a_page_that_does_not_fit_adds_no_link(pages, note):
    assert pages.cited(note) == (set(), {})


def test_a_note_leads_to_the_law_on_the_page_it_cites(links):
    [[kind, how, _]] = links["cfr/48-1413"]["authority"]["law/1949-ch288"]
    assert (kind, how) == ("rule", BY_PAGE)
    laws = links["cfr/17-145"]["authority"]
    assert "law/98-502" not in laws
    assert laws["law/93-502"][0][1] == MISPRINT
    # A law named by number needs no rule.
    assert {kind for kind, *_ in links["cfr/10-430"]["authority"]["usc/42-6291"]} == {"stated"}


def test_a_regulation_leads_to_the_parts_its_note_cites(links):
    assert "cfr/28-14" in links["cfr/10-1014"]["cites"]
    assert "cfr/10-1014" in links["cfr/28-14"]["citedby"]
    # "3 CFR 142" is a page in a volume of orders.
    assert not any(key.startswith("cfr/3-") for key in links["cfr/18-1"].get("cites", ()))
    assert all(here not in kinds.get("cites", ()) for here, kinds in links.items())
    count = sum(len(kinds.get("cites", ())) for here, kinds in links.items() if here.startswith("cfr/"))
    assert count == 974


def test_a_section_leads_to_the_sections_its_text_cites(links):
    assert "usc/42-12133" in links["usc/2-1331"]["cites"]
    assert len(links["usc/5-552"]["citedby"]) == 362
    held = duckdb.sql(
        f"SELECT count(*), count(DISTINCT (title, section, to_title, to_section)) FROM {in_quotes(REFERENCES)}"
    )
    assert held.fetchone() == (60_452, 60_452)
    count = sum(len(kinds.get("cites", ())) for here, kinds in links.items() if here.startswith("usc/"))
    assert count == 59_922
