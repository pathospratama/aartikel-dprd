"""Filter berita lokal Kabupaten Kuningan + scoring 0-100 + klasifikasi 6 kategori.

Perubahan v2 (integrasi Supabase):
- Filter tetap loloskan berita lokal Kuningan (DPRD + pemerintahan umum).
- Ditambahkan scoring 0-100 (relevance_score) via `scoring.compute_relevance`.
- Ditambahkan klasifikasi 6 kategori via `categorizer.classify_article`.
- Ditambahkan mapping Komisi/Fraksi/Dapil/Anggota via `dimension_mapper`.
- Hard-drop untuk konteks Jakarta Selatan / DPRD Provinsi / DPRD Tetangga / DPR RI.
- Backward-compatible: `is_dprd_article()` masih return bool.
- Hasil enrich siap disimpan ke Supabase via `supabase_client.save_article`.
"""
from __future__ import annotations

import logging
import re
from urllib.parse import urlparse

from config import OTHER_REGIONS, NON_KUNINGAN_PENALTY

# Import baru — scoring & klasifikasi (graceful fallback jika belum terpasang)
try:
    from scoring import compute_relevance
    _SCORING_AVAILABLE = True
except ImportError:
    _SCORING_AVAILABLE = False
    compute_relevance = None

try:
    from categorizer import classify_article
    _CATEGORIZER_AVAILABLE = True
except ImportError:
    _CATEGORIZER_AVAILABLE = False
    classify_article = None

try:
    from dimension_mapper import (
        map_commissions, map_factions, map_dapils, map_members,
    )
    _MAPPER_AVAILABLE = True
except ImportError:
    _MAPPER_AVAILABLE = False
    map_commissions = map_factions = map_dapils = map_members = None

log = logging.getLogger("filter_dprd")

# =====================================================
# Konstanta filter wilayah & pemerintahan (dipertahankan)
# =====================================================
DPRD_TERMS = (
    "dprd", "dewan perwakilan rakyat daerah", "anggota dewan",
    "ketua dewan", "wakil ketua dewan", "anggota legislatif",
    "komisi i", "komisi ii", "komisi iii", "komisi iv",
    "badan anggaran", "banggar", "bapemperda", "badan kehormatan",
    "badan musyawarah", "fraksi", "pansus", "rapat paripurna",
    "rapat dengar pendapat", "rdp dprd", "sekretariat dprd",
)

GOVERNMENT_TERMS = (
    "pemerintah kabupaten", "pemkab", "pemerintah daerah", "pemda",
    "bupati", "wakil bupati", "wabup", "sekda", "sekretaris daerah",
    "bappeda", "badan perencanaan pembangunan", "dinas", "disdikbud",
    "diskominfo", "dinkes", "dishub", "dlh", "dpmptsp", "dinsos",
    "disnaker", "dpmd", "inspektorat", "badan keuangan daerah",
    "apbd", "rapbd", "anggaran daerah", "peraturan daerah", "perda",
    "raperda", "pelayanan publik", "layanan publik", "pembangunan daerah",
    "musrenbang", "program pemerintah", "kebijakan pemerintah",
    "pelantikan pejabat", "asn", "aparatur sipil negara",
)

LOCAL_MARKERS = (
    "kabupaten kuningan", "pemkab kuningan", "pemerintah kabupaten kuningan",
    "kuningan", "ciremai", "linggarjati", "cigugur", "jalaksana",
    "cibingbin", "luragung", "kadugede", "cibuntu", "palutungan",
    "waduk darma", "telaga biru cicerem", "tirta kamuning",
)

NON_LOCAL_ENTERTAINMENT = re.compile(
    r"\b(fc|futsal|persib|persija|persebaya|madura united|pfl|liga|"
    r"sepak\s*bola|voli|bulu\s*tangkis|motogp|pembalap|sirkuit|"
    r"kualifikasi|juara\s*dunia|dangdut|artis|selebritis|sinetron|"
    r"film|konser|panggung|pentas|drama|teater)\b", re.I,
)

LOCAL_GOV_HOST_SUFFIXES = (
    "kuningankab.go.id", "kuningankab.go.id.",
)


# =====================================================
# Helper dasar (dipertahankan)
# =====================================================
def _field(article: dict, *names: str) -> str:
    return " ".join(str(article.get(name) or "") for name in names).strip().lower()


def _contains_any(text: str, terms) -> bool:
    return any(term in text for term in terms)


def is_dprd_article(article: dict) -> bool:
    """Label DPRD saja; bukan kriteria untuk menolak berita umum."""
    return _contains_any(_field(article, "title", "summary", "content"), DPRD_TERMS)


def is_government_article(article: dict) -> bool:
    """True jika teks mengandung indikator pemerintahan/layanan publik."""
    return _contains_any(
        _field(article, "title", "summary", "content"), GOVERNMENT_TERMS
    )


