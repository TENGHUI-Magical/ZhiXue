"""在 zhixue-ai 运行 python tools/train_ocr_stems.py 字体目录 新输出文件。只使用孤立字形。"""
import sys
from pathlib import Path

import cv2 as cv
import numpy as np
from PIL import ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services.ocr_stems import features

FONTS = (
    "consola", "consolab", "cour", "courbd", "JetBrainsMonoNerdFont-Regular", "times",
    "georgia", "calibri", "comic", "verdana", "corbel", "segoeui", "tahoma", "cambriai", "lucon", "CascadiaMono",
)
CLASSES = ("l", "1", "I", "i7Jt2")


def glyphs(directory):
    for name in FONTS:
        for size in (22, 25, 28, 31, 35, 42):
            font = ImageFont.truetype(str(directory / (name + ".ttf")), size)
            for label, chars in enumerate(CLASSES):
                for char in chars:
                    mask = font.getmask(char, mode="L")
                    plain = np.asarray(mask, dtype=np.float32).reshape(mask.size[::-1])
                    for sx in (.92, 1., 1.09):
                        img = np.pad(cv.resize(plain, None, fx=sx, fy=1.), 6)
                        for sigma in (0., .7, 1.2, 1.6):
                            view = cv.GaussianBlur(img, (0, 0), sigma) if sigma else img
                            h, w = view.shape
                            for angle in (0, -5, 5):
                                mat = cv.getRotationMatrix2D((w/2, h/2), angle, 1.)
                                x = features(cv.warpAffine(view, mat, (w, h)))
                                if x is not None:
                                    yield x, label


def train(directory):
    samples = list(glyphs(directory))
    xs = np.array([s[0] for s in samples])
    ys = np.eye(len(CLASSES))[[s[1] for s in samples]]
    print(len(xs), "个有效字形，各类数量", ys.sum(axis=0))
    # 每个类别等权。避免其他字形数量更多而压低少数类得分。
    balance = (ys @ (len(xs) / (len(CLASSES) * ys.sum(axis=0))))[:, None]
    weights = np.zeros((xs.shape[1], len(CLASSES)))
    for _ in range(1500):
        logits = xs @ weights
        probs = np.exp(logits - logits.max(axis=1, keepdims=True))
        probs /= probs.sum(axis=1, keepdims=True)
        weights += .5 * (xs.T @ ((ys - probs) * balance) / len(xs) - .00015 * weights)
    return weights.T.round(5)


if __name__ == "__main__":
    trained = train(Path(sys.argv[1]))
    with Path(sys.argv[2]).open("x", encoding="utf8", newline="\n") as f:
        f.write('"""由 tools/train_ocr_stems.py 生成。依次为小写 l、数字 1、大写 I、其他笔画。"""\n\n')
        f.write("WEIGHTS = (\n")
        for row in trained.tolist():
            f.write("    (\n")
            for start in range(0, len(row), 6):
                f.write("        " + ", ".join(map(str, row[start:start+6])) + ",\n")
            f.write("    ),\n")
        f.write(")\n")
