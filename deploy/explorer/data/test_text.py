import json
from pathlib import Path

import pytest
from text import fold, place, tokens

CASES = json.loads((Path(__file__).parents[1] / "text-cases.json").read_text())


@pytest.mark.parametrize(("text", "want"), CASES["tokens"])
def test_words_match_the_shared_cases(text, want):
    assert tokens(text) == want


@pytest.mark.parametrize(("text", "want"), CASES["place"])
def test_each_text_is_filed_where_the_shared_cases_say(text, want):
    assert [*place(text)] == want


@pytest.mark.parametrize(("text", "want"), CASES["fold"])
def test_folded_names_match_the_shared_cases(text, want):
    assert fold(text) == want
