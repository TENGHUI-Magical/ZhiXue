"""按检测框重排同一行的片段，并保守处理手写划改和 SQL 断词。"""
from __future__ import annotations

import re
from statistics import median

from app.services.ocr_pixels import bounds, ink_mask, runs
from app.services.ocr_sql import restore_fields, restore_sql as restore_sql


def reading_order(items: list) -> list:
    """先用行高及页内倾斜量分行，再从左到右读。重叠的上下行不拼接。"""
    if len(items) < 2:
        return items
    slopes = []
    for box, *_ in items:
        (x, y), (x2, y2) = box[:2]
        if x2 > x and abs(y2 - y) < (x2 - x) * .2:
            slopes.append((y2 - y) / (x2 - x))
    skew = median(slopes) if slopes else 0
    boxes = []
    for i, item in enumerate(items):
        left, top, right, bottom = bounds(item)
        center = (top + bottom - skew * (left + right)) / 2
        boxes.append((center, left, right, bottom - top, i))

    def separate(a, b):
        # 短比较符的检测框会伸进相邻单词，允许少量重叠，仍禁止一个框覆盖另一个框。
        _, left, right, _, i = a
        _, x, end, _, j = b
        operator = any(re.fullmatch(r"(?:[=<>]|>=|<=|<>|!=)", items[k][1].strip()) for k in (i, j))
        first, last = (i, j) if left < x else (j, i)
        value = items[first][1].rstrip().endswith(("=", ">", "<")) and items[last][1].strip().isdigit()
        limit = .50 if value else (.38 if operator else .25)
        return min(right, end) - max(left, x) < limit * min(right-left, end-x)

    lines = []
    for box in sorted(boxes):
        cy, _, _, h, _ = box
        if lines:
            line = lines[-1]
            prev_y, _, _, prev_h, _ = line[0]
            if abs(cy - prev_y) <= .42 * min(h, prev_h) and all(separate(box, other) for other in line):
                line.append(box)
                continue
        lines.append([box])
    return [items[b[4]] for line in lines for b in sorted(line, key=lambda b: b[1])]


def _blank_gap(left, right, gray) -> bool:
    """只连接中文片段间有独立、细长下划线的空隙，排除纸张横格和划改。"""
    import numpy as np

    _, y, x, b = map(round, bounds(left))
    r, top, _, bottom = map(round, bounds(right))
    h = b - y
    if (h < 18 or not 1.2*h <= r - x <= 6*h or abs(top - y) > .3*h or abs(bottom - b) > .3*h
            or min(x, y) < 0 or b > gray.shape[0] or r > gray.shape[1]):
        return False
    gap = gray[y:b, x:r]
    threshold = np.percentile(gap, 85) - 68
    ink = gap < threshold
    # 检查下半行的墨迹是否连续，且中段没有密集文字。
    base = round(.58*h)
    stroke = ink[base:]
    if (stroke.any(axis=0).mean() < .82 or ink[round(.18*h):base].mean() > .025
            or np.percentile(stroke.sum(axis=0), 90) > .13*h):
        return False
    ys = stroke.argmax(axis=0)
    columns = np.flatnonzero(stroke.any(axis=0))
    # 按两端的中位高度估计斜率，排除散点和明显延伸进两侧文字的整行格线。
    width = r - x
    a, z = np.array_split(columns, 2)
    slope = (np.median(ys[z]) - np.median(ys[a])) / (np.median(z) - np.median(a))
    offset = np.median(ys[columns] - slope*columns)
    if abs(slope) > .16 or np.mean(np.abs(ys[columns] - slope*columns - offset) <= .06*h) < .9:
        return False
    for start in (-h, width):
        xs = np.arange(start, start + h)
        rows = np.rint(y + base + offset + xs*slope).astype(int)
        if (x + start >= 0 and x + start + h <= gray.shape[1] and rows.min() >= 0
                and rows.max() < gray.shape[0] and (gray[rows, x + xs] < threshold).mean() > .85):
            return False
    return True


