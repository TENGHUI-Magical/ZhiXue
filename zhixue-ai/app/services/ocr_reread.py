"""按原图复读可能改变题意的短片段。保留首读行分，不按题库答案纠错。"""
from __future__ import annotations

import logging
import re
import time
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from app.services.ocr_layout import overwritten_box
from app.services.ocr_stems import local_stems, paired_fields

logger = logging.getLogger(__name__)
# 仅追加识别，不再次跑检测和方向分类。限制每图尝试次数和发起新推理的时间。
_MAX_ROWS = 4
_BUDGET_SECONDS = 2.0
_COMPARISON = re.compile(
    r"(?P<field>[A-Za-z_]\w{0,63})\s*(?P<op>[<>]二|>=|<=|<>|!=|[=<>])\s*"
    r"(?P<num>[0-9][0-9OoIl]{0,17})$", re.ASCII
)
_ALIAS = re.compile(r"AS\s*([a-z]\w*-[a-z]\w*)$", re.I | re.ASCII)
_ORDERING = re.compile(r"(?:ORDER|GROUP)\s*BY\s*([a-z]\w*)\b", re.I | re.ASCII)
_DIGITS = str.maketrans("OoIl", "0011")
_RANGE = re.compile(r"在([0-9]{1,12})(到|至)([0-9SOoIl]{2,12})之间")
_WORD = re.compile(r"(?<!\w)[A-Za-z]\w{3,62}(?!\w)", re.ASCII)
_OPTION_FIELD = re.compile(r"^[A-H][.．、]\s*([A-Za-z]\w*)\s*([=二])", re.ASCII)
_PROTECTED = re.compile(r"""['"＇“”‘’\x60]|--|/\*|\*/""")
Reader = Callable[[Any, str], tuple[str, float]]


def _field(match: re.Match) -> str:
    # 手写行常丢失关键字后的空格。只拆大写关键字，保留字段原有拼写。
    return re.sub(r"^(?:WHERE|AND|OR|HAVING)(?=[A-Za-z_])", "", match["field"])


@dataclass(frozen=True)
class _Retry:
    replacement: str
    variants: tuple[str, ...]
    floor: float
    # 只比较整段标识符、运算符和数值，不能用 cost 匹配 unit_cost。
    expected: frozenset[str]
    kind: str = "comparison"


def _range_read(text: str, match: re.Match, read: Callable[[str], tuple[str, float]]) -> str:
    """只采纳三次均读到相同上下界的数值，不把字形转换本身当成答案。"""
    guess = match[3].translate(_DIGITS).replace("S", "5")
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


_PLAIN_COLUMNS = re.compile(
    r"(?:SELECT|GROUP\s+BY|ORDER\s+BY)\s+[01A-Za-z]\w{0,62}"
    r"(?:\s*,\s*[01A-Za-z]\w{0,62}){1,15}(?:\s+FROM\s+[A-Za-z_]\w{0,62})?;?", re.ASCII | re.I
)
_FIELD_START = r"\b(?:WHERE|AND|OR|SELECT|GROUP\s+BY|ORDER\s+BY)\s+"
_FIELD_TOKEN = r"([01A-Za-z]\w{3,62})\b"


def _same_shape(word: str, name: str) -> bool:
    if len(word) != len(name):
        # 下划线可能出现在复合列名中部。多读时只考虑重复的下划线。
        if len(name) == len(word) + 1:
            return any(c == "_" and name[:i] + name[i+1:] == word for i, c in enumerate(name))
        return len(name) + 1 == len(word) and word.replace("__", "_", 1) == name
    diff = [(x, y) for x, y in zip(word, name, strict=True) if x != y]
    return len(diff) == 1 and any(a in group and b in group for a, b in diff
                                  for group in ("1lIi", "0Oo", "5Ss", "8B"))


