import pytest

from refspec.subdivided_headings import narrower_heading


@pytest.mark.parametrize(
    ("broader", "narrower"),
    [
        ("Trees", "Trees--Research"),
        ("Evolution (Biology)", "Evolution (Biology)--Research"),
        ("Law and legislation", "Children--Law and legislation--U.S. states"),
        ("Etymology--Names", "English language--Old English--Etymology--Names"),
        ("Brides--Religious aspects", "Brides--Religious aspects--Judaism"),
        ("trees", "Trees --  Research"),
    ],
)
def test_a_heading_with_further_parts_is_the_narrower_one(broader, narrower):
    assert narrower_heading(broader, narrower) == narrower
    assert narrower_heading(narrower, broader) == narrower


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("Trees", "Trees"),
        ("Trees", "Tree houses--Research"),  # A word in common is not a part in common.
        ("Isar River (Germany)", "Germany--Isar River Region"),
        ("States", "Abused children--Services for--U.S. states"),
        ("Research--Trees", "Trees--Germany--Research"),  # The same parts in another order can mean something else.
        ("Trees--Diseases", "Trees--Research"),
        ("Trees--Research", "Research--Trees"),
    ],
)
def test_other_headings_settle_nothing(one, other):
    assert narrower_heading(one, other) is None
    assert narrower_heading(other, one) is None
