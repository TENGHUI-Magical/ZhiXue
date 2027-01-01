"""中文题干复读不能猜答案、改比较方向、污染 SQL 或抬高置信度。"""
import pytest

from app.services.ocr_reread import refine_texts


def row(text, score=.93):
    return [[[10, 10], [590, 10], [590, 60], [10, 60]], text, score]


@pytest.mark.parametrize(("original", "better"), [
    ("只保留价格大干35的商品", "只保留价格大于35的商品"),
    ("查询得分小千 60 的学生", "查询得分小于 60 的学生"),
    ("学生表的主的student_id不能为空", "学生表的主码student_id不能为空"),
    ("外玛courseId 指向课程表", "外码courseId 指向课程表"),
    ("筛迭符合条件的记录", "筛选符合条件的记录"),
    ("请编鸟SQL语句", "请编写SQL语句"),
    ("编弓对应哪条记录？", "编号对应哪条记录？"),
    ("我出至少购买三本书的读者", "找出至少购买三本书的读者"),
])
def test_cjk_needs_two_full_line_visual_votes(original, better):
    calls = []
    item = row(original)

    def reread(box, variant):
        calls.append(variant)
        return better, .965

    assert refine_texts([item], reread) == [better]
    assert len(set(calls)) == len(calls) == 2
    assert item == row(original)


@pytest.mark.parametrize(("other", "conf"), [
    ("查询费用大于60元", .96), ("查询费用小于50元", .99),
    ("查询费用大于50元", .84), ("查询费用大干50元", .99),
    ("费用大于50元", .99), ("查询费用大于50元", float("nan"))
])
def test_one_vote_or_changed_number_never_rewrites(other, conf):
    text = "查询费用大干50元"
    replies = iter([("查询费用大于50元", .98), (other, conf)])
    assert refine_texts([row(text)], lambda *_: next(replies)) == [text]


@pytest.mark.parametrize("line", [
    "筛选原表中数据", "查询金额大于12", "请编写 SQL", "这是业主的地址",
    "SELECT '金额大干20'", "答：查询费用大干50元", "金额大干50元 -- 示例",
    "A.主的user_no 必须非空", "大干一百天", "主的用法", "小干扰", "主码学号",
    "参考答案：查询费用大干50元", "我的答案是查询费用大干50元", "（B）筛迭原表",
    "店主的VIP名单", "该表的户主的ID", "备注“编弓”", "FROM 查询费用大干50元",
    "GROUP BY 编弓", "查询费用大干20且小千50", "我出门买菜", "楼主的VIP名单",
    "【答案】金额大干50元", "解：筛迭符合条件的记录", "A 筛迭符合条件的记录",
    "[参考答案]金额大干20", "选项 C：筛迭所有数据", "B、金额大干50元",
    "【解】金额大干50元", "１．【解析】编弓应唯一", "Ａ．筛迭原表", "A　筛迭原表",
    "（二）［答案］费用大干30元", "第3题 解析：金额大干35元", "＂费用大干50元＂",
    "（Ａ）筛迭所有数据", "金额大干50元 －－ 备注", "第１题 A. 金额大干50元",
])
def test_do_not_edit_answers_literals_or_valid_chinese(line):
    assert refine_texts([row(line)], lambda *_: pytest.fail("本行不该触发中文复读")) == [line]


def test_cjk_failure_retains_original():
    def failed(*args):
        raise RuntimeError("识别失败")

    assert refine_texts([row("请编鸟SQL语句")], failed) == ["请编鸟SQL语句"]


@pytest.mark.parametrize("field_ok,word_ok", [(True, True), (True, False), (False, True), (False, False)])
def test_chinese_and_field_evidence_are_independent(field_ok, word_ok):
    text = "订单表存在，主的orderid的类型为"
    other = "order_id CHAR(12)"

    def read(box, variant):
        if variant.startswith("field_"):
            return ("order_id的类型为" if field_ok else "orderid的类型为"), .98
        return (text.replace("主的", "主码") if word_ok else text), .98

    wanted = text.replace("orderid", "order_id") if field_ok else text
    if word_ok:
        wanted = wanted.replace("主的", "主码")
    assert refine_texts([row(text), row(other)], read) == [wanted, other]


def test_cjk_will_not_join_split_numbers():
    text = "价格大干10 20元"
    assert refine_texts([row(text)], lambda *_: ("价格大于1020元", .99)) == [text]


@pytest.mark.parametrize("heading", ["答案：A", "【答案】A", "解：", "解答", "学生答案",
                                    "【解】", "１．【解析】", "第3题 解析：", "（二）［答案］"])
def test_cjk_skips_answer_continuation(heading):
    lines = [heading, "查询费用大干80元"]
    assert refine_texts([row(t) for t in lines], lambda *_: pytest.fail("答案续行")) == lines


def test_sql_safety_checks_get_the_original_budget_before_optional_chinese_reads():
    lines = [f"价格大干{n}元" for n in (20, 30, 40, 50)]
    variants = []

    def read(box, mode):
        variants.append(mode)
        return "cost>=500", .98

    items = [row(t, .87) for t in lines + ["cost>二500"]]
    assert refine_texts(items, read) == lines + ["cost>=500"]
    assert variants[:2] == ["original", "contrast"]
    assert len(variants) == 5


