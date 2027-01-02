"""关键字符二次识别。用虚拟裁剪回调验证分歧处理，不依赖模型权重。"""
import io

import pytest


def refine(lines, candidates):
    from app.services.ocr_reread import refine_texts

    answers = iter(candidates)
    calls = []

    def read(box, variant):
        calls.append((box, variant))
        return next(answers)

    result = refine_texts([(i, text, .81) for i, text in enumerate(lines)], read)
    return result, calls


def test_number_needs_three_reads_and_another_occurrence():
    lines = ["X.amount>=4000", "Y.amount=400"]
    votes = [("Y.amount=4000", .93), ("amount=4000", .95), ("amount=4000", .88)]
    assert refine(lines, votes)[0] == [lines[0], "Y.amount=4000"]
    assert refine(lines, votes[:2] + [("amount=400", .91)])[0] == lines
    assert refine(lines, votes[:2] + [("amount>4000", .91)])[0] == lines
    assert refine(lines[1:], votes)[0] == lines[1:]
    assert refine(lines, votes[:2] + [("amount=4000", .74)])[0] == lines


def test_mixed_digits_require_verbatim_support():
    lines = ["cost<=2O05"]
    votes = [("cost<=2005", .94)] * 3
    assert refine(lines, votes)[0] == ["cost<=2005"]
    assert refine(lines, [("cost<=2006", .94)] * 3)[0] == lines


def test_ambiguous_operator_only_changes_the_glyph():
    lines = ["单价 AND cost>二200"]
    votes = [("误读ANDcost>=200", .89), ("AND cost >= 200", .86)]
    assert refine(lines, votes)[0] == ["单价 AND cost>=200"]
    for other in ["cost>200", "cost<=200", "cost>=2000", "total>=200"]:
        assert refine(lines, [votes[0], (other, .99)])[0] == lines


def test_alias_needs_both_image_and_ordering_context():
    lines = ["AS total-cost", "ORDER BY total_cost DESC"]
    votes = [("AS total_cost", .95), ("AS total_cost", .92)]
    assert refine(lines, votes)[0] == ["AS total_cost", lines[1]]
    assert refine(lines, [votes[0], ("AS total-cost", .97)])[0] == lines
    assert refine(lines[:1], votes)[0] == lines[:1]


@pytest.mark.parametrize("text", [
    "price7=1000", "SELECT total-cost", "WHERE x >= 10.5", "price <> -100",
    "cost >= 100", "WHERE code='cost>二200'", "AS \"total-cost\"", "x > 二十",
    "2026-12-25", "ORDER BY total_cost", "x=10 AND x=100", "code=0010",
])
def test_no_retry_for_valid_or_unrelated_text(text):
    assert refine([text], []) == ([text], [])


def test_fallback_bound_and_privacy(caplog):
    from app.services.ocr_reread import refine_texts
    calls = []

    def broken(*args):
        calls.append(args)
        raise RuntimeError("private test text")

    inputs = [(n, "cost<二12", .87) for n in range(40)]
    assert refine_texts(inputs, broken) == ["cost<二12"] * 40
    assert 0 < len(calls) <= 4
    assert "private test text" not in caplog.text


def test_different_column_with_same_suffix_is_not_a_vote():
    lines = ["cost>二500"]
    assert refine(lines, [("unit_cost>=500", .91)] * 2)[0] == lines
    assert refine(["cost=400", "unit_cost=4000"], [])[1] == []


def test_deadline_rejects_incomplete_retries(monkeypatch):
    from app.services import ocr_reread
    from types import SimpleNamespace

    ticks = iter([0, 0, 0, 99])
    monkeypatch.setattr(ocr_reread, "time", SimpleNamespace(monotonic=lambda: next(ticks)))
    lines = ["cost>二500"]
    result, calls = refine(lines, [("cost>=500", .99)])
    assert result == lines
    assert len(calls) == 1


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


def test_route_uses_crops_but_keeps_low_score(monkeypatch):
    image = pytest.importorskip("PIL.Image")
    pytest.importorskip("numpy")
    from app.routers import ocr

    def engine(array, **options):
        if not options:
            return [[[[2, 2], [150, 2], [150, 40], [2, 40]], "amount>二40", .69]], []
        assert array.shape == (38, 148, 3)
        assert options == {"use_det": False, "use_cls": False}
        return [["amount>=40", .95]], []

    monkeypatch.setattr(ocr, "_get_engine", lambda: engine)
    data = io.BytesIO()
    image.new("RGB", (160, 50), "white").save(data, "PNG")
    result = ocr._recognize(data.getvalue())
    assert result.text == result.lines[0].text == "amount>=40"
    assert result.confidence == result.lines[0].score == .69


