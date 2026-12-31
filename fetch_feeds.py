#!/usr/bin/env python3
"""Fetch four world-news RSS feeds (and a few public article bodies) from GitHub
Actions and store them as JSON for the home NAS reader.

The four outlets are hard to reach directly from the NAS network. GitHub's
runner can reach three of them; Guardian falls back to Google News RSS (and its
Google News links are left without a body for now). Only public RSS and public
article pages are read — no paywall bypass, no login, no cookies.
"""
from __future__ import annotations

import html
import json
import re
import sys
import time
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin

import feedparser
import requests

SOURCES = {
    "bbc_world": {
        "name": "BBC World",
        "url": "https://feeds.bbci.co.uk/news/world/rss.xml",
        "site": "https://www.bbc.com/news/world",
    },
    "guardian_world": {
        "name": "The Guardian World",
        "url": "https://www.theguardian.com/world/rss",
        "fallback_url": "https://news.google.com/rss/search?q=site:theguardian.com/world&hl=en-US&gl=US&ceid=US:en",
        "fallback_name": "google_news",
        "site": "https://www.theguardian.com/world",
    },
    "aljazeera": {
        "name": "Al Jazeera",
        "url": "https://www.aljazeera.com/xml/rss/all.xml",
        "site": "https://www.aljazeera.com/",
    },
    "dw_world": {
        "name": "DW 德国之声",
        "url": "https://rss.dw.com/rdf/rss-en-world",
        "site": "https://www.dw.com/",
    },
}
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
OUT = Path("data/latest.json")
MAX_ITEMS = 8
MAX_ARTICLE_FETCH = 5
MAX_CONTENT_CHARS = 6000
MIN_CONTENT_CHARS = 250
MAX_HTML_BYTES = 4 * 1024 * 1024


def clean_text(value):
    if not value:
        return ""
    value = re.sub(r"<script\b[^>]*>.*?</script>", " ", value, flags=re.I | re.S)
    value = re.sub(r"<style\b[^>]*>.*?</style>", " ", value, flags=re.I | re.S)
    value = re.sub(r"<[^>]+>", " ", value)
    value = html.unescape(value)
    return re.sub(r"\s+", " ", value).strip()


def find_image(entry, site):
    candidates = []
    for key in ("media_content", "media_thumbnail"):
        for m in entry.get(key) or []:
            if isinstance(m, dict) and m.get("url"):
                candidates.append(m["url"])
    for enc in entry.get("enclosures") or []:
        if isinstance(enc, dict) and enc.get("href") and str(enc.get("type", "")).startswith("image/"):
            candidates.append(enc["href"])
    for key in ("summary", "description", "content"):
        val = entry.get(key)
        if isinstance(val, list):
            val = " ".join(str(x.get("value", "")) for x in val if isinstance(x, dict))
        if isinstance(val, str):
            m = re.search(r'<img[^>]+src=["\']([^"\']+)["\']', val, flags=re.I)
            if m:
                candidates.append(m.group(1))
    for url in candidates:
        url = urljoin(site, url.strip())
        if url.startswith(("http://", "https://")):
            return url
    return ""


# -------------------------- article body extraction --------------------------

_SKIP_TAGS = {
    "script", "style", "noscript", "nav", "footer", "header", "aside", "form",
    "button", "svg", "iframe", "template", "select", "textarea",
}
_BOILERPLATE_RE = re.compile(
    r"(?i)(subscribe|sign up|newsletter|cookies?|advertisement|sponsored|all rights reserved|"
    r"copyright|follow us|download (the )?app|click here|share this|related topics|"
    r"related stories|more from|read more|recommended|getty images|image source|image caption|"
    r"watch:|listen to|enable javascript|we use cookies|privacy policy|terms of use|"
    r"already a subscriber|log in to|create an account|your browser does not support|"
    r"to enjoy the full experience|allow notifications|push notifications|trending now)"
)
_WORD_RE = re.compile(r"[\w\u4e00-\u9fff]")


