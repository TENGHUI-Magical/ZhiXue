"""RAG 索引。写入时同步构建向量与词法缓存，查询在锁外读取同一版数据。

BGE 以语义相似度为主，词法回退以归一化 BM25 为主。阈值和混合权重见配置及 docs/05。
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import threading
import uuid
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Iterable

from app.config import settings
from app.services.retrieval_lexical import (
    Chunk, KeywordScores, _bigram_counts as _bigram_counts, _clean, _hash_vector,
    build_sparse, char_bigram_jaccard as char_bigram_jaccard, chunk_text, corpus_stats,
)
from app.services.retrieval_query import retrieval_query

logger = logging.getLogger(__name__)

try:  # CI 的 requirements-dev 不装 numpy，必须允许无 numpy 运行
    import numpy as _np
except Exception:  # pragma: no cover - 环境分支
    _np = None


@cache
def _sparse_module():
    """首次建索引时才探测 scipy，缺失时沿用倒排候选路径。"""
    try:
        from scipy import sparse
        return sparse
    except Exception:  # pragma: no cover - 环境分支
        return None


# 词法分数与语义分数量纲不同，按比例换算并保留下限。
_HASH_THRESHOLD_RATIO = 0.25
_HASH_THRESHOLD_FLOOR = 0.10

# hash 模式下余弦是随机投影近似，噪声大于 BM25；60 题评测中 0.15 取得 recall@5 最高
_HASH_VECTOR_WEIGHT = 0.15

# 索引切片条数上限（P1-4）：防止 /embed 反复灌入撑爆内存与磁盘
MAX_INDEX_CHUNKS = 5000

_MODEL = None
_MODEL_LOCK = threading.Lock()
_INDEX: "VectorIndex | None" = None
_INDEX_LOCK = threading.Lock()
_SAVE_LOCK = threading.Lock()       # 串行化进程内 save，配合唯一临时名杜绝并发踩踏
# 最近一次 load() 的故障状态：None=健康（含全新空索引），非 None=加载失败。
# 供 /health 的 get_index_status() 读取，把「静默按空索引启动」暴露为 DEGRADED。
_INDEX_LOAD_ERROR: str | None = None


@dataclass(frozen=True)
class Hit:
    chunk: Chunk
    score: float
    vector_score: float
    keyword_score: float


def _model_cache_roots() -> list[Path]:
    """返回 Hugging Face 常见缓存根目录，兼容新旧目录布局。"""
    variables = ("HUGGINGFACE_HUB_CACHE", "HF_HUB_CACHE", "TRANSFORMERS_CACHE")
    roots = [Path(value).expanduser() for key in variables if (value := os.environ.get(key))]
    default = Path.home() / ".cache" / "huggingface"
    for home in (Path(os.environ.get("HF_HOME", str(default))), default):
        roots.extend((home / "hub", home))
    # 保留顺序，同时避免同一目录被多次扫描。
    return list(dict.fromkeys(root.resolve() for root in roots))


def _resolve_local_model_path(model: str | None = None, revision: str | None = None) -> Path | None:
    """兼容两种缓存布局。固定版本缺失时直接降级，不联网或改用最新快照。"""
    model_name = (model if model is not None else settings.rag_embed_model or "").strip()
    if not model_name:
        return None
    explicit_path = Path(model_name).expanduser()
    if explicit_path.exists():
        return explicit_path.resolve()

    repo_name = "models--" + model_name.replace("/", "--")
    pinned_revision = (revision if revision is not None else settings.rag_embed_revision or "").strip()
    for cache_root in _model_cache_roots():
        repo = cache_root / repo_name
        snapshots = repo / "snapshots"
        if not snapshots.is_dir():
            continue
        revisions: list[Path] = []
        if pinned_revision:
            revisions.append(snapshots / pinned_revision)
        else:
            ref_main = repo / "refs" / "main"
            if ref_main.is_file():
                current_revision = ref_main.read_text(encoding="utf-8").strip()
                if current_revision:
                    revisions.append(snapshots / current_revision)
            revisions.extend(sorted(snapshots.iterdir(), key=lambda path: path.name, reverse=True))
        seen: set[Path] = set()
        for snapshot in revisions:
            resolved = snapshot.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            has_pooling = (snapshot / "1_Pooling").is_dir() or (snapshot / "modules.json").is_file()
            if (snapshot / "config.json").is_file() and has_pooling:
                return resolved
    return None


def _bge_model_present() -> bool:
    """不导入 sentence_transformers 也能定位模型：避免离线首次请求卡 10s。"""
    return _resolve_local_model_path() is not None


def _load_model():
    """懒加载 bge；本地没有模型时直接回退，不联网下载、不阻塞启动。"""
    global _MODEL
    if _MODEL is not None:
        return _MODEL
    with _MODEL_LOCK:
        if _MODEL is not None:
            return _MODEL
        model_path = _resolve_local_model_path()
        if model_path is None:
            logger.info("bge 模型不在本机，使用字符 n-gram 向量：%s", settings.rag_embed_model)
            _MODEL = False
            return _MODEL
        try:
            from sentence_transformers import SentenceTransformer
            _MODEL = SentenceTransformer(str(model_path), local_files_only=True)
        except Exception as exc:  # 模型未下载/依赖缺失
            logger.info("bge 模型不可用，使用字符 n-gram 向量：%s", exc)
            _MODEL = False
    return _MODEL


def embed_texts(texts: Iterable[str]) -> tuple[list[list[float]], str]:
    """返回 (vectors, mode)；mode=bge 或 hash-bigram。"""
    items = [_clean(t) for t in texts]
    model = _load_model()
    if model:
        try:
            vectors = model.encode(items, normalize_embeddings=True).tolist()
            return vectors, "bge"
        except Exception as exc:
            logger.warning("bge 编码失败，回退 hash-bigram：%s", exc)
    return [_hash_vector(t) for t in items], "hash-bigram"


def warm_local_model() -> None:
    """仅在本机已有模型时提前完成首次编码，首位学生无需承担冷启动。"""
    try:
        if _bge_model_present():
            _, mode = embed_texts(["数据库系统概论"])
            if mode != "bge":
                logger.warning("本地语义模型预热降级为 %s", mode)
    except Exception as exc:
        logger.warning("本地语义模型预热失败，首个请求将按需重试：%s", exc)


def _dot(a: list[float], b: list[float]) -> float:
    if _np is not None:
        return float(_np.dot(_np.asarray(a, dtype=_np.float32),
                             _np.asarray(b, dtype=_np.float32)))
    return sum(x * y for x, y in zip(a, b))


class VectorIndex:
    def __init__(self) -> None:
        self._chunks: dict[str, Chunk] = {}
        self._vectors: dict[str, list[float]] = {}
        self._dim: int | None = None
        self._lock = threading.RLock()
        self.mode = "hash-bigram"
        # 矩阵、切片 ID 和过滤字段始终对齐，写入后不再原地修改。
        self._stats: dict | None = None
        self._matrix = None
        self._ids: list[str] = []
        self._kp_array = None
        self._course_array = None

    @property
    def size(self) -> int:
        with self._lock:
            return len(self._chunks)

    def add(self, chunks: list[Chunk], vectors: list[list[float]], mode: str) -> int:
        if len(chunks) != len(vectors):
            raise ValueError("chunks 与 vectors 数量不一致")
        with self._lock:
            # 先做完整校验，再改内存，避免校验失败时留下半套索引
            if self._chunks and mode != self.mode:
                raise ValueError(f"索引模式不一致：已有 {self.mode}，本次 {mode}；请清空索引后重建")
            # 写入时替换整组字典。读线程可继续使用旧版本，无需每次查询都复制全库。
            updated = {chunk.kp_id for chunk in chunks}
            current = {cid: c for cid, c in self._chunks.items() if c.kp_id not in updated}
            values = {cid: self._vectors[cid] for cid in current}
            target_dim = self._dim
            for chunk, vector in zip(chunks, vectors, strict=True):
                # 编码器可能复用输出缓冲区。只复制本批新向量，让查询、矩阵和落盘读取同一份内容。
                owned = list(vector)
                if target_dim is None:
                    target_dim = len(owned)
                elif len(owned) != target_dim:
                    raise ValueError(f"向量维度不一致：索引 {target_dim}，本次 {len(owned)}；请清空索引后重建")
                current[chunk.chunk_id] = chunk
                values[chunk.chunk_id] = owned
            if len(current) > MAX_INDEX_CHUNKS:
                logger.warning("索引切片数 %s 超过上限，保留前 %s 条", len(current), MAX_INDEX_CHUNKS)
                keep = list(current)[:MAX_INDEX_CHUNKS]
                current = {cid: current[cid] for cid in keep}
                values = {cid: values[cid] for cid in keep}
            self._rebuild_stats(current, values)
            self._chunks, self._vectors = current, values
            self._dim = target_dim
            self.mode = mode
            return len({c.chunk_id for c in chunks if c.chunk_id in self._chunks})

    def _rebuild_stats(self, chunks: dict[str, Chunk], vectors: dict[str, list[float]]) -> None:
        """持锁构建候选缓存，所有计算成功后才替换；异常时读者仍能查到上一版。"""
        stats = corpus_stats(chunks)
        ids = list(chunks)
        matrix = kp_array = course_array = None
        if _np is not None and ids:
            # 向量和过滤字段必须与同一份切片顺序对齐。
            matrix = _np.asarray([vectors[cid] for cid in ids], dtype=_np.float32)
            kp_array = _np.asarray([c.kp_id for c in chunks.values()], dtype=object)
            course_array = _np.asarray(
                [-1 if c.course_id is None else c.course_id for c in chunks.values()], dtype=_np.int64)
        self._build_sparse_bm25(stats, ids)
        self._ids, self._stats = ids, stats
        self._matrix, self._kp_array, self._course_array = matrix, kp_array, course_array

    @staticmethod
    def _build_sparse_bm25(stats: dict, doc_ids: list[str]) -> None:
        """稀疏矩阵和倒排表二选一。纯 Python 逐条打分，不需要额外的候选表。"""
        if _np is None or not doc_ids:
            return
        sparse = _sparse_module() if stats["avgdl"] > 0 else None
        if sparse is not None:
            build_sparse(stats, _np, sparse)
            return
        postings: dict[str, list[int]] = {}
        for i, cid in enumerate(doc_ids):
            for gram in stats["counts"][cid]:
                postings.setdefault(gram, []).append(i)
        stats["gram_docs"] = postings

    def _effective_threshold(self, threshold: float) -> float:
        if self.mode != "hash-bigram":
            return threshold
        if threshold <= 0:
            return 0.0
        # 保留调用方阈值的相对高低，同时承认字面分数量纲更低
        return max(_HASH_THRESHOLD_FLOOR, threshold * _HASH_THRESHOLD_RATIO)

    def search(self, query: str, top_k: int | None = None,
               threshold: float | None = None, kp_id: str | None = None,
               course_id: int | None = None) -> list[Hit]:
        top_k = top_k or settings.rag_top_k
        threshold = settings.rag_score_threshold if threshold is None else threshold
        with self._lock:
            if not self._chunks:
                return []
            effective_threshold = self._effective_threshold(threshold)
            # 字典、矩阵和倒排表在同一把锁下取自同一版本，编码和打分在锁外完成。
            snapshot, vectors = self._chunks, self._vectors
            dim, mode, stats = self._dim, self.mode, self._stats
            matrix, ids = self._matrix, self._ids
            kp_array, course_array = self._kp_array, self._course_array
        if not _clean(query):
            return []
        query = retrieval_query(query)
        # 查询与建库必须使用同一种编码。安装 BGE 后，已有词法索引仍按原方式查询。
        if mode == "hash-bigram":
            qv = _hash_vector(query)
        else:
            query_vector, query_mode = embed_texts([query])
            if query_mode != mode:
                logger.warning("查询编码模式 %s 与索引 %s 不一致，返回空结果", query_mode, mode)
                return []
            qv = query_vector[0]
        if dim is not None and len(qv) != dim:
            logger.warning("查询向量维度 %s 与索引 %s 不一致，返回空结果", len(qv), dim)
            return []
        assert stats is not None  # 非空索引的缓存随切片一次发布。
        keywords = KeywordScores(query, stats)
        vector_weight = settings.rag_hybrid_vector if mode == "bge" else _HASH_VECTOR_WEIGHT
        # 保留未取整分数排序，避免四舍五入改变并列顺序。
        scores: list[tuple[float, str, float, float]] = []
        if _np is not None and matrix is not None and matrix.shape[0] == len(ids) and len(qv) == dim:
            qv_np = _np.asarray(qv, dtype=_np.float32)
            vec_all = _np.maximum(0.0, matrix @ qv_np).astype(_np.float64)
            kw_arr = keywords.array(_np, ids)
            finals = vector_weight * vec_all + (1.0 - vector_weight) * kw_arr
            # 阈值与 kp/课程过滤合成布尔掩码，一次向量化；只遍历真正入选的行
            mask = finals >= effective_threshold
            if kp_id:
                mask &= kp_array == kp_id
            if course_id is not None:
                mask &= course_array == course_id
            for raw_index in _np.nonzero(mask)[0]:
                i = int(raw_index)
                scores.append((float(finals[i]), ids[i], float(vec_all[i]), float(kw_arr[i])))
        else:
            # ---- 纯 Python 回退路径（无 numpy 环境，如 CI requirements-dev）----
            for chunk_id, chunk in snapshot.items():
                if kp_id and chunk.kp_id != kp_id:
                    continue
                if course_id is not None and chunk.course_id != course_id:
                    continue
                vec_score = max(0.0, _dot(qv, vectors[chunk_id]))
                kw_score = keywords.score(chunk_id)
                final = vector_weight * vec_score + (1 - vector_weight) * kw_score
                if final >= effective_threshold:
                    scores.append((final, chunk_id, vec_score, kw_score))
        scores.sort(key=lambda row: (-row[0], row[1]))
        return [Hit(snapshot[cid], round(score, 4), round(vec, 4), round(kw, 4))
                for score, cid, vec, kw in scores[:top_k]]

    def save(self, directory: str | Path | None = None) -> Path:
        path = Path(directory or settings.vector_index_dir).resolve()
        path.mkdir(parents=True, exist_ok=True)
        with _SAVE_LOCK:  # 串行化进程内 save，配合唯一临时名杜绝并发互相踩踏
            with self._lock:
                chunks = list(self._chunks.values())
                vectors = [self._vectors[chunk.chunk_id] for chunk in chunks]
                mode = self.mode
            # P1-4：持久化条数上限，防止反复 /embed 灌入撑爆磁盘
            if len(chunks) > MAX_INDEX_CHUNKS:
                logger.warning("持久化索引切片数 %s 超过上限 %s，仅写入前 %s 条",
                               len(chunks), MAX_INDEX_CHUNKS, MAX_INDEX_CHUNKS)
                chunks = chunks[:MAX_INDEX_CHUNKS]
                vectors = vectors[:MAX_INDEX_CHUNKS]
            # 最后发布正文和向量的校验值。中途断电或不同进程交错写入时，读端拒绝混用。
            meta = path / "meta.json"
            _atomic_write_text(meta, json.dumps({"writing": True}))
            chunk_data = json.dumps([chunk.__dict__ for chunk in chunks], ensure_ascii=False).encode("utf-8")
            _atomic_write_bytes(path / "chunks.json", chunk_data)
            if _np is not None:
                buffer = io.BytesIO()
                _np.save(buffer, _np.asarray(vectors, dtype=_np.float32))
                vector_data = buffer.getvalue()
                vector_name = "vectors.npy"
            else:
                vector_data = json.dumps(vectors).encode("utf-8")
                vector_name = "vectors.json"
            _atomic_write_bytes(path / vector_name, vector_data)
            _atomic_write_text(meta, json.dumps({
                "mode": mode, "vector_file": vector_name,
                "chunks_sha256": hashlib.sha256(chunk_data).hexdigest(),
                "vectors_sha256": hashlib.sha256(vector_data).hexdigest(),
            }))
        return path

    @classmethod
    def load(cls, directory: str | Path | None = None) -> "VectorIndex":
        global _INDEX_LOAD_ERROR
        path = Path(directory or settings.vector_index_dir).resolve()
        index = cls()
        chunks_file = path / "chunks.json"
        meta_file = path / "meta.json"
        if not chunks_file.exists() and not meta_file.exists():
            # 全新/空目录是合法状态，不算故障，/health 保持 UP
            _INDEX_LOAD_ERROR = None
            return index
        try:
            manifest = meta_file.read_bytes() if meta_file.exists() else None
            meta = json.loads(manifest) if manifest is not None else {}
            if meta.get("writing"):
                raise ValueError("索引写入未完成")
            # 旧版没有文件摘要。新版显式指定格式，防止读取上次落盘的另一种格式。
            vector_name = meta.get("vector_file")
            if vector_name is None:
                vector_name = "vectors.npy" if _np is not None and (path / "vectors.npy").exists() else "vectors.json"
            if vector_name not in ("vectors.npy", "vectors.json"):
                raise ValueError("索引向量文件名非法")
            chunk_data = chunks_file.read_bytes()
            vector_data = (path / vector_name).read_bytes()
            if manifest != (meta_file.read_bytes() if meta_file.exists() else None):
                raise ValueError("索引读取期间已发生更新")
            if "vector_file" in meta and (
                hashlib.sha256(chunk_data).hexdigest() != meta.get("chunks_sha256")
                or hashlib.sha256(vector_data).hexdigest() != meta.get("vectors_sha256")
            ):
                raise ValueError("索引正文和向量校验失败")
            chunks = [Chunk(**item) for item in json.loads(chunk_data)]
            if vector_name == "vectors.npy":
                if _np is None:
                    raise ValueError("当前环境无法读取 numpy 索引")
                vectors = _np.load(io.BytesIO(vector_data), allow_pickle=False).tolist()
            else:
                vectors = json.loads(vector_data)
            if len(chunks) != len(vectors):
                raise ValueError(f"切片数 {len(chunks)} 与向量数 {len(vectors)} 不一致")
            mode = meta.get("mode", "hash-bigram")
            index.add(chunks, vectors, mode)
            _INDEX_LOAD_ERROR = None
        except Exception as exc:
            # 不自动删用户数据；保留现场，让运维按日志重建索引；
            # 同时登记故障状态，供 /health 反映 DEGRADED（不再静默按空索引仍报 UP）
            _INDEX_LOAD_ERROR = f"{type(exc).__name__}: 向量索引加载失败"
            logger.error("向量索引加载失败（%s），按空索引启动；请重新 embed 重建：%s", path, exc)
        return index


def _atomic_write_text(path: Path, text: str) -> None:
    _atomic_write_bytes(path, text.encode("utf-8"))


def _atomic_write_bytes(path: Path, payload: bytes) -> None:
    # P1-2：临时文件名加 uuid4 唯一后缀，并发/多进程写不再互相踩踏固定 .tmp
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    tmp.write_bytes(payload)
    os.replace(tmp, path)


def get_index() -> VectorIndex:
    global _INDEX
    if _INDEX is None or _INDEX_LOAD_ERROR:
        with _INDEX_LOCK:
            if _INDEX is None or _INDEX_LOAD_ERROR:
                _INDEX = VectorIndex.load()
    return _INDEX


def get_index_status() -> bool:
    """供 /health 探测：索引加载是否健康（True=健康，False=DEGRADED）。

    先确保懒加载已执行（首次心跳即尝试 load），这样损坏/不完整的索引能通过
    DEGRADED 反映出来，而不是静默按空索引启动仍报 UP。全新空索引视为健康。
    """
    get_index()
    return _INDEX_LOAD_ERROR is None


def reset_index() -> None:
    """测试/重建用：清空进程内索引。"""
    global _INDEX
    with _INDEX_LOCK:
        _INDEX = None


def embed_document(kp_id: str, text: str, kp_name: str = "", course_id: int | None = None,
                   chapter_id: int | None = None, ref: str = "") -> tuple[int, str]:
    chunks = chunk_text(text, kp_id)
    if not chunks:
        return 0, "empty"
    enriched = [Chunk(c.chunk_id, c.kp_id, kp_name, course_id, chapter_id, ref, c.content)
                for c in chunks]
    vectors, mode = embed_texts([c.content for c in enriched])
    index = get_index()
    # 同步检查对象身份与加载结果，防止旧请求把恢复后的完整索引覆盖成单个知识点。
    with _INDEX_LOCK:
        if _INDEX_LOAD_ERROR or index is not _INDEX:
            raise ValueError("索引未完整加载或已被替换，请核对索引文件后重试")
        kept = index.add(enriched, vectors, mode)
        index.save()
        return kept, mode


def retrieve(query: str, top_k: int | None = None, threshold: float | None = None,
             kp_id: str | None = None, course_id: int | None = None) -> list[Hit]:
    return get_index().search(query, top_k=top_k, threshold=threshold,
                              kp_id=kp_id, course_id=course_id)
