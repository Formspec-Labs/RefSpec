import json
import zlib
from pathlib import Path

import pytest
from text import tokens

CASES = json.loads((Path(__file__).parents[1] / "text-cases.json").read_text())


@pytest.mark.parametrize(("text", "want"), CASES["tokens"])
def test_words_match_the_shared_cases(text, want):
    assert tokens(text) == want


@pytest.mark.parametrize(("text", "want"), CASES["crc32"])
def test_hashes_match_the_shared_cases(text, want):
    assert zlib.crc32(text.encode()) == want
