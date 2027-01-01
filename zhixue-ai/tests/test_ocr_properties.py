"""上传、复读和训练数据隔离的回归属性。使用内存图片片段和合成题。"""
import json
import subprocess
import sys
from itertools import product
from pathlib import Path
from random import Random

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.routers import ocr
from app.services import mapping_service
from app.services.ocr_quality import aggregate_confidence


def test_ocr_and_health_load_with_each_inference_dependency_absent(tmp_path):
    # 隔离解释器避免重载路由污染 pytest 进程。走真实的应用启动和 multipart 解析。
    code = """
import sys
for package in sys.argv[2:]:
    sys.modules[package] = None
from fastapi.testclient import TestClient
from app.config import settings
from app.main import app
settings.internal_token = 'local-only'
settings.vector_index_dir = sys.argv[1]
with TestClient(app) as client:
    assert client.get('/health').json()['components']['vectorIndex'] == 'UP'
    response = client.post('/api/ocr/recognize', headers={'X-Internal-Token': 'local-only'},
                           files={'image': ('a.png', b'bad', 'image/png')})
    assert response.status_code == 415
"""
    for missing in [("numpy",), ("PIL",), ("numpy", "PIL", "cv2", "scipy")]:
        result = subprocess.run([sys.executable, "-B", "-c", code, str(tmp_path), *missing],
                                cwd=Path(__file__).resolve().parents[1],
                                capture_output=True, timeout=30)
        assert result.returncode == 0, (missing, result.stderr)


def test_internal_routes_reject_missing_or_invalid_credential_before_body_validation(monkeypatch):
    paths = ["ocr/recognize", "rag/retrieve", "rag/map-rank", "rag/embed", "rag/explain", "llm/chat"]
    with TestClient(app) as client:
        for configured, supplied, path in product(["", "test-secret"], ["", "wrong"], paths):
            monkeypatch.setattr(settings, "internal_token", configured)
            headers = {"X-Internal-Token": supplied} if supplied else {}
            response = client.post("/api/" + path, json={}, headers=headers)
            assert response.status_code == (401 if configured else 503), (path, response.text)


def test_upload_limit_type_and_error_privacy(monkeypatch, caplog):
    def broken(_):
        raise ValueError("PRIVATE-IMAGE-DATA")

    monkeypatch.setattr(settings, "internal_token", "test-key")
    monkeypatch.setattr(ocr, "_recognize", broken)
    with TestClient(app) as client:
        for limit, offset, mime, header in product(
                (32, 128, 1024), (-1, 0, 1), ("image/png", "image/gif"),
                (b"BAD", b"\x89PNG\r\n\x1a\n")):
            monkeypatch.setattr(settings, "ocr_max_image_bytes", limit)
            trace = f"t-ocr-{limit}-{offset}"
            data = header.ljust(limit+offset, b"0")
            response = client.post("/api/ocr/recognize",
                                   headers={"X-Internal-Token": "test-key", "X-Trace-Id": trace},
                                   files={"image": ("PRIVATE.png", data, mime)})
            expected = 413 if offset > 0 else 415 if mime == "image/gif" or header == b"BAD" else 422
            assert response.status_code == expected, (limit, offset, mime, header)
            assert "PRIVATE" not in response.text and "PRIVATE" not in caplog.text
            if expected == 422:
                assert response.json() == {"detail": "OCR 识别失败，请重试或更换图片"}
                assert trace in caplog.text and "ValueError" in caplog.text


def test_operator_reread_must_agree_on_column_value_and_direction():
    from app.services.ocr_reread import refine_texts

    for field, number, sign in product(["cost", "amount", "score"], [12, 500, 1234], "<>"):
        old = f"{field}{sign}二{number}"
        wanted = f"{field}{sign}={number}"
        for second in [wanted, "other_"+wanted, wanted+"1", wanted.replace(sign, "="), old]:
            votes = iter([wanted, second])
            result = refine_texts([(0, old, .81)], lambda *_: (next(votes), .96))
            assert result == [wanted if second == wanted else old], (old, second)


def test_distinct_columns_and_sql_literals_survive_reread():
    from app.services.ocr_reread import refine_texts

    for a, b in [("cell", "cel1"), ("bill", "biIl"), ("code", "c0de"), ("floor", "f1oor")]:
        for suffix in ["_id", "_no", "_code"]:
            left, right = a + suffix, b + suffix
            for line in [f"SELECT {left}, {right}", f"WHERE note = '{right}'", f"-- {right}"]:
                result = refine_texts([(0, line, .94)], lambda *_: (line.replace(right, left), .99))
                assert result == [line], line


