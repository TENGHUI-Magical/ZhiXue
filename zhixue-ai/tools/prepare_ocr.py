"""显式准备离线手写题模型，支持从已下载的目录安装。"""
from __future__ import annotations

import argparse
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

from app.config import settings
from app.services.ocr_models import MODELS, matches

BASE_URL = "https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/onnx/PP-OCRv6"


def prepare(directory: Path, source: Path | None = None) -> None:
    directory.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=directory) as folder:
        pending = []
        for role, (name, digest) in MODELS.items():
            dest = directory / name
            if dest.exists():
                if matches(dest, digest):
                    continue
                raise ValueError(f"{name} 已存在且校验不通过，请先备份并移开该文件")
            temp = Path(folder) / name
            if source is None:
                with urlopen(f"{BASE_URL}/{role}/{name}", timeout=60) as response, temp.open("wb") as out:
                    shutil.copyfileobj(response, out)
            else:
                shutil.copyfile(source / name, temp)
            if not matches(temp, digest):
                raise ValueError(f"{name} 校验不通过，未安装新权重")
            pending.append((temp, dest))
        for temp, dest in pending:
            temp.rename(dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-dir", type=Path, help="从本地目录复制权重，完全离线")
    args = parser.parse_args()
    prepare(settings.ocr_model_dir, args.from_dir)
    print("PP-OCRv6 检测和识别权重校验通过，重启 AI 服务后生效")
