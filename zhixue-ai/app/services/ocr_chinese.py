"""中文题干的单字复核。两个视图须独立支持完整候选行，保留首读分数。"""
from __future__ import annotations

import logging
import re
import time
import unicodedata
from collections.abc import Callable, Sequence
from typing import Any

logger = logging.getLogger(__name__)

# 横向缩放、上下补边相对行高的比例。只用原框像素，不取相邻行内容。
CHINESE_CROPS = {
    "upright_zh_wide": (1.25, 0), "upright_zh_padded": (1.25, .04), "upright_zh_margin": (1.15, .16),
}
_TERM = re.compile(
    r"(?P<comparison>(?<=[大小等高低])[干千手](?=\s*[0-9]))"
    r"|(?P<key>(?<=[主外])[的玛吗马](?=\s*[a-zA-Z]))"
    r"|(?P<select>(?<=筛)[迭逸])|(?P<write>(?<=编)[鸟乌](?=\s*[a-zA-Z]))"
    r"|(?P<number>(?<=编)弓)|(?P<find>^我(?=出(?:至少|至多|所有|每|满足|符合|表中)))"
)
_TARGET = dict(comparison="于", key="码", select="选", write="写", number="号", find="找")
_QUESTION_NUMBER = re.compile(r"^(?:第\s*)?\(?[一二三四五六七八九十百零\d]{1,6}\s*(?:[题)]\s*[.、:]?|[.、:])\s*")
_ANSWER = re.compile(r"^[【\[(]?\s*(?:答|解答|解(?=\s*(?:[:】\])]|\Z))|作答|解析|参考答案|我的答案|正确答案|学生答案)")
_OPTION_OR_SQL = re.compile(
    r"^(?:选项|[(【\[]?[A-H][)】\].、:\s]|(?:SELECT|INSERT|DELETE|UPDATE|CREATE|WHERE|FROM|GROUP|ORDER|"
    r"HAVING|VALUES|AND|OR|JOIN|SET|ALTER|DROP|WITH|UNION|LIMIT)\b)", re.ASCII | re.I,
)


def _prefix(text: str) -> str:
    # 仅归一化用于判定的前缀，绝不把归一化文本写回识别结果。
    return _QUESTION_NUMBER.sub("", unicodedata.normalize("NFKC", text[:48]), count=1)


def _proposal(text: str, score: float) -> tuple[str, str] | None:
    if not .50 <= score < .98 or not 4 <= len(text) <= 96:
        return None
    match = _TERM.search(text)
    if not match or not match.lastgroup or _TERM.search(text, match.end()):
        return None
    if _OPTION_OR_SQL.match(_prefix(text)) or any(s in text for s in ("＂", "－－", "／＊", "＊／")):
        return None
    # 只有位于短语开头或数据库术语上下文才复读，避免碰到“店主的VIP名单”等正常表达。
    if match[0] == "的" and not re.search(r"(?:^|[，,、：:。；;\s]|表的|作为|定义为)[主外]$", text[:match.start()]):
        return None
    expected = text[:match.start()] + _TARGET[match.lastgroup] + text[match.end():]
    return expected, match.lastgroup


def review_terms(items: Sequence, texts: list[str], eligible: list[int],
                 read: Callable[[Any, str], tuple[str, float]], remaining: int, deadline: float) -> None:
    """先完成 SQL 核验。仅用剩余名额复读题干，答案标记之后的续行也不处理。"""
    if not remaining or not eligible:
        return
    answer_start = next((i for i, text in enumerate(texts) if _ANSWER.match(_prefix(text))), len(texts))
    for i in eligible:
        if not remaining or i >= answer_start or time.monotonic() >= deadline:
            break
        box, raw, score = items[i]
        proposal = _proposal(str(raw).strip(), float(score))
        if not proposal:
            continue
        remaining -= 1
        expected, kind = proposal
        second = "upright_zh_margin" if kind in ("write", "select", "find") else "upright_zh_wide"
        try:
            for mode in ("upright_zh_padded", second):
                if time.monotonic() >= deadline:
                    return
                candidate, confidence = read(box, mode)
                if not max(.90, score - .02) <= confidence <= 1 or candidate.split() != expected.split():
                    break
            else:
                # 原图两次均通过后，只合入该汉字，不能撤销单独核验过的字段拼写。
                updated = _proposal(texts[i], float(score))
                if updated and updated[1] == kind:
                    texts[i] = updated[0]
        except Exception as exc:
            logger.warning("OCR 中文复读失败，保留原识别结果 type=%s", type(exc).__name__)
