#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PDF 批量 OCR 工具（服务内容线，不生成题目/答案）。

流程：PDF 指定页码 → pdftoppm 渲染 PNG → RapidOCR 识别 → 按页输出 Markdown/JSON。
用途：教材/习题册扫描件无法用 pdftotext 取中文，内容线需要先得到“可人工核对”的
按页文本，再走 CSV/SQL 与人工签核。本工具只做 OCR，不推断题干、答案或知识点。

用法（在 zhixue-ai 目录执行）：
    python tools/ocr_batch.py --pdf 教材.pdf --pages 1-2 --out <输出目录>
    python tools/ocr_batch.py --pdf 教材.pdf --pages 1,3,5-8 --out <输出目录> --dpi 220

断点续跑：
    校验原文、DPI、模型、图片和单页结果，全部命中时无需启动推理引擎。
    重算用同一份输入快照。旧页和有变化的汇总备份到 <out>/.previous。
    失败页不参与汇总，下次重试。需要全部重跑时加 --force。

产出：
    <out>/images/page_0001.png   渲染图（便于人工对照）
    <out>/pages/page_0001.json   单页 OCR 结果（含逐行置信度）
    <out>/ocr.json               汇总 JSON（按页码）
    <out>/ocr.md                 汇总 Markdown（按页码分节）
    <out>/failures.json          失败清单（页码 + 原因），成功时为空数组

边界：只使用本地 RapidOCR，不联网、不调用大模型；不写数据库；不生成题目。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager
from importlib import metadata
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

PAGE_PATTERN = re.compile(r"^\d+$")


def parse_pages(spec: str) -> list[int]:
    """解析 '1-2'、'1,3,5-8' 为页码列表（从 1 开始，去重升序）。"""
    pages: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            start_text, end_text = part.split("-", 1)
            if not PAGE_PATTERN.match(start_text.strip()) or not PAGE_PATTERN.match(end_text.strip()):
                raise argparse.ArgumentTypeError(f"页码区间非法: {part}")
            start, end = int(start_text), int(end_text)
            if start < 1 or end < start:
                raise argparse.ArgumentTypeError(f"页码区间非法: {part}")
            pages.update(range(start, end + 1))
        else:
            if not PAGE_PATTERN.match(part):
                raise argparse.ArgumentTypeError(f"页码非法: {part}")
            page = int(part)
            if page < 1:
                raise argparse.ArgumentTypeError(f"页码必须从 1 开始: {part}")
            pages.add(page)
    if not pages:
        raise argparse.ArgumentTypeError("--pages 不能为空")
    return sorted(pages)


def find_pdftoppm() -> str:
    binary = shutil.which("pdftoppm")
    if not binary:
        raise SystemExit("未找到 pdftoppm：请安装 Poppler 并把 bin 加入 PATH")
    return binary


def page_paths(out_dir: Path, page: int) -> tuple[Path, Path]:
    return (out_dir / "images" / f"page_{page:04d}.png",
            out_dir / "pages" / f"page_{page:04d}.json")


def read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _write_text(path: Path, text: str, previous: Path | None = None) -> None:
    """先保留可能经过人工校对的汇总，再用完整文件替换。"""
    if previous is not None and path.is_file():
        if path.read_bytes() == text.encode("utf-8"):
            return
        previous.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, previous / path.name)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    tmp.replace(path)


def write_json(path: Path, payload: object, previous: Path | None = None) -> None:
    _write_text(path, json.dumps(payload, ensure_ascii=False, indent=2), previous)


def render_page(pdf: Path, page: int, png_path: Path, dpi: int, pdftoppm: str) -> None:
    png_path.parent.mkdir(parents=True, exist_ok=True)
    prefix = png_path.with_suffix("")
    command = [pdftoppm, "-f", str(page), "-l", str(page), "-r", str(dpi),
               "-png", "-singlefile", str(pdf), str(prefix)]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0 or not png_path.exists():
        detail = (result.stderr or result.stdout or "").strip()
        raise RuntimeError(f"pdftoppm 渲染失败（第 {page} 页）: {detail[:200]}")