def _identifier_plan(text: str, score: float, identifiers: set[str]) -> _Retry | None:
    """同页完整拼写仅触发复读。两次复读均须读到完整字段和匹配的上下文。"""
    # 只在纯列清单中把逗号当分隔符，避免将函数参数或表达式按列名改写。
    start = rf"(?:{_FIELD_START}|,\s*)" if _PLAIN_COLUMNS.fullmatch(text) else _FIELD_START
    witnesses = identifiers.difference(_WORD.findall(text))
    candidate = None
    for field in re.finditer(start + _FIELD_TOKEN, text, re.ASCII | re.I):
        word = field[1]
        for name in witnesses:
            if _same_shape(word, name):
                if candidate is not None:
                    return None
                candidate = text[:field.start(1)] + name + text[field.end(1):]
    if candidate is not None:
        return _Retry(candidate, ("narrow", "padded_narrow"), max(.90, score-.04),
                      frozenset(["".join(candidate.split())]), "line")
    for match in _WORD.finditer(text):
        word = match[0]
        typed = text[match.end():].startswith("的类型")
        if not word.islower() or not (typed or "_" in word or "主码" in text or "外码" in text):
            continue
        candidates = [
            name for name in witnesses if len(name) == len(word) + 1
            and any(name[:i] + name[i+1:] == word for i in range(len(name)))
        ]
        if len(candidates) == 1:
            replacement = text[:match.start()] + candidates[0] + text[match.end():]
            if typed:
                variants = (("field_left", "field_center") if match.start() >= len(text) * .4
                            else ("narrow", "padded_narrow"))
                return _Retry(replacement, variants, max(.90, score - .06), frozenset(candidates), "typed")
            return _Retry(replacement, ("narrow", "padded_narrow"), max(.88, score - .06),
                          frozenset(["".join(replacement.split())]), "line")
    # 独立字段行，例如跨行的外码末尾。表达式中的减号不参与。
    if re.fullmatch(r"[a-z]\w*-[a-z]\w*[)）,，]?", text, re.ASCII):
        replacement = text.replace("-", "_")
        if replacement.rstrip(")）,，") in identifiers:
            return _Retry(replacement, ("original", "narrow"), max(.88, score),
                          frozenset([replacement]), "line")
    return None


def _plan(text: str, score: float, order_keys: set[str], numbers: dict) -> _Retry | None:
    alias = _ALIAS.fullmatch(text)
    if alias and alias[1].replace("-", "_") in order_keys:
        replacement = text.replace("-", "_")
        return _Retry(replacement, ("compact", "narrow"), max(.85, score),
                      frozenset(["".join(replacement.split())]))

    match = _COMPARISON.search(text)
    if not match or any(q in text for q in ("'", '"', "\x60")):
        return None
    num, op, field = match["num"], match["op"], _field(match)
    if "二" in op and num.isdigit():
        op = op[0] + "="
        replacement = text[:match.start("op")] + op + text[match.end("op"):]
        variants = ("original", "contrast")
        floor = max(.85, score - .06)
    else:
        if not num.isdigit() and "二" not in op:
            num = num.translate(_DIGITS)
            replacement = text[:match.start("num")] + num
        else:
            # 其他行只能触发复读。多种可能、前导零和普通数值均保持原样。
            alternatives = set()
            for other_op, other in numbers[field]:
                if op == "=" and other_op in (">=", "<=") and other == num:
                    alternatives.add((other_op, num))
                elif (not num.startswith("0") and (len(num) == 1 or num.endswith("0"))
                      and other in {num + "0" * n for n in (1, 2, 3)}):
                    alternatives.add((op, other))
            if len(alternatives) != 1:
                return None
            op, num = alternatives.pop()
            replacement = text[:match.start("op")] + op + text[match.end("op"):match.start("num")] + num
        variants = ("wide_tail", "middle_tail", "short_tail")
        floor = max(.85, score)

    # 裁剪可能只截到紧邻字段的部分关键字。只容许首读包含的前缀，不改字段大小写。
    raw = match["field"]
    prefix = re.search(r"\b(WHERE|AND|OR|HAVING)\s+$", text[:match.start()], re.I)
    if prefix:
        raw = prefix[1] + raw
    allowed = frozenset(raw[i:].lower() + op + num for i in range(len(raw) - len(field) + 1))
    return _Retry(replacement, variants, floor, allowed)


def _agrees(candidate: str, plan: _Retry) -> bool:
    if plan.kind == "spaced":
        return " ".join(candidate.split()) in plan.expected
    if plan.kind == "typed":
        match = re.search(r"(?<!\w)([A-Za-z]\w*)的类型", candidate, re.ASCII)
        return bool(match and match[1] in plan.expected)
    if plan.kind == "line":
        return "".join(candidate.split()) in plan.expected
    if m := _COMPARISON.search(candidate.strip()):
        return m["field"].lower() + m["op"] + m["num"] in plan.expected
    return "".join(candidate.split()) in plan.expected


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
    number = source[4].translate(_DIGITS)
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



