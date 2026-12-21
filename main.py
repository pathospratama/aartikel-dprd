#!/usr/bin/env python3
"""
Unified Entry Point — Sistem Intelijen Media DPRD Kabupaten Kuningan (Schema-Aware v4)

Integrasi Modular Penuh:
- config.py        : Sumber media resmi/semi-resmi/lokal & bobot kepercayaan (SOURCE_TRUST)
- scraper.py       : Pengambilan data terstruktur (WP API/RSS) + HTML listing/detail
- hybrid_search.py : Identity Search (Gelar + Nama + Jabatan) & Pencarian Hibrida Korpus
- db_sync.py       : Persistensi Supabase zero-duplicate, relasi entitas, master anggota & log `scrape_runs`
"""
from __future__ import annotations

import argparse
import inspect
import json
import logging
import os
import re
import sys
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv

import config
import scraper
from db_sync import (
    canonicalize_url,
    compute_url_hash,
    fetch_combined_db_articles,
    finish_scrape_run,
    get_source_name_by_id,
    init_supabase_safe,
    load_all_registered_members,
    load_existing_db_index,
    parse_article_datetime,
    source_title_key,
    start_scrape_run,
    upsert_articles_and_relations,
)
from hybrid_search import (
    detect_mentioned_members,
    hybrid_search_articles,
    search_member_news,
)

BASE_DIR = Path(__file__).resolve().parent
STATE_FILE = BASE_DIR / ".scraper_state.json"
load_dotenv(BASE_DIR / ".env")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)-18s | %(message)s",
)
logger = logging.getLogger("main_orchestrator")


# ==============================================================================
# 1. STATE MANAGEMENT: DETEKSI OTOMATIS FULL VS INCREMENTAL
# ==============================================================================
def load_scraper_state() -> Dict[str, Any]:
    if STATE_FILE.exists():
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
        except Exception as e:
            logger.warning(f"[STATE] Gagal membaca .scraper_state.json: {e}")
    return {}


def save_scraper_state(state: Dict[str, Any]) -> None:
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2, ensure_ascii=False)
    except Exception as e:
        logger.warning(f"[STATE] Gagal menyimpan .scraper_state.json: {e}")


def save_run_stats_file(
    mode: str,
    status: str,
    run_stats: Dict[str, Any],
    elapsed: float,
    error_message: Optional[str] = None,
) -> None:
    ts_tag = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    out_path = BASE_DIR / f"statistik_dprd_kuningan_{ts_tag}.json"
    payload = {
        "mode": mode,
        "status": status,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "duration_seconds": round(elapsed, 2),
        "raw_found": run_stats.get("raw_found", 0),
        "accepted": run_stats.get("accepted", 0),
        "inserted": run_stats.get("inserted", 0),
        "updated": run_stats.get("updated", 0),
        "articles_saved": run_stats.get("inserted", 0) + run_stats.get("updated", 0),
        "sources_total": run_stats.get("sources_total", 0),
        "sources_ok": run_stats.get("sources_ok", 0),
        "sources_failed": run_stats.get("sources_failed", 0),
        "sources": run_stats.get("sources_report", []),
        "errors": run_stats.get("errors", [])[:25],
        "error_message": error_message,
    }
    try:
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
    except Exception as e:
        logger.warning(f"[STATS] Gagal menyimpan {out_path.name}: {e}")


def determine_execution_mode(
    args: argparse.Namespace, sb_client: Any = None
) -> Tuple[str, int, Optional[datetime]]:
    state = load_scraper_state()
    now_utc = datetime.now(timezone.utc)

    if getattr(args, "force_full", False):
        return "FULL", 3650, None

    if getattr(args, "force_incremental", False):
        days = max(1, int(args.days or 7))
        return "INCREMENTAL", days, now_utc - timedelta(days=days)

    full_done = bool(state.get("full_scrape_completed", False))
    db_count = 0
    if sb_client is not None:
        try:
            res = sb_client.table("articles").select("id", count="exact").limit(1).execute()
            db_count = int(getattr(res, "count", 0) or 0)
        except Exception as e:
            logger.warning(f"[MODE] Gagal cek jumlah artikel di DB: {e}")

    if not full_done and db_count < 100:
        return "FULL", 3650, None

    days = max(1, int(args.days or 7))
    last_run_str = state.get("last_run_at")
    cutoff = now_utc - timedelta(days=days)
    if last_run_str:
        try:
            parsed_last = datetime.fromisoformat(last_run_str)
            if parsed_last.tzinfo is None:
                parsed_last = parsed_last.replace(tzinfo=timezone.utc)
            cutoff = min(cutoff, parsed_last - timedelta(hours=6))
        except Exception:
            pass

    return "INCREMENTAL", days, cutoff


# ==============================================================================
# 2. DYNAMIC MODULE INTROSPECTION (UNTUK MODUL ANALITIK OPSIONAL)
# ==============================================================================
def _find_module_callable(
    mod: Any,
    preferred_names: Tuple[str, ...],
    keywords: Tuple[str, ...],
) -> Optional[Callable[..., Any]]:
    if mod is None:
        return None

    for name in preferred_names:
        fn = getattr(mod, name, None)
        if callable(fn):
            return fn

    mod_name = getattr(mod, "__name__", "")
    candidates: List[Tuple[int, str, Callable[..., Any]]] = []
    for name, fn in inspect.getmembers(mod, inspect.isfunction):
        if name.startswith("_"):
            continue
        if getattr(fn, "__module__", "") != mod_name:
            continue
        low = name.lower()
        for priority, kw in enumerate(keywords):
            if kw in low:
                candidates.append((priority, name, fn))
                break

    if candidates:
        candidates.sort(key=lambda x: (x[0], len(x[1])))
        return candidates[0][2]

    return None


def _invoke_smart(
    fn: Callable[..., Any],
    positional_pool: List[Any],
    keyword_pool: Dict[str, Any],
) -> Any:
    sig = inspect.signature(fn)
    params = list(sig.parameters.values())
    if not params:
        return fn()

    has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params)
    bound_args: List[Any] = []
    bound_kwargs: Dict[str, Any] = {}
    pos_idx = 0

    for p in params:
        if p.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
            continue
        if p.name in keyword_pool:
            if p.kind == inspect.Parameter.POSITIONAL_ONLY:
                bound_args.append(keyword_pool[p.name])
            else:
                bound_kwargs[p.name] = keyword_pool[p.name]
        elif p.default is inspect.Parameter.empty and pos_idx < len(positional_pool):
            bound_args.append(positional_pool[pos_idx])
            pos_idx += 1

    if has_var_kw:
        for k, v in keyword_pool.items():
            if k not in bound_kwargs:
                bound_kwargs[k] = v

    return fn(*bound_args, **bound_kwargs)


