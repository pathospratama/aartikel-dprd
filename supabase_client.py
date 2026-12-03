"""Supabase wrapper — versi OPTIMIZED v2.5 (dprd_members-aware).

Perbaikan v2.5 (di atas v2.4):
- FIX KRITIS: semua query member pakai `dprd_members` (bigint), BUKAN
  `members` (uuid). `article_members.member_id` FK ke `dprd_members.id`.
  * `seed_members()` → upsert ke `dprd_members`
  * `save_article_members()` → lookup `full_name` di `dprd_members`
  * `_find_member_ids()` → return `list[int]`, query `dprd_members`
  * `get_all_members()` / `get_member_by_name()` → `dprd_members`
  * `query_members_mention_stats()` → `dprd_members`
  * `diagnose_member_schema()` → expected `dprd_members`

Perbaikan v2.4 (dipertahankan):
- ADD: `save_articles_batch()` mapping `sentiment` + `sentiment_score`
- ADD: `save_article()` (single) juga mapping sentiment

Perbaikan v2.3 (dipertahankan):
- FIX: `save_articles_batch()` schema-aware
- FIX: upsert `media_sources` pakai `_get_or_create_source()`
- FIX: `_upsert_relations()` resolve slug/code → id
- FIX: `_hash_link()` → SHA256
- ADD: `_detect_clusters()`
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
# LOGGER
# =====================================================
logger = logging.getLogger(__name__)
log = logging.getLogger("supabase_client")
og = log
WIB = timezone(timedelta(hours=7))

CLUSTERING_ENABLED = os.getenv("CLUSTERING_ENABLED", "false").lower() in (
    "1", "true", "yes"
)

MAX_RETRIES = 3
RETRY_BACKOFF = 1.5


# =====================================================
# ENABLED CHECK
# =====================================================
def _check_enabled() -> bool:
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
    global _client
    if _client is None:
        url = os.getenv("SUPABASE_URL")
        key = os.getenv("SUPABASE_SERVICE_KEY") or os.getenv("SUPABASE_KEY")
        if not url or not key:
            raise RuntimeError(
                "SUPABASE_URL & (SUPABASE_SERVICE_KEY atau SUPABASE_KEY) "
                "harus di-set di .env."
            )
        _client = create_client(url, key)
        logger.info("✅ Supabase client initialized")
    return _client


# =====================================================
# RETRY DECORATOR
# =====================================================
def with_retry(func):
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
# HELPERS — HASHING
# =====================================================
def _url_hash(url: str) -> str:
    """SHA256 penuh — dipakai `articles.url_hash` (UNIQUE)."""
    return hashlib.sha256((url or "").strip().encode("utf-8")).hexdigest()


def _hash_link(link: str) -> str:
    """Alias `_url_hash` — backward-compat."""
    return _url_hash(link)


def _extract_excerpt(content: str, n: int = 280) -> str:
    return (content or "")[:n].strip()


# =====================================================
# SCHEMA INTROSPECTION
# =====================================================
@lru_cache(maxsize=64)
def _table_columns(table: str) -> frozenset[str]:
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
    cols = _table_columns(table)
    return column in cols if cols else False


def invalidate_schema_cache():
    _table_columns.cache_clear()


# =====================================================
# MASTER DATA SEEDING
# =====================================================
def seed_master_data():
    from entities import DAPILS, COMMISSIONS, FACTIONS
    from categorizer import CATEGORIES

    sb = get_client()
    logger.info("🌱 Seeding master data...")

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
# SAVE ARTICLE — CORE (single)
# =====================================================
def save_article(
    article: dict,
    classification: list,
    relevance: dict,
    mappings: dict,
) -> dict:
    if relevance.get("hard_drop"):
        logger.info(f"[DROP] {article.get('title', '')[:60]}")
        return {"saved": False, "reason": "hard_drop", "article_id": None}

    sb = get_client()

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

    cluster_id = None
    is_primary = True

    if CLUSTERING_ENABLED:
        similar = _find_similar_article(
            article["title"], article["content_clean"]
        )
        if similar:
            cluster_id = _create_or_update_cluster(article, similar)
            is_primary = False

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

    # === v2.4: mapping sentiment (schema-aware) ===
    if _has_column("articles", "sentiment"):
        insert_data["sentiment"] = article.get("sentiment")
    if _has_column("articles", "sentiment_score"):
        try:
            score = article.get("sentiment_score")
            insert_data["sentiment_score"] = (
                float(score) if score is not None else None
            )
        except (ValueError, TypeError):
            insert_data["sentiment_score"] = None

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

    cache = _load_master_cache()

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
# BATCH SAVE — v2.4: + sentiment
# =====================================================
def save_articles_batch(articles: list[dict], source_cfg: dict) -> dict:
    """Batch upsert artikel + relasi — schema-aware, idempotent.

    Pemetaan field (input scraper → kolom DB):
      link            → canonical_url
      (computed)      → url_hash   (SHA256)
      summary         → excerpt
      content         → content_clean
      image           → thumbnail_url
      date            → published_at
      sentiment       → sentiment        (v2.4, kalau kolom ada)
      sentiment_score → sentiment_score  (v2.4, kalau kolom ada)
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

    # Schema-aware flag untuk sentiment (v2.4)
    has_sentiment = _has_column("articles", "sentiment")
    has_sentiment_score = _has_column("articles", "sentiment_score")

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
        if published_at and len(published_at) == 10:
            published_at = f"{published_at}T00:00:00+07:00"
        if not published_at:
            published_at = datetime.now(WIB).isoformat()

        payload = {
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
        }

        # === v2.4: sentiment (schema-aware) ===
        if has_sentiment:
            payload["sentiment"] = a.get("sentiment")
        if has_sentiment_score:
            try:
                sc = a.get("sentiment_score")
                payload["sentiment_score"] = (
                    float(sc) if sc is not None else None
                )
            except (ValueError, TypeError):
                payload["sentiment_score"] = None

        payloads.append(payload)

    if not payloads:
        return stats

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

    try:
        _upsert_relations(sb, saved_rows, articles)
    except Exception as exc:
        log.warning("_upsert_relations gagal (non-fatal): %s", exc)

    if CLUSTERING_ENABLED:
        try:
            _detect_clusters(sb, saved_rows, articles)
        except Exception as exc:
            log.warning("cluster detection gagal (non-fatal): %s", exc)

    return stats


