"""Resolve https links in an Architect seed into article text (untrusted; fail closed)."""

from __future__ import annotations

import ipaddress
import json
import re
import socket
import threading
import time
from html import unescape
from html.parser import HTMLParser
from typing import Any, Callable, Dict, List, Optional, Tuple

ProgressFn = Optional[Callable[[Dict[str, Any]], None]]
from urllib.parse import parse_qsl, parse_qs, unquote, urlencode, urljoin, urlparse

from engine.studio.crawl_frontier import (
    LLM_CANDIDATE_CAP,
    LLM_RANK_TIMEOUT,
    SCORE_MIN,
    SITEMAP_SEED_CAP,
    LinkFrontier,
    RobotsRules,
    crawl_url_key,
    enqueue_scored,
    filter_llm_ranks,
    parse_sitemap_locs,
    score_link,
    top_scored,
)

import requests

SEED_FETCH_MAX_CHARS = 14000
SEED_FETCH_MAX_URLS = 3
SEED_FETCH_MAX_BYTES = 1_500_000
SEED_FETCH_TIMEOUT = 12.0
SEED_FETCH_MAX_REDIRECTS = 3
SEED_FETCH_MIN_PROSE = 400
CRAWL_MAX_PAGES = 40
CRAWL_MAX_DEPTH = 2
CRAWL_MAX_CHARS = 80_000
CRAWL_MAX_SECONDS = 90.0

_HTTPS_URL_RE = re.compile(r"https://[^\s<>\"')\]]+", re.IGNORECASE)
_TRAIL_PUNCT_RE = re.compile(r"[.,;:!?)\"']+$")
_SKIP_TAGS = frozenset(
    {"script", "style", "noscript", "svg", "nav", "footer", "header", "iframe", "form", "aside", "button"}
)
_BLOCK_TAGS = frozenset(
    {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "pre", "section", "article", "main"}
)
_CHROME_CLASS_RE = re.compile(
    r"(cookie|consent|\bnav(?:bar|igation)?\b|\bmenu\b|sidebar|footer|comment|related|"
    r"breadcrumb|share|social|advert|promo|popup|modal|banner|skip-link|"
    r"mw-editsection|noprint|site-header|site-footer|\btoc\b|pagination)",
    re.I,
)
_CHROME_ROLES = frozenset({"navigation", "banner", "contentinfo", "complementary"})
_JSON_PROSE_KEYS = ("articleBody", "text", "content", "extract", "body", "plainText", "markdown")
_NAV_NEEDLES = (
    "welcome to the",
    "read more",
    "collaborative community",
    "anyone can edit",
    "recent changes",
    "main page",
)
_UA = "ElephantTavern/1.0 (local RP authoring; seed-fetch)"
_HEADERS = {
    "User-Agent": _UA,
    "Accept": "application/json, text/html, application/xhtml+xml, text/plain;q=0.9",
}


class SeedFetchError(ValueError):
    """URL rejected or fetch failed. Message is safe to show in Studio."""


def extract_seed_urls(seed: str) -> List[str]:
    """Unique https URLs in seed order, punctuation stripped, capped."""
    seen = set()
    out: List[str] = []
    for raw in _HTTPS_URL_RE.findall(seed or ""):
        url = _TRAIL_PUNCT_RE.sub("", raw).rstrip("/")
        if url.endswith(")"):
            url = url.rstrip(")")
        key = url.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(url)
        if len(out) >= SEED_FETCH_MAX_URLS:
            break
    return out


def expand_seed_urls(seed: str) -> Dict[str, Any]:
    """Replace each fetchable URL with extracted article text. Does not call the LLM."""
    original = str(seed or "")
    urls = extract_seed_urls(original)
    empty = {
        "seed": original,
        "fetches": [],
        "char_count": len(original),
        "char_limit": SEED_FETCH_MAX_CHARS,
        "clipped": False,
        "fetched_any": False,
        "blocked": False,
    }
    if not urls:
        return empty

    fetches = [fetch_url_text(u) for u in urls]
    ok_rows = [row for row in fetches if row.get("ok")]
    notes_len = len(original)
    for u in urls:
        notes_len = max(0, notes_len - len(u))
    budget = max(0, SEED_FETCH_MAX_CHARS - notes_len)
    per = budget // max(len(ok_rows), 1) if ok_rows else 0

    expanded = original
    for src, row in zip(urls, fetches):
        if not row.get("ok"):
            continue
        text = str(row.get("text") or "").strip()
        truncated = False
        if per and len(text) > per:
            text = text[:per].rstrip() + "\n…"
            truncated = True
        title = str(row.get("title") or "").strip()
        block = f"{title}\n\n{text}".strip() if title else text
        needle = src if src in expanded else str(row.get("url") or "")
        if needle:
            expanded = expanded.replace(needle, block, 1)
        row["truncated"] = truncated
        row["chars"] = len(text)

    clipped = len(expanded) > SEED_FETCH_MAX_CHARS
    if clipped:
        expanded = expanded[:SEED_FETCH_MAX_CHARS].rstrip() + "\n…"

    blocked = any(not row.get("ok") for row in fetches)
    return {
        "seed": expanded,
        "fetches": fetches,
        "char_count": len(expanded),
        "char_limit": SEED_FETCH_MAX_CHARS,
        "clipped": clipped,
        "fetched_any": bool(ok_rows),
        "blocked": blocked,
    }


def fetch_url_text(url: str) -> Dict[str, Any]:
    """Fetch one URL. Never raises — failed rows keep `ok: False`."""
    row: Dict[str, Any] = {
        "url": url,
        "ok": False,
        "title": "",
        "text": "",
        "source": "",
        "truncated": False,
        "chars": 0,
        "error": "",
    }
    try:
        safe = validate_fetch_url(url)
        row["url"] = safe
        mw = mediawiki_target(safe)
        if mw:
            api_url, title = mw
            extracted = _mediawiki_article(api_url, title)
            if extracted:
                body, page_title, source = extracted
                if prose_is_usable(body):
                    row.update(
                        _ok_row(
                            safe,
                            page_title or title.replace("_", " "),
                            body,
                            source,
                        )
                    )
                    return row
        raw, final_url, ctype = _get_bytes(safe)
        if _looks_like_bot_wall(raw):
            raise SeedFetchError("Could not fetch. Paste the page.")
        text, page_title, source = extract_page_text(_decode_body(raw), ctype)
        if not prose_is_usable(text):
            raise SeedFetchError("Could not fetch. Paste the page.")
        row.update(_ok_row(final_url or safe, page_title, text, source))
        return row
    except SeedFetchError as exc:
        row["error"] = str(exc) or "Could not fetch. Paste the page."
        return row
    except Exception:
        row["error"] = "Could not fetch. Paste the page."
        return row