# ==============================================================================
# 3. PHASE 0: SEED & VERIFIKASI MASTER ANGGOTA
# ==============================================================================
def run_phase_0_seed(sb_client: Any) -> Tuple[bool, List[Dict[str, Any]]]:
    print("\n🌱 PHASE 0: Memuat Master 55 Anggota DPRD + ASN Sekretariat dari Supabase")
    members = load_all_registered_members(sb_client)
    master_ok = len(members) > 0
    dprd_count = sum(1 for m in members if m.get("role_group") == "DPRD")
    asn_count = sum(1 for m in members if m.get("role_group") == "ASN/Staf")
    print(
        f"✅ Master Ready: {master_ok} | Total Terdaftar: {len(members)} "
        f"(Dewan: {dprd_count}, ASN/Staf: {asn_count})"
    )
    return master_ok, members


# ==============================================================================
# 4. NORMALISASI ARTIKEL, STRICT GATE & PROJECT SCORING (0-100)
# ==============================================================================
def _normalize_article_dict(raw: Any, default_source: str = "Unknown") -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    title = re.sub(r"\s+", " ", str(raw.get("title") or raw.get("judul") or "")).strip()
    url = str(
        raw.get("canonical_url")
        or raw.get("url")
        or raw.get("link")
        or raw.get("href")
        or ""
    ).strip()
    if not title or not url:
        return None

    item = dict(raw)
    item["title"] = title
    item["url"] = url
    item["canonical_url"] = canonicalize_url(url)

    src_val = raw.get("source")
    if isinstance(src_val, dict):
        src_val = src_val.get("name")
    if not src_val and raw.get("source_id") is not None:
        src_val = get_source_name_by_id(raw["source_id"])
    item["source"] = str(
        src_val or raw.get("source_name") or raw.get("media") or default_source
    ).strip()

    summary_val = str(
        raw.get("excerpt") or raw.get("summary") or raw.get("description") or ""
    ).strip()
    content_val = str(
        raw.get("content_clean")
        or raw.get("content")
        or raw.get("body")
        or raw.get("text")
        or summary_val
    ).strip()

    item["summary"] = summary_val
    item["excerpt"] = summary_val[:300]
    item["content"] = content_val
    item["content_clean"] = content_val
    item["thumbnail_url"] = str(raw.get("thumbnail_url") or raw.get("image") or "").strip()
    item["published_at"] = raw.get("published_at") or raw.get("date")
    return item


def _passes_strict_dprd_or_member_gate(
    item: Dict[str, Any], matched_members: List[Dict[str, Any]]
) -> Tuple[bool, bool, bool]:
    title_low = item["title"].lower()
    full_low = f"{title_low}\n{item['excerpt'].lower()}\n{item['content_clean'].lower()}"

    has_kuningan = "kuningan" in full_low
    has_dprd = bool(re.search(r"\bdprd\b", full_low))
    akd_terms = (
        "paripurna", "raperda", "perda",
        "komisi i", "komisi ii", "komisi iii", "komisi iv",
        "komisi 1", "komisi 2", "komisi 3", "komisi 4",
        "fraksi", "banggar", "badan anggaran", "bapemperda",
        "badan kehormatan", "sekretariat dprd", "sekwan",
        "pokir", "pokok pikiran", "reses", "legislatif", "wakil rakyat",
    )
    has_akd = any(k in full_low for k in akd_terms)

    is_member_related = len(matched_members) > 0
    is_dprd_related = (has_dprd and has_kuningan) or (has_dprd and has_akd) or (has_akd and has_kuningan)

    if is_member_related and not (has_kuningan or has_dprd or has_akd):
        strong_name_match = any(
            len(m.get("core_name", "").split()) >= 2
            and m["core_name"].lower() in full_low
            for m in matched_members
        )
        if not strong_name_match:
            is_member_related = False

    accepted = is_dprd_related or is_member_related
    return accepted, is_dprd_related, is_member_related


def _compute_fallback_sentiment(text: str) -> Dict[str, Any]:
    low = text.lower()
    pos_score = sum(w for kw, w in config.SENTIMENT_KEYWORDS["positif"].items() if kw in low)
    neg_score = sum(w for kw, w in config.SENTIMENT_KEYWORDS["negatif"].items() if kw in low)
    net_score = sum(w for kw, w in config.SENTIMENT_KEYWORDS["netral"].items() if kw in low)

    if pos_score > neg_score * 1.25 and pos_score >= 1.5:
        label = "positive"
        polarity = round(min(1.0, pos_score / max(pos_score + neg_score + net_score, 1.0)), 3)
    elif neg_score > pos_score * 1.25 and neg_score >= 1.5:
        label = "negative"
        polarity = round(-min(1.0, neg_score / max(pos_score + neg_score + net_score, 1.0)), 3)
    else:
        label = "neutral"
        polarity = 0.0

    return {
        "label": label,
        "score": polarity,
        "positive_weight": round(pos_score, 2),
        "negative_weight": round(neg_score, 2),
    }


def _compute_fallback_categories(text: str) -> List[Dict[str, Any]]:
    low = text.lower()
    scored: List[Tuple[str, int]] = []
    for slug, keywords in config.CATEGORY_KEYWORDS.items():
        hits = sum(1 for kw in keywords if kw in low)
        if hits > 0:
            scored.append((slug, hits))
    scored.sort(key=lambda x: x[1], reverse=True)
    return [
        {"slug": slug, "score": float(hits * 10), "is_primary": (i == 0)}
        for i, (slug, hits) in enumerate(scored[:2])
    ]


