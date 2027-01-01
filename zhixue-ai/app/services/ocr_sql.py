"""SQL 断词与字段修复。文字上下文只限定候选，疑似横划必须由原图确认。"""
from __future__ import annotations

import re

from app.services.ocr_pixels import bounds, ink_mask


_SIBLINGS = re.compile(
    r"SELECT\s+([a-z][a-z0-9]{2,24})_[a-z]\w*\s*[,，]\s*\1-[a-z]\w*\s+FR[O0][a-z]{1,2}\s+([a-z]\w*)[.;]?",
    re.ASCII | re.I,
)


_GAP = re.compile(
    r"(?:^SELECT\s+|,\s*|^(?:WHERE|FROM|AND|OR|JOIN|GROUP BY|ORDER BY)\s+)"
    r"(?!(?:ALL|DISTINCT|NOT|AS|BINARY|EXISTS)\b)([A-Za-z]\w{1,30})( )"
    r"(?!(?:AS|FROM|WHERE|ORDER|GROUP|AND|OR|IS|NOT|IN(?=\s*\()|LIKE|BETWEEN|JOIN|BY)\b)(?:[a-z]\w{0,30}|\d{1,8})"
    r"(?=\s*(?:,|;|[<>=!]|\bFROM\b|$))", re.I | re.ASCII,
)


def _recover_baseline(row, gray):
    """向检测框下沿外多看一小段，短线需独立、低于字身、且左右紧邻两段墨迹。"""
    text = row[1]
    if not (7 < len(text) <= 180 and not _QUOTED.search(text)):
        return row
    if not re.match(r"^(?:SELECT|WHERE|FROM|AND|OR|JOIN|GROUP BY|ORDER BY)\s", text, re.I):
        return row
    # 数字后缀粘连时仅在候选位置留一个字宽，最后仍由原图决定是否插入。
    candidate = re.sub(r"^(FROM\s+[a-zA-Z]{2,30})(\d{1,8})$", r"\1 \2", text)
    # 模糊时下划线仍被认出，但左边多了空格。只在 WHERE 等条件的标识符位置检测。
    candidate = re.sub(r"^((?:WHERE|AND|OR)\s+[A-Za-z]\w*) +_(?=\w+\s*[!<>=])", r"\1 ", candidate)
    gaps = [m.start(2) for m in _GAP.finditer(candidate)]
    if not gaps:
        return row
    import cv2 as cv
    import numpy as np

    x, y, r, b = map(round, bounds(row))
    h, w = b-y, r-x
    if h < 16 or w < 3*h or x < 0 or y < 0 or b > gray.shape[0] or r > gray.shape[1]:
        return row
    patch = gray[y:b+round(.28*h), x:r]
    dark, light = np.percentile(patch[:h], [1, 90])
    if light - dark < 55:
        return row
    # 模糊时细划线可能比主体文字浅。只对疑似粘连的表名检测低对比度短线。
    threshold = light - (.32 if candidate != text else .5)*(light-dark)
    ink = (patch < threshold).astype(np.uint8)
    _, _, components, _ = cv.connectedComponentsWithStats(ink)
    chars = list(candidate)
    for pos in gaps:
        expected = (pos+.5)*w/len(candidate)
        found = 0
        for left, top, width, height, area in components[1:]:
            if (not .15*h <= width <= .95*h or width < 3*height or area < .55*width*height
                    or not .60*h <= top <= 1.20*h or abs(left+width/2-expected) > .65*w/len(candidate)):
                continue
            # 中线附近的横杠、更长的纸张横格、孤立的噪声均不作为下划线。
            pad = round(.72*h)
            end = left + width
            for side in (ink[:h, max(0, left-pad):left], ink[:h, end:end+pad]):
                ys = np.flatnonzero(side.any(axis=1))
                if (not ys.size or ys[-1]-ys[0] < .22*h or ys[0] > top-.20*h
                        or not -.10*h <= top+height-1-ys[-1] <= .46*h):
                    break
            else:
                found += 1
        if found == 1:
            chars[pos] = "_"
    updated = "".join(chars)
    return [row[0], updated, row[2]] if updated != candidate else row