def _inline_blank(item, gray):
    """只在填空题提示词和行底细线同时存在时还原，保留正文破折号。"""
    box, text, score = item
    mark = re.search(r"(?:填入|使用|应为|称为|写作|记为)(—{2,4})(?=[一-鿿。；，])", text)
    if not mark or text.count("——") != 1 or gray is None:
        return item
    import numpy as np

    x, y, r, b = map(round, bounds(item))
    h, w = b-y, r-x
    if min(x, y) < 0 or b > gray.shape[0] or r > gray.shape[1] or h < 18 or w < 3*h:
        return item
    patch = gray[y:b, x:r]
    mask = ink_mask(patch, 5, 60)
    if mask is None:
        return item
    # 取空白线中间的连续笔迹，排除两边文字与穿过整行的横格。
    center = round(w*(mark.start(1) + 1)/len(text))
    columns = np.flatnonzero(mask.any(axis=0) & (mask.sum(axis=0) <= .20*h))
    if not len(columns):
        return item
    for run in runs(columns, 2):
        if len(run) < .52*h or not run[0]-.20*h <= center <= run[-1]+.20*h:
            continue
        rows = np.nonzero(mask[:, run])[0]
        if np.quantile(rows, .10) < .60*h or np.ptp(rows) > .22*h:
            continue
        if len(run) > .75*w:
            continue
        return (box, text[:mark.start(1)] + "______" + text[mark.end(1):], score)
    return item


def restore_blanks(items: list, gray) -> list:
    """填空线按转写规范统一为六个下划线，合并时保留较低行分。"""
    result = []
    for raw in items:
        item = _inline_blank(raw, gray)
        if result and re.search(r"[一-鿿]$", result[-1][1]) and re.match(r"[一-鿿]", item[1]):
            left = result[-1]
            if _blank_gap(left, item, gray):
                box = [left[0][0], item[0][1], item[0][2], left[0][3]]
                result[-1] = [box, left[1] + "______" + item[1], min(left[2], item[2])]
                continue
        result.append(item)
    return result


def _crossed(patch, *, diagonal: bool = False) -> bool:
    """检查字身中部是否有近乎连续的长划线。页边、下划线和局部涂黑不算。"""
    import numpy as np

    h, w = patch.shape
    if h < 12 or w < (1.15 if diagonal else 2) * h:
        return False
    ink = ink_mask(patch, 5, 40, 90)
    if ink is None:
        return False
    # 限制采样数，对不同大小及轻微倾斜的答案使用相同的相对容差。
    xs = np.linspace(.05, .95, 96)
    columns = (xs * (w - 1)).astype(int)
    radius = max(1, round(h * .05))
    offsets = np.arange(-radius, radius + 1)[:, None]
    slopes = (np.concatenate((np.linspace(-.8, -.4, 9), np.linspace(.4, .8, 9))) if diagonal
              else np.linspace(-.44, .44, 17))
    # 每次只批量计算一种斜率的采样线。先排除越界斜线，再沿垂直方向放宽容差。
    centers = np.linspace(.34, .66, 13)[:, None]
    for rise in slopes:
        ys = ((centers + rise * (xs - .5)) * (h - 1)).astype(int)
        if diagonal:
            ys = ys[(ys.min(axis=1) >= radius) & (ys.max(axis=1) + radius < h)]
        covered = ink[ys[:, None, :] + offsets, columns].any(axis=1)
        if (covered.mean(axis=1) >= .96).any():
            return True
    return False


_ANSWER = re.compile(r"^答\s*[:：]?\s*")
_CHOICE = re.compile(r"[A-H][.．、，,]?")


