"""教材识别只复用同一份输入、模型、渲染配置和完整输出。"""
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from tools import ocr_batch as batch


@pytest.fixture
def job(tmp_path, monkeypatch):
    state = SimpleNamespace(pdf=tmp_path / "source.pdf", out=tmp_path / "out", starts=0,
                            rendered=[], failed=set(), model="bundle-a")
    state.pdf.write_bytes(b"original")

    def start():
        state.starts += 1
        return object()

    def render(pdf, page, png, dpi, binary):
        state.rendered.append(page)
        if page in state.failed:
            raise RuntimeError("模拟渲染失败")
        png.write_bytes(pdf.read_bytes() + str((page, dpi)).encode())
        if getattr(state, "swap", False) and page == 1:
            state.pdf.write_bytes(b"new file")

    def recognize(engine, png):
        return {"text": png.read_bytes().hex(), "confidence": .9, "lines": []}

    def run(*options):
        monkeypatch.setattr(sys, "argv", ["ocr_batch", "--pdf", str(state.pdf), "--pages", "2,1",
                                          "--out", str(state.out), *options])
        return batch.main()

    monkeypatch.setitem(sys.modules, "rapidocr_onnxruntime", SimpleNamespace(RapidOCR=start))
    monkeypatch.setattr(batch, "_engine_signature", lambda: state.model, raising=False)
    monkeypatch.setattr(batch, "find_pdftoppm", lambda: "renderer")
    monkeypatch.setattr(batch, "render_page", render)
    monkeypatch.setattr(batch, "recognize_page", recognize)
    state.run = run
    state.pages = lambda: json.loads((state.out / "ocr.json").read_text(encoding="utf8"))["pages"]
    return state


def test_all_cached_does_not_start_engine_or_renderer(job, monkeypatch):
    assert job.run() == 0
    original = job.pages()
    monkeypatch.setattr(batch, "find_pdftoppm", lambda: pytest.fail("不应再定位渲染器"))
    assert job.run() == 0
    assert job.starts == 1 and job.rendered == [1, 2]
    assert job.pages() == original
    assert [x["page"] for x in original] == [1, 2]


@pytest.mark.parametrize("change", ["document", "dpi", "weights", "force"])
def test_different_inputs_are_not_cache_hits(job, change):
    assert job.run() == 0
    options = []
    if change == "document":
        job.pdf.write_bytes(b"replaced")
    elif change == "dpi":
        options = ["--dpi", "240"]
    elif change == "weights":
        job.model = "bundle-b"
    else:
        options = ["--force"]
    assert job.run(*options) == 0
    assert job.rendered == [1, 2, 1, 2]


@pytest.mark.parametrize("change", ["png", "json", "malformed", "missing"])
def test_only_damaged_page_recomputed(job, change):
    assert job.run() == 0
    old = job.pages()
    png, data = batch.page_paths(job.out, 2)
    if change == "png":
        png.write_bytes(b"damaged")
    elif change == "json":
        data.write_text('{"page":2,"text":"outdated"}', encoding="utf8")
    elif change == "malformed":
        data.write_text("[]", encoding="utf8")
    else:
        png.unlink()
    assert job.run() == 0
    assert job.rendered == [1, 2, 2]
    assert job.pages() == old


def test_failure_never_aggregates_old_page_or_skips_retry(job):
    assert job.run() == 0
    job.failed.add(2)
    assert job.run("--force") == 2
    assert [p["page"] for p in job.pages()] == [1]
    assert "第 2 页" not in (job.out / "ocr.md").read_text(encoding="utf8")
    job.failed.clear()
    assert job.run() == 0
    assert job.rendered == [1, 2, 1, 2, 2]


def test_legacy_output_retained_but_never_reused(job):
    png, data = batch.page_paths(job.out, 1)
    for path in [png, data]:
        path.parent.mkdir(parents=True, exist_ok=True)
    data.write_text('{"page":1,"text":"legacy"}', encoding="utf8")
    png.write_bytes(b"old")
    assert job.run() == 0
    assert "legacy" not in job.pages()[0]["text"]
    assert any(p.read_bytes() == b"old" for p in job.out.rglob("*.png"))
    assert any(b"legacy" in p.read_bytes() for p in job.out.rglob("*.json"))


def test_manual_summaries_survive_partial_failure(job):
    assert job.run() == 0
    for name in ("ocr.md", "ocr.json", "failures.json"):
        (job.out / name).write_text("人工校对-" + name, encoding="utf8")
    job.failed.add(2)
    assert job.run("--force") == 2
    previous = job.out / ".previous"
    for name in ("ocr.md", "ocr.json", "failures.json"):
        assert any(p.read_text(encoding="utf8") == "人工校对-" + name for p in previous.rglob(name))


def test_input_replaced_mid_batch_never_mixes_pages(job):
    job.swap = True
    assert job.run() == 0
    assert all(bytes.fromhex(p["text"]).startswith(b"original") for p in job.pages())
    job.swap = False
    assert job.run() == 0
    assert all(bytes.fromhex(p["text"]).startswith(b"new file") for p in job.pages())


def test_direct_entry_locates_quality_module(tmp_path):
    # 不依赖当前目录、开发者的 PYTHONPATH 或真实权重。
    script = Path(batch.__file__).resolve()
    runner = """
import runpy, sys
sys.path.insert(0, str(__import__('pathlib').Path(sys.argv[1]).parent))
sys.argv = [sys.argv[1], '--help']
try:
    runpy.run_path(sys.argv[0], run_name='__main__')
except SystemExit as exc:
    assert exc.code == 0
from app.services.ocr_quality import aggregate_confidence
"""
    subprocess.run([sys.executable, "-I", "-B", "-c", runner, str(script)],
                   check=True, cwd=tmp_path, capture_output=True)


def test_concurrent_batch_cannot_publish_another_input_into_the_same_directory(job, monkeypatch):
    original = batch.recognize_page
    competing = []

    def during_page(engine, image):
        # 另起解释器，竞争进程不得读断点、启动模型或写汇总。
        code = """
import sys
from tools import ocr_batch as batch
batch._engine_signature = lambda: sys.exit("engine")
sys.exit(batch.main())
"""
        attempt = subprocess.run(
            [sys.executable, "-X", "utf8", "-c", code, *sys.argv[1:]],
            capture_output=True, encoding="utf8", timeout=10,
        )
        competing.append(attempt.stderr)
        return original(engine, image)

    monkeypatch.setattr(batch, "recognize_page", during_page)
    assert job.run() == 0
    assert len(competing) == 2 and all("输出目录正在使用" in msg for msg in competing)
    assert job.run() == 0
    assert job.starts == 1
