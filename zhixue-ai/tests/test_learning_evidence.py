"""用任务检索、讲解过滤和逐行像素验证质量边界。"""
import pytest
import asyncio
import json

from app.services import rag_service as rag, vector_index as vi
from app.schemas import RagExplainRequest


def test_no_solved_example_or_generic_yes_no_question():
    from app.services import evidence_hint as hint
    request = RagExplainRequest(kpId="K", kpName="BCNF", questionText="请把 STJ 分解到 BCNF。",
                                answerText="整套分解步骤", errorType="UNCLASSIFIED",
                                conceptText="BCNF 要求每个决定因素含有码。例 STJ 不满足 BCNF，可分解成两个子模式。")
    assert hint.evidence(request) == "BCNF 要求每个决定因素含有码。"
    request.conceptText = "BCNF 要求每个决定因素含有码。STJ 可分解为 ST 和 TJ，均满足 BCNF。"
    assert "ST 和 TJ" not in hint.evidence(request)
    request.questionText = "请编写 CREATE TABLE Student，设置联合主码。"
    request.conceptText = "模式使用 CREATE SCHEMA 定义。基本表使用 CREATE TABLE 定义，联合主码属于表级约束。"
    assert "CREATE TABLE" in hint.evidence(request)
    assert not hint.question_from("是否已正确完成 BCNF 分解？", request)
    assert not hint.question_from("BCNF 用哪些条件提问？", request)
    assert not hint.question_from("BCNF 哪一行或哪一行的条件会触发？", request)
    assert not hint.question_from("STJ 违反了 BCNF 的条件？", request)
    assert not hint.question_from("这段 SQL 如下。\nSTJ 已完全满足 BCNF。", request)
    request.questionText = "SELECT 省略 DISTINCT 后怎样处理重复值？"
    assert "重复" in rag._self_check(request)


def test_uncertain_without_work_uses_source_and_a_single_question(monkeypatch):
    req = RagExplainRequest(kpId="K", kpName="聚合", questionText="分组过滤用什么条件？",
                            errorType="UNCLASSIFIED", answerText="HAVING", textbookPage="P81",
                            conceptText="分组条件作用于组。排序只改变显示顺序。", misconception="错误一|错误二|错误三")
    monkeypatch.setattr(vi, "retrieve", lambda *args: [])
    monkeypatch.setattr(rag.settings, "deepseek_api_key", "local")
    monkeypatch.setattr(rag.settings, "glm_api_key", "")

    async def generate(*args, **kwargs):
        yield "你肯定忘了分组。"
        yield "【自查】这条条件筛选的是一条记录，还是整"
        yield "个分组？\n错误断言。"

    async def run():
        frames = [x async for x in rag.stream_explain(req)]
        return "".join(json.loads(x.split("data: ")[1])["content"] for x in frames if x.startswith("event: chunk"))

    monkeypatch.setattr(rag, "_stream_openai", generate)
    result = asyncio.run(run())
    assert "分组条件作用于组" in result
    assert "还是整个分组？" in result and result.count("？") == 1
    assert not any(t in result for t in ("错误断言", "你肯定", "错误一"))
    assert "错误一" not in rag._prompt(req)[1]["content"]
    assert rag._misconceptions(req.misconception, 2) == ["错误一", "错误二"]


def test_wrong_attempt_is_not_repeated_as_course_evidence():
    req = RagExplainRequest(kpId="K", kpName="单表查询", questionText="省略 DISTINCT 如何处理重复行？",
                            answerText="ALL", myAnswer="DISTINCT", errorType="CONCEPT_CONFUSION",
                            conceptText="查询时可以按需要消除重复行。", textbookPage="P83")

    async def stream():
        yield "【错因定位】结合已提供的作答说明需要核对的步骤。"
        yield "【完整讲解】默认使用 DISTINCT。\n"
        yield "【自查】去掉 DISTINCT 后两条重复行会怎样？"

    async def read():
        return "".join([x async for x in rag._explanation(stream(), req, "qa")])

    result = asyncio.run(read())
    assert "默认使用" not in result and "尚未提供" not in result
    assert "查询时可以按需要消除重复行" in result and "重复行会怎样" in result


