"""教材切片、词法编码和 BM25。词表按切片行序构建，不在这里加载模型或写索引。"""
from __future__ import annotations

import hashlib
import logging
import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass

from app.config import settings

logger = logging.getLogger(__name__)
_BM25_K1 = 1.2
_BM25_B = 0.75


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    kp_id: str
    kp_name: str
    course_id: int | None
    chapter_id: int | None
    ref: str
    content: str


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
    """按句切片，超长词才硬切。重叠只取上一段正文，不能把更早的前缀继续带入。"""
    size = int(size or settings.rag_chunk_size)
    if size <= 0:
        size = max(1, settings.rag_chunk_size)
    overlap = max(0, int(settings.rag_chunk_overlap if overlap is None else overlap))
    if overlap >= size:
        logger.warning("chunk overlap=%s 不小于 size=%s，已收敛为 size/10", overlap, size)
        overlap = size // 10
    clean = _clean(text)
    if not clean:
        return []
    pieces = (clean,) if len(clean) <= size else _sentence_parts(clean, size)
    chunks = []
    buf = ""
    for piece in pieces:
        if len(buf) + len(piece) > size:
            chunks.append(buf)
            buf = ""
        buf += piece
    chunks.append(buf)
    result = []
    prefix = ""
    for i, body in enumerate(chunks, 1):
        result.append(Chunk(f"{kp_id}#{i}", kp_id, "", None, None, "", prefix + body))
        if overlap:
            prefix = body[-overlap:]
    return result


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
    """二元组忽略符号，SQL 字段和数值条件按原文另计，避免丢失比较符。"""
    normalized = (text or "").lower()
    clean = "".join(ch for ch in normalized
                    if unicodedata.category(ch)[0] not in ("P", "Z", "S"))
    if len(clean) < 2:
        return {clean: 1} if clean else {}
    counts = Counter(clean[i:i+2] for i in range(len(clean)-1))
    # 字段和比较条件可以从同一位置开始，分别抽取才不会漏掉 unit_fee <= 3 的比较符。
    for pattern in (_SQL_IDENTIFIER, _SQL_CONDITION):
        for match in pattern.finditer(normalized):
            term = "sql:" + re.sub(r"\s+", "", match[0])
            counts[term] += 1
    return dict(counts)


def _idf(n: int, freq: int) -> float:
    return math.log(1 + (n - freq + 0.5) / (freq + 0.5))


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
        idf = _idf(doc_count, df.get(gram, 0))
        total += (idf * tf * (_BM25_K1 + 1)
                  / (tf + _BM25_K1 * (1 - _BM25_B + _BM25_B * dl / avgdl))
                  * (1 + math.log(qf)))
    return total


def corpus_stats(chunks: dict[str, Chunk]) -> dict:
    counts = {cid: _bigram_counts(chunk.content) for cid, chunk in chunks.items()}
    lengths = {cid: sum(doc.values()) for cid, doc in counts.items()}
    df = Counter(gram for doc in counts.values() for gram in doc)
    n = len(chunks)
    return {"counts": counts, "lengths": lengths, "df": df, "n": n,
            "avgdl": sum(lengths.values()) / n if n else 0.0, "sparse": None}


def build_sparse(stats: dict, np, sparse) -> None:
    """每种词只预存一份权重。矩阵行序和切片插入顺序一致，列按词排序。"""
    df, n = stats["df"], stats["n"]
    vocab = {term: i for i, term in enumerate(sorted(df))}
    rows, cols, values = [], [], []
    for row, (cid, doc) in enumerate(stats["counts"].items()):
        norm = _BM25_K1 * (1 - _BM25_B + _BM25_B * stats["lengths"][cid] / stats["avgdl"])
        for gram, tf in doc.items():
            rows.append(row)
            cols.append(vocab[gram])
            values.append(tf * (_BM25_K1 + 1) / (tf + norm))
    stats["sparse"] = sparse.csr_matrix((values, (rows, cols)), shape=(n, len(vocab)), dtype=np.float64)
    stats["vocab"] = vocab
    stats["idf"] = np.asarray([_idf(n, df[g]) for g in vocab], dtype=np.float64)


class KeywordScores:
    """同一查询只算一次自评分。纯 Python 可在过滤课程后逐条求值。"""

    def __init__(self, query: str, stats: dict):
        self.stats = stats
        self.counts = _bigram_counts(query)
        self.scale = _bm25(self.counts, self.counts, stats["df"], stats["n"], 1.0, 1) or 1.0

    def score(self, cid: str) -> float:
        s = self.stats
        raw = _bm25(self.counts, s["counts"][cid], s["df"], s["n"], s["avgdl"], s["lengths"][cid])
        return min(1.0, raw / self.scale)

    def array(self, np, ids: list[str]):
        stats = self.stats
        matrix = stats["sparse"]
        if matrix is not None:
            query = np.zeros(matrix.shape[1], dtype=np.float64)
            for gram, qf in self.counts.items():
                pos = stats["vocab"].get(gram)
                if pos is not None:
                    query[pos] = stats["idf"][pos] * (1.0 + math.log(qf))
            return np.minimum(1.0, (matrix @ query) / self.scale)
        scores = np.zeros(len(ids), dtype=np.float64)
        postings = stats["gram_docs"]
        for i in {i for gram in self.counts for i in postings.get(gram, ())}:
            scores[i] = self.score(ids[i])
        return scores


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
