"""supabase_client.py — wrapper Supabase v3 (schema-aware).

Fix:
- Semua kolom sesuai skema aktual (canonical_url, content_clean, excerpt,
  thumbnail_url, published_at, url_hash, cluster_id, source_id).
- save_articles_batch() idempotent via url_hash.
- _get_or_create_source() via domain.
- Relasi via article_categories/commissions/factions/dapils/members
  menggunakan id FK (bukan slug).
- query_articles() helper.
"""
from __future__ import annotations

import hashlib
import logging
import os
import time
from datetime import datetime, timezone, timedelta
from functools import lru_cache, wraps
from urllib.parse import urlparse

from dotenv import load_dotenv
from supabase import create_client, Client
from postgrest.exceptions import APIError
import httpx

load_dotenv()

log = logging.getLogger("supabase_client")
WIB = timezone(timedelta(hours=7))

MAX_RETRIES = 3
RETRY_BACKOFF = 1.5


# =====================================================
# CLIENT
# =====================================================
_client: Client | None = None


def get_client() -> Client:
    global _client
    if _client is None:
        url = os.getenv("SUPABASE_URL")
        key = os.getenv("SUPABASE_SERVICE_KEY") or os.getenv("SUPABASE_KEY")
        if not url or not key:
            raise RuntimeError(
                "SUPABASE_URL & SUPABASE_SERVICE_KEY/SUPABASE_KEY harus di-set"
            )
        _client = create_client(url, key)
        log.info("✅ Supabase client initialized")
    return _client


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
                    log.warning(
                        f"[RETRY {attempt}/{MAX_RETRIES}] {func.__name__}: "
                        f"{type(exc).__name__} — wait {wait:.1f}s"
                    )
                    time.sleep(wait)
                else:
                    log.error(f"[RETRY-EXHAUSTED] {func.__name__}: {exc}")
            except APIError:
                raise
        raise last_exc
    return wrapper


# =====================================================
# HELPERS
# =====================================================
def _url_hash(url: str) -> str:
    return hashlib.sha256((url or "").strip().encode("utf-8")).hexdigest()


def _extract_excerpt(content: str, n: int = 280) -> str:
    return (content or "")[:n].strip()