def test_algorithm_number_and_false_binary_choice():
    from app.services import evidence_hint as hint
    req = RagExplainRequest(kpId="K", kpName="分解",questionText="算法 6.5 的无损分解能否保持依赖？",
                            answerText="参阅习题解析", conceptText="算法6.4给出无损且保持依赖的分解。算法6.5保证无损。")
    assert hint.evidence(req) == "算法6.5保证无损。"
    req.conceptText = "算法6.4可保持依赖。算法6.5把原模式分解为两个模式并保留无损连接。"
    assert hint.evidence(req).startswith("算法6.5")
    req.questionText = "区分三级模式。"
    assert not hint.question_from("三级模式中描述全体数据的是外模式，还是内模式？", req)
    assert not hint.question_from("请选择：三级模式中的描述是不是错误选项？", req)
    req.questionText = "SELECT 省略 DISTINCT 后如何处理重复元组？"
    req.kpName = "单表查询（WHERE、分组）"
    assert not hint.question_from("在 WHERE 子句中用聚集函数时是否允许重复元组？", req)
    req.errorType = "UNCLASSIFIED"
    req.misconception = "错误做法和本题无关"
    assert "错误做法" not in "".join(rag._template_chunks(req))
from app.services.ocr_layout import restore_blanks
from app.services.ocr_stems import paired_fields


def test_schema_names_do_not_outweigh_requested_operation(monkeypatch):
    # 短语义向量并列时，文本匹配应以题目要求为准。
    monkeypatch.setattr(vi, "embed_texts", lambda texts: ([[1., 0.] for _ in texts], "bge"))
    idx = vi.VectorIndex()
    schema = "Store(store_id, store_name, region), Bill(bill_id, store_id, amount)"
    docs = ["实体联系图 " + schema, "关系代数 专门关系运算 选择 投影 连接 除运算",
            "单表查询 SELECT FROM WHERE GROUP BY HAVING 分组过滤",
            "数据定义 CREATE TABLE ALTER TABLE 约束 索引 CREATE INDEX"]
    chunks = [vi.Chunk(str(i), str(i), "", 1, 3, "P1", s) for i, s in enumerate(docs)]
    idx.add(chunks, [[1., 0.]] * len(docs), "bge")
    for task, target in [("请用关系代数表示金额大于十元的门店。", "1"),
                         ("写出按门店分组统计平均金额的 SQL 语句。", "2"),
                         ("编写 CREATE TABLE 定义表，声明联合主码和外码。", "3")]:
        hits = idx.search("设 " + schema + "。" + task, threshold=0)
        assert hits[0].chunk.kp_id == target
        assert idx.search(task, course_id=2) == []
        assert idx.search(task, kp_id="other") == []


@pytest.mark.parametrize("question", [
    "在 CREATE TABLE 中，约束的含义是什么？", "用 JDBC 实现数据迁移并执行 CREATE TABLE。",
    "载入 OrderLine(id,qty) 后写出试运行 SQL。", "如何为视图授权？",
    "SELECT 'DELETE FROM T' AS note", "SELECT * FROM ledger WHERE unit_fee <= 3",
])
def test_no_query_expansion_for_mentions_and_code(question):
    from app.services.retrieval_query import retrieval_query
    assert retrieval_query(question) == question


def test_do_not_drop_prefix_constraints_or_infer_one_table():
    from app.services.retrieval_query import retrieval_query
    assert "仅限一班" in retrieval_query("查询仅限一班学生，关系 Student(Sno, Class)。写出查询学号的 SQL。")
    assert "SELECT" not in retrieval_query("设表 S(Sno, Grade)。写出删除缺考记录的 SQL 语句。")
    assert "单表" not in retrieval_query("设 Student(Sno,Sname)、SC(Sno,Grade)。写出查询姓名和成绩的 SQL。")


def test_wrong_answer_choices_must_not_drive_evidence_or_action():
    from app.services import evidence_hint as hint
    req = RagExplainRequest(kpId="K", questionText="用 SQL 删除记录，保留结构。\nA. DELETE\nB. CREATE TABLE",
                            answerText="A", conceptText="CREATE TABLE 用于建表。DELETE 用于删除记录。")
    assert req.questionText is not None
    assert "重复的键值" not in hint.check_action(req.questionText)
    assert "DELETE" in hint.evidence(req)
    req.questionText = "写出带子查询的 UPDATE 语句。"
    req.conceptText = "INSERT 可用于子查询结果的插入。UPDATE 用于数据修改。"
    assert "UPDATE" in hint.evidence(req)


