import duckdb
import pytest
from read import Records, clean_popular_section, read_laws


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("220501(a)", "220501(a)"),
        ("2201)", "2201"),
        ("27)", "27"),
        ("552", "552"),
        ("220501(a))", "220501(a)"),
    ],
)
def test_clean_popular_section_preserves_balanced_subsections(raw, expected):
    assert clean_popular_section(raw) == expected


def test_read_laws_preserves_balanced_subsection_in_loose_law_names():
    records = Records()
    read_laws(duckdb.connect(), records)
    ted = records.at("law/ted-stevens-olympic-and-amateur-sports-act")
    assert ted is not None
    assert ted["x"]["names"][0][1] == [["36", "220501(a)"]]
    agri = records.at("law/department-of-agriculture-organic-act")
    assert agri is not None
    assert agri["x"]["names"][0][1] == [["7", "2201"]]
