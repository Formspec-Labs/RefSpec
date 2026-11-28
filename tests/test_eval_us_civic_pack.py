"""The paired decision uses repeat-level results and does not net false positives."""

import hashlib
import json

from tools.eval_us_civic_pack import FIXTURE, _paired

FIXTURE_SHA256 = "47d0a72c2740f81ea80ea4848207fe8b6bb488471b2bac53c193dee2c64d1d66"


def test_eval_cases_have_not_moved():
    raw = FIXTURE.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == FIXTURE_SHA256
    queries = json.loads(raw)["queries"]
    assert sum(query.get("is_paraphrase") is True for query in queries) == 10
    assert sum(query.get("abstain") is True for query in queries) == 10
    assert len(queries) == 35


def test_abba_admits_exact_threshold_and_refuses_a_new_false_positive():
    empty = {"nonsense": [], "abstention_probe": True, "hits": []}
    false_positive = {**empty, "hits": [{"id": "urn:unexpected"}]}
    a = {"paraphrase_top3": 2, "results": [empty]}
    b = {"paraphrase_top3": 3, "results": [empty]}
    b2 = {"paraphrase_top3": 4, "results": [empty]}
    assert _paired([a, b, b2, a], 10) == {
        "paraphrase_recall_gain_percentage_points": 15.0, "added_nonsense_false_positives": 0, "verdict": "KEEP",
    }
    assert _paired([a, b, b, a], 10)["verdict"] == "KILL"
    assert _paired([a, b, {**b2, "results": [false_positive]}, a], 10) == {
        "paraphrase_recall_gain_percentage_points": 15.0, "added_nonsense_false_positives": 1, "verdict": "KILL",
    }
