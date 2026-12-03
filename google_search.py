"""Google/DuckDuckGo search — robust multi-engine fallback (TANPA API berbayar).

Strategy (prioritas):
1. DuckDuckGo (html.duckduckgo.com) — gratis, rate limit sedang
2. Bing (bing.com/search) — gratis, rate limit longgar
3. Mojeek (mojeek.com) — gratis, rate limit sangat longgar

Google TIDAK dipakai karena sering 429 (rate limit IP).

Filter: scoring-based (0-100), threshold 40.
- Hasil valid (nama cocok + konteks) → lolos
- Hasil sampah (AnyDesk, kamus) → dibuang

Usage:
    from google_search import search_member_news, format_search_results
    results = search_member_news("Rohaman", jabatan="Ketua Komisi I")
"""
from __future__ import annotations

import base64
import random
import re
import time
from urllib.parse import quote_plus, unquote, urlparse, parse_qs

import requests
from bs4 import BeautifulSoup
from rich.console import Console
from rich.console import Group
from rich.table import Table
from rich.text import Text

console = Console()


# =====================================================
# User-Agent pool realistis
# =====================================================
USER_AGENTS = [
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64; rv:122.0) "
    "Gecko/20100101 Firefox/122.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.2 Safari/605.1.15",
]


def _headers(referer: str = "https://duckduckgo.com/") -> dict:
    return {
        "User-Agent": random.choice(USER_AGENTS),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "id-ID,id;q=0.9,en-US;q=0.8,en;q=0.7",
        "Accept-Encoding": "gzip, deflate, br",
        "Referer": referer,
        "DNT": "1",
        "Connection": "keep-alive",
        "Upgrade-Insecure-Requests": "1",
    }


# =====================================================
# Query builder
# =====================================================
def _build_query(name: str, jabatan: str = "") -> str:
    """Build query — quoted nama + konteks Kuningan."""
    name = name.strip()
    parts = [f'"{name}"']

    if jabatan and jabatan not in ("-", ""):
        j_low = jabatan.lower()
        if "sekwan" in j_low or "sekretaris dprd" in j_low:
            parts.append("Sekretaris DPRD")
        elif "ketua dprd" in j_low:
            parts.append("Ketua DPRD")
        elif "kabag" in j_low or "kepala bagian" in j_low:
            m = re.search(r"bagian\s+(\w+(?:\s+\w+)?)", j_low)
            if m:
                parts.append(f'"{m.group(1).title()}"')

    parts.append("Kuningan")
    return " ".join(parts)


def _build_query_simple(name: str) -> str:
    """Query longgar — nama + Kuningan."""
    return f'"{name.strip()}" Kuningan'


# =====================================================
# URL decoders
# =====================================================
def _decode_ddg_url(href: str) -> str:
    if "uddg=" in href:
        m = re.search(r"uddg=([^&]+)", href)
        if m:
            return unquote(m.group(1))
    return href


def _decode_bing_url(href: str) -> str:
    if "bing.com/ck/a" not in href:
        return href
    try:
        parsed = urlparse(href)
        params = parse_qs(parsed.query)
        for key in ("u", "p"):
            if key in params:
                val = params[key][0]
                if val.startswith("a1"):
                    val = val[2:]
                padding = "=" * (-len(val) % 4)
                try:
                    decoded = base64.urlsafe_b64decode(val + padding).decode(
                        "utf-8", errors="replace"
                    )
                    if decoded.startswith(("http://", "https://")):
                        return decoded
                    m = re.search(r"(https?://\S+)", decoded)
                    if m:
                        return m.group(1)
                except Exception:
                    pass
    except Exception:
        pass
    return href


# =====================================================
# Relevance scoring
# =====================================================
GENERIC_KEYWORDS = {
    "cambridge", "merriam-webster", "dictionary", "definisi", "definition",
    "arti kata", "kamus", "wiktionary",
    "anydesk", "anyproxy", "any.do", "anycast", "anyconnect",
    "remote desktop", "vpn", "proxy site",
    "download", "free download", "apk", "mod apk",
}

CONTEXT_KEYWORDS = (
    "kuningan", "dprd", "sekretariat", "kabupaten kuningan",
    "jawa barat", "jabar", "pemkab", "bupati", "wakil rakyat",
    "legislatif", "komisi", "fraksi",
)