def is_kuningan(article: dict, source_name: str = "", source_url: str = "") -> bool:
    """Tentukan konteks Kuningan tanpa mewajibkan kata DPRD."""
    text = _field(article, "title", "summary", "content", "link", "url")
    if _contains_any(text, LOCAL_MARKERS):
        return True

    candidate_urls = [source_url, str(article.get("link") or article.get("url") or "")]
    for candidate in candidate_urls:
        host = (urlparse(candidate).hostname or "").lower()
        if any(host == suffix or host.endswith("." + suffix) for suffix in LOCAL_GOV_HOST_SUFFIXES):
            return True

    if "kuningan" in (source_name or "").lower():
        return _contains_any(text, LOCAL_MARKERS) or is_government_article(article)

    return False


def _is_nonlocal_sports_or_entertainment(article: dict) -> bool:
    text = _field(article, "title", "summary")
    if not NON_LOCAL_ENTERTAINMENT.search(text):
        return False
    return not _contains_any(text, LOCAL_MARKERS) and not is_government_article(article)


# =====================================================
# ENRICHMENT — fungsi baru untuk scoring + klasifikasi
# =====================================================
def _prepare_for_scoring(article: dict, source_name: str,
                          source_url: str, source_weight: float) -> dict:
    """Normalisasi field agar kompatibel dengan scoring.compute_relevance."""
    link = str(article.get("link") or article.get("url") or "").strip()
    content = str(article.get("content") or article.get("isi") or "").strip()
    summary = str(article.get("summary") or article.get("ringkasan") or "").strip()

    # content_clean: pakai content jika ada, jika tidak pakai summary
    content_clean = content if content else summary

    # Tentukan tier (default: berdasarkan is_official source)
    tier = int(article.get("tier") or 0)
    if tier == 0:
        tier = 1 if article.get("is_official_source") else 2

    return {
        "title": str(article.get("title") or article.get("judul") or "").strip(),
        "content_clean": content_clean,
        "content": content_clean,
        "summary": summary,
        "link": link,
        "canonical_url": link,
        "source_name": source_name,
        "source_domain": (urlparse(source_url).hostname or "").lower().removeprefix("www."),
        "tier": tier,
        "author": article.get("author"),
        "date": article.get("date"),
        "image": article.get("image"),
    }


def enrich_article(article: dict, source_name: str = "",
                    source_url: str = "", source_weight: float = 1.0) -> dict | None:
    """
    Perkaya artikel dengan scoring + klasifikasi + mapping.

    Return: artikel yang sudah diperkaya, atau None jika HARD-DROP / DISCARDED.
    Jika modul scoring belum terpasang, fallback ke filter lama (score heuristik).
    """
    # Siapkan field standar
    prepared = _prepare_for_scoring(article, source_name, source_url, source_weight)

    # === MODE FALLBACK (jika scoring.py belum terpasang) ===
    if not _SCORING_AVAILABLE:
        return _fallback_enrich(article, prepared, source_name)

    # === MODE BARU: scoring 0-100 ===
    relevance = compute_relevance(prepared)

    # Hard drop (Jakarta Selatan, dll.)
    if relevance.get("hard_drop"):
        log.info("[HARD-DROP] %s | matched=%s",
                 prepared["title"][:60], relevance.get("matched_keywords"))
        return None

    # Update artikel dengan skor & status
    article["relevance_score"] = relevance["score"]
    article["curation_status"] = relevance["status"]
    article["matched_keywords"] = relevance.get("matched_keywords", [])

    # Discarded → jangan diproses lebih lanjut
    if relevance["status"] == "DISCARDED":
        log.info("[DISCARD %.2f] %s", relevance["score"], prepared["title"][:60])
        return None

    # Klasifikasi 6 kategori
    if _CATEGORIZER_AVAILABLE:
        article["categories"] = classify_article(prepared)
    else:
        article["categories"] = []

    # Mapping dimensi
    if _MAPPER_AVAILABLE:
        article["commissions"] = map_commissions(prepared)
        article["factions"] = map_factions(prepared)
        article["dapils"] = map_dapils(prepared)
        article["members"] = map_members(prepared)
    else:
        article["commissions"] = []
        article["factions"] = []
        article["dapils"] = []
        article["members"] = []

    # Field kompatibilitas lama
    article["is_kuningan"] = True
    article["is_dprd"] = is_dprd_article(article)
    article["is_government_news"] = is_government_article(article)
    article["is_legislative_work"] = article["is_dprd"] and _contains_any(
        _field(article, "title", "summary", "content"),
        ("rapat", "pengawasan", "aspirasi", "raperda", "perda", "komisi",
         "banggar", "bapemperda", "paripurna", "fraksi", "pansus"),
    )

    # Provenance untuk Supabase
    article["source_name"] = source_name or article.get("source_name") or ""
    article["source_domain"] = prepared["source_domain"]
    article["tier"] = prepared["tier"]

    log.info("[%s %.2f] %s", relevance["status"], relevance["score"], prepared["title"][:60])
    return article


