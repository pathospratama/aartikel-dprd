"""Mapping dimensi DPRD: komisi, fraksi, dapil, anggota.

v4 (fix article_members + DB-aware):
- `map_members()` sekarang pakai `find_members_in_text()` dari members_master
  ATAU fallback ke `dprd_members` DB (kalau members_master tidak tersedia)
- Return `list[dict]` dengan `full_name`, `jabatan`, `matched_alias`,
  `member_id` (kalau bisa resolve dari DB)
- Semua lookup case-insensitive, alias-aware
"""
from __future__ import annotations

import logging
import re

log = logging.getLogger("dimension_mapper")

# =====================================================
# IMPORT MASTER DATA (graceful fallback)
# =====================================================
try:
    from members_master import (
        find_members_in_text,
        MEMBERS_MASTER,
    )
    _MEMBERS_ENABLED = True
except ImportError:
    _MEMBERS_ENABLED = False
    find_members_in_text = None
    MEMBERS_MASTER = []

try:
    from entities import (
        COMMISSIONS, FACTIONS, DAPILS,
    )
    _ENTITIES_ENABLED = True
except ImportError:
    _ENTITIES_ENABLED = False
    COMMISSIONS = {}
    FACTIONS = {}
    DAPILS = {}


# =====================================================
# DB FALLBACK (untuk resolve member_id)
# =====================================================
_MEMBER_DB_CACHE: list[dict] | None = None


def _load_members_from_db() -> list[dict]:
    """Load dprd_members dari Supabase (cache 1x per proses)."""
    global _MEMBER_DB_CACHE
    if _MEMBER_DB_CACHE is not None:
        return _MEMBER_DB_CACHE

    try:
        from supabase_client import get_client
        sb = get_client()
        res = (
            sb.table("dprd_members")
            .select(
                "id, full_name, gelar, jabatan, partai, "
                "aliases, is_pimpinan, is_active, "
                "commission_id, faction_id, "
                "dprd_commissions!commission_id(code, name), "
                "dprd_factions!faction_id(short_name, full_name)"
            )
            .eq("is_active", True)
            .execute()
        )
        _MEMBER_DB_CACHE = res.data or []
        log.info("[MAPPER-DB] loaded %d members dari dprd_members",
                 len(_MEMBER_DB_CACHE))
    except Exception as exc:
        log.warning("[MAPPER-DB] gagal load dprd_members: %s", exc)
        _MEMBER_DB_CACHE = []

    return _MEMBER_DB_CACHE


def invalidate_member_cache():
    """Panggil kalau ada perubahan signifikan di dprd_members."""
    global _MEMBER_DB_CACHE
    _MEMBER_DB_CACHE = None


# =====================================================
# KONSTANTA
# =====================================================
COMMISSION_KEYWORDS = {
    "KOMISI_1": [
        "komisi i", "komisi 1", "komisi satu",
        "pemerintahan", "hukum", "ham",
        "kepegawaian", "aparatur",
    ],
    "KOMISI_2": [
        "komisi ii", "komisi 2", "komisi dua",
        "ekonomi", "keuangan", "perekonomian",
        "apbd", "anggaran", "pajak", "retribusi",
    ],
    "KOMISI_3": [
        "komisi iii", "komisi 3", "komisi tiga",
        "pembangunan", "infrastruktur",
        "pekerjaan umum", "pupr", "jalan", "jembatan",
    ],
    "KOMISI_4": [
        "komisi iv", "komisi 4", "komisi empat",
        "kesejahteraan", "rakyat", "kesra",
        "pendidikan", "kesehatan", "sosial",
    ],
    "BANGGAR": ["banggar", "badan anggaran", "anggaran", "apbd"],
    "BK": ["badan kehormatan", "bk dprd"],
    "BAPEMPERDA": ["bapemperda", "pembentukan perda", "raperda", "perda"],
    "PANSUS": ["pansus", "panitia khusus"],
}

FACTION_KEYWORDS = {
    "F-PDIP": ["pdip", "pdi perjuangan", "pdi-p", "pdip perjuangan"],
    "F-GOLKAR": ["golkar", "partai golkar"],
    "F-GERINDRA": ["gerindra", "partai gerindra"],
    "F-PKS": ["pks", "partai keadilan sejahtera"],
    "F-PKB": ["pkb", "partai kebangkitan bangsa"],
    "F-DEMOKRAT": ["demokrat", "partai demokrat"],
    "F-PAN": ["pan", "partai amanat nasional"],
    "F-NASDEM": ["nasdem", "partai nasdem"],
    "F-PPP": ["ppp", "partai persatuan pembangunan"],
}

DAPIL_KEYWORDS = {
    1: ["kuningan", "cigugur", "cibingbin", "jalaksana", "cimahi"],
    2: ["luragung", "cikijing", "cilebak", "karangkancana"],
    3: ["kadugede", "nusaherang", "cisaruas"],
    4: ["cibingbin", "maleber", "cibeureum"],
    5: ["darma", "pancalang", "pasawahan", "subang"],
    6: ["kramatmulya", "cigandamekar", "kalimanggis"],
}


# =====================================================
# HELPERS
# =====================================================
def _article_text(article: dict) -> str:
    parts = [
        str(article.get("title") or ""),
        str(article.get("summary") or ""),
        str(article.get("content") or ""),
        str(article.get("content_clean") or ""),
    ]
    return " ".join(p for p in parts if p).strip()


def _article_title(article: dict) -> str:
    return str(article.get("title") or "").strip()