def _score_result(title: str, snippet: str, name: str) -> int:
    """Score 0-100. Makin tinggi makin relevan."""
    text = f"{title} {snippet}".lower()
    name_lower = name.lower().strip()
    score = 0

    # Veto generic
    if any(kw in text for kw in GENERIC_KEYWORDS):
        return 0

    # Nama cocok per kata
    name_parts = [p for p in name_lower.split() if len(p) > 2]
    for part in name_parts:
        if part in text:
            score += 30

    # Konteks Kuningan/DPRD
    if any(kw in text for kw in CONTEXT_KEYWORDS):
        score += 20

    # Nama lengkap (bonus)
    if name_lower in text:
        score += 20

    return max(0, min(100, score))


def _is_relevant(
    title: str,
    snippet: str,
    name: str,
    threshold: int = 40,
) -> bool:
    """Threshold-based relevance."""
    return _score_result(title, snippet, name) >= threshold


# =====================================================
# Engine 1: DuckDuckGo (PRIORITAS 1)
# =====================================================
def _search_duckduckgo(
    query: str,
    name: str,
    timeout: int = 15,
) -> list[dict]:
    """DuckDuckGo HTML search — handle 202 dengan cookie warmup."""
    results: list[dict] = []

    session = requests.Session()
    session.headers.update(_headers(referer="https://duckduckgo.com/"))
    try:
        session.get("https://duckduckgo.com/", timeout=10)
        time.sleep(random.uniform(0.5, 1.5))
    except Exception:
        pass

    url = "https://html.duckduckgo.com/html/"
    params = {"q": query, "kl": "id-id"}

    for attempt in range(3):
        try:
            resp = session.get(url, params=params, timeout=timeout)

            if resp.status_code == 202:
                time.sleep(2 ** attempt + random.uniform(1, 3))
                try:
                    session.get("https://duckduckgo.com/", timeout=10)
                except Exception:
                    pass
                continue

            if resp.status_code != 200:
                time.sleep(1.5)
                continue

            soup = BeautifulSoup(resp.text, "lxml")
            for node in soup.select(".result")[:20]:
                title_node = node.select_one(".result__title")
                link_node = node.select_one(".result__a")
                snippet_node = node.select_one(".result__snippet")

                if not title_node or not link_node:
                    continue

                title = title_node.get_text(" ", strip=True)
                href = _decode_ddg_url(link_node.get("href", ""))
                snippet = (
                    snippet_node.get_text(" ", strip=True)
                    if snippet_node else ""
                )

                if not (title and href):
                    continue
                if not _is_relevant(title, snippet, name):
                    continue

                results.append({
                    "title": title,
                    "url": href,
                    "snippet": snippet[:300],
                    "engine": "duckduckgo",
                })

            if results:
                return results

        except Exception:
            if attempt < 2:
                time.sleep(1.0)
            continue

    return results


# =====================================================
# Engine 2: Bing (PRIORITAS 2)
# =====================================================
def _search_bing(
    query: str,
    name: str,
    timeout: int = 15,
) -> list[dict]:
    """Bing search — decode redirect + filter."""
    results: list[dict] = []

    session = requests.Session()
    session.headers.update(_headers(referer="https://www.bing.com/"))
    try:
        session.get("https://www.bing.com/", timeout=10)
        time.sleep(random.uniform(0.3, 0.8))
    except Exception:
        pass

    url = "https://www.bing.com/search"
    params = {"q": query, "setlang": "id", "cc": "ID", "count": "20"}

    try:
        resp = session.get(url, params=params, timeout=timeout)
        if resp.status_code != 200:
            return []

        soup = BeautifulSoup(resp.text, "lxml")
        for node in soup.select("li.b_algo")[:20]:
            title_node = node.select_one("h2 a")
            snippet_node = node.select_one(".b_caption p, .b_snippet")

            if not title_node:
                continue

            title = title_node.get_text(" ", strip=True)
            href = _decode_bing_url(title_node.get("href", ""))
            snippet = (
                snippet_node.get_text(" ", strip=True)
                if snippet_node else ""
            )

            if not (title and href) or not href.startswith("http"):
                continue
            if not _is_relevant(title, snippet, name):
                continue

            results.append({
                "title": title,
                "url": href,
                "snippet": snippet[:300],
                "engine": "bing",
            })

        return results

    except Exception:
        return []


