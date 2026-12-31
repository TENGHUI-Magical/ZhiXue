"""索引工具只把已配置的内部凭据发往本机 AI 接口。"""
import pytest

from tools.build_demo_index import internal_headers


def test_token_is_scoped_to_the_local_embedding_service():
    for url in ("http://127.0.0.1:34185", "http://localhost:8000/", "http://[::1]:8000"):
        assert internal_headers(url, "test-only") == {"X-Internal-Token": "test-only"}
    assert internal_headers("http://127.0.0.1:8000", "") == {}


@pytest.mark.parametrize("url", ["http://localhost.example.com", "http://localhost@elsewhere.example",
                                 "http://elsewhere.example", "http://user@127.0.0.1", "ftp://localhost",
                                 "http://127.0.0.1:8000?redirect=1"])
def test_untrusted_target_never_receives_local_token(url):
    with pytest.raises(ValueError):
        internal_headers(url, "test-only")
