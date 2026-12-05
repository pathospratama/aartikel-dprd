"""dimension_mapper.py — Map Komisi/Fraksi/Dapil/Anggota. v3 FIX over-match.

Perubahan v3:
- Alias wajib ≥2 kata (hindari "Raka" match di mana-mana).
- min_score=2 (nama lengkap + judul bonus).
- max_members=6 (batasi false positive).
"""
from __future__ import annotations

import re
import logging
from functools import lru_cache

log = logging.getLogger("dimension_mapper")

COMMISSION_RE = re.compile(r"komisi\s+(i{1,3}|iv|v|1|2|3|4)\b", re.I)
BANGGAR_RE = re.compile(r"\b(banggar|badan\s*anggaran)\b", re.I)
BAPEMPERDA_RE = re.compile(r"\b(bapemperda|badan\s*pembentukan\s*perda)\b", re.I)
PANSUS_RE = re.compile(r"\bpansus\b", re.I)
FACTION_RE = re.compile(
    r"fraksi\s+([a-z\- ]+?)(?:\s+dprd|,|\.|$)", re.I | re.M
)
DAPIL_RE = re.compile(r"dapil\s+(\d+)", re.I)

_BASIC_COMMISSIONS = ("KOMISI_1", "KOMISI_2", "KOMISI_3", "KOMISI_4")


# =====================================================
# Cache members dari DB
# =====================================================
@lru_cache(maxsize=1)
def _load_members_from_db() -> list[dict]:
    try:
        from supabase_client import get_client
        sb = get_client()
        rows = (
            sb.table("dprd_members")
            .select("id,full_name,jabatan,fraksi,partai,gelar")
            .execute()
            .data or []
        )
        log.info(f"[MAPPER-DB] loaded {len(rows)} members")
        return rows
    except Exception as exc:
        log.warning(f"[MAPPER-DB] gagal load: {exc}")
        return []


def invalidate_cache():
    _load_members_from_db.cache_clear()


# =====================================================
# Map commissions
# =====================================================
# dimension_mapper.py — GANTI fungsi map_commissions
def map_commissions(article: dict, max_commissions: int = 3) -> list[dict]:
    title = (article.get("title") or "").lower()
    content = (article.get("content_clean") or article.get("content") or "").lower()

    out = []
    seen = set()

    # Cek judul dulu (prioritas tinggi)
    for source_label, source in (("title", title), ("body", content)):
        for m in COMMISSION_RE.finditer(source):
            num_raw = m.group(1).upper()
            num_map = {"I": "1", "II": "2", "III": "3", "IV": "4", "V": "5"}
            num = num_map.get(num_raw, num_raw)
            code = f"KOMISI_{num}"
            if code not in seen:
                out.append({"code": code, "mention_count": 1,
                            "from_title": source_label == "title"})
                seen.add(code)

    # Badan khusus
    if BANGGAR_RE.search(content) and "BANGGAR" not in seen:
        out.append({"code": "BANGGAR", "mention_count": 1,
                    "from_title": bool(BANGGAR_RE.search(title))})
        seen.add("BANGGAR")
    if BAPEMPERDA_RE.search(content) and "BAPEMPERDA" not in seen:
        out.append({"code": "BAPEMPERDA", "mention_count": 1,
                    "from_title": bool(BAPEMPERDA_RE.search(title))})
        seen.add("BAPEMPERDA")
    if PANSUS_RE.search(content) and "PANSUS" not in seen:
        out.append({"code": "PANSUS", "mention_count": 1,
                    "from_title": bool(PANSUS_RE.search(title))})
        seen.add("PANSUS")

    # Batasi: jika > max dan tidak ada di judul, ambil yang dari judul + top sisanya
    if len(out) > max_commissions:
        titled = [o for o in out if o.get("from_title")]
        untitled = [o for o in out if not o.get("from_title")]
        out = (titled + untitled)[:max_commissions]

    return out


# =====================================================
# Map factions
# =====================================================
_FACTION_MAP = {
    "pdip": "F-PDIP",
    "pdi perjuangan": "F-PDIP",
    "pdi-perjuangan": "F-PDIP",
    "pdi": "F-PDIP",
    "golkar": "F-GOLKAR",
    "partai golkar": "F-GOLKAR",
    "gerindra": "F-GERINDRA",
    "partai gerindra": "F-GERINDRA",
    "pks": "F-PKS",
    "keadilan sejahtera": "F-PKS",
    "pkb": "F-PKB",
    "kebangkitan bangsa": "F-PKB",
    "demokrat": "F-DEMOKRAT",
    "partai demokrat": "F-DEMOKRAT",
    "pan": "F-PAN",
    "amanat nasional": "F-PAN",
    "nasdem": "F-NASDEM",
    "nasional demokrat": "F-NASDEM",
    "ppp": "F-PPP",
    "persatuan pembangunan": "F-PPP",
    "amanat restorasi": "F-AMANAT-RESTORASI",
    "persatuan pembangunan demokrat": "F-PERSATUAN-PEMBANGUNAN-DEMOKRAT",
}


def map_factions(article: dict) -> list[dict]:
    text = (article.get("content_clean") or article.get("content") or "").lower()
    out = []
    seen = set()

    for m in FACTION_RE.finditer(text):
        raw = m.group(1).strip().lower()
        for key, code in _FACTION_MAP.items():
            if key in raw and code not in seen:
                out.append({"code": code, "mention_count": 1})
                seen.add(code)
                break

    return out


# =====================================================
# Map dapils
# =====================================================
def map_dapils(article: dict) -> list[dict]:
    text = (article.get("content_clean") or article.get("content") or "").lower()
    seen = set()
    out = []
    for m in DAPIL_RE.finditer(text):
        try:
            num = int(m.group(1))
            if num not in seen:
                out.append({"dapil_number": num})
                seen.add(num)
        except ValueError:
            pass
    return out


# =====================================================
# Map members — v3 perketat
# =====================================================
def map_members(article: dict, min_score: int = 2, max_members: int = 6) -> list[dict]:
    """Cocokkan nama anggota DPRD — v3 ketat.

    Aturan:
    - Nama lengkap di teks → +3
    - Nama lengkap di judul → +3 (bonus)
    - Alias ≥2 kata di teks → +2
    - Butuh min_score=2 (nama lengkap ATAU alias ≥2 kata)
    - Maksimal max_members hasil
    """
    text = (
        article.get("content_clean")
        or article.get("content")
        or ""
    ).lower()
    title = (article.get("title") or "").lower()

    if not text and not title:
        return []

    members = _load_members_from_db()
    if not members:
        return []

    hits = []
    for mem in members:
        full = (mem.get("full_name") or "").strip().lower()
        if not full or len(full) < 5:
            continue

        score = 0
        matched_alias = None

        if full in text:
            score += 3
            matched_alias = mem.get("full_name")
        if full in title:
            score += 3

        # Alias dari nama — kata pertama + kata terakhir (jika ≥2 kata)
        parts = full.split()
        if len(parts) >= 2:
            two_word_alias = f"{parts[0]} {parts[-1]}"
            if two_word_alias in text and full not in text:
                score += 2
                if not matched_alias:
                    matched_alias = two_word_alias

        if score >= min_score:
            hits.append((score, mem, matched_alias))

    hits.sort(key=lambda x: x[0], reverse=True)

    return [
        {
            "id": mem["id"],
            "full_name": mem["full_name"],
            "jabatan": mem.get("jabatan"),
            "fraksi": mem.get("fraksi"),
            "partai": mem.get("partai"),
            "matched_alias": matched_alias,
        }
        for _, mem, matched_alias in hits[:max_members]
    ]