def _compute_project_dprd_score(
    item: Dict[str, Any],
    matched_members: List[Dict[str, Any]],
    is_dprd_related: bool,
    trust_map: Dict[str, float],
) -> float:
    title_low = item["title"].lower()
    body_low = item["content_clean"].lower()
    full_low = f"{title_low}\n{body_low}"

    # 1. Kelembagaan DPRD & Kuningan (maks 30)
    s_inst = 0.0
    if re.search(r"\bdprd\b", title_low):
        s_inst += 15.0
    elif re.search(r"\bdprd\b", body_low):
        s_inst += 8.0
    if "kuningan" in full_low:
        s_inst += 10.0
    if is_dprd_related:
        s_inst += 5.0
    s_inst = min(30.0, s_inst)

    # 2. Substansi Fungsi Legislasi, Anggaran, Pengawasan & Aspirasi (maks 25)
    substantive_kws = (
        "paripurna", "raperda", "perda", "apbd", "kua-ppas",
        "banggar", "bapemperda", "komisi", "fraksi", "reses",
        "pokir", "aspirasi", "rdp", "sidak", "pansus",
        "badan kehormatan", "anggaran", "pengawasan",
    )
    hits = sum(1 for kw in substantive_kws if kw in full_low)
    s_func = min(25.0, hits * 4.5)

    # 3. Keterkaitan Anggota DPRD / ASN Terdaftar (maks 30)
    s_member = 0.0
    if matched_members:
        in_title = False
        mention_count = 0
        jabatan_hit = False
        for m in matched_members:
            for al in m.get("aliases", []):
                al_l = al.lower()
                if al_l in title_low:
                    in_title = True
                mention_count += full_low.count(al_l)
            jab = (m.get("jabatan") or "").lower()
            if jab and len(jab) >= 6 and jab in full_low:
                jabatan_hit = True

        s_member += 18.0 if in_title else 10.0
        if jabatan_hit:
            s_member += 6.0
        s_member += min(6.0, max(0, mention_count - 1) * 2.0)
    s_member = min(30.0, s_member)

    # 4. Kredibilitas Media & Kedalaman Artikel (maks 15)
    src_low = (item.get("source") or "").lower()
    trust_val = trust_map.get(src_low, 0.78)
    s_quality = round(trust_val * 9.0, 2)
    content_len = len(item.get("content_clean") or "")
    if content_len >= 600:
        s_quality += 6.0
    elif content_len >= 250:
        s_quality += 3.5
    else:
        s_quality += 1.5
    s_quality = min(15.0, s_quality)

    total_score = s_inst + s_func + s_member + s_quality

    # Penalti jika dominan membahas daerah luar Kuningan tanpa menyebut Kuningan
    if "kuningan" not in full_low:
        other_hits = sum(1 for reg in config.OTHER_REGIONS if reg in full_low)
        if other_hits >= 2:
            total_score -= config.NON_KUNINGAN_PENALTY

    return round(min(99.5, max(10.0, total_score)), 2)


