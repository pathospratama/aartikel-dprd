"""Entry point: scrape → filter → sentimen → Supabase — TANPA BATASAN.

Perubahan final v6 (MEMBER-REL FIX):
- FIX: `_save_member_relations()` sekarang:
  * SELALU panggil `find_members_in_text()` (bukan hanya fallback)
  * Log detail per artikel (INFO level)
  * Log ringkasan per sumber (ditemukan vs tersimpan)
  * Fallback: kalau article["members"] kosong, panggil langsung
- KEEP: semua fitur v5 (CI exit code, partial → 0, dll.)
"""
import json
import logging
import os
import sys
from datetime import datetime
from urllib.parse import urlparse

from dotenv import load_dotenv
load_dotenv()

from rich.console import Console
from rich.table import Table

# === IMPORT CONFIG ===
from config import (
    SOURCES, MAX_ARTICLES_OFFICIAL, MAX_ARTICLES_MEDIA,
    FETCH_DETAIL_ENABLED as _CFG_FETCH_DETAIL, SOURCE_TRUST,
)

# === OVERRIDE FETCH_DETAIL_ENABLED DARI ENV (untuk CI) ===
FETCH_DETAIL_ENABLED = os.getenv(
    "FETCH_DETAIL_ENABLED", str(_CFG_FETCH_DETAIL)
).lower() in ("1", "true", "yes", "y")

from scraper import fetch_source, persist_batch_to_supabase
from filter_dprd import filter_articles
from sentiment import add_sentiment_to_articles
from analytics import compute_stats
from preview import (
    print_banner, print_article_premium,
    print_summary_table, print_stats_panel,
)
from export_html import export_html

# =====================================================
# SUPABASE IMPORTS (opsional)
# =====================================================
try:
    from supabase_client import (
        seed_master_data as sb_seed_master,
        query_stats as sb_query_stats,
        seed_members as sb_seed_members,
        query_article_by_url as sb_query_article_by_url,
        save_article_members as sb_save_article_members,
    )
    _SUPABASE_ENABLED = True
except ImportError:
    _SUPABASE_ENABLED = False
    sb_seed_master = sb_query_stats = None
    sb_seed_members = sb_query_article_by_url = sb_save_article_members = None

# =====================================================
# MEMBERS IMPORT (opsional)
# =====================================================
try:
    from members_master import find_members_in_text
    _MEMBERS_ENABLED = True
except ImportError:
    _MEMBERS_ENABLED = False
    find_members_in_text = None


# =====================================================
# Logging
# =====================================================
logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
logging.getLogger("urllib3").setLevel(logging.WARNING)

console = Console()


# =====================================================
# Helper
# =====================================================
def _iso_date(value):
    if value in (None, ""):
        return None
    try:
        from dateutil import parser as dateparser
        parsed = dateparser.parse(str(value).strip())
        return parsed.isoformat(timespec="seconds") if parsed else str(value)
    except Exception:
        return str(value)


def _to_result_article(article: dict, source_name: str) -> dict:
    url = str(article.get("link") or article.get("url") or "").strip()
    summary = str(article.get("summary") or "").strip()
    content = str(article.get("content") or "").strip()
    quality = article.get("content_quality")
    if not quality:
        quality = "lengkap" if content and len(content) > len(summary) + 100 else (
            "ringkasan_saja" if content or summary else "kosong"
        )

    return {
        "judul": str(article.get("title") or "").strip(),
        "url": url,
        "tanggal": _iso_date(article.get("date")),
        "gambar": article.get("image") or None,
        "ringkasan": summary,
        "isi": content or summary,
        "sumber": urlparse(url).netloc.replace("www.", "") or source_name,
        "kualitas_isi": quality,
        "relevance_score": article.get("relevance_score", 0),
        "curation_status": article.get("curation_status", "PENDING_REVIEW"),
        "matched_keywords": article.get("matched_keywords", []),
        "categories": article.get("categories", []),
        "commissions": article.get("commissions", []),
        "factions": article.get("factions", []),
        "dapils": article.get("dapils", []),
        "sentiment": article.get("sentiment"),
        "sentiment_score": article.get("sentiment_score"),
        "members": article.get("members", []),
    }


