"""识别行分数的人工复核边界。"""
import io

import pytest


@pytest.mark.parametrize("score", [.74996, .75, .75001])
def test_line_score_preserves_which_side_of_alert_threshold_it_was_on(monkeypatch, score):
    image = pytest.importorskip("PIL.Image")
    pytest.importorskip("numpy")
    from app.routers import ocr

    def engine(*args, **kwargs):
        return [[[[2, 2], [150, 2], [150, 40], [2, 40]], "关系数据库", score]], []

    monkeypatch.setattr(ocr, "_get_engine", lambda: engine)
    data = io.BytesIO()
    image.new("RGB", (160, 50), "white").save(data, "PNG")
    result = ocr._recognize(data.getvalue())
    assert (result.lines[0].score < .75) == (score < .75)
