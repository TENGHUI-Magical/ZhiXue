"""手写题断行、划改、关键字符的回归测试。"""
import hashlib

import pytest


def row(x, y, width, text, score=.92, height=40):
    return [[[x, y], [x+width, y], [x+width, y+height], [x, y+height]], text, score]


def test_reading_order_preserves_distinct_rows_and_original_scores():
    from app.services.ocr_layout import reading_order

    right = row(312, 1, 99, "cost)", .55)
    left = row(10, 14, 272, "SELECT AVG(")
    lower = row(9, 31, 270, "FROM orders")
    assert reading_order([right, left, lower]) == [left, right, lower]
    assert reading_order([right, left]) == [left, right]
    assert reading_order([]) == []


def test_fill_gaps_need_a_visible_baseline_and_two_aligned_fragments():
    np = pytest.importorskip("numpy")
    from app.services.ocr_layout import restore_blanks

    left = row(10, 10, 80, "请填写")
    right = row(170, 10, 70, "子句。", .63)
    gray = np.full((100, 260), 225, dtype=np.uint8)
    items = [left, right]
    assert restore_blanks(items, gray) == items
    gray[42:44, :] = 180
    assert restore_blanks(items, gray) == items
    gray[42:44, :] = 40
    assert restore_blanks(items, gray) == items
    gray[:] = 225
    gray[28:30, 90:170] = 25
    assert restore_blanks(items, gray) == items
    gray[:] = 225
    for x in range(90, 170):
        y = 44 - (x - 90) // 15
        gray[y:y+2, x] = 35
    result = restore_blanks(items, gray)
    assert [r[1] for r in result] == ["请填写______子句。"]
    assert result[0][2] == .63
    assert items[0][1] == "请填写"
    for other in (row(170, 50, 70, "子句。"), row(170, 10, 70, "price")):
        assert restore_blanks([left, other], gray) == [left, other]
    gray[22:42, 100:157] = 15
    assert restore_blanks(items, gray) == items


def test_strike_requires_ink_through_text_and_a_replacement():
    np = pytest.importorskip("numpy")
    from app.services.ocr_layout import visible_answers

    a = row(0, 0, 200, "答：A.错误")
    b = row(0, 44, 200, "答：B.正确")
    pixels = np.full((100, 210), 245, dtype=np.uint8)
    pixels[8:32, 10:190:7] = 45
    pixels[36:38, 4:196] = 30
    assert visible_answers([a, b], pixels, .75) == [a, b]
    pixels[19:22, 4:196] = 30
    assert visible_answers([a, b], pixels, .75) == [b]
    assert visible_answers([a], pixels, .75) == [a]
    assert visible_answers([a, row(0, 44, 200, "另一行")], pixels, .75)[0] == a
    a[2] = .62
    assert visible_answers([a, b], pixels, .75) == [a, b]


def test_partial_strike_keeps_the_answer_label_and_the_new_choice():
    np = pytest.importorskip("numpy")
    from app.services.ocr_layout import visible_answers

    a = row(0, 0, 260, "答：A.示例")
    b = row(80, 42, 180, "B.示例")
    pixels = np.full((90, 270), 240, dtype=np.uint8)
    pixels[8:32, 10:245:5] = 40
    pixels[18:21, 76:256] = 30
    lines = visible_answers([a, b], pixels, .75)
    assert [line[1] for line in lines] == ["答：B.示例"]
    b[2] = .6
    assert visible_answers([a, b], pixels, .75)[0][2] == .6
    assert a[1] == "答：A.示例"