def _write_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _save_member_relations(
    filtered_articles: list[dict], source_name: str
) -> int:
    """Simpan relasi artikel → anggota (v4 — FINAL, robust).

    Perbaikan:
    - SELALU panggil find_members_in_text dari teks artikel
    - Fallback ke article["members"] (hasil map_members) kalau kosong
    - Fallback ke DB lookup kalau members_master tidak tersedia
    - Log INFO per artikel (terlihat di CI)
    - Log WARNING kalau artikel tidak ada di DB atau 0 tersimpan
    - Return total saved
    """
    if not (_SUPABASE_ENABLED and _MEMBERS_ENABLED):
        logging.warning(
            "[MEMBER-REL] SKIP: supabase=%s, members=%s",
            _SUPABASE_ENABLED, _MEMBERS_ENABLED,
        )
        return 0

    total_saved = 0
    total_found = 0
    articles_with_members = 0
    skipped_no_member = 0

    for article in filtered_articles:
        try:
            title = (article.get("title") or "")[:60]

            # === STEP 1: find_members_in_text dari teks ===
            text = " ".join([
                article.get("title") or "",
                article.get("summary") or "",
                article.get("content") or "",
            ])
            found = find_members_in_text(text) if find_members_in_text else []

            # === STEP 2: fallback ke article["members"] (hasil map_members) ===
            if not found:
                found = article.get("members") or []

            if not found:
                skipped_no_member += 1
                continue

            total_found += len(found)
            articles_with_members += 1

            # === STEP 3: cari article_id di DB ===
            link = article.get("link") or article.get("url")
            if not link:
                logging.warning(
                    "[MEMBER-REL] skip tanpa link: %s", title,
                )
                continue

            art_row = sb_query_article_by_url(link)
            if not art_row or not art_row.get("id"):
                logging.warning(
                    "[MEMBER-REL] artikel tidak ada di DB: %s",
                    link[:60],
                )
                continue

            # === STEP 4: simpan ===
            n = sb_save_article_members(art_row["id"], found)
            total_saved += n

            if n > 0:
                logging.info(
                    "[MEMBER-REL] %s → %d/%d anggota tersimpan",
                    title, n, len(found),
                )
            else:
                logging.warning(
                    "[MEMBER-REL] %s → 0/%d tersimpan "
                    "(cek log [MEM-FK-ERR] di atas)",
                    title, len(found),
                )

        except Exception as exc:
            logging.warning(
                "[MEMBER-REL] error '%s': %s",
                (article.get("title") or "")[:50], exc,
            )

    logging.info(
        "[MEMBER-REL] %s: %d artikel dgn anggota, "
        "%d ditemukan, %d tersimpan, %d tanpa anggota",
        source_name, articles_with_members,
        total_found, total_saved, skipped_no_member,
    )
    return total_saved

