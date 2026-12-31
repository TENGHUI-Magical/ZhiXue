"""轻量 RAG 向量索引：numpy 优先，缺 numpy/模型时退回纯 Python 字符 n-gram。

设计口径（docs/05 §4）：
- 切片 300—500 字、重叠 50，chunkId = kpId#序号；
- 混合分 = w * cosine + (1-w) * BM25_归一；关键词通道从字符 bigram Jaccard
  升级为 BM25（词频饱和 + 文档长度归一），用查询自评分把 BM25 压回 0—1；
- w 按模式取值：bge 语义向量为主（0.7）；hash 词法模式下向量是随机投影近似，
  取 0.15、以 BM25 为主。60 题检索评测（tools/eval_retrieval.py，真实种子数据）：
  recall@5 70.0%→88.3%，top-5 含 gold 58.3%→78.3%，过阈但 gold 不在 32.7%→11.3%；
- topK 默认 5，阈值 0.35；hash 模式按比例换算，下限 0.10（评测扫描的最优点）；
- 不引入 Chroma/Milvus；200 条量级直接矩阵点积。numpy 可用时单次 GEMV 算余弦；
  BM25 优先走预计算的 CSR 稀疏矩阵（scipy 可选），无 scipy 回退倒排候选 + Python
  打分，无 numpy 回退逐文档循环——三条路径数学等价（排序/分数一致）。
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import math
import os
import re
import threading
import unicodedata
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from app.config import settings
from app.services.retrieval_query import retrieval_query

logger = logging.getLogger(__name__)

try:  # CI 的 requirements-dev 不装 numpy，必须允许无 numpy 运行
    import numpy as _np
except Exception:  # pragma: no cover - 环境分支
    _np = None

_SPARSE_MODULE = None  # 惰性探测 scipy.sparse：None=未探测，False=不可用


def _sparse_module():
    """懒加载 scipy.sparse（缺失时返回 None，BM25 回退逐候选 Python 打分）。

    不在模块顶层 import：scipy 首次导入约数百毫秒，只有建索引时才需要。
    """
    global _SPARSE_MODULE
    if _SPARSE_MODULE is None:
        try:
            from scipy import sparse as module
        except Exception:  # pragma: no cover - 环境分支
            _SPARSE_MODULE = False
        else:
            _SPARSE_MODULE = module
    return _SPARSE_MODULE or None

# 无 bge 时关键词通道分数量纲与余弦不同；用比例+下限换算，而不是把调用方阈值直接压成 0.05。
# 下限 0.10 来自 60 题阈值扫描：该点 gold 命中 85.0%，过阈但 gold 不在仅 3.8%。
_HASH_THRESHOLD_RATIO = 0.25
_HASH_THRESHOLD_FLOOR = 0.10

# hash 模式下余弦是随机投影近似，噪声大于 BM25；60 题评测中 0.15 取得 recall@5 最高
_HASH_VECTOR_WEIGHT = 0.15
_BM25_K1 = 1.2
_BM25_B = 0.75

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
class Chunk:
    chunk_id: str
    kp_id: str
    kp_name: str
    course_id: int | None
    chapter_id: int | None
    ref: str
    content: str


@dataclass(frozen=True)
class Hit:
    chunk: Chunk
    score: float
    vector_score: float
    keyword_score: float


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


# SQL 字面量中的分号和 != 里的感叹号都不表示句末。双写引号属于同一字面量。
_TEXT_TOKEN = re.compile(
    r"""'(?:''|[^'])*'|"(?:""|[^"])*"|[A-Za-z_][A-Za-z_0-9]*|\d+(?:\.\d+)?|!=|<>|>=|<=|."""
)


def _sentence_parts(text: str, size: int):
    """短句整体交给后续拼接。长句优先沿词边界分开，超长单词才硬切。"""
    start = 0
    for token in _TEXT_TOKEN.finditer(text):
        if token.end() - start > size and token.start() > start:
            yield text[start:token.start()]
            start = token.start()
        while token.end() - start > size:
            yield text[start:start + size]
            start += size
        if token.group() in "。！？!?；;":
            yield text[start:token.end()]
            start = token.end()
    if start < len(text):
        yield text[start:]


