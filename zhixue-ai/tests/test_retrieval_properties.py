"""切片还原、重建与检索隔离。只使用临时目录和本地构造的向量。"""
from itertools import permutations, product
from random import Random

import pytest
from pydantic import ValidationError

from app.config import settings
from app.schemas import RagEmbedRequest, RagMapProfile, RagMapRankRequest
from app.services import mapping_service as mapping
from app.services import vector_index as vi


@pytest.mark.parametrize("size", [-1, 0, 1, 2, 7, 10, 31, 80])
def test_chunk_overlap_is_lossless_even_at_invalid_limits(monkeypatch, size):
    # 7e20916 / fe6090e：比较无重叠分块和有重叠分块，同时从原文独立验证可逆性。
    monkeypatch.setattr(settings, "rag_chunk_size", size)
    rng = Random(231)
    for n in [0, 1, 9, 32, 100]:
        raw = "".join(rng.choices("abc_1。  \t\n！？", k=n))
        if n:
            raw += " SELECT a_b, 'x;y' FROM t WHERE id != 11;"
        base = [c.content for c in vi.chunk_text(raw, "K", overlap=0)]
        assert "".join(base) == " ".join(raw.split()), raw
        width = max(size, 1)
        assert all(0 < len(s) <= width for s in base)
        for overlap in (-1, 0, 1, width - 1, width, width+9):
            parts = vi.chunk_text(raw, "K", overlap=overlap)
            assert len(parts) == len(base)
            common = max(0, overlap) if overlap < width else width//10
            for i, part in enumerate(parts):
                prefix = base[i-1][-common:] if i and common else ""
                assert part.content == prefix + base[i], (size, overlap, raw, i)
                assert part.chunk_id == f"K#{i+1}"


def test_reembedding_replaces_every_old_chunk_and_failed_updates_are_atomic(tmp_path, monkeypatch):
    monkeypatch.setattr(vi, "_INDEX_LOAD_ERROR", None)
    index = vi.VectorIndex()
    for epoch, count in enumerate((7, 1, 4, 2, 5)):
        group = [vi.Chunk(f"K#{i}", "K", "", 1, 1, "", f"主码{epoch}版本{i}") for i in range(count)]
        vectors = [vi._hash_vector(c.content) for c in group]
        index.add(group, vectors, "hash-bigram")
        for bad, mode in ((vectors[:-1], "hash-bigram"), (vectors, "bge"),
                          (vectors[:-1] + [[0.0]], "hash-bigram")):
            with pytest.raises(ValueError):
                index.add(group, bad, mode)
        index.save(tmp_path)
        assert not list(tmp_path.glob("*.tmp*"))
        for current in (index, vi.VectorIndex.load(tmp_path)):
            found = current.search("主码", top_k=10, threshold=0)
            assert {hit.chunk for hit in found} == set(group), epoch


