"""Lapisan Sinkronisasi & Persistensi Supabase — Schema-Aware v4.

Fitur utama:
- Inisialisasi aman klien Supabase (mendukung modul supabase_client atau env langsung).
- Pencatatan lifecycle eksekusi scraper ke tabel `scrape_runs` (schema-aware + auto-retry).
- Kanonikalisasi URL, SHA-256 url_hash, dan pembersihan aman duplikat non-manual di DB.
- Proteksi penuh artikel manual/terproteksi (MANUAL_PUBLISHED, dll.) agar tidak tertimpa/terhapus scraper.
- Proteksi thumbnail di Supabase Storage bucket `news-thumbnails` agar tidak tertimpa hotlink eksternal.
- Resolusi otomatis source_id ke tabel `media_sources` (auto-insert jika domain baru).
- Pemuatan & normalisasi 55 Anggota DPRD + ASN Sekretariat lengkap dengan gelar & alias.
- Upsert artikel ke `articles` dan penautan seluruh relasi:
  `article_members`, `article_categories`, `article_commissions`,
  `article_factions`, dan `article_dapils`.
- Thread-safe untuk eksekusi paralel (workers > 1).
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import time
import urllib.parse
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

logger = logging.getLogger("db_sync")

FRONT_TITLES = {"h", "hj", "drs", "dr", "ir", "kh", "prof", "r", "tb"}
SUPABASE_THUMBNAIL_BUCKET = (
    os.getenv("SUPABASE_THUMBNAIL_BUCKET") or "news-thumbnails"
).strip() or "news-thumbnails"

PROTECTED_CURATION_STATUSES: Set[str] = {
    "MANUAL_PUBLISHED",
    "MANUAL_DRAFT",
    "MANUAL_ARCHIVED",
    "MANUAL_HIDDEN",
    "ARCHIVED",
    "REJECTED",
    "HIDDEN",
    "PUBLISHED",
}

_ARTICLE_CHILD_TABLES: Tuple[str, ...] = (
    "article_members",
    "article_categories",
    "article_commissions",
    "article_factions",
    "article_dapils",
)

_CACHE_LOCK = threading.RLock()
_TABLE_COLUMNS_CACHE: Dict[str, Set[str]] = {}
_TABLE_SAMPLE_CACHE: Dict[str, Dict[str, Any]] = {}
_SOURCE_ID_BY_DOMAIN: Dict[str, int] = {}
_SOURCE_NAME_BY_ID: Dict[int, str] = {}
_MASTER_FK_CACHE: Dict[str, Dict[Any, Any]] = {}
_ARTICLE_STATUS_BY_ID: Dict[str, str] = {}
_ARTICLE_THUMB_BY_ID: Dict[str, str] = {}
_REL_MEMBER_ID_MODE: Optional[str] = None  # "uuid" atau "bigint"


# =====================================================
# NORMALISASI URL, HASH, WAKTU & GUARD STATUS/STORAGE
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


def is_protected_status(status: Any) -> bool:
    s = str(status or "").strip().upper()
    if not s:
        return False
    return s.startswith("MANUAL_") or s in PROTECTED_CURATION_STATUSES


def is_storage_thumbnail(url: Any) -> bool:
    u = str(url or "").strip().lower()
    if not u:
        return False
    bucket = SUPABASE_THUMBNAIL_BUCKET.lower()
    if (
        f"/storage/v1/object/public/{bucket}/" in u
        or f"/storage/v1/object/sign/{bucket}/" in u
        or f"/storage/v1/render/image/public/{bucket}/" in u
    ):
        return True
    sb_url = (os.getenv("SUPABASE_URL") or "").strip().lower()
    sb_host = urllib.parse.urlparse(sb_url).hostname or "" if sb_url else ""
    if sb_host and sb_host in u and f"/{bucket}/" in u:
        return True
    return False


# =====================================================
# INISIALISASI KLIEN SUPABASE & INTROSPEKSI SKEMA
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
        os.getenv("SUPABASE_SERVICE_ROLE_KEY")
        or os.getenv("SUPABASE_SERVICE_KEY")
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


def _get_table_meta(sb_client: Any, table_name: str) -> Tuple[Set[str], Dict[str, Any]]:
    with _CACHE_LOCK:
        if table_name in _TABLE_COLUMNS_CACHE:
            return set(_TABLE_COLUMNS_CACHE[table_name]), dict(_TABLE_SAMPLE_CACHE.get(table_name, {}))
    if sb_client is None:
        return set(), {}
    try:
        res = sb_client.table(table_name).select("*").limit(1).execute()
        rows = getattr(res, "data", None) or []
        if rows and isinstance(rows[0], dict):
            sample = dict(rows[0])
            cols = set(sample.keys())
            with _CACHE_LOCK:
                _TABLE_COLUMNS_CACHE[table_name] = cols
                _TABLE_SAMPLE_CACHE[table_name] = sample
            return set(cols), sample
    except Exception as e:
        logger.debug(f"[SCHEMA] Gagal introspeksi tabel {table_name}: {e}")
    return set(), {}


def get_table_columns(sb_client: Any, table_name: str) -> Set[str]:
    cols, _ = _get_table_meta(sb_client, table_name)
    return cols


# =====================================================
# PENCATATAN LOG EKSEKUSI `scrape_runs` (SCHEMA-AWARE)
# =====================================================
def _extract_bad_column_from_error(err_str: str) -> Optional[str]:
    patterns = (
        r"Could not find the '([^']+)' column",
        r'column "([^"]+)" of relation',
        r"column ([a-zA-Z_][a-zA-Z0-9_]*) does not exist",
        r"invalid input syntax for type [^:]+: .* column \"([^\"]+)\"",
    )
    for pat in patterns:
        m = re.search(pat, err_str, flags=re.IGNORECASE)
        if m:
            return m.group(1)
    return None


def _coerce_value_for_sample(value: Any, sample_val: Any) -> Any:
    if value is None:
        return None
    if isinstance(sample_val, bool):
        return bool(value)
    if isinstance(sample_val, int):
        try:
            return int(value)
        except (ValueError, TypeError):
            return None
    if isinstance(sample_val, float):
        try:
            return float(value)
        except (ValueError, TypeError):
            return None
    if isinstance(sample_val, str):
        if isinstance(value, (dict, list)):
            return json.dumps(value, ensure_ascii=False)
        return str(value)
    if isinstance(sample_val, (dict, list)):
        return value
    return value


def _build_scrape_run_candidates(
    *,
    status: str,
    started_at: Optional[str] = None,
    finished_at: Optional[str] = None,
    articles_saved: int = 0,
    stats: Optional[Dict[str, Any]] = None,
    mode: str = "INCREMENTAL",
    trigger: str = "manual",
    duration_seconds: Optional[float] = None,
    error_message: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    s = stats or {}
    inserted = int(s.get("inserted", 0) or 0)
    updated = int(s.get("updated", 0) or 0)
    found = int(s.get("raw_found", 0) or 0)
    accepted = int(s.get("accepted", 0) or 0)
    sources_total = int(s.get("sources_total", 0) or 0)
    sources_ok = int(s.get("sources_ok", 0) or 0)
    sources_failed = int(s.get("sources_failed", 0) or 0)
    errors_list = [str(e)[:400] for e in (s.get("errors") or [])][:25]

    merged_err = error_message
    if not merged_err and errors_list:
        merged_err = " | ".join(errors_list[:3])
    if merged_err:
        merged_err = str(merged_err)[:2000]

    meta_obj = dict(metadata or {})
    meta_obj.update({
        "mode": mode,
        "trigger": trigger,
        "sources_total": sources_total,
        "sources_ok": sources_ok,
        "sources_failed": sources_failed,
        "raw_found": found,
        "accepted": accepted,
        "inserted": inserted,
        "updated": updated,
        "articles_saved": int(articles_saved),
    })

    gh_run_id = os.getenv("GITHUB_RUN_ID")
    gh_run_num = os.getenv("GITHUB_RUN_NUMBER")
    dur_val = round(float(duration_seconds), 2) if duration_seconds is not None else None

    candidates: Dict[str, Any] = {
        "status": status,
        "articles_saved": int(articles_saved),
        "articles_found": found,
        "articles_inserted": inserted,
        "articles_updated": updated,
        "articles_accepted": accepted,
        "found": found,
        "inserted": inserted,
        "updated": updated,
        "new_articles": inserted,
        "updated_articles": updated,
        "total_articles": int(articles_saved),
        "sources_total": sources_total,
        "sources_ok": sources_ok,
        "sources_failed": sources_failed,
        "sources_succeeded": sources_ok,
        "total_sources": sources_total,
        "mode": mode,
        "run_mode": mode,
        "trigger": trigger,
        "trigger_type": trigger,
        "error_message": merged_err,
        "error": merged_err,
        "errors": errors_list if errors_list else None,
        "metadata": meta_obj,
        "stats": meta_obj,
    }
    if started_at:
        candidates["started_at"] = started_at
    if finished_at:
        candidates["finished_at"] = finished_at
    if dur_val is not None:
        candidates["duration_seconds"] = dur_val
        candidates["duration_sec"] = dur_val
    if gh_run_id:
        candidates["github_run_id"] = gh_run_id
    if gh_run_num and gh_run_num.isdigit():
        candidates["github_run_number"] = int(gh_run_num)
    return candidates


def _filter_payload_for_schema(
    candidates: Dict[str, Any],
    cols: Set[str],
    sample: Dict[str, Any],
    exclude: Set[str],
    fallback_keys: Tuple[str, ...],
) -> Dict[str, Any]:
    payload: Dict[str, Any] = {}
    if cols:
        for k, v in candidates.items():
            if k in exclude or k not in cols:
                continue
            if v is None and k not in ("finished_at", "error_message", "error"):
                continue
            payload[k] = _coerce_value_for_sample(v, sample.get(k))
    else:
        for k in fallback_keys:
            if k in exclude or k not in candidates:
                continue
            payload[k] = candidates[k]
    return payload


def _insert_scrape_run_row(
    sb_client: Any,
    payload: Dict[str, Any],
    pk_col: str,
) -> Optional[Any]:
    attempt_payload = dict(payload)
    for _ in range(8):
        try:
            res = sb_client.table("scrape_runs").insert(attempt_payload).execute()
            rows = getattr(res, "data", None) or []
            if rows and isinstance(rows[0], dict):
                return rows[0].get(pk_col) or rows[0].get("run_id") or rows[0].get("id")
            return None
        except Exception as e:
            err_str = str(e)
            err_low = err_str.lower()

            m_null = re.search(r'null value in column "([^"]+)"', err_low)
            if m_null:
                req_col = m_null.group(1)
                if req_col in ("run_id", "id") and req_col not in attempt_payload:
                    attempt_payload[req_col] = str(uuid.uuid4())
                    continue
                if req_col == "articles_saved" and req_col not in attempt_payload:
                    attempt_payload[req_col] = 0
                    continue

            if ("uuid" in err_low or "bigint" in err_low or "22p02" in err_low) and pk_col in attempt_payload:
                if "bigint" in err_low or "integer" in err_low:
                    gh_id = os.getenv("GITHUB_RUN_ID")
                    attempt_payload[pk_col] = int(gh_id) if (gh_id and gh_id.isdigit()) else int(time.time())
                    continue
                if "uuid" in err_low:
                    attempt_payload[pk_col] = str(uuid.uuid4())
                    continue

            bad_col = _extract_bad_column_from_error(err_str)
            if bad_col and bad_col in attempt_payload:
                logger.debug(f"[SCRAPE-RUN] Hapus kolom tidak cocok saat insert: {bad_col}")
                attempt_payload.pop(bad_col, None)
                continue

            logger.warning(f"[SCRAPE-RUN] Gagal insert ke scrape_runs: {err_str}")
            return None
    return None


def start_scrape_run(
    sb_client: Any,
    mode: str = "INCREMENTAL",
    trigger: str = "manual",
    metadata: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Mencatat baris baru `status='running'` pada tabel `scrape_runs`."""
    if sb_client is None:
        return None

    started_at = datetime.now(timezone.utc).isoformat()
    cols, sample = _get_table_meta(sb_client, "scrape_runs")
    pk_col = "run_id" if "run_id" in cols else ("id" if "id" in cols else "run_id")

    candidates = _build_scrape_run_candidates(
        status="running",
        started_at=started_at,
        articles_saved=0,
        mode=mode,
        trigger=trigger,
        metadata=metadata,
    )
    payload = _filter_payload_for_schema(
        candidates=candidates,
        cols=cols,
        sample=sample,
        exclude={pk_col, "finished_at", "duration_seconds", "duration_sec"},
        fallback_keys=("started_at", "status", "articles_saved"),
    )

    pk_val = _insert_scrape_run_row(sb_client, payload, pk_col)
    if pk_val is not None:
        logger.info(f"[SCRAPE-RUN] Mulai run {pk_col}={pk_val} (mode={mode}, trigger={trigger})")
        return {"pk_col": pk_col, "pk_val": pk_val, "started_at": started_at}

    logger.warning("[SCRAPE-RUN] Start run tidak mengembalikan ID; akan fallback insert saat finish.")
    return {"pk_col": pk_col, "pk_val": None, "started_at": started_at}