class _ParagraphParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip_depth = 0
        self.article_depth = 0
        self.main_depth = 0
        self.in_p = False
        self.buf = []
        self.flags = (False, False)
        self.paragraphs = []

    def _flush(self):
        text = re.sub(r"\s+", " ", "".join(self.buf)).strip()
        if len(text) >= 24:
            self.paragraphs.append((text, self.flags[0], self.flags[1]))
        self.in_p = False
        self.buf = []

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in _SKIP_TAGS:
            self.skip_depth += 1
            return
        if tag == "article":
            self.article_depth += 1
        if tag == "main":
            self.main_depth += 1
        if tag == "p" and self.skip_depth == 0:
            if self.in_p:
                self._flush()
            self.in_p = True
            self.buf = []
            self.flags = (self.article_depth > 0, self.main_depth > 0)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in _SKIP_TAGS:
            if self.skip_depth > 0:
                self.skip_depth -= 1
            return
        if tag == "p" and self.in_p:
            self._flush()
        if tag == "article" and self.article_depth > 0:
            self.article_depth -= 1
        if tag == "main" and self.main_depth > 0:
            self.main_depth -= 1

    def handle_data(self, data):
        if self.in_p and self.skip_depth == 0:
            self.buf.append(data)


def _good_para(text):
    if not text or len(text) < 28 or _WORD_RE.search(text) is None:
        return False
    if _BOILERPLATE_RE.search(text):
        return False
    if len(text) < 120 and text.count("|") >= 3:
        return False
    return True


def _dedupe(paras):
    out, seen = [], set()
    for p in paras:
        p = re.sub(r"\s+", " ", html.unescape(p or "")).strip()
        if not _good_para(p):
            continue
        key = p.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(p)
    return out


