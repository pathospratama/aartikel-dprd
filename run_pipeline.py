#!/usr/bin/env python3
"""Entry point headless untuk GitHub Actions / cron.

Pipeline:
  fetch_source() → filter_articles() → persist_batch_to_supabase()

Output:
  - logs/pipeline_YYYYMMDD_HHMMSS.log
  - logs/summary_YYYYMMDD_HHMMSS.json
  - Insert baris ke tabel scrape_runs (Supabase)

Exit code:
  0 = sukses total
  1 = gagal fatal (env invalid)
  2 = sukses parsial (beberapa sumber gagal)
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

# === Pastikan path proyek di sys.path ===
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from config import (
    OFFICIAL_SOURCES, SEMI_OFFICIAL_SOURCES, MEDIA_SOURCES,
    FETCH_DETAIL_ENABLED, MAX_ARTICLES_OFFICIAL, MAX_ARTICLES_MEDIA,
    SOURCE_TRUST,
)
from scraper import fetch_source, persist_batch_to_supabase
from filter_dprd import filter_articles

# =====================================================
# Logging setup
# =====================================================
LOG_DIR = ROOT / "logs"
LOG_DIR.mkdir(exist_ok=True)
STAMP = datetime.now().strftime("%Y%m%d_%H%M%S")
LOG_FILE = LOG_DIR / f"pipeline_{STAMP}.log"
SUMMARY_FILE = LOG_DIR / f"summary_{STAMP}.json"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)-18s | %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger("pipeline")


# =====================================================
# Args
# =====================================================
def parse_args():
    p = argparse.ArgumentParser(description="Scraping pipeline Kuningan")
    p.add_argument("--fetch-detail", default=str(FETCH_DETAIL_ENABLED).lower(),
                   choices=["true", "false", "True", "False", "1", "0"])
    p.add_argument("--max-pages", type=int, default=0,
                   help="Override max_pages global (0 = pakai config per sumber)")
    p.add_argument("--sources", default="all",
                   choices=["all", "official", "semi", "media"],
                   help="Filter kategori sumber")
    p.add_argument("--dry-run", action="store_true",
                   help="Fetch + filter, TIDAK simpan ke Supabase")
    return p.parse_args()


def _bool(v) -> bool:
    return str(v).lower() in ("1", "true", "yes", "y")


# =====================================================
# Supabase run logger
# =====================================================
def _log_run_to_supabase(payload: dict):
    """Insert baris log ke tabel scrape_runs (opsional, non-fatal)."""
    try:
        from supabase_client import get_client
        sb = get_client()
        sb.table("scrape_runs").insert(payload).execute()
        log.info("📝 scrape_runs tercatat: id=%s", payload.get("run_id"))
    except Exception as exc:
        log.warning("Gagal log scrape_runs (non-fatal): %s", exc)


# =====================================================
# Main pipeline
# =====================================================
def run_pipeline(args) -> int:
    started = time.time()
    started_iso = datetime.now(timezone.utc).isoformat()
    run_id = os.getenv("GITHUB_RUN_ID") or f"local-{STAMP}"
    fetch_detail = _bool(args.fetch_detail)

    log.info("=" * 70)
    log.info("🚀 PIPELINE START | run_id=%s", run_id)
    log.info("   fetch_detail=%s | max_pages_override=%s | dry_run=%s",
             fetch_detail, args.max_pages or "config", args.dry_run)
    log.info("=" * 70)

    # === Pilih sumber ===
    sources: list[dict] = []
    if args.sources in ("all", "official"):
        sources += OFFICIAL_SOURCES
    if args.sources in ("all", "semi"):
        sources += SEMI_OFFICIAL_SOURCES
    if args.sources in ("all", "media"):
        sources += MEDIA_SOURCES

    # Override max_pages jika diminta
    if args.max_pages > 0:
        for s in sources:
            s["max_pages"] = min(s.get("max_pages", 10), args.max_pages)

    log.info("📡 Sumber diproses: %d", len(sources))

    # === Proses tiap sumber ===
    results_summary = []
    total_fetched = total_filtered = total_saved = 0
    sources_ok = sources_partial = sources_failed = 0

    for idx, src in enumerate(sources, 1):
        name = src.get("name", f"src_{idx}")
        log.info("-" * 70)
        log.info("[%d/%d] 📥 %s", idx, len(sources), name)

        try:
            fetched = fetch_source(src, fetch_detail_enabled=fetch_detail, persist=False)
        except Exception as exc:
            log.error("❌ fetch_source exception: %s", exc)
            log.debug(traceback.format_exc())
            sources_failed += 1
            results_summary.append({
                "source": name, "status": "exception",
                "error": str(exc)[:300], "fetched": 0, "filtered": 0, "saved": 0,
            })
            continue

        arts = fetched.get("articles", [])
        total_fetched += len(arts)

        # Filter + enrich
        try:
            filtered = filter_articles(
                arts,
                is_official=src.get("is_official", False),
                source_weight=SOURCE_TRUST.get(name, 0.75),
                source_name=name,
                source_url=src.get("url", ""),
            )
        except Exception as exc:
            log.error("❌ filter_articles exception: %s", exc)
            filtered = []

        total_filtered += len(filtered)

        # Persist
        saved_count = 0
        if not args.dry_run and filtered:
            try:
                persist_stats = persist_batch_to_supabase(filtered, src)
                saved_count = persist_stats.get("saved", 0)
                total_saved += saved_count
                log.info(
                    "  💾 DB: saved=%s skipped=%s errors=%s",
                    persist_stats.get("saved"),
                    persist_stats.get("skipped"),
                    persist_stats.get("errors"),
                )
            except Exception as exc:
                log.error("❌ persist exception: %s", exc)

        status = fetched.get("status", "unknown")
        if status == "ok":
            sources_ok += 1
        elif status == "partial":
            sources_partial += 1
        else:
            sources_failed += 1

        results_summary.append({
            "source": name,
            "status": status,
            "fetch_mode": fetched.get("fetch_mode"),
            "fetched": len(arts),
            "filtered": len(filtered),
            "saved": saved_count,
            "error": (fetched.get("error") or "")[:300] or None,
        })

    # === Ringkasan ===
    elapsed = time.time() - started
    summary = {
        "run_id": run_id,
        "started_at": started_iso,
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "elapsed_seconds": round(elapsed, 1),
        "dry_run": args.dry_run,
        "fetch_detail": fetch_detail,
        "sources_total": len(sources),
        "sources_ok": sources_ok,
        "sources_partial": sources_partial,
        "sources_failed": sources_failed,
        "total_fetched": total_fetched,
        "total_filtered": total_filtered,
        "total_saved": total_saved,
        "results": results_summary,
    }

    SUMMARY_FILE.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    log.info("=" * 70)
    log.info("✅ PIPELINE SELESAI | %.1fs", elapsed)
    log.info("   fetched=%d filtered=%d saved=%d",
             total_fetched, total_filtered, total_saved)
    log.info("   ok=%d partial=%d failed=%d",
             sources_ok, sources_partial, sources_failed)
    log.info("   summary=%s", SUMMARY_FILE)
    log.info("=" * 70)

    # Log ke Supabase
    if not args.dry_run:
        _log_run_to_supabase({
            "run_id": run_id,
            "started_at": started_iso,
            "finished_at": summary["finished_at"],
            "elapsed_seconds": summary["elapsed_seconds"],
            "sources_total": len(sources),
            "sources_ok": sources_ok,
            "sources_failed": sources_failed,
            "articles_fetched": total_fetched,
            "articles_saved": total_saved,
            "status": "success" if sources_failed == 0 else (
                "partial" if total_saved > 0 else "failed"
            ),
            "metadata": {"results": results_summary},
        })

    # Exit code
    if sources_failed == len(sources) and len(sources) > 0:
        return 1
    if sources_failed > 0:
        return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(run_pipeline(parse_args()))
    except KeyboardInterrupt:
        log.warning("⏹️  Interrupted by user")
        sys.exit(130)
    except Exception:
        log.exception("💥 FATAL ERROR")
        sys.exit(1)