def process_and_persist_articles(
    raw_articles: List[Dict[str, Any]],
    members: List[Dict[str, Any]],
    trust_map: Dict[str, float],
    sb_client: Any = None,
    url_to_id: Optional[Dict[str, str]] = None,
    hash_to_id: Optional[Dict[str, str]] = None,
    st_to_id: Optional[Dict[str, str]] = None,
    dry_run: bool = False,
    origin_tag: str = "scrape_21_media",
    seen_batch_keys: Optional[Set[str]] = None,
    skip_existing: bool = False,
    state_lock: Optional[threading.RLock] = None,
    run_stats: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    if not raw_articles:
        return []

    scoring_mod = cat_mod = mapper_mod = sent_mod = None
    try:
        import scoring as scoring_mod  # type: ignore
    except Exception:
        pass
    try:
        import categorizer as cat_mod  # type: ignore
    except Exception:
        pass
    try:
        import dimension_mapper as mapper_mod  # type: ignore
    except Exception:
        pass
    try:
        import sentiment as sent_mod  # type: ignore
    except Exception:
        pass

    score_fn = _find_module_callable(
        scoring_mod, ("score_article", "calculate_score", "compute_score"), ("score", "calc")
    )
    cat_fn = _find_module_callable(
        cat_mod, ("categorize_article", "classify_article", "categorize"), ("categor", "classif")
    )
    sent_fn = _find_module_callable(
        sent_mod, ("analyze_sentiment", "get_sentiment", "predict_sentiment"), ("sentiment",)
    )
    map_fn = _find_module_callable(
        mapper_mod, ("map_dimensions", "map_article", "extract_dimensions"), ("map", "dimension")
    )

    lock = state_lock or threading.RLock()
    if seen_batch_keys is None:
        seen_batch_keys = set()

    u_idx = url_to_id if url_to_id is not None else {}
    h_idx = hash_to_id if hash_to_id is not None else {}
    s_idx = st_to_id if st_to_id is not None else {}

    accepted_articles: List[Dict[str, Any]] = []

    for raw in raw_articles:
        item = _normalize_article_dict(raw, default_source=origin_tag)
        if item is None:
            continue

        c_url = item["canonical_url"]
        u_hash = compute_url_hash(c_url)
        st_key = source_title_key(item["source"], item["title"])

        with lock:
            if c_url in seen_batch_keys or st_key in seen_batch_keys:
                continue

            # Pada mode INCREMENTAL, langsung lewati artikel yang sudah ada di database
            if skip_existing and (c_url in u_idx or u_hash in h_idx or st_key in s_idx):
                seen_batch_keys.add(c_url)
                seen_batch_keys.add(st_key)
                continue

        matched_members = detect_mentioned_members(item, members)
        accepted, is_dprd_rel, is_member_rel = _passes_strict_dprd_or_member_gate(
            item, matched_members
        )
        if not accepted:
            continue

        with lock:
            if c_url in seen_batch_keys or st_key in seen_batch_keys:
                continue
            seen_batch_keys.add(c_url)
            seen_batch_keys.add(st_key)

        item["origin"] = origin_tag
        item["is_dprd_related"] = is_dprd_rel
        item["is_member_related"] = is_member_rel
        item["matched_members"] = matched_members
        item["matched_member_names"] = [m["name"] for m in matched_members]

        proj_score = _compute_project_dprd_score(item, matched_members, is_dprd_rel, trust_map)
        if score_fn is not None:
            try:
                s_res = _invoke_smart(score_fn, [item], {"article": item})
                if isinstance(s_res, dict):
                    ext_s = float(s_res.get("score") or s_res.get("relevance_score") or 0.0)
                    if ext_s > 0:
                        proj_score = round((proj_score * 0.65) + (ext_s * 0.35), 2)
                elif isinstance(s_res, (int, float)) and float(s_res) > 0:
                    proj_score = round((proj_score * 0.65) + (float(s_res) * 0.35), 2)
            except Exception:
                pass

        if proj_score < 45.0:
            continue

        item["score"] = round(min(100.0, proj_score), 2)
        item["relevance_score"] = item["score"]
        item["curation_status"] = "AUTO_PUBLISHED" if item["score"] >= 70.0 else "PENDING_REVIEW"

        full_text = f"{item['title']}\n{item['content_clean']}"

        # Kategorisasi (eksternal atau fallback config.CATEGORY_KEYWORDS)
        if cat_fn is not None:
            try:
                c_res = _invoke_smart(cat_fn, [item], {"article": item})
                if isinstance(c_res, dict):
                    item.update(c_res)
                elif isinstance(c_res, list):
                    item["categories"] = c_res
            except Exception:
                pass
        if not item.get("categories"):
            item["categories"] = _compute_fallback_categories(full_text)

        # Analisis sentimen (eksternal atau fallback config.SENTIMENT_KEYWORDS)
        if sent_fn is not None:
            try:
                st_res = _invoke_smart(sent_fn, [item], {"article": item})
                if isinstance(st_res, dict):
                    item.update(st_res)
                elif isinstance(st_res, str):
                    item["sentiment"] = {"label": st_res}
            except Exception:
                pass
        if not item.get("sentiment"):
            sent_fallback = _compute_fallback_sentiment(full_text)
            item["sentiment"] = sent_fallback
            item["sentiment_score"] = sent_fallback["score"]

        # Pemetaan dimensi (Komisi, Fraksi, Dapil)
        if map_fn is not None:
            try:
                m_res = _invoke_smart(map_fn, [item], {"article": item})
                if isinstance(m_res, dict):
                    item.update(m_res)
            except Exception:
                pass

        accepted_articles.append(item)

    if run_stats is not None:
        with lock:
            run_stats["raw_found"] += len(raw_articles)
            run_stats["accepted"] += len(accepted_articles)

    if sb_client is not None and not dry_run and accepted_articles:
        last_exc: Optional[Exception] = None
        for attempt in range(1, 4):
            try:
                with lock:
                    ins_cnt, upd_cnt = upsert_articles_and_relations(
                        sb_client, accepted_articles, u_idx, h_idx, s_idx
                    )
                    if run_stats is not None:
                        run_stats["inserted"] += ins_cnt
                        run_stats["updated"] += upd_cnt
                logger.info(
                    f"[DB-SYNC:{origin_tag}] Lolos={len(accepted_articles)} | Baru={ins_cnt} | Updated={upd_cnt}"
                )
                last_exc = None
                break
            except Exception as exc:
                last_exc = exc
                logger.warning(f"[DB-SYNC-RETRY {attempt}/3:{origin_tag}] {exc}")
                time.sleep(1.5 * attempt)

        if last_exc is not None and run_stats is not None:
            with lock:
                run_stats["errors"].append(f"[DB-SYNC:{origin_tag}] {last_exc}")

    return accepted_articles


# ==============================================================================
# 5. PHASE 1: SCRAPE 21 MEDIA (FULL ARSIP VS INCREMENTAL MINGGUAN/HARIAN)
# ==============================================================================
def _fetch_media_articles_paginated(
    src: Dict[str, Any],
    mode: str,
    cutoff_dt: Optional[datetime],
    existing_urls: Set[str],
    timeout: int = 12,
) -> List[Dict[str, Any]]:
    src_name = src.get("name", "Media Lokal")
    base_url = (src.get("url") or src.get("base_url") or "").rstrip("/")
    rss_url = (src.get("rss") or src.get("feed") or src.get("feed_url") or "").strip()
    is_official = bool(src.get("is_official", False))
    articles: List[Dict[str, Any]] = []

    max_pages = 8 if mode == "FULL" else 2
    per_page = 25 if mode == "FULL" else 15

    if base_url.startswith("http"):
        parsed = urllib.parse.urlparse(base_url)
        root_url = f"{parsed.scheme}://{parsed.netloc}"
        for page in range(1, max_pages + 1):
            wp_api = (
                f"{root_url}/wp-json/wp/v2/posts?"
                f"per_page={per_page}&page={page}&_fields=link,date,title,excerpt,content"
            )
            try:
                resp = requests.get(wp_api, headers=config.HEADERS_EXTENDED, timeout=timeout)
                if resp.status_code != 200 or not resp.headers.get("content-type", "").startswith(
                    "application/json"
                ):
                    break
                posts = resp.json()
                if not isinstance(posts, list) or not posts:
                    break

                new_in_page = 0
                older_than_cutoff = 0
                for p in posts:
                    link = (p.get("link") or "").strip()
                    pub_str = p.get("date")
                    pub_dt = parse_article_datetime(pub_str)

                    if mode == "INCREMENTAL" and cutoff_dt and pub_dt and pub_dt < cutoff_dt:
                        older_than_cutoff += 1
                        continue

                    t_html = (p.get("title") or {}).get("rendered", "")
                    e_html = (p.get("excerpt") or {}).get("rendered", "")
                    c_html = (p.get("content") or {}).get("rendered", "") or e_html
                    title = BeautifulSoup(t_html, "lxml").get_text(" ", strip=True)
                    excerpt = BeautifulSoup(e_html, "lxml").get_text(" ", strip=True)
                    content = BeautifulSoup(c_html, "lxml").get_text(" ", strip=True)

                    if title and link:
                        if canonicalize_url(link) not in existing_urls:
                            new_in_page += 1
                        articles.append(
                            {
                                "title": title,
                                "canonical_url": link,
                                "source": src_name,
                                "is_official": is_official,
                                "published_at": pub_str,
                                "excerpt": excerpt,
                                "content_clean": content,
                            }
                        )

                if mode == "INCREMENTAL" and (older_than_cutoff >= len(posts) // 2 or new_in_page == 0):
                    break
            except Exception:
                break

        if articles:
            return articles

    feed_candidates = [
        u for u in (rss_url, f"{base_url}/feed/" if base_url else "") if u.startswith("http")
    ]
    for feed_u in feed_candidates:
        try:
            resp = requests.get(feed_u, headers=config.HEADERS_EXTENDED, timeout=timeout)
            if resp.status_code == 200 and "<item" in resp.text:
                root = ET.fromstring(resp.content)
                for item in root.findall(".//item")[: (50 if mode == "FULL" else 20)]:
                    title = (item.findtext("title") or "").strip()
                    link = (item.findtext("link") or "").strip()
                    pub_date = (item.findtext("pubDate") or "").strip()
                    pub_dt = parse_article_datetime(pub_date)
                    if mode == "INCREMENTAL" and cutoff_dt and pub_dt and pub_dt < cutoff_dt:
                        continue
                    desc_raw = item.findtext("description") or ""
                    summary = BeautifulSoup(desc_raw, "lxml").get_text(" ", strip=True)
                    if title and link:
                        articles.append(
                            {
                                "title": title,
                                "canonical_url": link,
                                "source": src_name,
                                "is_official": is_official,
                                "published_at": pub_date or None,
                                "excerpt": summary,
                                "content_clean": summary,
                            }
                        )
                if articles:
                    return articles
        except Exception:
            continue

    return articles


def run_phase_1_scrape(
    members: List[Dict[str, Any]],
    trust_map: Dict[str, float],
    mode: str,
    cutoff_dt: Optional[datetime],
    sb_client: Any = None,
    url_to_id: Optional[Dict[str, str]] = None,
    hash_to_id: Optional[Dict[str, str]] = None,
    st_to_id: Optional[Dict[str, str]] = None,
    seen_batch_keys: Optional[Set[str]] = None,
    fetch_detail: bool = True,
    dry_run: bool = False,
    state_lock: Optional[threading.RLock] = None,
    run_stats: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    print(f"\n🔍 PHASE 1: Scrape 21 Sumber Media [Mode: {mode}]")
    all_accepted: List[Dict[str, Any]] = []

    sources = getattr(config, "SOURCES", [])
    total_sources = len(sources)
    existing_urls = set((url_to_id or {}).keys())
    is_inc = mode == "INCREMENTAL"

    if run_stats is not None:
        run_stats["sources_total"] += total_sources

    for idx, src in enumerate(sources, start=1):
        src_dict = dict(src)
        src_name = src_dict.get("name", f"Sumber-{idx}")
        trust = float(trust_map.get(src_name.lower(), 0.8))
        is_official = bool(src_dict.get("is_official", False))
        logger.info(f"[SCRAPE {idx}/{total_sources}] {src_name} (trust={trust:.2f} | mode={mode})")

        raw_items: List[Dict[str, Any]] = []
        fetch_err: Optional[str] = None
        try:
            page_limit = int(src_dict.get("max_pages", 5)) if mode == "FULL" else 1
            res = scraper.fetch_source(
                src_dict,
                fetch_detail_enabled=fetch_detail,
                persist=False,
                max_pages=page_limit,
            )
            if isinstance(res, dict):
                raw_items = list(res.get("articles") or [])
                if res.get("status") in ("error", "exception") and not raw_items:
                    fetch_err = str(res.get("error") or res.get("status"))
        except Exception as e:
            fetch_err = str(e)
            logger.warning(f"[SCRAPE {idx}/{total_sources}] scraper.fetch_source kendala: {e}")

        for r in raw_items:
            if isinstance(r, dict):
                r.setdefault("source", src_name)
                r.setdefault("is_official", is_official)

        if not raw_items or (mode == "FULL" and len(raw_items) < 25):
            extra_items = _fetch_media_articles_paginated(
                src=src_dict,
                mode=mode,
                cutoff_dt=cutoff_dt,
                existing_urls=existing_urls,
                timeout=12,
            )
            raw_items.extend(extra_items)

        if is_inc and cutoff_dt is not None:
            filtered_raw: List[Dict[str, Any]] = []
            for r in raw_items:
                p_dt = parse_article_datetime(r.get("published_at") or r.get("date"))
                if p_dt is None or p_dt >= cutoff_dt:
                    filtered_raw.append(r)
            raw_items = filtered_raw

        accepted = process_and_persist_articles(
            raw_articles=raw_items,
            members=members,
            trust_map=trust_map,
            sb_client=sb_client,
            url_to_id=url_to_id,
            hash_to_id=hash_to_id,
            st_to_id=st_to_id,
            dry_run=dry_run,
            origin_tag=src_name,
            seen_batch_keys=seen_batch_keys,
            skip_existing=is_inc,
            state_lock=state_lock,
            run_stats=run_stats,
        )
        all_accepted.extend(accepted)

        src_failed = bool(fetch_err and not raw_items)
        if run_stats is not None:
            if src_failed:
                run_stats["sources_failed"] += 1
                run_stats["errors"].append(f"[{src_name}] {fetch_err}")
            else:
                run_stats["sources_ok"] += 1
            run_stats["sources_report"].append({
                "name": src_name,
                "status": "error" if src_failed else "ok",
                "raw_count": len(raw_items),
                "accepted_count": len(accepted),
                "error": fetch_err if src_failed else None,
            })

        logger.info(
            f"[SCRAPE {idx}/{total_sources}] {src_name} -> mentah={len(raw_items)} lolos_dprd_member={len(accepted)}"
        )

    return all_accepted


# ==============================================================================
# 6. PHASE 2: IDENTITY SEARCH LENGKAP (GELAR + NAMA + JABATAN — TANPA BATASAN)
# ==============================================================================
def run_phase_2_identity_search(
    members: List[Dict[str, Any]],
    trust_map: Dict[str, float],
    mode: str,
    window_days: int,
    cutoff_dt: Optional[datetime],
    sb_client: Any = None,
    url_to_id: Optional[Dict[str, str]] = None,
    hash_to_id: Optional[Dict[str, str]] = None,
    st_to_id: Optional[Dict[str, str]] = None,
    seen_batch_keys: Optional[Set[str]] = None,
    target_member: Optional[str] = None,
    max_results: Optional[int] = None,
    refresh_cache: bool = False,
    dry_run: bool = False,
    workers: int = 4,
    state_lock: Optional[threading.RLock] = None,
    run_stats: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    print(f"\n🔎 PHASE 2: Identity Search Lengkap (Gelar + Nama + Jabatan) [Mode: {mode}]")
    search_articles: List[Dict[str, Any]] = []

    if not members:
        return search_articles

    queue = members
    if target_member:
        q_lower = target_member.strip().lower()
        queue = [
            m
            for m in members
            if q_lower in m["name"].lower()
            or q_lower in m["core_name"].lower()
            or q_lower in m["search_name"].lower()
            or q_lower in m.get("jabatan", "").lower()
        ]
        logger.info(f"[SEARCH] Filter target '{target_member}': {len(queue)} anggota/ASN cocok.")

    total = len(queue)
    is_inc = mode == "INCREMENTAL"
    known_urls_snapshot = set((url_to_id or {}).keys()) if is_inc else set()
    lock = state_lock or threading.RLock()

    def _search_single_member(pos: int, member: Dict[str, Any]) -> List[Dict[str, Any]]:
        full_display = member["name"]
        jabatan = member.get("jabatan", "-")
        fraksi = member.get("fraksi", "-")
        role_group = member.get("role_group", "DPRD")

        logger.info(
            f"[SEARCH {pos}/{total}] ({role_group}) {full_display} | Jabatan: {jabatan} | {fraksi}"
        )

        raw_found = search_member_news(
            member=member,
            mode=mode,
            incremental=is_inc,
            window_days=window_days,
            max_results=max_results,
            refresh_cache=refresh_cache,
            known_urls=known_urls_snapshot,
        )

        enriched_items: List[Dict[str, Any]] = []
        for raw in raw_found:
            art = _normalize_article_dict(raw, default_source="Identity Search")
            if art is None:
                continue

            if is_inc and art["canonical_url"] in known_urls_snapshot:
                continue

            if is_inc and cutoff_dt is not None:
                p_dt = parse_article_datetime(art.get("published_at") or art.get("date"))
                if p_dt is not None and p_dt < cutoff_dt:
                    continue

            existing_matches = detect_mentioned_members(art, members)
            if not any(m["id"] == member["id"] for m in existing_matches):
                m_copy = dict(member)
                m_copy["matched_alias"] = member["search_name"]
                m_copy["context_snippet"] = art["title"][:250]
                existing_matches.insert(0, m_copy)
            art["matched_members"] = existing_matches
            art["matched_member_names"] = [m["name"] for m in existing_matches]
            enriched_items.append(art)

        if not enriched_items:
            return []

        processed = process_and_persist_articles(
            raw_articles=enriched_items,
            members=members,
            trust_map=trust_map,
            sb_client=sb_client,
            url_to_id=url_to_id,
            hash_to_id=hash_to_id,
            st_to_id=st_to_id,
            dry_run=dry_run,
            origin_tag="identity_search",
            seen_batch_keys=seen_batch_keys,
            skip_existing=is_inc,
            state_lock=lock,
            run_stats=run_stats,
        )
        logger.info(
            f"[SEARCH {pos}/{total}] {full_display} ({jabatan}) -> kandidat={len(raw_found)} masuk_db={len(processed)}"
        )
        return processed

    max_w = max(1, min(workers, total))
    if max_w == 1:
        for pos, member in enumerate(queue, start=1):
            search_articles.extend(_search_single_member(pos, member))
    else:
        with ThreadPoolExecutor(max_workers=max_w) as pool:
            futures = {
                pool.submit(_search_single_member, pos, member): pos
                for pos, member in enumerate(queue, start=1)
            }
            for fut in as_completed(futures):
                try:
                    search_articles.extend(fut.result())
                except Exception as e:
                    logger.warning(f"[SEARCH] Worker gagal: {e}")
                    if run_stats is not None:
                        with lock:
                            run_stats["errors"].append(f"[SEARCH-WORKER] {e}")

    return search_articles


# ==============================================================================
# 7. PHASE 3: CLUSTERING & PHASE 4: ANALITIK + HYBRID SEARCH MEMBER (TANPA BATAS)
# ==============================================================================
def run_phase_3_clustering() -> None:
    print("\n🧩 PHASE 3: News Clustering")
    try:
        import clusterer  # type: ignore

        c_fn = _find_module_callable(
            clusterer, ("run_clustering", "cluster_articles", "main"), ("cluster",)
        )
        if c_fn is not None:
            _invoke_smart(c_fn, [], {})
        print("✅ Clustering selesai.")
    except Exception as e:
        logger.warning(f"[CLUSTER] Clustering dilewati/kendala: {e}")


def run_phase_4_analytics_and_member_search(
    session_articles: List[Dict[str, Any]],
    members: List[Dict[str, Any]],
    trust_map: Dict[str, float],
    sb_client: Any = None,
    dry_run: bool = False,
    min_score: float = 0.0,
    role_filter: str = "ALL",
    top_n: int = 55,
    search_member_query: Optional[str] = None,
    hybrid_query: Optional[str] = None,
) -> List[Dict[str, Any]]:
    print("\n📊 PHASE 4: Analitik Dataset DPRD vs Members & Peringkat Anggota Terbanyak")

    combined_raw, db_read_ok = fetch_combined_db_articles(sb_client, session_articles)

    unique_articles: List[Dict[str, Any]] = []
    seen_st: Set[str] = set()
    for raw in combined_raw:
        art = _normalize_article_dict(raw, default_source="Database")
        if art is None:
            continue
        st_k = source_title_key(art["source"], art["title"])
        if st_k in seen_st:
            continue
        seen_st.add(st_k)

        matched = detect_mentioned_members(art, members)
        _, is_dprd, is_mem = _passes_strict_dprd_or_member_gate(art, matched)
        art["matched_members"] = matched
        art["is_dprd_related"] = is_dprd
        art["is_member_related"] = is_mem

        existing_score = float(art.get("relevance_score") or art.get("score") or 0.0)
        if existing_score <= 0:
            existing_score = _compute_project_dprd_score(art, matched, is_dprd, trust_map)
        art["score"] = existing_score
        unique_articles.append(art)

    total_all = len(unique_articles)
    total_dprd_articles = sum(1 for a in unique_articles if a.get("is_dprd_related"))
    total_member_articles = sum(1 for a in unique_articles if a.get("is_member_related"))
    session_search_count = sum(1 for a in session_articles if a.get("origin") == "identity_search")

    print("┌─────────────────────────────────────────────────────────────────────────────┐")
    print("│ RINGKASAN ANALITIK DATA KOMBINASI (DATA LAMA + BARU — BEBAS DUPLIKAT)       │")
    print("├─────────────────────────────────────────────────────────────────────────────┤")
    print(f"│ • Total Artikel Unik Tersimpan (Kombinasi DB)          : {total_all:<18} │")
    print(f"│ • Artikel Berkaitan Kelembagaan DPRD Kuningan          : {total_dprd_articles:<18} │")
    print(f"│ • Artikel Berkaitan Members / ASN Terdaftar            : {total_member_articles:<18} │")
    print(f"│ • Artikel Identity Search (Gelar+Nama+Jabatan) Sesi Ini: {session_search_count:<18} │")
    print("└─────────────────────────────────────────────────────────────────────────────┘")

    stats_by_id: Dict[str, Dict[str, Any]] = {}
    for m in members:
        m_id = str(m["id"])
        stats_by_id[m_id] = {
            "id": m_id,
            "order_index": m["order_index"],
            "name": m["name"],
            "core_name": m["core_name"],
            "jabatan": m.get("jabatan", "-"),
            "fraksi": m.get("fraksi", "-"),
            "partai": m.get("partai", "-"),
            "role_group": m.get("role_group", "DPRD"),
            "article_count": 0,
            "db_mention_count": int(m.get("mention_count") or 0),
            "max_score": 0.0,
            "total_score": 0.0,
            "avg_score": 0.0,
            "articles": [],
        }

    for art in unique_articles:
        score = float(art.get("score") or 0.0)
        if score < min_score:
            continue
        for m in art.get("matched_members") or []:
            m_id = str(m.get("id") or "")
            if m_id not in stats_by_id:
                continue
            entry = stats_by_id[m_id]
            entry["article_count"] += 1
            entry["total_score"] += score
            if score > entry["max_score"]:
                entry["max_score"] = score
            entry["articles"].append(art)

    can_update_counts = (sb_client is not None) and (not dry_run) and db_read_ok and (total_all > 0)

    leaderboard: List[Dict[str, Any]] = []
    for entry in stats_by_id.values():
        entry["articles"].sort(key=lambda x: float(x.get("score") or 0.0), reverse=True)
        if entry["article_count"] > 0:
            entry["avg_score"] = round(entry["total_score"] / entry["article_count"], 2)
        if can_update_counts:
            try:
                sb_client.table("members").update(
                    {"mention_count": entry["article_count"]}
                ).eq("id", entry["id"]).execute()
            except Exception:
                pass
        if role_filter != "ALL" and entry["role_group"].upper() != role_filter.upper():
            continue
        leaderboard.append(entry)

    leaderboard.sort(key=lambda x: (x["article_count"], x["max_score"]), reverse=True)

    print(
        f"\n🏆 PERINGKAT MEMBERS BERDASARKAN JUMLAH ARTIKEL TERBANYAK "
        f"(Filter: role={role_filter}, min_score={min_score}):"
    )
    print("-" * 136)
    print(
        f"{'Rank':<5} | {'Nama Lengkap & Gelar':<34} | {'Jabatan':<26} | {'Kelompok':<8} | {'Jml':<4} | {'MaxSkor':<7} | {'Artikel Skor Tertinggi'}"
    )
    print("-" * 136)
    for rank, row in enumerate(leaderboard[:top_n], start=1):
        top_title = (row["articles"][0]["title"] if row["articles"] else "-")[:38]
        print(
            f"{rank:<5} | {row['name'][:34]:<34} | {row['jabatan'][:26]:<26} | "
            f"{row['role_group']:<8} | {row['article_count']:<4} | {row['max_score']:<7.2f} | {top_title}"
        )
    print("-" * 136)

    if search_member_query:
        q_low = search_member_query.strip().lower()
        matched_profiles = [
            row
            for row in leaderboard
            if q_low in row["name"].lower()
            or q_low in row["core_name"].lower()
            or q_low in row["jabatan"].lower()
            or q_low in row["fraksi"].lower()
        ]
        print(f"\n🔍 HASIL FITUR SEARCH MEMBER UNTUK KATA KUNCI: '{search_member_query}'")
        if not matched_profiles:
            print("   Tidak ditemukan anggota/ASN yang cocok dengan kata kunci tersebut.")
        else:
            for prof in matched_profiles:
                print("=" * 110)
                print(
                    f"👤 {prof['name']} | {prof['jabatan']} | {prof['fraksi']} ({prof['partai']}) "
                    f"| Total Berita: {prof['article_count']} (Tampil Semua) | Max Skor: {prof['max_score']:.2f}"
                )
                print("-" * 110)
                for idx_a, a in enumerate(prof["articles"], start=1):
                    print(
                        f"  {idx_a:>3}. [Skor {a['score']:.1f}] [{a['source']}] {a['title']}\n"
                        f"       URL: {a['canonical_url']}"
                    )

    if hybrid_query:
        hits = hybrid_search_articles(
            query=hybrid_query,
            articles=unique_articles,
            members=members,
            min_score=min_score,
            top_k=None,
        )
        print(f"\n🔎 HASIL HYBRID SEARCH ARTIKEL UNTUK KUERI: '{hybrid_query}' (Total {len(hits)} hasil)")
        print("-" * 110)
        for idx_h, h in enumerate(hits, start=1):
            m_names = ", ".join(m["name"] for m in h.get("matched_members", [])) or "-"
            print(
                f"  {idx_h:>3}. [Rank {h['search_rank']:.1f} | Skor {h['score']:.1f}] [{h['source']}] {h['title']}\n"
                f"       Entitas: {m_names} | URL: {h['canonical_url']}"
            )

    return leaderboard


# ==============================================================================
# 8. MAIN ENTRY POINT
# ==============================================================================
def main(args: argparse.Namespace) -> int:
    start_ts = time.time()
    sb_client = None if args.dry_run else init_supabase_safe()
    mode, window_days, cutoff_dt = determine_execution_mode(args, sb_client=sb_client)
    trigger = os.getenv("GITHUB_EVENT_NAME") or "manual"

    should_log_run = bool(
        sb_client is not None
        and not args.dry_run
        and not args.search_db_only
        and not args.seed
    )

    run_stats: Dict[str, Any] = {
        "sources_total": 0,
        "sources_ok": 0,
        "sources_failed": 0,
        "sources_report": [],
        "raw_found": 0,
        "accepted": 0,
        "inserted": 0,
        "updated": 0,
        "errors": [],
    }
    state_lock = threading.RLock()
    session_articles: List[Dict[str, Any]] = []

    run_metadata: Dict[str, Any] = {
        "window_days": window_days,
        "workers": args.workers,
        "fetch_detail": args.fetch_detail,
        "only_search": args.only_search,
        "target_member": args.member,
    }
    run_handle = (
        start_scrape_run(sb_client, mode=mode, trigger=trigger, metadata=run_metadata)
        if should_log_run
        else None
    )

    final_status = "failed"
    fatal_error: Optional[str] = None
    exit_code = 0

    try:
        print("╭────────────────────────────────────────────────────────────────────────╮")
        print("│ 🕵️  Scraper Berita DPRD Kuningan — Unified Intelligent Pipeline        │")
        print("│ Auto Full/Incremental • Gelar+Nama+Jabatan Search • Zero-Duplicate DB │")
        print("╰────────────────────────────────────────────────────────────────────────╯")
        if mode == "FULL":
            print("🚀 MODE EKSEKUSI: FULL SCRAPE (Menyeluruh dari arsip lama sampai hari ini)")
        else:
            cutoff_str = (
                cutoff_dt.strftime("%Y-%m-%d %H:%M UTC")
                if cutoff_dt
                else f"{window_days} hari terakhir"
            )
            print(f"⚡ MODE EKSEKUSI: INCREMENTAL (Hanya berita minggu/hari ini sejak {cutoff_str})")

        master_ok, members = run_phase_0_seed(sb_client=sb_client)
        if args.seed:
            exit_code = 0 if master_ok else 1
            return exit_code

        trust_map: Dict[str, float] = {
            k.strip().lower(): float(v) for k, v in config.SOURCE_TRUST.items()
        }

        url_to_id, hash_to_id, st_to_id, _ = (
            ({}, {}, {}, 0) if args.dry_run else load_existing_db_index(sb_client)
        )
        seen_batch_keys: Set[str] = set()

        if not args.only_search and not args.search_db_only:
            scraped = run_phase_1_scrape(
                members=members,
                trust_map=trust_map,
                mode=mode,
                cutoff_dt=cutoff_dt,
                sb_client=sb_client,
                url_to_id=url_to_id,
                hash_to_id=hash_to_id,
                st_to_id=st_to_id,
                seen_batch_keys=seen_batch_keys,
                fetch_detail=args.fetch_detail,
                dry_run=args.dry_run,
                state_lock=state_lock,
                run_stats=run_stats,
            )
            session_articles.extend(scraped)

        if (args.search or args.only_search) and not args.search_db_only:
            searched = run_phase_2_identity_search(
                members=members,
                trust_map=trust_map,
                mode=mode,
                window_days=window_days,
                cutoff_dt=cutoff_dt,
                sb_client=sb_client,
                url_to_id=url_to_id,
                hash_to_id=hash_to_id,
                st_to_id=st_to_id,
                seen_batch_keys=seen_batch_keys,
                target_member=args.member,
                max_results=args.max_search_results,
                refresh_cache=args.refresh_cache,
                dry_run=args.dry_run,
                workers=args.workers,
                state_lock=state_lock,
                run_stats=run_stats,
            )
            session_articles.extend(searched)

        if not args.no_cluster and not args.only_search and not args.search_db_only:
            run_phase_3_clustering()

        run_phase_4_analytics_and_member_search(
            session_articles=session_articles,
            members=members,
            trust_map=trust_map,
            sb_client=sb_client,
            dry_run=args.dry_run,
            min_score=args.min_score,
            role_filter=args.role,
            top_n=args.top_members,
            search_member_query=args.find_member or args.member,
            hybrid_query=args.query,
        )

        if not args.dry_run and not args.search_db_only:
            prev_state = load_scraper_state()
            now_iso = datetime.now(timezone.utc).isoformat()
            new_state = {
                "full_scrape_completed": True if mode == "FULL" else prev_state.get("full_scrape_completed", True),
                "last_full_run_at": now_iso if mode == "FULL" else prev_state.get("last_full_run_at", now_iso),
                "last_run_at": now_iso,
                "last_mode": mode,
                "total_runs": int(prev_state.get("total_runs", 0)) + 1,
            }
            save_scraper_state(new_state)

        total_saved = run_stats["inserted"] + run_stats["updated"]
        if (
            run_stats["sources_total"] > 0
            and run_stats["sources_ok"] == 0
            and not args.only_search
            and total_saved == 0
        ):
            final_status = "failed"
            exit_code = 1
        elif run_stats["sources_failed"] > 0 or run_stats["errors"]:
            final_status = "partial"
            exit_code = 0
        else:
            final_status = "success"
            exit_code = 0

        elapsed = time.time() - start_ts
        if not args.dry_run and not args.search_db_only:
            save_run_stats_file(mode, final_status, run_stats, elapsed)

        print(
            f"\n✅ SELESAI dalam {elapsed:.1f} detik | Mode: {mode} | Status: {final_status} "
            f"| Lolos: {len(session_articles)} | Baru: {run_stats['inserted']} | Updated: {run_stats['updated']}"
        )
        return exit_code

    except Exception as exc:
        fatal_error = f"{type(exc).__name__}: {exc}"
        run_stats["errors"].append(fatal_error)
        final_status = "failed"
        exit_code = 1
        logger.exception(f"[FATAL] Pipeline berhenti karena error: {fatal_error}")
        elapsed = time.time() - start_ts
        if not args.dry_run and not args.search_db_only:
            save_run_stats_file(mode, final_status, run_stats, elapsed, error_message=fatal_error)
        return exit_code

    finally:
        if should_log_run:
            elapsed = time.time() - start_ts
            total_saved = run_stats["inserted"] + run_stats["updated"]
            finish_scrape_run(
                sb_client,
                run_handle,
                status=final_status,
                articles_saved=total_saved,
                duration_seconds=elapsed,
                mode=mode,
                trigger=trigger,
                stats=run_stats,
                error_message=fatal_error,
                metadata=run_metadata,
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Single-Entry Pipeline: Scraping DPRD Kuningan + Member/ASN Identity Search"
    )
    parser.add_argument("--seed", action="store_true", help="Hanya verifikasi master data lalu keluar")
    parser.add_argument("--no-supabase", action="store_true", help="Mode dry-run tanpa menulis ke DB")
    parser.add_argument("--no-detail", dest="fetch_detail", action="store_false", help="Skip fetch detail")
    parser.set_defaults(fetch_detail=True)

    parser.add_argument("--full", dest="force_full", action="store_true", help="Paksa scraping penuh dari arsip lama")
    parser.add_argument("--incremental", dest="force_incremental", action="store_true", help="Paksa mode mingguan/harian")
    parser.add_argument("--days", type=int, default=7, help="Rentang hari untuk mode incremental (default: 7 hari)")

    parser.add_argument("--no-search", dest="search", action="store_false", help="Matikan identity search")
    parser.set_defaults(search=True)
    parser.add_argument("--only-search", action="store_true", help="Hanya jalankan identity search")
    parser.add_argument("--member", type=str, default=None, help="Targetkan scraping/tampilan untuk 1 anggota spesifik")
    parser.add_argument("--find-member", type=str, default=None, help="Cari & tampilkan artikel milik member tertentu")
    parser.add_argument("--query", type=str, default=None, help="Pencarian hibrida kata kunci/topik di korpus artikel")
    parser.add_argument("--search-db-only", action="store_true", help="Hanya tampilkan analitik & pencarian tanpa scraping")
    parser.add_argument("--max-search-results", type=int, default=None, help="Maksimal hasil per kueri anggota (default: tanpa batas)")
    parser.add_argument("--refresh-cache", action="store_true", help="Paksa refresh cache pencarian")
    parser.add_argument("--workers", type=int, default=4, help="Jumlah worker paralel untuk identity search")

    parser.add_argument("--no-cluster", action="store_true", help="Skip tahap clustering")
    parser.add_argument("--min-score", type=float, default=0.0, help="Filter skor artikel minimum (0-100)")
    parser.add_argument(
        "--role",
        type=str,
        default="ALL",
        choices=["ALL", "DPRD", "ASN/Staf"],
        help="Filter kelompok entitas pada tabel peringkat",
    )
    parser.add_argument("--top-members", type=int, default=55, help="Jumlah peringkat teratas yang ditampilkan")

    parsed_args = parser.parse_args()
    parsed_args.dry_run = bool(parsed_args.no_supabase)

    try:
        sys.exit(main(parsed_args))
    except KeyboardInterrupt:
        print("\n⚠️ Proses dihentikan oleh pengguna (Ctrl+C).")
        sys.exit(130)
