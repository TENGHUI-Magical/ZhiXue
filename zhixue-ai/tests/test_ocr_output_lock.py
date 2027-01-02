"""以真实进程争用同一输出目录，不需要模型、图片或数据库。"""
import subprocess
import sys
from pathlib import Path

import pytest

from tools import ocr_batch as batch


def test_output_lock_covers_processing_and_is_released_on_failure(tmp_path, monkeypatch):
    pdf = tmp_path / "test.pdf"
    pdf.touch()
    out = tmp_path / "output"
    argv = ["ocr_batch", "--pdf", str(pdf), "--pages", "1", "--out", str(out)]
    monkeypatch.setattr(sys, "argv", argv)
    attempts = []
    child = """
from tools import ocr_batch as b
def reached():
    raise SystemExit("entered")
b._engine_signature = b.find_pdftoppm = reached
b.main()
"""

    def check_lock():
        r = subprocess.run([sys.executable, "-X", "utf8", "-c", child, *argv[1:]],
                           cwd=Path(batch.__file__).resolve().parents[1],
                           capture_output=True, encoding="utf8", timeout=10)
        attempts.append(r.stderr.strip())
        raise RuntimeError("模拟中途退出")

    monkeypatch.setattr(batch, "find_pdftoppm", check_lock)
    monkeypatch.setattr(batch, "_engine_signature", check_lock, raising=False)
    for _ in range(2):
        with pytest.raises(RuntimeError, match="模拟中途退出"):
            batch.main()
    assert len(attempts) == 2 and all("输出目录正在使用" in msg for msg in attempts)