def overwritten_box(box, gray, position: float, length: int):
    """定位短编号上方的新笔迹。只有独立墨迹和下方划线同时存在才复读。"""
    import numpy as np

    x, y, r, b = map(round, bounds([box]))
    h, w = b - y, r - x
    if h < 30 or w < 5*h or min(x, y) < 0 or r > gray.shape[1] or b > gray.shape[0]:
        return None
    patch = gray[y:b, x:r]
    low, high = np.percentile(patch, [5, 90])
    if high - low < 60:
        low = np.percentile(patch, 1)
        if high - low < 60:
            return None
    upper = patch[:round(.29*h)] < (low+high)/2
    xs = np.flatnonzero(upper.sum(axis=0) >= max(3, round(.04*h)))
    if xs.size == 0:
        return None
    matches = []
    for run in runs(xs, max(4, round(.09*h))):
        left, right = int(run[0]), int(run[-1])+1
        if abs((left+right)/2 - position*w) > .65*h or not .22*h*length <= right-left <= .48*h*length:
            continue
        below = patch[round(.36*h):round(.85*h), left:right+round(.17*h)]
        if _crossed(below):
            pad = round(.13*h)
            l, t = max(0, x+left-pad), max(0, y-pad)
            end, bottom = min(r, x+right+pad), y+round(.40*h)
            matches.append([[l, t], [end, t], [end, bottom], [l, bottom]])
    return matches[0] if len(matches) == 1 else None


def _above_answer(old, new, gray, alert: float):
    """短改写紧贴在分号前的首个答案上方，且旧字上存在一条斜划线。"""
    label = _ANSWER.match(old[1])
    if not label or min(old[2], new[2]) < alert:
        return None
    word = new[1].strip()
    pair = re.fullmatch(r"([\u4e00-\u9fff]{2,5})([;；].+)", old[1][label.end():])
    if not pair or len(pair[1]) != len(word) or not re.fullmatch(r"[\u4e00-\u9fff]+", word):
        return None
    x, y, r, b = map(round, bounds(old))
    l, top, right, bottom = map(round, bounds(new))
    h = b - y
    if not (h > 0 and .45*h <= y-top <= 1.35*h and abs(bottom-y) < .3*h
            and .13 <= (l-x)/max(1, r-x) <= .36 and right < x+.63*(r-x)):
        return None
    if not _crossed(gray[max(0, y):b, max(0, l):right], diagonal=True):
        return None
    return [old[0], label[0] + word + pair[2], min(old[2], new[2])]


def _struck_tail(text: str, replacement: str, patch) -> str:
    """保留分号之前的回答。后半段需有长划线并在下一行开头重写。"""
    parts = re.fullmatch(r"(答.+?[;；])([\u4e00-\u9fff]{3,10})[。.]?", text)
    if not parts or len(replacement) < len(parts[2]):
        return text
    old = parts[2]
    if old[:2] != replacement[:2] or sum(a != b for a, b in zip(old, replacement)) > 1:
        return text
    # 汉字约占两个半角字符，避开分号外沿，检查字身对应的局部。
    head_width = sum(2 if ord(ch) > 127 else 1 for ch in parts[1])
    start = round(patch.shape[1] * head_width / (head_width + 2*len(old)))
    return parts[1] if _crossed(patch[:, start:]) else text


def _revised_keyword(row, gray, alert: float):
    """相邻的两个独立子句名，只有前者被明显划穿、后者未划时才保留改写。"""
    match = re.fullmatch(r"(WHERE?|HAVING|SELECT|UPDATE|DELETE)\s*(WHERE|HAVING|SELECT|UPDATE|DELETE)([.。]?)",
                         str(row[1]).strip(), re.I | re.ASCII)
    if not match or row[2] < alert or match[1].lower() == match[2].lower():
        return row
    x, y, r, b = map(round, bounds(row))
    if x < 0 or y < 0 or b > gray.shape[0] or r > gray.shape[1] or r-x < 3.5*(b-y):
        return row
    cut = x + round((r-x) * (len(match[1]) + .5) / (len(match[1]) + len(match[2]) + 1))
    # 检测框含行首空白和词间距。格线可能横穿两个词，只有旧词独有的划线才算改写。
    pad = round((cut - x) * .09)
    old = gray[y:b, x + pad:cut - pad]
    new = gray[y:b, cut:r]
    if _crossed(new, diagonal=True):
        return row
    full = gray[y:b, x:cut]
    # 连写时词间空白和涂黑残迹会使估计分界偏右，缩短旧词取样，保留后一词。
    inner = gray[y:b, x:cut-pad]
    if (_crossed(old, diagonal=True) or _crossed(full, diagonal=True) or _crossed(inner, diagonal=True)
            or ((_crossed(full) or _crossed(inner)) and not _crossed(new))):
        return [row[0], match[2] + match[3], row[2]]
    return row