def validate_fetch_url(url: str) -> str:
    """Return a normalized https URL or raise SeedFetchError."""
    raw = str(url or "").strip()
    if not raw:
        raise SeedFetchError("Empty URL.")
    parsed = urlparse(raw)
    if parsed.scheme.lower() != "https":
        raise SeedFetchError("Only https links can be fetched.")
    if parsed.username or parsed.password:
        raise SeedFetchError("Could not fetch. Paste the page.")
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host or host == "localhost" or host.endswith(".local") or host.endswith(".internal"):
        raise SeedFetchError("Could not fetch. Paste the page.")
    if host.endswith(".onion"):
        raise SeedFetchError("Could not fetch. Paste the page.")
    _assert_public_host(host)
    path = parsed.path or "/"
    return f"https://{host}{path}" + (f"?{parsed.query}" if parsed.query else "")


_TRACKING_PARAMS = frozenset({
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "fbclid", "gclid", "ref", "ref_src", "mc_cid", "mc_eid", "_ga",
})
_AUX_CONTENT_TYPES = frozenset({
    "text/plain",
    "text/xml",
    "application/xml",
    "application/xml+sitemap",
    "text/html",
    "application/xhtml+xml",
})


def normalize_crawl_url(url: str) -> str:
    """https URL with tracking params removed. Raises SeedFetchError on SSRF."""
    safe = validate_fetch_url(url)
    parsed = urlparse(safe)
    kept = [
        (key, value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if key.lower() not in _TRACKING_PARAMS
    ]
    path = parsed.path or "/"
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")
    query = urlencode(kept)
    return f"https://{parsed.hostname}{path}" + (f"?{query}" if query else "")


def mediawiki_target(url: str) -> Optional[Tuple[str, str]]:
    """(api_url, title) when the link looks like a MediaWiki article."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    path = unquote(parsed.path or "")
    title = ""
    if "/wiki/" in path:
        title = path.split("/wiki/", 1)[1].strip("/")
        if "/" in title:
            title = title.split("/", 1)[0]
    elif "index.php" in path:
        title = (parse_qs(parsed.query).get("title") or [""])[0]
    title = str(title or "").strip()
    if not title:
        return None
    title = title.replace(" ", "_")
    if host.endswith("wikipedia.org") or host.endswith("wikimedia.org"):
        api = f"https://{host}/w/api.php"
    elif host.endswith("fandom.com") or host.endswith("wikia.com") or host.endswith("wikia.org"):
        api = f"https://{host}/api.php"
    elif "/wiki/" in path:
        api = f"https://{host}/api.php"
    else:
        return None
    return api, title


def html_to_text(raw: str) -> Tuple[str, str]:
    """Readable prose plus a cleaned title. Short pages are returned as-is; the fetch gate decides usability."""
    html = str(raw or "")
    title = _html_title(html)
    scored = _readable_region(html)
    article = ""
    hit = re.search(r"(?is)<article\b[^>]*>(.*)</article>", html)
    if hit:
        article = _readable_region(hit.group(1))
    jsonld = _jsonld_article_body(html)
    best = max((scored, article, jsonld), key=_prose_rank)
    best = re.sub(r"\[\d+\]", "", best)
    best = re.sub(r"\[edit\]", "", best, flags=re.I)
    return _clean_ws(best), title


def extract_page_text(raw: str, content_type: str = "") -> Tuple[str, str, str]:
    """(text, title, source) for HTML, JSON, or plain text. Does not apply the prose gate."""
    ctype = (content_type or "").split(";")[0].strip().lower()
    sample = str(raw or "").lstrip()[:800].lower()
    if ctype in {"text/plain", "text/markdown", "text/x-markdown"} or (
        ctype.startswith("text/") and "html" not in ctype and not sample.startswith("<")
    ):
        return _clean_ws(raw), "", "text"
    if "json" in ctype or sample.startswith("{") or sample.startswith("["):
        text, title = _json_document_text(raw)
        if text:
            return text, title, "json"
    text, title = html_to_text(raw)
    return text, title, "html"


def prose_is_usable(text: str) -> bool:
    """True when extracted text is long enough to ground Architect, and is not a wall or a link list."""
    body = _clean_ws(text)
    if len(body) < SEED_FETCH_MIN_PROSE:
        return False
    if _looks_like_bot_wall(body):
        return False
    if _is_nav_chrome(body):
        return False
    lines = [ln.strip() for ln in body.splitlines() if ln.strip()]
    if len(lines) >= 8:
        short = [ln for ln in lines if len(ln) < 40]
        long_chars = sum(len(ln) for ln in lines if len(ln) >= 40)
        short_chars = sum(len(ln) for ln in short)
        # A few portal labels plus real paragraphs is still an article.
        # A page of short link titles is not.
        if not (long_chars >= SEED_FETCH_MIN_PROSE and long_chars >= short_chars):
            if len(short) / len(lines) > 0.7:
                return False
    return True


def _html_title(html: str) -> str:
    m = re.search(r"<title[^>]*>(.*?)</title>", html or "", re.I | re.S)
    if not m:
        return ""
    title = _clean_ws(unescape(re.sub(r"<[^>]+>", "", m.group(1))))
    return re.sub(r"\s+[—\-–|].*$", "", title).strip() or title


def _prose_rank(text: str) -> int:
    body = _clean_ws(text)
    if not body or _is_nav_chrome(body) or _looks_like_bot_wall(body):
        return 0
    return len(body)


def _readable_region(html: str) -> str:
    parser = _ReadabilityParser()
    try:
        parser.feed(str(html or ""))
        parser.close()
    except Exception:
        pass
    parser._flush()
    return _best_prose_run(parser.blocks)


def _best_prose_run(blocks: List[Tuple[str, int]]) -> str:
    """Densest contiguous run of blocks that are prose, not link lists."""
    """Densest contiguous run of blocks that are prose, not link lists."""
    scores: List[int] = []
    for text, link_chars in blocks:
        n = len(text)
        if n < 8 or (n and link_chars / n > 0.5):
            scores.append(0)
            continue
        scores.append(n - link_chars)
    best_i = best_j = 0
    best = 0
    i = 0
    while i < len(scores):
        if scores[i] <= 0:
            i += 1
            continue
        j = i
        total = 0
        while j < len(scores) and scores[j] > 0:
            total += scores[j]
            j += 1
        if total > best:
            best = total
            best_i, best_j = i, j
        i = max(j, i + 1)
    parts = [blocks[k][0] for k in range(best_i, best_j) if scores[k] > 0]
    return _clean_ws("\n\n".join(parts))


def _jsonld_article_body(html: str) -> str:
    parts: List[str] = []
    for match in re.finditer(
        r"(?is)<script[^>]+type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>",
        html or "",
    ):
        try:
            data = json.loads(match.group(1))
        except Exception:
            continue
        parts.extend(_jsonld_strings(data))
    return _clean_ws("\n\n".join(parts))


def _jsonld_strings(node: Any) -> List[str]:
    out: List[str] = []
    if isinstance(node, list):
        for item in node:
            out.extend(_jsonld_strings(item))
        return out
    if not isinstance(node, dict):
        return out
    body = node.get("articleBody")
    if isinstance(body, str) and body.strip():
        out.append(body.strip())
    for key in ("mainEntity", "@graph"):
        if key in node:
            out.extend(_jsonld_strings(node[key]))
    # A short description is not an article. Only keep long JSON-LD prose fields.
    for key in ("text", "description"):
        val = node.get(key)
        if isinstance(val, str) and len(val.strip()) >= SEED_FETCH_MIN_PROSE:
            out.append(val.strip())
    return out


def _json_document_text(raw: str) -> Tuple[str, str]:
    try:
        data = json.loads(raw)
    except Exception:
        return "", ""
    title = ""
    if isinstance(data, dict):
        title = _clean_ws(str(data.get("title") or data.get("name") or ""))
    parts = _collect_json_prose(data)
    return _clean_ws("\n\n".join(parts)), title


def _collect_json_prose(node: Any, depth: int = 0) -> List[str]:
    if depth > 6:
        return []
    out: List[str] = []
    if isinstance(node, dict):
        for key in _JSON_PROSE_KEYS:
            val = node.get(key)
            if isinstance(val, str) and len(val.strip()) >= 80:
                out.append(val.strip())
        for key, val in node.items():
            if key in _JSON_PROSE_KEYS:
                continue
            if isinstance(val, (dict, list)):
                out.extend(_collect_json_prose(val, depth + 1))
    elif isinstance(node, list):
        for item in node:
            out.extend(_collect_json_prose(item, depth + 1))
    return out


def _is_nav_chrome(text: str) -> bool:
    """Portal chrome without a real article. Used as a reject gate, not as the hub-enrich trigger."""
    body = _clean_ws(text)
    if not body:
        return True
    lower = body.lower()
    nav_hits = sum(1 for needle in _NAV_NEEDLES if needle in lower)
    return len(body) < 2500 and nav_hits >= 2


def _decode_body(raw: bytes | str) -> str:
    if isinstance(raw, str):
        return raw
    return bytes(raw).decode("utf-8", errors="replace")


def _ok_row(url: str, title: str, text: str, source: str) -> Dict[str, Any]:
    body = _clean_ws(text)
    return {
        "ok": True,
        "url": url,
        "title": _clean_ws(title),
        "text": body,
        "source": source,
        "error": "",
        "chars": len(body),
    }


def _assert_public_host(host: str) -> None:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        _assert_public_ip(host)
        return
    try:
        infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise SeedFetchError("Could not fetch. Paste the page.") from exc
    if not infos:
        raise SeedFetchError("Could not fetch. Paste the page.")
    for info in infos:
        _assert_public_ip(info[4][0])


def _assert_public_ip(addr: str) -> None:
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError as exc:
        raise SeedFetchError("Could not fetch. Paste the page.") from exc
    if ip.is_global:
        return
    raise SeedFetchError("Could not fetch. Paste the page.")


def _mediawiki_article(api_url: str, title: str) -> Optional[Tuple[str, str, str]]:
    """Return (body, page_title, source). Prefer TextExtracts; fall back to parse."""
    extracted = _mediawiki_extract(api_url, title)
    if extracted:
        body, page_title = extracted
        source = "mediawiki"
    else:
        parsed = _mediawiki_parse(api_url, title)
        if not parsed:
            return None
        body, page_title = parsed
        source = "mediawiki_parse"
    if _is_wiki_hub_title(page_title or title) or _is_thin_wiki_hub_text(body):
        extra = _mediawiki_hub_enrichment(api_url, page_title or title, body)
        if extra:
            body = f"{body.rstrip()}\n\n{extra}".strip()
            source = f"{source}+hub"
    return body, page_title, source


def _mediawiki_extract(api_url: str, title: str) -> Optional[Tuple[str, str]]:
    q = (
        f"{api_url}?action=query&format=json&formatversion=2"
        f"&prop=extracts&explaintext=1&exsectionformat=plain&redirects=1"
        f"&titles={requests.utils.quote(title)}"
    )
    data = _mediawiki_json(q)
    if not data:
        return None
    # Fandom often lacks TextExtracts; warnings mean extracts are unavailable.
    warnings = data.get("warnings") or {}
    if isinstance(warnings, dict):
        blob = json.dumps(warnings).lower()
        if "extracts" in blob and "unrecognized" in blob:
            return None
    pages = (data.get("query") or {}).get("pages") or []
    if isinstance(pages, dict):
        pages = list(pages.values())
    if not pages or not isinstance(pages, list):
        return None
    page = pages[0] if isinstance(pages[0], dict) else {}
    if page.get("missing") or page.get("invalid"):
        return None
    extract = str(page.get("extract") or "").strip()
    if not extract:
        return None
    page_title = str(page.get("title") or title.replace("_", " ")).strip()
    return extract, page_title


def _mediawiki_parse(api_url: str, title: str) -> Optional[Tuple[str, str]]:
    """Rendered HTML via action=parse — works when TextExtracts is disabled (common on Fandom)."""
    page = title.replace(" ", "_")
    q = (
        f"{api_url}?action=parse&format=json&formatversion=2"
        f"&prop=text&redirects=1&page={requests.utils.quote(page)}"
    )
    data = _mediawiki_json(q)
    if not data:
        return None
    parsed = data.get("parse")
    if not isinstance(parsed, dict):
        return None
    html = parsed.get("text") or ""
    if isinstance(html, dict):
        html = html.get("*") or ""
    html = str(html or "")
    if not html.strip():
        return None
    # Wrap so html_to_text prefers mw-content patterns when present.
    text, _ = html_to_text(f'<div id="mw-content-text">{html}</div>')
    text = _clean_ws(text)
    if not text:
        return None
    page_title = str(parsed.get("title") or title.replace("_", " ")).strip()
    return text, page_title


def _mediawiki_json(url: str) -> Optional[Dict[str, Any]]:
    try:
        payload, _final, _ctype = _get_bytes(url)
    except SeedFetchError:
        return None
    try:
        data = json.loads(payload.decode("utf-8", errors="replace"))
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def _is_wiki_hub_title(title: str) -> bool:
    t = str(title or "").replace("_", " ").strip().lower()
    if not t:
        return False
    if t in {"main page", "mainpage", "main"}:
        return True
    if t.endswith(" wiki") or t.endswith(" wikia"):
        return True
    return False


def _is_thin_wiki_hub_text(text: str) -> bool:
    """Mainpage portals are mostly nav chrome; treat short/nav-heavy extracts as hubs."""
    body = _clean_ws(text)
    if not body:
        return True
    lower = body.lower()
    nav_hits = sum(1 for needle in _NAV_NEEDLES if needle in lower)
    if len(body) < 2500 and nav_hits >= 2:
        return True
    if nav_hits >= 3 and len(body) < 12000:
        return True
    return False


def _theme_query_from_title(title: str) -> str:
    t = str(title or "").replace("_", " ").strip()
    t = re.sub(r"\s+wikia?$", "", t, flags=re.I).strip()
    t = re.sub(r"\s+", " ", t)
    return t


_SKIP_TITLE_PREFIXES = (
    "file:",
    "template:",
    "user:",
    "special:",
    "talk:",
    "mediawiki:",
    "module:",
    "help:",
    "category talk:",
)


def _emit_crawl_progress(
    on_progress: ProgressFn,
    *,
    title: str,
    url: str,
) -> None:
    if not on_progress:
        return
    label = str(title or "").strip() or str(url or "").strip()
    try:
        on_progress({
            "phase": "crawl",
            "message": f"Searching {label}…",
            "title": label,
            "url": url,
        })
    except Exception:
        pass


def crawl_url(
    url: str,
    *,
    on_progress: ProgressFn = None,
    guidance: str = "",
) -> Dict[str, Any]:
    """Same-host best-first crawl. Returns pages or ok False.

    ``guidance`` is author text beside the link. It steers which URLs are
    fetched first. One optional model call may rank links on the seed page.
    """
    try:
        safe = normalize_crawl_url(url)
    except SeedFetchError as exc:
        return {"ok": False, "error": str(exc) or "Could not fetch. Paste the page.", "pages": []}
    try:
        mw = mediawiki_target(safe)
        pages = (
            _crawl_mediawiki(mw[0], mw[1], safe, on_progress=on_progress, guidance=guidance)
            if mw
            else _crawl_html(safe, on_progress=on_progress, guidance=guidance)
        )
    except SeedFetchError as exc:
        return {"ok": False, "error": str(exc) or "Could not fetch. Paste the page.", "pages": []}
    except Exception:
        return {"ok": False, "error": "Could not fetch. Paste the page.", "pages": []}
    usable = [page for page in pages if len(str(page.get("text") or "")) >= SEED_FETCH_MIN_PROSE]
    if not usable:
        return {"ok": False, "error": "Could not fetch. Paste the page.", "pages": []}
    return {"ok": True, "error": "", "pages": usable}


def _skip_wiki_title(title: str) -> bool:
    folded = str(title or "").replace("_", " ").strip().casefold()
    if not folded:
        return True
    return any(folded.startswith(prefix) for prefix in _SKIP_TITLE_PREFIXES)


def _title_key(title: str) -> str:
    return str(title or "").replace("_", " ").strip().casefold()


def _wiki_article_url(host: str, title: str) -> str:
    return f"https://{host}/wiki/{str(title or '').replace(' ', '_')}"


def _focus_text(guidance: str, title: str, url: str = "") -> str:
    text = str(guidance or "").strip()
    if text:
        return text
    themed = _theme_query_from_title(title)
    if themed:
        return themed
    leaf = unquote(urlparse(url).path or "").rstrip("/").split("/")[-1]
    return leaf.replace("_", " ").replace("-", " ")


def _llm_relevance(llm_scores: Dict[str, float], url: str) -> Optional[float]:
    if not llm_scores:
        return None
    key = crawl_url_key(url)
    for ranked, score in llm_scores.items():
        if crawl_url_key(ranked) == key:
            return score
    return None


_RANK_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "links": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "url": {"type": "string"},
                    "relevance": {"type": "number"},
                },
                "required": ["url", "relevance"],
            },
        }
    },
    "required": ["links"],
}


def _parse_rank_json(raw: str) -> Any:
    text = str(raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*", "", text).strip()
        text = re.sub(r"```$", "", text).strip()
    try:
        return json.loads(text)
    except Exception:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        try:
            return json.loads(text[start:end + 1])
        except Exception:
            return []
    return []


def _load_robots(page_url: str) -> RobotsRules:
    """robots.txt for this crawl. Unreachable files allow the rest of the host."""
    host = (urlparse(page_url).hostname or "").lower()
    if not host:
        return RobotsRules.allow_all()
    try:
        raw, _final, _ctype = _get_bytes(
            f"https://{host}/robots.txt",
            extra_types=_AUX_CONTENT_TYPES,
        )
        return RobotsRules.parse(_decode_body(raw))
    except Exception:
        return RobotsRules.allow_all()


def _sitemap_locs(page_url: str) -> List[str]:
    """Same-host sitemap URLs. Missing or broken sitemaps yield an empty list."""
    host = (urlparse(page_url).hostname or "").lower()
    if not host:
        return []
    origin = f"https://{host}"
    queue = [f"{origin}/sitemap.xml", f"{origin}/sitemap_index.xml"]
    seen: set[str] = set()
    out: List[str] = []
    fetched = 0
    while queue and fetched < 4 and len(out) < 200:
        target = queue.pop(0)
        if crawl_url_key(target) in seen:
            continue
        seen.add(crawl_url_key(target))
        try:
            safe = normalize_crawl_url(target)
        except SeedFetchError:
            continue
        if (urlparse(safe).hostname or "").lower() != host:
            continue
        try:
            raw, _final, _ctype = _get_bytes(safe, extra_types=_AUX_CONTENT_TYPES)
        except Exception:
            continue
        fetched += 1
        for loc in parse_sitemap_locs(_decode_body(raw)):
            try:
                safe_loc = normalize_crawl_url(loc)
            except SeedFetchError:
                continue
            if (urlparse(safe_loc).hostname or "").lower() != host:
                continue
            path = (urlparse(safe_loc).path or "").lower()
            if path.endswith(".xml") and safe_loc not in queue and crawl_url_key(safe_loc) not in seen:
                queue.append(safe_loc)
                continue
            out.append(safe_loc)
    return out


def _llm_rank_seed_links(
    focus: str,
    title: str,
    candidates: List[Tuple[str, str]],
    *,
    on_progress: ProgressFn = None,
) -> Dict[str, float]:
    """One architect call ranking seed-page URLs. Empty dict on any failure."""
    rows: List[Tuple[str, str]] = []
    seen: set[str] = set()
    for url, anchor in candidates:
        key = crawl_url_key(url)
        if not key or key in seen:
            continue
        seen.add(key)
        rows.append((url, str(anchor or "")))
        if len(rows) >= LLM_CANDIDATE_CAP:
            break
    if len(rows) < 2:
        return {}
    if on_progress:
        try:
            on_progress({"phase": "crawl_rank", "message": "Prioritizing links…"})
        except Exception:
            pass
    listing = "\n".join(f"- {url} | {anchor}" for url, anchor in rows)
    focus_line = str(focus or "").strip() or "Prefer pages about the setting, people, places, and rules."
    system = (
        "You rank links for a bounded same-site crawl. "
        "Return JSON only. Every url must be copied from the candidate list. "
        "Do not invent URLs."
    )
    user = (
        f"Focus: {focus_line}\n"
        f"Page title: {title or 'unknown'}\n\n"
        f"Candidates:\n{listing}\n\n"
        'Return {"links":[{"url":"https://...","relevance":0.0}]} '
        "with relevance from 0 to 1. Omit links that are navigation, login, or off-topic."
    )

    def _call() -> str:
        from engine.studio.studio_analyst import _ask_architect

        return _ask_architect(
            system,
            user,
            max_tokens=800,
            json_schema=_RANK_SCHEMA,
            json_schema_name="crawl_link_rank",
        )

    holder: Dict[str, str] = {}

    def _run() -> None:
        try:
            holder["raw"] = _call()
        except Exception:
            holder["raw"] = ""

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    thread.join(LLM_RANK_TIMEOUT)
    parsed = _parse_rank_json(holder.get("raw") or "")
    return filter_llm_ranks([url for url, _anchor in rows], parsed)


def _crawl_mediawiki(
    api_url: str,
    start_title: str,
    page_url: str,
    *,
    on_progress: ProgressFn = None,
    guidance: str = "",
) -> List[Dict[str, str]]:
    """Best-first walk of one wiki. Category links expand to members; indexes are ordinary pages."""
    host = (urlparse(page_url).hostname or "").lower()
    rules = _load_robots(page_url)
    if not rules.allows(page_url):
        raise SeedFetchError("Could not fetch. Paste the page.")
    pages: List[Dict[str, str]] = []
    seen: set[str] = set()
    total = 0
    visits = 0
    categories_left = 6
    budget = float(CRAWL_MAX_SECONDS)
    deadline = time.monotonic() + budget if budget > 0 else None

    def room() -> bool:
        if visits >= CRAWL_MAX_PAGES or total >= CRAWL_MAX_CHARS:
            return False
        if deadline is not None and time.monotonic() >= deadline:
            return False
        return True

    def store(title: str) -> str:
        nonlocal total, visits
        if not room():
            return "full"
        key = _title_key(title)
        if not key or key in seen or key.startswith("category:") or _skip_wiki_title(title):
            return "skip"
        article_url = _wiki_article_url(host, title)
        if not rules.allows(article_url):
            return "skip"
        seen.add(key)
        visits += 1
        parsed = _mediawiki_parse(api_url, title.replace(" ", "_"))
        if not parsed:
            return "skip"
        body, page_title = parsed
        label = page_title or title.replace("_", " ")
        if _is_thin_wiki_hub_text(body):
            _emit_crawl_progress(on_progress, title=label, url=article_url)
            return "links_only"
        if total >= CRAWL_MAX_CHARS:
            return "full"
        clip = body[: CRAWL_MAX_CHARS - total]
        if not clip.strip():
            return "skip"
        page_row = {
            "title": label,
            "text": clip,
            "url": article_url,
        }
        pages.append(page_row)
        total += len(clip)
        _emit_crawl_progress(on_progress, title=page_row["title"], url=page_row["url"])
        return "stored"

    def candidates_from(title: str) -> List[Tuple[str, str]]:
        nonlocal categories_left
        found: List[Tuple[str, str]] = []
        for link in _mediawiki_content_links(api_url, title):
            if _title_key(link).startswith("category:"):
                if categories_left <= 0:
                    continue
                categories_left -= 1
                for member in _mediawiki_category_members(api_url, link):
                    if not _skip_wiki_title(member):
                        found.append((member, link))
                continue
            if _skip_wiki_title(link):
                continue
            found.append((link, link.replace("_", " ")))
        return found

    status = store(start_title)
    if status == "full":
        return pages
    focus = _focus_text(guidance, start_title, page_url)
    seed_links = candidates_from(start_title)
    llm_scores = _llm_rank_seed_links(
        focus,
        start_title.replace("_", " "),
        [(_wiki_article_url(host, title), anchor) for title, anchor in seed_links],
        on_progress=on_progress,
    )
    parent0 = score_link(focus=focus, label=start_title, depth=0)
    frontier = LinkFrontier()
    frontier.mark_done(_title_key(start_title))
    sitemap_rows: List[Tuple[float, str]] = []
    for loc in _sitemap_locs(page_url):
        if (urlparse(loc).hostname or "").lower() != host or not rules.allows(loc):
            continue
        target = mediawiki_target(loc)
        if not target:
            continue
        title = target[1]
        if _skip_wiki_title(title):
            continue
        py = score_link(focus=focus, label=title, depth=1)
        if py < SCORE_MIN:
            continue
        sitemap_rows.append((py, title))
    for title in top_scored(sitemap_rows, SITEMAP_SEED_CAP):
        enqueue_scored(
            frontier,
            focus=focus,
            label=title,
            anchor="",
            depth=1,
            parent_score=0.0,
            key=_title_key(title),
            payload={"title": title},
        )
    for title, anchor in seed_links:
        enqueue_scored(
            frontier,
            focus=focus,
            label=title,
            anchor=anchor,
            depth=1,
            parent_score=parent0,
            key=_title_key(title),
            llm_relevance=_llm_relevance(llm_scores, _wiki_article_url(host, title)),
            payload={"title": title},
        )
    while frontier and room():
        item = frontier.pop()
        if item is None:
            break
        title = str(item.payload.get("title") or "")
        page_status = store(title)
        if page_status == "full":
            break
        if item.depth >= CRAWL_MAX_DEPTH or page_status not in ("stored", "links_only"):
            continue
        for child, anchor in candidates_from(title):
            enqueue_scored(
                frontier,
                focus=focus,
                label=child,
                anchor=anchor,
                depth=item.depth + 1,
                parent_score=item.python_score,
                key=_title_key(child),
                payload={"title": child},
            )
    return pages


def _mediawiki_content_links(api_url: str, title: str) -> List[str]:
    """Links as the reader sees them, including links that come from a portal template."""
    page = title.replace(" ", "_")
    parsed = _mediawiki_json(
        f"{api_url}?action=parse&format=json&formatversion=2"
        f"&prop=links&redirects=1&page={requests.utils.quote(page)}"
    )
    raw = (parsed or {}).get("parse", {}).get("links") if isinstance(parsed, dict) else None
    if isinstance(raw, list) and raw:
        out: List[str] = []
        for link in raw:
            if isinstance(link, str):
                name = link.strip()
                ns = 0
            elif isinstance(link, dict):
                name = str(link.get("title") or link.get("*") or "").strip()
                ns = link.get("ns", 0)
            else:
                continue
            if name and ns in (0, 14, "0", "14"):
                out.append(name)
        if out:
            return out
    q = (
        f"{api_url}?action=query&format=json&formatversion=2"
        f"&prop=links&plnamespace=0|14&pllimit=500"
        f"&titles={requests.utils.quote(page)}"
    )
    data = _mediawiki_json(q)
    if not data:
        return []
    pages = (data.get("query") or {}).get("pages") or []
    if isinstance(pages, dict):
        pages = list(pages.values())
    if not pages or not isinstance(pages, list) or not isinstance(pages[0], dict):
        return []
    links = pages[0].get("links") or []
    out = []
    if not isinstance(links, list):
        return out
    for link in links:
        if not isinstance(link, dict):
            continue
        name = str(link.get("title") or "").strip()
        if name:
            out.append(name)
    return out


def _mediawiki_category_members(api_url: str, category_title: str) -> List[str]:
    title = category_title.replace(" ", "_")
    if not title.casefold().startswith("category:"):
        title = f"Category:{title}"
    out: List[str] = []
    cont = ""
    while len(out) < CRAWL_MAX_PAGES:
        q = (
            f"{api_url}?action=query&format=json&formatversion=2"
            f"&list=categorymembers&cmnamespace=0&cmlimit=50"
            f"&cmtitle={requests.utils.quote(title)}"
        )
        if cont:
            q += f"&cmcontinue={requests.utils.quote(cont)}"
        data = _mediawiki_json(q)
        if not data:
            break
        rows = (data.get("query") or {}).get("categorymembers") or []
        if not isinstance(rows, list):
            break
        for row in rows:
            if not isinstance(row, dict):
                continue
            name = str(row.get("title") or "").strip()
            if name and not _skip_wiki_title(name):
                out.append(name)
        cont = str((data.get("continue") or {}).get("cmcontinue") or "")
        if not cont:
            break
    return out


def _crawl_html(
    start_url: str,
    *,
    on_progress: ProgressFn = None,
    guidance: str = "",
) -> List[Dict[str, str]]:
    """Best-first walk of one host. Nav-only pages contribute links and not prose."""
    host = (urlparse(start_url).hostname or "").lower()
    rules = _load_robots(start_url)
    if not rules.allows(start_url):
        raise SeedFetchError("Could not fetch. Paste the page.")
    pages: List[Dict[str, str]] = []
    seen: set[str] = set()
    total = 0
    visits = 0
    budget = float(CRAWL_MAX_SECONDS)
    deadline = time.monotonic() + budget if budget > 0 else None

    def room() -> bool:
        if visits >= CRAWL_MAX_PAGES or total >= CRAWL_MAX_CHARS:
            return False
        if deadline is not None and time.monotonic() >= deadline:
            return False
        return True

    def store(url: str) -> Tuple[str, str, str]:
        """Returns (status, html, title). Status is full, stored, links_only, or skip."""
        nonlocal total, visits
        if not room():
            return "full", "", ""
        try:
            safe = normalize_crawl_url(url)
        except SeedFetchError:
            return "skip", "", ""
        if (urlparse(safe).hostname or "").lower() != host or not rules.allows(safe):
            return "skip", "", ""
        key = crawl_url_key(safe)
        if key in seen:
            return "skip", "", ""
        seen.add(key)
        visits += 1
        try:
            raw, final_url, ctype = _get_bytes(safe)
        except SeedFetchError:
            return "skip", "", ""
        try:
            final = normalize_crawl_url(final_url)
        except SeedFetchError:
            return "skip", "", ""
        if (urlparse(final).hostname or "").lower() != host:
            return "skip", "", ""
        if _looks_like_bot_wall(raw):
            return "skip", "", ""
        decoded = _decode_body(raw)
        text, title, _source = extract_page_text(decoded, ctype)
        label = title or final
        keep = bool(text) and prose_is_usable(text) and not _is_thin_wiki_hub_text(text)
        if keep and total < CRAWL_MAX_CHARS:
            clip = text[: CRAWL_MAX_CHARS - total]
            if clip.strip():
                page_row = {
                    "title": label,
                    "text": clip,
                    "url": final,
                }
                pages.append(page_row)
                total += len(clip)
                _emit_crawl_progress(on_progress, title=page_row["title"], url=page_row["url"])
                return "stored", decoded, label
        if decoded:
            _emit_crawl_progress(on_progress, title=label, url=final)
            return "links_only", decoded, label
        return "skip", "", label

    status, html, title = store(start_url)
    if status == "full":
        return pages
    focus = _focus_text(guidance, title, start_url)
    anchors = _same_host_anchors(html, start_url, host) if html else []
    llm_scores = _llm_rank_seed_links(focus, title, anchors, on_progress=on_progress)
    parent0 = score_link(focus=focus, label=title or start_url, depth=0)
    frontier = LinkFrontier()
    frontier.mark_done(crawl_url_key(start_url))
    sitemap_rows: List[Tuple[float, str]] = []
    for loc in _sitemap_locs(start_url):
        if (urlparse(loc).hostname or "").lower() != host or not rules.allows(loc):
            continue
        py = score_link(focus=focus, label=loc, depth=1)
        if py < SCORE_MIN:
            continue
        sitemap_rows.append((py, loc))
    for loc in top_scored(sitemap_rows, SITEMAP_SEED_CAP):
        enqueue_scored(
            frontier,
            focus=focus,
            label=loc,
            anchor="",
            depth=1,
            parent_score=0.0,
            key=crawl_url_key(loc),
            payload={"url": loc},
        )
    for url, anchor in anchors:
        enqueue_scored(
            frontier,
            focus=focus,
            label=f"{url} {anchor}",
            anchor=anchor,
            depth=1,
            parent_score=parent0,
            key=crawl_url_key(url),
            llm_relevance=_llm_relevance(llm_scores, url),
            payload={"url": url},
        )
    while frontier and room():
        item = frontier.pop()
        if item is None:
            break
        page_url = str(item.payload.get("url") or "")
        page_status, page_html, _page_title = store(page_url)
        if page_status == "full":
            break
        if item.depth >= CRAWL_MAX_DEPTH or page_status not in ("stored", "links_only"):
            continue
        for child, anchor in _same_host_anchors(page_html, page_url, host):
            enqueue_scored(
                frontier,
                focus=focus,
                label=f"{child} {anchor}",
                anchor=anchor,
                depth=item.depth + 1,
                parent_score=item.python_score,
                key=crawl_url_key(child),
                payload={"url": child},
            )
    return pages


_ANCHOR_RE = re.compile(
    r"""<a\b[^>]*?\bhref\s*=\s*["']([^"'#]+)["'][^>]*>(.*?)</a>""",
    re.I | re.S,
)


def _anchor_label(inner: str) -> str:
    return _clean_ws(re.sub(r"<[^>]+>", " ", inner or ""))


def _same_host_anchors(html: str, base_url: str, host: str) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    seen: set[str] = set()
    for href, inner in _ANCHOR_RE.findall(html or ""):
        absolute = urljoin(base_url, href.strip())
        parsed = urlparse(absolute)
        if parsed.scheme.lower() != "https":
            continue
        if (parsed.hostname or "").lower() != host:
            continue
        path = unquote(parsed.path or "").casefold()
        if any(part in path for part in ("/file:", "/special:", "/template:", "/user:", "/category:")):
            continue
        try:
            safe = normalize_crawl_url(absolute)
        except SeedFetchError:
            continue
        key = crawl_url_key(safe)
        if key in seen:
            continue
        seen.add(key)
        out.append((safe, _anchor_label(inner)))
    return out


def _same_host_links(html: str, base_url: str, host: str) -> List[str]:
    return [url for url, _anchor in _same_host_anchors(html, base_url, host)]


def _mediawiki_hub_enrichment(api_url: str, title: str, existing: str) -> str:
    """Pull 1–2 real articles when the user linked a wiki main/hub page."""
    query = _theme_query_from_title(title)
    if not query:
        return ""
    existing_l = (existing or "").lower()
    titles = _mediawiki_search_titles(api_url, query, limit=8)
    if _is_wiki_hub_title(title):
        for extra_title in _mediawiki_search_titles(api_url, f"{query} magic", limit=5):
            if extra_title not in titles:
                titles.append(extra_title)
    blocks: List[str] = []
    seen = {str(title or "").replace("_", " ").strip().lower()}
    for hit in titles:
        hit_title = str(hit or "").strip()
        key = hit_title.lower()
        if not hit_title or key in seen or _is_wiki_hub_title(hit_title):
            continue
        seen.add(key)
        parsed = _mediawiki_parse(api_url, hit_title.replace(" ", "_"))
        if not parsed:
            continue
        body, page_title = parsed
        body = _clean_ws(body)
        if len(body) < 400:
            continue
        # Prefer pages that are not already mostly present in the hub chrome.
        if page_title.lower() in existing_l and len(body) < 1500:
            continue
        blocks.append(f"## {page_title}\n\n{body}")
        if len(blocks) >= 5:
            break
    return "\n\n".join(blocks).strip()


def _mediawiki_search_titles(api_url: str, query: str, *, limit: int = 5) -> List[str]:
    q = (
        f"{api_url}?action=query&format=json&formatversion=2"
        f"&list=search&srlimit={max(1, min(int(limit), 10))}"
        f"&srsearch={requests.utils.quote(query)}"
    )
    data = _mediawiki_json(q)
    if not data:
        return []
    rows = ((data.get("query") or {}).get("search")) or []
    if not isinstance(rows, list):
        return []
    out: List[str] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        title = str(row.get("title") or "").strip()
        if title:
            out.append(title)
    return out


def _looks_like_bot_wall(raw: bytes | str) -> bool:
    sample = raw[:4000] if isinstance(raw, (bytes, bytearray)) else str(raw)[:4000]
    if isinstance(sample, (bytes, bytearray)):
        try:
            sample = sample.decode("utf-8", errors="replace")
        except Exception:
            return False
    lower = sample.lower()
    if "just a moment" in lower and "cloudflare" in lower:
        return True
    if "cf-browser-verification" in lower or "attention required" in lower:
        return True
    return False


def _get_bytes(url: str, *, extra_types: Optional[frozenset] = None) -> Tuple[bytes, str, str]:
    current = validate_fetch_url(url)
    last_err = "Could not fetch. Paste the page."
    for _ in range(SEED_FETCH_MAX_REDIRECTS + 1):
        try:
            resp = requests.get(
                current,
                timeout=SEED_FETCH_TIMEOUT,
                allow_redirects=False,
                headers=_HEADERS,
                stream=True,
            )
        except requests.RequestException as exc:
            raise SeedFetchError("Could not fetch. Paste the page.") from exc
        if resp.is_redirect or resp.status_code in (301, 302, 303, 307, 308):
            loc = (resp.headers.get("Location") or "").strip()
            resp.close()
            if not loc:
                raise SeedFetchError(last_err)
            current = validate_fetch_url(urljoin(current, loc))
            continue
        if resp.status_code >= 400:
            resp.close()
            raise SeedFetchError("Could not fetch. Paste the page.")
        buf = bytearray()
        try:
            for chunk in resp.iter_content(64 * 1024):
                if not chunk:
                    continue
                buf.extend(chunk)
                if len(buf) > SEED_FETCH_MAX_BYTES:
                    raise SeedFetchError("Page too large. Paste the page.")
        finally:
            resp.close()
        ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        allowed = {
            "text/html",
            "application/xhtml+xml",
            "application/json",
            "text/plain",
            "application/javascript",
            "text/javascript",
        }
        if extra_types:
            allowed.update(extra_types)
        if ctype and ctype not in allowed:
            # Some wikis serve api.php JSON as text/javascript or without a type.
            if not ctype.startswith("text/") and "json" not in ctype and "html" not in ctype and "xml" not in ctype:
                raise SeedFetchError("Could not fetch. Paste the page.")
        encoding = resp.encoding or "utf-8"
        try:
            # Keep raw bytes for JSON; callers decode.
            _ = encoding
        except Exception:
            pass
        return bytes(buf), current, ctype
    raise SeedFetchError("Could not fetch. Paste the page.")


class _ReadabilityParser(HTMLParser):
    """Block scorer: chrome and link lists drop out; prose blocks keep a link-char count."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_stack: List[bool] = []
        self._link = 0
        self._buf: List[str] = []
        self._link_chars = 0
        self.blocks: List[Tuple[str, int]] = []

    def _skipping(self) -> bool:
        return bool(self._skip_stack and self._skip_stack[-1])

    def _flush(self) -> None:
        text = _clean_ws(" ".join(self._buf))
        if text:
            self.blocks.append((text, self._link_chars))
        self._buf = []
        self._link_chars = 0

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = (tag or "").lower()
        attr = {str(k or "").lower(): str(v or "") for k, v in attrs}
        ident = f"{attr.get('id', '')} {attr.get('class', '')}"
        role = attr.get("role", "").lower()
        parent = self._skipping()
        chrome = t in _SKIP_TAGS or role in _CHROME_ROLES or bool(_CHROME_CLASS_RE.search(ident))
        self._skip_stack.append(parent or chrome)
        if parent or chrome:
            return
        if t == "a":
            self._link += 1
        if t in _BLOCK_TAGS:
            self._flush()

    def handle_endtag(self, tag: str) -> None:
        t = (tag or "").lower()
        if self._skip_stack:
            skipping = self._skip_stack.pop()
        else:
            skipping = False
        if skipping:
            return
        if t == "a" and self._link:
            self._link -= 1
        if t in _BLOCK_TAGS:
            self._flush()

    def handle_data(self, data: str) -> None:
        if self._skipping():
            return
        s = (data or "").strip()
        if not s:
            return
        self._buf.append(s)
        if self._link:
            self._link_chars += len(s)


def _clean_ws(s: str) -> str:
    text = unescape(str(s or ""))
    text = text.replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def lead_overview(text: str, *, max_chars: int = 700) -> str:
    """First one or two complete sentences of the article lead.

    Hatnotes, pull quotes, and infobox rows (Developer, Genre, Publisher) are skipped.
    The result is never cut in the middle of a word.
    """
    body = _clean_ws(text)
    body = re.sub(r"\[\d+\]", "", body)
    body = re.sub(r"\[(?:non-game|citation needed)[^\]]*\]", "", body, flags=re.I)
    body = _clean_ws(body)
    if not body:
        return ""
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", body) if part.strip()]
    if not paragraphs:
        paragraphs = [body]
    sentences: List[str] = []
    for para in paragraphs:
        if _is_lead_chrome(para) or _is_infobox_dump(para):
            continue
        parts = _lead_sentences(para) or [para]
        for sentence in parts:
            if _is_lead_chrome(sentence) or _is_infobox_dump(sentence):
                continue
            if sentences and sum(len(part) for part in sentences) + len(sentence) > max_chars:
                return _clean_ws(" ".join(sentences))
            sentences.append(sentence)
            if len(sentences) >= 2:
                return _clean_ws(" ".join(sentences))
    overview = _clean_ws(" ".join(sentences))
    if len(overview) <= max_chars:
        return overview
    cut = overview[:max_chars]
    space = cut.rfind(" ")
    if space >= 80:
        cut = cut[:space]
    return cut.rstrip(" ,;:") + "…"


_INFOBOX_LINE_RE = re.compile(
    r"^(?:developer|publisher|platform|genre|edition|expansion|scenario|designer|"
    r"composer|engine|series|director|writer|producer|programmer|artist|"
    r"release date|released|modes?|based on|media type|distributor)\b",
    re.I,
)
_INFOBOX_LABEL_RE = re.compile(
    r"\b(?:developer|publisher|platform|genre|release date|designer|composer|distributor)\b",
    re.I,
)


def _lead_sentences(text: str) -> List[str]:
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z\"“])", str(text or "").strip())
    merged: List[str] = []
    for part in parts:
        part = part.strip()
        if not part:
            continue
        if merged and re.search(r"(?:\b(?:Mr|Mrs|Ms|Dr|St|Jr|Sr)\.)$", merged[-1]):
            merged[-1] = f"{merged[-1]} {part}"
        else:
            merged.append(part)
    return merged


def _is_lead_chrome(para: str) -> bool:
    raw = str(para or "").strip()
    folded = raw.casefold()
    if not folded:
        return True
    if folded.startswith((
        "this is an overview",
        "this article",
        "this page",
        "for other",
        "for the ",
        "not to be confused",
        "main article",
        "see also",
        "contents",
    )):
        return True
    if raw[:1] in {'"', "“", "«", "—", "–", "-"}:
        return True
    if len(raw) < 160 and raw.endswith("?") and " is " not in folded:
        return True
    if len(raw) < 40 and " is " not in folded and " was " not in folded:
        return True
    return False


def _is_infobox_dump(para: str) -> bool:
    """True for a publication infobox flattened into the lead (Developer, Genre, Publisher)."""
    raw = str(para or "").strip()
    if not raw:
        return False
    lines = [line.strip() for line in raw.splitlines() if line.strip()]
    if lines and all(_INFOBOX_LINE_RE.match(line) for line in lines[:4]):
        return True
    if _INFOBOX_LINE_RE.match(raw):
        return True
    return len(_INFOBOX_LABEL_RE.findall(raw)) >= 2