# =====================================================
# MAP KOMISI
# =====================================================
def map_commissions(article: dict) -> list[dict]:
    text = _article_text(article).lower()
    if not text:
        return []

    results = []
    for code, keywords in COMMISSION_KEYWORDS.items():
        count = 0
        for kw in keywords:
            pattern = r"\b" + re.escape(kw) + r"\b"
            count += len(re.findall(pattern, text))
        if count > 0:
            results.append({"code": code, "mention_count": count})

    results.sort(key=lambda x: x["mention_count"], reverse=True)
    return results


# =====================================================
# MAP FRAKSI
# =====================================================
def map_factions(article: dict) -> list[dict]:
    text = _article_text(article).lower()
    if not text:
        return []

    results = []
    for code, keywords in FACTION_KEYWORDS.items():
        count = 0
        for kw in keywords:
            pattern = r"\b" + re.escape(kw) + r"\b"
            count += len(re.findall(pattern, text))
        if count > 0:
            results.append({"code": code, "mention_count": count})

    results.sort(key=lambda x: x["mention_count"], reverse=True)
    return results


# =====================================================
# MAP DAPIL
# =====================================================
def map_dapils(article: dict) -> list[dict]:
    text = _article_text(article).lower()
    if not text:
        return []

    results, seen = [], set()
    for dapil_num, kecamatan_list in DAPIL_KEYWORDS.items():
        for kec in kecamatan_list:
            pattern = r"\b" + re.escape(kec) + r"\b"
            if re.search(pattern, text):
                if dapil_num not in seen:
                    seen.add(dapil_num)
                    results.append({"dapil_number": dapil_num})
                break
    return results


# =====================================================
# MAP MEMBERS — v4 (DB-aware + alias + fallback)
# =====================================================
def map_members(article: dict) -> list[dict]:
    """Deteksi anggota DPRD yang disebut dalam artikel.

    Strategi (bertingkat):
    1. Pakai `find_members_in_text()` dari members_master (jika ada)
    2. Enrich hasil dengan `id` dari dprd_members DB (lookup by name)
    3. Kalau members_master tidak ada, fallback full-text scan ke DB

    Return list[dict]:
    - full_name (str)
    - member_id (int | None)  ← BIGINT dari dprd_members.id
    - jabatan, komisi, fraksi, partai
    - matched_alias (str)
    """
    text = _article_text(article)
    if not text:
        return []

    found: list[dict] = []

    # === STRATEGI 1: members_master ===
    if _MEMBERS_ENABLED and find_members_in_text:
        try:
            found = find_members_in_text(text) or []
        except Exception as exc:
            log.warning("[MAP-MEMBERS] find_members_in_text error: %s", exc)
            found = []

    # === STRATEGI 2: DB fallback (kalau found kosong) ===
    if not found:
        db_members = _load_members_from_db()
        text_lower = text.lower()
        for m in db_members:
            full_name = (m.get("full_name") or "").strip()
            if not full_name or len(full_name) < 4:
                continue

            # Coba match full_name
            matched_alias = None
            if full_name.lower() in text_lower:
                matched_alias = full_name
            else:
                # Coba alias
                aliases = m.get("aliases") or []
                if isinstance(aliases, list):
                    for alias in aliases:
                        if alias and len(str(alias)) >= 4 \
                                and str(alias).lower() in text_lower:
                            matched_alias = str(alias)
                            break

            if matched_alias:
                found.append({
                    "full_name": full_name,
                    "member_id": m.get("id"),
                    "jabatan": m.get("jabatan"),
                    "komisi": (m.get("dprd_commissions") or {}).get("code")
                              if isinstance(m.get("dprd_commissions"), dict)
                              else None,
                    "fraksi": (m.get("dprd_factions") or {}).get("short_name")
                              if isinstance(m.get("dprd_factions"), dict)
                              else None,
                    "partai": m.get("partai"),
                    "matched_alias": matched_alias,
                })

    if not found:
        return []

    # === ENRICH: resolve member_id dari DB (kalau belum ada) ===
    db_members = _load_members_from_db()
    db_by_name = {}
    for m in db_members:
        name = (m.get("full_name") or "").strip().lower()
        if name:
            db_by_name[name] = m

    enriched = []
    for fm in found:
        if not isinstance(fm, dict):
            continue

        fm_out = dict(fm)
        full_name = (fm.get("full_name") or "").strip()

        # Resolve member_id kalau belum
        if not fm_out.get("member_id") and full_name:
            key = full_name.lower()
            db_row = db_by_name.get(key)
            if not db_row:
                # Coba substring match
                for db_name, db_row_candidate in db_by_name.items():
                    if key in db_name or db_name in key:
                        db_row = db_row_candidate
                        break
            if db_row:
                fm_out["member_id"] = db_row.get("id")
                if not fm_out.get("jabatan"):
                    fm_out["jabatan"] = db_row.get("jabatan")
                if not fm_out.get("partai"):
                    fm_out["partai"] = db_row.get("partai")

        # Fallback matched_alias
        if not fm_out.get("matched_alias"):
            fm_out["matched_alias"] = full_name

        enriched.append(fm_out)

    if enriched:
        log.info(
            "[MAP-MEMBERS] '%s' → %d anggota: %s",
            _article_title(article)[:50],
            len(enriched),
            [
                f"{m.get('full_name')}"
                f"(id={m.get('member_id')})"
                for m in enriched
            ],
        )
    return enriched


# =====================================================
# HELPER: detect komisi/fraksi utama
# =====================================================
def detect_primary_commission(article: dict) -> str | None:
    commissions = map_commissions(article)
    return commissions[0]["code"] if commissions else None


def detect_primary_faction(article: dict) -> str | None:
    factions = map_factions(article)
    return factions[0]["code"] if factions else None