_GROUP_EDIT = re.compile(
    r"((?:FROM\s+\w+\s+)?(?:ORDER|GROUP)\s+BY\s+)([a-z]{4,20})\s+([a-z]{4,20}_\w{1,32}[.;]?)",
    re.I | re.ASCII,
)
_TUPLE_EDIT = re.compile(
    r"(INSERT\s+INTO\s+\w+\s+VALUES)\s*\(?\s*'([a-z0-9]{2,12})'\s*[,，]\s*'?([a-z0-9]{2,12})'?\s*[,，]",
    re.I | re.ASCII,
)
_NEW_TUPLE = re.compile(r"\(\s*'([a-z0-9]+)'\s*[,，]\s*'([a-z0-9]+)'\s*[,，]", re.I | re.ASCII)


def _revised_sql(row, following, gray, alert: float):
    """只处理局部旧字段和未写完又另起一行的值列表，不删完整的 SQL 行。"""
    text = row[1]
    group = _GROUP_EDIT.fullmatch(text)
    values = _TUPLE_EDIT.fullmatch(text)
    if row[2] < alert or not (group or values):
        return row
    x, y, r, b = map(round, bounds(row))
    w, h = r-x, b-y
    if h < 20 or w < 5*h or min(x, y) < 0 or r > gray.shape[1] or b > gray.shape[0]:
        return row
    patch = gray[y:b, x:r]
    if values and following and following[2] >= alert:
        next_x, next_y, _, _ = bounds(following)
        new = _NEW_TUPLE.match(following[1])
        if not new or abs(x-next_x) > h or not .6*h <= next_y-y <= 1.55*h:
            return row
        # 两个值必须在易混字符折叠后同时重合。折叠只用于对齐，不改变重写行本身。
        def signature(word):
            return word.upper().translate(str.maketrans("OIL", "011"))
        if (signature(values[2]), signature(values[3])) != (signature(new[1]), signature(new[2])):
            return row
        start = round(w * values.end(1)/len(text))
        if _crossed(patch[:, start:]) and not _crossed(patch[:, :start]):
            return [row[0], values[1], row[2]]
    if group:
        old, new = group[2].lower(), group[3].split("_")[0].lower()
        if len(old) != len(new) or sum(a != b for a, b in zip(old, new)) > 1:
            return row
        import cv2 as cv
        import numpy as np

        mask = ink_mask(patch, 1, 55, 90)
        if mask is None:
            return row
        parts = cv.connectedComponentsWithStats(mask.astype(np.uint8))[2]
        target = (group.start(2)+group.end(2))*w/(2*len(text))
        span = w*len(old)/len(text)
        # 划线将旧字母连为一个区域，不能延伸进改写字段或相邻词。
        for left, top, width, height, _ in parts[1:]:
            if (abs(left+width/2-target) > .35*span or not .65*span <= width <= 1.35*span
                    or not .34*h <= height <= .94*h or width < 2*height):
                continue
            inset = round(.06*width)
            old_ink = patch[top:top+height, left+inset:left+width-inset]
            if _crossed(old_ink) and not _crossed(patch[:, left+width:]):
                return [row[0], group[1] + group[3], row[2]]
    return row