# 限制到两个完整的整数比较。不能在有引号、小数、算术表达式的条件中补字符。
_PAIR = re.compile(
    r"WHERE\s+([a-z_]\w*)\s*(>=|<=|<>|!=|[<>=])\s*(\d{1,16})\s+(AND|OR)\s+"
    r"([a-z_]\w*)\s*(>=|<=|<>|!=|[<>=])\s*(\d{1,16})(;?)", re.ASCII | re.I
)
_GROUP_FILTER = re.compile(r"HA[UV][I1ZL]NG(?=\s+(?:COUNT|SUM|AVG|MAX|MIN)\s*[(])", re.ASCII | re.I)
_INSERT_HEADER = re.compile(r"INSERT\s+INTO\s+[a-z_]\w*\s+VALUES", re.ASCII | re.I)



_AGGREGATE = re.compile(
    r"SELECT\s*([a-z]\w{0,62})\s*,\s*(COUNT|SUM|AVG|MIN|MAX)\s*[(C]\s*([a-z]\w{0,62}(?:-[a-z]\w*)?)\s*\)",
    re.ASCII | re.I,
)


def _aggregate_line(text: str):
    match = _AGGREGATE.fullmatch(text)
    return f"SELECT {match[1]}, {match[2].upper()}({match[3]})" if match else None


def _replacement_number(gray, box, digits, read):
    """划改数字和新值必须分离。旧值中部有长横贯穿多笔，右侧须经两次独立裁剪复核。"""
    import numpy as np

    xs, ys = zip(*box)
    x, y, r, b = map(round, (min(xs), min(ys), max(xs), max(ys)))
    h = b-y
    if not (28 <= h <= 180 and 4*h < r-x < 22*h and 0 <= x < r <= gray.shape[1] and 0 <= y < b <= gray.shape[0]):
        return None
    patch = gray[y:b, x:r]
    dark, paper = np.percentile(patch, [2, 85])
    if paper-dark < 70:
        return None
    ink = patch < (dark+paper)/2
    cols = np.flatnonzero(ink.any(axis=0))
    gaps = np.flatnonzero(np.diff(cols) > .17*h)
    for cut in reversed(gaps):
        end = int(cols[cut])+1
        if end < .53*(r-x):
            break
        start = int(cols[cut+1])
        if not .3*h < cols[-1]-start < 2*h:
            continue
        left = max(0, end-round(2*h))
        # 允许斜划线，逐列投影后检查上下两侧都有独立的数字笔画。
        middle = ink[round(.34*h):round(.68*h), left:end].any(axis=0)
        absent = np.flatnonzero(~middle)
        l = left + (int(absent[-1])+1 if len(absent) else 0)
        if end-l < 1.05*h:
            continue
        band = ink[:, l:end]
        line = int(band[round(.34*h):round(.68*h)].sum(axis=1).argmax()) + round(.34*h)
        pad = round(.10*h)
        if (band[line].sum() < .33*(end-l) or
                min(band[:line-pad].any(axis=0).sum(), band[line+pad:].any(axis=0).sum()) < .16*h):
            continue
        result = None
        for margin in (.04, .12):
            a = x+max(end+1, start-round(margin*h))
            raw, score = read("original", [[a, y], [r, y], [r, b], [a, b]])
            val = raw.strip()
            if (not .90 <= score <= 1 or not re.fullmatch(r"[1-9]\d{0,5}", val, re.ASCII)
                    or not digits.endswith(val) or (result and val != result)):
                return None
            result = val
        return result
    return None


def recover_rows(items: Sequence, read: Reader) -> list:
    """方向分类偶尔会颠倒一整行。低分宽行最多复读两行，仍不可靠的按原门槛过滤。"""
    result = []
    attempts = 0
    deadline = time.monotonic() + 1.2
    for item in items:
        box, text, score = item
        # 首读低于引擎原输出阈值时，必须恢复完整结构才显示，并保留低行分。
        fallback = float(score) >= .50
        if (score < .60 and attempts < 2 and time.monotonic() < deadline
                and isinstance(box, (list, tuple)) and len(box) == 4):
            xs, ys = zip(*box)
            if max(xs)-min(xs) >= 4 * max(1, max(ys)-min(ys)):
                attempts += 1
                try:
                    for variants in (("upright_wide", "upright_wider"), ("original", "contrast")):
                        first = None
                        for variant in variants:
                            if time.monotonic() >= deadline:
                                break
                            raw, confidence = read(box, variant)
                            value = " ".join(raw.split())
                            if not .90 <= confidence <= 1 or _PROTECTED.search(value):
                                break
                            if re.fullmatch(r"SELECT\s+[\w.,， -]{3,100}\s+FROM\s+\w+[.;]?", value, re.ASCII | re.I):
                                value = re.sub(r"(?i)^(SELECT)\s+|\s+(FROM)\s+",
                                               lambda m: "SELECT " if m[1] else " FROM ", value)
                            elif aggregate := _aggregate_line(value):
                                value = aggregate
                            elif not _PAIR.fullmatch(value):
                                break
                            if first and first != value:
                                break
                            first = value
                        else:
                            item = [box, first, score]
                            fallback = True
                            break
                except Exception as exc:
                    logger.warning("OCR 低分行复读失败，保留原过滤规则 type=%s", type(exc).__name__)
        if fallback:
            result.append(item)
    return result


