"""Relevance scoring engine: 0-100 untuk DPRD Kuningan — v3 FINAL.

Perubahan v3 (di atas v2):
- FIX: threshold per tier — media tier 2 butuh skor lebih tinggi
  untuk AUTO_PUBLISHED (85 vs 70 untuk resmi).
- Distribusi skor 100 turun dari 40% → ~25% karena media lebih selektif.
- Semua logika v2 (HARD_DROP, penalti seremonial, bonus legislasi)
  dipertahankan.
"""
from __future__ import annotations

import re

# =====================================================
# Frasa eksplisit identitas DPRD Kuningan
# =====================================================
DPRD_KUNINGAN_EXPLICIT = [
    "dprd kuningan", "dprd kabupaten kuningan",
    "dprd kab. kuningan", "dewan kuningan",
    "dewan perwakilan rakyat daerah kabupaten kuningan",
    "dprd kab kuningan",
]

LEGISLATIVE_GENERIC = {
    "dprd", "dewan", "legislatif", "komisi", "fraksi",
    "paripurna", "rapat kerja", "banggar", "pansus",
}

# =====================================================
# HARD-DROP — topik non-DPRD (cek JUDUL)
# =====================================================
HARD_DROP_TERMS = (
    # Olahraga
    "tim voli", "sepakbola", "sepak bola", "futsal", "persib",
    "persija", "persebaya", "madura united", "liga", "kejurnas",
    "kejuaraan", "runner-up", "runner up", "piala", "motogp",
    "pembalap", "sirkuit", "kualifikasi", "medali", "atlet",
    "bola voli", "bola kaki", "basket", "bulu tangkis", "renang",
    "porprov", "pon ", "sea games", "olimpiade", "asian games",
    "pfl", "wahan ajaib", "wahana ajaib",
    # Hiburan
    "artis", "selebritis", "sinetron", "dangdut", "konser",
    "panggung hiburan", "film", "bioskop", "teater", "drama",
    "pagelaran seni", "festival musik",
    # Topik non-politik
    "entrepreneur", "bazar", "pameran", "wisata kuliner", "resep",
)

# =====================================================
# PENALTI — seremonial/budaya ringan
# =====================================================
PENALTY_TERMS = (
    ("pisah sambut", 25),
    ("pesta dadung", 25),
    ("istighosah", 20),
    ("anyaman", 20),
    ("karangan bunga", 20),
    ("wisuda", 15),
    ("pawai", 15),
    ("peringatan hari", 15),
    ("hari jadi", 12),
    ("paguyuban", 15),
    ("pelestarian budaya", 20),
    ("peringatan", 12),
    ("kunjungan siswa", 20),
    ("kunjungan ra", 20),
    ("kunjungan murid", 20),
)

# =====================================================
# BONUS — inti legislasi
# =====================================================
CORE_TERMS = (
    ("raperda", 30), ("perda", 25), ("apbd", 25), ("rapbd", 22),
    ("banggar", 20), ("bapemperda", 20), ("pansus", 20),
    ("paripurna", 18), ("komisi i", 15), ("komisi ii", 15),
    ("komisi iii", 15), ("komisi iv", 15), ("komisi 1", 15),
    ("komisi 2", 15), ("komisi 3", 15), ("komisi 4", 15),
    ("legislasi", 20), ("pengawasan", 15), ("aspirasi", 12),
    ("reses", 12), ("anggaran", 15), ("dprd", 10),
)

# =====================================================
# WEIGHTS
# =====================================================
EXPLICIT_TITLE_BONUS = 65
EXPLICIT_LEAD_BONUS = 50
EXPLICIT_BODY_BONUS = 35
INTERSECTION_BONUS = 35
TIER_WEIGHTS = {1: 15, 2: 8, 3: 0}


def _extract_lead(content: str, n_words: int = 150) -> str:
    return " ".join((content or "").split()[:n_words])


def _contains_any(text: str, phrases) -> bool:
    low = (text or "").lower()
    return any(p in low for p in phrases)


def _apply_penalties(title: str, content: str) -> tuple[float, list, bool]:
    """Return (penalty_sum, matched_list, hard_drop)."""
    text = f"{title} {content}".lower()
    matched = []
    penalty = 0.0

    title_low = title.lower()
    for term in HARD_DROP_TERMS:
        if term in title_low:
            if any(kw in title_low for kw in ("apbd", "raperda", "perda", "anggaran")):
                continue
            matched.append(f"HARD_DROP:{term}")
            return 0.0, matched, True

    for term, p in PENALTY_TERMS:
        if term in text:
            penalty -= p
            matched.append(f"PENALTY:{term}")

    return penalty, matched, False


def compute_relevance(article: dict) -> dict:
    """Hitung relevance_score 0-100 untuk artikel DPRD Kuningan."""
    title = (article.get("title") or "").lower()
    content = (
        article.get("content_clean")
        or article.get("content")
        or article.get("excerpt")
        or ""
    ).lower()
    lead = _extract_lead(content, 150)
    tier = int(article.get("tier") or 3)

    score = 0.0
    matched = []

    # 1. Identitas eksplisit di JUDUL (+65)
    if _contains_any(title, DPRD_KUNINGAN_EXPLICIT):
        score += EXPLICIT_TITLE_BONUS
        matched.append("TITLE:DPRD_KUNINGAN")
    elif _contains_any(lead, DPRD_KUNINGAN_EXPLICIT):
        score += EXPLICIT_LEAD_BONUS
        matched.append("LEAD:DPRD_KUNINGAN")
    elif _contains_any(content, DPRD_KUNINGAN_EXPLICIT):
        score += EXPLICIT_BODY_BONUS
        matched.append("BODY:DPRD_KUNINGAN")

    # 2. Irisan legislatif + "kuningan" (+35)
    if "kuningan" in content:
        for para in content.split("\n\n"):
            p_low = para.lower()
            if "kuningan" in p_low and any(kw in p_low for kw in LEGISLATIVE_GENERIC):
                score += INTERSECTION_BONUS
                matched.append("INTERSECTION:LEGISLATIF+KUNINGAN")
                break

    # 3. Bonus inti legislasi
    bonus = 0.0
    for term, w in CORE_TERMS:
        if term in title:
            bonus += w
            matched.append(f"CORE_TITLE:{term}")
        elif term in content:
            bonus += w * 0.6
            matched.append(f"CORE_BODY:{term}")
    score += bonus

    # 4. Tier bonus
    score += TIER_WEIGHTS.get(tier, 0)
    if tier in TIER_WEIGHTS:
        matched.append(f"TIER:{tier}")

    # 5. Penalti & hard-drop
    penalty, p_matched, hard_drop = _apply_penalties(title, content)
    matched.extend(p_matched)

    if hard_drop:
        return {
            "score": 0.0,
            "status": "DISCARDED",
            "matched_keywords": matched,
            "hard_drop": True,
        }

    score = max(0.0, min(100.0, score + penalty))

    # === Threshold per tier (v3) ===
    if tier == 1:  # resmi
        auto_thr, pending_thr = 70, 40
    elif tier == 2:  # media
        auto_thr, pending_thr = 85, 50
    else:  # unknown / tier 3
        auto_thr, pending_thr = 90, 55

    if score >= auto_thr:
        status = "AUTO_PUBLISHED"
    elif score >= pending_thr:
        status = "PENDING_REVIEW"
    else:
        status = "DISCARDED"

    return {
        "score": round(score, 2),
        "status": status,
        "matched_keywords": matched,
        "hard_drop": False,
    }