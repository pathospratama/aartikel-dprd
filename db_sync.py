"""Lapisan Sinkronisasi & Persistensi Supabase — Schema-Aware v2.

Fitur utama:
- Inisialisasi aman klien Supabase (mendukung modul supabase_client atau env langsung).
- Kanonikalisasi URL, SHA-256 url_hash, dan pembersihan otomatis duplikat eksisting di DB.
- Resolusi otomatis source_id ke tabel `media_sources` (auto-insert jika domain baru).
- Pemuatan & normalisasi 55 Anggota DPRD + ASN Sekretariat lengkap dengan gelar & alias.
- Upsert artikel ke `articles` dan penautan seluruh relasi:
  `article_members`, `article_categories`, `article_commissions`,
  `article_factions`, dan `article_dapils`.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

logger = logging.getLogger("db_sync")

FRONT_TITLES = {"h", "hj", "drs", "dr", "ir", "kh", "prof", "r", "tb"}

_TABLE_COLUMNS_CACHE: Dict[str, Set[str]] = {}
_SOURCE_ID_BY_DOMAIN: Dict[str, int] = {}
_SOURCE_NAME_BY_ID: Dict[int, str] = {}
_MASTER_FK_CACHE: Dict[str, Dict[Any, Any]] = {}
_REL_MEMBER_ID_MODE: Optional[str] = None  # "uuid" atau "bigint"


# =====================================================
# NORMALISASI URL, HASH & WAKTU
# =====================================================
def canonicalize_url(raw_url: str) -> str:
    u = (raw_url or "").strip()
    if not u:
        return ""
    try:
        parsed = urllib.parse.urlparse(u)
        scheme = parsed.scheme.lower() if parsed.scheme in ("http", "https") else "https"
        netloc = parsed.netloc.lower().replace("www.", "")
        path = re.sub(r"/+", "/", parsed.path).rstrip("/")
        q_params = urllib.parse.parse_qsl(parsed.query, keep_blank_values=False)
        clean_q = [
            (k, v)
            for k, v in q_params
            if not k.lower().startswith(("utm_", "fbclid", "gclid", "ref", "share"))
        ]
        query_str = urllib.parse.urlencode(sorted(clean_q))
        return urllib.parse.urlunparse((scheme, netloc, path, "", query_str, ""))
    except Exception:
        return u.rstrip("/")


def compute_url_hash(canonical_url: str) -> str:
    return hashlib.sha256((canonical_url or "").strip().encode("utf-8")).hexdigest()


def extract_domain(url: str) -> str:
    try:
        host = (urllib.parse.urlparse(url).hostname or "").lower()
        return host.removeprefix("www.")
    except Exception:
        return ""


def source_title_key(source: str, title: str) -> str:
    s = re.sub(r"[^a-z0-9]", "", (source or "").lower())
    t = re.sub(r"[^a-z0-9]", "", (title or "").lower())
    return f"{s}::{t}"


def parse_article_datetime(raw_date: Any) -> Optional[datetime]:
    if not raw_date:
        return None
    s = str(raw_date).strip()
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        pass
    try:
        from email.utils import parsedate_to_datetime
        dt = parsedate_to_datetime(s)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def to_iso_datetime(raw_date: Any) -> str:
    dt = parse_article_datetime(raw_date)
    return (dt or datetime.now(timezone.utc)).isoformat()


# =====================================================
# INISIALISASI KLIEN SUPABASE
# =====================================================
def init_supabase_safe() -> Any:
    try:
        import supabase_client  # type: ignore

        for attr in ("get_client", "get_supabase", "init_supabase", "create_supabase_client"):
            fn = getattr(supabase_client, attr, None)
            if callable(fn):
                client = fn()
                if client is not None:
                    return client
        for attr in ("supabase", "client", "sb"):
            val = getattr(supabase_client, attr, None)
            if val is not None:
                return val
    except Exception as e:
        logger.debug(f"[SUPABASE] Lewati supabase_client wrapper: {e}")

    url = os.getenv("SUPABASE_URL")
    key = (
        os.getenv("SUPABASE_SERVICE_KEY")
        or os.getenv("SUPABASE_SERVICE_ROLE_KEY")
        or os.getenv("SUPABASE_KEY")
    )
    if url and key:
        try:
            from supabase import create_client  # type: ignore

            client = create_client(url, key)
            logger.info("✅ Supabase client initialized")
            return client
        except Exception as e:
            logger.warning(f"[SUPABASE] Gagal create_client langsung: {e}")
    return None


def get_table_columns(sb_client: Any, table_name: str) -> Set[str]:
    if table_name in _TABLE_COLUMNS_CACHE:
        return _TABLE_COLUMNS_CACHE[table_name]
    try:
        res = sb_client.table(table_name).select("*").limit(1).execute()
        if res and getattr(res, "data", None) and len(res.data) > 0:
            cols = set(res.data[0].keys())
            _TABLE_COLUMNS_CACHE[table_name] = cols
            return cols
    except Exception:
        pass
    return set()


# =====================================================
# MASTER ANGGOTA DPRD & ASN SEKRETARIAT
# =====================================================
def format_member_names(full_name: str, gelar: Optional[str]) -> Tuple[str, str]:
    clean_name = re.sub(r"\s+", " ", (full_name or "").strip())
    raw_gelar = (gelar or "").strip()
    if not raw_gelar or raw_gelar == "-":
        return clean_name, clean_name

    front_parts: List[str] = []
    back_parts: List[str] = []

    for token in raw_gelar.split(","):
        t = re.sub(r"\s+", " ", token.strip())
        if not t or t == "-":
            continue
        key = re.sub(r"[^a-z]", "", t.lower())
        if key in FRONT_TITLES:
            front_parts.append(t)
        else:
            back_parts.append(t)

    prefix = (" ".join(front_parts) + " ") if front_parts else ""
    search_name = re.sub(r"\s+", " ", f"{prefix}{clean_name}").strip()
    display_name = f"{search_name}, {', '.join(back_parts)}" if back_parts else search_name
    return search_name, display_name


def is_asn_member(row: Dict[str, Any]) -> bool:
    fraksi = (row.get("fraksi") or "").strip().lower()
    if "sekretariat dprd" in fraksi or "(asn)" in fraksi:
        return True
    jabatan = (row.get("jabatan") or "").strip().lower()
    if any(k in jabatan for k in ("sekwan", "sekretaris dprd", "kepala bagian", "kabag", "kasubag")):
        return True
    return False


def load_all_registered_members(sb_client: Any = None) -> List[Dict[str, Any]]:
    db_members: List[Dict[str, Any]] = []
    if sb_client is not None:
        try:
            res = (
                sb_client.table("members")
                .select("*")
                .eq("is_active", True)
                .order("created_at", desc=False)
                .execute()
            )
            if res and getattr(res, "data", None):
                db_members = list(res.data)
                logger.info(f"[MASTER] Memuat {len(db_members)} anggota/ASN aktif dari Supabase.")
        except Exception as e:
            logger.warning(f"[MASTER] Gagal membaca tabel members: {e}")

    normalized: List[Dict[str, Any]] = []
    for idx, m in enumerate(db_members, start=1):
        core_name = re.sub(r"\s+", " ", (m.get("full_name") or m.get("name") or "").strip())
        if not core_name:
            continue

        gelar = (m.get("gelar") or "").strip()
        jabatan = re.sub(r"\s+", " ", (m.get("jabatan") or "Anggota DPRD").strip())
        fraksi = re.sub(r"\s+", " ", (m.get("fraksi") or "").strip())
        partai = re.sub(r"\s+", " ", (m.get("partai") or "").strip())
        komisi = re.sub(r"\s+", " ", (m.get("komisi") or "").strip())

        search_name, display_name = format_member_names(core_name, gelar)
        is_asn = is_asn_member(m)

        aliases: Set[str] = {display_name, search_name, core_name}
        core_word_count = len(core_name.split())

        raw_aliases = m.get("aliases")
        if isinstance(raw_aliases, str):
            try:
                raw_aliases = json.loads(raw_aliases)
            except Exception:
                raw_aliases = []
        if isinstance(raw_aliases, list):
            for al in raw_aliases:
                al_clean = re.sub(r"\s+", " ", str(al or "").strip())
                if not al_clean:
                    continue
                if len(al_clean.split()) >= 2 or (
                    core_word_count == 1 and al_clean.lower() == core_name.lower()
                ):
                    aliases.add(al_clean)

        item = dict(m)
        item["order_index"] = idx
        item["name"] = display_name
        item["core_name"] = core_name
        item["search_name"] = search_name
        item["gelar"] = gelar
        item["jabatan"] = jabatan
        item["fraksi"] = fraksi
        item["partai"] = partai
        item["komisi"] = komisi
        item["aliases"] = sorted(aliases, key=len, reverse=True)
        item["role_group"] = "ASN/Staf" if is_asn else "DPRD"
        normalized.append(item)

    return normalized


# =====================================================
# MEDIA SOURCES & MASTER FOREIGN KEYS
# =====================================================
def preload_media_sources(sb_client: Any) -> Dict[int, str]:
    if sb_client is None:
        return _SOURCE_NAME_BY_ID
    try:
        res = sb_client.table("media_sources").select("id,name,domain").execute()
        for row in getattr(res, "data", None) or []:
            sid = row.get("id")
            if sid is None:
                continue
            sid_int = int(sid)
            name = (row.get("name") or "").strip()
            domain = (row.get("domain") or "").strip().lower().removeprefix("www.")
            if name:
                _SOURCE_NAME_BY_ID[sid_int] = name
            if domain:
                _SOURCE_ID_BY_DOMAIN[domain] = sid_int
        logger.info(f"[SOURCES] Terindeks {len(_SOURCE_NAME_BY_ID)} media dari media_sources.")
    except Exception as e:
        logger.warning(f"[SOURCES] Gagal memuat media_sources: {e}")
    return _SOURCE_NAME_BY_ID


def get_source_name_by_id(source_id: Any) -> Optional[str]:
    if source_id is None:
        return None
    try:
        return _SOURCE_NAME_BY_ID.get(int(source_id))
    except Exception:
        return None


def get_or_create_source_id(
    sb_client: Any, source_name: str, article_url: str, is_official: bool = False
) -> Optional[int]:
    domain = extract_domain(article_url)
    if not domain:
        slug = re.sub(r"[^a-z0-9]", "", (source_name or "unknown").lower()) or "unknown"
        domain = f"{slug}.internal"

    if domain in _SOURCE_ID_BY_DOMAIN:
        return _SOURCE_ID_BY_DOMAIN[domain]

    try:
        res = (
            sb_client.table("media_sources")
            .select("id,name")
            .eq("domain", domain)
            .limit(1)
            .execute()
        )
        rows = getattr(res, "data", None) or []
        if rows:
            sid = int(rows[0]["id"])
            _SOURCE_ID_BY_DOMAIN[domain] = sid
            _SOURCE_NAME_BY_ID[sid] = rows[0].get("name") or source_name
            return sid
    except Exception:
        pass

    try:
        ins = (
            sb_client.table("media_sources")
            .insert({
                "name": (source_name or domain)[:150],
                "domain": domain,
                "tier": 1 if is_official else 2,
            })
            .execute()
        )
        rows = getattr(ins, "data", None) or []
        if rows:
            sid = int(rows[0]["id"])
            _SOURCE_ID_BY_DOMAIN[domain] = sid
            _SOURCE_NAME_BY_ID[sid] = rows[0].get("name") or source_name
            return sid
    except Exception as e:
        try:
            res = (
                sb_client.table("media_sources")
                .select("id,name")
                .eq("domain", domain)
                .limit(1)
                .execute()
            )
            rows = getattr(res, "data", None) or []
            if rows:
                sid = int(rows[0]["id"])
                _SOURCE_ID_BY_DOMAIN[domain] = sid
                _SOURCE_NAME_BY_ID[sid] = rows[0].get("name") or source_name
                return sid
        except Exception:
            pass
        logger.warning(f"[SOURCES] Gagal membuat source '{source_name}' ({domain}): {e}")

    return None


def preload_master_fk_maps(sb_client: Any) -> Dict[str, Dict[Any, Any]]:
    global _MASTER_FK_CACHE
    if _MASTER_FK_CACHE:
        return _MASTER_FK_CACHE

    def _fetch_map(table: str, key_col: str) -> Dict[Any, Any]:
        try:
            res = sb_client.table(table).select(f"id,{key_col}").execute()
            return {
                r[key_col]: r["id"]
                for r in (getattr(res, "data", None) or [])
                if r.get(key_col) is not None
            }
        except Exception:
            return {}

    _MASTER_FK_CACHE = {
        "categories": _fetch_map("dprd_categories", "slug"),
        "commissions": _fetch_map("dprd_commissions", "code"),
        "factions": _fetch_map("dprd_factions", "short_name"),
        "dapils": _fetch_map("dprd_dapils", "dapil_number"),
    }
    return _MASTER_FK_CACHE


# =====================================================
# INDEKS ARTIKEL EKSISTING & DEDUPLIKASI DB
# =====================================================
def load_existing_db_index(
    sb_client: Any,
) -> Tuple[Dict[str, str], Dict[str, str], Dict[str, str], int]:
    url_to_id: Dict[str, str] = {}
    hash_to_id: Dict[str, str] = {}
    st_to_id: Dict[str, str] = {}
    if sb_client is None:
        return url_to_id, hash_to_id, st_to_id, 0

    preload_media_sources(sb_client)

    try:
        offset = 0
        page_size = 1000
        duplicate_ids_to_clean: List[str] = []

        while True:
            res = (
                sb_client.table("articles")
                .select("id,source_id,canonical_url,url_hash,title")
                .range(offset, offset + page_size - 1)
                .execute()
            )
            rows = getattr(res, "data", None) or []
            if not rows:
                break

            for r in rows:
                aid = r.get("id")
                if not aid:
                    continue
                raw_c_url = r.get("canonical_url") or ""
                c_url = canonicalize_url(raw_c_url)
                u_hash = (r.get("url_hash") or "").strip() or (compute_url_hash(c_url) if c_url else "")
                sid = r.get("source_id")
                src_name = _SOURCE_NAME_BY_ID.get(int(sid), str(sid or "")) if sid is not None else ""
                st_key = source_title_key(src_name, r.get("title") or "")

                if st_key and st_key in st_to_id and st_to_id[st_key] != aid:
                    duplicate_ids_to_clean.append(aid)
                    continue

                if c_url:
                    url_to_id[c_url] = aid
                if u_hash:
                    hash_to_id[u_hash] = aid
                if st_key:
                    st_to_id[st_key] = aid

            if len(rows) < page_size:
                break
            offset += page_size

        if duplicate_ids_to_clean:
            for dup_id in duplicate_ids_to_clean[:200]:
                try:
                    sb_client.table("article_members").delete().eq("article_id", dup_id).execute()
                    sb_client.table("articles").delete().eq("id", dup_id).execute()
                except Exception:
                    pass
            logger.info(
                f"[DB-DEDUP] Membersihkan {len(duplicate_ids_to_clean)} duplikat identik di DB."
            )

        logger.info(f"[DB-INDEX] Terindeks {len(url_to_id)} artikel unik eksisting di Supabase.")
        return url_to_id, hash_to_id, st_to_id, len(url_to_id)
    except Exception as e:
        logger.warning(f"[DB-INDEX] Gagal memuat indeks artikel eksisting: {e}")
        return url_to_id, hash_to_id, st_to_id, 0


# =====================================================
# PENAUTAN RELASI & UPSERT ARTIKEL
# =====================================================
def link_article_member(
    sb_client: Any, article_id: str, member: Dict[str, Any], score: float
) -> None:
    global _REL_MEMBER_ID_MODE
    member_uuid = member.get("id")
    member_int = member.get("order_index")

    def _build_payload(mem_val: Any) -> Dict[str, Any]:
        return {
            "article_id": article_id,
            "member_id": mem_val,
            "matched_alias": (member.get("matched_alias") or member.get("name") or "")[:200],
            "match_confidence": round(min(1.0, max(0.5, score / 100.0)), 3),
            "match_method": "exact_alias",
            "context_snippet": (member.get("context_snippet") or "")[:500],
        }

    if _REL_MEMBER_ID_MODE == "bigint":
        candidates = [member_int]
    elif _REL_MEMBER_ID_MODE == "uuid":
        candidates = [member_uuid]
    else:
        candidates = [member_uuid, member_int]

    for idx_try, mem_val in enumerate(candidates):
        if mem_val is None:
            continue
        payload = _build_payload(mem_val)
        try:
            chk = (
                sb_client.table("article_members")
                .select("id")
                .eq("article_id", article_id)
                .eq("member_id", mem_val)
                .limit(1)
                .execute()
            )
            if getattr(chk, "data", None):
                if _REL_MEMBER_ID_MODE is None:
                    _REL_MEMBER_ID_MODE = "uuid" if idx_try == 0 else "bigint"
                return

            sb_client.table("article_members").insert(payload).execute()
            if _REL_MEMBER_ID_MODE is None:
                _REL_MEMBER_ID_MODE = "uuid" if idx_try == 0 else "bigint"
            return
        except Exception as e:
            err_str = str(e).lower()
            if "bigint" in err_str or "22p02" in err_str:
                _REL_MEMBER_ID_MODE = "bigint"
                continue
            if "uuid" in err_str:
                _REL_MEMBER_ID_MODE = "uuid"
                continue
            if "duplicate" in err_str or "unique" in err_str:
                return
            logger.debug(f"[REL-MEMBER] Gagal tautkan member {mem_val}: {e}")
            break


def upsert_articles_and_relations(
    sb_client: Any,
    articles: List[Dict[str, Any]],
    url_to_id: Dict[str, str],
    hash_to_id: Dict[str, str],
    st_to_id: Dict[str, str],
) -> Tuple[int, int]:
    if sb_client is None or not articles:
        return 0, 0

    master_fk = preload_master_fk_maps(sb_client)
    inserted_new = 0
    updated_existing = 0

    for art in articles:
        raw_url = (art.get("canonical_url") or art.get("url") or art.get("link") or "").strip()
        c_url = canonicalize_url(raw_url)
        title = (art.get("title") or "").strip()
        source_name = (art.get("source") or "Unknown").strip()
        if not c_url or not title:
            continue

        u_hash = compute_url_hash(c_url)
        st_key = source_title_key(source_name, title)
        existing_id = hash_to_id.get(u_hash) or url_to_id.get(c_url) or st_to_id.get(st_key)

        source_id = get_or_create_source_id(
            sb_client,
            source_name=source_name,
            article_url=c_url,
            is_official=bool(art.get("is_official", False)),
        )
        if source_id is None:
            logger.warning(f"[DB-SYNC] Lewati '{title[:40]}' karena source_id gagal diperoleh.")
            continue

        content_clean = (
            art.get("content_clean")
            or art.get("content")
            or art.get("summary")
            or art.get("excerpt")
            or ""
        ).strip()
        excerpt = (art.get("excerpt") or art.get("summary") or content_clean)[:300].strip()

        raw_sentiment = art.get("sentiment")
        if isinstance(raw_sentiment, dict):
            sentiment_json = raw_sentiment
        elif isinstance(raw_sentiment, str) and raw_sentiment.strip():
            sentiment_json = {"label": raw_sentiment.strip()}
        else:
            sentiment_json = {"label": "neutral"}

        raw_kw = art.get("matched_keywords")
        if not isinstance(raw_kw, list):
            raw_kw = [m["name"] for m in (art.get("matched_members") or [])]

        score_val = round(float(art.get("relevance_score") or art.get("score") or 0.0), 2)
        curation_val = (
            art.get("curation_status")
            or art.get("status")
            or ("AUTO_PUBLISHED" if score_val >= 70.0 else "PENDING_REVIEW")
        )

        payload: Dict[str, Any] = {
            "source_id": source_id,
            "canonical_url": c_url,
            "url_hash": u_hash,
            "title": title[:500],
            "excerpt": excerpt,
            "content_clean": content_clean,
            "thumbnail_url": (art.get("thumbnail_url") or art.get("image") or "")[:1000],
            "author": (art.get("author") or "")[:200],
            "published_at": to_iso_datetime(art.get("published_at") or art.get("date")),
            "relevance_score": score_val,
            "curation_status": curation_val,
            "matched_keywords": raw_kw,
            "sentiment": sentiment_json,
        }
        if art.get("sentiment_score") is not None:
            try:
                payload["sentiment_score"] = float(art["sentiment_score"])
            except (ValueError, TypeError):
                pass

        try:
            article_id = existing_id
            if existing_id is not None:
                upd_payload = {
                    k: v for k, v in payload.items() if k not in ("canonical_url", "url_hash")
                }
                sb_client.table("articles").update(upd_payload).eq("id", existing_id).execute()
                updated_existing += 1
            else:
                ins = sb_client.table("articles").insert(payload).execute()
                ins_rows = getattr(ins, "data", None) or []
                if ins_rows:
                    article_id = ins_rows[0].get("id")
                    url_to_id[c_url] = article_id
                    hash_to_id[u_hash] = article_id
                    st_to_id[st_key] = article_id
                    inserted_new += 1

            if article_id:
                for m in (art.get("matched_members") or []):
                    link_article_member(sb_client, article_id, m, score_val)

                for cat in (art.get("categories") or []):
                    if isinstance(cat, dict):
                        cid = master_fk["categories"].get(cat.get("slug"))
                        if cid:
                            try:
                                sb_client.table("article_categories").upsert(
                                    {
                                        "article_id": article_id,
                                        "category_id": cid,
                                        "is_primary": bool(cat.get("is_primary", False)),
                                        "category_score": float(cat.get("score", 0)),
                                    },
                                    on_conflict="article_id,category_id",
                                ).execute()
                            except Exception:
                                pass

                for com in (art.get("commissions") or []):
                    if isinstance(com, dict):
                        cid = master_fk["commissions"].get(com.get("code"))
                        if cid:
                            try:
                                sb_client.table("article_commissions").upsert(
                                    {
                                        "article_id": article_id,
                                        "commission_id": cid,
                                        "mention_count": int(com.get("mention_count", 1)),
                                    },
                                    on_conflict="article_id,commission_id",
                                ).execute()
                            except Exception:
                                pass

                for fac in (art.get("factions") or []):
                    if isinstance(fac, dict):
                        fid = master_fk["factions"].get(fac.get("code"))
                        if fid:
                            try:
                                sb_client.table("article_factions").upsert(
                                    {
                                        "article_id": article_id,
                                        "faction_id": fid,
                                        "mention_count": int(fac.get("mention_count", 1)),
                                    },
                                    on_conflict="article_id,faction_id",
                                ).execute()
                            except Exception:
                                pass

                for dap in (art.get("dapils") or []):
                    if isinstance(dap, dict):
                        did = master_fk["dapils"].get(dap.get("dapil_number"))
                        if did:
                            try:
                                sb_client.table("article_dapils").upsert(
                                    {"article_id": article_id, "dapil_id": did},
                                    on_conflict="article_id,dapil_id",
                                ).execute()
                            except Exception:
                                pass

        except Exception as e:
            err_msg = str(e).lower()
            if "duplicate" in err_msg or "unique" in err_msg:
                updated_existing += 1
            else:
                logger.warning(f"[DB-SYNC-ERR] '{title[:45]}': {e}")

    return inserted_new, updated_existing


def fetch_combined_db_articles(
    sb_client: Any, fallback_articles: List[Dict[str, Any]]
) -> Tuple[List[Dict[str, Any]], bool]:
    if sb_client is None:
        return fallback_articles, False

    preload_media_sources(sb_client)

    try:
        all_rows: List[Dict[str, Any]] = []
        offset = 0
        page_size = 1000

        while True:
            res = (
                sb_client.table("articles")
                .select(
                    "id,source_id,canonical_url,title,excerpt,content_clean,"
                    "published_at,relevance_score,curation_status"
                )
                .range(offset, offset + page_size - 1)
                .execute()
            )
            rows = getattr(res, "data", None) or []
            if not rows:
                break
            all_rows.extend(rows)
            if len(rows) < page_size:
                break
            offset += page_size

        return (all_rows if all_rows else fallback_articles), True
    except Exception as e:
        logger.warning(f"[DB-READ] Gagal membaca tabel articles dari DB ({e})")
        return fallback_articles, False