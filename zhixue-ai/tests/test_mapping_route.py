"""BGE 知识点排序内部路由测试。"""
from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import settings
from app.main import app
from app.routers import rag as rag_router
from app.schemas import RagMapProfile, RagMapRankRequest
from app.services import mapping_service


def setup_function():
    mapping_service._PROFILE_CACHE_KEY = None
    mapping_service._PROFILE_CACHE_VECTORS = ()
    mapping_service._PROFILE_CACHE_MODE = "unavailable"


def test_map_rank_returns_bge_scores_for_supplied_profiles(monkeypatch):
    monkeypatch.setattr(settings, "internal_token", "test-internal-token")
    monkeypatch.setattr(
        rag_router,
        "mapping_service",
        SimpleNamespace(
            rank=lambda text, profiles, trace_id: {
                "mode": "bge",
                "scores": [
                    {"kpId": profiles[0].kpId, "score": 0.81},
                    {"kpId": profiles[1].kpId, "score": 0.22},
                ],
            }
        ),
        raising=False,
    )
    payload = {
        "text": "关系模型的选项内容",
        "profiles": [
            {
                "kpId": "KP0201",
                "name": "关系模型",
                "conceptText": "关系模型用二维表描述数据。",
                "misconception": "把关系模型和关系代数混淆。",
            },
            {
                "kpId": "KP0202",
                "name": "关系代数",
                "conceptText": "关系代数用运算表达查询。",
                "misconception": "把选择和投影混淆。",
            },
        ],
    }

    with TestClient(app) as client:
        response = client.post(
            "/api/rag/map-rank",
            headers={"X-Internal-Token": "test-internal-token"},
            json=payload,
        )

    assert response.status_code == 200
    assert response.json() == {
        "mode": "bge",
        "scores": [
            {"kpId": "KP0201", "score": 0.81},
            {"kpId": "KP0202", "score": 0.22},
        ],
    }


def test_map_rank_forwards_trace_id_to_mapping_service(monkeypatch):
    monkeypatch.setattr(settings, "internal_token", "test-internal-token")
    received = {}

    def rank(text, profiles, trace_id):
        received["trace_id"] = trace_id
        return {"mode": "bge", "scores": [{"kpId": profiles[0].kpId, "score": 0.7}]}

    monkeypatch.setattr(rag_router, "mapping_service", SimpleNamespace(rank=rank))
    payload = {
        "text": "关系模型的选项内容",
        "profiles": [{"kpId": "KP0201", "name": "关系模型"}],
    }

    with TestClient(app) as client:
        response = client.post(
            "/api/rag/map-rank",
            headers={"X-Internal-Token": "test-internal-token", "X-Trace-Id": "trace-map-001"},
            json=payload,
        )

    assert response.status_code == 200
    assert received["trace_id"] == "trace-map-001"


def test_map_rank_rejects_missing_or_invalid_internal_token(monkeypatch):
    monkeypatch.setattr(settings, "internal_token", "test-internal-token")
    payload = {
        "text": "关系模型的选项内容",
        "profiles": [{"kpId": "KP0201", "name": "关系模型"}],
    }

    with TestClient(app) as client:
        missing = client.post("/api/rag/map-rank", json=payload)
        invalid = client.post(
            "/api/rag/map-rank",
            headers={"X-Internal-Token": "wrong-token"},
            json=payload,
        )

    assert missing.status_code == 401
    assert invalid.status_code == 401


