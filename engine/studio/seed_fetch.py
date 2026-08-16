"""Resolve https links in an Architect seed into article text.

Not a crawl: at most a few URLs, same character budget the architect already uses.
Fetched text is untrusted import data. Fail closed — leave the URL in the seed.
"""

from __future__ import annotations

import ipaddress
import json
import re
import socket
from html import unescape
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, unquote, urljoin, urlparse

import requests

SEED_FETCH_MAX_CHARS = 14000
SEED_FETCH_MAX_URLS = 3
SEED_FETCH_MAX_BYTES = 1_500_000
SEED_FETCH_TIMEOUT = 12.0
SEED_FETCH_MAX_REDIRECTS = 3

_HTTPS_URL_RE = re.compile(r"https://[^\s<>\"')\]]+", re.IGNORECASE)
_TRAIL_PUNCT_RE = re.compile(r"[.,;:!?)\"']+$")
_SKIP_TAGS = frozenset(
    {"script", "style", "noscript", "svg", "nav", "footer", "header", "iframe", "form"}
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


def seed_has_fetchable_urls(seed: str) -> bool:
    return bool(extract_seed_urls(seed))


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

    return {
        "seed": expanded,
        "fetches": fetches,
        "char_count": len(expanded),
        "char_limit": SEED_FETCH_MAX_CHARS,
        "clipped": clipped,
        "fetched_any": bool(ok_rows),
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
            extracted = _mediawiki_extract(api_url, title)
            if extracted:
                body, page_title = extracted
                row.update(_ok_row(safe, page_title or title.replace("_", " "), body, "mediawiki"))
                return row
        html, final_url = _get_bytes(safe)
        text, page_title = html_to_text(html)
        if not text:
            raise SeedFetchError("No article text. Paste the page.")
        row.update(_ok_row(final_url or safe, page_title, text, "html"))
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
    html = str(raw or "")
    title = ""
    m = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
    if m:
        title = _clean_ws(unescape(re.sub(r"<[^>]+>", "", m.group(1))))
        title = re.sub(r"\s+[—\-–|].*$", "", title).strip() or title

    chunk = html
    for pattern in (
        r'(?is)<div[^>]*id=["\']mw-content-text["\'][^>]*>(.*)$',
        r"(?is)<article\b[^>]*>(.*)</article>",
        r"(?is)<main\b[^>]*>(.*)</main>",
    ):
        hit = re.search(pattern, html)
        if hit:
            chunk = hit.group(1)
            break

    parser = _HTMLTextParser()
    try:
        parser.feed(chunk)
        parser.close()
    except Exception:
        pass
    text = _clean_ws(unescape(parser.text))
    text = re.sub(r"\[\d+\]", "", text)
    text = re.sub(r"\[edit\]", "", text, flags=re.I)
    return text.strip(), title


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
        _assert_public_ip(host)
        return
    except ValueError:
        pass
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


def _mediawiki_extract(api_url: str, title: str) -> Optional[Tuple[str, str]]:
    q = (
        f"{api_url}?action=query&format=json&formatversion=2"
        f"&prop=extracts&explaintext=1&exsectionformat=plain&redirects=1"
        f"&titles={requests.utils.quote(title)}"
    )
    try:
        payload, _final = _get_bytes(q)
    except SeedFetchError:
        return None
    try:
        data = json.loads(payload.decode("utf-8", errors="replace"))
    except Exception:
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


def _get_bytes(url: str) -> Tuple[bytes, str]:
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
        if ctype and ctype not in (
            "text/html",
            "application/xhtml+xml",
            "application/json",
            "text/plain",
            "application/javascript",
            "text/javascript",
        ):
            # Some wikis serve api.php JSON as text/javascript or without a type.
            if not ctype.startswith("text/") and "json" not in ctype and "html" not in ctype:
                raise SeedFetchError("Could not fetch. Paste the page.")
        encoding = resp.encoding or "utf-8"
        try:
            # Keep raw bytes for JSON; callers decode.
            _ = encoding
        except Exception:
            pass
        return bytes(buf), current
    raise SeedFetchError("Could not fetch. Paste the page.")


class _HTMLTextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip = 0
        self._parts: List[str] = []

    @property
    def text(self) -> str:
        return " ".join(self._parts)

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = (tag or "").lower()
        if t in _SKIP_TAGS:
            self._skip += 1
            return
        if self._skip:
            return
        if t in {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "blockquote"}:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        t = (tag or "").lower()
        if t in _SKIP_TAGS and self._skip:
            self._skip -= 1
            return
        if self._skip:
            return
        if t in {"p", "div", "li", "tr", "h1", "h2", "h3", "h4"}:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        s = (data or "").strip()
        if s:
            self._parts.append(s)


def _clean_ws(s: str) -> str:
    text = unescape(str(s or ""))
    text = text.replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()
