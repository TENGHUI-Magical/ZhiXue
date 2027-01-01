#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""在相同知识点索引上比较原题和逐题对应的合成口语改写。
运行 python tools/eval_colloquial.py，仅输出离线检索指标。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

AI_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AI_ROOT))

from tools import eval_retrieval as er  # noqa: E402
from app.services import vector_index  # noqa: E402

QUERIES_JSON = AI_ROOT / "tools" / "testdata" / "queries_colloquial.json"
THRESHOLDS = [0.08, 0.10, 0.12, 0.15, 0.20]


Question = tuple[str, str, str]


def question_pairs(rows: list[dict], known_kps: set[str]) -> tuple[list[Question], list[Question]]:
    """两侧读取同一份快照。题库增补或题号复用后仍能还原改写时的原题。"""
    if not rows:
        raise ValueError("缺少配对查询")
    seen = set()
    original, colloquial = [], []
    for row in rows:
        qid, gold, source, rewrite = (
            row.get(k) for k in ("qId", "gold", "original", "colloquial")
        )
        if not all(isinstance(v, str) and v.strip() for v in (qid, gold, source, rewrite)):
            raise ValueError("题号、知识点、原题和改写均须非空")
        if qid in seen or gold not in known_kps:
            raise ValueError(f"重复题号或未知知识点 {qid}")
        seen.add(qid)
        original.append((qid, gold, source))
        colloquial.append((qid, gold, rewrite))
    return original, colloquial


def main() -> None:
    data = json.loads(QUERIES_JSON.read_text(encoding="utf-8"))
    kps = er.load_kps()
    original, colloquial = question_pairs(data["queries"], {k for k, _ in kps})
    chunks = []
    for kp_id, concept in kps:
        chunks.extend(vector_index.chunk_text(concept, kp_id))
    vectors = [vector_index._hash_vector(chunk.content) for chunk in chunks]
    bm25 = er.Bm25([chunk.content for chunk in chunks])

    res_orig, _ = er.evaluate(chunks, vectors, bm25, original)
    res_colo, det_colo = er.evaluate(chunks, vectors, bm25, colloquial)

    print(f"知识点 {len(kps)}，切片 {len(chunks)}，同一快照的原题与口语改写 {len(original)} 对（哈希向量）")
    print("说明：口语集为 LLM 合成改写（非真实学生提问），用于检验同源性偏置。\n")

    print("| 方案 | 题干 recall@5 | 口语 recall@5 | 改写后减原题 | 题干 MRR | 口语 MRR | 题干 top1 | 口语 top1 |")
    print("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for name in ["weighted-jaccard", "cosine", "bm25", "hybrid-0.3", "hybrid-0.15", "rrf"]:
        a, b = res_orig[name], res_colo[name]
        delta = b["recall@5"] - a["recall@5"]
        print(f"| {name} | {a['recall@5']:.1%} | {b['recall@5']:.1%} "
              f"| {delta:+.1%} | {a['mrr@5']:.3f} | {b['mrr@5']:.3f} "
              f"| {a['kpTop1']:.1%} | {b['kpTop1']:.1%} |")

    print("\n阈值扫描（hybrid-0.15，口语集）：分别统计有返回结果的比例和前五条中包含目标知识点的比例。")
    print("| 阈值 | 有切片过阈 | 前五条命中且过阈 | 返回结果中未命中占比 |")
    print("| --- | --- | --- | --- |")
    for row in er.sweep(det_colo["hybrid-0.15"], THRESHOLDS):
        print(f"| {row['threshold']:.2f} | {row['coverage']:.1%} "
              f"| {row['goldAbove']:.1%} | {row['wrongContextRate']:.1%} |")


if __name__ == "__main__":
    main()