def _derive_source_domain(source_cfg: dict) -> str | None:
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
# _upsert_relations
# =====================================================
def _upsert_relations(
    sb,
    saved_articles: list[dict],
    enriched_articles: list[dict],
):
    if not saved_articles or not enriched_articles:
        return

    hash_to_id: dict[str, str] = {}
    for row in saved_articles:
        h = row.get("url_hash")
        aid = row.get("id")
        if h and aid:
            hash_to_id[h] = str(aid)

    if not hash_to_id:
        return

    cache = _load_master_cache()

    rel_categories: list[dict] = []
    rel_commissions: list[dict] = []
    rel_factions: list[dict] = []
    rel_dapils: list[dict] = []
    rel_members_input: list[tuple[str, dict]] = []

    for art in enriched_articles:
        link = (art.get("link") or art.get("canonical_url") or "").strip()
        if not link:
            continue
        art_id = hash_to_id.get(_url_hash(link))
        if not art_id:
            continue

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

        for mem in (art.get("members") or []):
            if isinstance(mem, dict):
                rel_members_input.append((art_id, mem))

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

    by_article: dict[str, list[dict]] = {}
    for art_id, mem in rel_members_input:
        by_article.setdefault(art_id, []).append(mem)
    for art_id, mems in by_article.items():
        try:
            save_article_members(art_id, mems)
        except Exception as exc:
            log.warning("save_article_members gagal (%s): %s", art_id[:8], exc)


