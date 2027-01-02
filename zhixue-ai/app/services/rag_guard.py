"""讲解正文的分句、教材引用和答案泄露检查。"""
import logging
import re
from collections.abc import AsyncIterator, Callable

logger = logging.getLogger("app.services.rag_service")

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
    """单次调用也沿用流式讲解的教材页码校验。"""
    return _sanitize(text, _pages(textbook_page or ""))


def _sanitize(text: str, allowed: set[int]) -> str:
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


def _answer_check(answer_text: str | None) -> Callable[[str], bool]:
    """每条流单独准备答案检查器，不跨请求保存学生数据。"""
    answer = (answer_text or "").strip()
    if not answer:
        return lambda _: False
    option = _OPTION_ANSWER_RE.match(answer)
    if option:
        expected = set(re.findall("[A-H]", option.group(1).upper()))

        def option_leaked(sentence: str) -> bool:
            plain = sentence.replace("**", "").replace("__", "").replace(chr(96), "")
            for match in _OPTION_LEAK_RE.finditer(plain):
                if set(re.findall("[A-H]", match.group(1).upper())) == expected and not (
                    _NEGATION_BEFORE_RE.search(plain[:match.start()])
                ):
                    return True
            return False

        return option_leaked

    normalized = _normalized_answer(answer)
    if len(normalized) >= 4:
        literal = answer.lower()
        return lambda sentence: literal in sentence.lower() or normalized in _normalized_answer(sentence)
    # 短答案只过滤显式泄露句式，避免删除讲解里的普通术语。
    short_leak = re.compile(
        r"(?:正确答案|正确选项|答案|应填|应写|应为|应选)\s*(?:是|为|：|:)?\s*" + re.escape(answer),
        re.IGNORECASE,
    )
    return lambda sentence: bool(short_leak.search(sentence))


def is_answer_leak(sentence: str, answer_text: str | None) -> bool:
    return bool(sentence) and _answer_check(answer_text)(sentence)


MAX_GUARD_BUFFER = 4096


async def _sentences(stream: AsyncIterator[str]) -> AsyncIterator[tuple[str, bool]]:
    """只扫描新片段。先输出所有完整句，剩余部分仍按原来的超限条件切块。"""
    pending = ""
    async for delta in stream:
        start = 0
        for match in _SENTENCE_END_RE.finditer(delta):
            end = match.end()
            yield pending + delta[start:end], False
            pending = ""
            start = end
        pending += delta[start:]
        if len(pending) > MAX_GUARD_BUFFER:
            yield pending, True
            pending = ""
    if pending:
        yield pending, False


async def _guard_pages(
    stream: AsyncIterator[str],
    textbook_page: str | None,
    answer_text: str | None = None,
    trace_id: str | None = None,
) -> AsyncIterator[str]:
    """先校验引用，再过滤答案。正常句、超限块和末尾残句共用一条检查路径。"""
    allowed = _pages(textbook_page or "")
    leaks = _answer_check(answer_text)
    async for sentence, forced in _sentences(stream):
        clean = _sanitize(sentence, allowed)
        if not leaks(clean):
            yield clean
        elif forced:
            logger.warning("检测到答案泄露句(缓冲超限强制切) traceId=%s，已删除该块", trace_id or "-")
        else:
            logger.warning("检测到答案泄露句 traceId=%s，已删除该句", trace_id or "-")
