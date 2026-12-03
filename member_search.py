"""Fitur pencarian artikel/informasi berdasarkan nama anggota DPRD + staf ASN.

Usage:
    python member_search.py "Nuzul Rachdy"
    python member_search.py "Guruh Irawan"           # cari staf ASN juga
    python member_search.py "Nuzul" --google         # + Google search
    python member_search.py "Nuzul" --deep           # + Google + cache info
    python member_search.py "Nuzul" --no-google      # matikan Google
    python member_search.py "Nuzul" --refresh        # bypass cache
    python member_search.py "Nuzul" --stats
    python member_search.py --list                    # semua 55 orang
    python member_search.py --list --dewan            # hanya 50 anggota dewan
    python member_search.py --list --asn              # hanya 5 staf ASN
    python member_search.py --komisi KOMISI_1
    python member_search.py --fraksi F-PDIP
    python member_search.py --asn                     # list 5 staf ASN
    python member_search.py --mention-stats
    python member_search.py --diagnose
    python member_search.py --cache-stats             # info cache
    python member_search.py --cache-clear             # hapus cache
"""
import argparse
import sys

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

# === Members master (fallback lokal) ===
try:
    from members_master import (
        MEMBERS_MASTER, find_member_by_name,
        members_by_komisi, members_by_fraksi,
    )
    _MEMBERS_LOCAL = True
except ImportError:
    MEMBERS_MASTER = []
    find_member_by_name = lambda *a, **k: None
    members_by_komisi = lambda *a, **k: []
    members_by_fraksi = lambda *a, **k: []
    _MEMBERS_LOCAL = False

# === Google search (opsional) ===
try:
    from google_search import search_member_news, format_search_results
    _GOOGLE_ENABLED = True
except ImportError:
    _GOOGLE_ENABLED = False
    search_member_news = None
    format_search_results = None

# === Google cache (opsional) ===
try:
    from google_cache import (
        search_with_cache as _gsearch_with_cache,
        get_cached as _gget_cached,
        clear_cache as _gclear_cache,
        cache_stats as _gcache_stats,
        cleanup_expired as _gcleanup_expired,
    )
    _CACHE_ENABLED = True
except ImportError:
    _CACHE_ENABLED = False
    _gsearch_with_cache = None
    _gget_cached = None
    _gclear_cache = None
    _gcache_stats = None
    _gcleanup_expired = None

# === Supabase (opsional) ===
try:
    from supabase_client import (
        query_articles_by_member, query_member_stats,
        query_members_mention_stats, get_member_by_name,
        diagnose_member_schema,
        query_members_by_fraksi, query_members_by_komisi,
        query_all_members, query_members_asn, query_members_dewan,
    )
    _SUPABASE_ENABLED = True
except ImportError:
    _SUPABASE_ENABLED = False
    query_articles_by_member = None
    query_member_stats = None
    query_members_mention_stats = None
    diagnose_member_schema = None
    query_members_by_fraksi = None
    query_members_by_komisi = None
    query_all_members = None
    query_members_asn = None
    query_members_dewan = None
    get_member_by_name = find_member_by_name

console = Console()


# =====================================================
# HELPER
# =====================================================
def _extract_field(r: dict, field: str, default: str = "-") -> str:
    """Extract field dari row, handle semua shape PostgREST."""
    dm = r.get("dprd_members")
    if isinstance(dm, list) and dm:
        dm = dm[0] if isinstance(dm[0], dict) else None
    if isinstance(dm, dict):
        val = dm.get(field)
        if val:
            return str(val)
        if field == "fraksi":
            fac = dm.get("dprd_factions")
            if isinstance(fac, list) and fac:
                fac = fac[0] if isinstance(fac[0], dict) else None
            if isinstance(fac, dict):
                val = fac.get("short_name") or fac.get("full_name")
                if val:
                    return str(val)
    val = r.get(field)
    return str(val) if val else default


def _is_asn(m: dict) -> bool:
    """Deteksi staf ASN — robust terhadap berbagai shape data."""
    fraksi = (m.get("fraksi") or "").strip().upper()
    faction_id = m.get("faction_id")
    partai = (m.get("partai") or "").strip()

    if fraksi == "ASN":
        return True
    if not fraksi and not faction_id and not partai:
        return True
    return False