def test_standalone_answer_and_wrapped_identifier_are_not_part_of_query_intent():
    for name, letter, newline in product(["order", "total", "item"], "ABCDEFGH", ["\n", "\r\n"]):
        sql = f"SELECT {name}_{newline}id FROM Items"
        query = sql + newline + "答案：" + letter
        assert mapping_service._semantic_text(query) == f"SELECT {name}_id FROM Items"
        for fenced in (f"'{query}'", "-- " + query, query + " AND flag=1"):
            if fenced.endswith("flag=1"):
                assert mapping_service._semantic_text(fenced).endswith("答案：" + letter + " AND flag=1")
            else:
                assert mapping_service._semantic_text(fenced) == fenced


@pytest.mark.parametrize("seed", [0, 17, 327])
def test_augmentation_and_dirty_rows_never_change_holdout(tmp_path, seed):
    pytest.importorskip("numpy")
    from data_pipeline import dataset_builder as ds

    rng = Random(seed)
    clean = [{"source": str(i%2), "text": "".join(rng.choices("abcd0123456789", k=28))} for i in range(40)]
    dirty = [{"text": clean[0]["text"], "dirty": True}, {"text": "污染", "dirty": True},
             {"synthetic": True, "input": "旧稿", "target": "污染"}]
    src, out = tmp_path/"in.jsonl", tmp_path/"sets"
    src.write_text("".join(json.dumps(row)+"\n" for row in clean), "utf-8")
    ds.build([src], out, seed=seed)
    holdout = {p: (out/p).read_bytes() for p in ("val.jsonl", "test.jsonl", "val.csv", "test.csv")}
    src.write_text("".join(json.dumps(row)+"\n" for row in dirty + clean), "utf-8")
    for augment in (1, 10, 65):
        stats = ds.build([src], out, seed=seed, augment=augment)
        assert stats["dirty_excluded"] == 2 and stats["synthetic_excluded"] == 1
        assert all((out/p).read_bytes() == content for p, content in holdout.items())
        train = list(map(json.loads, (out/"train.jsonl").read_text("utf-8").splitlines()))
        originals = {row["text"] for row in train if not row.get("synthetic")}
        targets = [row["target"] for row in train if row.get("synthetic")]
        assert len(targets) == augment and set(targets) <= originals and "污染" not in originals
    ds.build([src], out, seed=seed, ratios=(1, 0, 0))
    assert all(not (out/p).read_text("utf-8-sig").strip() for p in holdout)


def test_line_order_and_uniform_scaling_preserve_confidence():
    for lengths, scores in product([(1, 1), (3, 9), (1, 100)], [(0, 1), (.4, .95), (.75, .75)]):
        lines = [("字"*length, score) for length, score in zip(lengths, scores)]
        base = aggregate_confidence(lines)
        assert base == aggregate_confidence(lines[::-1])
        assert 0 <= base.wilson_lower <= base.weighted <= 1
        assert 1 <= base.n_eff <= len(lines)
        assert base.weighted == round(sum(n*s for n, s in zip(lengths, scores))/sum(lengths), 4)
        for scale in (2, 11):
            actual = aggregate_confidence([(text*scale, score) for text, score in lines])
            assert actual.char_count == scale * base.char_count
            assert actual.weighted == base.weighted and actual.wilson_lower == base.wilson_lower
            assert actual.n_eff == base.n_eff


@pytest.mark.parametrize("seed", [0, 17, 327])
def test_stratified_split_is_disjoint_reproducible_and_order_independent(seed):
    pytest.importorskip("numpy")
    from data_pipeline import dataset_builder as ds

    for size in (1, 3, 9, 10, 31, 100):
        rows = [{"label": str(i%3), "text": str(i)} for i in range(size)]
        splits = ds.stratified_split(rows, seed=seed)
        assert ds.stratified_split(rows[::-1], seed=seed) == splits
        assert sorted(int(row["text"]) for split in splits for row in split) == list(range(size))
        for label in ("0", "1", "2"):
            group_size = sum(r["label"] == label for r in rows)
            for split, ratio in zip(splits, (.8, .1, .1)):
                assert abs(sum(r["label"] == label for r in split) - group_size*ratio) < 1