def finish_scrape_run(
    sb_client: Any,
    run_handle: Optional[Dict[str, Any]],
    *,
    status: str,
    articles_saved: int,
    duration_seconds: float,
    mode: str = "INCREMENTAL",
    trigger: str = "manual",
    stats: Optional[Dict[str, Any]] = None,
    error_message: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> bool:
    """Menyelesaikan baris `scrape_runs` (update jika ada handle, atau insert langsung)."""
    if sb_client is None:
        return False

    norm_status = status if status in ("success", "partial", "failed") else "partial"
    finished_at = datetime.now(timezone.utc).isoformat()
    cols, sample = _get_table_meta(sb_client, "scrape_runs")
    pk_col = (
        (run_handle or {}).get("pk_col")
        or ("run_id" if "run_id" in cols else ("id" if "id" in cols else "run_id"))
    )
    pk_val = (run_handle or {}).get("pk_val")
    started_at = (run_handle or {}).get("started_at") or finished_at

    candidates = _build_scrape_run_candidates(
        status=norm_status,
        started_at=started_at,
        finished_at=finished_at,
        articles_saved=articles_saved,
        stats=stats,
        mode=mode,
        trigger=trigger,
        duration_seconds=duration_seconds,
        error_message=error_message,
        metadata=metadata,
    )

    if pk_val is not None:
        upd_payload = _filter_payload_for_schema(
            candidates=candidates,
            cols=cols,
            sample=sample,
            exclude={pk_col, "started_at"},
            fallback_keys=("finished_at", "status", "articles_saved"),
        )
        for _ in range(8):
            try:
                sb_client.table("scrape_runs").update(upd_payload).eq(pk_col, pk_val).execute()
                logger.info(
                    f"[SCRAPE-RUN] Selesai run {pk_col}={pk_val} | status={norm_status} | articles_saved={articles_saved}"
                )
                return True
            except Exception as e:
                err_str = str(e)
                bad_col = _extract_bad_column_from_error(err_str)
                if bad_col and bad_col in upd_payload:
                    upd_payload.pop(bad_col, None)
                    continue
                logger.warning(f"[SCRAPE-RUN] Gagal update {pk_col}={pk_val}: {err_str}")
                break

    ins_payload = _filter_payload_for_schema(
        candidates=candidates,
        cols=cols,
        sample=sample,
        exclude={pk_col},
        fallback_keys=("started_at", "finished_at", "status", "articles_saved"),
    )
    inserted_pk = _insert_scrape_run_row(sb_client, ins_payload, pk_col)
    if inserted_pk is not None:
        logger.info(
            f"[SCRAPE-RUN] Fallback insert selesai {pk_col}={inserted_pk} | status={norm_status} | articles_saved={articles_saved}"
        )
        return True
    return False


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
        with _CACHE_LOCK:
            return dict(_SOURCE_NAME_BY_ID)
    try:
        res = sb_client.table("media_sources").select("id,name,domain").execute()
        with _CACHE_LOCK:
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
            return dict(_SOURCE_NAME_BY_ID)
    except Exception as e:
        logger.warning(f"[SOURCES] Gagal memuat media_sources: {e}")
        with _CACHE_LOCK:
            return dict(_SOURCE_NAME_BY_ID)


def get_source_name_by_id(source_id: Any) -> Optional[str]:
    if source_id is None:
        return None
    try:
        with _CACHE_LOCK:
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

    with _CACHE_LOCK:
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
            with _CACHE_LOCK:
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
            with _CACHE_LOCK:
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
                with _CACHE_LOCK:
                    _SOURCE_ID_BY_DOMAIN[domain] = sid
                    _SOURCE_NAME_BY_ID[sid] = rows[0].get("name") or source_name
                return sid
        except Exception:
            pass
        logger.warning(f"[SOURCES] Gagal membuat source '{source_name}' ({domain}): {e}")

    return None


def preload_master_fk_maps(sb_client: Any) -> Dict[str, Dict[Any, Any]]:
    global _MASTER_FK_CACHE
    with _CACHE_LOCK:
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

    maps = {
        "categories": _fetch_map("dprd_categories", "slug"),
        "commissions": _fetch_map("dprd_commissions", "code"),
        "factions": _fetch_map("dprd_factions", "short_name"),
        "dapils": _fetch_map("dprd_dapils", "dapil_number"),
    }
    with _CACHE_LOCK:
        _MASTER_FK_CACHE = maps
        return _MASTER_FK_CACHE


# =====================================================
# INDEKS ARTIKEL EKSISTING, CACHE GUARD & DEDUPLIKASI
# =====================================================
def _delete_article_cascade(sb_client: Any, article_id: str) -> None:
    for child_tbl in _ARTICLE_CHILD_TABLES:
        try:
            sb_client.table(child_tbl).delete().eq("article_id", article_id).execute()
        except Exception:
            pass
    sb_client.table("articles").delete().eq("id", article_id).execute()
    with _CACHE_LOCK:
        _ARTICLE_STATUS_BY_ID.pop(article_id, None)
        _ARTICLE_THUMB_BY_ID.pop(article_id, None)


def _get_existing_article_guard(sb_client: Any, article_id: str) -> Tuple[str, str]:
    with _CACHE_LOCK:
        if article_id in _ARTICLE_STATUS_BY_ID:
            return (
                _ARTICLE_STATUS_BY_ID[article_id],
                _ARTICLE_THUMB_BY_ID.get(article_id, ""),
            )

    if sb_client is None:
        return "", ""

    try:
        res = (
            sb_client.table("articles")
            .select("curation_status,thumbnail_url")
            .eq("id", article_id)
            .limit(1)
            .execute()
        )
        rows = getattr(res, "data", None) or []
        if rows and isinstance(rows[0], dict):
            status_val = str(rows[0].get("curation_status") or "").strip()
            thumb_val = str(rows[0].get("thumbnail_url") or "").strip()
            with _CACHE_LOCK:
                _ARTICLE_STATUS_BY_ID[article_id] = status_val
                _ARTICLE_THUMB_BY_ID[article_id] = thumb_val
            return status_val, thumb_val
    except Exception as e:
        logger.debug(f"[GUARD] Gagal memeriksa status artikel {article_id}: {e}")
    return "", ""


def load_existing_db_index(
    sb_client: Any,
) -> Tuple[Dict[str, str], Dict[str, str], Dict[str, str], int]:
    url_to_id: Dict[str, str] = {}
    hash_to_id: Dict[str, str] = {}
    st_to_id: Dict[str, str] = {}
    if sb_client is None:
        return url_to_id, hash_to_id, st_to_id, 0

    src_names = preload_media_sources(sb_client)

    try:
        offset = 0
        page_size = 1000
        duplicate_ids_to_clean: List[str] = []
        status_snapshot: Dict[str, str] = {}
        thumb_snapshot: Dict[str, str] = {}
        select_cols = "id,source_id,canonical_url,url_hash,title,curation_status,thumbnail_url"
        protected_count = 0

        while True:
            try:
                res = (
                    sb_client.table("articles")
                    .select(select_cols)
                    .order("id", desc=False)
                    .range(offset, offset + page_size - 1)
                    .execute()
                )
            except Exception as col_err:
                if select_cols != "id,source_id,canonical_url,url_hash,title":
                    logger.debug(f"[DB-INDEX] Fallback select minimal: {col_err}")
                    select_cols = "id,source_id,canonical_url,url_hash,title"
                    continue
                raise

            rows = getattr(res, "data", None) or []
            if not rows:
                break

            for r in rows:
                aid = r.get("id")
                if not aid:
                    continue
                aid_str = str(aid)
                raw_c_url = r.get("canonical_url") or ""
                c_url = canonicalize_url(raw_c_url)
                u_hash = (r.get("url_hash") or "").strip() or (
                    compute_url_hash(c_url) if c_url else ""
                )
                sid = r.get("source_id")
                src_name = src_names.get(int(sid), str(sid or "")) if sid is not None else ""
                st_key = source_title_key(src_name, r.get("title") or "")
                c_status = str(r.get("curation_status") or "").strip()
                c_thumb = str(r.get("thumbnail_url") or "").strip()

                status_snapshot[aid_str] = c_status
                thumb_snapshot[aid_str] = c_thumb
                cur_protected = is_protected_status(c_status)
                if cur_protected:
                    protected_count += 1

                if st_key and st_key in st_to_id and str(st_to_id[st_key]) != aid_str:
                    existing_st_id = str(st_to_id[st_key])
                    existing_protected = is_protected_status(status_snapshot.get(existing_st_id))

                    if cur_protected and not existing_protected:
                        # Artikel manual/terproteksi menang atas hasil scrape
                        st_to_id[st_key] = aid
                        if c_url:
                            url_to_id[c_url] = aid
                        if u_hash:
                            hash_to_id[u_hash] = aid
                        continue

                    if existing_protected or cur_protected:
                        # Jangan pernah hapus baris jika salah satu adalah artikel manual/terproteksi
                        if c_url:
                            url_to_id[c_url] = aid
                        if u_hash:
                            hash_to_id[u_hash] = aid
                        continue

                    duplicate_ids_to_clean.append(aid_str)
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

        with _CACHE_LOCK:
            _ARTICLE_STATUS_BY_ID.clear()
            _ARTICLE_STATUS_BY_ID.update(status_snapshot)
            _ARTICLE_THUMB_BY_ID.clear()
            _ARTICLE_THUMB_BY_ID.update(thumb_snapshot)

        if duplicate_ids_to_clean:
            cleaned = 0
            for dup_id in duplicate_ids_to_clean[:200]:
                if is_protected_status(status_snapshot.get(dup_id)):
                    continue
                try:
                    _delete_article_cascade(sb_client, dup_id)
                    cleaned += 1
                except Exception as del_err:
                    logger.debug(f"[DB-DEDUP] Gagal hapus duplikat {dup_id}: {del_err}")
            if cleaned:
                logger.info(f"[DB-DEDUP] Membersihkan {cleaned} duplikat scraped identik di DB.")

        logger.info(
            f"[DB-INDEX] Terindeks {len(url_to_id)} artikel unik eksisting "
            f"({protected_count} manual/terproteksi)."
        )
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

    with _CACHE_LOCK:
        mode = _REL_MEMBER_ID_MODE

    if mode == "bigint":
        candidates = [member_int]
    elif mode == "uuid":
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
                with _CACHE_LOCK:
                    if _REL_MEMBER_ID_MODE is None:
                        _REL_MEMBER_ID_MODE = "uuid" if idx_try == 0 else "bigint"
                return

            sb_client.table("article_members").insert(payload).execute()
            with _CACHE_LOCK:
                if _REL_MEMBER_ID_MODE is None:
                    _REL_MEMBER_ID_MODE = "uuid" if idx_try == 0 else "bigint"
            return
        except Exception as e:
            err_str = str(e).lower()
            if "bigint" in err_str or "22p02" in err_str:
                with _CACHE_LOCK:
                    _REL_MEMBER_ID_MODE = "bigint"
                continue
            if "uuid" in err_str:
                with _CACHE_LOCK:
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
    *,
    skip_protected: bool = True,
) -> Tuple[int, int]:
    if sb_client is None or not articles:
        return 0, 0

    master_fk = preload_master_fk_maps(sb_client)
    inserted_new = 0
    updated_existing = 0
    skipped_protected = 0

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

        existing_status = ""
        existing_thumb = ""
        if existing_id is not None:
            existing_status, existing_thumb = _get_existing_article_guard(
                sb_client, str(existing_id)
            )
            if skip_protected and is_protected_status(existing_status):
                skipped_protected += 1
                logger.debug(
                    f"[DB-SYNC] Lewati '{title[:45]}' karena status terproteksi ({existing_status})."
                )
                continue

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

        thumb_val = (art.get("thumbnail_url") or art.get("image") or "").strip()[:1000]
        author_val = (art.get("author") or "").strip()[:200]

        payload: Dict[str, Any] = {
            "source_id": source_id,
            "canonical_url": c_url,
            "url_hash": u_hash,
            "title": title[:500],
            "excerpt": excerpt,
            "content_clean": content_clean,
            "thumbnail_url": thumb_val,
            "author": author_val,
            "published_at": to_iso_datetime(art.get("published_at") or art.get("date")),
            "relevance_score": score_val,
            "curation_status": curation_val,
            "matched_keywords": raw_kw,
            "sentiment": sentiment_json,
        }
        sent_score_raw = art.get("sentiment_score")
        if sent_score_raw is None and isinstance(sentiment_json, dict):
            sent_score_raw = sentiment_json.get("score")
        if sent_score_raw is not None:
            try:
                payload["sentiment_score"] = float(sent_score_raw)
            except (ValueError, TypeError):
                pass

        try:
            article_id = existing_id
            if existing_id is not None:
                # Jangan timpa thumbnail Supabase Storage (news-thumbnails) dengan hotlink eksternal
                preserve_thumb = (not thumb_val) or (
                    is_storage_thumbnail(existing_thumb) and not is_storage_thumbnail(thumb_val)
                )
                upd_payload = {
                    k: v
                    for k, v in payload.items()
                    if k not in ("canonical_url", "url_hash")
                    and not (k == "thumbnail_url" and preserve_thumb)
                    and not (k == "author" and not author_val)
                }
                sb_client.table("articles").update(upd_payload).eq("id", existing_id).execute()
                with _CACHE_LOCK:
                    _ARTICLE_STATUS_BY_ID[str(existing_id)] = str(
                        upd_payload.get("curation_status", existing_status)
                    )
                    if not preserve_thumb and "thumbnail_url" in upd_payload:
                        _ARTICLE_THUMB_BY_ID[str(existing_id)] = thumb_val
                updated_existing += 1
            else:
                ins = sb_client.table("articles").insert(payload).execute()
                ins_rows = getattr(ins, "data", None) or []
                if ins_rows:
                    article_id = ins_rows[0].get("id")
                    url_to_id[c_url] = article_id
                    hash_to_id[u_hash] = article_id
                    st_to_id[st_key] = article_id
                    with _CACHE_LOCK:
                        _ARTICLE_STATUS_BY_ID[str(article_id)] = str(curation_val)
                        _ARTICLE_THUMB_BY_ID[str(article_id)] = thumb_val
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
                logger.debug(f"[DB-SYNC-DUP] Lewati konflik unik '{title[:45]}'.")
            else:
                logger.warning(f"[DB-SYNC-ERR] '{title[:45]}': {e}")

    if skipped_protected:
        logger.info(
            f"[DB-SYNC] Dilewati {skipped_protected} artikel manual/terproteksi agar tidak tertimpa scraper."
        )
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
        select_cols = (
            "id,source_id,canonical_url,title,excerpt,content_clean,"
            "thumbnail_url,author,published_at,relevance_score,curation_status,"
            "matched_keywords,sentiment"
        )
        fallback_cols = (
            "id,source_id,canonical_url,title,excerpt,content_clean,"
            "published_at,relevance_score,curation_status"
        )

        while True:
            try:
                res = (
                    sb_client.table("articles")
                    .select(select_cols)
                    .order("id", desc=False)
                    .range(offset, offset + page_size - 1)
                    .execute()
                )
            except Exception as col_err:
                if select_cols != fallback_cols:
                    logger.debug(f"[DB-READ] Fallback ke kolom minimal: {col_err}")
                    select_cols = fallback_cols
                    all_rows = []
                    offset = 0
                    continue
                raise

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