_GROUPED_COLUMN = re.compile(
    r"SELECT\s+([a-z]\w*-[a-z]\w*)\s*[,，]\s*COUNT.*", re.ASCII | re.I,
)


def _field_separator(row, gray, following):
    """同前缀列或紧接的分组列提供拼写佐证，仍须有独立的基线短划。"""
    text = row[1]
    match = _SIBLINGS.fullmatch(text)
    if match and match[1].lower() == match[2].lower():
        marks = ("_", "-")
    else:
        col = _GROUPED_COLUMN.fullmatch(text)
        if (not col or following is None or _QUOTED.search(text) or _QUOTED.search(following[1])
                or not re.fullmatch(r"FROM\s+\w+\s*GROUP\s+BY\s+" + re.escape(col[1].replace("-", "_")) + r"[.;]?",
                                    following[1], re.I | re.ASCII)):
            return row
        marks = ("-",)
    import cv2 as cv
    import numpy as np

    x, y, r, b = map(round, bounds(row))
    h, w = b - y, r - x
    if x < 0 or y < 0 or h < 24 or w < 5*h or b > gray.shape[0] or r > gray.shape[1]:
        return row
    patch = gray[y:b, x:r]
    mask = ink_mask(patch, 1, 55, 90)
    if mask is None:
        return row
    ink = mask.astype(np.uint8)
    components = cv.connectedComponentsWithStats(ink)[2]
    levels = []
    for mark in marks:
        target = (text.index(mark) + .5) * w / len(text)
        found = []
        for left, top, width, height, area in components[1:]:
            if (abs(left + width/2 - target) > .065*w or not .14*h <= width <= .55*h
                    or width < height*2 or top < .54*h or area < .30*width*height):
                continue
            if width < height*2.8:
                # 斜写短划的包围框偏高，要求两端有高度差且中间没有断开。
                segment = ink[top:top+height, left:left+width]
                if not segment.any(axis=0).all():
                    continue
                edge = segment.argmax(axis=0)
                third = max(1, width//3)
                if abs(np.median(edge[:third]) - np.median(edge[-third:])) < height*.25:
                    continue
            # 短划与前一个字母的下沿接近。保护位于字身中央的减号。
            end = max(0, int(left))
            before = ink[:, max(0, end-round(.5*h)):end]
            rows = np.flatnonzero(before.any(axis=1))
            if rows.size and abs(rows[-1] - (top+height-1)) <= .10*h and rows[0] < top+height-1-.16*h:
                found.append(top + height/2)
        if len(found) != 1:
            return row
        levels.extend(found)
    if max(levels) - min(levels) > .12*h:
        return row
    return [row[0], text.replace("-", "_", 1), row[2]]


def restore_fields(row, gray, following):
    """先核对同前缀字段，再寻找延伸到检测框下方的下划线。"""
    return _recover_baseline(_field_separator(row, gray, following), gray)


_ID = r"[A-Za-z][A-Za-z0-9_]*"
_TOKEN = re.compile(r"(?<![A-Za-z0-9_])" + _ID)
_TYPE = re.compile(
    r"(?<![A-Za-z0-9_])(VARCHAR|CHAR|DECIMAL|NUMERIC)[cC](\d{1,4}(?:[,，]\d{1,3})?)([)）])",
    re.I | re.ASCII,
)
_ALIAS = re.compile(r"(AS)\s*(" + _ID + r")$", re.I | re.ASCII)
_ORDER = re.compile(r"((?:GROUP|ORDER)\s*BY\s+)([A-Za-z]\w*_\s+[A-Za-z]\w*)(.*)", re.I | re.ASCII)
_DASH = re.compile(r"(?<=按)([a-zA-Z]\w*)[-—–]([a-zA-Z]\w*)(?=分组|排序)", re.ASCII)
_COLUMN = re.compile(
    r"^([a-z]\w*)[-—–]([a-z]\w*)(?=\s+(?:CHAR|VARCHAR|INT|BIGINT|DECIMAL|DATE)\b)", re.I | re.ASCII
)
_REFERENCE = re.compile(r"((?:参照|REFERENCES)\s*[a-z]\w*[(（])([a-z]\w*)[-—–]([a-z]\w*)(?=[)）])", re.I | re.ASCII)
_KEY = re.compile(r"^((?:FOREIGN|PRIMARY)\s+KEY\s*)[cC]([a-z]\w*)(?=[)）])", re.I | re.ASCII)
_TABLE = re.compile(
    r"(?:已知|关系|表|^INSERT\s+INTO)\s*(?P<table>[a-z]\w{1,30})(?P<open>c)"
    r"(?P=table)_[a-z]\w*\s*[,，]", re.I | re.ASCII,
)
_PRECISION = re.compile(r"(?<!\w)(DECIMAL|NUMERIC)[cC](\d{1,3})\.(\d{1,3})([)）])", re.I | re.ASCII)
_INSERT = re.compile(r"^INSERT\s+INTO\s+", re.I | re.ASCII)
_VALUES = re.compile(r"^(VALUES)\s*[cC](?=\s*'.*[)）]\s*[;；]?$)", re.I | re.ASCII)
_QUOTED = re.compile(r"""['"\x60]|--|/\*|\*/""")


def _restore_wrapped_fields(lines: list[str]) -> None:
    """列清单末端的下划线容易被读成点。保留断行，排除合法的表名.字段。"""
    context = [s for s in lines if not _QUOTED.search(s)]
    selects = {m[1] for t in context if (m := re.match(r"^SELECT\s+(" + _ID + r")\b", t, re.I | re.ASCII))}
    groups = {m[1] for t in context if (m := re.match(r"^GROUP\s+BY\s+(" + _ID + r")\b", t, re.I | re.ASCII))}
    if not selects.intersection(groups):
        return
    for i, line in enumerate(lines[:-1]):
        tail = lines[i+1]
        if _QUOTED.search(line) or _QUOTED.search(tail):
            continue
        left = re.search(r"(?:已知|关系|表)\s*" + _ID + r"[(（][\w\s,，]+[,，]\s*(" + _ID + r")\.$", line, re.ASCII)
        right = re.match(r"(" + _ID + r")\s*[,，][\w\s,，]+[)）]", tail, re.ASCII)
        if left and right:
            name = left[1] + "_" + right[1]
            if name in selects and name in groups and not any(left[1]+"."+right[1] in t for t in context):
                lines[i] = line[:-1] + "_"


def _separate_clauses(lines: list[str]) -> list[str]:
    """只在相邻子句限定了词边界时补空格，保持原行和标识符拼写。"""
    result = []
    for i, text in enumerate(lines):
        if not _QUOTED.search(text):
            # 两个符号都已识别，仅合并比较条件中的空格，不猜测缺失的符号。
            text = re.sub(r"(\b(?:WHERE|OR|AND|HAVING)\s+\w+\s*[<>]) +(?==\s*\d)", r"\1", text, flags=re.I)
            prev = result[-1] if result else ""
            if re.match(r"^(?:AND|OR)[a-z]", text):
                # 比较符、数字和下一个条件可能分别被检测成一行。
                left = " ".join(result[-3:])
                right = text + (" " + lines[i+1] if i+1 < len(lines) else "")
                if (re.search(r"\b(?:WHERE|AND|OR)\s+\w+\s*(?:[<>!=]=?|<>)\s*\d+$", left, re.ASCII)
                        and re.match(r"^(?:AND|OR)[a-z]\w*\s*(?:[<>!=]=?|<>)\s*\d+\b", right, re.ASCII)):
                    text = re.sub(r"^(AND|OR)", r"\1 ", text)
            if (re.match(r"^SELECT\s+", prev) and not _QUOTED.search(prev)
                    and not re.search(r"\bFROM\b|;", prev, re.I)):
                if i+1 < len(lines) and re.match(r"^(?:WHERE|GROUP BY|ORDER BY|HAVING)\s", lines[i+1]):
                    text = re.sub(r"^FROM(?=[A-Za-z]\w*$)", "FROM ", text, flags=re.ASCII)
                text = re.sub(r"^FROM(?=[a-z]\w*_\w+;?$)", "FROM ", text, flags=re.ASCII)
                text = re.sub(r"^(FROM\s+[A-Za-z]\w*?[a-z0-9])(GROUP|ORDER)(?=\s+BY\s+\w)",
                              r"\1 \2", text, flags=re.ASCII)
            if i+1 < len(lines) and re.match(r"^\(\s*['\d]", lines[i+1]):
                text = re.sub(r"^INSERT\s+INTO([A-Za-z]\w*?[a-z0-9])VALUES$",
                              r"INSERT INTO \1 VALUES", text, flags=re.ASCII)
        result.append(text)
    return result


def restore_sql(lines: list[str]) -> list[str]:
    """不按题库改写答案。仅处理有语法边界或同页拼写佐证的片段。"""
    lines = _separate_clauses(lines)
    context = [s for s in lines if not _QUOTED.search(s)]
    tokens = {t for s in context for t in _TOKEN.findall(s) if "_" in t}
    folded = {t.lower() for t in tokens}
    fields = {m[1] for s in context if (m := re.match(r"^WHERE\s+([a-zA-Z_]\w*)\s*[=<>]", s, re.ASCII))}
    grouped = any(re.search(r"\bGROUP\s+BY\b", s, re.ASCII | re.I) for s in context)
    aliases = {m[2] for s in lines if (m := _ALIAS.fullmatch(s)) and "_" in m[2]}
    # 只有同页存在相同精度和小数位的完整定义时才还原小数类型。
    precisions = {m.groups() for s in context
                  for m in re.finditer(r"(?<!\w)(DECIMAL|NUMERIC)\((\d{1,3}),(\d{1,3})\)", s, re.I | re.ASCII)}
    result = []
    for i, text in enumerate(lines):
        if result and _INSERT.match(result[-1]) and "(" in result[-1]:
            # 只动字面值之前的左括号，不处理引号中的任何内容。
            text = _VALUES.sub(r"\1(", text)
        if not _QUOTED.search(text):
            if (joined := re.match(r"^WHERE([a-z_]\w*)\s*[=<>]", text, re.ASCII)) and joined[1] in fields:
                text = "WHERE " + text[5:]
            if grouped:
                text = re.sub(r"^HAVING(?=(?:COUNT|SUM|MAX|MIN|AVG)\s*\()", "HAVING ", text)
            if match := _TABLE.search(text):
                tail = text[match.end():] + (lines[i + 1] if i + 1 < len(lines) else "")
                if re.match(r"^[\w\s.,，;；]*[)）]", tail, re.ASCII):
                    pos = match.start("open")
                    text = text[:pos] + "(" + text[pos + 1:]
            if (m := _PRECISION.search(text)) and m.groups()[:3] in precisions:
                text = text[:m.start()] + f"{m[1]}({m[2]},{m[3]}{m[4]}" + text[m.end():]
            if text.count(")") + text.count("）") > text.count("(") + text.count("（"):
                text = _TYPE.sub(r"\1(\2\3", text)
            # 只处理声明、外码和中文分组说明里的字段；保留 SELECT 中合法的减法。
            for pattern in (_DASH, _COLUMN, _REFERENCE):
                match = pattern.search(text)
                if match:
                    a, b = match.groups()[-2:]
                    if a + "_" + b in tokens:
                        dash = match.end() - len(b) - 1
                        text = text[:dash] + "_" + text[dash + 1:]
            if (key := _KEY.match(text)) and key[2].lower() in folded:
                text = key[1] + "(" + text[key.start(2):]
            text = re.sub(r"^(GROUP|ORDER)(BY)(?=\s+[a-z])", r"\1 \2", text, flags=re.I | re.ASCII)
            if match := _ORDER.fullmatch(text):
                joined = "".join(match[2].split())
                if joined in aliases:
                    text = match[1] + joined + match[3]
        result.append(text)
    _restore_wrapped_fields(result)
    order_keys = {m[1] for s in result if (m := re.match(
        r"^(?:GROUP|ORDER)\s+BY\s+(" + _ID + r")\b", s, re.I | re.ASCII))}
    for i, text in enumerate(result):
        if (m := _ALIAS.fullmatch(text)) and m[2] in order_keys and "_" in m[2]:
            result[i] = m[1] + " " + m[2]
    return result
