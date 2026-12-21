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
        "See https://en.wikipedia.org/wiki/Ren_Carver.\n"
        "Also https://en.wikipedia.org/wiki/Ren_Carver and "
        "https://gate-lore.example/wiki/Ashfall_Crossing!"
    )
    urls = extract_seed_urls(seed)
    assert urls == [
        "https://en.wikipedia.org/wiki/Ren_Carver",
        "https://gate-lore.example/wiki/Ashfall_Crossing",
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
    out = validate_fetch_url("https://en.wikipedia.org/wiki/Ren_Carver#Career")
    assert out.startswith("https://en.wikipedia.org/wiki/Ren_Carver")


def test_validate_fetch_url_rejects_loopback_even_if_dns_lies(monkeypatch):
    monkeypatch.setattr(
        "engine.studio.seed_fetch.socket.getaddrinfo",
        lambda *_a, **_k: [(0, 0, 0, "", ("1.1.1.1", 443))],
    )
    with pytest.raises(ValueError):
        validate_fetch_url("https://127.0.0.1/secret")


def test_mediawiki_target_wikipedia_and_fandom():
    wp = mediawiki_target("https://en.wikipedia.org/wiki/Ren_Carver")
    assert wp == ("https://en.wikipedia.org/w/api.php", "Ren_Carver")
    fan = mediawiki_target("https://gate-lore.example/wiki/Ashfall_Crossing")
    assert fan == ("https://gate-lore.example/api.php", "Ashfall_Crossing")


def test_html_to_text_drops_scripts_and_prefers_article():
    html = """
    <html><head><title>Ren Carver — Wiki</title>
    <script>alert(1)</script></head>
    <body>
    <nav>Menu</nav>
    <article><p>Ren keeps the gate.</p><p>She lives at the crossing.</p></article>
    </body></html>
    """
    text, title = html_to_text(html)
    assert title == "Ren Carver"
    assert "gate" in text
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
            extract = "Ren Carver keeps the gate ledger. " * 20
            body = json.dumps({
                "query": {
                    "pages": [{
                        "title": "Ren Carver",
                        "extract": extract,
                    }]
                }
            }).encode("utf-8")
            return _FakeResp(payload=body)
        raise AssertionError(f"unexpected url {url}")

    monkeypatch.setattr("engine.studio.seed_fetch.requests.get", fake_get)
    out = expand_seed_urls("Notes.\nhttps://en.wikipedia.org/wiki/Ren_Carver\n")
    assert out["fetched_any"] is True
    assert "https://en.wikipedia.org/wiki/Ren_Carver" not in out["seed"]
    assert "Ren Carver keeps the gate ledger" in out["seed"]
    assert "Notes." in out["seed"]
    assert out["char_limit"] == SEED_FETCH_MAX_CHARS
    assert out["fetches"][0]["ok"] is True
    assert out["fetches"][0]["source"] == "mediawiki"
    assert out["blocked"] is False


def test_mediawiki_parse_fallback_when_extracts_unavailable(monkeypatch):
    """Fandom often lacks TextExtracts; HTML is Cloudflare-walled — use action=parse."""
    monkeypatch.setattr(
        "engine.studio.seed_fetch.socket.getaddrinfo",
        lambda *_a, **_k: [(0, 0, 0, "", ("1.1.1.1", 443))],
    )

    def fake_get(url, **_kwargs):
        if "prop=extracts" in url or "prop%3Dextracts" in url:
            body = json.dumps({
                "batchcomplete": True,
                "warnings": {
                    "main": {"warnings": "Unrecognized parameters: explaintext, exsectionformat."},
                    "query": {"warnings": 'Unrecognized value for parameter "prop": extracts'},
                },
                "query": {
                    "pages": [{"pageid": 1, "ns": 0, "title": "Frieren Wiki"}],
                },
            }).encode("utf-8")
            return _FakeResp(payload=body)
        if "action=parse" in url or "action%3Dparse" in url:
            if "Frieren_Wiki" in url or "page=Frieren_Wiki" in url:
                html = (
                    '<div class="mw-parser-output">'
                    "<p>Welcome to the Frieren Wiki dedicated to Frieren: Beyond Journey's End.</p>"
                    "<p>Read more. Collaborative community anyone can edit. Recent changes.</p>"
                    "</div>"
                )
                title = "Frieren Wiki"
            else:
                html = "<p>" + (
                    "Frieren is an elven mage who travels decades after the Demon King fell. " * 40
                ) + "</p>"
                title = "Frieren"
            body = json.dumps({
                "parse": {"title": title, "pageid": 1, "text": html},
            }).encode("utf-8")
            return _FakeResp(payload=body)
        if "list=search" in url or "list%3Dsearch" in url:
            body = json.dumps({
                "query": {
                    "search": [
                        {"title": "Frieren Wiki", "pageid": 1},
                        {"title": "Frieren", "pageid": 194},
                        {"title": "Magic", "pageid": 50},
                    ]
                }
            }).encode("utf-8")
            return _FakeResp(payload=body)
        raise AssertionError(f"unexpected url {url}")

    monkeypatch.setattr("engine.studio.seed_fetch.requests.get", fake_get)
    row = fetch_url_text("https://frieren.fandom.com/wiki/Frieren_Wiki")
    assert row["ok"] is True
    assert "mediawiki_parse" in row["source"]
    assert "Frieren" in row["text"]
    assert "Demon King" in row["text"] or "Beyond Journey" in row["text"]
    # Hub enrichment should pull the character page via search + parse.
    assert "hub" in row["source"] or "Elf mage" in row["text"]


def test_mediawiki_hub_enrichment_appends_related_articles(monkeypatch):
    monkeypatch.setattr(
        "engine.studio.seed_fetch.socket.getaddrinfo",
        lambda *_a, **_k: [(0, 0, 0, "", ("1.1.1.1", 443))],
    )
    parse_calls = []

    def fake_get(url, **_kwargs):
        if "prop=extracts" in url:
            return _FakeResp(payload=json.dumps({
                "warnings": {"query": {"warnings": 'Unrecognized value for parameter "prop": extracts'}},
                "query": {"pages": [{"title": "Frieren Wiki"}]},
            }).encode("utf-8"))
        if "list=search" in url:
            return _FakeResp(payload=json.dumps({
                "query": {"search": [{"title": "Frieren"}, {"title": "Himmel"}]},
            }).encode("utf-8"))
        if "action=parse" in url:
            parse_calls.append(url)
            if "Frieren_Wiki" in url or "page=Frieren_Wiki" in url:
                html = (
                    "<p>Welcome to the Frieren Wiki!</p>"
                    "<p>Read more</p><p>Collaborative community anyone can edit</p>"
                    "<p>Recent changes</p>"
                )
                title = "Frieren Wiki"
            elif "Himmel" in url:
                html = "<p>" + ("Himmel was the human hero who led the party. " * 40) + "</p>"
                title = "Himmel"
            else:
                html = "<p>" + ("Frieren is an elven mage who defeated the Demon King. " * 40) + "</p>"
                title = "Frieren"
            return _FakeResp(payload=json.dumps({
                "parse": {"title": title, "text": html},
            }).encode("utf-8"))
        raise AssertionError(url)

    monkeypatch.setattr("engine.studio.seed_fetch.requests.get", fake_get)
    row = fetch_url_text("https://frieren.fandom.com/wiki/Frieren_Wiki")
    assert row["ok"] is True
    assert "elven mage" in row["text"].lower() or "Demon King" in row["text"]
    assert any("Frieren" in u and "parse" in u for u in parse_calls)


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
    assert out["blocked"] is True
    assert "Paste the page" in out["fetches"][0]["error"]


def test_fetch_url_text_html_fallback(monkeypatch):
    monkeypatch.setattr(
        "engine.studio.seed_fetch.socket.getaddrinfo",
        lambda *_a, **_k: [(0, 0, 0, "", ("1.1.1.1", 443))],
    )

    def fake_get(url, **_kwargs):
        if "api.php" in url:
            return _FakeResp(status=404, payload=b"missing")
        prose = ("Free Company from Ashfall. " * 30).encode("utf-8")
        html = (
            b"<html><head><title>Band</title>"
            b'<meta name="description" content="A short blurb."></head>'
            b'<body><nav class="nav">Menu Subscribe</nav>'
            b"<article><p>" + prose + b"</p></article>"
            b'<footer class="footer">Copyright notice</footer></body></html>'
        )
        return _FakeResp(status=200, payload=html, content_type="text/html")

    monkeypatch.setattr("engine.studio.seed_fetch.requests.get", fake_get)
    row = fetch_url_text("https://example.com/wiki/Free_Company")
    assert row["ok"] is True
    assert row["source"] == "html"
    assert "Free Company" in row["text"]
    assert "Subscribe" not in row["text"]
    assert "Copyright" not in row["text"]
    assert "short blurb" not in row["text"].lower()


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


def _public_dns(monkeypatch):
    monkeypatch.setattr(
        "engine.studio.seed_fetch.socket.getaddrinfo",
        lambda *_a, **_k: [(0, 0, 0, "", ("1.1.1.1", 443))],
    )


def test_fetch_url_text_prefers_jsonld_article_over_chrome(monkeypatch):
    _public_dns(monkeypatch)
    article = "Frieren is an elven mage who outlived her party after the Demon King fell. " * 12
    html = (
        "<html><head><title>Guide</title>"
        '<meta property="og:description" content="Short blurb only.">'
        f'<script type="application/ld+json">{{"articleBody": "{article}"}}</script>'
        "</head><body><nav class=\"nav\">Home Forums Subscribe</nav>"
        "<p>Hi.</p></body></html>"
    ).encode("utf-8")

    def fake_get(url, **_kwargs):
        return _FakeResp(status=200, payload=html, content_type="text/html")

    monkeypatch.setattr("engine.studio.seed_fetch.requests.get", fake_get)
    row = fetch_url_text("https://example.com/posts/frieren-guide")
    assert row["ok"] is True
    assert "elven mage" in row["text"]
    assert "Subscribe" not in row["text"]
    assert "Short blurb" not in row["text"]


def test_fetch_url_text_rejects_link_list(monkeypatch):
    _public_dns(monkeypatch)
    items = "".join(f'<li><a href="/p{i}">Page {i}</a></li>' for i in range(30))
    html = f"<html><body><ul>{items}</ul></body></html>".encode("utf-8")

    monkeypatch.setattr(
        "engine.studio.seed_fetch.requests.get",
        lambda *_a, **_k: _FakeResp(status=200, payload=html, content_type="text/html"),
    )
    row = fetch_url_text("https://example.com/all-pages")
    assert row["ok"] is False
    assert "Paste the page" in row["error"]


def test_fetch_url_text_rejects_cloudflare_and_short_meta(monkeypatch):
    _public_dns(monkeypatch)
    wall = b"<html><title>Just a moment...</title><body>Cloudflare browser check</body></html>"
    short = (
        b"<html><head><title>Nope</title>"
        b'<meta name="description" content="A mage."></head>'
        b"<body><p>Hi.</p></body></html>"
    )
    payloads = {"wall": wall, "short": short}

    def fake_get(url, **_kwargs):
        key = "wall" if "wall" in url else "short"
        return _FakeResp(status=200, payload=payloads[key], content_type="text/html")

    monkeypatch.setattr("engine.studio.seed_fetch.requests.get", fake_get)
    wall_row = fetch_url_text("https://example.com/wall")
    short_row = fetch_url_text("https://example.com/short")
    assert wall_row["ok"] is False
    assert short_row["ok"] is False
    assert short_row["text"] == ""


def _stub_crawl_io(monkeypatch):
    from engine.studio.crawl_frontier import RobotsRules

    monkeypatch.setattr(
        "engine.studio.seed_fetch._load_robots",
        lambda *_a, **_k: RobotsRules.allow_all(),
    )
    monkeypatch.setattr("engine.studio.seed_fetch._sitemap_locs", lambda *_a, **_k: [])
    monkeypatch.setattr("engine.studio.seed_fetch._llm_rank_seed_links", lambda *_a, **_k: {})


def test_crawl_mediawiki_follows_links_and_stays_on_wiki(monkeypatch):
    from engine.studio.seed_fetch import crawl_url

    pages = {
        "Frieren_Wiki": ("The party crossed the northern forests after the Demon King fell. " * 12, "Frieren Wiki"),
        "Zoltraak": ("Zoltraak is the offensive magic Frieren uses in battle. " * 12, "Zoltraak"),
        "Himmel": ("Himmel was the hero who led the party. " * 12, "Himmel"),
    }
    links = {
        "Frieren_Wiki": ["Zoltraak", "File:Poster"],
        "Zoltraak": ["Himmel"],
        "Himmel": [],
    }

    def fake_parse(_api, title):
        return pages.get(title.replace(" ", "_"))

    def fake_links(_api, title):
        return links.get(title.replace(" ", "_"), [])

    monkeypatch.setattr("engine.studio.seed_fetch.validate_fetch_url", lambda url: url)
    _stub_crawl_io(monkeypatch)
    monkeypatch.setattr("engine.studio.seed_fetch._mediawiki_parse", fake_parse)
    monkeypatch.setattr("engine.studio.seed_fetch._mediawiki_content_links", fake_links)
    monkeypatch.setattr("engine.studio.seed_fetch._mediawiki_category_members", lambda *_a, **_k: [])
    out = crawl_url("https://frieren.fandom.com/wiki/Frieren_Wiki")
    titles = [page["title"] for page in out["pages"]]
    assert out["ok"] is True
    assert "Zoltraak" in titles
    assert "Himmel" in titles
    assert all(page["url"].startswith("https://frieren.fandom.com/") for page in out["pages"])


def test_crawl_stops_at_page_cap(monkeypatch):
    from engine.studio.seed_fetch import crawl_url

    monkeypatch.setattr("engine.studio.seed_fetch.CRAWL_MAX_PAGES", 1)
    monkeypatch.setattr("engine.studio.seed_fetch.validate_fetch_url", lambda url: url)
    _stub_crawl_io(monkeypatch)
    monkeypatch.setattr(
        "engine.studio.seed_fetch._mediawiki_parse",
        lambda _api, title: ("Zoltraak is an offensive spell used by mages. " * 12, title),
    )
    monkeypatch.setattr(
        "engine.studio.seed_fetch._mediawiki_content_links",
        lambda *_a, **_k: ["Himmel", "Heiter", "Eisen"],
    )
    monkeypatch.setattr("engine.studio.seed_fetch._mediawiki_category_members", lambda *_a, **_k: [])
    out = crawl_url("https://frieren.fandom.com/wiki/Magic")
    assert out["ok"] is True
    assert len(out["pages"]) == 1


def test_crawl_stops_at_time_budget(monkeypatch):
    from engine.studio.seed_fetch import crawl_url

    monkeypatch.setattr("engine.studio.seed_fetch.CRAWL_MAX_SECONDS", 0.01)
    monkeypatch.setattr("engine.studio.seed_fetch.validate_fetch_url", lambda url: url)
    _stub_crawl_io(monkeypatch)

    def slow_parse(_api, title):
        import time
        time.sleep(0.05)
        return ("Zoltraak is an offensive spell used by mages. " * 12, title.replace("_", " "))

    monkeypatch.setattr("engine.studio.seed_fetch._mediawiki_parse", slow_parse)
    monkeypatch.setattr(
        "engine.studio.seed_fetch._mediawiki_content_links",
        lambda *_a, **_k: ["Himmel", "Heiter", "Eisen", "Fern"],
    )
    monkeypatch.setattr("engine.studio.seed_fetch._mediawiki_category_members", lambda *_a, **_k: [])
    out = crawl_url("https://frieren.fandom.com/wiki/Magic")
    assert out["ok"] is True
    assert len(out["pages"]) == 1


def test_crawl_prefers_focus_match_and_category_members(monkeypatch):
    from engine.studio.seed_fetch import crawl_url

    prose = "The northern forests are cold and quiet for most of the year. " * 12
    pages = {
        "Frieren_Wiki": (prose, "Frieren Wiki"),
        "Login": (prose, "Login"),
        "Frieren": (prose, "Frieren"),
        "About": (prose, "About"),
        "Northern_Plateau": (prose, "Northern Plateau"),
    }
    links = {
        "Frieren_Wiki": ["Login", "About", "Frieren", "Category:Locations"],
        "About": ["Login"],
        "Frieren": [],
        "Northern_Plateau": [],
    }

    monkeypatch.setattr("engine.studio.seed_fetch.CRAWL_MAX_PAGES", 4)
    monkeypatch.setattr("engine.studio.seed_fetch.validate_fetch_url", lambda url: url)
    _stub_crawl_io(monkeypatch)
    monkeypatch.setattr(
        "engine.studio.seed_fetch._mediawiki_parse",
        lambda _api, title: pages.get(title.replace(" ", "_")),
    )
    monkeypatch.setattr(
        "engine.studio.seed_fetch._mediawiki_content_links",
        lambda _api, title: links.get(title.replace(" ", "_"), []),
    )
    monkeypatch.setattr(
        "engine.studio.seed_fetch._mediawiki_category_members",
        lambda _api, title: ["Northern Plateau"] if "location" in title.casefold() else [],
    )
    out = crawl_url(
        "https://frieren.fandom.com/wiki/Frieren_Wiki",
        guidance="Frieren and the northern plateau",
    )
    titles = [page["title"] for page in out["pages"]]
    assert out["ok"] is True
    assert "Frieren" in titles
    assert "Northern Plateau" in titles
    assert "Login" not in titles
    assert all(page["url"].startswith("https://frieren.fandom.com/") for page in out["pages"])


def test_crawl_guidance_changes_which_page_is_fetched(monkeypatch):
    from engine.studio.seed_fetch import crawl_url

    prose = "The northern forests are cold and quiet for most of the year. " * 12
    pages = {
        "Start": (prose, "Start"),
        "Frieren": (prose, "Frieren"),
        "About": (prose, "About"),
    }
    links = {"Start": ["About", "Frieren"], "Frieren": [], "About": []}
    monkeypatch.setattr("engine.studio.seed_fetch.CRAWL_MAX_PAGES", 2)
    monkeypatch.setattr("engine.studio.seed_fetch.validate_fetch_url", lambda url: url)
    _stub_crawl_io(monkeypatch)
    monkeypatch.setattr(
        "engine.studio.seed_fetch._mediawiki_parse",
        lambda _api, title: pages.get(title.replace(" ", "_")),
    )
    monkeypatch.setattr(
        "engine.studio.seed_fetch._mediawiki_content_links",
        lambda _api, title: links.get(title.replace(" ", "_"), []),
    )
    monkeypatch.setattr("engine.studio.seed_fetch._mediawiki_category_members", lambda *_a, **_k: [])

    frieren = crawl_url("https://frieren.fandom.com/wiki/Start", guidance="Frieren")
    about = crawl_url("https://frieren.fandom.com/wiki/Start", guidance="About")
    assert [page["title"] for page in frieren["pages"]] == ["Start", "Frieren"]
    assert [page["title"] for page in about["pages"]] == ["Start", "About"]


def test_crawl_html_does_not_leave_host(monkeypatch):
    from engine.studio.seed_fetch import crawl_url

    _public_dns(monkeypatch)
    prose = ("The northern road is lined with old wards. " * 20).encode("utf-8")
    seen = []

    def fake_get(url, **_kwargs):
        seen.append(url)
        if "evil.example" in url:
            raise AssertionError(url)
        if url.rstrip("/").endswith("/Start"):
            html = (
                b"<html><body><article><p>" + prose + b"</p>"
                b"<a href='/Next'>next</a>"
                b"<a href='https://evil.example/secret'>nope</a></article></body></html>"
            )
        else:
            html = b"<html><body><article><p>" + prose + b"</p></article></body></html>"
        return _FakeResp(status=200, payload=html, content_type="text/html")

    monkeypatch.setattr("engine.studio.seed_fetch.requests.get", fake_get)
    monkeypatch.setattr("engine.studio.seed_fetch._llm_rank_seed_links", lambda *_a, **_k: {})
    out = crawl_url("https://example.com/Start")
    assert out["ok"] is True
    assert any(page["url"].rstrip("/").endswith("/Next") for page in out["pages"])
    assert all("evil.example" not in url for url in seen)


def test_expand_seed_urls_blocks_when_any_url_fails(monkeypatch):
    def fake(url):
        if url.endswith("/Good"):
            return {
                "url": url,
                "ok": True,
                "title": "Good",
                "text": "Real article prose. " * 40,
                "source": "html",
                "error": "",
                "chars": 800,
                "truncated": False,
            }
        return {
            "url": url,
            "ok": False,
            "title": "",
            "text": "",
            "source": "",
            "error": "Could not fetch. Paste the page.",
            "chars": 0,
            "truncated": False,
        }

    monkeypatch.setattr("engine.studio.seed_fetch.fetch_url_text", fake)
    out = expand_seed_urls("https://example.com/Good\nhttps://example.com/Bad")
    assert out["blocked"] is True
    assert out["fetched_any"] is True
    assert "https://example.com/Bad" in out["seed"]
    assert "https://example.com/Good" not in out["seed"]
    assert "Real article prose." in out["seed"]


def test_frontier_pops_higher_score_first():
    from engine.studio.crawl_frontier import SCORE_MIN, LinkFrontier, parse_sitemap_locs, score_link

    frontier = LinkFrontier()
    frontier.push(0.2, 0.2, 1, "about")
    frontier.push(1.5, 1.5, 1, "frieren")
    assert frontier.pop().key == "frieren"
    assert frontier.pop().key == "about"
    assert score_link(focus="frieren", label="https://example.com/login", depth=1) < SCORE_MIN
    assert score_link(focus="frieren", label="Frieren", depth=1) > score_link(
        focus="frieren", label="About", depth=1
    )
    locs = parse_sitemap_locs(
        "<urlset><loc>https://example.com/FromMap</loc><loc>https://example.com/FromMap</loc></urlset>"
    )
    assert locs == ["https://example.com/FromMap"]


def test_robots_longest_rule_wins():
    from engine.studio.crawl_frontier import RobotsRules

    rules = RobotsRules.parse("User-agent: *\nDisallow: /secret\nAllow: /secret/public\n")
    assert rules.allows("https://example.com/Start")
    assert rules.allows("https://example.com/secret/public")
    assert rules.allows("https://example.com/secret") is False


def test_filter_llm_ranks_drops_invented_urls():
    from engine.studio.crawl_frontier import filter_llm_ranks

    ranks = filter_llm_ranks(
        ["https://example.com/real", "https://example.com/other"],
        {
            "links": [
                {"url": "https://example.com/real?utm_source=x", "relevance": 0.8},
                {"url": "https://example.com/invented", "relevance": 1},
            ]
        },
    )
    assert ranks == {"https://example.com/real": 0.8}


def test_llm_rank_seed_links_ignores_hallucinations_and_empty(monkeypatch):
    from engine.studio.seed_fetch import _llm_rank_seed_links

    def fake_ask(*_a, **_k):
        return json.dumps({
            "links": [
                {"url": "https://example.com/real", "relevance": 0.8},
                {"url": "https://example.com/invented", "relevance": 1},
            ]
        })

    monkeypatch.setattr("engine.studio.studio_analyst._ask_architect", fake_ask)
    ranks = _llm_rank_seed_links(
        "focus",
        "Title",
        [("https://example.com/real", "Real"), ("https://example.com/other", "Other")],
    )
    assert ranks == {"https://example.com/real": 0.8}

    monkeypatch.setattr("engine.studio.studio_analyst._ask_architect", lambda *_a, **_k: "")
    assert _llm_rank_seed_links(
        "focus",
        "Title",
        [("https://example.com/real", "Real"), ("https://example.com/other", "Other")],
    ) == {}


def test_crawl_llm_rank_prefers_ranked_link(monkeypatch):
    from engine.studio.seed_fetch import crawl_url

    prose = "The northern forests are cold and quiet for most of the year. " * 12
    pages = {"Start": (prose, "Start"), "Alpha": (prose, "Alpha"), "Beta": (prose, "Beta")}
    links = {"Start": ["Alpha", "Beta"], "Alpha": [], "Beta": []}
    monkeypatch.setattr("engine.studio.seed_fetch.CRAWL_MAX_PAGES", 2)
    monkeypatch.setattr("engine.studio.seed_fetch.validate_fetch_url", lambda url: url)
    _stub_crawl_io(monkeypatch)
    monkeypatch.setattr(
        "engine.studio.seed_fetch._mediawiki_parse",
        lambda _api, title: pages.get(title.replace(" ", "_")),
    )
    monkeypatch.setattr(
        "engine.studio.seed_fetch._mediawiki_content_links",
        lambda _api, title: links.get(title.replace(" ", "_"), []),
    )
    monkeypatch.setattr("engine.studio.seed_fetch._mediawiki_category_members", lambda *_a, **_k: [])

    def fake_rank(_focus, _title, candidates, on_progress=None):
        if on_progress:
            on_progress({"phase": "crawl_rank", "message": "Prioritizing links…"})
        return {
            url: 1.0 if url.endswith("/Beta") else 0.0
            for url, _anchor in candidates
        }

    monkeypatch.setattr("engine.studio.seed_fetch._llm_rank_seed_links", fake_rank)
    out = crawl_url("https://frieren.fandom.com/wiki/Start")
    assert [page["title"] for page in out["pages"]] == ["Start", "Beta"]


def test_crawl_skips_robots_disallow_and_reads_sitemap(monkeypatch):
    from engine.studio.seed_fetch import crawl_url

    _public_dns(monkeypatch)
    prose = ("The northern road is lined with old wards. " * 20).encode("utf-8")
    sitemap = (
        b"<?xml version='1.0'?><urlset>"
        b"<loc>https://example.com/FromMap</loc>"
        b"<loc>https://evil.example/nope</loc>"
        b"</urlset>"
    )
    seen = []

    def fake_get(url, **_kwargs):
        seen.append(url)
        if url.endswith("/robots.txt"):
            return _FakeResp(
                status=200,
                payload=b"User-agent: *\nDisallow: /secret\n",
                content_type="text/plain",
            )
        if url.endswith("/sitemap.xml"):
            return _FakeResp(status=200, payload=sitemap, content_type="text/xml")
        if "sitemap_index" in url:
            return _FakeResp(status=404, payload=b"missing", content_type="text/plain")
        if "evil.example" in url or url.rstrip("/").endswith("/secret"):
            raise AssertionError(url)
        html = b"<html><body><article><p>" + prose + b"</p></article></body></html>"
        if url.rstrip("/").endswith("/Start"):
            html = (
                b"<html><body><article><p>" + prose + b"</p>"
                b"<a href='/secret'>secret</a><a href='/Next'>next</a></article></body></html>"
            )
        return _FakeResp(status=200, payload=html, content_type="text/html")

    monkeypatch.setattr("engine.studio.seed_fetch.requests.get", fake_get)
    monkeypatch.setattr("engine.studio.seed_fetch._llm_rank_seed_links", lambda *_a, **_k: {})
    out = crawl_url("https://example.com/Start", guidance="FromMap")
    urls = [page["url"] for page in out["pages"]]
    assert out["ok"] is True
    assert any(url.rstrip("/").endswith("/FromMap") for url in urls)
    assert any(url.rstrip("/").endswith("/Next") for url in urls)
    assert all(not url.rstrip("/").endswith("/secret") for url in seen)


def test_lead_overview_keeps_the_defining_paragraph():
    from engine.studio.seed_fetch import lead_overview

    page = (
        "This is an overview article, listing content appearing in multiple Fallout media.\n\n"
        "\"Feels like you can take on the world in there, doesn't it?\"\n\n"
        "— Paladin Danse, Fallout 4\n\n"
        "Power armor, also referred to as powered armor, is a type of personal infantry suit "
        "intended for combat and heavy-labor roles. Power armor development first began before "
        "the Great War in 2065 by United States defense contractors, including West Tek.\n\n"
        "In the games, power armor is often a valuable and relatively rare commodity.\n\n"
        "Background\n\n"
        "Later models were built by the Enclave and the Brotherhood of Steel."
    )
    overview = lead_overview(page)
    assert overview.startswith("Power armor, also referred to as powered armor")
    assert "West Tek" in overview
    assert "overview article" not in overview
    assert "Paladin Danse" not in overview
    assert "doesn't it" not in overview
    assert "Later models" not in overview


def test_lead_overview_skips_infobox_and_keeps_whole_sentences():
    from engine.studio.seed_fetch import lead_overview

    page = (
        "Developer Bethesda Game Studios\n"
        "Publisher Bethesda Softworks\n"
        "Genre Action role-playing\n"
        "Platform PC\n\n"
        "Fallout is a post-apocalyptic role-playing game set in a wasteland. "
        "The player follows a vault dweller after a nuclear war."
    )
    overview = lead_overview(page)
    assert overview.startswith("Fallout is a post-apocalyptic role-playing game")
    assert "vault dweller" in overview
    assert "Bethesda" not in overview
    assert "Genre" not in overview
    assert not overview.endswith("w")


def test_normalize_crawl_url_strips_tracking(monkeypatch):
    from engine.studio.seed_fetch import normalize_crawl_url

    _public_dns(monkeypatch)
    out = normalize_crawl_url("https://en.wikipedia.org/wiki/Ren_Carver/?utm_source=x&title=keep")
    assert "utm_source" not in out
    assert "title=keep" in out
    assert out.startswith("https://en.wikipedia.org/wiki/Ren_Carver")

