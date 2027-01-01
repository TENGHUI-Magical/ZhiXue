"""离线模型包。仅在两个权重均通过校验时使用，推理路径不下载文件。"""
from __future__ import annotations

import hashlib
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

# 来源为 RapidAI/RapidOCR v3.10.0 的 ONNX 清单，文件内含配套字符表。
MODELS = {
    "det": ("PP-OCRv6_det_small.onnx", "090f04abcd9d9a7498bc4ebf677e4cb9bdce1fe4197ddb7e529f1ef44e1ff94f"),
    "rec": ("PP-OCRv6_rec_small.onnx", "6f327246b50388f3c176ae304bd95767ea6dc0c9ae92153ef8cbe210b3c14884"),
}


def matches(path: Path, expected: str) -> bool:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == expected


def model_options(directory: Path) -> dict:
    """整包缺失兼容原部署，半包、损坏或无法读取时回退内置模型。"""
    options = {}
    try:
        if not directory.exists():
            return {}
        for role, (name, digest) in MODELS.items():
            path = directory / name
            if not path.is_file() or not matches(path, digest):
                logger.warning("OCR L2 本地权重缺失或校验失败 role=%s，使用内置模型", role)
                return {}
            options[f"{role}_model_path"] = str(path)
    except OSError as exc:
        logger.warning("OCR L2 读取权重失败 type=%s，使用内置模型", type(exc).__name__)
        return {}
    return options
