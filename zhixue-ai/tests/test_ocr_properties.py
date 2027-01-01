"""上传、置信度与数据集划分的回归属性。使用内存图片片段和合成题。"""
import subprocess
import sys
from itertools import product
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.routers import ocr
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


def test_upload_type_size_and_generic_error_response(monkeypatch, caplog):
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
            assert "PRIVATE" not in response.text
            if expected == 422:
                assert response.json() == {"detail": "OCR 识别失败，请重试或更换图片"}
                assert trace in caplog.text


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