def _iter_jsonld(obj):
    if isinstance(obj, dict):
        yield obj
        for value in obj.values():
            yield from _iter_jsonld(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from _iter_jsonld(value)


def _jsonld_body(page_html):
    best = ""
    for match in re.finditer(
        r'(?is)<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', page_html
    ):
        raw = match.group(1).strip()
        data = None
        for candidate in (raw, html.unescape(raw)):
            try:
                data = json.loads(candidate)
                break
            except Exception:
                continue
        if data is None:
            continue
        for obj in _iter_jsonld(data):
            body = obj.get("articleBody") if isinstance(obj, dict) else None
            if isinstance(body, str):
                cleaned = re.sub(r"\s+", " ", clean_text(body)).strip()
                if len(cleaned) > len(best):
                    best = cleaned
    return best


def _normalize_paragraphs(text):
    parts = [re.sub(r"[ \t]+", " ", p).strip() for p in re.split(r"\n+", text or "") if p.strip()]
    out = []
    for part in parts:
        if len(part) <= 650:
            out.append(part)
            continue
        buf = ""
        for sentence in re.split(r"(?<=[.!?])\s*", part):
            if len(buf) + len(sentence) > 650 and buf:
                out.append(buf.strip())
                buf = ""
            buf += sentence
        if buf.strip():
            out.append(buf.strip())
    return "\n\n".join(out).strip()


def extract_article(page_html):
    jsonld_text = _normalize_paragraphs(_jsonld_body(page_html))
    parser = _ParagraphParser()
    try:
        parser.feed(page_html)
        parser.close()
    except Exception:
        pass
    article_paras = [t for t, in_article, _ in parser.paragraphs if in_article]
    main_paras = [t for t, _, in_main in parser.paragraphs if in_main]
    all_paras = [t for t, _, _ in parser.paragraphs]
    candidates = [jsonld_text] if jsonld_text else []
    for paras in (article_paras, main_paras, all_paras):
        built = "\n\n".join(_dedupe(paras))
        if built:
            candidates.append(built)
    return max(candidates, key=len) if candidates else ""


def fetch_article_content(link):
    if not link.startswith(("http://", "https://")) or "news.google.com" in link:
        return ""
    try:
        resp = requests.get(
            link,
            headers={
                "User-Agent": UA,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
            },
            timeout=(10, 25),
            stream=True,
            allow_redirects=True,
        )
        if resp.status_code != 200:
            return ""
        chunks, total = [], 0
        for chunk in resp.iter_content(65536):
            if not chunk:
                continue
            chunks.append(chunk)
            total += len(chunk)
            if total > MAX_HTML_BYTES:
                break
        raw = b"".join(chunks)
        encoding = resp.encoding
        if not encoding or encoding.lower() in {"iso-8859-1", "latin-1"}:
            m = re.search(rb'charset=["\']?([a-zA-Z0-9_-]+)', raw[:8192])
            encoding = m.group(1).decode("ascii", "ignore") if m else "utf-8"
        try:
            page = raw.decode(encoding or "utf-8", errors="replace")
        except LookupError:
            page = raw.decode("utf-8", errors="replace")
        text = _normalize_paragraphs(extract_article(page))
        if len(text) < MIN_CONTENT_CHARS:
            return ""
        if len(text) > MAX_CONTENT_CHARS:
            text = text[:MAX_CONTENT_CHARS].rstrip() + "…"
        return text
    except Exception:
        return ""


def _decode_google_news(link):
    """Resolve a Google News RSS redirect to the publisher's original URL."""
    try:
        from googlenewsdecoder import gnewsdecoder

        result = gnewsdecoder(link, interval=0.5, timeout=15.0)
        if isinstance(result, dict) and result.get("success"):
            return (result.get("decoded_url") or "").strip()
    except Exception as exc:  # noqa: BLE001
        print(f"decode google news failed: {type(exc).__name__}: {exc}", flush=True)
    return ""


def fetch_one(key, meta):
    last_err = ""
    urls = [meta["url"]]
    if meta.get("fallback_url"):
        urls.append(meta["fallback_url"])
    for feed_url in urls:
        for attempt in range(3):
            try:
                resp = requests.get(
                    feed_url,
                    headers={"User-Agent": UA, "Accept": "application/rss+xml, application/xml, text/xml, */*"},
                    timeout=25,
                )
                if resp.status_code != 200:
                    last_err = f"HTTP {resp.status_code} ({'fallback' if feed_url != meta['url'] else 'direct'})"
                    break
                parsed = feedparser.parse(resp.content)
                entries = parsed.get("entries") or []
                if not entries:
                    last_err = "RSS 空内容"
                    break
                items = []
                for entry in entries[:MAX_ITEMS]:
                    title = clean_text(entry.get("title", ""))
                    if feed_url != meta["url"]:
                        title = re.sub(r"\s+-\s+The Guardian.*$", "", title).strip()
                    link = (entry.get("link") or "").strip()
                    if not title:
                        continue
                    published = entry.get("published") or entry.get("updated") or ""
                    summary = clean_text(entry.get("summary") or entry.get("description") or "")
                    if not summary:
                        content = entry.get("content") or []
                        if isinstance(content, list) and content:
                            summary = clean_text(content[0].get("value", ""))
                    items.append({
                        "title": title[:300],
                        "link": link,
                        "summary": summary[:450],
                        "published": published[:80],
                        "image_url": find_image(entry, meta["site"])[:1000],
                    })
                via = meta.get("fallback_name", "direct") if feed_url != meta["url"] else "direct"
                # Fetch public article bodies for the newest few items. For Google News
                # fallback feeds, first resolve the redirect to the publisher URL.
                body_count = 0
                for item in items[:MAX_ARTICLE_FETCH]:
                    target = item["link"]
                    if "news.google.com" in target:
                        target = _decode_google_news(target)
                    if not target or "news.google.com" in target:
                        continue
                    body = fetch_article_content(target)
                    if not body:
                        time.sleep(1)
                        body = fetch_article_content(target)
                    if body:
                        item["content"] = body
                        item["resolved_url"] = target[:1000]
                        body_count += 1
                    time.sleep(0.8)
                print(f"{key}: via={via} bodies={body_count}", flush=True)
                return {"ok": True, "items": items, "error": "", "via": via}
            except Exception as exc:
                last_err = f"{type(exc).__name__}: {exc}"
            time.sleep(2 + attempt * 2)
    return {"ok": False, "items": [], "error": last_err[:300], "via": "none"}


def main():
    result = {"fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "sources": {}}
    for key, meta in SOURCES.items():
        r = fetch_one(key, meta)
        result["sources"][key] = {"name": meta["name"], "site": meta["site"], **r}
        print(f"{key}: ok={r['ok']} items={len(r['items'])} error={r['error']}", flush=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(result, ensure_ascii=False, indent=2)
    OUT.write_text(text, encoding="utf-8")
    ok_sources = sum(1 for s in result["sources"].values() if s["ok"])
    print(f"TOTAL ok_sources={ok_sources}/{len(SOURCES)} json_bytes={len(text.encode('utf-8'))}", flush=True)
    # Keep workflow success on partial failure so JSON is still committed and NAS can log per-source errors.
    return 0


if __name__ == "__main__":
    sys.exit(main())