def chunk_text(text: str, kp_id: str, size: int | None = None,
               overlap: int | None = None) -> list[Chunk]:
    """按段落/句子切分，目标 size 字、重叠 overlap 字；不足一段则保留一段。

    overlap 必须小于 size；配置写反时收敛到 size/10，避免步长退化为 1 造成切片爆炸。
    """
    size = int(size or settings.rag_chunk_size)
    overlap = int(overlap if overlap is not None else settings.rag_chunk_overlap)
    if size <= 0:
        # 配置写 0/负数时若继续用 settings 原值仍会 <=0，切片步长退化为 0 → 死循环
        size = max(1, settings.rag_chunk_size)
    if overlap < 0:
        overlap = 0
    if overlap >= size:
        logger.warning("chunk overlap=%s 不小于 size=%s，已收敛为 size/10", overlap, size)
        overlap = max(0, size // 10)
    clean = _clean(text)
    if not clean:
        return []
    if len(clean) <= size:
        return [Chunk(f"{kp_id}#1", kp_id, "", None, None, "", clean)]

    # 保留句间空格，去掉重叠后可以逐字还原规范化文本。
    chunks: list[str] = []
    buf = ""
    for piece in _sentence_parts(clean, size):
        if len(buf) + len(piece) <= size:
            buf += piece
        else:
            if buf:
                chunks.append(buf)
            buf = piece
    if buf:
        chunks.append(buf)

    # 简单重叠：把上一段尾部拼到下一段头部；不截断当前段，否则每段尾部会丢字
    if overlap > 0 and len(chunks) > 1:
        overlapped = [chunks[0]]
        for prev, cur in zip(chunks, chunks[1:]):
            overlapped.append(prev[-overlap:] + cur)
        chunks = overlapped
    return [Chunk(f"{kp_id}#{i + 1}", kp_id, "", None, None, "", content)
            for i, content in enumerate(chunks)]


def _bigrams(text: str) -> set[str]:
    clean = _clean(text)
    if len(clean) < 2:
        return {clean} if clean else set()
    return {clean[i:i + 2] for i in range(len(clean) - 1)}


def char_bigram_jaccard(a: str, b: str) -> float:
    """中文无需分词的字符 bigram Jaccard，返回 0—1。"""
    left, right = _bigrams(a), _bigrams(b)
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


_SQL_IDENTIFIER = re.compile(r"\b[a-z]\w{0,62}_\w{1,63}\b", re.ASCII)
_SQL_CONDITION = re.compile(
    r"\b[a-z_]\w{0,63}\s*(?:>=|<=|!=|<>|[<>=])\s*-?\d+(?:\.\d+)?(?![\w.])", re.ASCII,
)


def _bigram_counts(text: str) -> dict[str, int]:
    """BM25 保留字符二元组，额外索引有下划线的标识符和数值条件。

    保留标点会让「，」「（」这类高频符号进入词表、稀释实词权重；
    60 题评测中去标点把 recall@5 从 85.0% 提到 90.0%。
    """
    clean = "".join(ch for ch in (text or "").lower()
                    if unicodedata.category(ch)[0] not in ("P", "Z", "S"))
    if len(clean) < 2:
        return {clean: 1} if clean else {}
    counts: dict[str, int] = {}
    for i in range(len(clean) - 1):
        gram = clean[i:i + 2]
        counts[gram] = counts.get(gram, 0) + 1
    # 字段和比较条件可以从同一位置开始，分别抽取才不会漏掉 unit_fee <= 3 的比较符。
    for pattern in (_SQL_IDENTIFIER, _SQL_CONDITION):
        for match in pattern.finditer(text.lower()):
            term = "sql:" + re.sub(r"\s+", "", match[0])
            counts[term] = counts.get(term, 0) + 1
    return counts


def _bm25(query: dict[str, int], doc: dict[str, int], df: dict[str, int],
          doc_count: int, avgdl: float, dl: int) -> float:
    """字符二元组 BM25：tf 饱和 + 文档长度归一，比 Jaccard 更抗长文档稀释。"""
    if not query or not doc or doc_count <= 0 or avgdl <= 0:
        return 0.0
    total = 0.0
    for gram, qf in query.items():
        tf = doc.get(gram, 0)
        if not tf:
            continue
        idf = math.log(1 + (doc_count - df.get(gram, 0) + 0.5) / (df.get(gram, 0) + 0.5))
        total += (idf * tf * (_BM25_K1 + 1)
                  / (tf + _BM25_K1 * (1 - _BM25_B + _BM25_B * dl / avgdl))
                  * (1 + math.log(qf)))
    return total


def _bm25_self(query: dict[str, int], df: dict[str, int], doc_count: int) -> float:
    """查询对自身的 BM25，用作归一化参考；比值个别情况下会 >1，最终 min(1, …) 截断，排序不变。"""
    if not query or doc_count <= 0:
        return 0.0
    total = 0.0
    for gram, qf in query.items():
        idf = math.log(1 + (doc_count - df.get(gram, 0) + 0.5) / (df.get(gram, 0) + 0.5))
        total += idf * qf * (_BM25_K1 + 1) / (qf + _BM25_K1) * (1 + math.log(qf))
    return total


def _hash_vector(text: str, dim: int = 256) -> list[float]:
    """确定性字符 n-gram 向量：同一文本永远同一向量，L2 归一化。"""
    vector = [0.0] * dim
    tokens = _bigrams(text)
    if not tokens:
        return vector
    for token in tokens:
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
        index = int.from_bytes(digest[:4], "big") % dim
        sign = 1.0 if digest[4] & 1 else -1.0
        vector[index] += sign
    norm = math.sqrt(sum(v * v for v in vector))
    if norm == 0:
        return vector
    return [v / norm for v in vector]


def _model_cache_roots() -> list[Path]:
    """返回 Hugging Face 常见缓存根目录，兼容新旧目录布局。"""
    roots: list[Path] = []
    for variable in ("HUGGINGFACE_HUB_CACHE", "HF_HUB_CACHE", "TRANSFORMERS_CACHE"):
        value = os.environ.get(variable)
        if value:
            roots.append(Path(value).expanduser())
    hf_home = Path(os.environ.get("HF_HOME", str(Path.home() / ".cache" / "huggingface")))
    roots.extend((hf_home / "hub", hf_home))
    default_home = Path.home() / ".cache" / "huggingface"
    roots.extend((default_home / "hub", default_home))
    # 保留顺序，同时避免同一目录被多次扫描。
    return list(dict.fromkeys(root.resolve() for root in roots))


def _resolve_local_model_path(model: str | None = None, revision: str | None = None) -> Path | None:
    """定位已下载的本地模型，不触发网络访问。

    Transformers 新版通常使用 ``<cache>/hub/models--...``，旧版和部分离线
    安装则使用 ``<cache>/models--...``。两个布局都要能被识别，否则 BGE 会在
    模型已存在时静默退回 hash-bigram。
    """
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
            # 生产/复现实验优先使用锁定 commit；缺失时明确降级，不静默切到更新快照。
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
        # BM25 语料统计：add() 是唯一写入口，写完整体重建，避免增量失效
        self._stats: dict | None = None
        # numpy 快路径缓存（add() 时与 _stats 一起重建）：
        # _matrix: (N, d) float32 堆叠矩阵，查询时一次 GEMV 替代逐文档 np.asarray+_dot；
        # _ids: 与矩阵行对齐的 chunk_id 列表；
        # _positions: chunk_id → 行号（查询侧倒排回填用，避免每次重建 O(N) 字典）；
        # _kp_array/_course_array: 过滤条件的对齐数组，布尔掩码一次向量化完成
        self._matrix = None
        self._ids: list[str] = []
        self._positions: dict[str, int] = {}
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
            target_dim = self._dim
            for vector in vectors:
                if target_dim is None:
                    target_dim = len(vector)
                elif len(vector) != target_dim:
                    raise ValueError(
                        f"向量维度不一致：索引 {target_dim}，本次 {len(vector)}；请清空索引后重建")
            # 同一知识点重复 embed 时先删旧切片，避免旧正文继续被检索/引用
            kp_ids = {chunk.kp_id for chunk in chunks}
            for chunk_id, existing in list(self._chunks.items()):
                if existing.kp_id in kp_ids:
                    self._chunks.pop(chunk_id, None)
                    self._vectors.pop(chunk_id, None)
            for chunk, vector in zip(chunks, vectors):
                self._chunks[chunk.chunk_id] = chunk
                self._vectors[chunk.chunk_id] = vector
            # P1-4：条数上限，防止 /embed 反复灌入撑爆内存与磁盘
            if len(self._chunks) > MAX_INDEX_CHUNKS:
                total = len(self._chunks)
                keep = list(self._chunks)[:MAX_INDEX_CHUNKS]
                self._chunks = {cid: self._chunks[cid] for cid in keep}
                self._vectors = {cid: self._vectors[cid] for cid in keep}
                logger.warning("索引切片数 %s 超过上限 %s，已截断为前 %s 条",
                               total, MAX_INDEX_CHUNKS, MAX_INDEX_CHUNKS)
            self._dim = target_dim
            self.mode = mode
            self._rebuild_stats()
            return len({c.chunk_id for c in chunks if c.chunk_id in self._chunks})

    def _rebuild_stats(self) -> None:
        """重建 BM25 统计与 numpy 矩阵缓存；调用方必须已持有 self._lock。"""
        counts: dict[str, dict[str, int]] = {}
        lengths: dict[str, int] = {}
        df: dict[str, int] = {}
        gram_docs: dict[str, set[str]] = {}  # 倒排：gram → 含该 gram 的 chunk_id 集
        for chunk_id, chunk in self._chunks.items():
            doc = _bigram_counts(chunk.content)
            counts[chunk_id] = doc
            lengths[chunk_id] = sum(doc.values())
            for gram in doc:
                df[gram] = df.get(gram, 0) + 1
                gram_docs.setdefault(gram, set()).add(chunk_id)
        total = sum(lengths.values())
        avgdl = total / len(lengths) if lengths else 0.0
        self._stats = {
            "counts": counts,
            "lengths": lengths,
            "df": df,
            "avgdl": avgdl,
            "n": len(lengths),
            "gram_docs": gram_docs,
            "sparse": None,
            "vocab": None,
            "idf": None,
        }
        self._ids = list(self._chunks.keys())
        self._positions = {cid: i for i, cid in enumerate(self._ids)}
        if _np is not None and self._ids:
            # 堆叠矩阵：连续 float32 内存，查询侧一次 GEMV 算全部余弦点积
            self._matrix = _np.asarray(
                [self._vectors[cid] for cid in self._ids], dtype=_np.float32)
            # 过滤字段对齐数组：kp 用 object 数组存字符串，course 用 int64（None→-1）
            self._kp_array = _np.asarray(
                [self._chunks[cid].kp_id for cid in self._ids], dtype=object)
            self._course_array = _np.asarray(
                [-1 if self._chunks[cid].course_id is None else self._chunks[cid].course_id
                 for cid in self._ids], dtype=_np.int64)
        else:
            self._matrix = None
            self._kp_array = None
            self._course_array = None
        self._build_sparse_bm25(counts, lengths, df, avgdl)

    def _build_sparse_bm25(self, counts: dict[str, dict[str, int]],
                           lengths: dict[str, int], df: dict[str, int],
                           avgdl: float) -> None:
        """把 BM25 预计算成稀疏矩阵：score = A·u，u_g = idf_g·(1+log qf_g)。

        A[d,g] = tf_dg(k1+1) / (tf_dg + k1(1-b+b·dl_d/avgdl))，
        文档长度归一在矩阵元素里一次算完；查询侧只做一次 CSR·向量乘法。
        数学上与 `_bm25` 逐项求和等价（仅浮点累加顺序不同）。
        """
        stats = self._stats
        if stats is None or _np is None or not counts or avgdl <= 0:
            return
        sparse = _sparse_module()
        if sparse is None:
            return
        vocab = sorted(df)
        vocab_index = {gram: i for i, gram in enumerate(vocab)}
        rows: list[int] = []
        cols: list[int] = []
        values: list[float] = []
        doc_ids = self._ids
        for row, chunk_id in enumerate(doc_ids):
            doc = counts.get(chunk_id) or {}
            dl = lengths.get(chunk_id, 0)
            norm = _BM25_K1 * (1 - _BM25_B + _BM25_B * dl / avgdl)
            for gram, tf in doc.items():
                rows.append(row)
                cols.append(vocab_index[gram])
                values.append(tf * (_BM25_K1 + 1) / (tf + norm))
        matrix = sparse.csr_matrix(
            (values, (rows, cols)), shape=(len(doc_ids), len(vocab)), dtype=_np.float64)
        n = len(doc_ids)
        idf = _np.asarray(
            [math.log(1 + (n - df[gram] + 0.5) / (df[gram] + 0.5)) for gram in vocab],
            dtype=_np.float64)
        stats.update({"sparse": matrix, "vocab": vocab_index, "idf": idf})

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
            # 更新会替换矩阵与统计对象，但在原字典上增删正文和向量。锁内固定同一次读取。
            snapshot = self._chunks.copy()
            vectors = self._vectors.copy() if self._matrix is None or _np is None else {}
            dim = self._dim
            stats = self._stats
            mode = self.mode
            matrix = self._matrix
            ids = self._ids
            positions = self._positions
            kp_array = self._kp_array
            course_array = self._course_array
        if not _clean(query):
            return []
        query = retrieval_query(query)
        # 查询与建库必须使用同一种编码。安装 BGE 后，已有词法索引仍按原方式查询。
        if mode == "hash-bigram":
            qv = _hash_vector(_clean(query))
        else:
            query_vector, query_mode = embed_texts([query])
            if query_mode != mode:
                logger.warning("查询编码模式 %s 与索引 %s 不一致，返回空结果", query_mode, mode)
                return []
            qv = query_vector[0]
        if dim is not None and len(qv) != dim:
            logger.warning("查询向量维度 %s 与索引 %s 不一致，返回空结果", len(qv), dim)
            return []
        # BM25 归一到 0—1：除以查询自评分，保持排序不变、阈值可解释
        query_counts = _bigram_counts(query)
        self_score = 1.0
        if stats:
            self_score = _bm25_self(query_counts, stats["df"], stats["n"]) or 1.0
        # bge 语义为主；hash 是随机投影近似，改用 BM25 为主（60 题评测见模块 docstring）
        vector_weight = settings.rag_hybrid_vector if mode == "bge" else _HASH_VECTOR_WEIGHT
        hits: list[tuple[float, Hit]] = []
        if (_np is not None and matrix is not None
                and matrix.shape[0] == len(ids) and len(qv) == dim):
            # ---- numpy 快路径：向量通道一次 GEMV；BM25 走 CSR 或倒排候选 ----
            # CSR 可用时一次稀疏乘法算完全部文档；不可用时只对与查询有
            # bigram 重合的文档打分（零重合文档 kw_score=0，与原循环等价）。
            qv_np = _np.asarray(qv, dtype=_np.float32)
            vec_all = _np.maximum(0.0, matrix @ qv_np).astype(_np.float64)
            kw_arr = _np.zeros(len(ids), dtype=_np.float64)
            sparse_bm25 = stats.get("sparse") if stats else None
            if stats is not None and sparse_bm25 is not None:
                # 稀疏矩阵快路径：一次 CSR·向量乘法算完 N 篇文档的 BM25
                vocab = stats["vocab"]
                idf = stats["idf"]
                query_vec = _np.zeros(sparse_bm25.shape[1], dtype=_np.float64)
                for gram, qf in query_counts.items():
                    pos = vocab.get(gram)
                    if pos is not None:
                        query_vec[pos] = idf[pos] * (1.0 + math.log(qf))
                kw_arr = _np.minimum(1.0, (sparse_bm25 @ query_vec) / self_score)
            elif stats:
                candidates: set[str] = set()
                for gram in query_counts:
                    candidates.update(stats["gram_docs"].get(gram, ()))
                for cid in candidates:
                    pos = positions.get(cid)
                    if pos is None:
                        continue
                    bm25 = _bm25(query_counts, stats["counts"].get(cid, {}),
                                 stats["df"], stats["n"], stats["avgdl"],
                                 stats["lengths"].get(cid, 0))
                    kw_arr[pos] = min(1.0, bm25 / self_score)
            finals = vector_weight * vec_all + (1.0 - vector_weight) * kw_arr
            # 阈值与 kp/课程过滤合成布尔掩码，一次向量化；只遍历真正入选的行
            mask = finals >= effective_threshold
            if kp_id:
                mask &= kp_array == kp_id
            if course_id is not None:
                mask &= course_array == course_id
            for raw_index in _np.nonzero(mask)[0]:
                i = int(raw_index)
                cid = ids[i]
                chunk = snapshot[cid]
                # 排序用未取整分数，避免四舍五入制造并列、改变 top-k 顺序
                hits.append((float(finals[i]),
                             Hit(chunk, round(float(finals[i]), 4),
                                 round(float(vec_all[i]), 4),
                                 round(float(kw_arr[i]), 4))))
        else:
            # ---- 纯 Python 回退路径（无 numpy 环境，如 CI requirements-dev）----
            for chunk_id, chunk in snapshot.items():
                if kp_id and chunk.kp_id != kp_id:
                    continue
                if course_id is not None and chunk.course_id != course_id:
                    continue
                vector = vectors[chunk_id]
                vec_score = max(0.0, _dot(qv, vector))
                kw_score = 0.0
                if stats:
                    bm25 = _bm25(query_counts, stats["counts"].get(chunk_id, {}),
                                 stats["df"], stats["n"], stats["avgdl"],
                                 stats["lengths"].get(chunk_id, 0))
                    kw_score = min(1.0, bm25 / self_score)
                final = vector_weight * vec_score + (1 - vector_weight) * kw_score
                if final >= effective_threshold:
                    # 排序用未取整分数，避免四舍五入制造并列、改变 top-k 顺序
                    hits.append((final, Hit(chunk, round(final, 4),
                                            round(vec_score, 4), round(kw_score, 4))))
        hits.sort(key=lambda item: (-item[0], item[1].chunk.chunk_id))
        return [hit for _, hit in hits[:top_k]]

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