def test_cold_start_shared_by_concurrent_photos(monkeypatch):
    import sys
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from types import SimpleNamespace
    from app.routers import ocr

    ready = threading.Barrier(4, timeout=5)
    started = threading.Event()
    duplicate = threading.Event()
    finish = threading.Event()
    calls = []

    def factory(**options):
        calls.append(options)
        if len(calls) > 1:
            duplicate.set()
        started.set()
        assert finish.wait(5)
        return object()

    def load():
        ready.wait()
        return ocr._get_engine()

    monkeypatch.setattr(ocr, "_engine", None)
    monkeypatch.setattr(ocr, "model_options", lambda _: {})
    monkeypatch.setitem(sys.modules, "rapidocr_onnxruntime", SimpleNamespace(RapidOCR=factory))
    with ThreadPoolExecutor(max_workers=4) as pool:
        tasks = [pool.submit(load) for _ in range(4)]
        assert started.wait(5)
        duplicate.wait(.25)
        finish.set()
        loaded = [task.result() for task in tasks]
    assert len(calls) == 1
    assert all(model is loaded[0] for model in loaded)


def test_failed_start_can_be_retried(monkeypatch):
    import sys
    from types import SimpleNamespace
    from app.routers import ocr

    def failed(**options):
        raise RuntimeError("无法加载")

    module = SimpleNamespace(RapidOCR=failed)
    monkeypatch.setattr(ocr, "_engine", None)
    monkeypatch.setattr(ocr, "model_options", lambda _: {})
    monkeypatch.setitem(sys.modules, "rapidocr_onnxruntime", module)
    with pytest.raises(RuntimeError):
        ocr._get_engine()
    engine = object()
    module.RapidOCR = lambda **options: engine
    assert ocr._get_engine() is engine


@pytest.mark.parametrize("label,first", [("0", "这是第一行"), ("180", "这是第二行")])
def test_rotated_lines_recover_order_and_pixels_without_a_second_detection(label, first):
    np = pytest.importorskip("numpy")
    from app.services.ocr_photo import orient_lines
    from app.services.ocr_layout import reading_order
    image = np.zeros((180, 90, 3), dtype=np.uint8)
    items = []
    for i, text in enumerate(("这是第二行", "这是第一行")):
        x = 10 + 50*i
        image[20:161, x:x+15] = 128+i
        items.append([[[x, 20], [x+14, 20], [x+14, 160], [x, 160]], text, .91 + i*.01])

    class Reader:
        def get_crop_img_list(self, pixels, boxes):
            assert len(boxes) == 2
            return boxes

        def text_cls(self, crops):
            return crops, [(label, .99), (label, .99)], 0.

    corrected, rows = orient_lines(image, items, Reader())
    assert corrected.shape == (90, 180, 3)
    ordered = reading_order(rows)
    assert ordered[0][1] == first
    for i, (box, text, score) in enumerate(rows):
        assert items[i][1:] == [text, score]
        left, top = map(int, box[0])
        right, bottom = map(int, box[2])
        assert right > left and bottom > top and right - left == 140
        assert np.all(corrected[top:bottom+1, left:right+1] == 128+i)


def test_orientation_skips_conflicting_sparse_or_horizontal_evidence():
    np = pytest.importorskip("numpy")
    from app.services.ocr_photo import orient_lines
    image = np.zeros((180, 100, 3), dtype=np.uint8)
    first = [[[0, 0], [10, 0], [10, 80], [0, 80]], "这是第一行", .99]
    other = [[[40, 0], [50, 0], [50, 80], [40, 80]], "这是下一行", .98]
    for rows in ([], [first], [row("水平题目"), row("水平题目")], [first, other, row("水平题目")]):
        pixels, items = orient_lines(image, rows, object())
        assert pixels is image and items is rows

    class Reader:
        votes: list[tuple[str, float]]

        def get_crop_img_list(self, pixels, boxes):
            return boxes

        def text_cls(self, crops):
            return crops, self.votes, 0.

    reader = Reader()
    rows = [first, other]
    for votes in ([("0", .98), ("180", .99)], [("0", .98), ("0", .6)], [("0", .99)]):
        reader.votes = votes
        pixels, items = orient_lines(image, rows, reader)
        assert pixels is image and items is rows


def test_worker_count_respects_cpu_budget_and_explicit_config(monkeypatch, tmp_path):
    from app.config import Settings
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OCR_INTRA_OP_THREADS", raising=False)
    monkeypatch.setattr("os.cpu_count", lambda: 22)
    assert Settings().ocr_intra_op_threads == 4
    monkeypatch.setattr("os.cpu_count", lambda: 8)
    assert Settings().ocr_intra_op_threads == 2
    monkeypatch.setattr("os.cpu_count", lambda: None)
    assert Settings().ocr_intra_op_threads <= 2
    monkeypatch.setenv("OCR_INTRA_OP_THREADS", "3")
    assert Settings().ocr_intra_op_threads == 3


@pytest.mark.parametrize("label", ["第3题：参考答案", "（三）、答案：", "第 3 题. 答案", "第3题：A. 金额大干50元"])
def test_number_and_delimiter_do_not_hide_protected_prefixes(label):
    lines = [label] if "A." in label else [label, "查询费用大干80元"]
    calls = []

    def recognize(box, variant):
        calls.append(variant)
        return lines[-1].replace("大干", "大于"), .98

    assert refine_texts([row(text) for text in lines], recognize) == lines
    assert not calls
