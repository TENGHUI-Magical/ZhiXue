"""RAG 讲解服务：检索上下文 → 流式讲解（架构 2.1 节 /api/rag）。

讲解降级链：L1 DeepSeek（失败重试 1 次）→ L2 GLM → L3 本地模板（本文件）→ L4 由 Java 侧映射 60001。
L3 模板只使用 Java 传入的 conceptText/misconception/页码，保证来源可追溯、不断章取义。
路由层只负责 HTTP 外壳，SSE 编排与降级全部在本服务内完成。
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
import time
import uuid
from typing import AsyncIterator

import httpx
from fastapi.concurrency import run_in_threadpool

from app.config import settings
from app.services import evidence_hint
from app.schemas import RagExplainRequest
from app.services.compliance import compliance_check, compliance_detail

logger = logging.getLogger(__name__)

# Prompt 模板版本：随 _prompt() 结构变更递增，落 ai_generation_log.prompt_version（Git 可回溯）
PROMPT_VERSION = "v13"
PROMPT_TARGET_TOKENS = 3000
PROMPT_HARD_LIMIT_TOKENS = 4000
MAX_OUTPUT_TOKENS = 700

# 降级级别与模型名口径：与 Java 侧 RagExplainService 的 LEVEL_L2/LEVEL_L3/
# MODEL_LOCAL_TEMPLATE 常量一致，任一侧改动必须同步另一侧。
LEVEL_L2 = "L2"  # 有正文但非 L1 完整产出：备用模型完整产出，或流中断/超时截断
LEVEL_L3 = "L3"  # 远程零产出，完全回退本地模板
MODEL_LOCAL_TEMPLATE = "local-template"
MODEL_UNKNOWN = "unknown"  # 未配置任何模型时不伪造 local-template（docs/03 §3）
# L1 失败后重试前的固定短退避：只重试 1 次，避免立即重放 429/5xx 形成二次洪峰
RETRY_BACKOFF_SECONDS = 0.3


def _model_hint() -> str:
    """meta 中告知 Java 侧首个候选模型名，供流中断时保留真实 model（内部字段，不下发前端）。"""
    if settings.deepseek_api_key:
        return settings.llm_model_main
    if settings.glm_api_key:
        return settings.llm_model_fallback
    # 无密钥时根本没有模型产出；blocked 场景也要落 unknown 而不是 local-template
    return MODEL_UNKNOWN


# SSE 响应头：禁用代理缓冲，保持逐帧下发
SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"}

# ---- P1-2：连接池单例 / 并发背压 / 整体超时兜底 ----
# 所有 L1/L2/重试复用同一 AsyncClient（keep-alive），不再每次 new 触发 TLS 握手；
# httpx 分项超时（connect/read/write/pool）保留，另加 Python 侧整体超时兜底，
# 配合 Java 侧 SSE 60s 收口（config.py:29-31 的既定取舍仍尊重）。
_HTTP_CLIENT: httpx.AsyncClient | None = None
_HTTP_CLIENT_LOCK = threading.Lock()
_GENERATION_TIMEOUT_SECONDS = 60.0
_MAX_CONCURRENT_GENERATIONS = 20
_MAX_MALFORMED_FRAMES = 5

# asyncio.Semaphore 绑定事件循环；按 loop 惰性重建，兼容生产单 loop 与
# 多次 asyncio.run() 的测试/多 loop 场景，避免跨 loop 复用报错。
_LLM_SEMAPHORE: asyncio.Semaphore | None = None
_LLM_SEMAPHORE_LOOP = None


def _generation_semaphore() -> asyncio.Semaphore:
    global _LLM_SEMAPHORE, _LLM_SEMAPHORE_LOOP
    loop = asyncio.get_running_loop()
    if _LLM_SEMAPHORE is None or _LLM_SEMAPHORE_LOOP is not loop:
        _LLM_SEMAPHORE = asyncio.Semaphore(_MAX_CONCURRENT_GENERATIONS)
        _LLM_SEMAPHORE_LOOP = loop
    return _LLM_SEMAPHORE


async def _get_http_client() -> httpx.AsyncClient:
    """模块级单例 AsyncClient：懒加载 + 锁 + 双重检查，进程内全局复用连接池。"""
    global _HTTP_CLIENT
    if _HTTP_CLIENT is None or _HTTP_CLIENT.is_closed:
        with _HTTP_CLIENT_LOCK:
            if _HTTP_CLIENT is None or _HTTP_CLIENT.is_closed:
                timeout = httpx.Timeout(
                    connect=3.0, read=float(settings.llm_timeout_seconds),
                    write=10.0, pool=3.0)
                _HTTP_CLIENT = httpx.AsyncClient(timeout=timeout)
    return _HTTP_CLIENT


async def aclose_http_client() -> None:
    """由 app/main.py 的 lifespan/shutdown 调用：释放连接池，避免退出后残留连接。"""
    global _HTTP_CLIENT
    with _HTTP_CLIENT_LOCK:
        client = _HTTP_CLIENT
        _HTTP_CLIENT = None
    if client is not None and not client.is_closed:
        await client.aclose()


def _sse(event: str, payload: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _first(text: str | None, limit: int) -> str:
    clean = (text or "").replace("\r", "").replace("\n", "；").strip()
    return clean[:limit]


def _misconceptions(text: str | None, limit: int) -> list[str]:
    """同时兼容真实换行与种子数据中的字面 \\n，最多返回指定条数。"""
    items = re.split(r"(?:\r?\n|\\n|(?<!\|)\|(?!\|))", text or "")
    return [item.strip() for item in items if item.strip()][:limit]


def _prompt_tokens(messages: list[dict]) -> int:
    """无新增 tokenizer 依赖的保守预算：每字符按 1 token，另计每条消息 8 token。"""
    return sum(len(message["content"]) + 8 for message in messages)


def _retrieval_lines(req: RagExplainRequest, hits: list | None) -> list[str]:
    lines: list[str] = []
    budget = 800
    # 只和实际送给模型的前缀去重。前两条重复时继续检查其余已召回切片。
    concept = _first(req.conceptText, 600)
    seen: set[str] = set()
    for hit in hits or []:
        if len(lines) >= 2:
            break
        content = _first(hit.chunk.content, min(400, budget))
        if not content or content in concept or content in seen:
            continue
        seen.add(content)
        lines.append(f"[{hit.chunk.kp_id}] {content}")
        budget -= len(content)
        if budget <= 0:
            break
    return lines


def _trim_tail(text: str, excess: int) -> str:
    return text[:max(0, len(text) - excess)].rstrip()


def _self_check(req: RagExplainRequest) -> str:
    """依据已选错因提供可执行的自查动作，不推断未提交的答案。"""
    if req.errorType == "BOUNDARY_ERROR" and re.search(
            r"不低于|不高于|至少|至多|[<>]=?|之间", req.questionText or ""):
        return "各取一个小于、等于和大于阈值的值，核对哪些记录应保留。"
    if req.errorType == "STEP_OMISSION":
        return "按题目顺序列出每个条件，检查哪一步使用了它。"
    if req.errorType == "CALCULATION_ERROR":
        return "用两条记录手算一遍中间结果，核对单位和计数。"
    if req.errorType == "METHOD_MISSING":
        return "先写出输入和预期结果，再选能完成这一步的运算。"
    if req.errorType == "UNCLASSIFIED" or (req.myAnswer or "").strip():
        from app.services.evidence_hint import check_action
        action = check_action(req.questionText or "")
        if action:
            return action
    if re.search(r"\b(?:HAVING|GROUP\s+BY)\b|分组", req.questionText or "", re.I | re.ASCII):
        return "用两组记录分别检查条件作用于单条记录还是整组结果。"
    return ""


def _prompt(req: RagExplainRequest, hits: list | None = None) -> list[dict]:
    system = (
        "你是数据库助教。只点拨思路，不给最终答案或完整解题过程。"
        "依据给定教材讲解，不得编造页码或引用。"
        "未提供具体作答时不得虚构学生步骤。"
        "误区不是事实。不写选项字母或完整SQL。"
    )
    uncertain = not req.errorType or req.errorType == "UNCLASSIFIED"
    if uncertain:
        system += "不得推断具体错因。"
    check = _self_check(req)
    if check:
        system += f"错因标签仅作线索。自查围绕这个动作提问：{check}"
    question = _first(req.questionText, 1000) or "（只讲概念）"
    my_answer = _first(req.myAnswer, 300) or "未提供具体作答"
    concept = _first(req.conceptText, 600)
    # 元数据同样来自请求体，必须有上限：否则超长 kpName/kpId 会绕过 4000 硬预算直奔模型
    kp_id = _first(req.kpId, 40) or "UNKNOWN"
    kp_name = _first(req.kpName, 100) or kp_id
    error_type = "暂不确定" if uncertain else _first(req.errorType, 40)
    counts = (f"累计作答 {req.attemptCount} 次，答错 {req.wrongCount} 次"
              if req.attemptCount else "尚无作答记录")
    textbook_page = _first(req.textbookPage, 50) or "未提供"
    mistakes = [] if uncertain else [_first(item, 125) for item in _misconceptions(req.misconception, 2)]
    prereq = req.prereqWeakness if req.prereqWeakness and req.prereqWeakness.sampleCount >= 3 else None
    prereq_concept = _first(prereq.conceptText, 200) if prereq else ""
    prereq_kp = (f"{_first(prereq.kpName, 100) or _first(prereq.kpId, 40)}"
                 f"（{_first(prereq.kpId, 40) or 'UNKNOWN'}）") if prereq else ""
    retrieval = _retrieval_lines(req, hits)

    def build() -> list[dict]:
        parts = [
            "[当前问题]",
            f"知识点：{kp_name}（{kp_id}）",
            f"错因标签：{error_type}",
            f"作答次数：{counts}",
            "[学生证据]",
            f"题干：{question}",
            f"最近作答：{my_answer}",
            "[教材证据]",
            f"教材页码：{textbook_page}",
            f"概念切片：{concept or '未提供'}",
        ]
        if mistakes:
            parts.extend(["常见误区：", *[f"- {item}" for item in mistakes]])
        else:
            parts.append("常见误区：未提供")
        if prereq:
            parts.extend([
                "[先修弱项]",
                f"先修知识点：{prereq_kp}",
                f"掌握度：{prereq.mastery:.3f}；样本数：{prereq.sampleCount}",
            ])
            if prereq_concept:
                parts.append(f"概念提示：{prereq_concept}")
        if retrieval:
            parts.extend(["[检索切片]", *retrieval])
        if evidence_hint.guided(req):
            condition = evidence_hint.probe(question, req.myAnswer or "")
            if condition:
                parts.extend(["[输出格式]", "你的任务是给学生出一道追问。只写一个带问号的完整问题。"
                              "只问情境指定的结果，保留题中术语，不新增列名。"
                              "例如：如果两行记录只有主码不同，去掉主码再投影后还剩几行？"
                              "不要照搬例子，禁止写答案。", "本题情境：" + condition, "追问："])
            else:
                parts.extend(["[输出格式]", "只写一个含题干术语的中文自查问题。学生的作答可能错误。不得把作答当成已知事实，不写页码，不断言学生错因。"
                              "用一条记录、一个边界值或一步推导来提问。禁止复述题干、误区、结论或代码。以问号结束。"
                              "【自查】"])
            return [{"role": "system", "content": system}, {"role": "user", "content": "\n".join(parts)}]
        parts.extend([
            "[输出格式]",
            "【错因定位】指出需要核对的条件，不猜测出错原因。" if uncertain or not req.myAnswer
            else "【错因定位】结合已提供的作答说明需要核对的步骤，不把标签当作结论。",
            "【完整讲解】不超过 3 段，每段不超过 120 字。",
            "【自查】只提出 1 个能动手验证的问题。",
        ])
        return [
            {"role": "system", "content": system},
            {"role": "user", "content": "\n".join(parts)},
        ]

    messages = build()
    # 保留优先级：学生作答 > 作答次数 > 先修弱项 > 检索切片。
    # 实际裁撤反向进行：检索 → 先修概念 → 当前概念尾部 → 误区 → 题干尾部；
    # 仅 4000 硬上限仍无法满足时才最后裁学生作答，正常字段上限下不会走到该分支。
    for limit, allow_answer_trim in (
            (PROMPT_TARGET_TOKENS, False), (PROMPT_HARD_LIMIT_TOKENS, True)):
        while _prompt_tokens(messages) > limit:
            excess = _prompt_tokens(messages) - limit
            if retrieval:
                retrieval.pop()
            elif prereq_concept:
                prereq_concept = ""
            elif concept:
                concept = _trim_tail(concept, excess)
            elif mistakes:
                mistakes.pop()
            elif question != "（只讲概念）" and question:
                question = _trim_tail(question, excess)
            elif allow_answer_trim and my_answer != "未提供具体作答" and my_answer:
                my_answer = _trim_tail(my_answer, excess)
            else:
                break
            messages = build()
    return messages


def _request_payload(model: str, messages: list[dict], include_usage: bool) -> dict:
    payload = {
        "model": model,
        "messages": messages,
        "stream": True,
        "temperature": 0.3,
        "max_tokens": MAX_OUTPUT_TOKENS,
    }
    if include_usage:
        payload["stream_options"] = {"include_usage": True}
    return payload


async def _stream_openai(url: str, key: str, model: str, messages: list[dict],
                         usage: dict, include_usage: bool = False) -> AsyncIterator[str]:
    """OpenAI 兼容流式调用（DeepSeek / GLM 共用）。异常由调用方降级。

    P1-2：复用模块级单例 AsyncClient（keep-alive）+ 信号量背压 + 整体超时兜底；
    P1-3：畸形帧计数告警 / 超阈值主动中止，choices/delta/content 安全逐层取值，
          不再静默吞帧、不再因 null 结构抛 TypeError 被误判为「调用失败」。
    """
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    payload = _request_payload(model, messages, include_usage)
    client = await _get_http_client()
    # asyncio.timeout 覆盖「等待信号量 + 建连 + 整条流」：上游每 9s 吐 1 字也
    # 会在 60s 被收口（httpx 的 read=10s 只看帧间空闲，看不住慢速累计）。
    # 超时抛 TimeoutError（Exception 子类），由调用方 L1/L2 的 except 走既有降级链。
    async with asyncio.timeout(_GENERATION_TIMEOUT_SECONDS):
        async with _generation_semaphore():
            async with client.stream("POST", url, headers=headers, json=payload) as resp:
                resp.raise_for_status()
                malformed = 0
                async for line in resp.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    data = line[6:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        obj = json.loads(data)
                    except json.JSONDecodeError:
                        malformed += 1
                        logger.warning("上游畸形 SSE 帧 model=%s 累计=%s/%s",
                                       model, malformed, _MAX_MALFORMED_FRAMES)
                        if malformed >= _MAX_MALFORMED_FRAMES:
                            raise RuntimeError(
                                f"上游连续 {malformed} 个畸形 SSE 帧，中止该流以触发降级")
                        continue
                    if not isinstance(obj, dict):
                        logger.warning("上游 SSE 帧非 JSON 对象，跳过 model=%s", model)
                        continue
                    if isinstance(obj.get("usage"), dict):
                        usage.update(obj["usage"])
                    choices = obj.get("choices")
                    if not isinstance(choices, list):
                        logger.warning("上游 SSE choices 结构异常（非 list），跳过 model=%s", model)
                        continue
                    if not choices:  # usage-only 帧的合法空 choices，静默跳过
                        continue
                    first = choices[0]
                    if not isinstance(first, dict):
                        logger.warning("上游 SSE choices[0] 结构异常，跳过 model=%s", model)
                        continue
                    delta = first.get("delta")
                    if not isinstance(delta, dict):
                        logger.warning("上游 SSE delta 结构异常（非 dict/null），跳过 model=%s", model)
                        continue
                    content = delta.get("content")
                    if content is None:
                        continue
                    if not isinstance(content, str):
                        logger.warning("上游 SSE content 非字符串，跳过 model=%s", model)
                        continue
                    if content:
                        yield content


async def _buffered(stream: AsyncIterator[str], size: int = 12) -> AsyncIterator[str]:
    """把模型逐字返回合并成 10—20 字的片段，减少 SSE 帧数、前端打字机更顺。"""
    buf = ""
    async for delta in stream:
        buf += delta
        if len(buf) >= size or delta.endswith(("。", "！", "？", "\n")):
            yield buf
            buf = ""
    if buf:
        yield buf


_PAGE_RE = re.compile(
    r"(?<![A-Za-z0-9_])P\s*(\d+)(?:\s*[—–至到~-]\s*P?\s*(\d+))?"
    r"|第\s*(\d+)(?:\s*[—–至到~-]\s*(\d+))?\s*页",
    re.IGNORECASE,
)
_SENTENCE_END_RE = re.compile(r"[。！？!?；;\n]")
_OPTION_LEAK_RE = re.compile(
    r"(?:正确答案|正确选项|答案|应选|选)\s*(?:是|为|选|：|:)?\s*"
    r"([A-H](?:\s*[,，、和及与+]*\s*[A-H]){0,7})(?:\s*项)?(?![A-Za-z])",
    re.IGNORECASE,
)
_OPTION_ANSWER_RE = re.compile(r"^\s*([A-H](?:[\s,，、]*[A-H]){0,7})(?:\s*项)?\s*$", re.IGNORECASE)
_NEGATION_BEFORE_RE = re.compile(r"(?:不能|不应|不|别|排除)\s*$")


def _page_bounds(match: re.Match) -> tuple[int, int]:
    start = int((match.group(1) or match.group(3))[:6])
    end = int((match.group(2) or match.group(4) or str(start))[:6])
    return min(start, end), max(start, end)


def _pages(text: str) -> set[int]:
    allowed: set[int] = set()
    for match in _PAGE_RE.finditer(text or ""):
        start, end = _page_bounds(match)
        if 0 < start <= end <= 9999:
            allowed.update(range(start, end + 1))
    return allowed


def sanitize_page_citations(text: str, textbook_page: str | None) -> str:
    """只保留知识点白名单内的页码；越界引用替换为不带页码的章节提示。"""
    allowed = _pages(textbook_page or "")

    def replace(match: re.Match) -> str:
        prefix = match.string[:match.start()]
        if (match.group(1) and not match.group(2) and
                re.search(r"(?:表|零件|工程|项目|供应商|编号|代码|进程|事务|属性|关系|字段|FROM|JOIN)\s*$", prefix, re.I)):
            return match.group(0)
        start, end = _page_bounds(match)
        if end - start < len(allowed) and all(p in allowed for p in range(start, end + 1)):
            return match.group(0)
        return "相关章节" if prefix.endswith(("教材", "》")) else "教材相关章节"

    return _PAGE_RE.sub(replace, text or "")


def _normalized_answer(text: str) -> str:
    return "".join(ch.lower() for ch in (text or "") if ch.isalnum())


def is_answer_leak(sentence: str, answer_text: str | None) -> bool:
    """识别答案原文、归一化原文及选项泄露句式；解释性/否定引用不误判。

    短答案（归一化后不足 4 字，如填空/判断题的「语义」「正确」）只认显式泄露句式，
    不做子串匹配：否则正常讲解里出现该词就会被整句删除，甚至把 L1 正文全部过滤掉。
    """
    answer = (answer_text or "").strip()
    if not answer or not sentence:
        return False
    option = _OPTION_ANSWER_RE.match(answer)
    if option:
        expected = set(re.findall("[A-H]", option.group(1).upper()))
        plain = sentence.replace("**", "").replace("__", "").replace(chr(96), "")
        for match in _OPTION_LEAK_RE.finditer(plain):
            if set(re.findall("[A-H]", match.group(1).upper())) != expected:
                continue
            if _NEGATION_BEFORE_RE.search(plain[:match.start()]):
                continue
            return True
        return False
    normalized = _normalized_answer(answer)
    if len(normalized) >= 4:
        if answer.lower() in sentence.lower():
            return True
        return normalized in _normalized_answer(sentence)
    # 短答案：仅「答案是/正确答案是/应填/应为 + 答案原文」才算泄露
    short_leak = re.compile(
        r"(?:正确答案|正确选项|答案|应填|应写|应为|应选)\s*(?:是|为|：|:)?\s*" + re.escape(answer),
        re.IGNORECASE,
    )
    return bool(short_leak.search(sentence))


# P1-4：_guard_pages 只在句末标点切句，无标点长流会让 buf 无界增长；
# 超此上限时强制 flush 当前 buf（内容不丢，只是提前切块），把内存钉在上界内。
MAX_GUARD_BUFFER = 4096


async def _guard_pages(stream: AsyncIterator[str], textbook_page: str | None,
                       answer_text: str | None = None, trace_id: str | None = None
                       ) -> AsyncIterator[str]:
    """逐句校验页码并删除答案泄露句；不缓冲整篇讲解（P1-4：缓冲区有硬上界）。"""
    buf = ""
    async for delta in stream:
        buf += delta
        while True:
            boundary = _SENTENCE_END_RE.search(buf)
            if boundary is None:
                break
            end = boundary.end()
            sentence, buf = buf[:end], buf[end:]
            clean = sanitize_page_citations(sentence, textbook_page)
            if is_answer_leak(clean, answer_text):
                logger.warning("检测到答案泄露句 traceId=%s，已删除该句", trace_id or "-")
            else:
                yield clean
        # 上游持续输出无句末标点时按硬上限强制切，绝不让 buf 无界增长
        if len(buf) > MAX_GUARD_BUFFER:
            clean = sanitize_page_citations(buf, textbook_page)
            if is_answer_leak(clean, answer_text):
                logger.warning("检测到答案泄露句(缓冲超限强制切) traceId=%s，已删除该块",
                               trace_id or "-")
            else:
                yield clean
            buf = ""
    if buf:
        clean = sanitize_page_citations(buf, textbook_page)
        if not is_answer_leak(clean, answer_text):
            yield clean
        else:
            logger.warning("检测到答案泄露句 traceId=%s，已删除该句", trace_id or "-")


async def _explanation(stream: AsyncIterator[str], req: RagExplainRequest, trace_id: str) -> AsyncIterator[str]:
    if not evidence_hint.guided(req):
        async for part in _guard_pages(_buffered(stream), req.textbookPage, req.answerText, trace_id):
            yield part
        return
    # 只从上游取一个自查问题，知识点解释直接取自课程资料。
    text = ""
    async for part in stream:
        if len(text) < MAX_GUARD_BUFFER:
            text += part[:MAX_GUARD_BUFFER-len(text)]
    question = evidence_hint.question_from(text, req)
    if question:
        full = evidence_hint.render(req, question)
        if not is_answer_leak(full, req.answerText) and not evidence_hint.contains_solution(req, full):
            yield sanitize_page_citations(full, req.textbookPage)


def _template_chunks(req: RagExplainRequest) -> list[str]:
    """L3 学习卡：只给知识点定位、页码、最多三条误区与练习入口。"""
    name = _first(evidence_hint.label_for(req), 100)
    page = _first(req.textbookPage, 50) or "页码待确认"
    if evidence_hint.guided(req):
        # 学生没有确认的误区不作为断言展示。上游未提供可用问题时仍给出核对动作。
        fact = evidence_hint.evidence(req)
        check = _self_check(req) or "找出题目中的一个条件，用一条满足条件和一条不满足条件的记录分别验证。"
        parts = ["【学习卡】", f"【知识点】{name}；教材{page}"]
        if fact and not is_answer_leak(fact, req.answerText):
            parts.append("【课程材料】" + fact)
        parts.append("【练习提示】" + check)
        card = "\n".join(parts)
        if is_answer_leak(card, req.answerText) or evidence_hint.contains_solution(req, card):
            return [f"【学习卡】\n【知识点】{req.kpId[:40]}；教材{page}\n【练习提示】请对照教材逐项核对题中条件。"]
        return [card]
    mistakes = [_first(item, 90) for item in _misconceptions(req.misconception, 3)]
    parts = ["【学习卡】", f"【知识点】{name}；教材{page}", "【常见误区】"]
    if mistakes:
        parts.extend(f"{index}. {item}" for index, item in enumerate(mistakes, start=1))
    else:
        parts.append("暂未登记常见误区，请对照教材概念自查。")
    check = _self_check(req) or "请完成下方同类练习，检验自己是否真正掌握。"
    parts.append(f"【练习提示】{check}")
    return ["\n".join(parts)]


async def stream_explain(req: RagExplainRequest) -> AsyncIterator[str]:
    """流式讲解（SSE）：meta → chunk* → done；合规拦截时发 error 60004（契约 §2）。"""
    start = time.time()
    # 契约 §1.2：traceId 由 Java 生成并透传，这里只回显，保证全链路一致
    trace_id = req.traceId or f"t-{time.strftime('%Y%m%d')}-{uuid.uuid4().hex[:8]}"
    kp_id = _first(req.kpId, 40) or "UNKNOWN"
    sources = [{
        "kpId": kp_id,
        "name": _first(req.kpName, 100) or kp_id,
        "ref": f"《数据库系统概论（第6版）》{_first(req.textbookPage, 50) or '页码待确认'}",
    }]
    hits = []
    # 索引有内容时用检索命中的多来源增强；索引为空/失败时保持原有单来源，不影响降级链
    try:
        from app.services import vector_index
        # bge 首次加载可能耗时数秒，放到线程池，避免阻塞其他 SSE 流
        hits = await run_in_threadpool(
            vector_index.retrieve,
            req.questionText or req.conceptText,
            settings.rag_top_k,
            settings.rag_score_threshold,
            req.kpId,
            req.courseId,
        )
        if hits:
            # 保留当前知识点来源，再追加检索到的其他来源，避免把主来源替换掉
            seen = {req.kpId}
            for hit in hits:
                if hit.chunk.kp_id in seen:
                    continue
                seen.add(hit.chunk.kp_id)
                sources.append({
                    "kpId": hit.chunk.kp_id,
                    "name": hit.chunk.kp_name or hit.chunk.kp_id,
                    "ref": f"《数据库系统概论（第6版）》{hit.chunk.ref or '页码待确认'}",
                })
    except Exception as exc:  # 检索是增强项，不允许中断讲解
        logger.warning("RAG 检索增强失败 traceId=%s，保持单来源：%s", trace_id, exc)
    # P1-5：合规覆盖面从「只查 questionText」扩到学生可控文本。
    # 取舍：只拼接 questionText + myAnswer，刻意不纳入 kpName/conceptText——
    # conceptText 是教材原文、kpName 是知识点标签，纳入会把教材里的「答案」等字样
    # 误判为作弊；拼接（而非分别判定）还能抓住跨字段拆分的作弊请求。
    compliance_text = "\n".join(t for t in (req.questionText, req.myAnswer) if t)
    blocked, block_tip = compliance_check(compliance_text)

    yield _sse("meta", {"traceId": trace_id, "sources": sources, "model": _model_hint()})
    if blocked:
        # 契约 §2 60004：展示学术诚信提示，不展示讲解正文——不发 chunk/done，
        # 由 Java 转发 error 事件并落库 is_blocked=1
        # 命中规则 ID 与概率写日志供审计（error 事件契约字段保持不变）
        detail = compliance_detail(compliance_text)
        logger.info("合规拦截 traceId=%s rules=%s probability=%s",
                    trace_id, detail["rules"], detail["probability"])
        yield _sse("error", {"code": 60004, "message": block_tip, "retryable": False})
        return

    messages = _prompt(req, hits)
    usage: dict = {}
    if settings.deepseek_api_key:
        # 契约 §6：L1 超时/5xx/限流时重试 1 次，仍失败才降 L2。
        # 已向前端输出部分正文时不重试不降级（会造成正文重复），直接中断由 Java 记为 L2（部分产出）。
        delivered = False
        for attempt in (1, 2):
            try:
                async for delta in _explanation(_stream_openai(
                        f"{settings.deepseek_base_url.rstrip('/')}/chat/completions",
                        settings.deepseek_api_key, settings.llm_model_main, messages,
                        usage, include_usage=True), req, trace_id):
                    delivered = True
                    yield _sse("chunk", {"content": delta})
                if delivered:
                    yield _sse("done", {"degraded": False, "blocked": False,
                                        "modelUsed": settings.llm_model_main,
                                        "promptVersion": PROMPT_VERSION,
                                        "tokens": int(usage.get("completion_tokens", 0)),
                                        "promptTokens": int(usage.get("prompt_tokens", 0)),
                                        "elapsedMs": int((time.time() - start) * 1000)})
                    return
                logger.warning("L1 %s 返回空流（第 %s 次尝试）traceId=%s",
                               settings.llm_model_main, attempt, trace_id)
            except Exception as exc:
                if delivered:
                    logger.warning("L1 %s 流式中断且已输出正文，不再重试 traceId=%s：%s",
                                   settings.llm_model_main, trace_id, exc)
                    raise
                logger.warning("L1 %s 调用失败（第 %s 次尝试，共 2 次）traceId=%s：%s",
                               settings.llm_model_main, attempt, trace_id, exc)
                usage.clear()
            if attempt == 1:
                await asyncio.sleep(RETRY_BACKOFF_SECONDS)

    # L1 若返回空流但未抛异常，usage 可能残留上次尝试的计数；进入 L2 前必须清零
    usage.clear()
    if settings.glm_api_key:
        delivered = False
        try:
            async for delta in _explanation(_stream_openai(
                    f"{settings.glm_base_url.rstrip('/')}/chat/completions",
                    settings.glm_api_key, settings.llm_model_fallback, messages, usage), req, trace_id):
                if not delivered:
                    # P1-5：确认 L2 至少产出一个 chunk 之后才宣告降级；
                    # L2 零产出失败时不再留下孤立 degraded L2，杜绝 L2+L3 双降级事件
                    yield _sse("degraded", {"level": LEVEL_L2, "reason": "L1 调用失败",
                                            "modelUsed": settings.llm_model_fallback})
                delivered = True
                yield _sse("chunk", {"content": delta})
            if delivered:
                yield _sse("done", {"degraded": True, "blocked": False,
                                    "modelUsed": settings.llm_model_fallback,
                                    "promptVersion": PROMPT_VERSION,
                                    "tokens": int(usage.get("completion_tokens", 0)),
                                    "promptTokens": int(usage.get("prompt_tokens", 0)),
                                    "elapsedMs": int((time.time() - start) * 1000)})
                return
            logger.warning("L2 输出全部被过滤 traceId=%s，降级本地模板", trace_id)
        except Exception as exc:
            if delivered:
                # 已输出部分 GLM 正文时直接中断，由 Java 记为 L2（保留 glm 模型名），不再追加模板造成混合正文
                logger.warning("L2 %s 流式中断且已输出正文 traceId=%s，不再追加模板：%s",
                               settings.llm_model_fallback, trace_id, exc)
                raise
            logger.warning("L2 %s 调用失败 traceId=%s，降级本地模板：%s",
                           settings.llm_model_fallback, trace_id, exc)

    yield _sse("degraded", {"level": LEVEL_L3, "reason": "L1/L2 均不可用，使用本地模板"})
    for chunk in _template_chunks(req):
        yield _sse("chunk", {"content": sanitize_page_citations(chunk, req.textbookPage)})
        await asyncio.sleep(0.02)
    yield _sse("done", {"degraded": True, "blocked": False, "modelUsed": MODEL_LOCAL_TEMPLATE,
                        "promptVersion": PROMPT_VERSION,
                        "elapsedMs": int((time.time() - start) * 1000)})
