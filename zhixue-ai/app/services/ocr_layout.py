"""按检测框重排同一行的片段，并保守处理手写划改和 SQL 断词。"""
from __future__ import annotations

import re
from statistics import median


def _bounds(item):
    xs, ys = zip(*item[0])
    return min(xs), min(ys), max(xs), max(ys)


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
        left, top, right, bottom = _bounds(item)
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

    _, y, x, b = map(round, _bounds(left))
    r, top, _, bottom = map(round, _bounds(right))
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

    x, y, r, b = map(round, _bounds(item))
    h, w = b-y, r-x
    if min(x, y) < 0 or b > gray.shape[0] or r > gray.shape[1] or h < 18 or w < 3*h:
        return item
    patch = gray[y:b, x:r]
    dark, paper = np.percentile(patch, [5, 85])
    if paper-dark < 60:
        return item
    mask = patch < (dark+paper)/2
    # 取空白线中间的连续笔迹，排除两边文字与穿过整行的横格。
    center = round(w*(mark.start(1) + 1)/len(text))
    columns = np.flatnonzero(mask.any(axis=0) & (mask.sum(axis=0) <= .20*h))
    if not len(columns):
        return item
    for run in np.split(columns, np.flatnonzero(np.diff(columns) > 2)+1):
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
    low, high = np.percentile(patch, [5, 90])
    if high - low < 40:
        return False
    ink = patch < (low + high) / 2
    # 限制采样数，对不同大小及轻微倾斜的答案使用相同的相对容差。
    xs = np.linspace(.05, .95, 96)
    columns = (xs * (w - 1)).astype(int)
    radius = max(1, round(h * .05))
    offsets = np.arange(-radius, radius + 1)[:, None]
    slopes = np.linspace(-.44, .44, 17)
    if diagonal:
        slopes = np.concatenate((np.linspace(-.8, -.4, 9), np.linspace(.4, .8, 9)))
    for rise in slopes:
        for mid in np.linspace(.34, .66, 13):
            ys = ((mid + rise * (xs - .5)) * (h - 1)).astype(int)
            if diagonal and (ys.min() < radius or ys.max() + radius >= h):
                continue
            if ink[ys + offsets, columns].any(axis=0).mean() >= .96:
                return True
    return False


_ANSWER = re.compile(r"^答\s*[:：]?\s*")
_CHOICE = re.compile(r"[A-H][.．、，,]?")


def overwritten_box(box, gray, position: float, length: int):
    """定位短编号上方的新笔迹。只有独立墨迹和下方划线同时存在才复读。"""
    import numpy as np

    x, y, r, b = map(round, _bounds([box]))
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
    for run in np.split(xs, np.where(np.diff(xs) > max(4, round(.09*h)))[0]+1):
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
    x, y, r, b = map(round, _bounds(old))
    l, top, right, bottom = map(round, _bounds(new))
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

    x, y, r, b = map(round, _bounds(row))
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

    x, y, r, b = map(round, _bounds(row))
    h, w = b - y, r - x
    if x < 0 or y < 0 or h < 24 or w < 5*h or b > gray.shape[0] or r > gray.shape[1]:
        return row
    patch = gray[y:b, x:r]
    dark, light = np.percentile(patch, (1, 90))
    if light - dark < 55:
        return row
    ink = (patch < (dark + light) / 2).astype(np.uint8)
    _, _, components, _ = cv.connectedComponentsWithStats(ink)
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


def _revised_keyword(row, gray, alert: float):
    """相邻的两个独立子句名，只有前者被明显划穿、后者未划时才保留改写。"""
    match = re.fullmatch(r"(WHERE?|HAVING|SELECT|UPDATE|DELETE)\s*(WHERE|HAVING|SELECT|UPDATE|DELETE)([.。]?)",
                         str(row[1]).strip(), re.I | re.ASCII)
    if not match or row[2] < alert or match[1].lower() == match[2].lower():
        return row
    x, y, r, b = map(round, _bounds(row))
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
    x, y, r, b = map(round, _bounds(row))
    w, h = r-x, b-y
    if h < 20 or w < 5*h or min(x, y) < 0 or r > gray.shape[1] or b > gray.shape[0]:
        return row
    patch = gray[y:b, x:r]
    if values and following and following[2] >= alert:
        next_x, next_y, _, _ = _bounds(following)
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

        dark, light = np.percentile(patch, [1, 90])
        if light-dark < 55:
            return row
        ink = (patch < (dark+light)/2).astype(np.uint8)
        _, _, parts, _ = cv.connectedComponentsWithStats(ink)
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
    dark, paper = np.percentile(patch, [.5, 85])  # 两条细横笔可能只占间隙面积的 1%
    if paper - dark < 38:
        return False
    ink = (patch < (dark + paper) * .5).astype(np.uint8)
    parts = [p for p in cv.connectedComponentsWithStats(ink)[2][1:] if p[4] >= max(3, .12*h)]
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
        _, top, left, bottom = map(round, _bounds(item))
        right, y, _, end = map(round, _bounds(items[idx]))
        h = bottom-top
        if (not .28*h < right-left < 2.25*h or abs(y+end-top-bottom) > .58*h
                or not .40*h < end-y < 1.5*h):
            continue
        if separate:
            a,b,c,d = _bounds(items[i+1])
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
        row = _recover_baseline(_field_separator(row, gray, following), gray)
        text = str(row[1]).strip()
        label = _ANSWER.match(text)
        if label and kept and i > 0 and kept[-1] is items[i - 1]:
            merged = _above_answer(row, kept[-1], gray, alert)
            if merged is not None:
                kept[-1] = merged
                continue
        if i + 1 < len(items) and label and float(row[2]) >= alert:
            other = items[i + 1]
            replacement = str(other[1]).strip()
            x, y, r, b = (round(n) for n in _bounds(row))
            nx, ny, nr, _ = _bounds(other)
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
    tokens = {t for s in lines if not _QUOTED.search(s) for t in _TOKEN.findall(s) if "_" in t}
    folded = {t.lower() for t in tokens}
    fields = {m[1] for s in lines if not _QUOTED.search(s) and
              (m := re.match(r"^WHERE\s+([a-zA-Z_]\w*)\s*[=<>]", s, re.ASCII))}
    grouped = any(re.search(r"\bGROUP\s+BY\b", s, re.ASCII | re.I) for s in lines if not _QUOTED.search(s))
    aliases = {m[2] for s in lines if (m := _ALIAS.fullmatch(s)) and "_" in m[2]}
    # 只有同页存在相同精度和小数位的完整定义时才还原小数类型。
    precisions = {m.groups() for s in lines if not _QUOTED.search(s)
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
