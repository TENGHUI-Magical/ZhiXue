"""仅在纸面、光照或行方向有充分证据时校正，坐标与后续复读共用。"""
from __future__ import annotations

import math


def _paper(image, gray):
    """仅校正深色背景上四角完整、占主体的纸张，避免把表格当成整页。"""
    import cv2 as cv
    import numpy as np

    h, w = gray.shape
    if max(gray[0, 0], gray[0, -1], gray[-1, 0], gray[-1, -1]) > 120:
        return image
    _, mask = cv.threshold(gray, 0, 255, cv.THRESH_BINARY | cv.THRESH_OTSU)
    contours, _ = cv.findContours(mask, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)
    if not contours:
        return image
    largest = max(contours, key=cv.contourArea)
    poly = cv.approxPolyDP(largest, .018*cv.arcLength(largest, True), True)
    if len(poly) != 4 or not cv.isContourConvex(poly) or cv.contourArea(poly) < .46*h*w:
        return image
    pts = poly.reshape(4, 2)
    if np.any(pts <= 2) or np.any(pts >= [w-3, h-3]):
        return image
    upper, lower = np.split(pts[pts[:, 1].argsort()], 2)
    a, b = upper[upper[:, 0].argsort()]
    d, c = lower[lower[:, 0].argsort()]
    if min(b[0]-a[0], c[0]-d[0]) < .5*w or min(d[1]-a[1], c[1]-b[1]) < .45*h:
        return image
    width = min(w, round(max(math.dist(a, b), math.dist(d, c))))
    height = min(h, round(max(math.dist(a, d), math.dist(b, c))))
    dst = np.asarray([[0, 0], [width-1, 0], [width-1, height-1], [0, height-1]], dtype=np.float32)
    matrix = cv.getPerspectiveTransform(np.asarray([a, b, c, d], dtype=np.float32), dst)
    return cv.warpPerspective(image, matrix, (width, height), flags=cv.INTER_CUBIC)


def _deskew(image, gray):
    """按相邻字符形成的长行估计角度。至少两行且方向一致时扩边旋转。"""
    import cv2 as cv
    import numpy as np

    h, w = gray.shape
    ink = cv.adaptiveThreshold(gray, 255, cv.ADAPTIVE_THRESH_MEAN_C, cv.THRESH_BINARY_INV, 31, 19)
    joined = cv.dilate(ink, np.ones((3, max(12, w//30)), np.uint8))
    contours, _ = cv.findContours(joined, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)
    angles = []
    for contour in contours:
        if cv.boundingRect(contour)[2] < .22*w:
            continue
        _, (a, b), angle = cv.minAreaRect(contour)
        if min(a, b) >= 8 and max(a, b) > 4*min(a, b):
            angles.append(angle if a >= b else angle-90)
    if len(angles) < 2:
        return image
    angle = float(np.median(angles))
    if not 2.0 <= abs(angle) <= 13 or np.ptp(angles) > 2.5:
        return image
    mat = cv.getRotationMatrix2D((w/2, h/2), angle, 1)
    dw, dh = np.ceil(np.abs(mat[:, :2]) @ [w, h]).astype(int)
    scale = min(1., 1600/max(dw, dh))
    mat[:, 2] += [(dw-w)/2, (dh-h)/2]
    return cv.warpAffine(image, mat*scale, (round(dw*scale), round(dh*scale)),
                         flags=cv.INTER_CUBIC, borderValue=(255, 255, 255))


def orient_lines(image, items, engine):
    """横拍的中文题逐行可能全对，但竖向长框仍在相机坐标里，须先还原行序。"""
    import numpy as np

    if len(items) < 2:
        return image, items
    vertical = []
    for box, text, score in items:
        if score < .5 or len(text.strip()) < 3:
            continue
        xs, ys = zip(*box)
        width, height = max(xs) - min(xs), max(ys) - min(ys)
        if width >= 2 * height:
            return image, items
        if (height >= 3 * width > 0 and score >= .80
                and sum("\u4e00" <= ch <= "\u9fff" for ch in text) >= 4):
            vertical.append((height, box))
    if len(vertical) < 2:
        return image, items

    # RapidOCR 先将竖框逆时针转为横行，再由方向分类器判定是否倒置。
    # 复用原检测框和识别结果，最多只复核三行的方向，不再执行整页推理。
    vertical.sort(key=lambda row: row[0], reverse=True)
    boxes = [np.asarray(row[1], dtype=np.float32) for row in vertical[:3]]
    patches = engine.get_crop_img_list(image, boxes)
    _, votes, _ = engine.text_cls(patches)
    if len(votes) != len(boxes) or not all(.95 <= s <= 1 and label == votes[0][0]
                                           for label, s in votes):
        return image, items
    label = votes[0][0]
    if label not in ("0", "180"):
        return image, items
    turn = 1 if label == "0" else -1
    h, w = image.shape[:2]
    rows = []
    for box, text, score in items:
        rotated = [[y, w-1-x] if turn == 1 else [h-1-y, x] for x, y in box]
        # 后续裁剪、下划线核验和行序算法均以左上角为第一个顶点。
        rows.append([rotated[turn:] + rotated[:turn], text, score])
    return np.ascontiguousarray(np.rot90(image, turn)), rows


def prepare_photo(image):
    import cv2 as cv
    import numpy as np

    if min(image.shape[:2]) < 120:
        return image
    gray = cv.cvtColor(image, cv.COLOR_RGB2GRAY)
    page = _paper(image, gray)
    if page is not image:
        gray = cv.cvtColor(page, cv.COLOR_RGB2GRAY)
    # 低分辨率背景避免将笔画当成阴影。整页低对比度或纯色时不拉伸。
    small = cv.resize(gray, (48, 32), interpolation=cv.INTER_AREA)
    light = cv.dilate(small, np.ones((5, 5), np.uint8))
    low, high = np.percentile(light, (5, 95))
    # 中等阴影仍保留原始笔迹，避免冲淡手写的细下划线、零和点号。
    if 62 <= low <= 122 and high - low >= 64 and high >= 175:
        background = cv.resize(cv.GaussianBlur(light, (5, 5), 0), gray.shape[::-1])
        gray = cv.divide(gray, np.maximum(background, 55), scale=240)
        page = cv.cvtColor(gray, cv.COLOR_GRAY2RGB)
    # 限制在有笔迹、对比度足够且边缘偏软的页面，避免放大白纸噪声。
    if np.mean(gray < 125) > .005 and 2 < cv.Laplacian(gray, cv.CV_32F).var() < 48:
        gray = cv.addWeighted(gray, 1.75, cv.GaussianBlur(gray, (0, 0), 1.6), -.75, 0)
        page = cv.cvtColor(gray, cv.COLOR_GRAY2RGB)
    # 旧纸和深色格线容易把划线、纸张纹理当成文字方向。
    return _deskew(page, gray) if high >= 228 else page
