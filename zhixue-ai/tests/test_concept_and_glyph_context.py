"""复核表名的字形佐证，以及仅依据题干的检索扩展。"""
import numpy as np
import pytest

from app.services import evidence_hint, ocr_stems as stems
from app.schemas import RagExplainRequest
from app.services.retrieval_query import retrieval_query


@pytest.mark.parametrize(("question", "term"), [
    ("F={A→B,BC→D}，求出 (AC)+ 并判断是否为候选码。", "属性集闭包"),
    ("给定依赖集 F={A->B}，计算 A 的闭包。", "属性集闭包"),
    ("关系模式满足 4NF 需要什么条件？", "多值依赖"),
    ("请说明数据库运行与维护阶段的主要任务。", "数据库运行和维护"),
    ("试把关系模式从第二范式分解到第三范式。", "传递函数依赖"),
    ("说明数据库技术中的四个基本概念。", "数据库管理系统"),
    ("画出校园卡的 E-R 图，标出其实体、属性以及联系类型。", "概念模型"),
])
def test_study_intent_keeps_original_expression(question, term):
    result = retrieval_query(question)
    assert result.endswith(question)
    assert term in result[:-len(question)]


@pytest.mark.parametrize("question", [
    "SELECT '数据库运行和维护阶段的工作' AS memo",
    "比较 3NF、4NF 的不同性质。", "已知 F={X→Y}，求最小依赖集。",
    "已知 F={X→Y}，不要计算 (X)+。", "4NF 的无损分解算法如何执行？",
    "下列哪个正确？\nA. 关系模式满足4NF的条件\nB. 数据库运行和维护阶段的任务",
    "软件维护阶段的主要工作是什么？", "为接口计算 (X)+1 的值。",
    "请用 SQL 统计‘数据库技术的四个基本概念’出现的次数。"
])
def test_concept_expansion_is_not_triggered_by_distractors(question):
    assert retrieval_query(question) == question


def test_tasks_choose_action_without_assuming_a_solution():
    assert "多值依赖" in evidence_hint.check_action("判断是否属于4NF，已知函数依赖和多值依赖如下。")
    assert "真子集" in evidence_hint.check_action("计算属性集闭包并说明是否为候选码。")
    assert "分组" not in evidence_hint.check_action("创建视图只显示姓名和部门。")
    assert "分组" in evidence_hint.check_action("创建视图，按部门分组统计平均工资。")
    assert "多值依赖" not in evidence_hint.check_action("以下哪个概念正确？\nA. 4NF\nB. 视图")


def test_the_task_matters_more_than_a_dependency_in_the_background():
    assert "多值依赖" in evidence_hint.check_action("已知多值依赖，检查两组交换后的元组是否存在。")
    assert "全部属性" not in evidence_hint.check_action("简述多值依赖的定义。")
    assert "无损" in evidence_hint.check_action("已知原模式候选码，请按算法 6.4 做无损分解。")
    assert "真子集" not in evidence_hint.check_action("请解释候选码与主属性的区别。")
    assert "唯一" in evidence_hint.check_action("请解释候选码与主属性的区别。")
    assert "分组" in evidence_hint.check_action("建立视图求每个项目的平均成绩。")
    assert "分组" not in evidence_hint.check_action("建立视图筛选可借图书。\nA. GROUP BY name")


def test_numbered_evidence_never_uses_an_unrequested_example_or_nearby_definition():
    req = RagExplainRequest(kpId="K",kpName="属性集闭包",questionText="依据定义 6.10，说明什么是多值依赖？",
                            errorType="UNCLASSIFIED",answerText="教学用长答案未展示",conceptText="定义 6.1 讲的是函数依赖和多值依赖。"
                            "定义 6.10 多值依赖描述属性集合之间的约束。")
    assert evidence_hint.evidence(req).startswith("定义 6.10")
    req.conceptText = "定义 6.1 讲的是函数依赖和多值依赖。"
    assert evidence_hint.evidence(req) == ""
    req.conceptText = "算法 6.10 多值依赖相邻算法的内容。"
    assert evidence_hint.evidence(req) == ""


def test_table_needs_two_consistent_zero_samples_and_separation():
    letter = np.full((14, 10), .25)
    zero = letter + .14
    refs = (letter, zero, .14)
    # 样本到字母的距离超出原来单次参照的阈值，第二个零应独立支持判断。
    sample = letter + .06
    second = zero + .02
    assert stems._table_letter(sample, refs, second) is None
    # 模拟字体轮廓的小幅平移，差值要明显偏向字母。
    shifted = letter - .06
    assert stems._table_letter(shifted, refs, second) == "O"
    assert stems._table_letter(shifted, refs, None) is None
    assert stems._table_letter(shifted, refs, letter) is None
    assert stems._table_letter(zero, refs, second) is None
    assert stems._table_letter(letter - .12, refs, second) is None