# =====================================================
# MAIN
# =====================================================
def main(seed_only: bool = False, skip_supabase: bool = False):
    # === CI HEADLESS SUPPORT ===
    skip_gov = os.getenv("SKIP_GOV_SOURCES", "false").lower() in (
        "1", "true", "yes"
    )
    max_pages_override = int(os.getenv("MAX_PAGES_OVERRIDE", "0") or 0)
    is_ci = os.getenv("CI", "").lower() in ("1", "true") or bool(
        os.getenv("GITHUB_ACTIONS")
    )

    print_banner()

    console.print(
        f"[dim]Config: fetch_detail={FETCH_DETAIL_ENABLED} | "
        f"skip_gov={skip_gov} | max_pages_override={max_pages_override or 'config'} | "
        f"ci={bool(is_ci)}[/dim]"
    )

    # =====================================================
    # SEED SUPABASE
    # =====================================================
    if _SUPABASE_ENABLED and not skip_supabase:
        try:
            console.print("[cyan]🌱 Seed master data...[/cyan]")
            sb_seed_master()
            console.print("[green]✅ Siap[/green]\n")
        except Exception as exc:
            console.print(f"[yellow]⚠️ Seed gagal: {exc}[/yellow]\n")

        if _MEMBERS_ENABLED:
            try:
                console.print("[cyan]👥 Seed anggota DPRD...[/cyan]")
                mstats = sb_seed_members()
                console.print(
                    f"[green]✅ {mstats.get('upserted', 0)} anggota ter-seed[/green]\n"
                )
            except Exception as exc:
                console.print(f"[yellow]⚠️ Seed members gagal: {exc}[/yellow]\n")

    if seed_only:
        return

    use_supabase = _SUPABASE_ENABLED and not skip_supabase
    use_members = use_supabase and _MEMBERS_ENABLED

    all_results = []
    output_articles = []
    seen_urls = set()
    total_db_saved = 0
    total_member_relations = 0

    # === FILTER SUMBER (CI HEADLESS) ===
    sources_to_process = list(SOURCES)

    if skip_gov:
        _GOV_BLOCKED_NAMES = {
            "Bappeda Kuningan",
            "Pemkab Kuningan — Kategori Daerah",
            "Pemkab Kuningan — Publikasi Berita",
            "Pemkab Kuningan — Publikasi Pengumuman",
            "PPID Kuningan",
        }
        filtered_sources = []
        skipped_count = 0
        for s in sources_to_process:
            name_s = s.get("name", "")
            url_s = (s.get("url") or "").lower()
            if "DPRD Kuningan" in name_s or "dprd.kuningankab" in url_s:
                filtered_sources.append(s)
                console.print(
                    f"[dim]✅ KEEP {name_s} (DPRD accessible dari CI)[/dim]"
                )
                continue
            if name_s in _GOV_BLOCKED_NAMES:
                console.print(f"[dim]⏭️  SKIP {name_s} (block IP luar ID)[/dim]")
                skipped_count += 1
                continue
            filtered_sources.append(s)
        sources_to_process = filtered_sources
        console.print(
            f"[yellow]⏭️  SKIP_GOV_SOURCES=true → skip {skipped_count} gov source[/yellow]"
        )

    if max_pages_override > 0:
        for s in sources_to_process:
            s["max_pages"] = min(s.get("max_pages", 10), max_pages_override)
        console.print(
            f"[yellow]📄 MAX_PAGES_OVERRIDE={max_pages_override}[/yellow]"
        )

    total_sources = len(sources_to_process)
    console.print(
        f"\n[bold cyan]🔍 Scraping [yellow]{total_sources}[/yellow] sumber "
        f"(TANPA BATASAN halaman)...[/bold cyan]"
    )
    if FETCH_DETAIL_ENABLED:
        console.print("[dim]Detail fetch: AKTIF — estimasi 12-30 menit[/dim]\n")
    else:
        console.print("[dim]Detail fetch: NONAKTIF — estimasi 3-5 menit[/dim]\n")

    # =====================================================
    # LOOP SUMBER
    # =====================================================
    for i, src in enumerate(sources_to_process, 1):
        name = src.get("name", f"src_{i}")
        is_official = src.get("is_official", False)
        trust = SOURCE_TRUST.get(name, 0.7)

        console.print(
            f"\n[cyan]({i}/{total_sources})[/cyan] "
            f"[bold]{name}[/bold] [dim](trust: {trust:.2f})[/dim]"
        )

        # --- Scrape ---
        try:
            result = fetch_source(
                src,
                fetch_detail_enabled=FETCH_DETAIL_ENABLED,
                persist=False,
            )
        except Exception as exc:
            logging.exception("Scrape gagal: %s", name)
            result = {
                "source": name, "status": "error", "count": 0,
                "articles": [], "error": str(exc), "db_saved": 0,
            }

        raw = result.get("articles", [])
        if is_official:
            articles = raw[:MAX_ARTICLES_OFFICIAL] if MAX_ARTICLES_OFFICIAL else raw
        else:
            articles = raw[:MAX_ARTICLES_MEDIA] if MAX_ARTICLES_MEDIA else raw

        # --- Filter + enrich + sentiment ---
        try:
            filtered = filter_articles(
                articles,
                is_official=is_official,
                source_weight=trust,
                source_name=name,
                source_url=src.get("url", ""),
            )
            filtered = add_sentiment_to_articles(filtered)
        except Exception as exc:
            logging.exception("Filter gagal: %s", name)
            filtered = []
            result["error"] = (result.get("error") or "") + f" filter: {exc}"

        result["articles"] = articles
        result["filtered"] = filtered
        result["is_official"] = is_official
        result["trust"] = trust
        result.setdefault("source", name)
        result.setdefault("status", "ok")
        result.setdefault("count", len(raw))

        # --- Persist ke Supabase ---
        db_saved = 0
        if use_supabase and filtered:
            try:
                sb_stats = persist_batch_to_supabase(filtered, src)
                db_saved = sb_stats.get("saved", 0)
                total_db_saved += db_saved
                console.print(
                    f"    💾 DB: [cyan]{db_saved}[/cyan] saved, "
                    f"[yellow]{sb_stats.get('skipped', 0)}[/yellow] skip, "
                    f"[red]{sb_stats.get('errors', 0)}[/red] err"
                )
            except Exception as exc:
                logging.error("Persist gagal: %s: %s", name, exc)

        # --- Simpan relasi artikel → anggota ---
        member_relations_saved = 0
        if use_members and filtered:
            try:
                member_relations_saved = _save_member_relations(filtered, name)
                total_member_relations += member_relations_saved
            except Exception as exc:
                logging.error("Save article_members gagal: %s: %s", name, exc)

        if member_relations_saved > 0:
            console.print(
                f"    👥 Relasi anggota: [cyan]{member_relations_saved}[/cyan] tersimpan"
            )

        result["db_saved"] = db_saved
        result["member_relations"] = member_relations_saved
        all_results.append(result)

        # --- Checkpoint JSON per sumber ---
        source_added = 0
        for article in filtered:
            conv = _to_result_article(article, name)
            if not conv["judul"] or not conv["url"]:
                continue
            if conv["url"] in seen_urls:
                continue
            seen_urls.add(conv["url"])
            output_articles.append(conv)
            source_added += 1

        console.print(
            f"    → scraped: {len(raw)}, filter: [green]{len(filtered)}[/green], "
            f"JSON+: {source_added}, DB: {db_saved}"
            + (f", relasi: {member_relations_saved}" if member_relations_saved else "")
        )
        _write_json("hasil_dprd_kuningan.json", output_articles)

    # =====================================================
    # RINGKASAN
    # =====================================================
    console.print("\n" + "=" * 70)
    t = Table(title="📡 Ringkasan Sumber", show_lines=False, expand=True)
    t.add_column("Sumber", overflow="fold")
    t.add_column("Status", justify="center")
    t.add_column("Scraped", justify="right")
    t.add_column("Filter", justify="right", style="green")
    t.add_column("DB", justify="right", style="cyan")
    t.add_column("Relasi", justify="right", style="magenta")
    t.add_column("Error", style="red", overflow="fold")
    for r in all_results:
        st = {"ok": "✅", "partial": "⚠️", "error": "❌"}.get(r.get("status"), "?")
        t.add_row(
            r.get("source", "?")[:30], st,
            str(r.get("count", 0)),
            str(len(r.get("filtered", []))),
            str(r.get("db_saved", 0)),
            str(r.get("member_relations", 0)),
            (r.get("error") or "-")[:30],
        )
    console.print(t)

    # =====================================================
    # STATS SUPABASE
    # =====================================================
    if use_supabase:
        try:
            console.print("\n[cyan]📊 Stats DB...[/cyan]")
            db = sb_query_stats()
            bs = db.get("by_status", {})
            console.print(
                f"  AUTO: {bs.get('AUTO_PUBLISHED', 0)} | "
                f"PENDING: {bs.get('PENDING_REVIEW', 0)} | "
                f"DISCARD: {bs.get('DISCARDED', 0)}"
            )
        except Exception as exc:
            logging.debug("Stats DB gagal: %s", exc)

    # =====================================================
    # STATS LOKAL
    # =====================================================
    stats = compute_stats(all_results)
    print_stats_panel(stats)

    # =====================================================
    # EXPORT
    # =====================================================
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    json_path = f"hasil_dprd_kuningan_{stamp}.json"
    html_path = f"hasil_dprd_kuningan_{stamp}.html"
    stats_path = f"statistik_dprd_kuningan_{stamp}.json"

    _write_json(json_path, output_articles)
    _write_json("hasil_dprd_kuningan.json", output_articles)

    with open(stats_path, "w", encoding="utf-8") as f:
        json.dump(
            {
                "stats": stats,
                "sources": all_results,
                "supabase": {
                    "enabled": use_supabase,
                    "total_db_saved": total_db_saved,
                    "total_member_relations": total_member_relations,
                },
            },
            f, ensure_ascii=False, indent=2,
        )

    try:
        exported = export_html(all_results, stats, html_path)
    except Exception as exc:
        console.print(f"[yellow]⚠️ Export HTML gagal: {exc}[/yellow]")
        exported = 0

    # =====================================================
    # FINAL SUMMARY
    # =====================================================
    console.print("\n[bold green]🎉 SELESAI![/bold green]")
    console.print(f"💾 JSON: {json_path}")
    console.print(f"📊 Stats: {stats_path}")
    console.print(f"🌐 HTML: {html_path} ({exported} artikel)")
    console.print(f"📰 Total artikel unik: {len(output_articles)}")
    if use_supabase:
        console.print(
            f"🗄️ Tersimpan Supabase: [cyan]{total_db_saved}[/cyan] artikel baru"
        )
    if use_members and total_member_relations > 0:
        console.print(
            f"👥 Relasi anggota: [cyan]{total_member_relations}[/cyan] total "
            f"(dari {len(sources_to_process)} sumber)"
        )


