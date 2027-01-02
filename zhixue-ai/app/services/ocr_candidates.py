"""从首读全文提取复读线索。只生成候选，实际替换仍须原图的各个视图一致支持。"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

_COMPARISON = re.compile(
    r"(?P<field>[A-Za-z_]\w{0,63})\s*(?P<op>[<>]二|>=|<=|<>|!=|[=<>])\s*"
    r"(?P<num>[0-9][0-9OoIl]{0,17})$", re.ASCII
)
_ALIAS = re.compile(r"AS\s*([a-z]\w*-[a-z]\w*)$", re.I | re.ASCII)
_ORDERING = re.compile(r"(?:ORDER|GROUP)\s*BY\s*([a-z]\w*)\b", re.I | re.ASCII)
DIGITS = str.maketrans("OoIl", "0011")
_WORD = re.compile(r"(?<!\w)[A-Za-z]\w{3,62}(?!\w)", re.ASCII)
_OPTION_FIELD = re.compile(r"^[A-H][.．、]\s*([A-Za-z]\w*)\s*([=二])", re.ASCII)
PROTECTED = re.compile(r"""['"＇“”‘’\x60]|--|/\*|\*/""")


def _field(match: re.Match) -> str:
    # 手写行常丢失关键字后的空格。只拆大写关键字，保留字段原有拼写。
    return re.sub(r"^(?:WHERE|AND|OR|HAVING)(?=[A-Za-z_])", "", match["field"])


@dataclass(frozen=True)
class Retry:
    replacement: str
    variants: tuple[str, ...]
    floor: float
    # 只比较整段标识符、运算符和数值，不能用 cost 匹配 unit_cost。
    expected: frozenset[str]
    kind: str = "comparison"

    @classmethod
    def line(cls, replacement: str, variants: tuple[str, ...], floor: float, expected: str | None = None):
        value = "".join(replacement.split()) if expected is None else expected
        return cls(replacement, variants, floor, frozenset([value]), "line")

    def verify(self, original: str, read) -> str:
        for variant in self.variants:
            value, confidence = read(variant)
            if not (self.floor <= confidence <= 1 and _agrees(value, self)):
                return original
        return self.replacement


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


def _identifier_plan(text: str, score: float, identifiers: set[str]) -> Retry | None:
    """同页完整拼写仅触发复读。两次复读均须读到完整字段和匹配的上下文。"""
    # 只在纯列清单中把逗号当分隔符，避免将函数参数或表达式按列名改写。
    start = rf"(?:{_FIELD_START}|,\s*)" if _PLAIN_COLUMNS.fullmatch(text) else _FIELD_START
    if not identifiers:
        return None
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
        return Retry.line(candidate, ("narrow", "padded_narrow"), max(.90, score-.04))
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
                return Retry(replacement, variants, max(.90, score - .06), frozenset(candidates), "typed")
            return Retry.line(replacement, ("narrow", "padded_narrow"), max(.88, score - .06))
    # 独立字段行，例如跨行的外码末尾。表达式中的减号不参与。
    if re.fullmatch(r"[a-z]\w*-[a-z]\w*[)）,，]?", text, re.ASCII):
        replacement = text.replace("-", "_")
        if replacement.rstrip(")）,，") in identifiers:
            return Retry.line(replacement, ("original", "narrow"), max(.88, score))
    return None


def _comparison_plan(text: str, score: float, order_keys: set[str], numbers: dict) -> Retry | None:
    alias = _ALIAS.fullmatch(text)
    if alias and alias[1].replace("-", "_") in order_keys:
        replacement = text.replace("-", "_")
        return Retry(replacement, ("compact", "narrow"), max(.85, score),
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
            num = num.translate(DIGITS)
            replacement = text[:match.start("num")] + num
        else:
            # 其他行只能触发复读。多种可能、前导零和普通数值均保持原样。
            alternatives = set()
            extended = {num + "0" * n for n in (1, 2, 3)}
            for other_op, other in numbers[field]:
                if op == "=" and other_op in (">=", "<=") and other == num:
                    alternatives.add((other_op, num))
                elif (not num.startswith("0") and (len(num) == 1 or num.endswith("0"))
                      and other in extended):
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
    return Retry(replacement, variants, floor, allowed)


def _agrees(candidate: str, plan: Retry) -> bool:
    if plan.kind == "spaced":
        return " ".join(candidate.split()) in plan.expected
    if plan.kind == "typed":
        match = re.search(r"(?<!\w)([A-Za-z]\w*)的类型", candidate, re.ASCII)
        return bool(match and match[1] in plan.expected)
    if plan.kind != "line" and (m := _COMPARISON.search(candidate.strip())):
        return m["field"].lower() + m["op"] + m["num"] in plan.expected
    return "".join(candidate.split()) in plan.expected


# 限制到两个完整的整数比较。不能在有引号、小数、算术表达式的条件中补字符。
PAIR = re.compile(
    r"WHERE\s+([a-z_]\w*)\s*(>=|<=|<>|!=|[<>=])\s*(\d{1,16})\s+(AND|OR)\s+"
    r"([a-z_]\w*)\s*(>=|<=|<>|!=|[<>=])\s*(\d{1,16})(;?)", re.ASCII | re.I
)
_FROM_GROUP = re.compile(
    r"(FR[oO]M)\s+([A-Za-z_]\w*)\s+(GR[oO][uU]P)\s+BY\s+([A-Za-z_]\w*);?", re.ASCII
)


def _context_plan(text: str, score: float) -> Retry | None:
    """只允许相邻条件的字段末位形近字或两个关键字的大小写通过更高分复读。"""
    if not .86 <= score <= .92:
        return None
    pair = PAIR.fullmatch(text)
    if pair and re.fullmatch(r"[a-z_]{2,62}[eo]", pair[1]) and pair[5] == pair[1][:-1] + "0":
        replacement = text[:pair.start(5)] + pair[1] + text[pair.end(5):]
        # 允许第二次裁切将连接词右侧空格挤掉，不允许拆开比较符或数字。
        joined = replacement[:pair.end(4)] + replacement[pair.start(5):]
        return Retry(replacement, ("upright_wide", "upright_wider"), max(.90, score + .02),
                      frozenset(" ".join(v.split()) for v in (replacement, joined)), "spaced")
    group = _FROM_GROUP.fullmatch(text)
    if group and group[1] != "FROM" and group[3] != "GROUP":
        replacement = "FROM" + text[group.end(1):group.start(3)] + "GROUP" + text[group.end(3):]
        return Retry(replacement, ("contrast", "narrow", "trim_narrow"), score + .01,
                      frozenset([" ".join(replacement.split())]), "spaced")
    return None


def pair_retry(text: str, score: float) -> bool:
    m = PAIR.fullmatch(text)
    if not m:
        return False
    return score < .86 or (score < .93 and m[1] == m[5] and m[3] == m[7] and m[2] != m[6])


class PageHints:
    """整页只扫描一次。候选来自首读，避免前一行的修正影响后续判断。"""

    def __init__(self, texts: list[str]):
        self.order_keys: set[str] = set()
        self.equals: set[str] = set()
        self.codes: set[str] = set()
        self.identifiers: set[str] = set()
        self.numbers = defaultdict(set)
        for text in texts:
            if order := _ORDERING.match(text):
                self.order_keys.add(order[1])
            if (option := _OPTION_FIELD.match(text)) and option[2] == "=":
                self.equals.add(option[1])
            if PROTECTED.search(text):
                continue
            self.codes.update(re.findall(r"\b[A-Z]\d{2,5}\b", text, re.ASCII))
            self.identifiers.update(t for t in _WORD.findall(text) if "_" in t)
            if m := _COMPARISON.search(text):
                self.numbers[_field(m)].add((m["op"], m["num"]))

    def option(self, text: str, score: float) -> Retry | None:
        # 即使尾部含引号也只裁选项头部，不触碰字面值。
        m = _OPTION_FIELD.match(text)
        if m and m[2] == "二" and m[1] in self.equals:
            pos = m.start(2)
            expected = "".join(text[:pos].split()) + "="
            return Retry.line(text[:pos] + "=" + text[pos+1:], ("prefix", "prefix_narrow"), max(.90, score), expected)
        return None

    def plan(self, text: str, score: float) -> Retry | None:
        return (_comparison_plan(text, score, self.order_keys, self.numbers)
                or _identifier_plan(text, score, self.identifiers) or _context_plan(text, score))
