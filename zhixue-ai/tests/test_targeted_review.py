import numpy as np

from app.services.evidence_hint import check_action
from app.services.ocr_stems import review_identifiers
from app.services.retrieval_query import retrieval_query


def test_underscore_needs_an_actual_low_stroke():
    texts = ["SELECT rack_0, qty", "FROM Rack", "WHERE rack 0 = 20"]
    rows = []
    page = np.full((120, 400), 255, np.uint8)
    for i, text in enumerate(texts):
        y = i * 40
        rows.append(([[0, y], [380, y], [380, y+40], [0, y+40]], text, .98))
        for k, char in enumerate(text.replace("rack 0", "rack_0").replace(" ", "")):
            x = k * 20
            if char == "_":
                page[y+32:y+35, x:x+15] = 0
            else:
                page[y+5:y+29, x:x+11] = 0
    assert review_identifiers(rows, page)[2] == "WHERE rack_0 = 20"
    both = [(rows[0][0], "SELECT rack 0, qty", .98), *rows[1:]]
    assert review_identifiers(both, page) == [texts[0], texts[1], "WHERE rack_0 = 20"]
    page[112:115] = 255
    assert review_identifiers(both, page) == [r[1] for r in both]
    page[112:115, 40:55] = 0
    assert review_identifiers(rows, page) == texts
    page[112:115] = 255
    assert review_identifiers(rows, page) == texts


def test_multirow_and_correlated_actions():
    text = "多行子查询返回空集时，ANY 和 ALL 比较结果如何？"
    assert retrieval_query(text).startswith("嵌套查询")
    assert "空集" in check_action(text)
    assert "外层" in check_action("查询高于本人平均成绩的课程，要求用相关子查询实现")
    assert "空集" not in check_action("下列说法正确的是？\nA. 多行子查询返回空集")
    assert "未选" in check_action("用 NOT EXISTS 查询选修了全部课程的学生")


def test_answer_parrot_is_not_a_self_check():
    from app.schemas import RagExplainRequest
    from app.services.evidence_hint import question_from

    req = RagExplainRequest(kpId="K", kpName="候选码", questionText="求所有候选码，判断能否决定全部属性。",
                            errorType="UNCLASSIFIED", answerText="参考内容",
                            myAnswer="AE 能决定全部属性。", conceptText="候选码的最小性。")
    assert not question_from("AE 能决定全部属性吗？", req)
    assert question_from("去掉一个属性后，闭包还能覆盖全部属性吗？", req)