def test_mapping_rank_caches_profiles_and_returns_bge_cosines(monkeypatch):
    profiles = [
        RagMapProfile(kpId="KP0201", name="关系模型",
                      conceptText="关系模型概念", misconception="常见误区"),
        RagMapProfile(kpId="KP0202", name="关系代数",
                      conceptText="关系代数概念", misconception=None),
    ]
    expected_docs = [
        "关系模型概念 关系模型 关系模型 关系模型 常见误区",
        "关系代数概念 关系代数 关系代数 关系代数",
    ]
    calls = []

    def fake_embed_texts(texts):
        items = list(texts)
        calls.append(items)
        if items == expected_docs:
            return [[1.0, 0.0], [0.0, 1.0]], "bge"
        if items == ["题干一"]:
            return [[0.8, 0.6]], "bge"
        if items == ["题干二"]:
            return [[0.0, 1.0]], "bge"
        raise AssertionError(f"意外的编码输入：{items}")

    monkeypatch.setattr(mapping_service.vector_index, "embed_texts", fake_embed_texts)

    first = mapping_service.rank("题干一", profiles)
    second = mapping_service.rank("题干二", profiles)

    assert first["mode"] == "bge"
    assert first["scores"] == [
        {"kpId": "KP0201", "score": 0.8},
        {"kpId": "KP0202", "score": 0.6},
    ]
    assert second["scores"] == [
        {"kpId": "KP0201", "score": 0.0},
        {"kpId": "KP0202", "score": 1.0},
    ]
    assert calls.count(expected_docs) == 1


def test_warm_rank_checks_only_query_and_final_scores(monkeypatch):
    """画像验证应只发生在缓存写入时，每道新题仍校验自身向量。"""
    profiles = [RagMapProfile(kpId=f"K{i}", name=f"知识点{i}") for i in range(8)]
    vector = [0.125] * 64
    calls = []

    def encode(texts):
        rows = list(texts)
        calls.append(len(rows))
        return [vector.copy() for _ in rows], "bge"

    monkeypatch.setattr(mapping_service.vector_index, "embed_texts", encode)
    expected = mapping_service.rank("第一次", profiles)
    checked = []
    import math
    monkeypatch.setattr(mapping_service, "math", SimpleNamespace(
        fsum=math.fsum, isfinite=lambda x: checked.append(x) is None and math.isfinite(x)))
    assert mapping_service.rank("另一题", profiles) == expected
    assert calls == [8, 1, 1]
    assert len(checked) == len(vector) + len(profiles)
    for attr in ("name", "conceptText", "misconception"):
        setattr(profiles[0], attr, "变化")
        mapping_service.rank("另一题", profiles)
        assert calls[-2:] == [8, 1]
    reversed_scores = mapping_service.rank("另一题", profiles[::-1])["scores"]
    assert [r["kpId"] for r in reversed_scores] == [p.kpId for p in profiles[::-1]]
    assert calls.count(8) == 5


def test_mapping_rank_marks_mixed_embedding_modes_unavailable(monkeypatch):
    profiles = [RagMapProfile(kpId="KP0201", name="关系模型")]
    modes = iter((( [[1.0, 0.0]], "bge"), ([[1.0, 0.0]], "hash-bigram")))
    monkeypatch.setattr(mapping_service.vector_index, "embed_texts", lambda texts: next(modes))

    result = mapping_service.rank("关系模型题干", profiles)

    assert result == {"mode": "unavailable", "scores": []}


def test_mapping_rank_clamps_floating_point_cosine_to_response_range(monkeypatch):
    profiles = [RagMapProfile(kpId="KP0201", name="关系模型")]
    vectors = iter((([[1.00000001, 0.0]], "bge"), ([[1.00000001, 0.0]], "bge")))
    monkeypatch.setattr(mapping_service.vector_index, "embed_texts", lambda texts: next(vectors))

    result = mapping_service.rank("关系模型题干文本", profiles)

    assert result["scores"][0]["score"] == 1.0


def test_mapping_rank_request_rejects_duplicate_kp_ids():
    profile = {"kpId": "KP0201", "name": "关系模型"}
    try:
        RagMapRankRequest.model_validate({"text": "足够长的题干文本", "profiles": [profile, profile]})
        raise AssertionError("重复知识点编号必须拒绝")
    except ValidationError:
        pass


