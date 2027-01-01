"""根据同一简单查询的条件列和原图，核验投影列的下划线。"""

import re

from app.services.ocr_pixels import crop_bounds, ink_mask, runs as column_runs

_DASH_COLUMN = re.compile(
    r"SELECT\s+[a-z][a-z0-9]{1,30}_[a-z][a-z0-9]{0,30}\s*[,，]\s*([a-z][a-z0-9]{1,30}-[a-z][a-z0-9]{0,30})",
    re.I | re.ASCII,
)


def _same_baseline(gray, row, text):
    """横线与同一行已读出的下划线等高，且接近两侧字母底边。中部减号保留。"""
    import cv2 as cv
    import numpy as np

    region = crop_bounds(gray, row[0], min_height=20)
    if region is None:
        return False
    x, y, r, b = region
    w, h = r - x, b - y
    if w <= 3*h:
        return False
    mask = ink_mask(gray[y:b, x:r], 1, 60, 90)
    if mask is None:
        return False
    ink = mask.astype(np.uint8)
    shapes = cv.connectedComponentsWithStats(ink)[2]
    marks = sorted(
        (left, top, width, height)
        for left, top, width, height, area in shapes[1:]
        if 0.07 * h < width < 0.55 * h
        and width >= 3 * height
        and area >= 0.5 * width * height
        and 0.54 * h < top < 0.94 * h
    )
    if len(marks) != 2:
        return False
    (_, top, _, height), (left, y2, width, h2) = marks
    if abs(top + height - y2 - h2) > 0.06 * h:
        return False
    for token, (start, _, length, _) in zip("_-", marks, strict=True):
        if abs((start + length / 2) / w - (text.index(token) + 0.5) / len(text)) > 0.055:
            return False
    pad = round(0.18 * h)
    for edge in (ink[:, max(0, left - pad) : left], ink[:, left + width : left + width + pad]):
        body = np.flatnonzero(edge.any(axis=1))
        if not body.size or body[-1] - body[0] < 0.1 * h or abs(body[-1] + 1 - y2 - h2) > 0.04 * h:
            return False
    return True


def review_projection(rows, texts, gray):
    for i, text in enumerate(texts):
        if "-" not in text or i + 2 >= len(rows) or not 0.90 <= rows[i][2] <= 1:
            continue
        column = _DASH_COLUMN.fullmatch(text)
        if (
            not column
            or not 0.80 <= rows[i + 1][2] <= 1
            or not re.fullmatch(r"FROM(?:\s+[A-Za-z]|[A-Z])\w{0,62}", texts[i + 1], re.ASCII)
        ):
            continue
        # 条件可以被拆成两行。只用紧接来源表的第一个数值条件，不能跨题取证。
        end = i + 3 if texts[i + 2] == "WHERE" else i + 2
        if end >= len(texts) or any(not 0.80 <= rows[j][2] <= 1 for j in range(i + 2, end + 1)):
            continue
        condition = re.fullmatch(
            r"WHERE\s+(\w+)\s*(?:[<>]=?|=)\s*\d{1,12};?", " ".join(texts[i + 2 : end + 1]), re.ASCII
        )
        if (
            condition
            and condition[1].lower() == column[1].replace("-", "_").lower()
            and _same_baseline(gray, rows[i], text)
        ):
            texts[i] = text.replace("-", "_")


def restore_separator(gray, row, selected=None):
    """检测框可能裁掉基线下的横画。仅核对已在投影列中出现过的字段。"""
    import numpy as np

    box, text, score = row
    m = re.fullmatch(r"(?:WHERE|AND|OR)\s+([a-zA-Z]\w{0,58}) +([01Ol])\s*(?:[<>]=?|<>|!=|=)\s*\d{1,12}",
                     text, re.ASCII)
    if selected is None:
        m = re.fullmatch(r"SELECT\s+([a-zA-Z]\w{0,58}) +([0O])(?:\s*,\s*[a-zA-Z]\w{0,62})?", text, re.ASCII)
    if not m or not .90 <= score <= 1 or (selected is not None and m[1] + "_" + m[2] not in selected):
        return text
    region = crop_bounds(gray, box)
    if region is None:
        return text
    left, top, right, bottom = region
    h = bottom - top
    patch = gray[top:bottom+h//5, left:right]
    dark, paper = np.percentile(patch[:h], [7, 85])
    if paper - dark < 70:
        return text
    ink = patch < (dark+paper)/2
    # 横画须位于正文下方，两侧紧邻正文笔画，并且只出现一次。
    baseline = np.flatnonzero(ink[:h].sum(axis=1) > .09 * (right-left))
    if not len(baseline):
        return text
    y = baseline[-1] + 1
    # 下方扩展区域可能已经进入下一行，遇到成片正文即停止。
    following = np.flatnonzero(ink[h:].sum(axis=1) > .09 * (right-left))
    if len(following):
        ink = ink[:h + following[0]]
    cols = np.flatnonzero(ink[y:].any(axis=0))
    marks = [r for r in column_runs(cols) if .26*h <= len(r) <= .85*h]
    if len(marks) != 1:
        return text
    r = marks[0]
    x, end = r[0], r[-1]+1
    mark = ink[y:, x:end]
    body = ink[h//4:y]
    # 用字段长度约束横画的位置，排除常量、比较符和下一行的笔画。
    before = len("".join(text[:m.end(1)].split()))
    total = len("".join(text.split())) + 1
    span = np.flatnonzero(body.any(axis=0))
    if len(span) < 2:
        return text
    location = ((x + end) / 2 - span[0]) / (span[-1] - span[0])
    if abs(location - (before + .5) / total) > .12:
        return text
    if (mark.sum(axis=1).max() < .8*len(r) or mark.any(axis=1).sum() > .12*h
            or body[:, x+2:end-2].any() or not body[:, max(0, x-h//3):x].any()
            or not body[:, end:end+h//3].any()):
        return text
    return text[:m.end(1)] + "_" + text[m.start(2):]
