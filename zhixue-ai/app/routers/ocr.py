"""OCR 路由：错题图像 → 文本（契约 2.2 节的识别执行端）。

任务表与轮询由 Java 侧管理；本路由保持无状态，只负责一次识别。
引擎：RapidOCR（PaddleOCR 模型的 ONNX 版，离线、轻量）；PaddleOCR 可替换接入。
"""
from __future__ import annotations

import asyncio
import io
import logging
import threading
import time
from typing import Any

from fastapi import APIRouter, Depends, File, Header, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool

# 推理期重依赖改为「可选导入」：CI 的 requirements-dev 故意不装 numpy/Pillow，
# 若顶层强 import，连路由与 /health 都无法加载（收集期 ModuleNotFoundError）。
# 与 vector_index.py:34 同一约定：缺依赖时纯函数/校验/探针仍可用，仅识别执行降级。
try:  # pragma: no cover - 取决于部署环境
    import numpy as _np
    from PIL import Image as _Image, ImageOps as _ImageOps
except ImportError:  # 纯 Python 环境（CI / 最小化部署）
    _np = None
    _Image = None
    _ImageOps = None

from app.config import settings
from app.deps import require_internal
from app.schemas import OcrLine, OcrRecognizeOut
from app.services.ocr_chinese import CHINESE_CROPS
from app.services.ocr_layout import reading_order, restore_blanks, restore_sql, visible_answers
from app.services.ocr_models import model_options
from app.services.ocr_photo import orient_lines, prepare_photo
from app.services.ocr_quality import aggregate_confidence
from app.services.ocr_reread import recover_rows, refine_texts
from app.services.ocr_stems import review_identifiers

router = APIRouter()
logger = logging.getLogger(__name__)

_engine: Any = None
_engine_lock = threading.Lock()

# ---- P1-1：上传类型白名单 / magic bytes / 像素上限 / 并发上限 ----
_ALLOWED_CONTENT_TYPES = {"image/jpeg", "image/png", "image/webp"}
_MAGIC_JPEG = b"\xff\xd8\xff"
_MAGIC_PNG = b"\x89PNG\r\n\x1a\n"
# 防 decompression bomb：显式设比 PIL 默认更保守的上限（默认仅告警不拦截）
if _Image is not None:
    _Image.MAX_IMAGE_PIXELS = 20_000_000
# 泛化文案：底层库异常（路径/版本/栈片段）只写服务端日志，不回显给调用方
_OCR_ERROR_DETAIL = "OCR 识别失败，请重试或更换图片"

# OCR 是重 CPU 推理：限制并发，避免打满 anyio 线程池拖慢 /api/rag/explain
_OCR_SEMAPHORE: asyncio.Semaphore | None = None
_OCR_SEMAPHORE_LOOP = None
_MAX_CONCURRENT_OCR = 4


def _ocr_semaphore() -> asyncio.Semaphore:
    """惰性创建并发信号量；按事件循环重建，兼容 TestClient/多 loop 场景。"""
    global _OCR_SEMAPHORE, _OCR_SEMAPHORE_LOOP
    loop = asyncio.get_running_loop()
    if _OCR_SEMAPHORE is None or _OCR_SEMAPHORE_LOOP is not loop:
        _OCR_SEMAPHORE = asyncio.Semaphore(_MAX_CONCURRENT_OCR)
        _OCR_SEMAPHORE_LOOP = loop
    return _OCR_SEMAPHORE


def _valid_magic(data: bytes) -> bool:
    """不信任客户端声明的 content_type，用文件头 magic bytes 兜底校验。"""
    if data.startswith(_MAGIC_JPEG) or data.startswith(_MAGIC_PNG):
        return True
    # WEBP：RIFF + 4 字节长度 + WEBP
    return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"


def _get_engine() -> Any:
    global _engine
    if _engine is not None:
        return _engine
    # 只串行化首次加载，失败后可重试。推理本身沿用请求并发上限。
    with _engine_lock:
        if _engine is None:
            _engine = _load_engine()
        return _engine


def _load_engine() -> Any:
    from rapidocr_onnxruntime import RapidOCR

    threads = settings.ocr_intra_op_threads
    options = model_options(settings.ocr_model_dir)
    if options:
        try:
            engine = RapidOCR(
                **options, intra_op_num_threads=threads, inter_op_num_threads=1,
                # 暂存弱行供方向复读，recover_rows 执行原有的 0.5 输出过滤。
                text_score=0.0, det_limit_type="max",
                det_limit_side_len=settings.ocr_det_max_side,
                det_box_thresh=settings.ocr_det_box_thresh,
                det_unclip_ratio=settings.ocr_det_unclip_ratio,
            )
            logger.info("OCR 已加载本地 PP-OCRv6 检测及识别模型")
            return engine
        except Exception as exc:
            logger.warning("OCR L2 初始化失败 type=%s，使用内置模型", type(exc).__name__)
    return RapidOCR(intra_op_num_threads=threads, inter_op_num_threads=1)


