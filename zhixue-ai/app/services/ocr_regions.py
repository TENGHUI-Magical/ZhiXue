"""按原图定位 SQL 的局部复读区域。无可靠分割时保留原读，不以拼写习惯猜字。"""
from __future__ import annotations

import re
from collections.abc import Sequence

from app.services.ocr_pixels import bounds, crop_bounds, ink_mask, runs as column_runs
from app.services.ocr_stems import local_stems


def replacement_number(gray, box, digits, read):
    """划改数字和新值必须分离。旧值中部有长横贯穿多笔，右侧须经两次独立裁剪复核。"""
    import numpy as np

    x, y, r, b = map(round, bounds([box]))
    h = b-y
    if not (28 <= h <= 180 and 4*h < r-x < 22*h and 0 <= x < r <= gray.shape[1] and 0 <= y < b <= gray.shape[0]):
        return None
    ink = ink_mask(gray[y:b, x:r], 2, 70)
    if ink is None:
        return None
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


MIXED_HEADER = re.compile(
    r"(?i:INSERT\s+INTO)\s+([A-Za-z_]\w{3,62})\s+(?i:VALUES)", re.ASCII
)


def header_case(text: str, box, gray, read) -> str:
    """只读完整插入语句头的第三个词，三个视图都支持才改一处大小写。"""
    import numpy as np

    match = MIXED_HEADER.fullmatch(text)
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
    ink = ink_mask(patch, 4, 70)
    if ink is None:
        return text
    cols = np.flatnonzero(ink.sum(axis=0) >= max(2, .07*h))
    spans = [r for r in column_runs(cols, .2*h) if len(r) > .15*h]
    if len(spans) != 4 or len(spans[2]) < .6*h:
        return text
    pad = round(h*.1)
    x0 = left + max(0, int(spans[2][0])-pad)
    x1 = left + min(w, int(spans[2][-1])+1+pad)
    crop = [[x0, top], [x1, top], [x1, top+h], [x0, top+h]]
    if not _confirmed(read, crop, expected, .93, ("original", "upright_scale", "upright_wider")):
        return text
    return text[:match.start(1)] + expected + text[match.end(1):]


# 只处理独占一行的无引号表名。限定字母前缀和末尾至少两位数字，保留其余名称。
TABLE = re.compile(r"((?i:FROM|JOIN|INTO)\s+)([A-Za-z]{2,26}?)([1I]\d{2,6})(;?)", re.ASCII)


def _table_patch(gray, box, count: int):
    if gray is None or gray.ndim != 2:
        return None
    region = crop_bounds(gray, box, min_height=13, min_width=count*4)
    if not region:
        return None
    left, top, right, bottom = region
    return gray[top:bottom, left:right], int(left), int(top)


