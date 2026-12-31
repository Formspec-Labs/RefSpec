"""The packaged table of executive orders is what the publishers' files give, and reads their notes as they mean them."""

import json

import pytest

from refspec.registry.executive_orders import RESOURCE, executive_orders, order_changes, orders_ended
from tools import build_executive_orders as builder


@pytest.fixture(scope="module")
def pages():
    return builder.read_pages()


def test_the_resource_is_what_the_evidence_gives():
    made = builder.build()
    folder = builder.ROOT / "src/refspec" / RESOURCE
    assert {name: (folder / name).read_bytes() for name in made} == made


def test_every_order_has_a_title_and_a_president():
    orders = executive_orders()
    assert min(orders, key=builder.sort_key) == "7532"
    assert all(order.title and order.president and order.url.startswith("https:") for order in orders.values())
    assert all(order.signed for order in orders.values())
    assert orders["9066"].title.startswith("Authorizing the Secretary of War")
    assert (orders["9066"].signed, orders["9066"].president) == ("1942-02-19", "Franklin D. Roosevelt")
    assert orders["8596"].signed == "1940-11-18"
    for older in ("12287", "12400", "12498", "12543", "12623", "12663"):
        assert orders[older].url.startswith("https://web.archive.org/web/"), older


def test_a_title_does_not_start_with_an_order_that_has_no_number():
    orders = executive_orders()
    assert not [order for order in orders.values() if order.title.startswith("Executive Order No. ")]
    assert orders["9808"].title == "Establishing the President's Committee on Civil Rights"


def test_a_change_joins_two_different_orders_once():
    pairs = [(link.later, link.earlier) for link in order_changes()]
    assert len(pairs) == len(set(pairs)) and all(builder.sort_key(later) > builder.sort_key(earlier) for later, earlier in pairs)
    assert {link.change for link in order_changes()} == {"ended", "restored", "changed"}


@pytest.mark.parametrize(
    ("line", "said"),
    [
        ("Revoked by: EO 10452, May 1, 1953", [("revoked by", "10452")]),
        ("Revoked by: EO 1, May 1, 1953 (in part); EO 2, June 1, 1954", [("revoked by in part", "1"), ("revoked by", "2")]),
        ("Revokes in part: EO 7000, EO 7001", [("revokes in part", "7000"), ("revokes in part", "7001")]),
        # A remark about another order's fate is not about this one.
        ("Amended by: EO 5 (which was revoked by EO 6)", [("amended by", "5")]),
        # The committees end. Whether the order that set them up does is for its own note to say.
        ("Revokes advisory committees established by: EO 11145", [("amends", "11145")]),
        (
            "Revoked in part by: EO 12135, May 9, 1979; EO 12336, December 21, 1981 (together revokes all parts)",
            [("revoked by in part", "12135"), ("revoked by together", "12336")],
        ),
        ("Committee terminated by: EO 12258", []),
        ("Signed: May 1, 1953", []),
        ("See: EO 9630", [("see", "9630")]),
        ("Supersedes: 4601, March 1, 1927; EO 9260, October 29, 1942", [("supersedes", "4601"), ("supersedes", "9260")]),
    ],
)
def test_a_note_is_read_as_the_archives_mean_it(line, said):
    assert list(builder.relations(line)) == said


@pytest.mark.parametrize(
    ("under_the_first", "under_the_second", "change"),
    [
        ("Revoked by: EO 2, May 1, 1953", "", "ended"),
        ("Revoked by: EO 2, May 1, 1953", "Revokes in part: EO 1", "changed"),
        # The second order's list is about its whole subject. The first order's own note is about itself.
        ("Amended by: EO 2, May 1, 1953", "Revokes: EO 1", "changed"),
        ("Reinstated by: EO 2, May 1, 1953", "", "restored"),
        # Order 13354 was "revoked by EO 13470, read in conjunction with EO 12333", which says nothing of 12333.
        ("", "Revoked by: EO 3, July 30, 2008, read in conjunction with EO 1, December 4, 1981", None),
        # An order cannot act on one that is not signed yet. "Amends: EO 13286" stands under 12977 for "Amended by".
        ("Amends: EO 2, February 28, 2003", "", None),
    ],
)
def test_the_two_notes_on_a_change_are_weighed(under_the_first, under_the_second, change):
    found = builder.read_changes([("1", [under_the_first]), ("2", [under_the_second])])
    assert found.get(("2", "1")) == change and ("1", "2") not in found


