from collections import defaultdict

import pyarrow as pa
import pytest
from read import Records
from tables import SCHEMAS, as_table, cfr_place, read_tables
from writers import load, read_writers


@pytest.fixture(scope="module")
def tables():
    return {name: table.to_pylist() for name, table in read_tables().items()}


def test_a_missing_or_misplaced_value_stops_the_build():
    schema = SCHEMAS["usc-section-references"]
    assert as_table([(5, "552", 5, "551"), (1, "1", 5, "552")], schema)["title"].to_pylist() == [1, 5]
    with pytest.raises(ValueError, match="Missing cited_section"):
        as_table([(5, "552", 5, None)], schema)
    with pytest.raises((pa.ArrowInvalid, pa.ArrowTypeError)):
        as_table([("five", "552", 5, "551")], schema)


def test_every_link_ends_at_a_row_of_another_table(tables):
    laws = {row["law"] for row in tables["laws"]}
    sections = {(row["title"], row["section"]) for row in tables["usc-section-names"]}
    parts = {(row["cfr_title"], row["cfr_part"]) for row in tables["cfr-parts"]}
    agencies = {row["ecfr_agency"] for row in tables["ecfr-agencies"]}
    for name, columns, held in [
        ("law-code-sections", ("law",), laws),
        ("law-code-sections", ("title", "section"), sections),
        ("usc-section-moves", ("title", "section"), sections),
        ("usc-section-references", ("title", "section"), sections),
        ("usc-section-references", ("cited_title", "cited_section"), sections),
        ("cfr-part-authorities", ("cfr_title", "cfr_part"), parts),
        ("cfr-part-authorities", ("law",), laws),
        ("cfr-part-authorities", ("usc_title", "usc_section"), sections),
        ("cfr-part-citations", ("cited_title", "cited_part"), parts),
        ("cfr-part-agencies", ("cfr_title", "cfr_part"), parts),
        ("cfr-part-agencies", ("ecfr_agency",), agencies),
        ("ecfr-agencies", ("parent",), agencies),
    ]:
        ends = {tuple(row[c] for c in columns) for row in tables[name]} - {(None,) * len(columns)}
        assert ends <= (held if len(columns) > 1 else {(key,) for key in held}), (name, columns)


def test_each_authority_names_one_source_and_how_it_is_known(tables):
    rows = tables["cfr-part-authorities"]
    assert all(sum(row[k] is not None for k in ("law", "usc_section", "executive_order")) == 1 for row in rows)
    assert {row["basis"] for row in rows} == {"cited", "inside a cited range", "cited by page", "misprinted number"}
    # The note prints "Pub. L. 98-502, 88 Stat. 1561" and means 93-502, the Freedom of Information Act amendments.
    found = {
        row["law"]: row["basis"] for row in rows if (row["cfr_title"], row["cfr_part"]) == (17, "145") and row["law"]
    }
    assert found["93-502"] == "misprinted number"
    assert "98-502" not in found


def test_a_law_from_before_a_rewrite_leads_to_the_section_of_today(tables):
    rows = [r for r in tables["law-code-sections"] if (r["law"], r["title"], r["section"]) == ("89-487", 5, "552")]
    assert [(r["link"], r["former_citation"]) for r in rows] == [("moved", "5 U.S.C. § 1002")]


def test_part_agencies_say_what_the_explorer_says(tables):
    """The explorer adds the writers to its records by a road of its own."""
    records, numbers = Records(), defaultdict(lambda: len(numbers))
    _, _, review = load()
    for slug, found in review.items():
        records.add("ecfr-agency", slug, slug)
        for agency in {found["same"], found["writer"]} - {None}:
            if records.at(f"agency/{agency}") is None:
                records.add("agency", agency, agency)
    for row in tables["cfr-parts"]:
        records.add("cfr", f"{row['cfr_title']}-{row['cfr_part']}", row["heading"])
    read_writers(records, numbers)
    want = {
        (*cfr_place(records.rows[part]), records.rows[home]["list"], records.rows[home]["local"])
        for home, part, group, *_ in records.edges
        if group == "writes"
    }
    got = set()
    for row in tables["cfr-part-agencies"]:
        part = row["cfr_title"], row["cfr_part"]
        if row["agency"]:
            got.add((*part, "agency", row["agency"]))
        if row["agency_is"] != "the same agency":
            got.add((*part, "ecfr-agency", row["ecfr_agency"]))
        assert bool(row["agency"]) == bool(row["match_basis"])
    assert got == want