def test_interlinear_edit_requires_overlap_and_a_strike():
    np = pytest.importorskip("numpy")
    from app.services.ocr_layout import visible_answers

    new = row(50, 0, 66, "选择", .90, 31)
    old = row(0, 28, 218, "答：波影；投影。", .93)
    page = np.full((100, 240), 240, dtype=np.uint8)
    page[30:65, 51:115:6] = 40
    assert visible_answers([new, old], page, .75) == [new, old]
    for i in range(66):
        page[38+i//3:41+i//3, 50+i] = 35
    revised = visible_answers([new, old], page, .75)
    assert [(s, c) for _, s, c in revised] == [("答：选择；投影。", .90)]
    for other in (row(140, 0, 66, "选择"), row(50, 0, 66, "选择", .55), row(50, 0, 66, "笔记内容")):
        assert visible_answers([other, old], page, .75) == [other, old]
    assert visible_answers([old], page, .75) == [old]


def test_struck_suffix_needs_matching_continuation():
    np = pytest.importorskip("numpy")
    from app.services.ocr_layout import visible_answers

    before = row(0, 0, 320, "答AFTER；行级解发器")
    after = row(0, 42, 360, "行级触发器，可比较两行")
    page = np.full((100, 400), 255, dtype=np.uint8)
    page[4:35, 150:320:6] = 50
    assert visible_answers([before, after], page, .75) == [before, after]
    page[17:21, 150:320] = 30
    assert [r[1] for r in visible_answers([before, after], page, .75)] == ["答AFTER；", after[1]]
    assert visible_answers([before, row(0, 42, 350, "另一个答案")], page, .75)[0] == before


def test_column_length_needs_two_consistent_image_reads():
    from app.services.ocr_reread import refine_texts

    source = "Unit_iD CHARCS) NOT NULL,"
    actual = "Unit_id CHAR(8) NOT NULL,"
    assert refine_texts([(0, source, .89)], lambda *_: (actual, .94)) == [actual]
    for other in ["Unit_id CHAR(3) NOT NULL,", "Club_id CHAR(8) NOT NULL,", "Unit_id CHAR(8) NULL"]:
        votes = iter([actual, other])
        assert refine_texts([(0, source, .89)], lambda *_: (next(votes), .95)) == [source]
    assert refine_texts([(0, source, .9)], lambda *_: (actual, .51)) == [source]
    assert refine_texts([(0, actual, .9)], lambda *_: pytest.fail("有效语句不应被改写")) == [actual]


def test_code_above_crossed_value_needs_two_image_reads_and_local_evidence():
    np = pytest.importorskip("numpy")
    from app.services.ocr_reread import refine_texts

    malformed = "VALUES('P104,A12,'2025-01-01');"
    items = [row(0, 0, 560, "记录编号 B13"), row(0, 54, 560, malformed, .90, 60)]
    page = np.full((120, 580), 245, dtype=np.uint8)
    page[56:72, 254:309:4] = 25
    page[80:102, 254:316:4] = 25

    def reread(box, variant):
        return "B13", .92

    assert refine_texts(items, reread, page)[1] == malformed
    page[90:93, 254:319] = 20
    assert refine_texts(items, reread, page)[1] == malformed.replace("A12", "B13")
    assert refine_texts(items, lambda *_: ("B13", .61), page)[1] == malformed
    assert refine_texts(items, lambda *_: ("B14", .99), page)[1] == malformed
    votes = iter(["B13", "B12"])
    assert refine_texts(items, lambda *_: (next(votes), .94), page)[1] == malformed
    assert refine_texts(items[1:], reread, page)[0] == malformed
    valid = "VALUES('P104','A12','2025-01-01');"
    assert refine_texts([items[0], row(0, 54, 560, valid, height=60)], reread, page)[1] == valid


def test_sql_structure_uses_syntax_and_same_page_evidence():
    from app.services.ocr_layout import restore_sql

    assert restore_sql(["SELECT k, COUNT(*)", "Asitem_count", "ORDER BY item_ count DESC"]) == [
        "SELECT k, COUNT(*)", "As item_count", "ORDER BY item_count DESC"]
    assert restore_sql(["CREATE TABLE t(", "k CHARC12) NOT NULL,", "v DECIMALC6,2)", ");"]) == [
        "CREATE TABLE t(", "k CHAR(12) NOT NULL,", "v DECIMAL(6,2)", ");"]
    assert restore_sql(["t(unit_cost, id)", "按unit—cost分组"]) == ["t(unit_cost, id)", "按unit_cost分组"]
    assert restore_sql(["SELECT item_no FROM t", "GROUPBY item_no"]) == [
        "SELECT item_no FROM t", "GROUP BY item_no"]


def test_never_guess_from_keywords_or_overwrite_valid_expressions():
    from app.services.ocr_layout import restore_sql

    lines = ["Asset", "ASSET_CODE", "v CHAR(12)", "SELECT total-cost, total_cost FROM t",
             "ORDER BY foo", "SELECT 'CHARC8)'", "-- v CHARC3)", "SELECT COUNT(大)",
             "SELECT xCHARC4)", "CHARC8", "WHERE foo = 1", "CREATETABLAE", "SELECT GROUPBY FROM t"]
    assert restore_sql(lines) == lines


def test_ocr_models_offline_and_all_or_nothing(tmp_path, monkeypatch, caplog):
    from app.services import ocr_models

    first, second = tmp_path / "a.onnx", tmp_path / "b.onnx"
    digest = hashlib.sha256(b"model").hexdigest()
    monkeypatch.setattr(ocr_models, "MODELS", {"det": (first.name, digest), "rec": (second.name, digest)})
    assert ocr_models.model_options(tmp_path) == {}
    first.write_bytes(b"model")
    assert ocr_models.model_options(tmp_path) == {}
    second.write_bytes(b"corrupt")
    assert ocr_models.model_options(tmp_path) == {}
    assert str(tmp_path) not in caplog.text
    second.write_bytes(b"model")
    opts = ocr_models.model_options(tmp_path)
    assert opts["det_model_path"] == str(first)
    assert opts["rec_model_path"] == str(second)


def test_new_weights_are_checked_before_install_or_fallback(tmp_path, monkeypatch):
    from tools import prepare_ocr

    source, dest = tmp_path / "incoming", tmp_path / "loaded"
    source.mkdir()
    digest = hashlib.sha256(b"model").hexdigest()
    monkeypatch.setattr(prepare_ocr, "MODELS", {"det": ("a", digest), "rec": ("b", digest)})
    (source / "a").write_bytes(b"model")
    (source / "b").write_bytes(b"error")
    with pytest.raises(ValueError):
        prepare_ocr.prepare(dest, source)
    assert not (dest / "a").exists()
    (source / "b").write_bytes(b"model")
    prepare_ocr.prepare(dest, source)
    prepare_ocr.prepare(dest, source)
    assert (dest / "a").read_bytes() == (dest / "b").read_bytes() == b"model"
    (dest / "a").write_bytes(b"local")
    with pytest.raises(ValueError):
        prepare_ocr.prepare(dest, source)
    assert (dest / "a").read_bytes() == b"local"


def test_engine_falls_back_when_runtime_cannot_open_verified_model(monkeypatch, caplog):
    import sys
    from types import SimpleNamespace
    from app.routers import ocr

    calls = []

    def factory(**kw):
        calls.append(kw)
        if "det_model_path" in kw:
            raise ValueError("confidential")
        return object()

    monkeypatch.setitem(sys.modules, "rapidocr_onnxruntime", SimpleNamespace(RapidOCR=factory))
    monkeypatch.setattr(ocr, "model_options", lambda _: {"det_model_path": "det", "rec_model_path": "rec"})
    monkeypatch.setattr(ocr, "_engine", None)
    assert ocr._get_engine() is ocr._get_engine()
    assert len(calls) == 2 and calls[0]["det_limit_type"] == "max"
    assert set(calls[1]) == {"intra_op_num_threads", "inter_op_num_threads"}
    assert "L2" in caplog.text and "confidential" not in caplog.text


def test_wrapped_identifier_requires_list_context_and_repeated_field():
    from app.services.ocr_layout import restore_sql

    evidence = ["SELECT unit_cost, COUNT(*)", "GROUP BY unit_cost"]
    head = "已知Stock(stock_id,unit."
    tail = "cost, price)，查询各类别"
    assert restore_sql([head, tail, *evidence]) == [head[:-1]+"_", tail, *evidence]
    for lines in ([head, tail], [head, tail, evidence[0]], ["SELECT unit.", "cost FROM t", *evidence],
                  [head, "cost FROM t", *evidence], ["备注'unit.", "cost'", *evidence],
                  [head, tail, *evidence, "SELECT unit.cost FROM t"]):
        assert restore_sql(list(lines)) == lines


def test_quotation_damage_does_not_license_changing_literals_or_comments():
    from app.services.ocr_reread import refine_texts

    for text in ("VALUES('The code,A12,changed','Q13') -- '", "VALUES('X,A12,y', 'word)",
                 "VALUES('B12,A12,any text');", "VALUES('P104','A12','2025-01-01');"):
        rows = [row(0, 0, 200, "编码 B13"), row(0, 50, 300, text)]
        assert refine_texts(rows, lambda *_: pytest.fail("不应改写"), object())[1] == text


def test_sql_column_positions_require_corroboration():
    from app.services.ocr_layout import restore_sql

    lines = ["列 order_id", "order-id CHAR(10) NOT NULL,", "外码参照Orders(order—id)",
             "FOREIGN KEY Corder_id) REFERENCES Orders", "SELECT order-id FROM t",
             "rate-tax CHAR(10)", "SELECT 'x CHARC3)'", "FOREIGN KEY Col) REFERENCES t"]
    assert restore_sql(lines) == [lines[0], "order_id CHAR(10) NOT NULL,", "外码参照Orders(order_id)",
                                  "FOREIGN KEY (order_id) REFERENCES Orders", *lines[4:]]


def test_prefix_and_typed_field_rereads_require_exact_fields():
    from app.services.ocr_reread import refine_texts

    def check(texts, first, second):
        answers = iter([first, second])
        return refine_texts([(i, t, .91) for i, t in enumerate(texts)], lambda *_: (next(answers), .96))

    options = ["A. state 二已购' AND total>100", "B. state = '未付'"]
    assert check(options, "A.state =", "A. state =")[0] == "A. state =已购' AND total>100"
    assert check(options, "A.state =", "B. state =") == options
    assert check(options[:1], "A.state =", "A. state =") == options[:1]
    fields = ["列itemid的类型为", "完整字段item_id"]
    assert check(fields, "列item_id的类型为", "item_id的类型为")[0] == "列item_id的类型为"
    assert check(fields, "列item_id的类型为", "myitem_id的类型为") == fields
    assert check(["备注：'itemid的类型为'", fields[1]], "item_id的类型为", "item_id的类型为")[0] == "备注：'itemid的类型为'"


def test_sql_brackets_need_multiple_signals_and_preserve_values():
    from app.services.ocr_layout import restore_sql

    lines = ["已知Storecstore_id,num)", "INSERT INTO StoreCstore_id,num)",
             "VALUESC'order-id',14);", "单价为DECIMALC9.3）", "price DECIMAL(9,3),"]
    assert restore_sql(lines) == ["已知Store(store_id,num)", "INSERT INTO Store(store_id,num)",
                                  "VALUES('order-id',14);", "单价为DECIMAL(9,3）", lines[-1]]
    for text in ["已知Storecstore_id,num", "已知Storecstreet_id,num)", "VALUESC'X');",
                 "DECIMALC9.3）", "VALUES(CURRENT_DATE)", "备注'VALUESC'"]:
        assert restore_sql([text]) == [text]