# =====================================================
# _detect_clusters
# =====================================================
def _detect_clusters(
    sb,
    saved_articles: list[dict],
    enriched_articles: list[dict],
    window_hours: int = 48,
    threshold: float = 0.5,
):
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

            member_ids = [m["id"] for m in members]
            sb.table("articles").update({
                "cluster_id": cluster_id,
                "is_cluster_primary": False,
            }).in_("id", member_ids).execute()

            sb.table("articles").update({
                "is_cluster_primary": True,
            }).eq("id", art_i["id"]).execute()

            for m in members:
                used_ids.add(m["id"])
            clusters_created += 1
        except Exception as exc:
            log.warning("_detect_clusters: insert klaster gagal: %s", exc)
            break

    if clusters_created:
        log.info("_detect_clusters: %d klaster baru", clusters_created)


# =====================================================
# QUERY — STATS & LIST
# =====================================================
def query_stats() -> dict:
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
# FITUR: MEMBERS (v2.5 — pakai dprd_members, bigint)
# =====================================================
def seed_members() -> dict:
    """Seed/upsert data anggota DPRD & ASN ke `dprd_members` (bigint).

    Schema-aware + FK lookup + fallback manual (jika upsert gagal karena
    unique constraint belum ada).
    """
    from members_master import MEMBERS_MASTER

    if not _ENABLED:
        logger.warning("Supabase tidak tersedia — skip seed_members")
        return {"enabled": False, "total": 0, "upserted": 0, "errors": 0}

    sb = get_client()
    upserted = 0
    errors = 0

    # === Schema-aware: cek kolom dprd_members ===
    dm_cols = _table_columns("dprd_members")
    logger.info(
        f"[SEED-MEMBERS] kolom dprd_members: "
        f"{sorted(dm_cols) if dm_cols else 'unknown (kosong)'}"
    )

    # === Load master cache untuk lookup FK ===
    cache = _load_master_cache()
    comm_by_code = cache.get("commissions", {})
    fact_by_name = cache.get("factions", {})

    if not comm_by_code or not fact_by_name:
        cache = _load_master_cache(force=True)
        comm_by_code = cache.get("commissions", {})
        fact_by_name = cache.get("factions", {})

    logger.info(
        f"[SEED-MEMBERS] cache: {len(comm_by_code)} commissions, "
        f"{len(fact_by_name)} factions"
    )

    # === Cek apakah unique constraint full_name ada ===
    # (kalau tidak ada, upsert akan gagal 42P10 — fallback manual)
    has_unique_full_name = True
    try:
        # Coba upsert dengan dummy payload minimal (rollback via delete)
        test_payload = {
            "full_name": "__seed_members_test__",
            "is_active": False,
        }
        sb.table("dprd_members").upsert(
            test_payload, on_conflict="full_name"
        ).execute()
        # Kalau berhasil, hapus dummy
        sb.table("dprd_members").delete().eq(
            "full_name", "__seed_members_test__"
        ).execute()
    except Exception as exc:
        if "42P10" in str(exc) or "no unique" in str(exc).lower():
            has_unique_full_name = False
            logger.warning(
                "[SEED-MEMBERS] unique constraint 'full_name' TIDAK ADA. "
                "Akan pakai fallback manual (SELECT + INSERT/UPDATE)."
            )
        else:
            logger.warning(f"[SEED-MEMBERS] test upsert gagal: {exc}")

    for member in MEMBERS_MASTER:
        try:
            payload = {}

            # === Kolom text langsung ===
            if "full_name" in dm_cols or not dm_cols:
                payload["full_name"] = member["full_name"]

            if ("gelar" in dm_cols or not dm_cols) and member.get("gelar"):
                payload["gelar"] = member.get("gelar") or ""

            if ("jabatan" in dm_cols or not dm_cols) and member.get("jabatan"):
                payload["jabatan"] = member.get("jabatan") or ""

            if "leadership_role" in dm_cols and member.get("jabatan"):
                jab = (member.get("jabatan") or "").lower()
                if "ketua dprd" in jab and "wakil" not in jab:
                    payload["leadership_role"] = "Ketua"
                elif "wakil ketua" in jab:
                    payload["leadership_role"] = "Wakil Ketua"
                elif member.get("is_pimpinan"):
                    payload["leadership_role"] = "Pimpinan"

            if "aliases" in dm_cols or not dm_cols:
                payload["aliases"] = member.get("aliases", [])

            if "is_pimpinan" in dm_cols or not dm_cols:
                payload["is_pimpinan"] = bool(member.get("is_pimpinan", False))

            if "is_active" in dm_cols or not dm_cols:
                payload["is_active"] = bool(member.get("is_active", True))

            # === FK lookup: komisi → commission_id ===
            if "commission_id" in dm_cols:
                komisi = member.get("komisi")
                if komisi and komisi in comm_by_code:
                    payload["commission_id"] = comm_by_code[komisi]
                else:
                    payload["commission_id"] = None

            # === FK lookup: fraksi → faction_id ===
            if "faction_id" in dm_cols:
                fraksi = member.get("fraksi")
                if fraksi:
                    fid = fact_by_name.get(fraksi)
                    if not fid:
                        for fname, fid_val in fact_by_name.items():
                            if fraksi.lower() in fname.lower() or fname.lower() in fraksi.lower():
                                fid = fid_val
                                break
                    payload["faction_id"] = fid
                else:
                    payload["faction_id"] = None

            # === partai (kalau kolom ada) ===
            if "partai" in dm_cols:
                payload["partai"] = member.get("partai")

            # === Validasi ===
            if not payload.get("full_name"):
                logger.warning(f"[SEED-MEMBERS] skip tanpa full_name: {member}")
                errors += 1
                continue

            # === Upsert / fallback ===
            if has_unique_full_name:
                # Jalur cepat: upsert
                sb.table("dprd_members").upsert(
                    payload, on_conflict="full_name"
                ).execute()
                upserted += 1
            else:
                # Fallback: SELECT + INSERT/UPDATE
                existing = (
                    sb.table("dprd_members")
                    .select("id")
                    .eq("full_name", member["full_name"])
                    .limit(1)
                    .execute()
                )
                if existing.data:
                    sb.table("dprd_members").update(payload).eq(
                        "full_name", member["full_name"]
                    ).execute()
                else:
                    sb.table("dprd_members").insert(payload).execute()
                upserted += 1

        except Exception as exc:
            logger.error(f"Seed member gagal {member['full_name']}: {exc}")
            errors += 1

    logger.info(
        f"Seed members ke dprd_members: {upserted}/{len(MEMBERS_MASTER)} "
        f"upserted, {errors} errors"
    )
    return {
        "enabled": True,
        "total": len(MEMBERS_MASTER),
        "upserted": upserted,
        "errors": errors,
    }

