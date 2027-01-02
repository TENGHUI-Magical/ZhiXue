"""题干与课程知识点画像的 BGE 语义相似度。

该服务只负责生成语义相似度，不做最终知识点决策。Java 侧将分数与本地 TF-IDF
余弦融合，并执行已校准的 AUTO / CONFIRM / FAILED 状态机。"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import threading
from operator import mul
from typing import Sequence

from app.config import settings
from app.schemas import RagMapProfile
from app.services import vector_index

logger = logging.getLogger(__name__)

_PROFILE_CACHE_LOCK = threading.Lock()
_PROFILE_CACHE_KEY: str | None = None
_PROFILE_CACHE_VECTORS: tuple[tuple[float, ...], ...] = ()
_PROFILE_CACHE_MODE = "unavailable"
_TRACE_ID_ALLOWED = re.compile(r"[^A-Za-z0-9._-]")


def _safe_trace_id(trace_id: str | None) -> str:
    sanitized = _TRACE_ID_ALLOWED.sub("", trace_id or "-")[:64]
    return sanitized or "-"


def _profile_text(profile: RagMapProfile) -> str:
    """与 Java/离线评测共用的画像语料，标题重复三次并纳入常见误区。"""
    name = profile.name or ""
    parts = [profile.conceptText or "", name, name, name]
    if profile.misconception:
        parts.append(profile.misconception)
    return " ".join(parts)


def _cache_key(profiles: list[RagMapProfile]) -> str:
    payload = {
        "model": settings.rag_embed_model,
        "revision": settings.rag_embed_revision,
        "profiles": [
            [profile.kpId, profile.name, profile.conceptText, profile.misconception]
            for profile in profiles
        ],
    }
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _profile_vectors(profiles: list[RagMapProfile]) -> tuple[Sequence[Sequence[float]], str]:
    global _PROFILE_CACHE_KEY, _PROFILE_CACHE_VECTORS, _PROFILE_CACHE_MODE
    key = _cache_key(profiles)
    with _PROFILE_CACHE_LOCK:
        if key == _PROFILE_CACHE_KEY:
            return _PROFILE_CACHE_VECTORS, _PROFILE_CACHE_MODE
        vectors, mode = vector_index.embed_texts(_profile_text(profile) for profile in profiles)
        # 仅缓存可用的语义画像。一次降级或畸形响应不能让同一课程长期失去语义排序。
        if (mode != "bge" or len(vectors) != len(profiles) or not vectors or not vectors[0]
                or any(len(row) != len(vectors[0]) or not any(row)
                       or not all(map(math.isfinite, row)) for row in vectors)):
            return vectors, mode
        # 保存不可变副本，后续每道题无需再逐元素验证整套课程画像。
        _PROFILE_CACHE_VECTORS = tuple(tuple(row) for row in vectors)
        _PROFILE_CACHE_KEY = key
        _PROFILE_CACHE_MODE = mode
        return _PROFILE_CACHE_VECTORS, mode


def _semantic_text(text: str) -> str:
    """限定在语义召回层，保留业务原文。排除独立的选项答案标记和标识符内断行。"""
    if "\n" not in text or any(mark in text for mark in ("'", '"', "\x60", "/*", "--")):
        return text
    stem, _, tail = text.rstrip().rpartition("\n")
    if len(stem.strip()) >= 12 and re.fullmatch(r"\s*(?:答|答案)\s*[:：]\s*[A-H][.。]?\s*", tail):
        text = stem.rstrip()
    return re.sub(r"(?<=[A-Za-z0-9]_) *\r?\n *(?!(?:from|as|join|where|on|order|group|having|limit|union)\b)(?=[a-z][a-z0-9_]*\b)", "", text, flags=re.ASCII)


def rank(text: str, profiles: list[RagMapProfile], trace_id: str | None = None) -> dict:
    """返回与输入画像顺序对齐的余弦分；BGE 不可用时标注 hash 模式供 Java 降级。"""
    global _PROFILE_CACHE_KEY
    if not text.strip() or not profiles:
        return {"mode": "unavailable", "scores": []}

    trace = _safe_trace_id(trace_id)
    profile_vectors, profile_mode = _profile_vectors(profiles)
    query_vectors, query_mode = vector_index.embed_texts([_semantic_text(text)])
    if profile_mode != query_mode:
        logger.warning("语义映射编码模式不一致 traceId=%s profileMode=%s queryMode=%s",
                       trace, profile_mode, query_mode)
        return {"mode": "unavailable", "scores": []}
    if profile_mode != "bge":
        logger.warning("语义映射模型不可用 traceId=%s mode=%s", trace, profile_mode)
    if not query_vectors or not query_vectors[0] or len(profile_vectors) != len(profiles):
        return {"mode": "unavailable", "scores": []}

    query_vector = query_vectors[0]
    validated = profile_vectors is _PROFILE_CACHE_VECTORS
    if profile_mode == "bge" and (not any(query_vector) or (not validated and not all(map(any, profile_vectors)))):
        logger.warning("语义映射返回零向量 traceId=%s", trace)
        return {"mode": "unavailable", "scores": []}
    if any(len(vector) != len(query_vector) for vector in profile_vectors):
        # 只失效本次使用的画像，保留其他请求刚换入的有效缓存。
        with _PROFILE_CACHE_LOCK:
            if profile_vectors is _PROFILE_CACHE_VECTORS:
                _PROFILE_CACHE_KEY = None
        logger.warning("语义映射向量维度不一致 traceId=%s", trace)
        return {"mode": "unavailable", "scores": []}
    if not all(map(math.isfinite, query_vector)) or (
            not validated and any(not all(map(math.isfinite, row)) for row in profile_vectors)):
        logger.warning("语义映射向量含非有限值 traceId=%s", trace)
        return {"mode": "unavailable", "scores": []}

    scores = []
    for profile, vector in zip(profiles, profile_vectors):
        try:
            cosine = math.fsum(map(mul, query_vector, vector))
        except (OverflowError, ValueError):
            logger.warning("语义映射余弦计算无效 traceId=%s kpId=%s", trace, profile.kpId)
            return {"mode": "unavailable", "scores": []}
        if not math.isfinite(cosine):
            logger.warning("语义映射余弦分数非有限值 traceId=%s kpId=%s", trace, profile.kpId)
            return {"mode": "unavailable", "scores": []}
        scores.append({"kpId": profile.kpId, "score": max(-1.0, min(1.0, cosine))})
    return {"mode": profile_mode, "scores": scores}
