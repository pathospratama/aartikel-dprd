"""Supabase wrapper — versi OPTIMIZED v2.3 (BATCH-AWARE).

Perbaikan v2.3 (di atas v2.2):
- FIX: `save_articles_batch()` sekarang schema-aware — payload disesuaikan
       dengan kolom `articles` v2.2 (`canonical_url`, `url_hash`,
       `content_clean`, `excerpt`, `thumbnail_url`, `published_at`,
       `source_id`) — bukan `link`/`summary`/`image`/`date`
- FIX: upsert `media_sources` pakai `_get_or_create_source()` (domain-based),
       bukan `on_conflict="name"` yang salah target
- FIX: `_upsert_relations()` resolve `category_slug` → `category_id` via
       master cache, konsisten dengan schema FK v2.2
- FIX: `_hash_link()` → pakai SHA256 (identik dgn `_url_hash()` di v2.2)
       dan jadi alias `_url_hash()` agar konsisten
- ADD: `_detect_clusters()` — deteksi klaster headline mirip dalam 48 jam,
       insert ke `news_clusters`, tidak butuh deduplicator.dependency
- ADD: `_resolve_member_id()` — helper sebelum insert article_members
- KEEP: seluruh API v2.2 backward-compatible
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import time
from collections import Counter
from datetime import datetime, timezone, timedelta
from functools import lru_cache, wraps

from dotenv import load_dotenv
from supabase import create_client, Client
from postgrest.exceptions import APIError
import httpx

load_dotenv()

# =====================================================
# LOGGER (FIX v2.3 — sebelumnya hanya `og`, sekarang `log` + `og`)
# =====================================================
logger = logging.getLogger(__name__)
log = logging.getLogger("supabase_client")   # ← dipakai di save_articles_batch
og = log                                       # ← backward-compat
WIB = timezone(timedelta(hours=7))

# Toggle clustering via env (default OFF untuk kecepatan)
CLUSTERING_ENABLED = os.getenv("CLUSTERING_ENABLED", "false").lower() in (
    "1", "true", "yes"
)

# Retry config
MAX_RETRIES = 3
RETRY_BACKOFF = 1.5


# =====================================================
# ENABLED CHECK
# =====================================================
def _check_enabled() -> bool:
    """Cek apakah Supabase credentials tersedia di .env.

    Support dua nama env:
    - SUPABASE_SERVICE_KEY (v2.2 lama)
    - SUPABASE_KEY         (dipakai GitHub Actions / run_pipeline.py)
    """
    return bool(
        os.getenv("SUPABASE_URL")
        and (
            os.getenv("SUPABASE_SERVICE_KEY")
            or os.getenv("SUPABASE_KEY")
        )
    )


_ENABLED = _check_enabled()


# =====================================================
# CLIENT (singleton)
# =====================================================
_client: Client | None = None


def get_client() -> Client:
    """Get Supabase client (singleton)."""
    global _client
    if _client is None:
        url = os.getenv("SUPABASE_URL")
        key = os.getenv("SUPABASE_SERVICE_KEY") or os.getenv("SUPABASE_KEY")
        if not url or not key:
            raise RuntimeError(
                "SUPABASE_URL & (SUPABASE_SERVICE_KEY atau SUPABASE_KEY) "
                "harus di-set di .env. Ambil dari Supabase Dashboard → Settings → API."
            )
        _client = create_client(url, key)
        logger.info("✅ Supabase client initialized")
    return _client


# =====================================================
# RETRY DECORATOR
# =====================================================
def with_retry(func):
    """Retry otomatis untuk network error / timeout."""
    @wraps(func)
    def wrapper(*args, **kwargs):
        last_exc = None
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                return func(*args, **kwargs)
            except (
                httpx.TimeoutException,
                httpx.NetworkError,
                httpx.RemoteProtocolError,
            ) as exc:
                last_exc = exc
                if attempt < MAX_RETRIES:
                    wait = RETRY_BACKOFF ** attempt
                    logger.warning(
                        f"[RETRY {attempt}/{MAX_RETRIES}] {func.__name__}: "
                        f"{type(exc).__name__} — tunggu {wait:.1f}s"
                    )
                    time.sleep(wait)
                else:
                    logger.error(f"[RETRY-EXHAUSTED] {func.__name__}: {exc}")
            except APIError:
                raise
        raise last_exc
    return wrapper


# =====================================================
# HELPERS — HASHING (FIX v2.3: seragam SHA256)
# =====================================================
def _url_hash(url: str) -> str:
    """SHA256 penuh — dipakai `articles.url_hash` (UNIQUE)."""
    return hashlib.sha256((url or "").strip().encode("utf-8")).hexdigest()


def _hash_link(link: str) -> str:
    """Alias `_url_hash` — backward-compat untuk kode yang pakai `link_hash`.

    Schema v2.2 memakai kolom `url_hash` (SHA256 full), bukan `link_hash`.
    """
    return _url_hash(link)


def _extract_excerpt(content: str, n: int = 280) -> str:
    return (content or "")[:n].strip()


# =====================================================
# SCHEMA INTROSPECTION (anti schema-drift)
# =====================================================
@lru_cache(maxsize=64)
def _table_columns(table: str) -> frozenset[str]:
    """Introspect kolom tabel — cache per proses.

    Strategi:
    1. SELECT * LIMIT 1 → kalau ada data, ambil keys
    2. Tabel kosong → panggil RPC `get_table_columns` (buat dulu di SQL)
    3. Fallback terakhir → kosong (caller wajib handle)
    """
    try:
        sb = get_client()
        r = sb.table(table).select("*").limit(1).execute()
        if r.data:
            return frozenset(r.data[0].keys())
        try:
            rpc = sb.rpc("get_table_columns", {"tbl": table}).execute()
            rows = rpc.data or []
            return frozenset(row["column_name"] for row in rows)
        except Exception:
            return frozenset()
    except Exception as exc:
        logger.warning(f"[SCHEMA] gagal introspect {table}: {exc}")
        return frozenset()


def _has_column(table: str, column: str) -> bool:
    """True jika kolom ada di tabel (best-effort, cached)."""
    cols = _table_columns(table)
    return column in cols if cols else False


def invalidate_schema_cache():
    """Panggil setelah migrasi untuk refresh introspection."""
    _table_columns.cache_clear()


# =====================================================
# MASTER DATA SEEDING
# =====================================================
def seed_master_data():
    """Isi tabel master dari config entities & categorizer."""
    from entities import DAPILS, COMMISSIONS, FACTIONS
    from categorizer import CATEGORIES

    sb = get_client()
    logger.info("🌱 Seeding master data...")

    # Categories
    for slug, cfg in CATEGORIES.items():
        try:
            sb.table("dprd_categories").upsert({
                "slug": slug,
                "name": cfg["name"],
                "description": cfg["description"],
                "display_order": cfg["display_order"],
            }, on_conflict="slug").execute()
        except Exception as exc:
            logger.warning(f"[SEED-CAT] {slug}: {exc}")

    # Commissions
    for code, cfg in COMMISSIONS.items():
        try:
            sb.table("dprd_commissions").upsert({
                "code": code,
                "name": cfg["name"],
                "body_type": cfg["body_type"],
                "sector_focus": ",".join(cfg.get("sector_keywords", [])),
            }, on_conflict="code").execute()
        except Exception as exc:
            logger.warning(f"[SEED-COM] {code}: {exc}")

    # Factions
    for short, cfg in FACTIONS.items():
        try:
            sb.table("dprd_factions").upsert({
                "short_name": short,
                "full_name": cfg["full_name"],
                "period_year": cfg["period_year"],
                "accent_color": cfg.get("accent_color"),
            }, on_conflict="short_name").execute()
        except Exception as exc:
            logger.warning(f"[SEED-FAC] {short}: {exc}")

    # Dapils
    for num, info in DAPILS.items():
        try:
            sb.table("dprd_dapils").upsert({
                "dapil_number": num,
                "name": info["name"],
                "districts": info["districts"],
                "seat_quota": info.get("seat_quota"),
            }, on_conflict="dapil_number").execute()
        except Exception as exc:
            logger.warning(f"[SEED-DAP] {num}: {exc}")

    _invalidate_master_cache()
    logger.info("✅ Master data seeded")


# =====================================================
# CACHE — MASTER IDs
# =====================================================
_MASTER_CACHE: dict = {}


def _load_master_cache(force: bool = False) -> dict:
    """Load master IDs dari DB → dict lookup. Cache di memori."""
    global _MASTER_CACHE
    if _MASTER_CACHE and not force:
        return _MASTER_CACHE

    sb = get_client()
    logger.info("📦 Loading master cache...")

    _MASTER_CACHE = {
        "categories": {
            r["slug"]: r["id"]
            for r in sb.table("dprd_categories").select("id,slug").execute().data
        },
        "commissions": {
            r["code"]: r["id"]
            for r in sb.table("dprd_commissions").select("id,code").execute().data
        },
        "factions": {
            r["short_name"]: r["id"]
            for r in sb.table("dprd_factions")
            .select("id,short_name").execute().data
        },
        "dapils": {
            r["dapil_number"]: r["id"]
            for r in sb.table("dprd_dapils").select("id,dapil_number").execute().data
        },
    }

    logger.info(
        f"✅ Master cache: "
        f"{len(_MASTER_CACHE['categories'])} categories, "
        f"{len(_MASTER_CACHE['commissions'])} commissions, "
        f"{len(_MASTER_CACHE['factions'])} factions, "
        f"{len(_MASTER_CACHE['dapils'])} dapils"
    )
    return _MASTER_CACHE


def _invalidate_master_cache():
    global _MASTER_CACHE
    _MASTER_CACHE = {}


# =====================================================
# CACHE — SOURCE IDs
# =====================================================
_SOURCE_CACHE: dict[str, int] = {}


@with_retry
def _get_or_create_source(
    source_name: str, source_domain: str, tier: int
) -> int:
    """Get source_id dengan cache. Key = domain (unique di schema v2.2)."""
    if source_domain in _SOURCE_CACHE:
        return _SOURCE_CACHE[source_domain]

    sb = get_client()

    try:
        res = (
            sb.table("media_sources")
            .select("id")
            .eq("domain", source_domain)
            .limit(1)
            .execute()
        )
        if res.data:
            source_id = res.data[0]["id"]
            _SOURCE_CACHE[source_domain] = source_id
            return source_id
    except Exception as exc:
        logger.warning(f"[SOURCE-SELECT] {source_domain}: {exc}")

    try:
        res = sb.table("media_sources").insert({
            "name": source_name,
            "domain": source_domain,
            "tier": tier,
        }).execute()
        source_id = res.data[0]["id"]
        _SOURCE_CACHE[source_domain] = source_id
        logger.info(
            f"[SOURCE-NEW] {source_name} ({source_domain}) → id={source_id}"
        )
        return source_id
    except Exception as exc:
        if "duplicate" in str(exc).lower() or "unique" in str(exc).lower():
            res = (
                sb.table("media_sources")
                .select("id")
                .eq("domain", source_domain)
                .limit(1)
                .execute()
            )
            if res.data:
                source_id = res.data[0]["id"]
                _SOURCE_CACHE[source_domain] = source_id
                return source_id
        raise


# =====================================================
# STORY CLUSTERING (opsional)
# =====================================================
def _find_similar_article(title: str, content: str) -> dict | None:
    """Cari artikel mirip dalam 48 jam terakhir (simple heuristic)."""
    if not CLUSTERING_ENABLED:
        return None

    try:
        from deduplicator import text_similarity, SIMILARITY_THRESHOLD
    except ImportError:
        logger.warning("deduplicator tidak tersedia — skip clustering")
        return None

    sb = get_client()
    cutoff = (datetime.now(WIB) - timedelta(hours=48)).isoformat()

    try:
        res = (
            sb.table("articles")
            .select("id,title,content_clean,cluster_id")
            .gte("published_at", cutoff)
            .in_("curation_status",
                 ["AUTO_PUBLISHED", "MANUAL_PUBLISHED"])
            .order("published_at", desc=True)
            .limit(50)
            .execute()
        )
    except Exception as exc:
        logger.warning(f"[CLUSTER-QUERY] {exc}")
        return None

    for row in res.data or []:
        sim = text_similarity(
            title + " " + content,
            row["title"] + " " + (row.get("content_clean") or ""),
        )
        if sim >= SIMILARITY_THRESHOLD:
            return {
                "existing_article_id": row["id"],
                "existing_cluster_id": row.get("cluster_id"),
                "similarity": round(sim, 3),
            }
    return None


def _create_or_update_cluster(article: dict, similar: dict) -> str | None:
    """Buat atau update klaster berita kembar."""
    sb = get_client()
    cluster_id = similar["existing_cluster_id"]
    new_pub = article.get("published_at") or datetime.now(WIB).isoformat()

    try:
        if cluster_id is None:
            existing_article = (
                sb.table("articles")
                .select("title,published_at")
                .eq("id", similar["existing_article_id"])
                .limit(1)
                .execute().data[0]
            )
            cluster_res = sb.table("news_clusters").insert({
                "cluster_headline": existing_article["title"],
                "primary_article_id": similar["existing_article_id"],
                "article_count": 2,
                "first_published_at": min(
                    existing_article["published_at"], new_pub
                ),
                "last_published_at": max(
                    existing_article["published_at"], new_pub
                ),
            }).execute()
            cluster_id = cluster_res.data[0]["id"]

            sb.table("articles").update({
                "cluster_id": cluster_id,
                "is_cluster_primary": True,
            }).eq("id", similar["existing_article_id"]).execute()
        else:
            cur = (
                sb.table("news_clusters")
                .select("article_count")
                .eq("id", cluster_id)
                .limit(1)
                .execute().data[0]
            )
            sb.table("news_clusters").update({
                "article_count": cur["article_count"] + 1,
                "last_published_at": new_pub,
            }).eq("id", cluster_id).execute()
        return cluster_id
    except Exception as exc:
        logger.warning(f"[CLUSTER-UPDATE] {exc}")
        return cluster_id


# =====================================================
# SAVE ARTICLE — CORE FUNCTION (single)
# =====================================================
def save_article(
    article: dict,
    classification: list,
    relevance: dict,
    mappings: dict,
) -> dict:
    """Simpan 1 artikel + relasi junction (schema-aware)."""
    if relevance.get("hard_drop"):
        logger.info(f"[DROP] {article.get('title', '')[:60]}")
        return {"saved": False, "reason": "hard_drop", "article_id": None}

    sb = get_client()

    # 1. Cek duplikat URL (canonical_url / url_hash)
    canonical_url = article.get("canonical_url") or article.get("link") or ""
    url_hash = article.get("url_hash") or _url_hash(canonical_url)
    try:
        existing = (
            sb.table("articles")
            .select("id")
            .eq("url_hash", url_hash)
            .limit(1)
            .execute()
        )
        if existing.data:
            logger.debug(f"[DUP-URL] {canonical_url[:80]}")
            return {
                "saved": False,
                "reason": "duplicate_url",
                "article_id": None,
            }
    except Exception as exc:
        logger.warning(f"[DUP-CHECK] {exc}")

    # 2. Story clustering
    cluster_id = None
    is_primary = True

    if CLUSTERING_ENABLED:
        similar = _find_similar_article(
            article["title"], article["content_clean"]
        )
        if similar:
            cluster_id = _create_or_update_cluster(article, similar)
            is_primary = False

    # 3. Get source_id
    source_domain = (
        article.get("source_domain")
        or (
            article.get("source_name", "").lower().replace(" ", "")
            + ".internal"
        )
    )
    try:
        source_id = _get_or_create_source(
            article["source_name"], source_domain, article.get("tier", 2)
        )
    except Exception as exc:
        logger.error(f"[SOURCE-ERR] {article['source_name']}: {exc}")
        return {"saved": False, "reason": "source_error", "article_id": None}

    # 4. Insert artikel
    published = article.get("published_at") or datetime.now(WIB).isoformat()
    insert_data = {
        "source_id": source_id,
        "cluster_id": cluster_id,
        "is_cluster_primary": is_primary,
        "canonical_url": canonical_url,
        "url_hash": url_hash,
        "title": article["title"],
        "excerpt": _extract_excerpt(article.get("content_clean") or ""),
        "content_clean": article.get("content_clean") or "",
        "thumbnail_url": article.get("thumbnail_url") or "",
        "author": article.get("author") or "",
        "published_at": published,
        "relevance_score": relevance["score"],
        "curation_status": relevance["status"],
        "matched_keywords": relevance.get("matched_keywords", []),
    }

    try:
        result = sb.table("articles").insert(insert_data).execute()
    except APIError as exc:
        if "duplicate" in str(exc).lower() or "unique" in str(exc).lower():
            return {
                "saved": False,
                "reason": "duplicate_url",
                "article_id": None,
            }
        logger.error(f"[INSERT-ERR] {article['title'][:60]}: {exc}")
        return {"saved": False, "reason": "insert_error", "article_id": None}
    except Exception as exc:
        logger.error(f"[INSERT-ERR] {article['title'][:60]}: {exc}")
        return {"saved": False, "reason": "insert_error", "article_id": None}

    if not result.data:
        return {"saved": False, "reason": "insert_empty", "article_id": None}

    article_id = result.data[0]["id"]

    # 5. Batch insert junction tables
    cache = _load_master_cache()

    # Categories
    cat_rows = []
    for cat in classification:
        cat_id = cache["categories"].get(cat.get("slug"))
        if cat_id:
            cat_rows.append({
                "article_id": article_id,
                "category_id": cat_id,
                "is_primary": cat.get("is_primary", False),
                "category_score": cat.get("score", 0),
            })
    if cat_rows:
        try:
            sb.table("article_categories").insert(cat_rows).execute()
        except Exception as exc:
            logger.warning(f"[CAT-FK] {article_id[:8]}: {exc}")

    # Commissions
    com_rows = []
    for c in mappings.get("commissions", []):
        cid = cache["commissions"].get(c.get("code"))
        if cid:
            com_rows.append({
                "article_id": article_id,
                "commission_id": cid,
                "mention_count": c.get("mention_count", 0),
            })
    if com_rows:
        try:
            sb.table("article_commissions").insert(com_rows).execute()
        except Exception as exc:
            logger.warning(f"[COM-FK] {article_id[:8]}: {exc}")

    # Factions
    fac_rows = []
    for f in mappings.get("factions", []):
        fid = cache["factions"].get(f.get("code"))
        if fid:
            fac_rows.append({
                "article_id": article_id,
                "faction_id": fid,
                "mention_count": f.get("mention_count", 0),
            })
    if fac_rows:
        try:
            sb.table("article_factions").insert(fac_rows).execute()
        except Exception as exc:
            logger.warning(f"[FAC-FK] {article_id[:8]}: {exc}")

    # Dapils
    dap_rows = []
    for d in mappings.get("dapils", []):
        did = cache["dapils"].get(d.get("dapil_number"))
        if did:
            dap_rows.append({
                "article_id": article_id,
                "dapil_id": did,
            })
    if dap_rows:
        try:
            sb.table("article_dapils").insert(dap_rows).execute()
        except Exception as exc:
            logger.warning(f"[DAP-FK] {article_id[:8]}: {exc}")

    # Members (schema-aware)
    members = mappings.get("members") or []
    if members:
        saved_members = save_article_members(article_id, members)
        if saved_members:
            logger.debug(
                f"[MEM-FK] {article_id[:8]}: {saved_members} relasi member"
            )

    logger.info(
        f"[SAVED] {article_id[:8]} | {relevance['score']:.1f} | "
        f"{article['title'][:50]}"
    )
    return {"saved": True, "article_id": article_id, "cluster_id": cluster_id}


# =====================================================
# BATCH SAVE — FIX v2.3: schema-aware, idempotent
# =====================================================
def save_articles_batch(articles: list[dict], source_cfg: dict) -> dict:
    """Batch upsert artikel + relasi — schema v2.2 aware, idempotent.

    Pemetaan field (input scraper → kolom DB v2.2):
      link            → canonical_url
      (computed)      → url_hash   (SHA256 dari canonical_url)
      summary         → excerpt
      content         → content_clean
      image           → thumbnail_url
      date            → published_at
      source_name     → source_id (via _get_or_create_source)
      source_domain   → (dipakai untuk lookup source)
      (filter redudansi) → tidak menyimpan kolom yg tidak ada
    """
    if not articles:
        return {
            "total": 0, "saved": 0, "skipped": 0, "errors": 0,
            "saved_ids": [], "reasons": {},
        }

    sb = get_client()
    stats: dict = {
        "total": len(articles),
        "saved": 0,
        "skipped": 0,
        "errors": 0,
        "saved_ids": [],
        "reasons": {},
    }

    # 1. Siapkan payload artikel (schema-aware)
    payloads: list[dict] = []
    source_name = source_cfg.get("name") or "unknown"
    source_domain = (
        _derive_source_domain(source_cfg)
        or (source_name.lower().replace(" ", "") + ".internal")
    )
    source_tier = 1 if source_cfg.get("is_official") else 2

    try:
        source_id = _get_or_create_source(
            source_name, source_domain, source_tier
        )
    except Exception as exc:
        log.error("upsert media_sources gagal: %s", exc)
        stats["errors"] = len(articles)
        return stats

    for a in articles:
        link = (a.get("link") or a.get("canonical_url") or "").strip()
        title = (a.get("title") or "").strip()
        if not link or not title:
            stats["skipped"] += 1
            key = "missing_link_or_title"
            stats["reasons"][key] = stats["reasons"].get(key, 0) + 1
            continue

        content_clean = (
            a.get("content") or a.get("content_clean")
            or a.get("summary") or ""
        ).strip()
        excerpt = (a.get("summary") or _extract_excerpt(content_clean)).strip()
        published_at = a.get("date") or a.get("published_at")
        # Normalisasi "YYYY-MM-DD" → ISO timestamp
        if published_at and len(published_at) == 10:
            published_at = f"{published_at}T00:00:00+07:00"
        if not published_at:
            published_at = datetime.now(WIB).isoformat()

        payloads.append({
            "source_id": source_id,
            "canonical_url": link,
            "url_hash": _url_hash(link),
            "title": title[:500],
            "excerpt": excerpt[:500],
            "content_clean": content_clean,
            "thumbnail_url": a.get("image") or "",
            "author": a.get("author") or "",
            "published_at": published_at,
            "relevance_score": float(a.get("relevance_score") or 0),
            "curation_status": a.get("curation_status") or "PENDING_REVIEW",
            "matched_keywords": a.get("matched_keywords") or [],
        })

    if not payloads:
        return stats

    # 2. Upsert artikel — on_conflict="url_hash" → idempotent
    #    Pakai batch kecil untuk menghindari payload size limit
    saved_rows: list[dict] = []
    BATCH = 50
    for i in range(0, len(payloads), BATCH):
        chunk = payloads[i:i + BATCH]
        try:
            resp = sb.table("articles").upsert(
                chunk, on_conflict="url_hash"
            ).execute()
            chunk_saved = resp.data or []
            saved_rows.extend(chunk_saved)
            stats["saved"] += len(chunk_saved)
            stats["saved_ids"].extend(
                r["id"] for r in chunk_saved if r.get("id")
            )
        except Exception as exc:
            log.error("upsert articles chunk %d gagal: %s", i // BATCH, exc)
            stats["errors"] += len(chunk)
            key = "upsert_chunk_failed"
            stats["reasons"][key] = stats["reasons"].get(key, 0) + 1

    if not saved_rows:
        return stats

    # 3. Upsert relasi (categories/commissions/factions/dapils/members)
    try:
        _upsert_relations(sb, saved_rows, articles)
    except Exception as exc:
        log.warning("_upsert_relations gagal (non-fatal): %s", exc)

    # 4. Cluster detection (opsional)
    if CLUSTERING_ENABLED:
        try:
            _detect_clusters(sb, saved_rows, articles)
        except Exception as exc:
            log.warning("cluster detection gagal (non-fatal): %s", exc)

    return stats


def _derive_source_domain(source_cfg: dict) -> str | None:
    """Ambil domain dari config sumber. Fallback ke urlparse."""
    if source_cfg.get("domain"):
        return source_cfg["domain"]
    url = source_cfg.get("url") or ""
    try:
        from urllib.parse import urlparse
        host = (urlparse(url).hostname or "").lower()
        return host.removeprefix("www.") or None
    except Exception:
        return None


# =====================================================
# FIX v2.3 — _upsert_relations schema-aware
# =====================================================
def _upsert_relations(
    sb,
    saved_articles: list[dict],
    enriched_articles: list[dict],
):
    """Upsert relasi artikel ↔ categories/commissions/factions/dapils/members.

    Schema-aware: resolve slug/code → *_id via `_load_master_cache()`,
    konsisten dengan FK constraint schema v2.2.
    """
    if not saved_articles or not enriched_articles:
        return

    # Map url_hash → article_id (v2.2 pakai url_hash, bukan link_hash)
    hash_to_id: dict[str, str] = {}
    for row in saved_articles:
        h = row.get("url_hash")
        aid = row.get("id")
        if h and aid:
            hash_to_id[h] = str(aid)

    if not hash_to_id:
        return

    cache = _load_master_cache()

    # Kumpulkan payload relasi
    rel_categories: list[dict] = []
    rel_commissions: list[dict] = []
    rel_factions: list[dict] = []
    rel_dapils: list[dict] = []
    rel_members_input: list[tuple[str, dict]] = []  # (article_id, member_dict)

    for art in enriched_articles:
        link = (art.get("link") or art.get("canonical_url") or "").strip()
        if not link:
            continue
        art_id = hash_to_id.get(_url_hash(link))
        if not art_id:
            continue

        # Categories: slug → category_id
        for cat in (art.get("categories") or []):
            if not isinstance(cat, dict):
                continue
            cat_id = cache["categories"].get(cat.get("slug") or "")
            if not cat_id:
                continue
            rel_categories.append({
                "article_id": art_id,
                "category_id": cat_id,
                "is_primary": bool(cat.get("is_primary") or False),
                "category_score": float(cat.get("score") or 0),
            })

        # Commissions: code → commission_id
        for com in (art.get("commissions") or []):
            if not isinstance(com, dict) or not com.get("code"):
                continue
            cid = cache["commissions"].get(com["code"])
            if not cid:
                continue
            rel_commissions.append({
                "article_id": art_id,
                "commission_id": cid,
                "mention_count": int(com.get("mention_count") or 0),
            })

        # Factions: code → faction_id
        for fac in (art.get("factions") or []):
            if not isinstance(fac, dict) or not fac.get("code"):
                continue
            fid = cache["factions"].get(fac["code"])
            if not fid:
                continue
            rel_factions.append({
                "article_id": art_id,
                "faction_id": fid,
                "mention_count": int(fac.get("mention_count") or 0),
            })

        # Dapils: dapil_number → dapil_id
        for dap in (art.get("dapils") or []):
            if not isinstance(dap, dict) or not dap.get("dapil_number"):
                continue
            try:
                num = int(dap["dapil_number"])
            except (ValueError, TypeError):
                continue
            did = cache["dapils"].get(num)
            if not did:
                continue
            rel_dapils.append({
                "article_id": art_id,
                "dapil_id": did,
            })

        # Members: simpan via save_article_members (schema-aware)
        for mem in (art.get("members") or []):
            if isinstance(mem, dict):
                rel_members_input.append((art_id, mem))

    # Helper: upsert batch
    def _bulk_upsert(table: str, payloads: list[dict], on_conflict: str):
        if not payloads:
            return
        try:
            seen = set()
            unique = []
            for p in payloads:
                key = tuple(sorted((k, str(v)) for k, v in p.items()))
                if key not in seen:
                    seen.add(key)
                    unique.append(p)
            sb.table(table).upsert(unique, on_conflict=on_conflict).execute()
            log.info("upsert %s: %d rows", table, len(unique))
        except Exception as exc:
            log.warning("upsert %s gagal (non-fatal): %s", table, exc)

    _bulk_upsert("article_categories", rel_categories,
                 on_conflict="article_id,category_id")
    _bulk_upsert("article_commissions", rel_commissions,
                 on_conflict="article_id,commission_id")
    _bulk_upsert("article_factions", rel_factions,
                 on_conflict="article_id,faction_id")
    _bulk_upsert("article_dapils", rel_dapils,
                 on_conflict="article_id,dapil_id")

    # Members: group per article → save_article_members
    by_article: dict[str, list[dict]] = {}
    for art_id, mem in rel_members_input:
        by_article.setdefault(art_id, []).append(mem)
    for art_id, mems in by_article.items():
        try:
            save_article_members(art_id, mems)
        except Exception as exc:
            log.warning("save_article_members gagal (%s): %s", art_id[:8], exc)


# =====================================================
# FIX v2.3 — _detect_clusters: pakai judul + threshold Jaccard
# =====================================================
def _detect_clusters(
    sb,
    saved_articles: list[dict],
    enriched_articles: list[dict],
    window_hours: int = 48,
    threshold: float = 0.5,
):
    """Deteksi klaster berita multi-media (headline mirip dalam window jam).

    Sederhana & tanpa dependency eksternal:
      - Normalisasi judul → set token (buang stopwords ID/EN)
      - Jaccard similarity ≥ threshold → klaster
      - Cluster dengan ≥2 artikel → insert ke `news_clusters`

    Aman kalau tabel `news_clusters` belum ada → log warning & return.
    """
    if not saved_articles:
        return

    cutoff = (datetime.now(WIB) - timedelta(hours=window_hours)).isoformat()

    try:
        resp = (
            sb.table("articles")
            .select("id,title,source_id,published_at,cluster_id")
            .gte("published_at", cutoff)
            .order("published_at", desc=True)
            .limit(300)
            .execute()
        )
        recent = resp.data or []
    except Exception as exc:
        log.warning("_detect_clusters: gagal fetch recent articles: %s", exc)
        return

    if not recent:
        return

    STOPWORDS = {
        "dan", "yang", "di", "ke", "dari", "untuk", "dengan", "pada",
        "adalah", "itu", "ini", "akan", "telah", "sudah", "juga", "dalam",
        "oleh", "sebagai", "atau", "karena", "bisa", "tidak", "bukan",
        "bagi", "para", "saat", "usai", "kata", "ujar", "kepada",
        "the", "a", "an", "of", "to", "in", "on", "for", "and", "or",
        "is", "are", "was", "were", "be", "been", "at", "by",
    }

    def tokenize(title: str) -> set[str]:
        words = re.findall(r"\w+", (title or "").lower())
        return {w for w in words if len(w) > 3 and w not in STOPWORDS}

    def jaccard(a: set, b: set) -> float:
        if not a or not b:
            return 0.0
        inter = len(a & b)
        union = len(a | b)
        return inter / union if union else 0.0

    used_ids: set[str] = set()
    clusters_created = 0

    for i, art_i in enumerate(recent):
        if art_i["id"] in used_ids:
            continue
        if art_i.get("cluster_id"):
            used_ids.add(art_i["id"])
            continue
        tokens_i = tokenize(art_i.get("title", ""))
        if len(tokens_i) < 3:
            continue

        members = [art_i]
        for art_j in recent[i + 1:]:
            if art_j["id"] in used_ids or art_j.get("cluster_id"):
                continue
            tokens_j = tokenize(art_j.get("title", ""))
            if jaccard(tokens_i, tokens_j) >= threshold:
                members.append(art_j)

        if len(members) < 2:
            continue

        # Unique source_id
        unique_sources = {m.get("source_id") for m in members if m.get("source_id")}
        if len(unique_sources) < 2:
            # Hanya 1 media → bukan multi-media, tapi tetap klaster headline
            pass

        pubs = [m.get("published_at") for m in members if m.get("published_at")]
        first_pub = min(pubs) if pubs else None
        last_pub = max(pubs) if pubs else None

        try:
            cl_res = sb.table("news_clusters").insert({
                "cluster_headline": art_i.get("title", "")[:200],
                "primary_article_id": art_i["id"],
                "article_count": len(members),
                "first_published_at": first_pub,
                "last_published_at": last_pub,
            }).execute()
            cluster_id = cl_res.data[0]["id"] if cl_res.data else None
            if not cluster_id:
                continue

            # Update semua anggota
            member_ids = [m["id"] for m in members]
            sb.table("articles").update({
                "cluster_id": cluster_id,
                "is_cluster_primary": False,
            }).in_("id", member_ids).execute()

            # Set primary
            sb.table("articles").update({
                "is_cluster_primary": True,
            }).eq("id", art_i["id"]).execute()

            for m in members:
                used_ids.add(m["id"])
            clusters_created += 1
        except Exception as exc:
            log.warning("_detect_clusters: insert klaster gagal: %s", exc)
            break  # tabel mungkin belum ada

    if clusters_created:
        log.info("_detect_clusters: %d klaster baru", clusters_created)


# =====================================================
# QUERY — STATS & LIST
# =====================================================
def query_stats() -> dict:
    """Statistik cepat dari DB."""
    sb = get_client()
    counts = {}

    for status in (
        "AUTO_PUBLISHED", "PENDING_REVIEW",
        "MANUAL_PUBLISHED", "DISCARDED",
    ):
        try:
            r = (
                sb.table("articles")
                .select("id", count="exact")
                .eq("curation_status", status)
                .execute()
            )
            counts[status] = r.count or 0
        except Exception as exc:
            logger.warning(f"[STATS] {status}: {exc}")
            counts[status] = 0

    return {"by_status": counts}


def query_articles(
    category=None,
    commission=None,
    faction=None,
    dapil=None,
    status="AUTO_PUBLISHED,MANUAL_PUBLISHED",
    limit=50,
    offset=0,
):
    """Query artikel dengan multi-filter. FK column = *_id (schema v2.2)."""
    sb = get_client()
    statuses = [s.strip() for s in status.split(",")]

    query = (
        sb.table("articles")
        .select("*, source:media_sources(name,domain,tier)")
        .in_("curation_status", statuses)
        .order("published_at", desc=True)
        .range(offset, offset + limit - 1)
    )

    def _filter_ids(table: str, col: str, val) -> list[str] | None:
        sub = sb.table(table).select("article_id").eq(col, val).execute()
        return [r["article_id"] for r in (sub.data or [])]

    for table, col, val in (
        ("article_categories", "category_id", category),
        ("article_commissions", "commission_id", commission),
        ("article_factions", "faction_id", faction),
        ("article_dapils", "dapil_id", dapil),
    ):
        if not val:
            continue
        ids = _filter_ids(table, col, val)
        if not ids:
            return []
        query = query.in_("id", ids)

    return query.execute().data or []


def query_clusters(limit: int = 10) -> list:
    """Klaster berita multi-media."""
    sb = get_client()
    try:
        res = (
            sb.table("news_clusters")
            .select("*")
            .order("last_published_at", desc=True)
            .limit(limit)
            .execute()
        )
        return res.data or []
    except Exception as exc:
        logger.warning(f"[CLUSTERS] {exc}")
        return []


def query_article_by_url(url: str) -> dict | None:
    """Cari artikel berdasarkan URL (kolom canonical_url)."""
    if not _ENABLED or not url:
        return None
    try:
        sb = get_client()
        res = (
            sb.table("articles")
            .select("id, canonical_url, title")
            .eq("canonical_url", url)
            .limit(1)
            .execute()
        )
        return res.data[0] if res.data else None
    except Exception as exc:
        logger.error(f"query_article_by_url gagal: {exc}")
        return None


# =====================================================
# FITUR: MEMBERS
# =====================================================
def seed_members() -> dict:
    """Seed/upsert data anggota DPRD & ASN ke Supabase."""
    from members_master import MEMBERS_MASTER

    if not _ENABLED:
        logger.warning("Supabase tidak tersedia — skip seed_members")
        return {"enabled": False, "total": 0, "upserted": 0, "errors": 0}

    sb = get_client()
    upserted = 0
    errors = 0

    for member in MEMBERS_MASTER:
        try:
            payload = {
                "full_name": member["full_name"],
                "gelar": member.get("gelar") or "",
                "jabatan": member.get("jabatan") or "",
                "komisi": member.get("komisi"),
                "fraksi": member.get("fraksi") or "",
                "partai": member.get("partai"),
                "aliases": member.get("aliases", []),
                "is_pimpinan": member.get("is_pimpinan", False),
                "is_active": member.get("is_active", True),
            }
            sb.table("members").upsert(
                payload, on_conflict="full_name"
            ).execute()
            upserted += 1
        except Exception as exc:
            logger.error(f"Seed member gagal {member['full_name']}: {exc}")
            errors += 1

    logger.info(
        f"Seed members: {upserted}/{len(MEMBERS_MASTER)} upserted, "
        f"{errors} errors"
    )
    return {
        "enabled": True,
        "total": len(MEMBERS_MASTER),
        "upserted": upserted,
        "errors": errors,
    }


def get_all_members() -> list[dict]:
    """Ambil semua anggota dari Supabase (fallback ke MEMBERS_MASTER)."""
    if not _ENABLED:
        from members_master import MEMBERS_MASTER
        return MEMBERS_MASTER
    try:
        sb = get_client()
        res = (
            sb.table("members")
            .select("*")
            .eq("is_active", True)
            .order("full_name")
            .execute()
        )
        return res.data or []
    except Exception as exc:
        logger.error(f"get_all_members gagal: {exc}")
        from members_master import MEMBERS_MASTER
        return MEMBERS_MASTER


def get_member_by_name(name: str) -> dict | None:
    """Cari anggota berdasarkan nama parsial (Supabase dulu, fallback lokal)."""
    if not name:
        return None
    try:
        if _ENABLED:
            sb = get_client()
            res = (
                sb.table("members")
                .select("*")
                .ilike("full_name", f"%{name}%")
                .eq("is_active", True)
                .limit(1)
                .execute()
            )
            if res.data:
                return res.data[0]
    except Exception as exc:
        logger.error(f"get_member_by_name gagal: {exc}")

    try:
        from members_master import find_member_by_name
        return find_member_by_name(name)
    except ImportError:
        return None


def _find_member_ids(member_name: str) -> list[str]:
    """Cari member ID berdasarkan nama atau alias (case-insensitive).

    Urutan fallback:
    1. Exact ilike full_name
    2. Alias contains (Postgres array contains)
    3. Fuzzy substring match di Python
    """
    sb = get_client()
    name_clean = member_name.strip()
    name_lower = name_clean.lower()

    try:
        r = (
            sb.table("members")
            .select("id")
            .ilike("full_name", name_clean)
            .execute()
        )
        ids = [row["id"] for row in (r.data or [])]
        if ids:
            return ids
    except Exception:
        pass

    try:
        r = (
            sb.table("members")
            .select("id,aliases")
            .filter("aliases", "cs", f'{{"{name_clean}"}}')
            .execute()
        )
        ids = [row["id"] for row in (r.data or [])]
        if ids:
            return ids
    except Exception:
        pass

    try:
        r = sb.table("members").select("id,full_name,aliases").execute()
        for row in (r.data or []):
            if name_lower in (row.get("full_name") or "").lower():
                return [row["id"]]
            aliases = row.get("aliases") or []
            if isinstance(aliases, list):
                if any(name_lower in str(a).lower() for a in aliases if a):
                    return [row["id"]]
    except Exception:
        pass

    return []


def save_article_members(
    article_id: str, members_found: list[dict]
) -> int:
    """Simpan relasi artikel → anggota (schema-aware)."""
    if not _ENABLED or not article_id or not members_found:
        return 0

    sb = get_client()
    am_cols = _table_columns("article_members")
    optional_cols = (
        "matched_alias",
        "match_confidence",
        "match_method",
        "context_snippet",
    )
    usable_cols = [c for c in optional_cols if c in am_cols]

    saved = 0
    for m in members_found:
        try:
            member_id = m.get("member_id")
            if not member_id:
                full_name = m.get("full_name")
                if not full_name:
                    continue
                res = (
                    sb.table("members")
                    .select("id")
                    .eq("full_name", full_name)
                    .limit(1)
                    .execute()
                )
                if not res.data:
                    logger.debug(
                        f"[MEM-SKIP] member belum ada di DB: {full_name}"
                    )
                    continue
                member_id = res.data[0]["id"]

            row = {
                "article_id": article_id,
                "member_id": member_id,
            }
            for col in usable_cols:
                if col in m:
                    row[col] = m[col]

            sb.table("article_members").upsert(
                row, on_conflict="article_id,member_id"
            ).execute()
            saved += 1
        except Exception as exc:
            logger.debug(
                f"[MEM-FK-SKIP] {m.get('full_name', '?')}: {exc}"
            )
            continue

    return saved


def query_articles_by_member(
    member_name: str,
    limit: int = 1000,
    include_relations: bool = True,
    include_discarded: bool = False,
) -> list[dict]:
    """Query artikel terkait member — schema-aware."""
    sb = get_client()

    member_ids = _find_member_ids(member_name)
    if not member_ids:
        logger.warning(f"Member tidak ditemukan: {member_name}")
        return []

    am_cols = _table_columns("article_members")
    select_parts = ["article_id", "member_id"]
    for col in (
        "matched_alias", "match_confidence",
        "match_method", "context_snippet",
    ):
        if col in am_cols:
            select_parts.append(col)
    select_str = ", ".join(select_parts)

    try:
        res = (
            sb.table("article_members")
            .select(select_str)
            .in_("member_id", member_ids)
            .limit(limit)
            .execute()
        )
        rows = res.data or []
    except Exception as exc:
        logger.error(f"Query article_members gagal: {exc}")
        try:
            res = (
                sb.table("article_members")
                .select("article_id,member_id")
                .in_("member_id", member_ids)
                .limit(limit)
                .execute()
            )
            rows = res.data or []
        except Exception as exc2:
            logger.error(f"Fallback query gagal: {exc2}")
            return []

    if not rows:
        return []

    article_ids = list({r["article_id"] for r in rows})
    if not article_ids:
        return []

    try:
        articles_res = (
            sb.table("articles")
            .select("*")
            .in_("id", article_ids)
            .order("published_at", desc=True)
            .execute()
        )
    except Exception:
        articles_res = (
            sb.table("articles")
            .select("*")
            .in_("id", article_ids)
            .execute()
        )
    articles = articles_res.data or []

    if not include_discarded:
        articles = [
            a for a in articles
            if (a.get("curation_status") or "").upper() != "DISCARDED"
        ]

    meta_by_article: dict[str, list[dict]] = {}
    for r in rows:
        meta_by_article.setdefault(r["article_id"], []).append({
            "member_id": r["member_id"],
            "matched_alias": r.get("matched_alias"),
            "match_confidence": r.get("match_confidence"),
            "match_method": r.get("match_method"),
            "context_snippet": r.get("context_snippet"),
        })

    for art in articles:
        art["_member_matches"] = meta_by_article.get(art["id"], [])

    return articles


def query_member_stats(member_name: str) -> dict:
    """Statistik artikel per member — return dict, tanpa UI."""
    try:
        articles = query_articles_by_member(
            member_name, limit=1000, include_relations=True,
        )
    except Exception as exc:
        logger.error(f"query_member_stats gagal ({member_name}): {exc}")
        return {
            "member": member_name,
            "total": 0,
            "error": str(exc),
            "by_status": {},
            "by_category": {},
            "avg_score": 0.0,
        }

    if not articles:
        return {
            "member": member_name,
            "total": 0,
            "by_status": {},
            "by_category": {},
            "avg_score": 0.0,
        }

    by_status: dict[str, int] = {}
    by_category: dict[str, int] = {}
    total_score = 0.0

    for art in articles:
        st = art.get("curation_status") or "UNKNOWN"
        by_status[st] = by_status.get(st, 0) + 1
        total_score += float(art.get("relevance_score") or 0)

        cats = art.get("categories") or []
        if isinstance(cats, list):
            for c in cats:
                slug = c.get("slug") if isinstance(c, dict) else str(c)
                if slug:
                    by_category[slug] = by_category.get(slug, 0) + 1

    return {
        "member": member_name,
        "total": len(articles),
        "by_status": by_status,
        "by_category": dict(
            sorted(
                by_category.items(),
                key=lambda kv: kv[1],
                reverse=True,
            )[:10]
        ),
        "avg_score": round(total_score / len(articles), 2),
    }


def query_members_mention_stats(limit: int = 20) -> list[dict]:
    """Statistik berapa kali tiap anggota disebut dalam artikel."""
    if not _ENABLED:
        return []

    sb = get_client()
    try:
        res = sb.table("article_members").select("member_id").execute()
        rels = res.data or []
        counts = Counter(r["member_id"] for r in rels)

        if not counts:
            return []

        member_res = (
            sb.table("members")
            .select("id, full_name, jabatan, komisi, fraksi, partai")
            .in_("id", list(counts.keys()))
            .execute()
        )
        members = {m["id"]: m for m in (member_res.data or [])}

        out = []
        for mid, cnt in counts.most_common(limit):
            if mid in members:
                row = dict(members[mid])
                row["mention_count"] = cnt
                out.append(row)
        return out
    except Exception as exc:
        logger.error(f"query_members_mention_stats gagal: {exc}")
        return []


# =====================================================
# DIAGNOSTIC — schema health check untuk relasi member
# =====================================================
def diagnose_member_schema() -> dict:
    """Diagnosa tabel `members` & `article_members`."""
    sb = get_client()
    expected = {
        "members": [
            "id", "full_name", "gelar", "jabatan",
            "komisi", "fraksi", "aliases", "is_pimpinan",
            "is_active", "created_at", "updated_at",
        ],
        "article_members": [
            "id", "article_id", "member_id",
            "matched_alias", "match_confidence",
            "match_method", "context_snippet", "created_at",
        ],
    }

    missing_tables: list[str] = []
    missing_columns: dict[str, list[str]] = {}
    row_counts: dict[str, int] = {}

    for table, cols in expected.items():
        try:
            r = (
                sb.table(table)
                .select("*", count="exact")
                .limit(1)
                .execute()
            )
            row_counts[table] = r.count or 0
            existing = set(r.data[0].keys()) if r.data else set()
            if not existing:
                existing = set(_table_columns(table))
            miss = [c for c in cols if c not in existing]
            if miss:
                missing_columns[table] = miss
        except Exception as exc:
            err = str(exc).lower()
            if (
                "does not exist" in err
                or "relation" in err
                or "42p01" in err
            ):
                missing_tables.append(table)
            else:
                missing_columns.setdefault(table, []).append(
                    f"__error__: {exc}"
                )

    return {
        "ok": not missing_tables and not missing_columns,
        "missing_tables": missing_tables,
        "missing_columns": missing_columns,
        "row_counts": row_counts,
    }