# =====================================================
# HELPERS: CI EXIT CODE
# =====================================================
def _append_step_summary(msg: str):
    """Tulis ke $GITHUB_STEP_SUMMARY kalau ada (muncul di UI Actions)."""
    path = os.getenv("GITHUB_STEP_SUMMARY")
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(msg.rstrip() + "\n")
    except OSError:
        pass


def _find_fresh_stats_file(min_mtime: float):
    """Cari file statistik_dprd_kuningan_*.json yang dibuat SETELAH min_mtime."""
    import glob
    candidates = sorted(glob.glob("statistik_dprd_kuningan_*.json"))
    for path in reversed(candidates):
        try:
            if os.path.getmtime(path) >= min_mtime - 2:
                with open(path, encoding="utf-8") as f:
                    return path, json.load(f)
        except (OSError, json.JSONDecodeError):
            continue
    return None, None


def _evaluate_ci_exit_code(run_started_at: float) -> int:
    """Tentukan exit code CI berdasarkan hasil run.

    Return:
      0 = sukses total ATAU partial (output tetap dihasilkan)
      1 = fatal (semua sumber gagal)
    """
    path, data = _find_fresh_stats_file(run_started_at)

    if not path or not data:
        msg = (
            "> ⚠️ CI exit-code: tidak ada stats file fresh "
            "(mungkin semua sumber di-skip) → exit 0"
        )
        print(msg[2:])
        _append_step_summary(msg)
        return 0

    sources = data.get("sources", []) or []
    total = len(sources)
    if total == 0:
        msg = "> ⚠️ CI exit-code: stats kosong (0 sumber) → exit 0"
        print(msg[2:])
        _append_step_summary(msg)
        return 0

    failed = sum(
        1 for r in sources
        if r.get("status") in ("error", "exception")
    )

    if failed == total:
        msg = (
            f"> ❌ CI exit-code: SEMUA sumber gagal ({failed}/{total}) "
            f"→ exit 1 (fatal)"
        )
        print(msg[2:])
        _append_step_summary(msg)
        return 1

    if failed > 0:
        msg = (
            f"> ⚠️ CI exit-code: PARTIAL — {failed}/{total} sumber gagal, "
            f"tapi output tetap dihasilkan → exit 0 (tidak dianggap fatal)"
        )
        print(msg[2:])
        _append_step_summary(msg)
        return 0

    print(f"✅ CI exit-code: semua {total} sumber OK → exit 0")
    return 0


# =====================================================
# ENTRY POINT
# =====================================================
if __name__ == "__main__":
    seed_only = "--seed" in sys.argv
    skip_supabase = "--no-supabase" in sys.argv

    is_ci = os.getenv("CI", "").lower() in ("1", "true") or bool(
        os.getenv("GITHUB_ACTIONS")
    )

    if is_ci:
        try:
            from rich.console import Console as _C
            console = _C(force_terminal=False, no_color=True, width=200)
        except Exception:
            pass

    _run_started_at = datetime.now().timestamp()

    main(seed_only=seed_only, skip_supabase=skip_supabase)

    if is_ci:
        sys.exit(_evaluate_ci_exit_code(_run_started_at))

    sys.exit(0)