"""验证同题改写与返回窗口，避免把未返回的正确切片算成命中。"""
from types import SimpleNamespace

import pytest

from tools import eval_colloquial as paired
from tools import eval_retrieval as er


def test_same_snapshot_on_both_sides():
    row = {"qId": "Q1", "gold": "K", "original": "原题", "colloquial": "换种问法"}
    old, new = paired.question_pairs([row], {"K"})
    assert old == [("Q1", "K", "原题")]
    assert new == [("Q1", "K", "换种问法")]
    for rows in ([], [row, row], [{**row, "gold": "X"}], [{**row, "original": " "}]):
        with pytest.raises(ValueError):
            paired.question_pairs(rows, {"K"})


def test_no_credit_for_a_gold_hit_outside_the_returned_window():
    chunks = [SimpleNamespace(kp_id=str(i), content="相同文本") for i in range(6)]
    vectors = [er.vector_index._hash_vector(c.content) for c in chunks]
    model = er.Bm25([c.content for c in chunks])
    result, detail = er.evaluate(chunks, vectors, model, [("Q1", "5", "相同文本")])
    assert result["cosine"]["recall@5"] == 0
    counts = er.sweep(detail["cosine"], [.1])[0]
    assert counts["coverage"] == 1
    assert counts["goldAbove"] == 0
    assert counts["wrongContextRate"] == 1