def get_all_members() -> list[dict]:
    """Ambil semua anggota dari `dprd_members` (fallback ke MEMBERS_MASTER)."""
    if not _ENABLED:
        from members_master import MEMBERS_MASTER
        return MEMBERS_MASTER
    try:
        sb = get_client()
        res = (
            sb.table("dprd_members")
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
    """Cari anggota berdasarkan nama parsial (dprd_members dulu, fallback lokal)."""
    if not name:
        return None
    try:
        if _ENABLED:
            sb = get_client()
            res = (
                sb.table("dprd_members")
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


def _find_member_ids(member_name: str) -> list[int]:
    """Cari member ID (bigint) dari `dprd_members` — bertingkat.

    Urutan lookup:
    1. Exact match full_name
    2. ilike (contains)
    3. Aliases array
    4. Fuzzy (substring)
    """
    if not member_name or not member_name.strip():
        return []

    sb = get_client()
    name_clean = member_name.strip()

    # === 1. Exact match ===
    try:
        r = (
            sb.table("dprd_members")
            .select("id")
            .eq("full_name", name_clean)
            .eq("is_active", True)
            .execute()
        )
        ids = [row["id"] for row in (r.data or []) if isinstance(row.get("id"), int)]
        if ids:
            return ids
    except Exception as exc:
        logger.debug("[FIND-MEM-EXACT] %s", exc)

    # === 2. ilike (case-insensitive contains) ===
    try:
        r = (
            sb.table("dprd_members")
            .select("id")
            .ilike("full_name", f"%{name_clean}%")
            .eq("is_active", True)
            .execute()
        )
        ids = [row["id"] for row in (r.data or []) if isinstance(row.get("id"), int)]
        if ids:
            return ids
    except Exception as exc:
        logger.debug("[FIND-MEM-ILIKE] %s", exc)

    # === 3. Aliases array ===
    try:
        r = (
            sb.table("dprd_members")
            .select("id, full_name, aliases")
            .eq("is_active", True)
            .execute()
        )
        name_lower = name_clean.lower()
        ids = []
        for row in (r.data or []):
            mid = row.get("id")
            if not isinstance(mid, int):
                continue
            row_name = (row.get("full_name") or "").lower()
            if name_lower in row_name or row_name in name_lower:
                ids.append(mid)
                continue
            aliases = row.get("aliases") or []
            if isinstance(aliases, list):
                for alias in aliases:
                    if alias and name_lower in str(alias).lower():
                        ids.append(mid)
                        break
        if ids:
            return ids
    except Exception as exc:
        logger.debug("[FIND-MEM-ALIAS] %s", exc)

    return []

def save_article_members(
    article_id: str, members_found: list[dict]
) -> int:
    """Simpan relasi artikel → anggota (v2.8 — TYPE-SAFE + ALIAS-AWARE).

    FIX KRITIS:
    - article_id: UUID string (articles.id)
    - member_id: BIGINT int (dprd_members.id)
    - Lookup bertingkat: exact → ilike → alias → fuzzy
    - Validasi tipe eksplisit sebelum INSERT
    - Upsert dengan on_conflict (article_id, member_id)
    """
    if not _ENABLED:
        logger.warning("[MEM-FK] Supabase tidak enabled")
        return 0
    if not article_id:
        logger.warning("[MEM-FK] article_id kosong")
        return 0
    if not members_found:
        logger.debug("[MEM-FK] members_found kosong")
        return 0

    article_id_str = str(article_id).strip()
    if not article_id_str:
        logger.warning("[MEM-FK] article_id invalid")
        return 0

    sb = get_client()
    am_cols = _table_columns("article_members")
    optional_cols = (
        "matched_alias", "match_confidence",
        "match_method", "context_snippet",
    )
    usable_cols = [c for c in optional_cols if c in am_cols]

    saved = 0
    skipped = 0
    errors = 0

    for m in members_found:
        if not isinstance(m, dict):
            continue

        full_name = (m.get("full_name") or m.get("name") or "").strip()
        if not full_name:
            logger.warning("[MEM-FK] skip: tidak ada full_name")
            skipped += 1
            continue

        try:
            # === STEP 1: Lookup exact match di dprd_members ===
            member_row = None
            res = (
                sb.table("dprd_members")
                .select("id, full_name")
                .eq("full_name", full_name)
                .eq("is_active", True)
                .limit(1)
                .execute()
            )
            if res.data:
                member_row = res.data[0]

            # === STEP 2: Fallback ilike (case-insensitive) ===
            if not member_row:
                res = (
                    sb.table("dprd_members")
                    .select("id, full_name")
                    .ilike("full_name", f"%{full_name}%")
                    .eq("is_active", True)
                    .limit(1)
                    .execute()
                )
                if res.data:
                    member_row = res.data[0]
                    logger.info(
                        "[MEM-FK-ILIKE] '%s' matched '%s'",
                        full_name, member_row["full_name"],
                    )

            # === STEP 3: Fallback via aliases array ===
            if not member_row:
                try:
                    res = (
                        sb.table("dprd_members")
                        .select("id, full_name, aliases")
                        .eq("is_active", True)
                        .execute()
                    )
                    name_lower = full_name.lower()
                    for row in (res.data or []):
                        row_name = (row.get("full_name") or "").lower()
                        if name_lower in row_name or row_name in name_lower:
                            member_row = row
                            break
                        aliases = row.get("aliases") or []
                        if isinstance(aliases, list):
                            for alias in aliases:
                                if (
                                    alias
                                    and name_lower in str(alias).lower()
                                ):
                                    member_row = row
                                    break
                        if member_row:
                            break
                except Exception as exc:
                    logger.debug("[MEM-FK-ALIAS] %s", exc)

            if not member_row:
                logger.warning(
                    "[MEM-FK-SKIP] '%s' belum ada di dprd_members",
                    full_name,
                )
                skipped += 1
                continue

            member_id = member_row["id"]

            # === STEP 4: VALIDASI TIPE — member_id HARUS int ===
            if not isinstance(member_id, int):
                # Kalau dari DB masih string (kasus tabel salah schema)
                try:
                    member_id = int(member_id)
                except (ValueError, TypeError):
                    logger.error(
                        "[MEM-FK-TYPE] member_id '%r' (type=%s) "
                        "tidak bisa di-cast ke int — SKIP",
                        member_id, type(member_id).__name__,
                    )
                    errors += 1
                    continue

            # === STEP 5: Build row ===
            row = {
                "article_id": article_id_str,   # UUID string
                "member_id": member_id,         # BIGINT int
            }
            for col in usable_cols:
                if col in m:
                    val = m[col]
                    # Validasi match_confidence numeric
                    if col == "match_confidence" and val is not None:
                        try:
                            val = float(val)
                        except (ValueError, TypeError):
                            val = None
                    row[col] = val

            # === STEP 6: Upsert ===
            sb.table("article_members").upsert(
                row, on_conflict="article_id,member_id"
            ).execute()
            saved += 1
            logger.info(
                "[MEM-FK] %s → '%s' (id=%s) OK",
                article_id_str[:8], full_name, member_id,
            )

        except Exception as exc:
            errors += 1
            logger.warning(
                "[MEM-FK-ERR] '%s' (article=%s): %s",
                full_name, article_id_str[:8], exc,
            )
            continue

    if skipped or errors:
        logger.info(
            "[MEM-FK-SUMMARY] article=%s | saved=%d skipped=%d errors=%d",
            article_id_str[:8], saved, skipped, errors,
        )
    return saved

def query_articles_by_member(
    member_name: str,
    limit: int = 1000,
    include_relations: bool = True,
    include_discarded: bool = False,
) -> list[dict]:
    """Query artikel yang menyebut anggota — FULL enriched (categories, members)."""
    sb = get_client()

    member_ids = _find_member_ids(member_name)
    if not member_ids:
        logger.warning(f"Member tidak ditemukan: {member_name}")
        return []

    # Ambil relasi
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

    article_ids = list({r["article_id"] for r in rows if r.get("article_id")})
    if not article_ids:
        return []

    # === Query artikel lengkap dengan join source ===
    try:
        articles_res = (
            sb.table("articles")
            .select("*, source:media_sources(name,domain,tier)")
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

    if not articles:
        return []

    # === Enrich dengan kategori (batch query) ===
    cat_map: dict[str, list[dict]] = {}
    if include_relations:
        try:
            cat_res = (
                sb.table("article_categories")
                .select("article_id, is_primary, category_score, "
                        "category:dprd_categories(slug, name)")
                .in_("article_id", article_ids)
                .execute()
            )
            for r in (cat_res.data or []):
                cat = r.get("category") or {}
                cat_map.setdefault(r["article_id"], []).append({
                    "slug": cat.get("slug"),
                    "name": cat.get("name"),
                    "is_primary": r.get("is_primary"),
                    "score": r.get("category_score", 0),
                })
        except Exception as exc:
            logger.debug("[QAB-MEMBER] categories join gagal: %s", exc)

    # === Meta per article dari relasi ===
    meta_by_article: dict[str, list[dict]] = {}
    for r in rows:
        meta_by_article.setdefault(r["article_id"], []).append({
            "member_id": r["member_id"],
            "matched_alias": r.get("matched_alias"),
            "match_confidence": r.get("match_confidence"),
            "match_method": r.get("match_method"),
            "context_snippet": r.get("context_snippet"),
        })

    # === Merge ===
    for art in articles:
        art["_member_matches"] = meta_by_article.get(art["id"], [])
        art["categories"] = cat_map.get(art["id"], [])
        # Backward compat: date alias
        if not art.get("date"):
            art["date"] = art.get("published_at")
        # source alias
        if not art.get("source_name") and art.get("source"):
            src = art["source"]
            if isinstance(src, dict):
                art["source_name"] = src.get("name")

    return articles

def query_member_stats(member_name: str) -> dict:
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
    """Top anggota paling sering disebut — hitung via COUNT(*).

    article_members = junction table (TIDAK ada mention_count).
    """
    sb = get_client()
    try:
        res = (
            sb.table("article_members")
            .select("member_id,dprd_members(id,full_name,jabatan,partai,fraksi)")
            .execute()
        )
        raw = res.data or []
    except Exception as exc:
        print(f"[error] query mention raw: {exc}")
        return []

    if not raw:
        return []

    from collections import Counter
    counter: Counter = Counter()
    member_info: dict = {}

    for row in raw:
        mid = row.get("member_id")
        if not mid:
            continue
        counter[mid] += 1
        if mid not in member_info:
            dm = row.get("dprd_members")
            if isinstance(dm, list) and dm:
                dm = dm[0] if isinstance(dm[0], dict) else {}
            member_info[mid] = dm if isinstance(dm, dict) else {}

    return [
        {
            "member_id": mid,
            "mention_count": cnt,
            "dprd_members": member_info.get(mid, {}),
        }
        for mid, cnt in counter.most_common(limit)
    ]

def query_members_by_fraksi(fraksi_short: str) -> list[dict]:
    """Ambil anggota berdasarkan fraksi short_name (F-PDIP, F-GOLKAR, dll.)."""
    sb = get_client()
    try:
        res = (
            sb.table("dprd_members")
            .select("id,full_name,gelar,jabatan,partai,fraksi,faction_id,komisi")
            .eq("fraksi", fraksi_short)
            .order("id")
            .execute()
        )
        return res.data or []
    except Exception as exc:
        print(f"[error] query_members_by_fraksi: {exc}")
        return []


def query_members_by_komisi(komisi_code: str) -> list[dict]:
    """Ambil anggota berdasarkan komisi code (KOMISI_1, KOMISI_2, dll.)."""
    sb = get_client()
    try:
        res = (
            sb.table("dprd_members")
            .select("id,full_name,gelar,jabatan,partai,fraksi,faction_id,komisi")
            .eq("komisi", komisi_code)
            .order("id")
            .execute()
        )
        return res.data or []
    except Exception as exc:
        print(f"[error] query_members_by_komisi: {exc}")
        return []
    
def query_all_members() -> list[dict]:
    """Ambil semua 55 members (50 dewan + 5 ASN) dari DB."""
    sb = get_client()
    try:
        res = (
            sb.table("dprd_members")
            .select("id,full_name,gelar,jabatan,partai,fraksi,faction_id,komisi,is_pimpinan")
            .order("id")
            .execute()
        )
        return res.data or []
    except Exception as exc:
        print(f"[error] query_all_members: {exc}")
        return []


def query_members_asn() -> list[dict]:
    """Ambil hanya staf ASN (id 52-56, tanpa partai/fraksi)."""
    sb = get_client()
    try:
        res = (
            sb.table("dprd_members")
            .select("id,full_name,gelar,jabatan,partai,fraksi,faction_id,komisi,is_pimpinan")
            .is_("fraksi", "null")
            .order("id")
            .execute()
        )
        return res.data or []
    except Exception as exc:
        print(f"[error] query_members_asn: {exc}")
        return []


def query_members_dewan() -> list[dict]:
    """Ambil hanya anggota dewan (yang punya fraksi)."""
    sb = get_client()
    try:
        res = (
            sb.table("dprd_members")
            .select("id,full_name,gelar,jabatan,partai,fraksi,faction_id,komisi,is_pimpinan")
            .not_.is_("fraksi", "null")
            .order("id")
            .execute()
        )
        return res.data or []
    except Exception as exc:
        print(f"[error] query_members_dewan: {exc}")
        return []
# =====================================================
# DIAGNOSTIC
# =====================================================
def diagnose_member_schema() -> dict:
    """Diagnosa tabel `dprd_members` & `article_members`."""
    sb = get_client()
    expected = {
        "dprd_members": [
            "id", "full_name", "gelar", "jabatan",
            "komisi", "fraksi", "aliases", "is_pimpinan",
            "is_active",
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