def _google_search_cached(member_name: str, jabatan: str, refresh: bool = False):
    """Google search dengan cache — fallback ke raw search jika cache off."""
    if _CACHE_ENABLED and _gsearch_with_cache and search_member_news:
        results, from_cache = _gsearch_with_cache(
            member_name,
            search_member_news,
            force_refresh=refresh,
            jabatan=jabatan,
        )
        return results, from_cache
    # Fallback: no cache
    if search_member_news:
        return search_member_news(member_name, jabatan=jabatan), False
    return [], False


# =====================================================
# PRINT FUNCTIONS
# =====================================================
def print_member_profile(member: dict):
    """Tampilkan profil anggota dewan atau staf ASN."""
    is_asn = _is_asn(member)

    if is_asn:
        lines = [
            f"[bold cyan]{member.get('full_name', '-')}[/bold cyan]",
            f"[yellow]{member.get('gelar') or '-'}[/yellow]",
            "",
            f"🏛️  Jabatan: [bold]{member.get('jabatan') or '-'}[/bold]",
            "[bold yellow]🏛️ STAF SEKRETARIAT DPRD (ASN)[/bold yellow]",
            "[dim]ASN tidak berafiliasi partai politik (UU ASN No. 5/2014)[/dim]",
        ]
        console.print(Panel(
            "\n".join(lines),
            title="👤 Profil Staf ASN",
            border_style="yellow",
        ))
        return

    lines = [
        f"[bold cyan]{member.get('full_name', '-')}[/bold cyan]",
        f"[yellow]{member.get('gelar') or '-'}[/yellow]",
        "",
        f"🏛️  Jabatan: [bold]{member.get('jabatan') or '-'}[/bold]",
    ]

    fraksi = member.get("fraksi")
    if not fraksi:
        fk = member.get("dprd_factions") or {}
        if isinstance(fk, list) and fk:
            fk = fk[0] if isinstance(fk[0], dict) else {}
        if isinstance(fk, dict):
            fraksi = fk.get("short_name") or fk.get("full_name")
    lines.append(f"🎯 Fraksi: [blue]{fraksi or '-'}[/blue]")

    partai = member.get("partai") or "-"
    lines.append(f"🏳️  Partai: [magenta]{partai}[/magenta]")

    komisi = member.get("komisi")
    if not komisi:
        cm = member.get("dprd_commissions") or {}
        if isinstance(cm, list) and cm:
            cm = cm[0] if isinstance(cm[0], dict) else {}
        if isinstance(cm, dict):
            komisi = cm.get("code")
    if komisi:
        lines.append(f"📋 Komisi: [green]{komisi}[/green]")

    if member.get("is_pimpinan"):
        lines.append("[bold red]⭐ PIMPINAN DPRD[/bold red]")

    console.print(Panel(
        "\n".join(lines),
        title="👤 Profil Anggota",
        border_style="cyan",
    ))


def print_articles(articles: list[dict], member_name: str):
    """Tampilkan list artikel yang berhubungan dengan anggota."""
    if not articles:
        console.print(
            f"[yellow]Tidak ada artikel yang menyebut '{member_name}'[/yellow]"
        )
        return

    console.print(
        f"\n[bold cyan]📰 {len(articles)} Artikel menyebut "
        f"'{member_name}'[/bold cyan]\n"
    )

    t = Table(title=f"Artikel tentang {member_name}", expand=True)
    t.add_column("#", width=3, justify="right")
    t.add_column("Tanggal", width=12)
    t.add_column("Judul", overflow="fold")
    t.add_column("Skor", width=6, justify="right", style="green")
    t.add_column("Sentimen", width=10, justify="center")
    t.add_column("Sumber", width=20)

    for i, a in enumerate(articles, 1):
        date_val = a.get("published_at") or a.get("date") or ""
        date_str = str(date_val)[:10] if date_val else "n/a"

        sent_raw = a.get("sentiment")
        if isinstance(sent_raw, dict):
            sentiment = sent_raw.get("label", "?")
        elif isinstance(sent_raw, str):
            sentiment = sent_raw
        else:
            sentiment = "?"

        sent_color = {
            "positif": "green", "positive": "green",
            "negatif": "red", "negative": "red",
            "netral": "yellow", "neutral": "yellow",
        }.get(sentiment.lower(), "white")

        src = a.get("source") or a.get("source_name") or "?"
        if isinstance(src, dict):
            src_name = src.get("name") or "?"
        else:
            src_name = str(src)

        title_clean = (a.get("title") or "-").replace("\n", " ").strip()

        t.add_row(
            str(i), date_str, title_clean[:80],
            str(a.get("relevance_score") or 0),
            f"[{sent_color}]{sentiment}[/{sent_color}]",
            src_name[:20],
        )

    console.print(t)