def _fallback_enrich(article: dict, prepared: dict, source_name: str) -> dict | None:
    """Fallback jika scoring.py belum terpasang — pakai heuristik sederhana."""
    text = _field(article, "title", "summary", "content")

    # Wilayah wajib Kuningan
    if not is_kuningan(article, source_name=source_name,
                       source_url=prepared.get("source_domain", "")):
        log.info("[WILAYAH] %s", prepared["title"][:60])
        return None

    # Skip olahraga/hiburan non-lokal
    if _is_nonlocal_sports_or_entertainment(article):
        log.info("[HIBURAN] %s", prepared["title"][:60])
        return None

    # Skor heuristik lama
    dprd_flag = is_dprd_article(article)
    gov_flag = is_government_article(article)
    score = 0
    if dprd_flag:
        score += 100
    if gov_flag:
        score += 50
    if _contains_any(text, LOCAL_MARKERS):
        score += 20

    # Konversi ke 0-100
    score_100 = min(100.0, float(score) / 1.7)

    article["relevance_score"] = round(score_100, 2)
    article["curation_status"] = (
        "AUTO_PUBLISHED" if score_100 >= 85
        else "PENDING_REVIEW" if score_100 >= 50
        else "DISCARDED"
    )
    article["matched_keywords"] = [f"LEGACY_SCORE:{score}"]
    article["categories"] = []
    article["commissions"] = []
    article["factions"] = []
    article["dapils"] = []
    article["members"] = []
    article["is_kuningan"] = True
    article["is_dprd"] = dprd_flag
    article["is_government_news"] = gov_flag
    article["is_legislative_work"] = dprd_flag and _contains_any(
        text, ("rapat", "pengawasan", "aspirasi", "raperda", "perda",
               "komisi", "banggar", "bapemperda", "paripurna", "fraksi", "pansus")
    )
    article["source_name"] = source_name
    article["source_domain"] = prepared.get("source_domain", "")
    article["tier"] = prepared.get("tier", 2)

    return article


# =====================================================
# Fungsi utama filter (dipertahankan + enrich)
# =====================================================
def filter_articles(
    articles: list[dict],
    is_official: bool = False,
    source_weight: float = 1.0,
    source_name: str = "",
    source_url: str = "",
) -> list[dict]:
    """Loloskan berita lokal Kuningan + enrich dengan scoring & klasifikasi.

    Kompatibel dengan pemanggil lama — signature sama persis.
    """
    seen_links: set[str] = set()
    accepted: list[dict] = []
    rejected = {
        "duplikat": 0, "tanpa_judul": 0, "wilayah": 0,
        "hiburan_olahraga": 0, "discarded_score": 0, "hard_drop": 0,
    }

    for article in articles or []:
        if not isinstance(article, dict):
            continue
        link = str(article.get("link") or article.get("url") or "").strip()
        title = str(article.get("title") or article.get("judul") or "").strip()
        summary = str(article.get("summary") or article.get("ringkasan") or "").strip()
        content = str(article.get("content") or article.get("isi") or "").strip()

        if not title:
            rejected["tanpa_judul"] += 1
            continue
        if link and link in seen_links:
            rejected["duplikat"] += 1
            continue
        if link:
            seen_links.add(link)

        # Normalisasi field
        article.setdefault("title", title)
        article.setdefault("summary", summary)
        article.setdefault("content", content)
        if link:
            article.setdefault("link", link)
        article["is_official_source"] = is_official

        # Cek wilayah dulu (murah, cepat)
        local = is_kuningan(article, source_name=source_name, source_url=source_url)
        if not local:
            rejected["wilayah"] += 1
            continue

        # Skip olahraga/hiburan non-lokal
        if _is_nonlocal_sports_or_entertainment(article):
            rejected["hiburan_olahraga"] += 1
            continue

        # === ENRICH: scoring + klasifikasi ===
        enriched = enrich_article(
            article,
            source_name=source_name,
            source_url=source_url,
            source_weight=source_weight,
        )

        if enriched is None:
            # Bedakan hard_drop vs discarded untuk statistik
            if article.get("curation_status") == "DISCARDED":
                rejected["discarded_score"] += 1
            else:
                rejected["hard_drop"] += 1
            continue

        accepted.append(enriched)

    log.info(
        "  filter berita lokal: %s → %s lolos "
        "(wilayah=%s, tanpa_judul=%s, duplikat=%s, olahraga/hiburan=%s, "
        "discarded=%s, hard_drop=%s)",
        len(articles or []), len(accepted), rejected["wilayah"],
        rejected["tanpa_judul"], rejected["duplikat"], rejected["hiburan_olahraga"],
        rejected["discarded_score"], rejected["hard_drop"],
    )

    # Sort by relevance_score DESC (skor baru 0-100)
    return sorted(
        accepted,
        key=lambda item: float(item.get("relevance_score", 0) or 0),
        reverse=True,
    )