def _read_crop(image: Any, engine: Any, box: Any, variant: str) -> tuple[str, float]:
    """用检测框在已缩放的原图上取行，避免二次执行整页检测。"""
    if _np is None or _Image is None or _ImageOps is None:
        return "", 0.0
    if variant.startswith("upright"):
        import cv2 as cv

        patch = engine.get_crop_img_list(_np.asarray(image), [_np.asarray(box, dtype=_np.float32)])[0]
        if variant in CHINESE_CROPS:
            # 对贴着检测框的笔画补上下边，不取相邻行内容。
            width, margin = CHINESE_CROPS[variant]
            patch = cv.resize(patch, None, fx=width, fy=1)
            if margin:
                pad = max(1, round(patch.shape[0] * margin))
                patch = cv.copyMakeBorder(patch, pad, pad, 0, 0, cv.BORDER_REPLICATE)
        elif variant == "upright_contrast":
            patch = _np.array(_ImageOps.autocontrast(_Image.fromarray(patch).convert("L"), cutoff=1).convert("RGB"))
        elif variant != "upright":
            width = {"upright_wide": 1.5, "upright_wider": 1.8}.get(variant, 1.1)
            patch = cv.resize(patch, None, fx=width, fy=1.1)
        result, _ = engine(patch, use_det=False, use_cls=False)
        return (str(result[0][0]), float(result[0][1])) if result else ("", 0.0)
    xs, ys = zip(*box)
    left, top = max(0, int(min(xs))), max(0, int(min(ys)))
    right, bottom = min(image.width, int(max(xs))), min(image.height, int(max(ys)))
    start = {
        "wide_tail": .33, "middle_tail": .45, "short_tail": .60,
        "range_left": .42, "range_center": .55, "range_right": .66,
        "field_left": .36, "field_center": .50,
    }.get(variant, 0)
    if variant in ("prefix", "prefix_narrow"):
        right = left + round((right - left) * .25)
    if variant == "trim_narrow":
        trim = round((bottom - top) * .08)
        top, bottom = top + trim, bottom - trim
    if variant == "padded_narrow":
        pad = round((bottom - top) * .07)
        top, bottom = max(0, top - pad), min(image.height, bottom + pad)
    left += round((right - left) * start)
    if right - left < 8 or bottom - top < 8:
        return "", 0.0
    crop = image.crop((left, top, right, bottom))
    if variant == "contrast":
        crop = _ImageOps.autocontrast(crop.convert("L"), cutoff=1).convert("RGB")
    elif variant in ("scale_large", "scale_tall"):
        width = 1.5 if variant == "scale_large" else 1.1
        crop = crop.resize((round(crop.width * width), round(crop.height * 1.35)))
    elif variant.startswith("range_"):
        crop = crop.resize((round(crop.width * 1.3), crop.height))
    elif variant in ("compact", "narrow", "trim_narrow", "padded_narrow", "prefix_narrow", "field_left", "field_center"):
        crop = crop.resize((round(crop.width * (.65 if variant == "compact" else .8)), crop.height))
    result, _ = engine(_np.array(crop), use_det=False, use_cls=False)
    return (str(result[0][0]), float(result[0][1])) if result else ("", 0.0)