def _flat_stems(patch, left, top, count: int, first: int) -> tuple[int, list[list[int]] | None]:
    """核对窄竖笔的平顶和平底。数字 1 的斜挑、粘连字、笔画残缺都不能当作小写 l。"""
    import numpy as np

    bottom = top + patch.shape[0]
    ink = ink_mask(patch, 7, 70)
    if ink is None:
        return 0, None
    runs = column_runs(np.flatnonzero(ink.any(axis=0)))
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
    previous, stem, d1, d2 = (np.flatnonzero(ink[:, run].any(axis=1)) for run in runs[first-1:first+3])
    gaps = np.flatnonzero(np.diff(previous) > 1)
    if (len(gaps) != 1 or gaps[0] >= .35 * len(previous)
            or np.ptp(stem) <= max(np.ptp(d1), np.ptp(d2))
            or abs(np.ptp(stem) - np.ptp(previous)) > 2):
        return found, None
    x0 = int(left + (runs[first-2][-1] + runs[first-1][0]) // 2)
    x1 = int(left + (runs[first][-1] + runs[first+1][0] + 1) // 2)
    return found, [[x0, int(top)], [x1, int(top)], [x1, int(bottom)], [x0, int(bottom)]]


def _confirmed(read, region, expected, floor, variants=("original", "scale_tall")):
    for variant in variants:
        raw, score = read(variant, region)
        if raw.strip() != expected or not floor <= score <= 1:
            return False
    return True


def table_read(text: str, table: re.Match, box, gray, read) -> str:
    """字形与多次复读交叉验证。允许相邻两根同形竖笔被复读成 l1，不据词典补词。"""
    head, letters, digits, end = table.groups()
    start = len(head.split()[0]) + len(letters)
    count = start + len(digits) + len(end)
    region = _table_patch(gray, box, count)
    if region is None:
        return text
    patch, left, top = region
    local = local_stems(patch, left, top, letters, digits + end)
    # 局部证据充分时只在需要核对 il 连笔的情况下再切整行。
    check_pair = letters.endswith("i") and not digits.startswith("11")
    pair = None
    if local:
        size, prefix_box, twins = local
    else:
        if digits.startswith("I"):  # 大写 I 只能由含负例的字形分类器判断。
            return text
        stems, pair = _flat_stems(patch, left, top, count, start)
        if not stems:
            return text
        size = 2 if stems == 2 and len(digits) >= 4 and digits.startswith("11") else 1
        prefix_box, twins = None, False
    target = letters + "l"*size + digits[size:]
    support = {target}
    if size == 2:
        support.add(letters + "l" + digits[1:])
    supported_lines = {head.strip() + " " + name + end for name in support}
    original = " ".join(text.split())
    votes = 0
    for variant in ("narrow", "scale_tall", "upright_scale", "trim_narrow", "contrast"):
        extra = variant == "contrast"
        if extra and not (local and votes == 1 and size == 2):
            break
        raw, confidence = read(variant)
        if not (.90 if extra else .88) <= confidence <= 1:
            continue
        value = " ".join(raw.split())
        if value in supported_lines:
            votes += 1
        elif value != original:
            return text
    if votes >= 2:
        return head + target + end
    if prefix_box is not None and (votes or twins):
        # 去掉数字后缀再次解码，避免语言模型把连续竖笔一律并入编号。
        return head + target + end if _confirmed(read, prefix_box, letters + "l"*size, .95) else text
    if local and check_pair:
        _, pair = _flat_stems(patch, left, top, count, start)
    if check_pair and pair is not None and _confirmed(read, pair, "il", .94):
        return head + target + end
    return text


def isolated_comparison(items: Sequence, i: int, sign: str, gray) -> list | None:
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
    ink = ink_mask(gray[y[1]:b[1], x[1]:r[1]], 3, 70)
    if ink is None:
        return None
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
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


# 仅允许投影列与单表名之间的疑似残缺关键字，不在引号、表达式、别名或条件里替换。
DAMAGED_FROM = re.compile(
    r"SELECT\s+[a-z_]\w{0,63}(?:\s*,\s*[a-z_]\w{0,63}){0,15}"
    r"\s+(FR[O0](?:LU|IN|RN|N|U)|FR0M)\s+[a-z_]\w{0,63};?", re.ASCII | re.I
)


def projection_crop(box, gray, match: re.Match) -> list | None:
    """按墨迹列空隙定位倒数第二词。位置和词宽还要与首读行相符。"""
    import numpy as np

    if gray.ndim != 2:
        return None
    region = crop_bounds(gray, box, min_height=13, min_width=1, max_width=2000)
    if region is None:
        return None
    x, y, right, bottom = region
    h, w = bottom - y, right - x
    if w < 4*h:
        return None
    ink = ink_mask(gray[y:bottom, x:right], 5, 55)
    if ink is None:
        return None
    columns = np.flatnonzero(ink.sum(axis=0) >= max(2, .09*h))
    runs = column_runs(columns, .22*h)
    if len(runs) < 4:
        return None
    word = runs[-2]
    start, end = match.span(1)
    text = match.string
    if (not .65*h <= word[-1] - word[0] <= 3.6*h
            or abs((word[0] + word[-1]) / w - (start + end) / len(text)) > .20):
        return None
    left, right = int(x + word[0] - .1*h), int(x + word[-1] + .1*h + 1)
    return [[left, y], [right, y], [right, bottom], [left, bottom]]