def test_truncated_digits_and_lost_comparison_need_matching_pixel_reads():
    for wrong, correct in [("a=2", "a=2000"), ("amount=320", "amount>=320"),
                           ("value=70", "value<=70")]:
        lines = [wrong, correct]
        votes = [(correct, .95)] * 3
        assert refine(lines, votes)[0] == [correct, correct]
        assert refine(lines, votes[:2] + [(wrong, .99)])[0] == lines
        assert refine(lines[:1], votes)[0] == lines[:1]
    conflict = ["total=10", "total>=10", "total<=10"]
    assert refine(conflict, [("total>=10", .99)] * 3)[0] == conflict


def test_range_can_recover_digits_only_when_both_ends_are_reread():
    line = "要求在2到So0之间，含两端"
    votes = [("在2到5000之间", .92)] * 3
    assert refine([line], votes)[0] == ["要求在2到5000之间，含两端"]
    for wrong in ["在2到500之间", "在3到5000之间", "在2到6000之间", "5000"]:
        assert refine([line], [votes[0], (wrong, .99), votes[2]])[0] == [line]
    for text in ["在0到5000之间", "SELECT '在2到So0之间'", "版本号So0"]:
        assert refine([text], []) == ([text], [])


def test_identifier_must_be_unambiguous_and_both_crops_must_agree():
    for original, expected in [("SELECT devce_id FROM t", "SELECT device_id FROM t"),
                               ("主码deviceid的类型为", "主码device_id的类型为"),
                               ("device-id)", "device_id)")]:
        lines = [original, "另一行有device_id"]
        votes = [(expected, .94), (expected, .96)]
        assert refine(lines, votes)[0] == [expected, lines[1]]
        assert refine(lines, [votes[0], (original, .99)])[0] == lines
        assert refine([original], votes)[0] == [original]
    ambiguous = ["SELECT pro_id FROM t", "prod_id", "prof_id"]
    assert refine(ambiguous, [("SELECT prod_id FROM t", .97)] * 2)[0] == ambiguous
    for text in ["SELECT unit-cost FROM t", "SELECT 'unt_cost'", "-- unt_cost", "unit_cost - 1"]:
        lines = [text, "unit_cost"]
        assert refine(lines, [("unit_cost", .99)] * 2)[0] == lines


def test_budget_counts_selected_rows_even_if_pixels_are_inconclusive_or_crop_fails():
    from app.services.ocr_reread import refine_texts

    lines = ["FROM Pu183", "原文", "cost>二1", "cost>二2", "cost>二3", "cost>二4"]
    calls = []

    def read(box, variant):
        calls.append((box, variant))
        if box == 2:
            raise ValueError
        return lines[box].replace("二", "="), .99

    np = pytest.importorskip("numpy")
    rows = [(i, text, .80) for i, text in enumerate(lines)]
    assert refine_texts(rows, read, np.zeros((20, 30))) == [*lines[:3], "cost>=2", "cost>=3", lines[5]]
    assert calls == [(2, "original"), (3, "original"), (3, "contrast"), (4, "original"), (4, "contrast")]


def test_damaged_header_retains_confirmed_first_stage_on_case_read_failure():
    from app.services.ocr_reread import refine_texts

    np = pytest.importorskip("numpy")
    gray = np.full((36, 310), 245, np.uint8)
    for left, width in [(6, 60), (82, 44), (152, 65), (240, 60)]:
        gray[9:27, left:left+width] = 30
    box = [[0, 0], [310, 0], [310, 36], [0, 36]]
    lines = [(box, "ISN OU SET", .61), (box, "('X01', 45);", .96)]
    header = "INSERT INTO HiveROw VALUES"

    def read(region, variant):
        if region != box:
            raise ValueError
        return header, .96

    assert refine_texts(lines, read, gray) == [header, lines[1][1]]


def test_unusable_projection_boxes_do_not_spend_retry_slots():
    from app.services.ocr_reread import refine_texts

    np = pytest.importorskip("numpy")
    rows = [("invalid", "SELECT amount FR0M costs", .84)] * 4 + [(0, "cost>二3", .80)]
    result = refine_texts(rows, lambda *_: ("cost>=3", .99), np.zeros((24, 100)))
    assert result == ["SELECT amount FR0M costs"] * 4 + ["cost>=3"]
