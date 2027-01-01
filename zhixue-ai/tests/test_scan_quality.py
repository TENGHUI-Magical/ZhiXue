"""照片归一化、SQL 复读与诊断证据边界。"""
import pytest


def test_flat_and_small_photos_are_unchanged():
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    from app.services.ocr_photo import prepare_photo

    for shape in [(32, 110, 3), (320, 800, 3)]:
        image = np.full(shape, 232, dtype=np.uint8)
        assert prepare_photo(image) is image


def test_shadow_reduction_preserves_dark_ink_and_input():
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    from app.services.ocr_photo import prepare_photo

    image = np.tile(np.linspace(95, 244, 720, dtype=np.uint8)[None, :, None], (320, 1, 3))
    image[150:158, 180:540] = 14
    original = image.copy()
    out = prepare_photo(image)
    assert out.shape == image.shape
    assert np.ptp(out[60, 40:-40, 0]) < 45
    assert out[154, 360, 0] < 60
    assert np.array_equal(original, image)


def test_paper_requires_four_visible_corners():
    np = pytest.importorskip("numpy")
    cv = pytest.importorskip("cv2")
    from app.services.ocr_photo import prepare_photo

    page = np.full((360, 640, 3), 40, dtype=np.uint8)
    cv.fillConvexPoly(page, np.int32([[60, 45], [590, 20], [600, 320], [35, 310]]), (245,)*3)
    fixed = prepare_photo(page)
    assert fixed.shape[1] < 600 and fixed.mean() > 230
    page[:, :220] = 240
    assert prepare_photo(page).shape == page.shape


def test_skew_and_blur_require_measurable_evidence():
    np = pytest.importorskip("numpy")
    cv = pytest.importorskip("cv2")
    from app.services.ocr_photo import prepare_photo

    img = np.full((340, 740, 3), 255, np.uint8)
    for y in (60, 150, 235):
        cv.putText(img, "SELECT group_id FROM batch", (36, y), cv.FONT_HERSHEY_SIMPLEX, 1.1, (0,)*3, 2)
    tilted = cv.warpAffine(img, cv.getRotationMatrix2D((370, 170), 5, 1), (740, 340),
                           borderValue=(255,)*3)
    fixed = prepare_photo(tilted)
    assert fixed.shape[0] > tilted.shape[0]
    blurred = cv.GaussianBlur(img, (9, 9), 2.0)
    sharp = prepare_photo(blurred)
    assert sharp.std() > blurred.std()


def test_single_condition_requires_three_confident_pixel_readings():
    from app.services.ocr_reread import refine_texts

    def run(text, votes, score=.76):
        results = iter(votes)
        return refine_texts([(0, text, score)], lambda *_: next(results))[0]

    for src, out in [("WHERE cost = 1", "WHERE cost = 1000"), ("AND cnt=140;", "AND cnt>=140;"),
                     ("WHERE fee > = 1O00", "WHERE fee >= 1000")]:
        assert run(src, [(out, .97)]*3) == out
        assert run(src, [(out, .97)]*2 + [(src, .98)]) == src
        assert run(src, [(out, .82)]*3) == src
    for src in ("WHERE cost = 1", "WHERE cost = 001", "WHERE cost = 1.2", "WHERE cost = '1'"):
        assert run(src, [("WHERE cost = 1000", .98)]*3, .98) == src
    assert run("WHERE cost = 1", [("WHERE qty = 1000", .99)]*3) == "WHERE cost = 1"


def test_semantic_input_separates_stem_and_answer_without_dropping_sql():
    from app.services.mapping_service import _semantic_text

    assert _semantic_text("下列哪个语句能筛选分组后的结果？\n答：B") == "下列哪个语句能筛选分组后的结果？"
    assert _semantic_text("SELECT sensor_\ncode FROM meter") == "SELECT sensor_code FROM meter"
    for text in ("答：B", "SELECT '答：A'", "核对写法\n答：WHERE x = 0", "SELECT 'a_\nb'", "SELECT sensor_\nfrom t"):
        assert _semantic_text(text) == text


def test_boundary_evidence_drives_local_card_and_prompt():
    from app.schemas import RagExplainRequest
    from app.services.rag_service import _prompt, _template_chunks

    req = RagExplainRequest(kpId="K001", kpName="条件查询", conceptText="筛选",
                            questionText="保留不低于 300 的记录", answerText="SECRET",
                            errorType="BOUNDARY_ERROR")
    card = "".join(_template_chunks(req))
    assert "等于" in card and "SECRET" not in card
    assert "等于" in _prompt(req)[0]["content"]
    assert "你把" not in card
