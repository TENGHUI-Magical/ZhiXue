"""按原图复读可能改变题意的短片段。保留首读行分，不按题库答案纠错。"""
from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable, Sequence
from typing import Any

from app.services import ocr_regions as regions
from app.services.ocr_candidates import DIGITS, PAIR, PROTECTED, PageHints, Retry, pair_retry
from app.services.ocr_chinese import review_terms
from app.services.ocr_layout import overwritten_box
from app.services.ocr_stems import paired_fields

logger = logging.getLogger(__name__)
# 仅追加识别，不再次跑检测和方向分类。限制每图尝试次数和发起新推理的时间。
_MAX_ROWS = 4
_BUDGET_SECONDS = 2.0
_RANGE = re.compile(r"在([0-9]{1,12})(到|至)([0-9SOoIl]{2,12})之间")
Reader = Callable[[Any, str], tuple[str, float]]


def _range_read(text: str, match: re.Match, read: Callable[[str], tuple[str, float]]) -> str:
    """只采纳三次均读到相同上下界的数值，不把字形转换本身当成答案。"""
    guess = match[3].translate(DIGITS).replace("S", "5")
    candidates = {guess}
    if guess.endswith("00"):
        candidates.add(guess + "0")
    for variant in ("range_left", "range_center", "range_right"):
        result, score = read(variant)
        found = _RANGE.search("".join(result.split()))
        if (not .85 <= score <= 1 or not found or (found[1], found[2]) != (match[1], match[2])
                or found[3] not in candidates):
            return text
        candidates = {found[3]}
    return text[:match.start(3)] + found[3] + text[match.end(3):]


_BAD_TYPE = re.compile(r"([a-z]\w*)\s+(VAR)?CHAR[C(][SOIl]\)(\s+.+)", re.ASCII | re.I)
_GOOD_TYPE = re.compile(r"([a-z]\w*)\s+(VAR)?CHAR\(\d{1,4}\)(\s+.+)", re.ASCII | re.I)
# 仅复读损坏的短编号序列，完整引号、自然语言、字符串拼接和注释一律跳过。
_CODE = re.compile(
    r"(?i:VALUES)[(Cc]\s*'[A-Z]\d{2,5}\s*,\s*([A-Z]\d{2,5})\s*,"
    r"\s*'[A-Za-z0-9._/-]{1,32}'\s*\)\s*;?", re.ASCII
)


def _column_read(text: str, match: re.Match, read) -> str:
    """仅在两种行裁切均读到合法长度、同一字段和相同约束时替换。"""
    candidate, score = read("original")
    if not .88 <= score <= 1:
        return text
    good = _GOOD_TYPE.fullmatch(candidate)
    if (not good or good[1].lower() != match[1].lower() or good.groups()[1:] != match.groups()[1:]):
        return text
    repeat, score = read("trim_narrow")
    return candidate if candidate == repeat and .88 <= score <= 1 else text


def _code_read(text: str, match: re.Match, read, codes: set[str]) -> str:
    """只认上方实写的编号。缺引号仍原样留给学生检查，完整字面值不参与。"""
    candidate, score = read("original")
    if candidate not in codes or len(candidate) != len(match[1]) or not .85 <= score <= 1:
        return text
    repeat, score = read("narrow")
    if repeat != candidate or not .85 <= score <= 1:
        return text
    return text[:match.start(1)] + candidate + text[match.end(1):]


_CLAUSE = re.compile(
    r"((?:WHERE|AND|OR|HAVING)\s+[a-z_]\w{0,62}\s*)([<>](?:\s*=)?|=)(\s*)(\d[0-9OoIl]{0,15})(\s*;?)",
    re.I | re.ASCII,
)


