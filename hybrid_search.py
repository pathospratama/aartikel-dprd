#!/usr/bin/env python3
"""
hybrid_search.py
Mesin Pencarian Hibrida & Multi-Engine Web Search Gratis
Mendukung Mode FULL (menyeluruh) & Mode INCREMENTAL (cepat untuk pembaruan harian/mingguan)
Tanpa Batasan Pemotongan (Unlimited Results) untuk Pipeline Scraper Berita DPRD Kuningan.
"""

from __future__ import annotations

import base64
import hashlib
import importlib
import json
import logging
import random
import re
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple, Union

import requests
from bs4 import BeautifulSoup

try:
    from ddgs import DDGS
except ImportError:
    try:
        DDGS = getattr(importlib.import_module("duckduckgo_search"), "DDGS", None)
    except (ImportError, AttributeError):
        DDGS = None

try:
    from googlesearch import search as google_web_search
except ImportError:
    google_web_search = None

logger = logging.getLogger("hybrid_search")

CACHE_DIR = Path("search_cache")
CACHE_TTL_FULL_SECONDS = 6 * 3600       # 6 jam untuk mode FULL
CACHE_TTL_INC_SECONDS = 30 * 60         # 30 menit untuk mode INCREMENTAL harian/mingguan

PER_ENGINE_FETCH_LIMIT = 30

USER_AGENTS = [
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
]

# 21 Portal media lokal & regional Jawa Barat/Kuningan untuk targeted site search gratis
LOCAL_NEWS_SITES = [
    "dprd.kuningankab.go.id",
    "kuninganmass.com",
    "radarkuningan.disway.id",
    "ciremaitoday.com",
    "kuninganreligi.com",
    "inilahkuningan.com",
    "kuninganjabarinfo.id",
    "kuningan.inews.id",
    "kabarkuningan.pikiran-rakyat.com",
    "mediaidentitas.com",
    "kuningannews.com",
    "potretkuningan.com",
    "mediakuningan.com",
    "cirebon.tribunnews.com",
    "jabar.tribunnews.com",
    "radarcirebon.disway.id",
    "kuningankab.go.id",
    "benangmerah.co.id",
    "fajarnews.com",
    "sindonews.com",
    "detik.com",
]

EXCLUDED_DOMAINS = {
    "facebook.com",
    "m.facebook.com",
    "instagram.com",
    "twitter.com",
    "x.com",
    "tiktok.com",
    "youtube.com",
    "youtu.be",
    "linkedin.com",
    "pinterest.com",
    "shopee.co.id",
    "tokopedia.com",
    "bukalapak.com",
    "bing.com",
    "google.com",
    "yahoo.com",
    "pejabat.id",
    "lezen.id",
    "goodkind.id",
    "jariungu.com",
    "kpu.go.id",
    "infopemilu.kpu.go.id",
    "peri.id",
    "peri.com",
    "peri.ltd.uk",
    "kbbi.co.id",
}

EXCLUDED_URL_PATTERNS = (
    "/profil/",
    "/profil-calon/",
    "/anggota/",
    "/indeks/",
    "/tag/",
    "/category/",
    "/author/",
    "/page/",
)

EXCLUDED_EXACT_PATHS = {
    "/anggota",
    "/profil",
    "/berita",
    "/beritas",
    "/indeks",
}


# ==============================================================================
# 1. UTILITAS NORMALISASI TEKS, DEKODE REDIRECT & CACHE
# ==============================================================================

def _normalize_space(text: Any) -> str:
    if text is None:
        return ""
    if isinstance(text, dict):
        parts = [
            str(text.get("title") or ""),
            str(text.get("content") or ""),
            str(text.get("summary") or ""),
        ]
        text = " ".join(p for p in parts if p)
    elif not isinstance(text, str):
        text = str(text)
    return re.sub(r"\s+", " ", text).strip()


def normalize_article_url(url: str) -> str:
    if not url:
        return ""
    raw_u = url.split("#")[0].strip()
    return re.sub(r"[?&]page=\d+$", "", raw_u).rstrip("/")


def _strip_titles_and_degrees(full_name: str) -> str:
    """Menghapus gelar depan (H., Hj., Drs., Dr., Ir.) dan gelar belakang (, S.E., M.Si., dll.)."""
    if not full_name:
        return ""
    base = full_name.split(",")[0].strip()
    prefixes = r"^(?:(?:Drs?|Dra|Ir|Prof|H|Hj|KH|K\.H|Brigjen|Mayjen|Kol|AKBP)\.\s*)+"
    cleaned = re.sub(prefixes, "", base, flags=re.IGNORECASE).strip()
    return _normalize_space(cleaned)


