"""检测框与墨迹的公共运算。推理依赖按需导入，空环境仍可加载路由。"""


def bounds(item):
    xs, ys = zip(*item[0])
    return min(xs), min(ys), max(xs), max(ys)


def crop_bounds(gray, box, *, min_height=16, min_width=40, max_width=1600):
    """字形裁剪向外取整以保留边缘笔画。行排序与划改仍使用原坐标。"""
    import numpy as np

    corners = np.asarray(box, dtype=float)
    if corners.shape != (4, 2) or not np.isfinite(corners).all():
        return None
    x, y = np.floor(corners.min(axis=0)).astype(int)
    r, b = np.ceil(corners.max(axis=0)).astype(int)
    if (0 <= x < r <= gray.shape[1] and 0 <= y < b <= gray.shape[0]
            and min_height <= b-y <= 240 and min_width <= r-x <= max_width):
        return x, y, r, b
    return None


def runs(columns, gap=1):
    """按相邻墨迹列的距离切段。距离恰好等于阈值时仍属同一段。"""
    import numpy as np

    return np.split(columns, np.flatnonzero(np.diff(columns) > gap) + 1)


def ink_mask(patch, low, contrast, high=85):
    """用局部纸色与深色分位数的中点分离笔迹，反差不足时不判读。"""
    import numpy as np

    dark, paper = np.percentile(patch, [low, high])
    return None if paper - dark < contrast else patch < (paper + dark) / 2
