"""讲解回归：按请求隔离复核依据，保留原有逐帧内容、时序和过滤边界。"""
import asyncio
import json
from unittest.mock import Mock

import pytest

from app.config import settings
from app.schemas import RagExplainRequest
from app.services import evidence_hint, rag_guard
from app.services import rag_service as rag
from app.services import vector_index


async def _packets(*parts):
    for part in parts:
        yield part


@pytest.mark.parametrize("reason", ["prompt", "sleep"])
def test_local_card_needs_no_remote_preparation_or_pacing(monkeypatch, reason):
    monkeypatch.setattr(settings, "deepseek_api_key", "")
    monkeypatch.setattr(settings, "glm_api_key", "")
    monkeypatch.setattr(vector_index, "retrieve", lambda *_: [])
    if reason == "prompt":
        monkeypatch.setattr(rag, "_prompt", Mock(side_effect=AssertionError("本地卡不需要远端提示词")))
    else:
        original = asyncio.sleep

        async def no_delay(seconds):
            assert seconds == 0, "本地卡已完整生成，末帧无需额外等待"
            await original(seconds)

        monkeypatch.setattr(asyncio, "sleep", no_delay)
    req = RagExplainRequest(kpId="KP0201", kpName="关系模型", conceptText="数据结构", textbookPage="P12")

    async def collect():
        return [frame async for frame in rag.stream_explain(req)]

    frames = asyncio.run(collect())
    assert [line.splitlines()[0] for line in frames] == [
        "event: meta", "event: degraded", "event: chunk", "event: done"
    ]
    assert json.loads(frames[2].split("data: ", 1)[1])["content"] == rag._template_chunks(req)[0]
    assert json.loads(frames[-1].split("data: ", 1)[1])["modelUsed"] == "local-template"


def test_pages_parsed_once_per_stream(monkeypatch):
    pages = Mock(wraps=rag_guard._pages)
    monkeypatch.setattr(rag_guard, "_pages", pages)

    async def run():
        stream = _packets("教材P12。教材P", "13。表 P2；答案为BD。", "参见第14页")
        return [s async for s in rag._guard_pages(stream, "P12-13", "DB")]

    assert asyncio.run(run()) == ["教材P12。", "教材P13。", "表 P2；", "参见教材相关章节"]
    pages.assert_called_once_with("P12-13")


def test_interleaved_streams_keep_independent_pages_and_answers():
    async def run():
        left = rag._guard_pages(_packets("P12。答案为B。", "答案为A。"), "P12", "A")
        right = rag._guard_pages(_packets("P12。答案为B。", "答案为A。"), "P13", "B")
        assert await anext(left) == "P12。"
        assert await anext(right) == "教材相关章节。"
        assert [s async for s in left] == ["答案为B。"]
        assert [s async for s in right] == ["答案为A。"]

    asyncio.run(run())


def test_overflow_and_tail_follow_same_filters():
    async def run():
        stream = _packets("答" + "词" * 4096, "答案是语义", "。教材P99。", "答案是语义")
        return [s async for s in rag._guard_pages(stream, "P5", "语义")]

    assert asyncio.run(run()) == ["答" + "词" * 4096, "教材相关章节。"]


def test_first_full_match_stops_scoring_but_never_preempts_requested_reference(monkeypatch):
    first = "关系模型由数据结构等要素组成。"
    later = "关系模型也可以用二维表描述。"
    req = RagExplainRequest(kpId="KP0201", questionText="关系模型", answerText="A",
                            conceptText=first + later)
    terms = Mock(wraps=evidence_hint._terms)
    monkeypatch.setattr(evidence_hint, "_terms", terms)
    assert evidence_hint.evidence(req) == first
    assert terms.call_count == 2  # 题干和首个满分句
    req.questionText = "定义2.1"
    req.conceptText = "教材给出定义2.1的相关说明。定义2.1 关系是笛卡尔积的子集。"
    assert evidence_hint.evidence(req) == "定义2.1 关系是笛卡尔积的子集。"