def _decode_bing_redirect_url(url: str) -> str:
    """Mengubah tautan redirect Bing menjadi URL halaman tujuan asli."""
    if not url:
        return ""
    try:
        parsed = urllib.parse.urlparse(url)
        if "bing.com" in parsed.netloc.lower() and parsed.path.startswith("/ck/a"):
            qs = urllib.parse.parse_qs(parsed.query)
            u_vals = qs.get("u") or []
            if u_vals:
                encoded = u_vals[0]
                if encoded.startswith("a1"):
                    b64_part = encoded[2:]
                    pad = len(b64_part) % 4
                    if pad:
                        b64_part += "=" * (4 - pad)
                    decoded = base64.urlsafe_b64decode(b64_part).decode("utf-8", errors="ignore")
                    if decoded.startswith(("http://", "https://")):
                        return decoded.strip()
    except Exception:
        pass
    return url


def _extract_domain(url: str) -> str:
    try:
        netloc = urllib.parse.urlparse(url).netloc.lower()
        return netloc.removeprefix("www.")
    except Exception:
        return ""


def _is_valid_target_url(url: str) -> bool:
    if not url or not url.startswith(("http://", "https://")):
        return False
    parsed = urllib.parse.urlparse(url)
    domain = parsed.netloc.lower().removeprefix("www.")
    if not domain or domain in EXCLUDED_DOMAINS:
        return False

    path_lower = parsed.path.rstrip("/").lower()
    if path_lower in EXCLUDED_EXACT_PATHS or not path_lower:
        return False
    if any(pat in parsed.path.lower() for pat in EXCLUDED_URL_PATTERNS):
        return False

    if domain.startswith("desa-") and domain.endswith(".kuningankab.go.id"):
        return False

    lower_url = url.lower()
    if lower_url.endswith((".pdf", ".doc", ".docx", ".xls", ".xlsx", ".zip", ".jpg", ".png")):
        return False
    return True


def _cache_path(query: str, mode: str) -> Path:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(f"{mode}::{query.lower().strip()}".encode("utf-8")).hexdigest()[:24]
    return CACHE_DIR / f"websearch_{digest}.json"


def _load_cache(
    query: str,
    mode: str,
    incremental: bool = False,
    refresh_cache: bool = False,
) -> Optional[List[Dict[str, Any]]]:
    if refresh_cache:
        return None
    path = _cache_path(query, mode)
    if not path.exists():
        return None
    ttl = CACHE_TTL_INC_SECONDS if incremental else CACHE_TTL_FULL_SECONDS
    try:
        age = time.time() - path.stat().st_mtime
        if age > ttl:
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return data
    except Exception:
        return None
    return None


def _save_cache(query: str, mode: str, results: List[Dict[str, Any]]) -> None:
    try:
        path = _cache_path(query, mode)
        path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as exc:
        logger.debug(f"Gagal menyimpan cache pencarian: {exc}")


# ==============================================================================
# 2. PEMBANGUN KUERI IDENTITAS (MODE FULL VS MODE INCREMENTAL)
# ==============================================================================