def recognize_page(engine, png_path: Path) -> dict:
    from PIL import Image
    import numpy as np

    from app.services.ocr_quality import aggregate_confidence

    image = Image.open(png_path).convert("RGB")
    started = time.time()
    raw, _ = engine(np.array(image))
    lines = []
    for item in raw or []:
        text = str(item[1]).strip()
        if text:
            lines.append({"text": text, "score": round(float(item[2]), 4)})
    # 置信度族：mean 兼容旧口径；weighted/wilsonLower 为长度加权与 95% 下界
    stats = aggregate_confidence([(line["text"], line["score"]) for line in lines])
    return {
        "text": "\n".join(line["text"] for line in lines),
        "confidence": stats.mean,
        "weightedConfidence": stats.weighted,
        "wilsonLower": stats.wilson_lower,
        "nEff": stats.n_eff,
        # 脏样本：点估计 < 0.80，或证据不足（Wilson 下界 < 0.60）且非高置信
        "dirty": stats.weighted < 0.80
        or (stats.wilson_lower < 0.60 and stats.weighted < 0.90),
        "lines": lines,
        "elapsedMs": int((time.time() - started) * 1000),
    }


def _digest(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _engine_signature() -> dict:
    """读取实际安装包的默认配置和权重，不导入推理运行时。"""
    dist = metadata.distribution("rapidocr-onnxruntime")
    root = Path(str(dist.locate_file("rapidocr_onnxruntime")))
    models = sorted((root / "models").glob("*.onnx"))
    if not models:
        raise RuntimeError("没有找到 RapidOCR 默认权重，无法判断旧识别结果是否有效")
    return {"version": dist.version, "config": _digest(root / "config.yaml"),
            "models": {model.name: _digest(model) for model in models}}


def _reuse(stamp: Path, source: dict, image: Path, result: Path) -> dict | None:
    record = read_json(stamp)
    if not isinstance(record, dict) or record.get("input") != source:
        return None
    if not image.is_file() or not result.is_file():
        return None
    if record.get("json") != _digest(result) or record.get("png") != _digest(image):
        return None
    payload = read_json(result)
    if (not isinstance(payload, dict) or payload.get("page") != source["page"]
            or not isinstance(payload.get("text"), str) or not isinstance(payload.get("lines"), list)):
        return None
    return payload


def _start_engine():
    try:
        from rapidocr_onnxruntime import RapidOCR
    except ImportError as exc:
        raise SystemExit("未安装 RapidOCR：pip install -r requirements-ocr.txt") from exc
    return RapidOCR()


def write_aggregates(out_dir: Path, records: list[dict], previous: Path) -> tuple[Path, Path]:
    # 只汇总本轮校验过的页。重跑失败时，旧 JSON 即使还在磁盘上也不能混入。
    write_json(out_dir / "ocr.json", {"pages": records}, previous)
    sections = []
    for record in records:
        sections.append(f"## 第 {record['page']} 页\n\n{record['text']}\n")
    _write_text(out_dir / "ocr.md", "\n".join(sections), previous)
    return out_dir / "ocr.json", out_dir / "ocr.md"


@contextmanager
def _exclusive_output(directory: Path):
    """同目录的缓存、图文和汇总是一份结果。锁随文件句柄关闭释放，不删除共享锁文件。"""
    with (directory / ".ocr.lock").open("a+b") as lock:
        try:
            if sys.platform == "win32":
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise SystemExit("输出目录正在使用或无法加锁，请稍后重试或更换输出目录") from exc
        yield


def main() -> int:
    parser = argparse.ArgumentParser(description="PDF 按页 OCR（本地 RapidOCR，不生成题目）")
    parser.add_argument("--pdf", required=True, help="PDF 文件路径")
    parser.add_argument("--pages", required=True, type=parse_pages, help="页码范围，如 1-2 或 1,3,5-8")
    parser.add_argument("--out", required=True, help="输出目录（由内容线指定）")
    parser.add_argument("--dpi", type=int, default=200, help="渲染 DPI（默认 200，教材扫描件建议 200—300）")
    parser.add_argument("--force", action="store_true", help="忽略已有单页结果，全部重跑")
    args = parser.parse_args()

    pdf = Path(args.pdf).expanduser().resolve()
    if not pdf.is_file():
        raise SystemExit(f"PDF 不存在: {pdf}")
    out_dir = Path(args.out).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    with _exclusive_output(out_dir):
        return _run(args, pdf, out_dir)


def _run(args: argparse.Namespace, pdf: Path, out_dir: Path) -> int:
    (out_dir / "images").mkdir(exist_ok=True)
    (out_dir / "pages").mkdir(exist_ok=True)

    try:
        engine_id = _engine_signature()
    except metadata.PackageNotFoundError as exc:
        raise SystemExit("未安装 RapidOCR：pip install -r requirements-ocr.txt") from exc
    # 改动渲染或评分语义时递增 format，旧单页文件保持原格式。
    source = {"pdf": pdf.name, "content": _digest(pdf), "dpi": args.dpi,
              "format": 1, "engine": engine_id}
    with TemporaryDirectory(dir=out_dir) as tmp:
        return _process_pages(args, pdf, out_dir, source, Path(tmp))


def _process_pages(args: argparse.Namespace, pdf: Path, out_dir: Path, source: dict, tmp: Path) -> int:
    snapshot = tmp / "input.pdf"
    cache = out_dir / ".ocr-cache"
    cache.mkdir(exist_ok=True)
    previous = out_dir / ".previous" / uuid4().hex
    engine = None
    pdftoppm = ""
    records = []
    failures = []
    started = time.time()
    for page in args.pages:
        png_path, json_path = page_paths(out_dir, page)
        stamp = cache / json_path.name
        identity = dict(source, page=page)
        try:
            cached = None if args.force else _reuse(stamp, identity, png_path, json_path)
            if cached is not None:
                records.append(cached)
                print(f"[skip] 第 {page} 页已有结果（断点续跑）")
                continue
            # 先失效再尝试，强制刷新失败后下次不能直接跳过。
            write_json(stamp, {})
            if engine is None:
                # 只在确实有缺页时复制。后续页不能因用户替换同名文件而读到另一份内容。
                shutil.copyfile(pdf, snapshot)
                if _digest(snapshot) != source["content"]:
                    raise SystemExit("生成快照时原始 PDF 发生变化，请使用稳定的输入重新运行")
                pdftoppm = find_pdftoppm()
                engine = _start_engine()
            print(f"[ocr ] 第 {page} 页渲染与识别...")
            fresh = tmp / png_path.name
            render_page(snapshot, page, fresh, args.dpi, pdftoppm)
            payload = recognize_page(engine, fresh)
            for path in (png_path, json_path):
                if path.is_file():
                    previous.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(path, previous / path.name)
            fresh.replace(png_path)
            payload.update({"page": page, "image": str(png_path.relative_to(out_dir)),
                            "pdf": pdf.name, "dpi": args.dpi})
            write_json(json_path, payload)
            write_json(stamp, {"input": identity, "png": _digest(png_path), "json": _digest(json_path)})
            records.append(payload)
            print(f"[ok  ] 第 {page} 页 conf={payload['confidence']} chars={len(payload['text'])}")
        except Exception as exc:
            reason = f"{type(exc).__name__}: {exc}"
            failures.append({"page": page, "reason": reason[:300]})
            print(f"[fail] 第 {page} 页 {reason}")

    write_json(out_dir / "failures.json", failures, previous)
    json_path, md_path = write_aggregates(out_dir, records, previous)
    elapsed = round(time.time() - started, 1)
    print(f"完成：成功 {len(args.pages) - len(failures)}/{len(args.pages)} 页，用时 {elapsed}s")
    print(f"汇总 JSON: {json_path}")
    print(f"汇总 Markdown: {md_path}")
    if failures:
        print(f"失败清单: {out_dir / 'failures.json'}")
        return 2
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    sys.exit(main())