def _condition_read(text: str, source: re.Match, read: Callable[[str], tuple[str, float]]) -> str:
    """短条件行只接受补零、混淆字形或缺失的不等号，三次复读必须同意整行。"""
    old_op = source[2].strip().replace(" ", "")
    number = source[4].translate(DIGITS)
    allowed = {(old_op, number)}
    if number == source[4] and not number.startswith("0"):
        if number.endswith("0") or len(number) == 1:
            allowed.update((old_op, number + "0"*n) for n in (1, 2, 3))
        if old_op == "=":
            allowed.update((op, number) for op in (">=", "<="))
    for variant in ("contrast", "scale_large", "scale_tall"):
        candidate, score = read(variant)
        m = _CLAUSE.fullmatch(candidate.strip())
        if not .93 <= score <= 1 or not m or not m[4].isdigit():
            return text
        if (m[1].split() != source[1].split() or m[5].strip() != source[5].strip()
                or (m[2].strip(), m[4]) not in allowed):
            return text
        allowed = {(m[2].strip(), m[4])}
    op, digits = allowed.pop()
    return source[1] + op + source[3] + digits + source[5]


_GROUP_FILTER = re.compile(r"HA[UV][I1ZL]NG(?=\s+(?:COUNT|SUM|AVG|MAX|MIN)\s*[(])", re.ASCII | re.I)
_INSERT_HEADER = re.compile(r"INSERT\s+INTO\s+[a-z_]\w*\s+VALUES", re.ASCII | re.I)


_AGGREGATE = re.compile(
    r"SELECT\s*([a-z]\w{0,62})\s*,\s*(COUNT|SUM|AVG|MIN|MAX)\s*[(C]\s*([a-z]\w{0,62}(?:-[a-z]\w*)?)\s*\)",
    re.ASCII | re.I,
)


def _aggregate_line(text: str):
    match = _AGGREGATE.fullmatch(text)
    return f"SELECT {match[1]}, {match[2].upper()}({match[3]})" if match else None


def _upright_sql(box, variant, deadline, read):
    """只接收完整的查询、聚合或双条件行，其他方向猜测不参与投票。"""
    if time.monotonic() >= deadline:
        return None
    raw, confidence = read(box, variant)
    value = " ".join(raw.split())
    if not .90 <= confidence <= 1 or PROTECTED.search(value):
        return None
    if re.fullmatch(r"SELECT\s+[\w.,， -]{3,100}\s+FROM\s+\w+[.;]?", value, re.ASCII | re.I):
        return re.sub(r"(?i)^(SELECT)\s+|\s+(FROM)\s+", lambda m: "SELECT " if m[1] else " FROM ", value)
    return value if PAIR.fullmatch(value) else _aggregate_line(value)


def recover_rows(items: Sequence, read: Reader) -> list:
    """方向分类偶尔会颠倒一整行。低分宽行最多复读两行，仍不可靠的按原门槛过滤。"""
    result = []
    attempts = 0
    deadline = time.monotonic() + 1.2
    for item in items:
        box, _, score = item
        keep = float(score) >= .50
        if (score < .60 and attempts < 2 and time.monotonic() < deadline
                and isinstance(box, (list, tuple)) and len(box) == 4):
            xs, ys = zip(*box)
            if max(xs)-min(xs) >= 4 * max(1, max(ys)-min(ys)):
                attempts += 1
                try:
                    for first, second in (("upright_wide", "upright_wider"), ("original", "contrast")):
                        value = _upright_sql(box, first, deadline, read)
                        if value and value == _upright_sql(box, second, deadline, read):
                            item = [box, value, score]  # 恢复整行也保留首读低分。
                            keep = True
                            break
                except Exception as exc:
                    logger.warning("OCR 低分行复读失败，保留原过滤规则 type=%s", type(exc).__name__)
        if keep:
            result.append(item)
    return result