def test_mapping_rank_request_rejects_oversized_total_profile_text():
    profiles = [
        {
            "kpId": f"KP{index:04d}",
            "conceptText": "知" * 20_000,
        }
        for index in range(1, 12)
    ]

    try:
        RagMapRankRequest.model_validate({"text": "足够长的题干文本", "profiles": profiles})
        raise AssertionError("画像总字符数超过预算时必须拒绝")
    except ValidationError:
        pass


def test_mapping_rank_request_accepts_exact_profile_text_budget():
    profiles = [
        {
            "kpId": f"KP{index:04d}",
            "conceptText": "知" * 20_000,
        }
        for index in range(1, 11)
    ]
    profiles[0]["name"] = "名"
    profiles[0]["conceptText"] = "知" * 19_965
    profiles[0]["misconception"] = "错"

    request = RagMapRankRequest.model_validate({"text": "足够长的题干文本", "profiles": profiles})

    assert len(request.profiles) == 10


def test_mapping_rank_request_rejects_profile_text_one_character_over_budget():
    profiles = [
        {
            "kpId": f"KP{index:04d}",
            "conceptText": "知" * 20_000,
        }
        for index in range(1, 11)
    ]
    profiles[0]["name"] = "名"
    profiles[0]["conceptText"] = "知" * 19_966
    profiles[0]["misconception"] = "错"

    with pytest.raises(ValidationError):
        RagMapRankRequest.model_validate({"text": "足够长的题干文本", "profiles": profiles})


@pytest.mark.parametrize(
    ("profile_vectors", "query_vectors"),
    [
        ([[float("inf"), float("-inf")]], [[1.0, 1.0]]),
        ([[float("nan"), 0.0]], [[1.0, 1.0]]),
        ([[1.0, 1.0]], [[float("inf"), float("-inf")]]),
    ],
)
def test_mapping_rank_returns_unavailable_for_non_finite_embedding_values(
    monkeypatch, profile_vectors, query_vectors
):
    results = iter(((profile_vectors, "bge"), (query_vectors, "bge")))
    monkeypatch.setattr(
        mapping_service.vector_index, "embed_texts", lambda texts: next(results)
    )
    profiles = [RagMapProfile(kpId="KP0201", name="关系模型")]

    result = mapping_service.rank("关系模型题干文本", profiles)

    assert result == {"mode": "unavailable", "scores": []}


def test_mapping_rank_sanitizes_trace_id_before_logging(monkeypatch, caplog):
    monkeypatch.setattr(
        mapping_service.vector_index,
        "embed_texts",
        lambda texts: ([[1.0, 0.0]], "hash-bigram"),
    )
    profiles = [RagMapProfile(kpId="KP0201", name="关系模型")]
    trace_id = "trace\t\n#中文-abc" + "x" * 80

    with caplog.at_level(logging.WARNING, logger="app.services.mapping_service"):
        result = mapping_service.rank("关系模型题干文本", profiles, trace_id)

    expected_trace_id = "trace-abc" + "x" * 55
    assert result["mode"] == "hash-bigram"
    assert f"traceId={expected_trace_id}" in caplog.text
    assert "中文" not in caplog.text


@pytest.mark.parametrize("broken, mode", [
    ([[0.2]], "hash-bigram"), ([[float("nan")]], "bge"), ([], "bge"),
    ([[0.0]], "bge"), ([[1.0, 0.0]], "bge"),
])
def test_first_embedding_failure_does_not_poison_next_match(monkeypatch, broken, mode):
    profiles = [RagMapProfile(kpId="KP01", name="主码", conceptText="唯一")]
    replies = iter([(broken, mode), ([[1.0]], "bge"), ([[1.0]], "bge"), ([[1.0]], "bge")])
    monkeypatch.setattr(mapping_service.vector_index, "embed_texts", lambda _: next(replies))
    assert not mapping_service.rank("第一次匹配", profiles)["scores"]
    assert mapping_service.rank("第二次匹配", profiles)["scores"] == [{"kpId": "KP01", "score": 1.0}]