_FROM_GROUP = re.compile(
    r"(FR[oO]M)\s+([A-Za-z_]\w*)\s+(GR[oO][uU]P)\s+BY\s+([A-Za-z_]\w*);?", re.ASCII
)


def _context_plan(text: str, score: float) -> _Retry | None:
    """只允许相邻条件的字段末位形近字或两个关键字的大小写通过更高分复读。"""
    if not .86 <= score <= .92:
        return None
    pair = _PAIR.fullmatch(text)
    if pair and re.fullmatch(r"[a-z_]{2,62}[eo]", pair[1]) and pair[5] == pair[1][:-1] + "0":
        replacement = text[:pair.start(5)] + pair[1] + text[pair.end(5):]
        # 允许第二次裁切将连接词右侧空格挤掉，不允许拆开比较符或数字。
        joined = replacement[:pair.end(4)] + replacement[pair.start(5):]
        return _Retry(replacement, ("upright_wide", "upright_wider"), max(.90, score + .02),
                      frozenset(" ".join(v.split()) for v in (replacement, joined)), "spaced")
    group = _FROM_GROUP.fullmatch(text)
    if group and group[1] != "FROM" and group[3] != "GROUP":
        replacement = "FROM" + text[group.end(1):group.start(3)] + "GROUP" + text[group.end(3):]
        return _Retry(replacement, ("contrast", "narrow", "trim_narrow"), score + .01,
                      frozenset([" ".join(replacement.split())]), "spaced")
    return None


def _pair_retry(text: str, score: float) -> bool:
    m = _PAIR.fullmatch(text)
    if not m:
        return False
    return score < .86 or (score < .93 and m[1] == m[5] and m[3] == m[7] and m[2] != m[6])


def _pair_read(text: str, read: Callable[[str], tuple[str, float]]) -> str:
    """三种裁切只能在单一位置补零或补比较符，其他条件、逻辑连接和字段保持不变。"""
    glued = text.startswith("WHERE") and not text[5:6].isspace()
    original = text
    if glued:
        text = "WHERE " + text[5:]
    source = _PAIR.fullmatch(text)
    if not source:
        return original
    vote = None
    variants = ("upright", "upright_contrast", "upright_scale") if glued else ("original", "contrast", "scale_large")
    for variant in variants:
        raw, score = read(variant)
        candidate = _PAIR.fullmatch(raw.strip())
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


_MIXED_HEADER = re.compile(
    r"(?i:INSERT\s+INTO)\s+([A-Za-z_]\w{3,62})\s+(?i:VALUES)", re.ASCII
)


def _header_case(text: str, box, gray, read) -> str:
    """只读完整插入语句头的第三个词，三个视图都支持才改一处大小写。"""
    import numpy as np

    match = _MIXED_HEADER.fullmatch(text)
    if not match:
        return text
    name = match[1]
    # 驼峰命名中两个相邻大写字母也可能是真实缩写，不据命名习惯直接转小写。
    expected, changes = re.subn(r"(?<=[a-z][A-Z])[OI](?=[a-z])", lambda m: m[0].lower(), name)
    if changes != 1:
        return text
    region = _table_patch(gray, box, len("".join(text.split())))
    if not region:
        return text
    patch, left, top = region
    h, w = patch.shape
    ink, paper = np.percentile(patch, [4, 85])
    if paper - ink < 70:
        return text
    cols = np.flatnonzero((patch < (ink+paper)/2).sum(axis=0) >= max(2, .07*h))
    spans = [r for r in np.split(cols, np.flatnonzero(np.diff(cols) > .2*h)+1) if len(r) > .15*h]
    if len(spans) != 4 or len(spans[2]) < .6*h:
        return text
    pad = round(h*.1)
    x0 = left + max(0, int(spans[2][0])-pad)
    x1 = left + min(w, int(spans[2][-1])+1+pad)
    crop = [[x0, top], [x1, top], [x1, top+h], [x0, top+h]]
    for variant in ("original", "upright_scale", "upright_wider"):
        value, score = read(variant, crop)
        if value.strip() != expected or not .93 <= score <= 1:
            return text
    return text[:match.start(1)] + expected + text[match.end(1):]