# =====================================================
# Engine 3: Mojeek (PRIORITAS 3 — fallback)
# =====================================================
def _search_mojeek(
    query: str,
    name: str,
    timeout: int = 15,
) -> list[dict]:
    """Mojeek — privacy search engine, rate limit sangat longgar."""
    results: list[dict] = []

    session = requests.Session()
    session.headers.update(_headers(referer="https://www.mojeek.com/"))

    url = "https://www.mojeek.com/search"
    params = {"q": query}

    try:
        resp = session.get(url, params=params, timeout=timeout)
        if resp.status_code != 200:
            return []

        soup = BeautifulSoup(resp.text, "lxml")
        for node in soup.select("ul.results-standard li")[:20]:
            title_node = node.select_one("a.title")
            snippet_node = node.select_one(".s")

            if not title_node:
                continue

            title = title_node.get_text(" ", strip=True)
            href = title_node.get("href", "")
            snippet = (
                snippet_node.get_text(" ", strip=True)
                if snippet_node else ""
            )

            if not title or not href:
                continue
            if href.startswith("/"):
                href = f"https://www.mojeek.com{href}"
            if not href.startswith("http"):
                continue
            if not _is_relevant(title, snippet, name):
                continue

            results.append({
                "title": title,
                "url": href,
                "snippet": snippet[:300],
                "engine": "mojeek",
            })

        return results

    except Exception:
        return []


# =====================================================
# Main entry
# =====================================================
def search_member_news(
    name: str,
    jabatan: str = "",
    max_results: int = 10,
    engine_priority: tuple[str, ...] = (
        "duckduckgo",    # ← prioritas 1
        "bing",          # ← prioritas 2
        "mojeek",        # ← prioritas 3
    ),
) -> list[dict]:
    """Cari berita — DDG → Bing → Mojeek (tanpa Google, tanpa API).

    Google tidak dipakai karena sering 429.
    """
    query = _build_query(name, jabatan)
    query_simple = _build_query_simple(name)

    engines = {
        "duckduckgo": _search_duckduckgo,
        "bing": _search_bing,
        "mojeek": _search_mojeek,
    }

    for engine_name in engine_priority:
        engine_fn = engines.get(engine_name)
        if not engine_fn:
            continue

        try:
            # Query spesifik dulu
            results = engine_fn(query, name)
            if results:
                return results[:max_results]

            # Fallback: query longgar
            if query != query_simple:
                results = engine_fn(query_simple, name)
                if results:
                    return results[:max_results]

        except Exception as exc:
            console.print(f"[dim]⚠️  {engine_name} gagal: {exc}[/dim]")
            continue

    return []


# =====================================================
# Format output
# =====================================================
def format_search_results(results: list[dict]) -> Table | Text:
    """Format hasil search untuk Rich Panel."""
    if not results:
        return Text(
            "(tidak ada hasil relevan dari DuckDuckGo/Bing/Mojeek)\n"
            "  [dim]Coba: --refresh, atau nama mungkin terlalu niche "
            "untuk di-index search engine.[/dim]",
            style="dim yellow",
        )

    engines_used = sorted({r.get("engine", "?") for r in results})
    engine_label = ", ".join(engines_used)

    lines = []
    for i, r in enumerate(results, 1):
        title = r.get("title", "(tanpa judul)")
        url = r.get("url", "")
        snippet = r.get("snippet", "")
        engine = r.get("engine", "?")

        url_display = url[:100] + ("..." if len(url) > 100 else "")

        lines.append(Text.from_markup(
            f"[bold cyan]{i}.[/bold cyan] {title}\n"
            f"   [blue underline]{url_display}[/blue underline]\n"
            f"   [dim]{snippet[:200]}{'...' if len(snippet) > 200 else ''}[/dim]\n"
            f"   [dim]🔍 Engine: {engine}[/dim]"
        ))

    header = Text(
        f"Hasil dari: {engine_label} ({len(results)} item relevan)",
        style="bold green",
    )
    group_items = [header, Text("")]
    for line in lines:
        group_items.append(line)
        group_items.append(Text(""))
    return Group(*group_items)