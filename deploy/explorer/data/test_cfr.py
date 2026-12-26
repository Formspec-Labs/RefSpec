import pytest
from cfr import GONE, INDEX, PARTS, SUBJECTS, compare, in_force, read_places, read_rows, read_terms


def node(type_, identifier, heading, label=None, reserved=False, children=()):
    label = label or f"{type_.capitalize()} {identifier}\N{EM DASH}{heading}"
    return {
        "type": type_, "identifier": identifier, "label": label, "label_description": heading,
        "reserved": reserved, "children": list(children),
    }  # fmt: skip


@pytest.mark.parametrize(
    ("part", "want"),
    [
        (node("part", "15", "Financial\n Data &amp; <I>Such</I>"), ("15", "Financial Data & Such")),
        (node("part", "105-10", "Nondiscrimination"), ("105-10", "Nondiscrimination")),
        # The publisher writes some headings without the dash.
        (node("part", "753", "Part 753 Data", label="Part 753 Data"), ("753", "Data")),
        (node("part", "681", "Loans", label=" Part 681\N{EM DASH}Loans"), ("681", "Loans")),
        (node("part", "49", "XXX"), None),
        (node("part", "104", "Reserved [Note]"), None),
        (node("part", "350", "Anything", reserved=True), None),
        (node("part", "1200-1219", "Accounts", label="Parts 1200-1219\N{EM DASH}Accounts"), None),
        (node("part", "60-40", "60-50"), None),
        (node("part", "ECFR1a48", "72 COLREGS", label="Special Note\N{EM DASH}72 COLREGS"), None),
    ],
)
def test_only_parts_with_rules_in_force_count(part, want):
    tree = node("title", "12", "Banks", children=[node("chapter", "I", "Comptroller", children=[part])])
    assert read_places(tree) == ([(want[0], {"chapter": "I"}, want[1])] if want else [])


RULE = b"""<RULE><LSTSUB><HD>List of Subjects</HD>
<CFR>12 CFR Part 15</CFR><P>Banks, banking, Securities.</P>
<CFR>12 CFR Parts 150 and 315</CFR><P>Credit.</P>
<CFR>17 CFR Part 15</CFR><P>Brokers.</P></LSTSUB></RULE>"""
TOPICS = ["Banks, banking", "Brokers", "Credit", "Securities"]


@pytest.mark.parametrize(
    ("title", "part", "want"),
    [
        ("12", "15", ["Banks, banking", "Securities"]),
        ("12", "315", ["Credit"]),
        ("17", "15", ["Brokers"]),
        ("12", "31", []),
    ],
)
def test_a_part_gets_only_the_subjects_under_its_own_heading(title, part, want):
    assert read_terms(RULE, title, part, TOPICS, alone=False) == want


@pytest.mark.parametrize(("alone", "want"), [(True, ["Credit"]), (False, [])])
def test_a_list_without_headings_counts_only_for_a_rule_on_one_part(alone, want):
    assert (
        read_terms(b"<RULE><LSTSUB><HD>List of Subjects</HD><P>Credit.</P></LSTSUB></RULE>", "1", "2", TOPICS, alone)
        == want
    )


def test_the_files_agree():
    parts = {(r["title"], r["part"]): r for r in read_rows(PARTS)}
    assert len(parts) == len(read_rows(PARTS))
    assert {r["state"] for r in parts.values()} == {"", GONE, INDEX}
    assert all(r["edition"] and r["heading"] for r in parts.values())
    named = {key: r["subjects"] for key, r in parts.items() if r["subjects"] not in ("", INDEX) and not r["state"]}
    assert named == {(r["title"], r["part"]): r["rule"] for r in read_rows(SUBJECTS)}


def test_a_part_that_left_is_not_reported_again():
    assert {r["state"] for r in in_force()} == {""}


def test_every_kind_of_change_is_reported():
    row = {"subtitle": "", "chapter": "I", "subchapter": "", "heading": "Seals"}
    before = {("1", "1"): row, ("1", "2"): row, ("1", "3"): row, ("1", "4"): row}
    after = {
        ("1", "1"): row,
        ("1", "2"): row | {"heading": "Flags"},
        ("1", "3"): row | {"chapter": "II"},
        ("1", "5"): row,
    }
    assert sorted(compare(before, after)) == [
        "Gone: 1 CFR 4, Seals",
        "Moved: 1 CFR 3, Seals",
        "New: 1 CFR 5, Seals",
        "Renamed: 1 CFR 2, from Seals to Flags",
    ]