def build_member_search_queries(member: Dict[str, Any], incremental: bool = False) -> List[str]:
    """
    - Mode FULL: menyusun seluruh 7 lapisan kueri (kelembagaan, jabatan/fraksi,
      21 portal media Kuningan, berita umum, dan gelar lengkap).
    - Mode INCREMENTAL: menyusun 2 kueri utama berkecepatan tinggi untuk berita terbaru.
    """
    raw_name = _normalize_space(member.get("full_name") or member.get("name") or "")
    clean_name = _strip_titles_and_degrees(raw_name)
    position = _normalize_space(member.get("position") or member.get("jabatan") or "")
    faction = _normalize_space(member.get("faction") or member.get("fraksi") or "")
    group = _normalize_space(member.get("group") or member.get("role_group") or "DPRD")

    queries: List[str] = []
    seen = set()

    def _add(q: str) -> None:
        qn = _normalize_space(q)
        if qn and qn.lower() not in seen:
            seen.add(qn.lower())
            queries.append(qn)

    if not clean_name:
        return queries

    is_asn = "ASN" in group.upper() or "STAF" in group.upper()

    if incremental:
        if is_asn:
            _add(f'"{clean_name}" "Sekretariat DPRD" Kuningan')
        else:
            _add(f'"{clean_name}" "DPRD Kuningan"')
        top_sites = " OR ".join(f"site:{s}" for s in LOCAL_NEWS_SITES[:10])
        _add(f'"{clean_name}" ({top_sites})')
        return queries

    # Mode FULL (menyeluruh)
    if is_asn:
        _add(f'"{clean_name}" "Sekretariat DPRD" Kuningan')
        if position:
            _add(f'"{clean_name}" "{position}" Kuningan')
        _add(f'"{clean_name}" "DPRD Kuningan"')
    else:
        _add(f'"{clean_name}" "DPRD Kuningan"')
        if position:
            _add(f'"{clean_name}" "{position}" Kuningan')
        elif faction:
            _add(f'"{clean_name}" "{faction}" Kuningan')

    site_group_1 = " OR ".join(f"site:{s}" for s in LOCAL_NEWS_SITES[:7])
    site_group_2 = " OR ".join(f"site:{s}" for s in LOCAL_NEWS_SITES[7:14])
    site_group_3 = " OR ".join(f"site:{s}" for s in LOCAL_NEWS_SITES[14:])

    _add(f'"{clean_name}" ({site_group_1})')
    _add(f'"{clean_name}" ({site_group_2})')
    _add(f'"{clean_name}" ({site_group_3})')

    _add(f'"{clean_name}" berita Kuningan')
    if raw_name and raw_name.lower() != clean_name.lower():
        _add(f'"{raw_name}" Kuningan')

    return queries


# ==============================================================================
# 3. MESIN PENCARI GRATIS: YAHOO (DDGS) + BING WEB + GOOGLE WEB
# ==============================================================================

