"""讲解提示词的证据选择和长度预算。模板版本仍由 rag_service 与 Java 共同校验。"""
from __future__ import annotations

import re

from app.schemas import RagExplainRequest
from app.services import evidence_hint

PROMPT_TARGET_TOKENS = 3000
PROMPT_HARD_LIMIT_TOKENS = 4000


def _first(text: str | None, limit: int) -> str:
    clean = (text or "").replace("\r", "").replace("\n", "；").strip()
    return clean[:limit]


def _misconceptions(text: str | None, limit: int) -> list[str]:
    """同时兼容真实换行与种子数据中的字面 \\n，最多返回指定条数。"""
    items = re.split(r"(?:\r?\n|\\n|(?<!\|)\|(?!\|))", text or "")
    return [item.strip() for item in items if item.strip()][:limit]


def _prompt_tokens(messages: list[dict]) -> int:
    """无新增 tokenizer 依赖的保守预算：每字符按 1 token，另计每条消息 8 token。"""
    return sum(len(message["content"]) + 8 for message in messages)


def _retrieval_lines(concept: str, hits: list | None) -> list[str]:
    lines: list[str] = []
    # 只和实际送给模型的前缀去重。前两条重复时继续检查其余已召回切片。
    seen: set[str] = set()
    for hit in hits or []:
        if len(lines) >= 2:
            break
        content = _first(hit.chunk.content, 400)
        if not content or content in concept or content in seen:
            continue
        seen.add(content)
        lines.append(f"[{hit.chunk.kp_id}] {content}")
    return lines


def _trim_tail(text: str, excess: int) -> str:
    return text[:max(0, len(text) - excess)].rstrip()


def _self_check(req: RagExplainRequest) -> str:
    """依据已选错因提供可执行的自查动作，不推断未提交的答案。"""
    if req.errorType == "BOUNDARY_ERROR" and re.search(
            r"不低于|不高于|至少|至多|[<>]=?|之间", req.questionText or ""):
        return "各取一个小于、等于和大于阈值的值，核对哪些记录应保留。"
    if req.errorType == "STEP_OMISSION":
        return "按题目顺序列出每个条件，检查哪一步使用了它。"
    if req.errorType == "CALCULATION_ERROR":
        return "用两条记录手算一遍中间结果，核对单位和计数。"
    if req.errorType == "METHOD_MISSING":
        return "先写出输入和预期结果，再选能完成这一步的运算。"
    if req.errorType == "UNCLASSIFIED" or (req.myAnswer or "").strip():
        action = evidence_hint.check_action(req.questionText or "")
        if action:
            return action
    if re.search(r"\b(?:HAVING|GROUP\s+BY)\b|分组", req.questionText or "", re.I | re.ASCII):
        return "用两组记录分别检查条件作用于单条记录还是整组结果。"
    return ""