def test_unsafe_facts_and_answer_in_name_do_not_enter_learning_card():
    from app.services import evidence_hint as hint
    req = RagExplainRequest(kpId="K",kpName="要素（数据结构、数据操纵、完整性约束）",
                            answerText="数据操纵；完整性约束", questionText="请补全要素。",
                            errorType="UNCLASSIFIED", conceptText="要素是数据结构、数据操纵和完整性约束。")
    assert not rag.is_answer_leak("".join(rag._template_chunks(req)), req.answerText)
    assert not rag.is_answer_leak(hint.render(req,"如何判断各要素的作用？"),req.answerText)
    for risk in ["子查询返回多值须用 ANY 或 ALL。","对每个非平凡且非函数依赖的多值依赖检查主码。",
                 "建表时主码加下划线。","只有它的某个真子集才可能有实际含义。"]:
        req.questionText = risk
        req.conceptText = risk
        assert hint.evidence(req) == ""


@pytest.mark.parametrize(("text", "answer"), [
    ("因此应选 B、D。", "BD"), ("正确答案是 **A、C**。", "AC"),
    ("应选 **C**。", "C"), ("答案是D和A", "AD"), ("正确选项为 A、B、C、D", "ABCD"),
])
def test_multiple_choice_and_markdown_do_not_reveal_the_key(text, answer):
    assert rag.is_answer_leak(text, answer)


def test_reasoning_and_negated_choices_are_preserved():
    for text in ["不能选 B、D。", "用 A、B 两个属性构造反例。", "选 A 表中的字段。"]:
        assert not rag.is_answer_leak(text, "BD")
    assert not rag.is_answer_leak("不应选 **C**。", "C")
    assert rag.is_answer_leak("完整答案是 DBMS。", "DBMS")


def test_page_range_must_match_all_pages_and_sql_identifiers_are_preserved():
    result = rag.sanitize_page_citations("教材P12–14，参见第12至16页。表 P2 的字段。", "P12—14")
    assert "12–14" in result and "16页" not in result
    assert "P2" in result


def test_double_dash_is_a_blank_only_when_below_the_writing_line():
    np = pytest.importorskip("numpy")
    text = "建议使用——子句。"
    box = [[0, 0], [250, 0], [250, 44], [0, 44]]

    def show(height, original=text):
        p = np.full((44, 250), 245, np.uint8)
        p[5:37, 2:112] = p[5:37, 180:239] = 40
        p[height:height+2, 117:175] = 20
        return restore_blanks([(box, original, .96)], p)[0][1]

    assert show(35) == "建议使用______子句。"
    assert show(21) == text
    assert show(35, "SELECT '——'") == "SELECT '——'"
    assert show(35, "他走了——又回来。") == "他走了——又回来。"
    # 手写的行框包含上下留白，空白线只有半个框高。
    p = np.full((44, 250), 240, np.uint8)
    p[6:35, 4:102] = p[6:35, 175:246] = 20
    p[29:31, 126:152] = 10
    assert restore_blanks([(box, text, .98)], p)[0][1] == "建议使用______子句。"


def test_two_matching_letter_stems_do_not_turn_into_numeric_suffixes():
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    from test_ocr_stems import strokes
    lines = ["SELECT total_1, price", "FROM Sales", "WHERE total_1 > 23"]

    def run(digit_rows):
        items = []
        gray = np.full((108, 415), 246, np.uint8)
        for i, text in enumerate(lines):
            y = 36 * i
            for j, c in enumerate(text.replace(" ", "")):
                x = j*20 + 3
                if c == "1":
                    gray[y:y+32, x:x+11] = strokes(digit=i in digit_rows)[:,134:145]
                else:
                    gray[y+6:y+26, x:x+12] = 20
            items.append(([[0,y],[410,y],[410,y+32],[0,y+32]], text, .99))
        return paired_fields(items, gray)

    assert run(set()) == {0: "SELECT total_l, price", 2: "WHERE total_l > 23"}
    assert run({0, 2}) == {}
    assert run({0}) == {}
    lines[0] = "SELECT total_1, total_l"
    assert run(set()) == {}
