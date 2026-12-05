"""Filter berita lokal Kabupaten Kuningan + scoring 0-100 + klasifikasi.

v3: perketat sports/entertainment/seremonial — gunakan regex ketat + cek konteks.
"""
from __future__ import annotations

import logging
import re
from urllib.parse import urlparse

from config import OTHER_REGIONS, NON_KUNINGAN_PENALTY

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

LOCAL_GOV_HOST_SUFFIXES = (
    "kuningankab.go.id", "kuningankab.go.id.",
)

# =====================================================
# STRICT regex — v3
# =====================================================
SPORTS_STRICT = re.compile(
    r"\b(voli|futsal|sepak\s*bola|sepakbola|persib|persija|persebaya|"
    r"liga|kejurnas|kejuaraan|runner[\s-]?up|juara|turnamen|"
    r"motogp|pembalap|sirkuit|kualifikasi|piala|medali|atlet|"
    r"bola\s*voli|bola\s*kaki|basket|bulu\s*tangkis|renang|"
    r"porprov|pon|sea\s*games|olimpiade|asian\s*games)\b",
    re.I,
)

ENTERTAINMENT_STRICT = re.compile(
    r"\b(artis|selebritis|sinetron|dangdut|konser|panggung\s*hiburan|"
    r"film|bioskop|teater|drama|pagelaran\s*seni|festival\s*musik)\b",
    re.I,
)

SEREMONIAL_STRICT = re.compile(
    r"\b(pisah\s*sambut|pesta\s*dadung|istighosah|karangan\s*bunga|"
    r"kunjungan\s*siswa|kunjungan\s*ra|wisuda|pawai|arak-arakan)\b",
    re.I,
)

LEGISLATIVE_CONTEXT = re.compile(
    r"\b(dprd|dewan|komisi|banggar|bapemperda|raperda|perda|apbd|"
    r"paripurna|pansus|fraksi|aspirasi|reses|legislasi|pengawasan|"
    r"anggaran|rapat|rdp|audiensi|sidang)\b",
    re.I,
)

# Kompatibilitas lama
NON_LOCAL_ENTERTAINMENT = SPORTS_STRICT


# =====================================================
# Helpers
# =====================================================
def _field(article: dict, *names: str) -> str:
    return " ".join(str(article.get(name) or "") for name in names).strip().lower()


def _contains_any(text: str, terms) -> bool:
    return any(term in text for term in terms)


def is_dprd_article(article: dict) -> bool:
    return _contains_any(
        _field(article, "title", "summary", "content"), DPRD_TERMS
    )


def is_government_article(article: dict) -> bool:
    return _contains_any(
        _field(article, "title", "summary", "content"), GOVERNMENT_TERMS
    )


def is_kuningan(article: dict, source_name: str = "", source_url: str = "") -> bool:
    text = _field(article, "title", "summary", "content", "link", "url")
    if _contains_any(text, LOCAL_MARKERS):
        return True

    candidate_urls = [
        source_url,
        str(article.get("link") or article.get("url") or ""),
    ]
    for candidate in candidate_urls:
        host = (urlparse(candidate).hostname or "").lower()
        if any(host == s or host.endswith("." + s) for s in LOCAL_GOV_HOST_SUFFIXES):
            return True

    if "kuningan" in (source_name or "").lower():
        return _contains_any(text, LOCAL_MARKERS) or is_government_article(article)

    return False


def _is_nonlocal_sports_or_entertainment(article: dict) -> bool:
    """Tolak olahraga/hiburan/seremonial yang TIDAK punya konteks legislatif."""
    title = (article.get("title") or "").lower()
    text = _field(article, "title", "summary")

    has_legislative = bool(LEGISLATIVE_CONTEXT.search(text))

    if SPORTS_STRICT.search(title):
        if not has_legislative:
            return True
        if not re.search(
            r"\b(apbd|raperda|perda|anggaran|bonus|hadiah|insentif)\b",
            text, re.I,
        ):
            return True

    if ENTERTAINMENT_STRICT.search(title) and not has_legislative:
        return True

    if SEREMONIAL_STRICT.search(title) and not has_legislative:
        return True

    return False


# =====================================================
# Enrichment
# =====================================================
def _prepare_for_scoring(article: dict, source_name: str,
                          source_url: str, source_weight: float) -> dict:
    link = str(article.get("link") or article.get("url") or "").strip()
    content = str(article.get("content") or article.get("isi") or "").strip()
    summary = str(article.get("summary") or article.get("ringkasan") or "").strip()

    content_clean = content if content else summary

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
    prepared = _prepare_for_scoring(article, source_name, source_url, source_weight)

    if not _SCORING_AVAILABLE:
        return _fallback_enrich(article, prepared, source_name)

    relevance = compute_relevance(prepared)

    if relevance.get("hard_drop"):
        log.info(
            "[HARD-DROP] %s | matched=%s",
            prepared["title"][:60], relevance.get("matched_keywords"),
        )
        return None

    article["relevance_score"] = relevance["score"]
    article["curation_status"] = relevance["status"]
    article["matched_keywords"] = relevance.get("matched_keywords", [])

    if relevance["status"] == "DISCARDED":
        log.info("[DISCARD %.2f] %s", relevance["score"], prepared["title"][:60])
        return None

    if _CATEGORIZER_AVAILABLE:
        article["categories"] = classify_article(prepared)
    else:
        article["categories"] = []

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

    article["is_kuningan"] = True
    article["is_dprd"] = is_dprd_article(article)
    article["is_government_news"] = is_government_article(article)
    article["is_legislative_work"] = article["is_dprd"] and _contains_any(
        _field(article, "title", "summary", "content"),
        ("rapat", "pengawasan", "aspirasi", "raperda", "perda", "komisi",
         "banggar", "bapemperda", "paripurna", "fraksi", "pansus"),
    )
    article["source_name"] = source_name or article.get("source_name") or ""
    article["source_domain"] = prepared["source_domain"]
    article["tier"] = prepared["tier"]

    log.info(
        "[%s %.2f] %s",
        relevance["status"], relevance["score"], prepared["title"][:60],
    )
    return article


def _fallback_enrich(article: dict, prepared: dict, source_name: str) -> dict | None:
    text = _field(article, "title", "summary", "content")

    if not is_kuningan(
        article, source_name=source_name,
        source_url=prepared.get("source_domain", ""),
    ):
        return None

    if _is_nonlocal_sports_or_entertainment(article):
        return None

    dprd_flag = is_dprd_article(article)
    gov_flag = is_government_article(article)
    score = 0
    if dprd_flag:
        score += 100
    if gov_flag:
        score += 50
    if _contains_any(text, LOCAL_MARKERS):
        score += 20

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


def filter_articles(
    articles: list[dict],
    is_official: bool = False,
    source_weight: float = 1.0,
    source_name: str = "",
    source_url: str = "",
) -> list[dict]:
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

        article.setdefault("title", title)
        article.setdefault("summary", summary)
        article.setdefault("content", content)
        if link:
            article.setdefault("link", link)
        article["is_official_source"] = is_official

        local = is_kuningan(article, source_name=source_name, source_url=source_url)
        if not local:
            rejected["wilayah"] += 1
            continue

        if _is_nonlocal_sports_or_entertainment(article):
            rejected["hiburan_olahraga"] += 1
            continue

        enriched = enrich_article(
            article,
            source_name=source_name,
            source_url=source_url,
            source_weight=source_weight,
        )

        if enriched is None:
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

    return sorted(
        accepted,
        key=lambda item: float(item.get("relevance_score", 0) or 0),
        reverse=True,
    )