def _prompt(req: RagExplainRequest, hits: list | None = None) -> list[dict]:
    system = (
        "你是数据库助教。只点拨思路，不给最终答案或完整解题过程。"
        "依据给定教材讲解，不得编造页码或引用。"
        "未提供具体作答时不得虚构学生步骤。"
        "误区不是事实。不写选项字母或完整SQL。"
    )
    uncertain = not req.errorType or req.errorType == "UNCLASSIFIED"
    if uncertain:
        system += "不得推断具体错因。"
    check = _self_check(req)
    if check:
        system += f"错因标签仅作线索。自查围绕这个动作提问：{check}"
    question = _first(req.questionText, 1000) or "（只讲概念）"
    my_answer = _first(req.myAnswer, 300) or "未提供具体作答"
    concept = _first(req.conceptText, 600)
    # 元数据同样来自请求体，必须有上限：否则超长 kpName/kpId 会绕过 4000 硬预算直奔模型
    kp_id = _first(req.kpId, 40) or "UNKNOWN"
    kp_name = _first(req.kpName, 100) or kp_id
    error_type = "暂不确定" if uncertain else _first(req.errorType, 40)
    counts = (f"累计作答 {req.attemptCount} 次，答错 {req.wrongCount} 次"
              if req.attemptCount else "尚无作答记录")
    textbook_page = _first(req.textbookPage, 50) or "未提供"
    mistakes = [] if uncertain else [_first(item, 125) for item in _misconceptions(req.misconception, 2)]
    prereq = req.prereqWeakness if req.prereqWeakness and req.prereqWeakness.sampleCount >= 3 else None
    prereq_concept = _first(prereq.conceptText, 200) if prereq else ""
    prereq_kp = (f"{_first(prereq.kpName, 100) or _first(prereq.kpId, 40)}"
                 f"（{_first(prereq.kpId, 40) or 'UNKNOWN'}）") if prereq else ""
    retrieval = _retrieval_lines(concept, hits)

    guided = evidence_hint.guided(req)

    def build() -> list[dict]:
        parts = [
            "[当前问题]",
            f"知识点：{kp_name}（{kp_id}）",
            f"错因标签：{error_type}",
            f"作答次数：{counts}",
            "[学生证据]",
            f"题干：{question}",
            f"最近作答：{my_answer}",
            "[教材证据]",
            f"教材页码：{textbook_page}",
            f"概念切片：{concept or '未提供'}",
        ]
        if mistakes:
            parts.extend(["常见误区：", *[f"- {item}" for item in mistakes]])
        else:
            parts.append("常见误区：未提供")
        if prereq:
            parts.extend([
                "[先修弱项]",
                f"先修知识点：{prereq_kp}",
                f"掌握度：{prereq.mastery:.3f}；样本数：{prereq.sampleCount}",
            ])
            if prereq_concept:
                parts.append(f"概念提示：{prereq_concept}")
        if retrieval:
            parts.extend(["[检索切片]", *retrieval])
        if guided:
            condition = evidence_hint.probe(question, req.myAnswer or "")
            if condition:
                parts.extend(["[输出格式]", "你的任务是给学生出一道追问。只写一个带问号的完整问题。"
                              "只问情境指定的结果，保留题中术语，不新增列名。"
                              "例如：如果两行记录只有主码不同，去掉主码再投影后还剩几行？"
                              "不要照搬例子，禁止写答案。", "本题情境：" + condition, "追问："])
            else:
                parts.extend(["[输出格式]", "只写一个含题干术语的中文自查问题。学生的作答可能错误。不得把作答当成已知事实，不写页码，不断言学生错因。"
                              "用一条记录、一个边界值或一步推导来提问。禁止复述题干、误区、结论或代码。以问号结束。"
                              "【自查】"])
        else:
            parts.extend([
                "[输出格式]",
                "【错因定位】指出需要核对的条件，不猜测出错原因。" if uncertain or not req.myAnswer
                else "【错因定位】结合已提供的作答说明需要核对的步骤，不把标签当作结论。",
                "【完整讲解】不超过 3 段，每段不超过 120 字。",
                "【自查】只提出 1 个能动手验证的问题。",
            ])
        return [
            {"role": "system", "content": system},
            {"role": "user", "content": "\n".join(parts)},
        ]

    messages = build()
    # 先裁检索和概念，最后裁题干。只有硬上限仍超出时才裁学生作答。
    for limit, allow_answer_trim in (
            (PROMPT_TARGET_TOKENS, False), (PROMPT_HARD_LIMIT_TOKENS, True)):
        while (excess := _prompt_tokens(messages) - limit) > 0:
            if retrieval:
                retrieval.pop()
            elif prereq_concept:
                prereq_concept = ""
            elif concept:
                concept = _trim_tail(concept, excess)
            elif mistakes:
                mistakes.pop()
            elif question != "（只讲概念）" and question:
                question = _trim_tail(question, excess)
            elif allow_answer_trim and my_answer != "未提供具体作答" and my_answer:
                my_answer = _trim_tail(my_answer, excess)
            else:
                break
            messages = build()
    return messages