def _equals_ink(gray, left, right, top, bottom, h):
    """在相邻列和值的空隙里检验等号。多出尖角、第三笔或贯穿横线都不补。"""
    import cv2 as cv
    import numpy as np

    patch = gray[max(0, top):bottom, max(0, left):right]
    if patch.size == 0 or min(patch.shape) < 5 or h < 12:
        return False
    mask = ink_mask(patch, .5, 38)  # 两条细横笔可能只占间隙面积的 1%
    if mask is None:
        return False
    parts = [p for p in cv.connectedComponentsWithStats(mask.astype(np.uint8))[2][1:] if p[4] >= max(3, .12*h)]
    if len(parts) != 2:
        return False
    (x, y, w, t, _), (u, v, z, s, _) = sorted(parts, key=lambda p: p[1])
    return (.23*h <= min(w,z) and max(w,z) <= .87*h and min(w,z) >= .7*max(w,z)
            and w >= 3*t and z >= 3*s and .075*h <= v-y <= .40*h
            and min(x,u) > 0 and max(x+w,u+z) < patch.shape[1]
            and abs(x + w/2 - u - z/2) <= .16*max(w,z)
            and .18*h < (v+y+s)/2 < .82*h)


def _operator_fragments(items, gray):
    """只在同行的 SQL 条件中检查独立的“二”框或完全缺失的等号。"""
    rows = list(items)
    for i, item in enumerate(items[:-1]):
        if not re.fullmatch(r"(?:WHERE|AND|OR)\s+[A-Za-z_]\w*", item[1], re.ASCII | re.I):
            continue
        separate = items[i+1][1] == "二"
        idx = i+2 if separate else i+1
        if idx >= len(items) or not re.fullmatch(r"[0-9]{1,16}", items[idx][1]):
            continue
        _, top, left, bottom = map(round, bounds(item))
        right, y, _, end = map(round, bounds(items[idx]))
        h = bottom-top
        if (not .28*h < right-left < 2.25*h or abs(y+end-top-bottom) > .58*h
                or not .40*h < end-y < 1.5*h):
            continue
        if separate:
            a,b,c,d = bounds(items[i+1])
            if not (left <= (a+c)/2 <= right and top <= (b+d)/2 <= bottom):
                continue
        if _equals_ink(gray, left, right, top, bottom, h):
            target = items[i+1] if separate else item
            rows[i+int(separate)] = [target[0], "=" if separate else item[1]+" =", target[2]]
    return rows


def visible_answers(items: list, gray, alert: float) -> list:
    """有相邻改写且旧内容被明显划掉才跳过旧答，保留低分行供人工核对。"""
    items = _operator_fragments(items, gray)
    kept = []
    consumed = -1
    for i, row in enumerate(items):
        if i == consumed:
            continue
        row = _revised_keyword(row, gray, alert)
        following = items[i+1] if i+1 < len(items) else None
        row = _revised_sql(row, following, gray, alert)
        row = restore_fields(row, gray, following)
        text = str(row[1]).strip()
        label = _ANSWER.match(text)
        if label and kept and i > 0 and kept[-1] is items[i - 1]:
            merged = _above_answer(row, kept[-1], gray, alert)
            if merged is not None:
                kept[-1] = merged
                continue
        if following is not None and label and float(row[2]) >= alert:
            other = following
            replacement = str(other[1]).strip()
            x, y, r, b = (round(n) for n in bounds(row))
            nx, ny, nr, _ = bounds(other)
            if .45 * (b - y) <= ny - y <= 1.6 * (b - y) and nx < r and nr > x:
                if (_ANSWER.match(replacement) and abs(nx - x) <= b - y
                        and _crossed(gray[max(0, y):b, max(0, x):r])):
                    continue
                if abs(nx - x) <= b - y and other[2] >= alert:
                    prefix = _struck_tail(text, replacement, gray[max(0, y):b, max(0, x):r])
                    if prefix != text:
                        kept.append([row[0], prefix, row[2]])
                        continue
                # 原行保留了“答：”，新选项紧贴在原选项下面。
                if (_CHOICE.match(text[label.end():]) and _CHOICE.match(replacement)
                        and .15 * (r - x) <= nx - x <= .45 * (r - x)
                        and _crossed(gray[max(0, y):b, round(nx):r])):
                    # 把未划掉的标签和新选项排在一行，取较低行分，避免掩盖复核提醒。
                    row = [other[0], label[0].rstrip() + replacement, min(row[2], other[2])]
                    consumed = i + 1
        kept.append(row)
    return kept