def print_stats(stats: dict, member: dict = None):
    """Tampilkan statistik artikel anggota."""
    if not stats or not stats.get("member"):
        console.print("[red]Statistik tidak tersedia[/red]")
        return

    member_name = stats["member"]
    if isinstance(member_name, dict):
        display_name = member_name.get("full_name", "?")
    else:
        display_name = str(member_name)

    subtitle_parts = []
    if member:
        if member.get("jabatan"):
            subtitle_parts.append(member["jabatan"])
        if member.get("fraksi"):
            subtitle_parts.append(member["fraksi"])
        elif member.get("dprd_factions"):
            fk = member["dprd_factions"]
            if isinstance(fk, list) and fk:
                fk = fk[0] if isinstance(fk[0], dict) else {}
            if isinstance(fk, dict) and fk.get("short_name"):
                subtitle_parts.append(fk["short_name"])
    subtitle = " • ".join(subtitle_parts) if subtitle_parts else ""

    console.print(Panel(
        f"[bold cyan]{display_name}[/bold cyan]\n[dim]{subtitle}[/dim]",
        title="📊 Statistik Anggota",
        border_style="cyan",
    ))

    t = Table(show_header=False, expand=True)
    t.add_column("Metrik", style="bold")
    t.add_column("Nilai", justify="right", style="green")
    t.add_row("📰 Total Artikel", str(stats.get("total", 0)))
    t.add_row("⭐ Rata-rata Skor", str(stats.get("avg_score", 0)))
    console.print(t)

    by_status = stats.get("by_status", {})
    if by_status:
        console.print("\n[bold]📈 Status Artikel:[/bold]")
        for status, count in by_status.items():
            color = {
                "AUTO_PUBLISHED": "green",
                "PENDING_REVIEW": "yellow",
                "DISCARDED": "red",
            }.get(status, "white")
            console.print(f"  • [{color}]{status}[/{color}]: {count}")

    by_cat = stats.get("by_category", {})
    if by_cat:
        console.print("\n[bold]🏷️  Kategori:[/bold]")
        for cat, count in list(by_cat.items())[:5]:
            console.print(f"  • {cat}: {count}")

    if stats.get("error"):
        console.print(f"\n[red]⚠️ Error: {stats['error']}[/red]")


def print_all_members(mode: str = "all"):
    """Tampilkan anggota (dewan + ASN) atau filter per mode."""
    rows = []

    if _SUPABASE_ENABLED and query_all_members:
        try:
            rows = query_all_members()
        except Exception as exc:
            console.print(f"[yellow]⚠️ DB lookup gagal: {exc}[/yellow]")

    if not rows and MEMBERS_MASTER:
        rows = [
            {
                "id": m.get("id"),
                "full_name": m.get("full_name"),
                "jabatan": m.get("jabatan"),
                "komisi": m.get("komisi"),
                "fraksi": m.get("fraksi"),
                "partai": m.get("partai"),
                "faction_id": m.get("faction_id"),
                "is_pimpinan": m.get("is_pimpinan"),
            }
            for m in MEMBERS_MASTER
        ]

    if not rows:
        console.print("[yellow]Tidak ada data anggota (DB & lokal kosong)[/yellow]")
        return

    if mode == "dewan":
        rows = [r for r in rows if not _is_asn(r)]
        title = f"👥 Anggota Dewan DPRD Kuningan ({len(rows)})"
        border = "cyan"
    elif mode == "asn":
        rows = [r for r in rows if _is_asn(r)]
        title = f"🏛️ Staf Sekretariat DPRD — ASN ({len(rows)})"
        border = "yellow"
    else:
        title = f"👥 Semua Anggota & Staf DPRD Kuningan ({len(rows)})"
        border = "green"

    if not rows:
        console.print(
            f"[yellow]Tidak ada data untuk mode '{mode}'[/yellow]"
        )
        return

    t = Table(title=title, expand=True, border_style=border)
    t.add_column("#", width=3, justify="right")
    t.add_column("Nama", style="cyan", overflow="fold")
    t.add_column("Jabatan", overflow="fold")
    t.add_column("Komisi", width=10)
    t.add_column("Fraksi", overflow="fold")
    t.add_column("Tipe", width=8, justify="center")

    for i, m in enumerate(rows, 1):
        is_asn = _is_asn(m)
        tipe = "[yellow]ASN[/yellow]" if is_asn else "[cyan]Dewan[/cyan]"
        fraksi = m.get("fraksi") or "-"
        if is_asn:
            fraksi = "[dim]-[/dim]"
        pimpinan = " ⭐" if m.get("is_pimpinan") else ""
        t.add_row(
            str(i),
            m.get("full_name", "?") + pimpinan,
            m.get("jabatan") or "-",
            m.get("komisi") or "-",
            fraksi,
            tipe,
        )
    console.print(t)


