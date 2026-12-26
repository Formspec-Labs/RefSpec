import json
import zlib
from pathlib import Path

import pytest
from text import fold, tokens

CASES = json.loads((Path(__file__).parents[1] / "text-cases.json").read_text())


@pytest.mark.parametrize(("text", "want"), CASES["tokens"])
def test_words_match_the_shared_cases(text, want):
    assert tokens(text) == want


@pytest.mark.parametrize(("text", "want"), CASES["crc32"])
def test_hashes_match_the_shared_cases(text, want):
    assert zlib.crc32(text.encode()) == want


@pytest.mark.parametrize(("text", "want"), CASES["fold"])
def test_folded_names_match_the_shared_cases(text, want):
    assert fold(text) == want