# 只处理独占一行的无引号表名。限定字母前缀和末尾至少两位数字，保留其余名称。
_TABLE = re.compile(r"((?i:FROM|JOIN|INTO)\s+)([A-Za-z]{2,26}?)([1I]\d{2,6})(;?)", re.ASCII)


def _table_patch(gray, box, count: int):
    import numpy as np

    if gray is None or gray.ndim != 2:
        return None
    corners = np.asarray(box, dtype=float)
    if corners.shape != (4, 2) or not np.isfinite(corners).all():
        return None
    left, top = np.floor(corners.min(axis=0)).astype(int)
    right, bottom = np.ceil(corners.max(axis=0)).astype(int)
    if (left < 0 or top < 0 or right > gray.shape[1] or bottom > gray.shape[0]
            or not 13 <= bottom-top <= 240 or not count*4 <= right-left <= 1600):
        return None
    return gray[top:bottom, left:right], int(left), int(top)


def _flat_stems(patch, left, top, count: int, first: int) -> tuple[int, list[list[int]] | None]:
    """核对窄竖笔的平顶和平底。数字 1 的斜挑、粘连字、笔画残缺都不能当作小写 l。"""
    import numpy as np

    bottom = top + patch.shape[0]
    dark, light = np.percentile(patch, [7, 85])
    if light - dark < 70:
        return 0, None
    ink = patch < (light + dark) / 2
    columns = np.flatnonzero(ink.any(axis=0))
    runs = np.split(columns, np.flatnonzero(np.diff(columns) > 1) + 1)
    if len(runs) != count:
        return 0, None
    found = 0
    for run in runs[first:first+2]:
        glyph = ink[:, run]
        ys = np.flatnonzero(glyph.any(axis=1))
        glyph = glyph[ys[0]:ys[-1]+1]
        h, w = glyph.shape
        if h < 13 or not .32*h <= w <= .79*h:
            break
        mid = glyph[h//3:2*h//3].mean(axis=0)
        core = np.flatnonzero(mid > .65)
        if not len(core) or core[0] < .25*w or core[-1] > .78*w or mid.mean() > .42:
            break
        # 数字 1 的左挑随高度变化，平顶字母在同一行已覆盖左侧和竖笔。
        tip = glyph[:max(2,round(h*.12))]
        if not (tip[:, :max(1,w//4)].any(axis=1) & tip[:, core].any(axis=1)).any():
            break
        if glyph[-max(2,round(h*.12)):].sum(axis=1).max() < .68*w:
            break
        found += 1
    # 单字模型容易倾向数字。只有左邻有独立的点、竖笔高于后两位数字时，才裁出两个字复读。
    if found != 1 or first < 2 or first + 2 >= len(runs):
        return found, None
    heights = [np.flatnonzero(ink[:, run].any(axis=1)) for run in runs[first-1:first+3]]
    previous, stem, d1, d2 = heights
    gaps = np.flatnonzero(np.diff(previous) > 1)
    if (len(gaps) != 1 or gaps[0] >= .35 * len(previous)
            or np.ptp(stem) <= max(np.ptp(d1), np.ptp(d2))
            or abs(np.ptp(stem) - np.ptp(previous)) > 2):
        return found, None
    x0 = int(left + (runs[first-2][-1] + runs[first-1][0]) // 2)
    x1 = int(left + (runs[first][-1] + runs[first+1][0] + 1) // 2)
    return found, [[x0, int(top)], [x1, int(top)], [x1, int(bottom)], [x0, int(bottom)]]


def _table_read(text: str, table: re.Match, box, gray, read) -> str:
    """字形与多次复读交叉验证。允许相邻两根同形竖笔被复读成 l1，不据词典补词。"""
    head, letters, digits, end = table.groups()
    start = len(head.split()[0]) + len(letters)
    count = start + len(digits) + len(end)
    region = _table_patch(gray, box, count)
    if region is None:
        return text
    patch, left, top = region
    local = local_stems(patch, left, top, letters, digits + end)
    # 保留原先整行可分割时的平顶笔画判据。大写 I 仅交给含负例的分类器。
    if digits.startswith("I") and local is None:
        return text
    stems, pair = _flat_stems(patch, left, top, count, start)
    stems = min(len(digits)-2, stems)
    prefix_box, twins = None, False
    if local:
        size, prefix_box, twins = local
    elif stems:
        size = 2 if stems == 2 and digits.startswith("11") else 1
    else:
        return text
    target = letters + "l"*size + digits[size:]
    support = {target}
    if size == 2:
        support.add(letters + "l" + digits[1:])
    supported_lines = {head.strip() + " " + name + end for name in support}
    original = " ".join(text.split())
    votes = 0
    for variant in ("narrow", "scale_tall", "upright_scale", "trim_narrow"):
        raw, confidence = read(variant)
        if not .88 <= confidence <= 1:
            continue
        value = " ".join(raw.split())
        if value in supported_lines:
            votes += 1
        elif value != original:
            return text
    if local and votes == 1 and size == 2:
        raw, confidence = read("contrast")
        if .90 <= confidence <= 1:
            value = " ".join(raw.split())
            if value in supported_lines:
                votes += 1
            elif value != original:
                return text
    if votes >= 2:
        return head + target + end
    if prefix_box is not None and (votes or twins):
        # 去掉数字后缀再次解码，避免语言模型把连续竖笔一律并入编号。
        for variant in ("original", "scale_tall"):
            raw, confidence = read(variant, prefix_box)
            if raw.strip() != letters + "l"*size or not .95 <= confidence <= 1:
                return text
        return head + target + end
    if pair is not None and letters.endswith("i") and not digits.startswith("11"):
        for variant in ("original", "scale_tall"):
            raw, confidence = read(variant, pair)
            if raw.strip() != "il" or not .94 <= confidence <= 1:
                return text
        return head + target + end
    return text


def _isolated_comparison(items: Sequence, i: int, sign: str, gray) -> tuple[list, _Retry] | None:
    """仅在同一行的字段、尖角、整数分成三框，尖角方向与首读相反时复读。"""
    import numpy as np

    left, _, right = items[i-1:i+2]
    prefix, number = left[1].strip(), right[1].strip()
    if (not re.fullmatch(r"(?:WHERE|AND|OR|HAVING)\s+[a-z_]\w{0,63}", prefix, re.I | re.ASCII)
            or not re.fullmatch(r"[0-9]{1,18}", number) or min(left[2], right[2]) < .9):
        return None
    corners = np.asarray([left[0], items[i][0], right[0]], dtype=float)
    if corners.shape != (3, 4, 2) or not np.isfinite(corners).all():
        return None
    x, y = np.floor(corners.min(axis=1)).astype(int).T
    r, b = np.ceil(corners.max(axis=1)).astype(int).T
    heights = b-y
    if (x.min() < 0 or r.max() > gray.shape[1] or y.min() < 0 or b.max() > gray.shape[0]
            or heights.min() < 10 or heights.max() > 240 or (r <= x).any()
            or np.ptp((b+y)/2) > .35*heights.min() or not 6 <= r[1]-x[1] <= 2.2*heights[1]
            or not x[0] < x[1] < x[2] or not r[0] < r[1] < r[2]
            or not all(-.3*heights[1] <= gap <= heights[1] for gap in x[1:]-r[:-1])):
        return None

    # 单个尖角每行只有一小段墨迹。排除等号、附加横笔、断笔和相邻字符。
    patch = gray[y[1]:b[1], x[1]:r[1]]
    dark, light = np.percentile(patch, [3, 85])
    if light-dark < 70:
        return None
    ink = patch < (light+dark)/2
    rows = np.flatnonzero(ink.any(axis=1))
    if len(rows) < 9 or np.ptp(rows) != len(rows)-1:
        return None
    strokes = ink[rows]
    start = strokes.argmax(axis=1)
    stop = strokes.shape[1] - strokes[:, ::-1].argmax(axis=1)
    if (stop-start).max() > .45*len(rows) or not np.array_equal(stop-start, strokes.sum(axis=1)):
        return None
    centers = (start+stop)/2
    middle = len(rows)//2
    # 两端相对中间的偏移须同时指向首读的反方向。
    direction = 1 if sign == ">" else -1
    tip = centers[middle-1:middle+2].mean()
    if min(direction*(edge.mean()-tip) for edge in (centers[:2], centers[-2:])) < .28*len(rows):
        return None
    x0, x1, y0, y1 = int(x[0]), int(r[2]), int(y.min()), int(b.max())
    region = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
    replacement = "<" if sign == ">" else ">"
    expected = "".join(prefix.split()) + replacement + number
    return region, _Retry(replacement, ("scale_tall", "upright_scale"), .95, frozenset([expected]), "line")


# 仅允许投影列与单表名之间的疑似残缺关键字，不在引号、表达式、别名或条件里替换。
_DAMAGED_FROM = re.compile(
    r"SELECT\s+[a-z_]\w{0,63}(?:\s*,\s*[a-z_]\w{0,63}){0,15}"
    r"\s+(FR[O0](?:LU|IN|RN|N|U)|FR0M)\s+[a-z_]\w{0,63};?", re.ASCII | re.I
)


def _projection_crop(box, gray, match: re.Match) -> tuple[list, _Retry] | None:
    """按墨迹列空隙定位倒数第二词。位置和词宽还要与首读行相符。"""
    import numpy as np

    corners = np.asarray(box, dtype=float)
    if corners.shape != (4, 2) or not np.isfinite(corners).all() or gray.ndim != 2:
        return None
    x, y = np.floor(corners.min(axis=0)).astype(int)
    right, bottom = np.ceil(corners.max(axis=0)).astype(int)
    h, w = bottom - y, right - x
    if not (0 <= x < right <= gray.shape[1] and 0 <= y < bottom <= gray.shape[0]
            and 13 <= h <= 240 and 4*h <= w <= 2000):
        return None
    patch = gray[y:bottom, x:right]
    dark, light = np.percentile(patch, [5, 85])
    if light - dark < 55:
        return None
    ink = patch < (dark + light) / 2
    columns = np.flatnonzero(ink.sum(axis=0) >= max(2, .09*h))
    runs = np.split(columns, np.flatnonzero(np.diff(columns) > .22*h) + 1)
    if len(runs) < 4:
        return None
    word = runs[-2]
    start, end = match.span(1)
    text = match.string
    if (not .65*h <= word[-1] - word[0] <= 3.6*h
            or abs((word[0] + word[-1]) / w - (start + end) / len(text)) > .20):
        return None
    left, right = int(x + word[0] - .1*h), int(x + word[-1] + .1*h + 1)
    region = [[left, y], [right, y], [right, bottom], [left, bottom]]
    return region, _Retry(text[:start] + "FROM" + text[end:], ("original", "scale_tall"),
                          .84, frozenset(["FROM"]), "line")


def refine_texts(items: Sequence, read: Reader, gray=None) -> list[str]:
    """仅改有多次像素识别支持的目标，分歧、超时或失败时保留原文。"""
    texts = [str(item[1]).strip() for item in items]
    order_keys = {m[1] for text in texts if (m := _ORDERING.match(text))}
    numbers = defaultdict(set)
    identifiers = set()
    codes = {m for t in texts if not _PROTECTED.search(t)
             for m in re.findall(r"\b[A-Z]\d{2,5}\b", t, re.ASCII)}
    equals = {m[1] for t in texts if (m := _OPTION_FIELD.match(t)) and m[2] == "="}
    for text in texts:
        if _PROTECTED.search(text):
            continue
        identifiers.update(t for t in _WORD.findall(text) if "_" in t)
        if m := _COMPARISON.search(text):
            numbers[_field(m)].add((m["op"], m["num"]))

    deadline = time.monotonic() + _BUDGET_SECONDS
    attempts = 0
    try:
        verified = paired_fields(items, gray)
    except (ValueError, TypeError, IndexError, AttributeError) as exc:
        logger.warning("OCR 同页参照不可用，保留常规复读 type=%s", type(exc).__name__)
        verified = {}
    for i, (box, _, score) in enumerate(items):
        if i in verified:
            texts[i] = verified[i]
            continue
        if attempts >= _MAX_ROWS or time.monotonic() >= deadline:
            break
        text = texts[i]
        option = _OPTION_FIELD.match(text)
        interval = column = code = clause = table = None
        # WHERE 与列名粘连时，仅复读同一字段两次等值比较的短句。
        pair = _pair_retry(text, float(score)) or bool(
            score < .95 and re.fullmatch(r"WHERE([a-z_]\w*)\s*=\s*\d+\s+OR\s+\1\s*=\s*\d+", text, re.ASCII)
        )
        header = (float(score) < .70 and i + 1 < len(texts)
                  and re.fullmatch(r"[a-zA-Z ]{5,64}", text) and re.match(r"^\(\s*'", texts[i+1]))
        mixed = gray is not None and score < .96 and _MIXED_HEADER.fullmatch(text)
        sample = box
        edited = gray is not None and score < .95 and re.fullmatch(
            r"((?:WHERE\s+)?[a-z]\w*\s*(?:<=|>=|=|<|>)\s*)\+(0{2,8}[1-9]\d{0,5})", text, re.I | re.ASCII)
        aggregate_row = gray is not None and re.fullmatch(
            r"S[A-Z]{4,7}\s*\w+[.,]\s*(?:COUNT|SUM|AVG|MIN|MAX)\s*C[\w-]+\)", text, re.I | re.ASCII)
        embedded_zero = gray is not None and score < .92 and re.fullmatch(
            r"FROM\s+([a-z]+)0([a-z]+_\d{1,6})", text, re.I | re.ASCII)
        if edited or aggregate_row or embedded_zero:
            plan = None
        elif gray is not None and text in ("<", ">") and 0 < i < len(items)-1:
            try:
                retry = _isolated_comparison(items, i, text, gray)
            except (ValueError, TypeError, IndexError) as exc:
                logger.warning("OCR 比较符框不可用，保留首读 type=%s", type(exc).__name__)
                continue
            if not retry:
                continue
            sample, plan = retry
        elif gray is not None and (projection := _DAMAGED_FROM.fullmatch(text)):
            try:
                retry = _projection_crop(box, gray, projection)
            except (TypeError, ValueError, IndexError, AttributeError) as exc:
                logger.warning("OCR 投影词框不可用，保留首读 type=%s", type(exc).__name__)
                continue
            if not retry:
                continue
            sample, plan = retry
        elif option and option[2] == "二" and option[1] in equals:
            # 仅复读选项头部，不接触后面的引号和文本。
            pos = option.start(2)
            expected = "".join(text[:pos].split()) + "="
            plan = _Retry(text[:pos] + "=" + text[pos + 1:], ("prefix", "prefix_narrow"),
                          max(.90, float(score)), frozenset([expected]), "line")
        elif _PROTECTED.search(text):
            code = _CODE.fullmatch(text)
            if gray is None or not codes or not code:
                continue
            center = (code.start(1) + code.end(1)) / (2 * len(text))
            sample = overwritten_box(box, gray, center, len(code[1]))
            if sample is None:
                continue
            plan = None
        elif gray is not None and (table := _TABLE.fullmatch(text)):
            plan = None
        elif pair or header or mixed:
            plan = None
        elif (group := _GROUP_FILTER.match(text)) and group[0].upper() != "HAVING":
            new_text = "HAVING" + text[group.end():]
            plan = _Retry(new_text, ("contrast", "scale_large", "scale_tall"), .90,
                          frozenset(["".join(new_text.split())]), "line")
        elif float(score) < .88 and (clause := _CLAUSE.fullmatch(text)):
            plan = None
        elif column := _BAD_TYPE.fullmatch(text):
            plan = None
        elif (m := _RANGE.search(text)) and not m[3].isdigit():
            interval = m
            plan = None
        else:
            plan = (_plan(text, float(score), order_keys, numbers)
                    or _identifier_plan(text, float(score), identifiers)
                    or _context_plan(text, float(score)))
            if plan is None:
                continue
        attempts += 1

        def crop(variant: str, region=None) -> tuple[str, float]:
            if time.monotonic() >= deadline:
                return "", 0.0
            return read(sample if region is None else region, variant)

        try:
            if edited:
                number = _replacement_number(gray, box, edited[2], crop)
                if number:
                    texts[i] = edited[1] + number
                continue
            if aggregate_row:
                votes = [val for mode in ("upright_contrast", "upright_wide")
                         for raw, conf in [crop(mode)] if .88 <= conf <= 1 and (val := _aggregate_line(raw))]
                if len(votes) == 2 and votes[0] == votes[1]:
                    texts[i] = votes[0]
                continue
            if embedded_zero:
                target = embedded_zero[1] + "o" + embedded_zero[2]
                for mode, floor in (("upright_contrast", .92), ("upright_wider", .85)):
                    raw, conf = crop(mode)
                    if not floor <= conf <= 1 or re.sub(r"^(?i:FROM)\s+", "", raw) != target:
                        break
                else:
                    texts[i] = "FROM " + target
                continue
            if table:
                texts[i] = _table_read(text, table, box, gray, crop)
                continue
            if code:
                texts[i] = _code_read(text, code, crop, codes)
                continue
            if pair:
                texts[i] = _pair_read(text, crop)
                continue
            if header or mixed:
                base = _damaged_header(text, crop) if header else text
                texts[i] = base
                if gray is not None:
                    texts[i] = _header_case(base, box, gray, crop)
                continue
            if clause:
                texts[i] = _condition_read(text, clause, crop)
                continue
            if column:
                texts[i] = _column_read(text, column, crop)
                continue
            if interval:
                texts[i] = _range_read(text, interval, crop)
                continue
            if plan is None:
                continue
            for variant in plan.variants:
                candidate, confidence = crop(variant)
                if not (plan.floor <= confidence <= 1 and _agrees(candidate, plan)):
                    break
            else:
                texts[i] = plan.replacement
        except Exception as exc:
            # 不记录题干、图片或识别引擎的原始错误详情。
            logger.warning("OCR 局部复读失败，保留首读 type=%s", type(exc).__name__)
    return texts
