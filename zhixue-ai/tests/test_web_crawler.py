"""采集器的离线解析和并发回归。不访问网络，也不依赖 OCR 数值库。"""
import asyncio

import httpx

from data_pipeline.web_crawler import WebCrawler, extract_text


def test_extract_text_strips_script_and_style():
    html = ("<html><head><title>关系模型 - 维基百科</title>"
            "<style>body{color:red}</style></head>"
            "<body><nav>导航</nav><p>关系模型三要素</p>"
            "<script>alert(1)</script></body></html>")
    title, text, _links = extract_text(html)
    assert title == "关系模型 - 维基百科"
    assert "关系模型三要素" in text
    assert "alert" not in text and "color:red" not in text


def test_extract_text_without_bs4_ignores_non_content_and_nested_links(monkeypatch):
    from data_pipeline import web_crawler as wc

    monkeypatch.setattr(wc, "BeautifulSoup", None)
    html = ('<title>题目 &amp; 讲解</title><STYLE>p{color:red}</STYLE>'
            '<header><nav><a href="/menu">菜单</a></nav>页头</header>'
            '<script>const s = \'<a href="/wrong">错误</a>\'</script>'
            '<p>分数 &gt;= 60</p><a href="/answer?a=1&amp;b=2">答案</a>'
            '<footer>页脚</footer><noscript>提示</noscript>')
    assert extract_text(html) == ("题目 & 讲解", "题目 & 讲解 分数 >= 60 答案", ["/answer?a=1&b=2"])


def test_extract_text_fallback_still_follows_links(monkeypatch):
    """无 bs4 时（生产 requirements 不含 bs4）仍需抽出同站链接，否则前沿爬取失效。"""
    from data_pipeline import web_crawler as wc

    monkeypatch.setattr(wc, "BeautifulSoup", None)
    html = ('<html><head><title>T</title></head><body><p>正文</p>'
            '<a class="nav" href="/a?x=1&amp;y=2">A</a>'
            "<a href='b.html'>B</a><a>无 href</a></body></html>")
    title, text, links = extract_text(html)
    assert title == "T" and "正文" in text
    assert links == ["/a?x=1&y=2", "b.html"]


class _FakeCrawler(WebCrawler):
    """不发网络请求的爬虫：记录并发峰值，验证 worker 池确实并行。"""

    def __init__(self, delay: float = 0.03) -> None:
        super().__init__(respect_robots=False, min_interval=0.0)
        self.delay = delay
        self.active = 0
        self.peak = 0
        self.wave_peak = 0

    async def fetch(self, client, url):
        self.active += 1
        self.peak = max(self.peak, self.active)
        if not url.endswith("/root"):
            self.wave_peak = max(self.wave_peak, self.active)
        await asyncio.sleep(self.delay)
        self.active -= 1
        html = f"<html><head><title>{url}</title></head><body><p>{url} 正文</p></body></html>"
        return httpx.Response(200, headers={"content-type": "text/html"}, text=html)


def test_crawler_is_bounded_concurrent_and_respects_max_pages():
    crawler = _FakeCrawler()
    seeds = [f"https://example.com/p{i}" for i in range(8)]
    records = asyncio.run(crawler.crawl(seeds, max_pages=8, concurrency=4))
    assert len(records) == 8
    assert 2 <= crawler.peak <= 4  # 真并发，且不超过 worker 数

    capped = _FakeCrawler()
    capped_records = asyncio.run(capped.crawl(
        [f"https://example.com/q{i}" for i in range(8)], max_pages=3, concurrency=4))
    assert len(capped_records) == 3  # 出队预占配额，并发下也严格不超发


def test_crawler_workers_survive_empty_queue_for_link_wave(monkeypatch):
    """种子页抓完才发现链接时，其余 worker 必须等待而非退出，第二波仍并发。"""
    from data_pipeline import web_crawler as wc

    def fake_extract(html: str) -> tuple[str, str, list[str]]:
        if "/root" in html:
            return "root", "根页正文", [f"/c{i}" for i in range(6)]
        return "child", "子页正文", []

    monkeypatch.setattr(wc, "extract_text", fake_extract)
    crawler = _FakeCrawler(delay=.05)
    records = asyncio.run(crawler.crawl(
        ["https://example.com/root"], max_pages=7, concurrency=4))
    assert len(records) == 7  # 根页 + 6 个子页
    assert crawler.wave_peak >= 2  # 旧实现只有 1 个 worker 存活，此处置 1
    assert crawler.wave_peak <= 4  # 仍受 worker 数约束