def search_ddgs_free(
    query: str,
    max_results: int = PER_ENGINE_FETCH_LIMIT,
    backend: str = "yahoo",
    timelimit: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Pencarian web gratis via pustaka ddgs (backend='yahoo' agar bebas timeout Startpage)."""
    if DDGS is None:
        return []
    results: List[Dict[str, Any]] = []
    try:
        with DDGS(timeout=10) as ddgs:
            raw = ddgs.text(
                query,
                region="id-id",
                safesearch="off",
                timelimit=timelimit,
                backend=backend,
                max_results=max_results,
            )
            for item in raw or []:
                raw_url = _normalize_space(item.get("href") or item.get("url") or "")
                url = _decode_bing_redirect_url(raw_url)
                if not _is_valid_target_url(url):
                    continue
                snippet = _normalize_space(item.get("body") or item.get("snippet") or "")
                results.append({
                    "title": _normalize_space(item.get("title") or ""),
                    "url": url,
                    "summary": snippet,
                    "snippet": snippet,
                    "source": _extract_domain(url),
                    "search_engine": "ddgs_yahoo",
                })
    except Exception as exc:
        logger.debug(f"[DDGS-{backend}] Gagal untuk '{query}': {exc}")
    return results


def search_bing_html_free(
    query: str,
    max_results: int = PER_ENGINE_FETCH_LIMIT,
    incremental: bool = False,
) -> List[Dict[str, Any]]:
    """Scraper HTML gratis langsung ke Bing Web Search (dengan filter 7 hari terakhir pada incremental)."""
    results: List[Dict[str, Any]] = []
    encoded_q = urllib.parse.quote_plus(query)
    freshness = "&filters=ex1%3a%22ez2%22" if incremental else ""
    url = f"https://www.bing.com/search?q={encoded_q}&setlang=id&cc=ID&count={max_results}{freshness}"
    headers = {
        "User-Agent": random.choice(USER_AGENTS),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "id-ID,id;q=0.9,en-US;q=0.8",
    }
    try:
        resp = requests.get(url, headers=headers, timeout=12)
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.text, "lxml")
        for li in soup.select("li.b_algo"):
            a_tag = li.select_one("h2 a")
            p_tag = li.select_one(".b_caption p")
            if not a_tag:
                continue
            raw_href = _normalize_space(a_tag.get("href") or "")
            href = _decode_bing_redirect_url(raw_href)
            if not _is_valid_target_url(href):
                continue
            snippet = _normalize_space(p_tag.get_text(" ", strip=True)) if p_tag else ""
            results.append({
                "title": _normalize_space(a_tag.get_text(" ", strip=True)),
                "url": href,
                "summary": snippet,
                "snippet": snippet,
                "source": _extract_domain(href),
                "search_engine": "bing_web",
            })
    except Exception as exc:
        logger.debug(f"[Bing-HTML] Gagal untuk '{query}': {exc}")
    return results


def search_google_web_free(query: str, max_results: int = PER_ENGINE_FETCH_LIMIT) -> List[Dict[str, Any]]:
    """Pencarian organik Google Web Search gratis tanpa API key."""
    if google_web_search is None:
        return []
    results: List[Dict[str, Any]] = []
    try:
        for item in google_web_search(query, num_results=max_results, lang="id", advanced=True):
            url = _normalize_space(getattr(item, "url", "") or "")
            if not _is_valid_target_url(url):
                continue
            snippet = _normalize_space(getattr(item, "description", "") or "")
            results.append({
                "title": _normalize_space(getattr(item, "title", "") or ""),
                "url": url,
                "summary": snippet,
                "snippet": snippet,
                "source": _extract_domain(url),
                "search_engine": "google_web",
            })
    except Exception as exc:
        logger.debug(f"[Google-Web] Gagal untuk '{query}': {exc}")
    return results


def multi_engine_web_search(
    query: str,
    max_results: Optional[int] = None,
    incremental: bool = False,
    refresh_cache: bool = False,
    timelimit_override: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Menggabungkan seluruh hasil dari Yahoo (DDGS) + Bing Web + Google Web Search
    tanpa pemotongan daftar hasil.
    """
    mode_key = "inc" if incremental else "full"
    cached = _load_cache(query, mode_key, incremental=incremental, refresh_cache=refresh_cache)
    if cached is not None:
        return cached if max_results is None else cached[:max_results]

    timelimit = timelimit_override or ("w" if incremental else None)
    fetch_count = 15 if incremental else (
        max_results if (max_results and max_results > PER_ENGINE_FETCH_LIMIT) else PER_ENGINE_FETCH_LIMIT
    )

    combined: List[Dict[str, Any]] = []
    seen_urls = set()

    def _merge(items: List[Dict[str, Any]]) -> None:
        for item in items:
            clean_u = normalize_article_url(item.get("url", ""))
            if clean_u and clean_u not in seen_urls:
                seen_urls.add(clean_u)
                item = dict(item)
                item["url"] = clean_u
                combined.append(item)

    _merge(search_ddgs_free(query, max_results=fetch_count, backend="yahoo", timelimit=timelimit))
    time.sleep(random.uniform(0.15, 0.30) if incremental else random.uniform(0.3, 0.6))

    _merge(search_bing_html_free(query, max_results=fetch_count, incremental=incremental))
    if not incremental:
        time.sleep(random.uniform(0.3, 0.7))
        _merge(search_google_web_free(query, max_results=fetch_count))

    if combined:
        _save_cache(query, mode_key, combined)

    return combined if max_results is None else combined[:max_results]


# ==============================================================================
# 4. FUNGSI UTAMA UNTUK PIPELINE (IDENTITY SEARCH & ENTITY DETECTION)
# ==============================================================================

def _is_relevant_candidate(hit: Dict[str, Any], clean_name: str) -> bool:
    """Memastikan hasil pencarian berkaitan dengan nama anggota yang dicari."""
    blob = f"{hit.get('title', '')} {hit.get('summary', '')} {hit.get('url', '')}".lower()
    name_l = clean_name.lower()
    if name_l in blob:
        return True
    name_parts = [p for p in name_l.split() if len(p) >= 3]
    if len(name_parts) >= 2 and all(p in blob for p in name_parts):
        return True
    return False


def search_member_news(
    member: Dict[str, Any],
    max_results: Optional[int] = None,
    incremental: bool = False,
    refresh_cache: bool = False,
    mode: Optional[str] = None,
    window_days: Optional[int] = None,
    known_urls: Optional[Set[str]] = None,
    **kwargs: Any,
) -> List[Dict[str, Any]]:
    """
    Menjalankan pencarian identitas & mengembalikan SEMUA kandidat unik baru
    tanpa pemotongan batas angka. Kompatibel dengan parameter `mode` & `window_days` dari main.py.
    """
    is_inc = incremental or (str(mode or "").upper() == "INCREMENTAL")
    timelimit_ov = None
    if is_inc and window_days is not None:
        timelimit_ov = "d" if window_days <= 1 else ("w" if window_days <= 7 else "m")

    raw_name = _normalize_space(member.get("full_name") or member.get("name") or "")
    clean_name = _strip_titles_and_degrees(raw_name)
    queries = build_member_search_queries(member, incremental=is_inc)

    aggregated: List[Dict[str, Any]] = []
    seen_urls = set(known_urls) if known_urls else set()

    for q in queries:
        hits = multi_engine_web_search(
            query=q,
            max_results=None,
            incremental=is_inc,
            refresh_cache=refresh_cache,
            timelimit_override=timelimit_ov,
        )
        for h in hits:
            u = normalize_article_url(h.get("url", ""))
            if not u or u in seen_urls:
                continue
            if clean_name and not _is_relevant_candidate(h, clean_name):
                continue
            seen_urls.add(u)
            h["url"] = u
            h["matched_query"] = q
            h["target_member_id"] = member.get("id")
            h["target_member_name"] = raw_name
            aggregated.append(h)

    label = "INCREMENTAL" if is_inc else "FULL"
    logger.debug(f"[SEARCH-{label}] {raw_name}: terkumpul total {len(aggregated)} kandidat baru.")
    return aggregated


search_google_news_for_member = search_member_news
fetch_member_search_candidates = search_member_news


def detect_mentioned_members(
    text_or_article: Union[str, Dict[str, Any]],
    members: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """
    Mendeteksi anggota DPRD / ASN yang disebut di dalam judul atau isi artikel.
    Menerima baik string maupun dict artikel dari main.py.
    """
    raw_text = _normalize_space(text_or_article)
    if not raw_text or not members:
        return []

    haystack = f" {raw_text.lower()} "
    matched: List[Dict[str, Any]] = []

    for m in members:
        candidates = set()
        full_name = _normalize_space(m.get("full_name") or m.get("name") or "")
        clean_name = _strip_titles_and_degrees(full_name)

        if full_name:
            candidates.add(full_name.lower())
        if clean_name and len(clean_name) >= 4:
            candidates.add(clean_name.lower())

        aliases = m.get("aliases") or []
        if isinstance(aliases, str):
            try:
                aliases = json.loads(aliases)
            except Exception:
                aliases = [a.strip() for a in aliases.split(",") if a.strip()]
        for alias in aliases:
            al = _normalize_space(str(alias)).lower()
            if len(al) >= 4:
                candidates.add(al)

        for cand in candidates:
            pattern = r"(?<![a-z0-9])" + re.escape(cand) + r"(?![a-z0-9])"
            if re.search(pattern, haystack):
                matched.append(m)
                break

    return matched


def hybrid_search_articles(
    query: str,
    articles: List[Dict[str, Any]],
    members: Optional[List[Dict[str, Any]]] = None,
    top_k: Optional[int] = None,
    min_score: float = 0.0,
    limit: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """
    Pencarian hibrida pada korpus gabungan artikel (hasil search web + 21 media lokal),
    mengembalikan SELURUH artikel yang cocok diurutkan dari skor tertinggi ke terendah
    tanpa pemotongan batas (kecuali top_k / limit diberikan secara eksplisit).
    """
    q_norm = _normalize_space(query).lower()
    if not q_norm or not articles:
        return []

    tokens = [t for t in re.findall(r"[a-z0-9]+", q_norm) if len(t) >= 2]
    scored_results: List[Tuple[float, Dict[str, Any]]] = []

    for art in articles:
        base_rel = float(art.get("relevance_score") or art.get("score") or 0.0)
        if base_rel < min_score:
            continue

        title = _normalize_space(art.get("title") or "")
        content = _normalize_space(art.get("content") or art.get("summary") or "")
        title_l = title.lower()
        body_l = content.lower()

        rank_score = 0.0

        if q_norm in title_l:
            rank_score += 50.0
        if q_norm in body_l:
            rank_score += 25.0

        if tokens:
            title_hits = sum(1 for t in tokens if t in title_l)
            body_hits = sum(1 for t in tokens if t in body_l)
            rank_score += (title_hits / len(tokens)) * 30.0
            rank_score += (body_hits / len(tokens)) * 15.0

        if rank_score <= 0:
            continue

        rank_score += base_rel * 0.25

        if members and not art.get("matched_members"):
            found = detect_mentioned_members(art, members)
            if found:
                art = dict(art)
                art["matched_members"] = found
                rank_score += 10.0

        enriched = dict(art)
        enriched["hybrid_rank"] = round(rank_score, 2)
        enriched["search_rank"] = round(rank_score, 2)
        scored_results.append((rank_score, enriched))

    scored_results.sort(key=lambda x: x[0], reverse=True)
    all_matched = [item for _, item in scored_results]
    effective_cap = top_k if top_k is not None else limit
    return all_matched if effective_cap is None else all_matched[:effective_cap]