"""按局部灰度和同页参照字形复核 SQL 标识符。"""
import re


def features(mask):
    """输入为前景越深数值越大的单字灰度块。训练和推理共用归一化。"""
    import cv2 as cv
    import numpy as np

    peak = float(mask.max())
    if peak <= 0:
        return None
    yy, xx = np.nonzero(mask >= peak * .5)
    patch = mask[yy.min():yy.max()+1, xx.min():xx.max()+1]
    h, w = patch.shape
    if h < 12 or not .28*h <= w <= .84*h:
        return None
    pixels = cv.resize(patch.astype(np.float32) / peak, (6, 8), interpolation=cv.INTER_AREA)
    # 顶部左侧的斜挑和两边横画。低分辨率下只看缩放网格会丢掉一像素的高度差。
    top = patch[:max(3, h//3)] / peak
    left = top[:, :max(1, round(w*.32))]
    right = top[:, -max(1, round(w*.25)):]
    profile = []
    for side in (left, right):
        rows = np.flatnonzero(side.max(axis=1) >= .5)
        profile.extend([float(side.max()), min(1., 6*rows[0]/h) if len(rows) else 1.])
    return np.append(pixels.ravel(), [*profile, 1.])


def suffix_class(mask):
    """后缀判别器只为已有的双字校核提供反证，不单独更改原文。"""
    import cv2 as cv
    import numpy as np
    from app.services._ocr_suffix_weights import HIDDEN, OUTPUT

    if mask is None or not mask.size or not (peak := float(mask.max())) > 0:
        return None
    y, x = np.nonzero(mask >= .5 * peak)
    patch = mask[y.min():y.max()+1, x.min():x.max()+1]
    h, w = patch.shape
    if h < 12 or w > h:
        return None
    grid = cv.resize((patch / peak).astype(np.float32), (6, 8), interpolation=cv.INTER_AREA)
    vector = np.append(grid.ravel(), [w/h, 1.])
    logits = np.append(np.tanh(vector @ np.asarray(HIDDEN)), 1.) @ np.asarray(OUTPUT)
    scores = np.exp(logits - logits.max())
    prob = scores / scores.sum()
    return "1" if prob[1] >= .96 else "l" if prob[0] >= .96 else None


def _letter_score(x) -> float:
    import numpy as np
    from app.services._ocr_stem_weights import WEIGHTS

    if x is None:
        return 0.
    scores = np.asarray(WEIGHTS) @ x
    probabilities = np.exp(scores - scores.max())
    return float(probabilities[0] / probabilities.sum())


def local_stems(patch, left, top, prefix: str, suffix: str):
    """从表名右边界反推字位，分隔不清时放弃。返回竖笔数、复读区域和双字佐证。"""
    import numpy as np

    dark, paper = np.percentile(patch, [7, 85])
    if paper - dark < 70:
        return None
    count = len(prefix) + len(suffix)
    h, w = patch.shape
    # 模糊时字间浅色像素会把两字连成一个。只在表名内要求一字一段。
    for ratio in (.48, .36, .27):
        cols = np.flatnonzero((patch < dark + ratio*(paper-dark)).any(axis=0))
        if len(cols) < count:
            continue
        runs = np.split(cols, np.flatnonzero(np.diff(cols) > 1) + 1)
        if len(runs) <= count or runs[-count][0] - runs[-count-1][-1] < .30*h:
            continue
        name = runs[-count:]
        if not .18*w < name[0][0] < .78*w:
            continue
        break
    else:
        return None

    def vector(index: int):
        return features((paper - patch[:, name[index]]).clip(0))

    pos = len(prefix)
    current = vector(pos)
    first = _letter_score(current)
    if current is None or first < .80:
        return None
    size = 1
    if suffix.startswith("11") and len(suffix.rstrip(";")) >= 4 and _letter_score(vector(pos+1)) >= .80:
        size = 2
    # 相邻两根同形竖笔均被模型判为小写 l 时，可进一步单独核对前缀。
    previous = vector(pos-1) if prefix.endswith("l") and size == 1 else None
    twins = (previous is not None and _letter_score(previous) >= .80
             and float(np.mean(np.abs(previous[:48] - current[:48]))) <= .06)
    # 部分等宽字体的小写 l 只有顶横和右侧长竖，底部没有横脚。
    grid = current[:48].reshape(8, 6)
    hook = (size == 1 and first >= .85 and grid[0, :2].mean() > .48
            and grid[2:, :3].max() < .2 and grid[2:, -1].mean() > .65)
    x0 = int(left + max(0, name[0][0] - round(h*.12)))
    x1 = int(left + (name[pos+size-1][-1] + name[pos+size][0] + 1)//2)
    box = [[x0, int(top)], [x1, int(top)], [x1, int(top+h)], [x0, int(top+h)]]
    return size, box, bool(twins or hook)


def _aligned_ink(gray, item):
    """只在字符与列墨迹能一一对应时取样。保留低于正文的下划线。"""
    import numpy as np

    box, text, confidence = item
    if not .90 <= confidence <= 1 or len(text) > 160:
        return None
    corners = np.asarray(box, dtype=float)
    if corners.shape != (4, 2) or not np.isfinite(corners).all():
        return None
    x, y = np.floor(corners.min(axis=0)).astype(int)
    r, b = np.ceil(corners.max(axis=0)).astype(int)
    if x < 0 or y < 0 or b > gray.shape[0] or r > gray.shape[1] or not (
            16 <= b-y <= 240 and 40 <= r-x <= 1600):
        return None
    patch = gray[y:b, x:r]
    dark, paper = np.percentile(patch, [7, 85])
    if paper-dark < 70:
        return None
    count = len("".join(text.split()))
    for ratio in (.45, .32, .22):
        cols = np.flatnonzero((patch < dark+ratio*(paper-dark)).any(axis=0))
        if not len(cols):
            continue
        runs = np.split(cols, np.flatnonzero(np.diff(cols) > 1) + 1)
        if len(runs) == count:
            return [(paper-patch[:, run]).clip(0) for run in runs]
    return None


def _round_vector(mask):
    import cv2 as cv
    import numpy as np

    ink = mask / mask.max()
    y, x = np.nonzero(ink >= .5)
    glyph = ink[y.min():y.max()+1, x.min():x.max()+1]
    h, w = glyph.shape
    if not (13 <= h and .42*h <= w <= 1.1*h):
        return None
    return cv.resize(glyph, (10, 14), interpolation=cv.INTER_AREA)


def _round_refs(items, gray, source):
    """从同一条 SQL 的 FROM 和整数比较取 O 和 0，形状过近时不作参照。"""
    import numpy as np

    if not source:
        return None
    letter = _round_vector(source[2])
    if letter is None:
        return None
    for row in range(2, min(len(items), 5)):
        number = re.fullmatch(r"(?:WHERE|OR|AND)\s+\w+\s*(?:>=|<=|<>|!=|=|<|>)\s*(\d+);?", items[row][1], re.ASCII)
        if not number:
            break
        if "0" not in number[1] or not (digits := _aligned_ink(gray, items[row])):
            continue
        pos = len("".join(number.string[:number.start(1)].split())) + number[1].index("0")
        zero = _round_vector(digits[pos])
        if zero is not None:
            separation = float(np.abs(letter - zero).mean())
            if separation >= .085:
                # 同一整数中确实有两个 0 时，第二个独立字位可辅助核对单次出现的表名。
                next_zero = number[1].find("0", number[1].index("0") + 1)
                extra = None
                if next_zero >= 0:
                    extra = _round_vector(digits[pos + next_zero - number[1].index("0")])
                return letter, zero, separation, extra
    return None


def _read_round(sample, refs, *, single=False):
    import numpy as np

    if sample is None or refs is None:
        return None
    letter, zero, separation = refs[:3]
    a, b = np.abs(sample-letter).mean(), np.abs(sample-zero).mean()
    # 表名只出现一次，没有第二个字段相互印证，要求更接近参照。
    limit, margin = (.05, .55) if single else (.10, .45)
    if min(a, b) > limit or abs(a-b) < margin*separation:
        return None
    return "O" if a < b else "0"


def _table_letter(sample, refs, second):
    """两个数字参照都明显远于字母才恢复 O。只处理首读为 0 的位置。"""
    import numpy as np

    if sample is None or second is None or refs is None:
        return None
    letter, zero, separation = refs[:3]
    d_letter = float(np.abs(sample - letter).mean())
    d_zero = min(float(np.abs(sample - x).mean()) for x in (zero, second))
    if (d_letter <= .075 and d_zero >= .12 and d_zero >= 2 * d_letter
            and d_zero - d_letter >= .60 * separation
            and float(np.abs(second - zero).mean()) <= .08):
        return "O"
    return None


def _round_suffix(items, gray, columns, test, refs):
    """两次首读可能犯相同的错。逐处对照同页字形，不要求两个字段相同。"""
    name = columns[1]
    if refs is None or not name.endswith(("_0", "_O")):
        return {}
    # 并列字段可以刻意区分 O 和 0，不能用第一列改写筛选对象。
    if any(field.strip().casefold() in {(name[:-1] + c).casefold() for c in "O0"}
           for field in columns.string.split(",")[1:]):
        return {}
    result = {}
    for row, match in ((0, columns), (2, test)):
        ink = _aligned_ink(gray, items[row])
        if not ink:
            return {}
        pos = match.end(1) - 1
        index = len("".join(match.string[:pos].split()))
        value = _read_round(_round_vector(ink[index]), refs, single=True)
        if value is None:
            return {}
        if value != name[-1]:
            result[row] = match.string[:pos] + value + match.string[pos+1:]
    return result


def _repeated_stem(items, gray, columns, test):
    """同一后缀在两行都被读成 1 或 I。要求两个字形独立支持小写 l。"""
    name = columns[1]
    if not name.endswith(("_1", "_I")):
        return {}
    if any(field.strip()[:-1].casefold() == name[:-1].casefold()
           for field in columns.string.split(",")[1:]):
        return {}
    edits = {}
    for row, match in ((0, columns), (2, test)):
        ink = _aligned_ink(gray, items[row])
        pos = match.end(1) - 1
        index = len("".join(match.string[:pos].split()))
        if not ink or _letter_score(features(ink[index])) < .80:
            return {}
        edits[row] = match.string[:pos] + "l" + match.string[pos+1:]
    return edits


def _paired_column(items, gray, columns, test, refs):
    import numpy as np

    if len(columns[1]) != len(test[1]) or "_" not in columns[1]:
        return {}
    if columns[1] == test[1]:
        return (_repeated_stem(items, gray, columns, test)
                or _round_suffix(items, gray, columns, test, refs))
    diff = [i for i, (a, b) in enumerate(zip(columns[1], test[1], strict=True)) if a != b]
    if len(diff) != 1:
        return {}
    j = diff[0]
    pair = {columns[1][j], test[1][j]}
    if pair not in ({"O", "0"}, {"l", "1"}):
        return {}
    keep = {0: columns.string, 2: test.string}
    # 两种拼写已并列出现在同一投影中。不能覆盖第一列或改变筛选对象。
    if test[1] in (field.strip() for field in columns.string.split(",")[1:]):
        return keep
    s, w = _aligned_ink(gray, items[0]), _aligned_ink(gray, items[2])
    if s is None or w is None:
        return {}
    if pair == {"O", "0"}:
        a, b = _round_vector(s[6+j]), _round_vector(w[5+j])
        if a is None or b is None:
            return {}
        first, second = _read_round(a, refs), _read_round(b, refs)
        if not first or not second:
            # 两处墨迹近似但缺乏参照，交还整行复读，仍须两个视图都支持。
            return {} if np.abs(a-b).mean() <= .08 else keep
        if first != second:
            return keep
        value = first
    else:
        scores = [_letter_score(features(g)) for g in (s[6+j], w[5+j])]
        if min(scores) < .90:
            return {}
        value = "l"
    for row, match in [(0, columns), (2, test)]:
        pos = match.start(1) + j
        keep[row] = match.string[:pos] + value + match.string[pos+1:]
    return keep


def paired_fields(items, gray):
    """只对齐相邻的投影、来源表和整数条件。保留不同列与真实编号。"""
    if gray is None or len(items) < 3:
        return {}
    columns = re.fullmatch(r"SELECT\s+([A-Za-z_]\w{3,62})(?:\s*,\s*\w+){0,15}", items[0][1], re.ASCII)
    table = re.fullmatch(r"FROM\s+([A-Za-z_]\w{0,62})", items[1][1], re.ASCII)
    test = re.fullmatch(r"WHERE\s+([A-Za-z_]\w{3,62})\s*(?:>=|<=|=|<|>)\s*\d+;?", items[2][1], re.ASCII)
    if not columns or not table or not test:
        return {}
    name = re.fullmatch(r"[A-Za-z]{2,26}([O0])\d{1,5}", table[1], re.ASCII)
    if not name and columns[1] == test[1] and not columns[1].endswith(("_0", "_O", "_1", "_I")):
        return {}
    source = _aligned_ink(gray, items[1])
    refs = _round_refs(items, gray, source)
    result = _paired_column(items, gray, columns, test, refs)
    if name and refs and source:
        index = name.start(1)
        sample = _round_vector(source[4+index])
        value = _read_round(sample, refs, single=True)
        if value is None and name[1] == "0":
            value = _table_letter(sample, refs, refs[3])
        if value and value != name[1]:
            pos = table.start(1) + index
            result[1] = table.string[:pos] + value + table.string[pos+1:]
    return result


def _size(mask):
    import numpy as np

    if mask is None or not mask.size or not mask.max() > 0:
        return None
    y, x = np.nonzero(mask >= .5 * mask.max())
    return np.array([int(x.max()-x.min()+1), int(y.max()-y.min()+1)])


def round_vote(sample, letter, zeros):
    """固定尺寸缩放会抹去宽高差。用同页像素尺寸区分同形但不同宽高的 O 和 0。"""
    import numpy as np

    if not zeros:
        return None
    masks = [sample, letter, *zeros]
    sizes = [size for m in masks if (size := _size(m)) is not None]
    if len(sizes) != len(masks):
        return None
    dims = np.stack(sizes)
    if dims[:, 1].min() < 16 or dims[:, 1].max() > 1.4 * dims[:, 1].min():
        return None
    # 数字样本相互矛盾，或字母和数字没有稳定的形态差别时，保留原读。
    if np.ptp(dims[2:], axis=0).max() > 2:
        return None
    separation = np.abs(dims[1] - np.median(dims[2:], axis=0))
    if separation.max() < 3:
        return None
    vectors = [v for m in masks if (v := _round_vector(m)) is not None]
    if len(vectors) != len(masks):
        return None
    # 先比实际宽高，再检查轮廓，防止把相近尺寸的其他字母当成 O。
    distances = np.max(np.abs(dims[1:] - dims[0]), axis=1)
    a, b = distances[0], distances[1:].min()
    if min(a, b) > 1 or abs(a-b) < 2:
        return None
    target = 1 if a < b else 2 + int(np.argmin(distances[1:]))
    if np.abs(vectors[0] - vectors[target]).mean() > .105:
        return None
    return "O" if a < b else "0"


def _restore_separator(gray, row, selected=None):
    """检测框可能裁掉基线下的横画。仅核对已在投影列中出现过的字段。"""
    import numpy as np

    box, text, score = row
    m = re.fullmatch(r"(?:WHERE|AND|OR)\s+([a-zA-Z]\w{0,58}) +([01Ol])\s*(?:[<>]=?|<>|!=|=)\s*\d{1,12}",
                     text, re.ASCII)
    if selected is None:
        m = re.fullmatch(r"SELECT\s+([a-zA-Z]\w{0,58}) +([0O])(?:\s*,\s*[a-zA-Z]\w{0,62})?", text, re.ASCII)
    if not m or not .90 <= score <= 1 or (selected is not None and m[1] + "_" + m[2] not in selected):
        return text
    corners = np.asarray(box, dtype=float)
    if corners.shape != (4, 2) or not np.isfinite(corners).all():
        return text
    left, top = np.floor(corners.min(axis=0)).astype(int)
    right, bottom = np.ceil(corners.max(axis=0)).astype(int)
    h = bottom - top
    if not (16 <= h <= 240 and 40 <= right-left <= 1600 and 0 <= left < right <= gray.shape[1]
            and 0 <= top < bottom <= gray.shape[0]):
        return text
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
    if not len(cols):
        return text
    runs = np.split(cols, np.flatnonzero(np.diff(cols) > 1)+1)
    marks = [r for r in runs if .26*h <= len(r) <= .85*h]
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


def review_identifiers(rows, gray):
    """在整行复读完成后逐字比对。不按列名投票，不改数字常量、运算符及别名。"""
    texts = [row[1] for row in rows]
    if gray is None or not 3 <= len(rows) <= 6:
        return texts
    col = r"[a-zA-Z_]\w{0,62}"
    projection = re.compile(rf"SELECT\s+({col}(?:\s*,\s*{col}){{0,10}})", re.ASCII)
    select = projection.fullmatch(texts[0])
    source = re.fullmatch(rf"FROM\s+({col})", texts[1], re.ASCII)
    if not source:
        return texts
    original = texts.copy()
    if not select:
        texts[0] = _restore_separator(gray, rows[0])
        select = projection.fullmatch(texts[0])
        if not select:
            return original
    selected = {field.strip() for field in select[1].split(",")}
    rows = list(rows)
    rows[0] = (rows[0][0], texts[0], rows[0][2])
    for i in range(2, len(rows)):
        box, _, score = rows[i]
        texts[i] = _restore_separator(gray, rows[i], selected)
        rows[i] = (box, texts[i], score)
    if texts[0] != original[0] and not any(
            texts[i] != original[i] and texts[i].split()[1] == select[1].split(",")[0].strip()
            for i in range(2, len(rows))):
        return original
    fields = []
    anchors = []
    for i, text in enumerate(texts[2:], 2):
        clause = "WHERE" if i == 2 else "(?:AND|OR)"
        condition = re.fullmatch(rf"{clause}\s+({col})\s*(?:[<>]=?|<>|!=|=)\s*(\d{{1,12}})", text, re.ASCII)
        if not condition:
            return original
        fields.append((i, condition.start(1), condition[1]))
        anchors.extend((i, condition.start(2)+j) for j, c in enumerate(condition[2]) if c == "0")
    fields.extend((0, m.start(), m[0]) for m in re.finditer(col, texts[0], re.ASCII) if m.start() >= select.start(1))
    edits = [(i, start+len(name)-1) for i, start, name in fields if name.endswith(("_O", "_0"))]
    name = re.fullmatch(r"[a-zA-Z]{2,26}([0O])\d{1,5}", source[1])
    if name:
        edits.append((1, source.start(1) + name.start(1)))
    first = fields[0][2]
    repeated = [(i, start) for i, start, field in fields if field == first]
    vertical = (first.endswith("_1") and "l" in first[:-2] and len(repeated) == 2
                and repeated[-1][0] == 0 and not any(
                    n != first and n[:-1].lower() == first[:-1].lower() for _, _, n in fields))
    if not (edits and anchors) and not vertical:
        return texts
    ink = [_aligned_ink(gray, item) or [] for item in rows]
    if not ink[1]:
        return texts

    def glyph(i, pos):
        return ink[i][len("".join(texts[i][:pos].split()))]

    if vertical and all(ink[i] for i, _ in repeated):
        # 已读出的小写 l 是页内参照。两处后缀和参照都要匹配，不能把合法数字统一成字母。
        import numpy as np

        masks = [glyph(i, start+offset) for i, start in repeated
                 for offset in (first.index("l"), len(first)-1)]
        vectors = [v for m in masks if (v := features(m)) is not None]
        dims = [size for m in masks if (size := _size(m)) is not None]
        if len(vectors) == len(dims) == len(masks) and all(_letter_score(v) >= .76 for v in vectors):
            sizes = np.stack(dims)
            if (np.ptp(sizes, axis=0).max() <= 1
                    and all(suffix_class(m) != "1" for m in masks[1::2])
                    and all(np.abs(v[:48]-vectors[0][:48]).mean() <= .095 for v in vectors)):
                for i, start in repeated:
                    pos = start + len(first)-1
                    texts[i] = texts[i][:pos] + "l" + texts[i][pos+1:]

    zeros = [glyph(i, pos) for i, pos in anchors if ink[i]][:4]
    for i, pos in edits:
        if ink[i]:
            result = round_vote(glyph(i, pos), ink[1][2], zeros)
            if result:
                texts[i] = texts[i][:pos] + result + texts[i][pos+1:]
    return texts