def test_filter_precedes_top_k_and_higher_threshold_never_adds_hits(monkeypatch):
    # 让无权命中的课程、知识点分数更高，排除先取前 K 再过滤。
    index = vi.VectorIndex()
    rows = [vi.Chunk(f"K{i}#1", f"K{i}", "", i//4, 1, "", "主键" + "定义"*i)
            for i in range(1, 12)]
    index.add(rows, [vi._hash_vector(c.content) for c in rows], "hash-bigram")
    monkeypatch.setattr(vi, "embed_texts", lambda _: pytest.fail("词法索引切换到了语义模型"))
    for course, k in product((1, 2), range(1, 5)):
        hits = index.search("主键定义", top_k=k, threshold=0, course_id=course)
        assert len(hits) == k and all(hit.chunk.course_id == course for hit in hits)
        for row in rows:
            found = index.search("主键定义", threshold=0, course_id=course, kp_id=row.kp_id, top_k=k)
            assert [h.chunk for h in found] == ([row] if row.course_id == course else [])
        for threshold in (.1, .35, .65, .99):
            selected = index.search("主键定义", top_k=k, threshold=threshold, course_id=course)
            assert selected == hits[:len(selected)]
            hits = selected


def test_corruption_is_reported_and_next_clean_load_recovers(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "vector_index_dir", str(tmp_path))
    monkeypatch.setattr(vi, "_INDEX", None)
    monkeypatch.setattr(vi, "_INDEX_LOAD_ERROR", None)
    index = vi.VectorIndex()
    index.add([vi.Chunk("K#1", "K", "", 1, 1, "", "数据")], [vi._hash_vector("数据")], "hash-bigram")
    for name in ["chunks.json", "meta.json", "vectors.npy" if vi._np is not None else "vectors.json"]:
        index.save(tmp_path)
        file = tmp_path / name
        for bad in (b"", b"{", b"\xff"):
            file.write_bytes(bad)
            vi.reset_index()
            assert not vi.get_index_status() and vi.get_index().size == 0, name
            assert file.read_bytes() == bad
            index.save(tmp_path)
            vi.reset_index()
            assert vi.get_index_status() and vi.get_index().size == 1


def test_profile_order_and_cache_never_mix_scores(monkeypatch):
    monkeypatch.setattr(mapping, "_PROFILE_CACHE_KEY", None)
    monkeypatch.setattr(mapping, "_PROFILE_CACHE_VECTORS", [])
    monkeypatch.setattr(mapping, "_PROFILE_CACHE_MODE", "unavailable")
    vectors = {"甲": [1., 0.], "乙": [0., 1.], "丙": [-1., 0.]}
    monkeypatch.setattr(vi, "embed_texts", lambda texts: ([vectors[t[0]] for t in texts], "bge"))
    for names, query in product(permutations(vectors), vectors):
        profiles = [RagMapProfile(kpId=f"K{i}", conceptText=name) for i, name in enumerate(names)]
        result = mapping.rank(query*5, profiles)
        expected = [{"kpId": f"K{i}", "score": 1 if name == query else 0 if "乙" in (name, query) else -1}
                    for i, name in enumerate(names)]
        assert result["mode"] == "bge" and result["scores"] == expected, (names, query)


def test_mapping_rejects_non_finite_or_incompatible_vectors(monkeypatch):
    profiles = [RagMapProfile(kpId="KP", name="概念")]
    for bad, position in product(([float("inf")], [float("-inf")], [float("nan")], [1., 0.]), (0, 1)):
        responses = [[1.], [1.]]
        responses[position] = bad
        monkeypatch.setattr(mapping, "_profile_vectors", lambda _: ([responses[0]], "bge"))
        monkeypatch.setattr(vi, "embed_texts", lambda _: ([responses[1]], "bge"))
        assert mapping.rank("查询", profiles) == {"mode": "unavailable", "scores": []}


def test_embedding_and_profile_budgets_include_separators_and_title_weights():
    for offset in (-2, -1, 0, 1, 2):
        if offset > 0:
            with pytest.raises(ValidationError):
                RagEmbedRequest(kpId="K", text="文"*(20000+offset))
        else:
            assert len(RagEmbedRequest(kpId="K", text="文"*(20000+offset)).text) == 20000+offset
        for name, mistake in product(("", "函数依赖"), (None, "误区")):
            profile = RagMapProfile(kpId="K", name=name, misconception=mistake)
            extra = len(mapping._profile_text(profile))
            profiles = [RagMapProfile(kpId=str(i), conceptText="文"*(19997-extra),
                                      name=name, misconception=mistake) for i in range(10)]
            profiles.append(RagMapProfile(kpId="last", conceptText="尾"*(27+offset)))
            assert sum(len(mapping._profile_text(p)) for p in profiles) == 200000 + offset
            if offset > 0:
                with pytest.raises(ValidationError):
                    RagMapRankRequest(text="查询测试文本", profiles=profiles)
            else:
                assert len(RagMapRankRequest(text="查询测试文本", profiles=profiles).profiles) == 11


@pytest.mark.parametrize("mode", ["sparse", "inverted", "python"])
def test_only_numpy_without_scipy_keeps_an_inverted_index(monkeypatch, mode):
    if mode == "python":
        monkeypatch.setattr(vi, "_np", None)
    elif vi._np is None:
        pytest.skip("需要 numpy")
    elif mode == "inverted":
        monkeypatch.setattr(vi, "_sparse_module", lambda: None)
    else:
        pytest.importorskip("scipy")
    index = vi.VectorIndex()
    rows = [vi.Chunk(str(i), str(i), "", 1, None, "", text)
            for i, text in enumerate(["事务的隔离性", "关系数据库", "事务的原子性"])]
    index.add(rows, [vi._hash_vector(row.content) for row in rows], "hash-bigram")
    assert bool(index._stats.get("gram_docs")) == (mode == "inverted")
    assert [h.chunk for h in index.search("事务的隔离性", threshold=0)][:1] == rows[:1]


@pytest.mark.parametrize("pure", [True, False])
def test_mutating_encoder_output_cannot_change_published_scores_or_saved_index(monkeypatch, tmp_path, pure):
    if pure:
        monkeypatch.setattr(vi, "_np", None)
    monkeypatch.setattr(vi, "embed_texts", lambda _: ([[1., 0.]], "bge"))
    chunk = vi.Chunk("K#1", "K", "", 1, None, "", "关系模型")
    vector = [1., 0.]
    index = vi.VectorIndex()
    index.add([chunk], [vector], "bge")
    expected = index.search("事务", threshold=0)
    assert expected[0].vector_score == 1
    vector[:] = [0., 1.]
    assert index.search("事务", threshold=0) == expected
    index.save(tmp_path)
    assert vi.VectorIndex.load(tmp_path).search("事务", threshold=0) == expected