def test_the_registers_notes_split_where_the_subject_changes():
    said = "Revokes: EO 1, May 1, 1950; EO 2, May 1, 1951; Amended by: EO 5 (in part); See: EO 6 Revoked by: EO 7"
    assert [list(builder.relations(line)) for line in builder.SUBJECT.split(said)] == [
        [("revokes", "1"), ("revokes", "2")], [("amended by in part", "5")], [("see", "6")], [("revoked by", "7")],
    ]
    pasted = "Superseded by: EO 12984 of December 28, 1995; Executive Order 12945;  Amendment to Executive Order No. 12640"
    assert [list(builder.relations(line)) for line in builder.SUBJECT.split(pasted)] == [
        [("superseded by", "12984")], [],
    ]


def test_false_revocation_removed_and_bare_supersession_recorded():
    pairs = {(link.later, link.earlier): link.change for link in order_changes()}
    assert ("12945", "12944") not in pairs
    assert pairs[("13830", "4601")] == "ended"


def test_an_order_that_was_put_back_is_not_over():
    over = orders_ended()
    assert {"12958", "13990", "14110"} <= over and not {"12333", "13957", "13690"} & over


def test_an_order_goes_by_its_printed_number_and_not_its_anchor(pages):
    page = "<a name=\"9819\"></a>9826 <br>Title of it<ul><li>Signed: January 31, 1947</li></ul>"
    assert [(number, anchor, title) for number, anchor, title, _ in builder.entries(page)] == [("9826", "9819", "Title of it")]
    assert pages["9826"][4] != "9826"


def test_missing_signing_day_requires_the_matching_amendment_note(pages):
    assert pages["11292"][1] is None
    order = executive_orders()["11292"]
    assert (order.signed, order.president, order.cite) == ("1966-08-01", "Lyndon B. Johnson", "31 FR 10447")
    original = pages["11157"]
    notes = [line.replace("EO 11292 ", "EO 11293 ") for line in original[5]]
    with pytest.raises(SystemExit, match="date of EO 11292"):
        builder.signed_on(pages | {"11157": (*original[:5], notes, original[6])})


def test_a_misprinted_date_is_repaired_only_when_its_own_page_settles_it():
    near = {str(n): ("", (1951, 7, n - 100), "", "1951", "", []) for n in range(101, 110)}
    assert builder.signed_on(near | {"105": ("", (1961, 7, 5), "", "1951", "", [])})[0]["105"] == "1951-07-05"
    assert builder.signed_on(near | {"105": ("", (1961, 1, 5), "", "1951", "", [])})[0]["105"] == ""
    assert builder.signed_on(near | {"105": ("", None, "", "1951", "", [])})[0]["105"] == ""


def test_the_same_order_in_other_words_stops_the_build(monkeypatch):
    twice = [("1", "1", "One title", []), ("1", "1", "Another title", [])]
    monkeypatch.setattr(builder, "entries", lambda page: twice)
    with pytest.raises(SystemExit, match="lists 1 again"):
        builder.read_pages()


def test_fetch_writes_the_columns_that_the_builder_reads(monkeypatch, tmp_path):
    row = {
        "executive_order_number": "14003", "document_number": "2021-01924", "publication_date": "2021-01-27",
        "signing_date": "2021-01-22", "title": "Protecting the Federal Workforce", "citation": "86 FR 7231",
        "president": {"identifier": "joe-biden", "name": "Joseph R. Biden Jr."},
        "disposition_notes": "Revokes: EO 13957, October 21, 2020\r\nRevoked by: EO 14171, January 20, 2025",
    }
    pages = {builder.SERVICE: {"results": [row], "next_page_url": "more"}, "more": {"results": []}}
    monkeypatch.setattr(builder, "get", lambda url: json.dumps(pages[url]))
    monkeypatch.setattr(builder, "REGISTER", tmp_path / "register.tsv")
    builder.fetch()
    held = builder.read_register()["14003"]
    assert (held["president"], held["cite"]) == ("Joseph R. Biden Jr.", "86 FR 7231")
    assert held["notes"] == "Revokes: EO 13957, October 21, 2020; Revoked by: EO 14171, January 20, 2025"