def print_mention_stats(rows: list[dict]):
    """Tampilkan ranking anggota paling sering disebut."""
    if not rows:
        console.print("[yellow]Belum ada data relasi artikel-anggota[/yellow]")
        return

    t = Table(title="🏆 Anggota Paling Sering Disebut", expand=True)
    t.add_column("#", width=3, justify="right")
    t.add_column("Nama", style="cyan", overflow="fold")
    t.add_column("Jabatan", overflow="fold")
    t.add_column("Fraksi", style="blue", width=12)
    t.add_column("Partai", style="magenta", overflow="fold")
    t.add_column("Jumlah Artikel", justify="right", style="green")

    for i, r in enumerate(rows, 1):
        t.add_row(
            str(i),
            _extract_field(r, "full_name", "?"),
            _extract_field(r, "jabatan"),
            _extract_field(r, "fraksi"),
            _extract_field(r, "partai"),
            str(r.get("mention_count", 0)),
        )
    console.print(t)


def print_diagnose():
    """Diagnosa schema dprd_members & article_members."""
    if not _SUPABASE_ENABLED or not diagnose_member_schema:
        console.print("[red]Diagnosa butuh Supabase[/red]")
        return

    try:
        result = diagnose_member_schema()
    except Exception as exc:
        console.print(f"[red]Diagnosa gagal: {exc}[/red]")
        return

    status = "✅ OK" if result.get("ok") else "⚠️ ADA MASALAH"
    console.print(Panel(
        f"[bold]{status}[/bold]",
        title="🔬 Diagnosa Schema",
        border_style="cyan" if result.get("ok") else "yellow",
    ))

    if result.get("missing_tables"):
        console.print(
            f"\n[red]❌ Tabel hilang:[/red] "
            f"{', '.join(result['missing_tables'])}"
        )

    if result.get("missing_columns"):
        console.print("\n[yellow]⚠️ Kolom hilang:[/yellow]")
        for table, cols in result["missing_columns"].items():
            console.print(f"  • {table}: {', '.join(cols)}")

    rc = result.get("row_counts", {})
    if rc:
        console.print("\n[cyan]📊 Row counts:[/cyan]")
        for t_name, cnt in rc.items():
            console.print(f"  • {t_name}: {cnt}")


def print_cache_stats():
    """Tampilkan info cache Google."""
    if not _CACHE_ENABLED or not _gcache_stats:
        console.print("[red]Cache tidak tersedia (google_cache.py belum ada)[/red]")
        return

    s = _gcache_stats()
    t = Table(title="🗄️ Google Cache Stats", show_header=False, expand=True)
    t.add_column("Metrik", style="bold")
    t.add_column("Nilai", justify="right", style="green")
    t.add_row("📁 Dir", s["dir"])
    t.add_row("📄 File count", str(s["file_count"]))
    t.add_row("💾 Total size", f"{s['total_bytes'] / 1024:.1f} KB")
    t.add_row("⏱️  TTL", f"{s['ttl_hours']} jam")
    t.add_row("📊 Max files", str(s["max_files"]))
    console.print(t)


# =====================================================
# FILTER HELPERS
# =====================================================
def _filter_by_komisi(komisi_arg: str) -> list[dict]:
    komisi_code = komisi_arg.upper()
    members: list[dict] = []
    if _SUPABASE_ENABLED and query_members_by_komisi:
        try:
            members = query_members_by_komisi(komisi_code)
        except Exception as exc:
            console.print(f"[yellow]⚠️ DB lookup gagal: {exc}[/yellow]")
    if not members and _MEMBERS_LOCAL:
        members = members_by_komisi(komisi_code)
    return members


def _normalize_fraksi(arg: str) -> str:
    val = (arg or "").strip().upper()
    if not val:
        return val
    if not val.startswith("F-"):
        val = f"F-{val}"
    return val


def _filter_by_fraksi(fraksi_arg: str) -> list[dict]:
    fraksi_code = _normalize_fraksi(fraksi_arg)
    members: list[dict] = []
    if _SUPABASE_ENABLED and query_members_by_fraksi:
        try:
            members = query_members_by_fraksi(fraksi_code)
        except Exception as exc:
            console.print(f"[yellow]⚠️ DB lookup gagal: {exc}[/yellow]")
    if not members and _MEMBERS_LOCAL:
        members = members_by_fraksi(fraksi_code)
    return members


