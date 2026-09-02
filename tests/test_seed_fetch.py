from __future__ import annotations

import json

import pytest

from engine.studio.seed_fetch import (
    SEED_FETCH_MAX_CHARS,
    extract_seed_urls,
    expand_seed_urls,
    fetch_url_text,
    html_to_text,
    mediawiki_target,
    validate_fetch_url,
)


def test_extract_seed_urls_strips_punctuation_and_dedupes():
    seed = (
        "See https://en.wikipedia.org/wiki/Kim_Pine.\n"
        "Also https://en.wikipedia.org/wiki/Kim_Pine and "
        "https://scottpilgrim.fandom.com/wiki/Scott_Pilgrim!"
    )
    urls = extract_seed_urls(seed)
    assert urls == [
        "https://en.wikipedia.org/wiki/Kim_Pine",
        "https://scottpilgrim.fandom.com/wiki/Scott_Pilgrim",
    ]


def test_extract_seed_urls_ignores_http_and_caps_at_three():
    seed = "\n".join([
        "http://example.com/nope",
        "https://a.example/wiki/One",
        "https://b.example/wiki/Two",
        "https://c.example/wiki/Three",
        "https://d.example/wiki/Four",
    ])
    urls = extract_seed_urls(seed)
    assert "http://example.com/nope" not in urls
    assert len(urls) == 3
    assert urls[-1].endswith("/Three")


@pytest.mark.parametrize(
    "url",
    [
        "http://en.wikipedia.org/wiki/Foo",
        "file:///etc/passwd",
        "https://localhost/wiki/Foo",
        "https://127.0.0.1/wiki/Foo",
        "https://10.0.0.5/wiki/Foo",
        "https://192.168.1.9/secret",
        "https://169.254.169.254/latest/meta-data",
        "https://[::1]/wiki/Foo",
        "https://user:pass@en.wikipedia.org/wiki/Foo",
    ],
)
def test_validate_fetch_url_rejects_ssrf(url):
    with pytest.raises(ValueError):
        validate_fetch_url(url)


def test_validate_fetch_url_accepts_https_public_host(monkeypatch):
    monkeypatch.setattr(
        "engine.studio.seed_fetch.socket.getaddrinfo",
        lambda *_a, **_k: [(0, 0, 0, "", ("1.1.1.1", 443))],
    )
    out = validate_fetch_url("https://en.wikipedia.org/wiki/Kim_Pine#Career")
    assert out.startswith("https://en.wikipedia.org/wiki/Kim_Pine")


def test_validate_fetch_url_rejects_loopback_even_if_dns_lies(monkeypatch):
    monkeypatch.setattr(
        "engine.studio.seed_fetch.socket.getaddrinfo",
        lambda *_a, **_k: [(0, 0, 0, "", ("1.1.1.1", 443))],
    )
    with pytest.raises(ValueError):
        validate_fetch_url("https://127.0.0.1/secret")


def test_mediawiki_target_wikipedia_and_fandom():
    wp = mediawiki_target("https://en.wikipedia.org/wiki/Kim_Pine")
    assert wp == ("https://en.wikipedia.org/w/api.php", "Kim_Pine")
    fan = mediawiki_target("https://scottpilgrim.fandom.com/wiki/Scott_Pilgrim")
    assert fan == ("https://scottpilgrim.fandom.com/api.php", "Scott_Pilgrim")


def test_html_to_text_drops_scripts_and_prefers_article():
    html = """
    <html><head><title>Kim Pine — Wiki</title>
    <script>alert(1)</script></head>
    <body>
    <nav>Menu</nav>
    <article><p>Kim is the drummer.</p><p>She lives in Toronto.</p></article>
    </body></html>
    """
    text, title = html_to_text(html)
    assert title == "Kim Pine"
    assert "drummer" in text
    assert "alert" not in text
    assert "Menu" not in text


