"""对照题面、数据库方言和可验证的自查动作。"""
import pytest

from app.schemas import RagExplainRequest
from app.services import evidence_hint as h
from app.services.retrieval_query import retrieval_query


def request(task, concept="课程资料中的完整说明。"):
    return RagExplainRequest(kpId="KP0101", kpName="数据库", conceptText=concept, questionText=task,
                             answerText="参考解法", errorType="UNCLASSIFIED")


@pytest.mark.parametrize(("task", "intent"), [
    ("编写数据载入与试运行脚本，为什么需要分期实施？", "数据库实施"),
    ("编写存储过程，用游标遍历结果并给出调用示例。", "存储函数"),
    ("用 GRANT 和视图机制限制职工的访问权限。", "安全保护"),
    ("写出 E-R 图，说明实体、属性和联系，标出“负责人”的类型。", "概念模型"),
])
def test_expansion_retains_every_condition(task, intent):
    query = retrieval_query(task)
    assert query.endswith(task) and intent in query[:-len(task)]


@pytest.mark.parametrize("task", [
    "统计日志中“编写数据载入与试运行脚本”的次数。", "比较触发器和存储过程的调用方式。",
    "不要建立视图，只用 GRANT 授予权限。", "SELECT '用视图机制和 GRANT 控制访问权限'",
])
def test_do_not_expand_background_or_quoted_intents(task):
    assert retrieval_query(task) == task


def test_dialect_and_operation_take_priority():
    idea = "创建存储过程用CREATE OR REPLACE PROCEDURE 过程名(参数...) AS 过程化SQL块。存储过程可以保存在数据库中。"
    assert h.evidence(request("用 MySQL 8 创建存储过程。", idea)) == "存储过程可以保存在数据库中。"
    assert "OR REPLACE" in h.evidence(request("解释 CREATE OR REPLACE PROCEDURE 的用法。", idea))
    question = "请用 GRANT 和视图机制限制用户的 INSERT 和 DELETE 权限。"
    assert "安全保护" in h.evidence(request(question, "视图具有安全保护功能。"))
    assert "转授" in h.check_action(question)
    assert "分母" not in h.check_action("统计各分数段的人数。")
    assert "学分" in h.check_action("用游标计算平均学分绩点。")


def test_do_not_merge_parent_keys_or_repeat_the_entire_task():
    q = request("在已存在的父表基础上 CREATE TABLE Enroll，要求联合主码和两个外码。")
    assert not h.question_from("联合主码是否同时作为两个父表的主码？", q)
    assert "父表" in h.question_from("缺少一条父表记录时，哪个外码无法找到参照行？", q)
    q = request("判断给定模式为什么符合 3NF 但不符合 BCNF？")
    assert q.questionText and not h.question_from(q.questionText, q)
    assert h.question_from("检验 BCNF 时，如何判断左部能否推出所有属性？", q)


def test_cursor_evidence_matches_fetch_instead_of_shutdown():
    q = request("使用游标统计各分数段人数。", "关闭游标后可以重新打开游标。使用 FETCH 获取游标的下一行。")
    assert "FETCH" in h.evidence(q)
    assert "关闭" in h.evidence(request("如何关闭游标？", q.conceptText))

def test_no_code_like_bad_sql_or_rephrased_bcnf_question():
    q = request("用分组和 HAVING 处理至少 3 门课程的情况。")
    assert not h.question_from("WHERE COUNT(*) >= 3 和 HAVING AVG(Grade) >= 75 是否同时使用？", q)
    assert h.question_from("分组前和分组后分别能检查哪些条件？", q)
    q = request("已知关系，说明它为什么是 3NF 但不是 BCNF，给出 BCNF 分解。")
    assert not h.question_from("为什么 STJ 是 3NF 但不是 BCNF？", q)
    assert h.question_from("检验 BCNF 时，能否列出某个决定因素的闭包？", q)


def test_retain_complete_fetch_step_and_skip_adjacent_close():
    text = "步骤①声明；②打开；③FETCH推进游标指针并取出当前记录到变量；④CLOSE关闭游标。"
    q = request("使用游标统计各分数段人数。", text)
    assert h.evidence(q) == "FETCH推进游标指针并取出当前记录到变量"


def test_er_design_criterion_is_in_the_stem_not_the_distractors():
    task = "设计 E-R 图时，把对象当作属性的基本准则是什么？\nA. 建表\nB. 视图"
    assert retrieval_query(task).startswith("实体与属性划分 ")
    assert retrieval_query(task).endswith(task)
    negative = "关系表的主码如何确定？\nA. 设计 E-R 图时把对象当作属性的基本准则"
    assert retrieval_query(negative) == negative
    distractor = "概念模型的作用是什么？\nA. 建表\nB. 创建视图"
    assert retrieval_query(distractor) == distractor


def test_index_purpose_is_not_inferred_from_an_option():
    query = "简述创建索引的主要用途。\nA. 建表\nB. 加快访问"
    assert retrieval_query(query).startswith("数据定义 索引 ")
    distractor = "查询操作返回什么？\nA. 简述创建索引的用途\nB. 其他"
    assert retrieval_query(distractor) == distractor