def _pair_read(text: str, read: Callable[[str], tuple[str, float]]) -> str:
    """三种裁切只能在单一位置补零或补比较符，其他条件、逻辑连接和字段保持不变。"""
    glued = text.startswith("WHERE") and not text[5:6].isspace()
    original = text
    if glued:
        text = "WHERE " + text[5:]
    source = PAIR.fullmatch(text)
    if not source:
        return original
    vote = None
    variants = ("upright", "upright_contrast", "upright_scale") if glued else ("original", "contrast", "scale_large")
    for variant in variants:
        raw, score = read(variant)
        candidate = PAIR.fullmatch(raw.strip())
        if not candidate or not (.89 if glued else .91) <= score <= 1 or (vote and candidate.groups() != vote):
            return original
        vote = candidate.groups()
    assert vote is not None
    changed = [i for i, (a, b) in enumerate(zip(source.groups(), vote, strict=True), 1) if a != b]
    if len(changed) != 1:
        return original
    pos = changed[0]
    old, new = source[pos], vote[pos-1]
    if pos in (3, 7):
        if old.startswith("0") or new not in {old + "0"*n for n in (1, 2, 3)}:
            return original
    elif pos not in (2, 6) or old != "=" or new not in (">=", "<="):
        return original
    return text[:source.start(pos)] + new + text[source.end(pos):]


def _damaged_header(text: str, read: Callable[[str], tuple[str, float]]) -> str:
    """短行方向错判时按水平重读。只允许识别完整的插入语句头，不接触下一行的值。"""
    votes = []
    for variant in ("original", "contrast", "scale_large"):
        raw, score = read(variant)
        value = " ".join(raw.split())
        if not .93 <= score <= 1 or not _INSERT_HEADER.fullmatch(value):
            return text
        votes.append(value)
    # 关键字忽略大小写，表名至少两票完全相同，另一票也只能是大小写分歧。
    if len({v.lower() for v in votes}) == 1:
        names = [v.split()[2] for v in votes]
        for name in names:
            if names.count(name) >= 2:
                return f"INSERT INTO {name} VALUES"
    return text


_EDITED = re.compile(r"((?:WHERE\s+)?[a-z]\w*\s*(?:<=|>=|=|<|>)\s*)\+(0{2,8}[1-9]\d{0,5})", re.I | re.ASCII)
_BAD_AGGREGATE = re.compile(r"S[A-Z]{4,7}\s*\w+[.,]\s*(?:COUNT|SUM|AVG|MIN|MAX)\s*C[\w-]+\)", re.I | re.ASCII)
_EMBEDDED_ZERO = re.compile(r"FROM\s+([a-z]+)0([a-z]+_\d{1,6})", re.I | re.ASCII)
_GLUED_PAIR = re.compile(r"WHERE([a-z_]\w*)\s*=\s*\d+\s+OR\s+\1\s*=\s*\d+", re.ASCII)


