"""Google search untuk anggota DPRD Kuningan — pencarian luas lintas media.

Install dulu:
    pip install googlesearch-python

Feature:
- Cari nama anggota + "DPRD Kuningan" di Google
- Return top N hasil (judul, URL, snippet)
- Fallback ke DuckDuckGo HTML scrape jika googlesearch-python tidak ada
"""
import logging
import re
import time
from urllib.parse import quote_plus, urlparse

import requests
from bs4 import BeautifulSoup

log = logging.getLogger("google_search")


def _search_duckduckgo_html(query: str, num: int = 10) -> list[dict]:
    """Fallback: scrape DuckDuckGo HTML (tidak butuh API key)."""
    try:
        url = f"https://html.duckduckgo.com/html/?q={quote_plus(query)}"
        r = requests.get(
            url,
            timeout=15,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36"
                ),
            },
        )
        if r.status_code != 200:
            log.warning(f"DuckDuckGo HTTP {r.status_code}")
            return []

        soup = BeautifulSoup(r.text, "lxml")
        results = []
        for node in soup.select(".result")[:num]:
            title_node = node.select_one(".result__title a")
            snippet_node = node.select_one(".result__snippet")
            if not title_node:
                continue
            title = title_node.get_text(" ", strip=True)
            href = title_node.get("href", "")
            # DuckDuckGo pakai redirect, ekstrak URL asli
            if "duckduckgo.com/l/?uddg=" in href:
                m = re.search(r"uddg=([^&]+)", href)
                if m:
                    href = requests.utils.unquote(m.group(1))
            results.append({
                "title": title,
                "url": href,
                "snippet": snippet_node.get_text(" ", strip=True) if snippet_node else "",
                "engine": "duckduckgo",
            })
        return results
    except Exception as exc:
        log.error(f"DuckDuckGo gagal: {exc}")
        return []


def _search_googlesearch_python(query: str, num: int = 10) -> list[dict]:
    """Cari via googlesearch-python library (kalau terinstall)."""
    try:
        from googlesearch import search
        results = []
        for url in search(query, num_results=num, lang="id", advanced=True):
            # googlesearch-python 1.x return SearchResult objects
            if hasattr(url, "url"):
                results.append({
                    "title": getattr(url, "title", "") or "",
                    "url": url.url,
                    "snippet": getattr(url, "description", "") or "",
                    "engine": "google",
                })
            else:
                results.append({
                    "title": "", "url": str(url), "snippet": "",
                    "engine": "google",
                })
        return results
    except ImportError:
        return []
    except Exception as exc:
        log.error(f"googlesearch-python gagal: {exc}")
        return []


def search_member_news(
    member_name: str,
    jabatan: str = "",
    num: int = 15,
) -> list[dict]:
    """Cari berita tentang anggota DPRD Kuningan di Google/DDG.

    Args:
        member_name: nama lengkap anggota
        jabatan: jabatan (opsional, untuk konteks pencarian)
        num: jumlah hasil maksimal

    Return: list {title, url, snippet, engine, member_name}
    """
    queries = [
        f'"{member_name}" DPRD Kuningan',
        f'"{member_name}" Kuningan',
        f'"{member_name}"',
    ]
    if jabatan:
        queries.insert(0, f'"{member_name}" "{jabatan}" Kuningan')

    all_results = []
    seen_urls = set()

    for q in queries:
        log.info(f"Google search: {q}")

        # Coba googlesearch-python dulu
        results = _search_googlesearch_python(q, num=num // len(queries) + 2)
        if not results:
            # Fallback DuckDuckGo
            results = _search_duckduckgo_html(q, num=num // len(queries) + 2)

        for r in results:
            if r["url"] in seen_urls:
                continue
            # Skip URL yang tidak relevan
            parsed = urlparse(r["url"])
            if not parsed.scheme or not parsed.netloc:
                continue
            seen_urls.add(r["url"])
            r["member_name"] = member_name
            all_results.append(r)

        time.sleep(0.5)  # rate limit

        if len(all_results) >= num:
            break

    return all_results[:num]


def format_search_results(results: list[dict]) -> str:
    """Format hasil pencarian untuk print di terminal."""
    if not results:
        return "(tidak ada hasil)"
    lines = []
    for i, r in enumerate(results, 1):
        lines.append(f"{i}. {r.get('title', '(tanpa judul)')[:100]}")
        lines.append(f"   🔗 {r.get('url', '')}")
        if r.get("snippet"):
            lines.append(f"   📝 {r['snippet'][:200]}")
        lines.append(f"   🔍 Engine: {r.get('engine', '?')}")
        lines.append("")
    return "\n".join(lines)