class _FakeResp:
    def __init__(self, status=200, payload=b"", content_type="application/json", location=""):
        self.status_code = status
        self.headers = {"Content-Type": content_type}
        if location:
            self.headers["Location"] = location
        self._payload = payload
        self.encoding = "utf-8"
        self.is_redirect = 300 <= status < 400

    def iter_content(self, _n):
        yield self._payload

    def close(self):
        return None


def test_expand_seed_urls_replaces_link_with_extract(monkeypatch):
    monkeypatch.setattr(
        "engine.studio.seed_fetch.socket.getaddrinfo",
        lambda *_a, **_k: [(0, 0, 0, "", ("1.1.1.1", 443))],
    )

    def fake_get(url, **_kwargs):
        if "api.php" in url:
            body = json.dumps({
                "query": {
                    "pages": [{
                        "title": "Kim Pine",
                        "extract": "Kim Pine is the drummer of Sex Bob-omb.",
                    }]
                }
            }).encode("utf-8")
            return _FakeResp(payload=body)
        raise AssertionError(f"unexpected url {url}")

    monkeypatch.setattr("engine.studio.seed_fetch.requests.get", fake_get)
    out = expand_seed_urls("Notes.\nhttps://en.wikipedia.org/wiki/Kim_Pine\n")
    assert out["fetched_any"] is True
    assert "https://en.wikipedia.org/wiki/Kim_Pine" not in out["seed"]
    assert "Kim Pine is the drummer" in out["seed"]
    assert "Notes." in out["seed"]
    assert out["char_limit"] == SEED_FETCH_MAX_CHARS
    assert out["fetches"][0]["ok"] is True
    assert out["fetches"][0]["source"] == "mediawiki"


def test_expand_seed_urls_leaves_url_when_fetch_fails(monkeypatch):
    monkeypatch.setattr(
        "engine.studio.seed_fetch.socket.getaddrinfo",
        lambda *_a, **_k: [(0, 0, 0, "", ("1.1.1.1", 443))],
    )
    monkeypatch.setattr(
        "engine.studio.seed_fetch.requests.get",
        lambda *_a, **_k: (_ for _ in ()).throw(OSError("nope")),
    )
    seed = "https://en.wikipedia.org/wiki/Missing_Page"
    out = expand_seed_urls(seed)
    assert out["fetched_any"] is False
    assert seed in out["seed"]
    assert out["fetches"][0]["ok"] is False
    assert "Paste the page" in out["fetches"][0]["error"]


def test_fetch_url_text_html_fallback(monkeypatch):
    monkeypatch.setattr(
        "engine.studio.seed_fetch.socket.getaddrinfo",
        lambda *_a, **_k: [(0, 0, 0, "", ("1.1.1.1", 443))],
    )

    def fake_get(url, **_kwargs):
        if "api.php" in url:
            return _FakeResp(status=404, payload=b"missing")
        html = (
            b"<html><head><title>Band</title></head>"
            b"<body><article><p>Indie band from Toronto.</p></article></body></html>"
        )
        return _FakeResp(status=200, payload=html, content_type="text/html")

    monkeypatch.setattr("engine.studio.seed_fetch.requests.get", fake_get)
    row = fetch_url_text("https://example.com/wiki/Sex_Bob-omb")
    assert row["ok"] is True
    assert row["source"] == "html"
    assert "Indie band" in row["text"]


def test_get_bytes_rejects_redirect_to_loopback(monkeypatch):
    from engine.studio.seed_fetch import SeedFetchError, _get_bytes

    monkeypatch.setattr(
        "engine.studio.seed_fetch.socket.getaddrinfo",
        lambda *_a, **_k: [(0, 0, 0, "", ("1.1.1.1", 443))],
    )

    def fake_get(url, **_kwargs):
        if "example.com" in url:
            return _FakeResp(status=302, location="https://127.0.0.1/secret")
        raise AssertionError(f"unexpected url {url}")

    monkeypatch.setattr("engine.studio.seed_fetch.requests.get", fake_get)
    with pytest.raises(SeedFetchError):
        _get_bytes("https://example.com/wiki/Trap")