def _read_line(items, i, texts, hints: PageHints, gray, read: Reader,
               deadline: float, pending_chinese: list[int]) -> str | None:
    """按优先级只选一条规则。None 表示未入选，返回原文也计入复读预算。"""
    box, _, score = items[i]
    text = texts[i]
    sample = box

    def crop(variant: str, region=None) -> tuple[str, float]:
        if time.monotonic() >= deadline:
            return "", 0.0
        return read(sample if region is None else region, variant)

    if gray is not None:
        if score < .95 and (edited := _EDITED.fullmatch(text)):
            number = regions.replacement_number(gray, box, edited[2], crop)
            return edited[1] + number if number else text
        if _BAD_AGGREGATE.fullmatch(text):
            votes = [_aggregate_line(raw) for raw, conf in map(crop, ("upright_contrast", "upright_wide"))
                     if .88 <= conf <= 1]
            return votes[0] if len(votes) == 2 and votes[0] and votes[0] == votes[1] else text
        if score < .92 and (zero := _EMBEDDED_ZERO.fullmatch(text)):
            target = zero[1] + "o" + zero[2]
            for mode, floor in (("upright_contrast", .92), ("upright_wider", .85)):
                raw, conf = crop(mode)
                if not floor <= conf <= 1 or re.sub(r"^(?i:FROM)\s+", "", raw) != target:
                    return text
            return "FROM " + target
        sign = text in ("<", ">") and 0 < i < len(items)-1
        projection = regions.DAMAGED_FROM.fullmatch(text)
        if sign or projection:
            # 几何预检尚未选中该行。只有选中后的推理失败才占用一次预算。
            try:
                sample = (regions.projection_crop(box, gray, projection) if projection
                          else regions.isolated_comparison(items, i, text, gray))
            except (ValueError, TypeError, IndexError, AttributeError) as exc:
                logger.warning("OCR 局部框不可用，保留首读 type=%s", type(exc).__name__)
                return None
            if sample is None:
                return None
            if projection:
                replacement = text[:projection.start(1)] + "FROM" + text[projection.end(1):]
                plan = Retry.line(replacement, ("original", "scale_tall"), .84, "FROM")
            else:
                replacement = "<" if text == ">" else ">"
                expected = "".join(items[i-1][1].split()) + replacement + items[i+1][1].strip()
                plan = Retry.line(replacement, ("scale_tall", "upright_scale"), .95, expected)
            return plan.verify(text, crop)

    if option := hints.option(text, float(score)):
        return option.verify(text, crop)
    if PROTECTED.search(text):
        if gray is None or not hints.codes or not (code := _CODE.fullmatch(text)):
            return None
        center = (code.start(1) + code.end(1)) / (2 * len(text))
        sample = overwritten_box(box, gray, center, len(code[1]))
        return _code_read(text, code, crop, hints.codes) if sample is not None else None
    if gray is not None and (table := regions.TABLE.fullmatch(text)):
        return regions.table_read(text, table, box, gray, crop)
    if pair_retry(text, float(score)) or (score < .95 and _GLUED_PAIR.fullmatch(text)):
        return _pair_read(text, crop)
    header = (float(score) < .70 and i + 1 < len(texts) and re.fullmatch(r"[a-zA-Z ]{5,64}", text)
              and re.match(r"^\(\s*'", texts[i+1]))
    if header or (gray is not None and score < .96 and regions.MIXED_HEADER.fullmatch(text)):
        if header:
            # 表头和大小写分两次确认。后一步失败不能撤销已确认的表头。
            texts[i] = _damaged_header(text, crop)
        return regions.header_case(texts[i], box, gray, crop) if gray is not None else texts[i]
    if (group := _GROUP_FILTER.match(text)) and group[0].upper() != "HAVING":
        new = "HAVING" + text[group.end():]
        return Retry.line(new, ("contrast", "scale_large", "scale_tall"), .90).verify(text, crop)
    if float(score) < .88 and (clause := _CLAUSE.fullmatch(text)):
        return _condition_read(text, clause, crop)
    if column := _BAD_TYPE.fullmatch(text):
        return _column_read(text, column, crop)
    if (interval := _RANGE.search(text)) and not interval[3].isdigit():
        return _range_read(text, interval, crop)
    plan = hints.plan(text, float(score))
    # 字段与汉字分别取证。只有未选中 SQL 规则或核验“字段的类型”的行可参与中文复读。
    if plan is None or plan.kind == "typed":
        pending_chinese.append(i)
    return plan.verify(text, crop) if plan else None


def refine_texts(items: Sequence, read: Reader, gray=None) -> list[str]:
    """仅改有多次像素识别支持的目标，分歧、超时或失败时保留原文。"""
    texts = [str(item[1]).strip() for item in items]
    hints = PageHints(texts)
    pending_chinese: list[int] = []
    deadline = time.monotonic() + _BUDGET_SECONDS
    attempts = 0
    try:
        verified = paired_fields(items, gray)
    except (ValueError, TypeError, IndexError, AttributeError) as exc:
        logger.warning("OCR 同页参照不可用，保留常规复读 type=%s", type(exc).__name__)
        verified = {}
    for i in range(len(items)):
        if i in verified:
            texts[i] = verified[i]
            continue
        if attempts >= _MAX_ROWS or time.monotonic() >= deadline:
            break
        try:
            value = _read_line(items, i, texts, hints, gray, read, deadline, pending_chinese)
            if value is None:
                continue
            texts[i] = value
        except Exception as exc:
            # 不记录题干、图片或识别引擎的原始错误详情。
            logger.warning("OCR 局部复读失败，保留已确认内容 type=%s", type(exc).__name__)
        attempts += 1
    review_terms(items, texts, pending_chinese, read, _MAX_ROWS - attempts, deadline)
    return texts