# =====================================================
# MAIN
# =====================================================
def main():
    parser = argparse.ArgumentParser(
        description="Cari artikel/informasi tentang anggota DPRD Kuningan & staf ASN"
    )
    parser.add_argument(
        "name", nargs="?",
        help="Nama anggota/staf (parsial OK)",
    )
    parser.add_argument(
        "--google", action="store_true",
        help="Cari juga di Google/DuckDuckGo (pakai cache)",
    )
    parser.add_argument(
        "--deep", action="store_true",
        help="Mode deep: Google search + cache (setara --google dengan info cache)",
    )
    parser.add_argument(
        "--no-google", action="store_true",
        help="Matikan Google search (meski default ada)",
    )
    parser.add_argument(
        "--refresh", action="store_true",
        help="Bypass cache Google, paksa fetch baru",
    )
    parser.add_argument(
        "--stats", action="store_true",
        help="Tampilkan statistik lengkap",
    )
    parser.add_argument(
        "--list", action="store_true",
        help="List semua anggota (dewan + ASN). Kombinasikan dengan --dewan / --asn",
    )
    parser.add_argument(
        "--dewan", action="store_true",
        help="Filter: hanya anggota dewan",
    )
    parser.add_argument(
        "--asn", action="store_true",
        help="Filter: hanya staf ASN",
    )
    parser.add_argument(
        "--komisi", help="Filter berdasarkan komisi (KOMISI_1, dst)",
    )
    parser.add_argument(
        "--fraksi", help="Filter berdasarkan fraksi (F-PDIP, PDIP, F-GOLKAR, dll)",
    )
    parser.add_argument(
        "--mention-stats", action="store_true",
        help="Ranking anggota paling sering disebut",
    )
    parser.add_argument(
        "--diagnose", action="store_true",
        help="Diagnosa schema dprd_members & article_members",
    )
    parser.add_argument(
        "--cache-stats", action="store_true",
        help="Info cache Google",
    )
    parser.add_argument(
        "--cache-clear", action="store_true",
        help="Hapus semua cache Google",
    )
    parser.add_argument(
        "--cache-cleanup", action="store_true",
        help="Hapus cache Google yang expired",
    )
    parser.add_argument(
        "--limit", type=int, default=50,
        help="Batas artikel yang ditampilkan (default: 50)",
    )

    args = parser.parse_args()

    # Mode: cache maintenance
    if args.cache_stats:
        print_cache_stats()
        return
    if args.cache_clear:
        if _CACHE_ENABLED and _gclear_cache:
            n = _gclear_cache()
            console.print(f"[green]✅ Dihapus {n} file cache[/green]")
        else:
            console.print("[red]Cache tidak tersedia[/red]")
        return
    if args.cache_cleanup:
        if _CACHE_ENABLED and _gcleanup_expired:
            n = _gcleanup_expired()
            console.print(f"[green]✅ Dihapus {n} file cache expired[/green]")
        else:
            console.print("[red]Cache tidak tersedia[/red]")
        return

    # Mode: diagnose
    if args.diagnose:
        print_diagnose()
        return

    # Mode: list
    if args.list:
        if args.dewan:
            print_all_members("dewan")
        elif args.asn:
            print_all_members("asn")
        else:
            print_all_members("all")
        return

    # Mode: --asn standalone
    if args.asn and not args.name:
        print_all_members("asn")
        return

    # Mode: --dewan standalone
    if args.dewan and not args.name:
        print_all_members("dewan")
        return

    # Mode: mention stats
    if args.mention_stats:
        if not _SUPABASE_ENABLED:
            console.print("[red]Fitur ini butuh Supabase[/red]")
            return
        try:
            rows = query_members_mention_stats(limit=20)
        except Exception as exc:
            console.print(f"[red]Query mention stats gagal: {exc}[/red]")
            return
        print_mention_stats(rows)
        return

    # Mode: filter komisi
    if args.komisi:
        members = _filter_by_komisi(args.komisi)
        if not members:
            console.print(f"[yellow]Tidak ada anggota di {args.komisi}[/yellow]")
            return
        console.print(
            f"\n[bold cyan]{len(members)} anggota "
            f"{args.komisi.upper()}[/bold cyan]\n"
        )
        for m in members:
            fraksi = m.get("fraksi") or "-"
            console.print(
                f"  • {m.get('full_name')} ({m.get('jabatan', '-')}) "
                f"[blue]{fraksi}[/blue]"
            )
        return

    # Mode: filter fraksi
    if args.fraksi:
        fraksi_code = _normalize_fraksi(args.fraksi)
        members = _filter_by_fraksi(args.fraksi)
        if not members:
            console.print(
                f"[yellow]Tidak ada anggota di fraksi "
                f"{fraksi_code}[/yellow]"
            )
            return
        console.print(
            f"\n[bold cyan]{len(members)} anggota fraksi "
            f"{fraksi_code}[/bold cyan]\n"
        )
        for m in members:
            partai = m.get("partai") or "-"
            console.print(
                f"  • {m.get('full_name')} ({m.get('jabatan', '-')}) "
                f"[magenta]{partai}[/magenta]"
            )
        return

    # Mode: cari berdasarkan nama
    if not args.name:
        parser.print_help()
        return

    member = None
    if _SUPABASE_ENABLED and get_member_by_name:
        try:
            member = get_member_by_name(args.name)
        except Exception as exc:
            console.print(f"[yellow]⚠️ DB lookup gagal: {exc}[/yellow]")

    if not member and _MEMBERS_LOCAL:
        member = find_member_by_name(args.name)

    if not member:
        console.print(
            f"[yellow]Anggota '{args.name}' tidak ditemukan[/yellow]"
        )
        # Google fallback
        want_google = (args.google or args.deep) and not args.no_google
        if want_google and _GOOGLE_ENABLED:
            console.print("[dim]Mencoba Google search...[/dim]\n")
            results, from_cache = _google_search_cached(
                args.name, "", refresh=args.refresh,
            )
            cache_tag = " [dim](cache)[/dim]" if from_cache else ""
            console.print(Panel(
                format_search_results(results),
                title=f"🔍 Google Search: {args.name}{cache_tag}",
                border_style="blue",
            ))
        return

    print_member_profile(member)

    if args.stats:
        if _SUPABASE_ENABLED and query_member_stats:
            stats = query_member_stats(member["full_name"])
            print_stats(stats, member=member)
        else:
            console.print("[yellow]Statistik butuh Supabase[/yellow]")

    if _SUPABASE_ENABLED and query_articles_by_member:
        try:
            articles = query_articles_by_member(
                member["full_name"], limit=args.limit,
            )
        except Exception as exc:
            console.print(
                f"[red]Query artikel gagal: {exc}[/red]"
            )
            articles = []

        if not articles:
            if _is_asn(member):
                console.print(
                    f"[dim]ℹ️  0 artikel untuk staf ASN "
                    f"'{member['full_name']}' (normal — ASN jarang disebut "
                    f"di berita politik)[/dim]"
                )
            else:
                console.print(
                    f"[yellow]⚠️ 0 artikel di DB untuk "
                    f"'{member['full_name']}'.[/yellow]"
                )
                console.print(
                    "[dim]Kemungkinan: relasi article_members belum disimpan. "
                    "Jalankan: python main.py[/dim]"
                )
        else:
            print_articles(articles, member["full_name"])
    else:
        console.print("[yellow]Query artikel butuh Supabase[/yellow]")

    # === Google search (via --google / --deep) ===
    want_google = (args.google or args.deep) and not args.no_google
    if want_google and _GOOGLE_ENABLED:
        console.print(
            "\n[bold cyan]🔍 Mencari di Google/DuckDuckGo...[/bold cyan]"
        )
        results, from_cache = _google_search_cached(
            member["full_name"],
            member.get("jabatan", ""),
            refresh=args.refresh,
        )
        if from_cache:
            cache_tag = " [dim](dari cache — pakai --refresh untuk bypass)[/dim]"
        else:
            cache_tag = " [dim](fresh — disimpan ke cache)[/dim]" \
                if _CACHE_ENABLED else ""
        console.print(Panel(
            format_search_results(results),
            title=f"🔍 Google Search: {member['full_name']}{cache_tag}",
            border_style="blue",
        ))
    elif want_google and not _GOOGLE_ENABLED:
        console.print(
            "[yellow]⚠️ Google search tidak tersedia "
            "(google_search.py tidak ada)[/yellow]"
        )


if __name__ == "__main__":
    import signal
    try:
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    except (AttributeError, ValueError):
        pass

    try:
        main()
    except BrokenPipeError:
        import os
        try:
            os.close(1)
        except OSError:
            pass
        sys.exit(0)