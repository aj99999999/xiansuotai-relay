#!/usr/bin/env python3
"""Fetch four world-news RSS feeds from GitHub Actions and store them as JSON."""
from __future__ import annotations

import html
import json
import re
import sys
import time
from datetime import datetime, timezone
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
                return {"ok": True, "items": items, "error": "", "via": meta.get("fallback_name", "direct") if feed_url != meta["url"] else "direct"}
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
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    ok_sources = sum(1 for s in result["sources"].values() if s["ok"])
    print(f"TOTAL ok_sources={ok_sources}/{len(SOURCES)}", flush=True)
    # Keep workflow success on partial failure so JSON is still committed and NAS can log per-source errors.
    return 0

if __name__ == "__main__":
    sys.exit(main())