def _recognize(data: bytes) -> OcrRecognizeOut:
    # 推理期依赖缺失时显式报错，由路由层统一降级为 422 泛化文案（不回显内部信息）
    if _np is None or _Image is None or _ImageOps is None:
        raise RuntimeError("OCR 推理依赖未安装（numpy / Pillow / rapidocr_onnxruntime）")
    start = time.time()
    # 契约 V2 §4：先按 EXIF 旋转，再压到长边 ≤ 上限（配置化）后识别
    image = _ImageOps.exif_transpose(_Image.open(io.BytesIO(data))).convert("RGB")
    side = settings.ocr_max_side
    image.thumbnail((side, side), _Image.Resampling.LANCZOS)
    engine = _get_engine()
    pixels = _np.array(image)
    try:
        prepared = prepare_photo(pixels)
        if prepared is not pixels:
            image = _Image.fromarray(prepared)
            pixels = prepared
    except Exception as exc:
        logger.warning("OCR 照片校正不可用，保留原图 type=%s", type(exc).__name__)
    result, _ = engine(pixels)
    if result:
        try:
            oriented, ordered = orient_lines(pixels, result, engine)
            if oriented is not pixels:
                image = _Image.fromarray(oriented)
                result = ordered
        except Exception as exc:
            logger.warning("OCR 行方向复核不可用，保留原图 type=%s", type(exc).__name__)

    def read(box, variant):
        return _read_crop(image, engine, box, variant)

    items = reading_order(recover_rows(result or [], read))
    gray = _np.asarray(image.convert("L")) if items else None
    if gray is not None:
        items = visible_answers(items, gray, settings.ocr_confidence_alert)
    texts = refine_texts(items, read, gray)
    texts = restore_sql(texts)
    rows = [(item[0], text, item[2]) for item, text in zip(items, texts, strict=True) if text]
    if gray is not None:
        rows = restore_blanks(rows, gray)
    # 前端逐行判定是否需要复核。先舍入会把略低于告警线的行抬到阈值上。
    try:
        verified = review_identifiers(rows, gray)
    except (ValueError, TypeError, IndexError, AttributeError) as exc:
        logger.warning("OCR 同页字形无法对齐，保留原读 type=%s", type(exc).__name__)
        verified = [row[1] for row in rows]
    lines = [OcrLine(text=text, score=float(row[2])) for text, row in zip(verified, rows, strict=True)]
    text = "\n".join(line.text for line in lines)
    # 置信度升级（docs/05 口径）：字符长度加权均值替代行数算术平均——
    # 每个字符是一次识别试验，长行证据权重更高；契约字段与 0.75 告警阈值不变
    stats = aggregate_confidence([(line.text, line.score) for line in lines])
    logger.info("OCR 置信度 stats weighted=%.3f wilsonLower=%.3f nEff=%.1f lines=%d",
                stats.weighted, stats.wilson_lower, stats.n_eff, stats.line_count)
    return OcrRecognizeOut(
        text=text,
        confidence=round(stats.weighted, 3),
        lines=lines,
        elapsedMs=int((time.time() - start) * 1000),
    )


@router.post("/recognize", response_model=OcrRecognizeOut, dependencies=[Depends(require_internal)])
async def recognize(
    image: UploadFile = File(..., description="错题图片，字段名 image"),
    x_trace_id: str = Header(default="", alias="X-Trace-Id"),
):
    """识别单张图片并返回原文 + 平均置信度。失败由 Java 侧映射 60002。

    docs/01 §1.2：traceId 由 Java 侧经 X-Trace-Id 透传，这里只回显到日志做全链路留痕；
    可选 header，缺省不影响既有调用，OcrRecognizeOut 契约字段保持不变。
    """
    # 截断防超长/日志注入，缺省回显 "-" 与 RAG 链路口径一致
    trace = (x_trace_id or "-")[:64]
    # P1 修复：先读有限字节检查大小，避免全量 read() 后才查大小导致内存放大 DoS
    chunk = await image.read(settings.ocr_max_image_bytes + 1)
    if not chunk:
        raise HTTPException(status_code=400, detail="图片为空")
    if len(chunk) > settings.ocr_max_image_bytes:
        raise HTTPException(status_code=413, detail="图片超过大小上限")
    # 声明的 content_type 先做快速拒绝（真正类型仍以 magic bytes 为准）
    ctype = (image.content_type or "").lower()
    if ctype not in _ALLOWED_CONTENT_TYPES:
        raise HTTPException(status_code=415, detail="不支持的图片类型")
    # 读剩余部分（如果文件刚好超过一个 chunk 边界）
    remaining = await image.read()
    data = chunk + remaining if remaining else chunk
    if not _valid_magic(data):
        raise HTTPException(status_code=415, detail="图片内容校验失败")
    async with _ocr_semaphore():
        try:
            out = await run_in_threadpool(_recognize, data)
        except Exception as exc:  # 图片损坏、引擎异常等
            # 文件名和底层异常可能含个人信息，排障只保留追踪号和异常类型。
            logger.warning("OCR 识别失败 traceId=%s type=%s", trace, type(exc).__name__)
            raise HTTPException(status_code=422, detail=_OCR_ERROR_DETAIL) from exc
    logger.info("OCR 识别完成 traceId=%s confidence=%s elapsedMs=%s",
                trace, out.confidence, out.elapsedMs)
    return out