def _domain_of(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    return host.removeprefix("www.")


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
        return frozenset()
    except Exception:
        return frozenset()


def _has_column(table: str, column: str) -> bool:
    cols = _table_columns(table)
    return column in cols if cols else False


def invalidate_schema_cache():
    _table_columns.cache_clear()


# =====================================================
# MASTER CACHE
# =====================================================
_MASTER_CACHE: dict = {}


def _load_master_cache(force: bool = False) -> dict:
    global _MASTER_CACHE
    if _MASTER_CACHE and not force:
        return _MASTER_CACHE

    sb = get_client()
    log.info("📦 Loading master cache...")

    def _safe(table, key):
        try:
            return {
                r[key]: r["id"]
                for r in sb.table(table).select(f"id,{key}").execute().data
            }
        except Exception:
            return {}

    _MASTER_CACHE = {
        "categories": _safe("dprd_categories", "slug"),
        "commissions": _safe("dprd_commissions", "code"),
        "factions": _safe("dprd_factions", "short_name"),
        "dapils": _safe("dprd_dapils", "dapil_number"),
    }
    log.info(
        f"✅ Master cache: "
        f"{len(_MASTER_CACHE['categories'])} cat, "
        f"{len(_MASTER_CACHE['commissions'])} com, "
        f"{len(_MASTER_CACHE['factions'])} fac, "
        f"{len(_MASTER_CACHE['dapils'])} dap"
    )
    return _MASTER_CACHE


def _invalidate_master_cache():
    global _MASTER_CACHE
    _MASTER_CACHE = {}


# =====================================================
# SOURCE CACHE
# =====================================================
_SOURCE_CACHE: dict[str, int] = {}


@with_retry
def _get_or_create_source(name: str, domain: str, tier: int) -> int:
    if domain in _SOURCE_CACHE:
        return _SOURCE_CACHE[domain]

    sb = get_client()

    try:
        res = (
            sb.table("media_sources")
            .select("id")
            .eq("domain", domain)
            .limit(1)
            .execute()
        )
        if res.data:
            sid = res.data[0]["id"]
            _SOURCE_CACHE[domain] = sid
            return sid
    except Exception as exc:
        log.warning(f"[SOURCE-SELECT] {domain}: {exc}")

    try:
        res = sb.table("media_sources").insert({
            "name": name,
            "domain": domain,
            "tier": tier,
        }).execute()
        sid = res.data[0]["id"]
        _SOURCE_CACHE[domain] = sid
        log.info(f"[SOURCE-NEW] {name} ({domain}) → id={sid}")
        return sid
    except Exception as exc:
        if "duplicate" in str(exc).lower() or "unique" in str(exc).lower():
            res = (
                sb.table("media_sources")
                .select("id")
                .eq("domain", domain)
                .limit(1)
                .execute()
            )
            if res.data:
                sid = res.data[0]["id"]
                _SOURCE_CACHE[domain] = sid
                return sid
        raise


# =====================================================
# SAVE MEMBERS RELASI
# =====================================================
def _save_article_members(article_id: str, members: list[dict]) -> int:
    if not members:
        return 0
    sb = get_client()
    saved = 0
    for mem in members:
        mid = mem.get("id")
        if not mid:
            continue
        try:
            sb.table("article_members").insert({
                "article_id": article_id,
                "member_id": mid,
                "matched_alias": mem.get("matched_alias"),
            }).execute()
            saved += 1
        except Exception as exc:
            if "duplicate" not in str(exc).lower():
                log.warning(f"[MEM-FK] {article_id[:8]}/{mid}: {exc}")
    return saved


# =====================================================
# SAVE ARTICLES BATCH — schema-aware
# =====================================================
def save_articles_batch(articles: list[dict], source_cfg: dict) -> dict:
    """Batch upsert artikel + relasi — idempotent via url_hash."""
    if not articles:
        return {
            "total": 0, "saved": 0, "skipped": 0, "errors": 0,
            "saved_ids": [], "reasons": {},
        }

    sb = get_client()
    stats = {
        "total": len(articles), "saved": 0, "skipped": 0, "errors": 0,
        "saved_ids": [], "reasons": {},
    }

    source_name = source_cfg.get("name") or "unknown"
    source_url = source_cfg.get("url") or ""
    source_domain = _domain_of(source_url) or (
        source_name.lower().replace(" ", "") + ".internal"
    )
    tier = 1 if source_cfg.get("is_official") else 2

    try:
        source_id = _get_or_create_source(source_name, source_domain, tier)
    except Exception as exc:
        log.error(f"[SOURCE-FATAL] {source_name}: {exc}")
        stats["errors"] = len(articles)
        stats["reasons"]["source_error"] = len(articles)
        return stats

    master = _load_master_cache()

    for art in articles:
        try:
            canonical_url = (
                art.get("canonical_url") or art.get("link") or ""
            ).strip()
            if not canonical_url:
                stats["skipped"] += 1
                stats["reasons"]["no_url"] = stats["reasons"].get("no_url", 0) + 1
                continue

            url_hash = _url_hash(canonical_url)

            # Dedup via url_hash (UNIQUE di DB)
            try:
                existing = (
                    sb.table("articles")
                    .select("id")
                    .eq("url_hash", url_hash)
                    .limit(1)
                    .execute()
                )
                if existing.data:
                    stats["skipped"] += 1
                    stats["reasons"]["duplicate"] = (
                        stats["reasons"].get("duplicate", 0) + 1
                    )
                    continue
            except Exception as exc:
                log.warning(f"[DUP-CHECK] {exc}")

            content_clean = (
                art.get("content_clean")
                or art.get("content")
                or art.get("summary")
                or ""
            )
            published_at = (
                art.get("published_at")
                or art.get("date")
                or datetime.now(WIB).isoformat()
            )

            row = {
                "source_id": source_id,
                "canonical_url": canonical_url,
                "url_hash": url_hash,
                "title": (art.get("title") or "").strip()[:500],
                "excerpt": _extract_excerpt(content_clean),
                "content_clean": content_clean,
                "thumbnail_url": art.get("thumbnail_url") or art.get("image") or "",
                "author": art.get("author") or "",
                "published_at": published_at,
                "relevance_score": art.get("relevance_score", 0),
                "curation_status": art.get("curation_status") or "PENDING_REVIEW",
                "matched_keywords": art.get("matched_keywords", []),
            }

            # Sentiment (schema-aware)
            if _has_column("articles", "sentiment"):
                row["sentiment"] = art.get("sentiment")
            if _has_column("articles", "sentiment_score"):
                try:
                    ss = art.get("sentiment_score")
                    row["sentiment_score"] = (
                        float(ss) if ss is not None else None
                    )
                except (ValueError, TypeError):
                    row["sentiment_score"] = None

            try:
                res = sb.table("articles").insert(row).execute()
            except APIError as exc:
                if "duplicate" in str(exc).lower() or "unique" in str(exc).lower():
                    stats["skipped"] += 1
                    stats["reasons"]["duplicate"] = (
                        stats["reasons"].get("duplicate", 0) + 1
                    )
                    continue
                raise

            if not res.data:
                stats["errors"] += 1
                stats["reasons"]["insert_empty"] = (
                    stats["reasons"].get("insert_empty", 0) + 1
                )
                continue

            article_id = res.data[0]["id"]
            stats["saved"] += 1
            stats["saved_ids"].append(article_id)

            # Relasi kategori
            cat_rows = []
            for cat in (art.get("categories") or []):
                if not isinstance(cat, dict):
                    continue
                cid = master["categories"].get(cat.get("slug"))
                if cid:
                    cat_rows.append({
                        "article_id": article_id,
                        "category_id": cid,
                        "is_primary": cat.get("is_primary", False),
                        "category_score": cat.get("score", 0),
                    })
            if cat_rows:
                try:
                    sb.table("article_categories").insert(cat_rows).execute()
                except Exception as exc:
                    log.warning(f"[CAT-FK] {article_id[:8]}: {exc}")

            # Relasi komisi
            com_rows = []
            for c in (art.get("commissions") or []):
                if not isinstance(c, dict):
                    continue
                cid = master["commissions"].get(c.get("code"))
                if cid:
                    com_rows.append({
                        "article_id": article_id,
                        "commission_id": cid,
                        "mention_count": c.get("mention_count", 1),
                    })
            if com_rows:
                try:
                    sb.table("article_commissions").insert(com_rows).execute()
                except Exception as exc:
                    log.warning(f"[COM-FK] {article_id[:8]}: {exc}")

            # Relasi fraksi
            fac_rows = []
            for f in (art.get("factions") or []):
                if not isinstance(f, dict):
                    continue
                fid = master["factions"].get(f.get("code"))
                if fid:
                    fac_rows.append({
                        "article_id": article_id,
                        "faction_id": fid,
                        "mention_count": f.get("mention_count", 1),
                    })
            if fac_rows:
                try:
                    sb.table("article_factions").insert(fac_rows).execute()
                except Exception as exc:
                    log.warning(f"[FAC-FK] {article_id[:8]}: {exc}")

            # Relasi dapil
            dap_rows = []
            for d in (art.get("dapils") or []):
                if not isinstance(d, dict):
                    continue
                did = master["dapils"].get(d.get("dapil_number"))
                if did:
                    dap_rows.append({
                        "article_id": article_id,
                        "dapil_id": did,
                    })
            if dap_rows:
                try:
                    sb.table("article_dapils").insert(dap_rows).execute()
                except Exception as exc:
                    log.warning(f"[DAP-FK] {article_id[:8]}: {exc}")

            # Relasi anggota
            members = art.get("members") or []
            if members:
                _save_article_members(article_id, members)

            log.info(
                f"[SAVED] {article_id[:8]} | "
                f"{art.get('relevance_score', 0):.1f} | "
                f"{(art.get('title') or '')[:50]}"
            )

        except Exception as exc:
            log.error(
                f"[SAVE-ERR] {(art.get('title') or '')[:60]}: {exc}"
            )
            stats["errors"] += 1
            key = type(exc).__name__
            stats["reasons"][key] = stats["reasons"].get(key, 0) + 1

    log.info(
        f"📊 Batch: {stats['saved']} saved, {stats['skipped']} skipped, "
        f"{stats['errors']} errors"
    )
    return stats


def save_article(article: dict, **kwargs) -> dict:
    """Single save — wrapper save_articles_batch."""
    src_cfg = {"name": article.get("source_name", "unknown"),
               "url": article.get("link", "")}
    res = save_articles_batch([article], src_cfg)
    return {
        "saved": res["saved"] > 0,
        "article_id": res["saved_ids"][0] if res["saved_ids"] else None,
        "reason": list(res["reasons"].keys())[0] if res["reasons"] else None,
    }


# =====================================================
# QUERY ARTICLES
# =====================================================
def query_articles(category=None, commission=None, limit=20) -> list[dict]:
    sb = get_client()
    q = (
        sb.table("articles")
        .select(
            "id,title,excerpt,content_clean,canonical_url,thumbnail_url,"
            "author,published_at,relevance_score,curation_status,source_id"
        )
        .order("published_at", desc=True)
        .limit(limit)
    )
    rows = q.execute().data or []

    srcs = sb.table("media_sources").select("id,name").execute().data or []
    name_by_id = {s["id"]: s.get("name") for s in srcs}
    for r in rows:
        r["source"] = {"name": name_by_id.get(r.get("source_id"), "?")}
        r["summary"] = r.get("excerpt")
        r["content"] = r.get("content_clean")
        r["link"] = r.get("canonical_url")
        r["image"] = r.get("thumbnail_url")
        r["date"] = r.get("published_at")

    return rows