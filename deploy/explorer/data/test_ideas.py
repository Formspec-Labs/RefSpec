import pytest
from ideas import plain, topic_words, walk

HEADINGS = [
    ("Kidneys--Diseases", ["renal disorder", "Kidney Diseases"], "Kidney diseases"),
    ("Air--Pollution", ["AIR POLLUTION"], "Air pollution"),
    ("Books--Prices", ["Books--Prices", "Prices, Books"], None),
    ("Coffee--Taxation", ["Coffee"], None),
]


@pytest.mark.parametrize(("heading", "names", "want"), HEADINGS)
def test_a_divided_heading_takes_a_plain_name_only_with_the_same_words(heading, names, want):
    assert plain(heading, names) == want


def test_a_topic_about_a_thing_and_its_products_is_about_the_thing():
    assert topic_words("Eggs and egg products") == "egg"
    assert topic_words("Meat and meat inspection") == "meat and meat inspection"
    assert topic_words("Lead (Metal)") == "lead"


def test_walks_are_shortest_and_give_up_after_the_most_steps():
    links = [[1, 2], [3], [4], [4], []]
    near = [{"w": to, "v": [], "s": []} for to in links]
    assert walk(near, 0, 4, 5) == [0, 2, 4]
    assert walk(near, 0, 4, 1) is None
    assert walk(near, 4, 0, 5) is None
