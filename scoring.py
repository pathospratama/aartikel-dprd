"""Relevance scoring engine: 0-100 untuk DPRD Kuningan."""

import re
from entities import MEMBERS, LOCATION_ANCHORS, DAPILS
from disambiguator import DPRD_KUNINGAN_EXPLICIT, apply_penalties

LEGISLATIVE_GENERIC = {
    "dprd", "dewan", "legislatif", "komisi", "fraksi",
    "paripurna", "rapat kerja", "banggar", "pansus",
}

TIER_WEIGHTS = {1: 15, 2: 8, 3: 0}

# Frasa eksplisit di judul → +65
EXPLICIT_TITLE_BONUS = 65
EXPLICIT_LEAD_BONUS = 50
EXPLICIT_BODY_BONUS = 35
INTERSECTION_BONUS = 35
MEMBER_BONUS_PER = 10
MEMBER_BONUS_MAX = 10
LOCATION_BONUS_PER = 10
LOCATION_BONUS_MAX = 25


def _extract_lead(content: str, n_words: int = 150) -> str:
    return " ".join((content or "").split()[:n_words])


def _contains_any(text: str, phrases: list) -> bool:
    low = (text or "").lower()
    return any(p in low for p in phrases)


def compute_relevance(article: dict) -> dict:
    """
    Hitung relevance_score 0-100 untuk artikel DPRD Kuningan.

    Return: {
        "score": float,
        "status": "AUTO_PUBLISHED" | "PENDING_REVIEW" | "DISCARDED",
        "matched_keywords": list[str],
        "hard_drop": bool,
    }
    """
    title = (article.get("title") or "").lower()
    content = (article.get("content_clean") or article.get("content") or "").lower()
    lead = _extract_lead(content, 150)
    tier = int(article.get("tier") or 3)

    score = 0.0
    matched = []

    # 1. Identitas eksplisit di JUDUL (+65)
    if _contains_any(title, DPRD_KUNINGAN_EXPLICIT):
        score += EXPLICIT_TITLE_BONUS
        matched.append("TITLE:DPRD_KUNINGAN")

    # 2. Identitas eksplisit di LEAD (+50) atau BODY (+35)
    elif _contains_any(lead, DPRD_KUNINGAN_EXPLICIT):
        score += EXPLICIT_LEAD_BONUS
        matched.append("LEAD:DPRD_KUNINGAN")
    elif _contains_any(content, DPRD_KUNINGAN_EXPLICIT):
        score += EXPLICIT_BODY_BONUS
        matched.append("BODY:DPRD_KUNINGAN")

    # 3. Irisan konteks legislatif + "kuningan" dalam satu paragraf (+35)
    if "kuningan" in content:
        for para in content.split("\n\n"):
            p_low = para.lower()
            if "kuningan" in p_low and any(kw in p_low for kw in LEGISLATIVE_GENERIC):
                score += INTERSECTION_BONUS
                matched.append("INTERSECTION:LEGISLATIF+KUNINGAN")
                break

    # 4. Penguat entitas anggota (+20/nama, max +40)
    member_hits = 0
    for m in MEMBERS:
        if not m.get("is_active", True):
            continue
        candidates = [m.get("full_name", "")] + (m.get("aliases") or [])
        for cand in candidates:
            if cand and len(cand) > 4 and cand.lower() in content:
                score += MEMBER_BONUS_PER
                member_hits += 1
                matched.append(f"MEMBER:{cand}")
                break
        if member_hits >= (MEMBER_BONUS_MAX // MEMBER_BONUS_PER):
            break

    # 5. Penguat lokasi & kecamatan (+10/entitas, max +25)
    loc_hits = 0
    for anchor in LOCATION_ANCHORS:
        if anchor in content:
            score += LOCATION_BONUS_PER
            loc_hits += 1
            matched.append(f"LOCATION:{anchor}")
            if loc_hits >= (LOCATION_BONUS_MAX // LOCATION_BONUS_PER):
                break
    for _num, info in DAPILS.items():
        if loc_hits >= (LOCATION_BONUS_MAX // LOCATION_BONUS_PER):
            break
        for kec in info["districts"]:
            if kec in content and any(kw in content for kw in LEGISLATIVE_GENERIC):
                score += LOCATION_BONUS_PER
                loc_hits += 1
                matched.append(f"KECAMATAN:{kec}")
                break

    # 6. Tier bonus
    tier_bonus = TIER_WEIGHTS.get(tier, 0)
    if tier_bonus:
        score += tier_bonus
        matched.append(f"TIER:{tier}")

    # 7. Penalti
    penalty, penalty_matched, hard_drop = apply_penalties(title, content)
    matched.extend(penalty_matched)

    if hard_drop:
        return {
            "score": 0.0,
            "status": "DISCARDED",
            "matched_keywords": matched,
            "hard_drop": True,
        }

    score = max(0.0, min(100.0, score + penalty))

    if score >= 85:
        status = "AUTO_PUBLISHED"
    elif score >= 50:
        status = "PENDING_REVIEW"
    else:
        status = "DISCARDED"

    return {
        "score": round(score, 2),
        "status": status,
        "matched_keywords": matched,
        "hard_drop": False,
    }
