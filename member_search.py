"""Fitur pencarian artikel/informasi berdasarkan nama anggota DPRD.

Usage:
    python member_search.py "Nuzul Rachdy"
    python member_search.py "Nuzul" --google
    python member_search.py --stats
    python member_search.py --list
    python member_search.py --komisi KOMISI_1
"""
import argparse
import json
import sys

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from members_master import (
    MEMBERS_MASTER, find_member_by_name, members_by_komisi,
    members_by_fraksi,
)
from google_search import search_member_news, format_search_results

console = Console()

# Import Supabase (opsional)
try:
    from supabase_client import (
        query_articles_by_member, query_member_stats,
        query_members_mention_stats, get_member_by_name,
    )
    _SUPABASE_ENABLED = True
except ImportError:
    _SUPABASE_ENABLED = False
    query_articles_by_member = None
    query_member_stats = None
    query_members_mention_stats = None
    get_member_by_name = find_member_by_name


# =====================================================
# PRINT FUNCTIONS
# =====================================================
def print_member_profile(member: dict):
    """Tampilkan profil anggota."""
    lines = [
        f"[bold cyan]{member['full_name']}[/bold cyan]",
        f"[yellow]{member.get('gelar', '-')}[/yellow]",
        "",
        f"🏛️  Jabatan: [bold]{member.get('jabatan', '-')}[/bold]",
        f"🎯 Fraksi: [blue]{member.get('fraksi', '-')}[/blue]",
        f"🏳️  Partai: [magenta]{member.get('partai') or '-'}[/magenta]",
    ]
    if member.get("komisi"):
        lines.append(f"📋 Komisi: [green]{member['komisi']}[/green]")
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
        console.print(f"[yellow]Tidak ada artikel yang menyebut '{member_name}'[/yellow]")
        return

    console.print(f"\n[bold cyan]📰 {len(articles)} Artikel menyebut '{member_name}'[/bold cyan]\n")

    t = Table(title=f"Artikel tentang {member_name}", expand=True)
    t.add_column("#", width=3, justify="right")
    t.add_column("Tanggal", width=12)
    t.add_column("Judul", overflow="fold")
    t.add_column("Skor", width=6, justify="right", style="green")
    t.add_column("Sentimen", width=10, justify="center")
    t.add_column("Sumber", width=20)

    for i, a in enumerate(articles, 1):
        sentiment = (a.get("sentiment") or {}).get("label", "?")
        sent_color = {
            "positif": "green", "negatif": "red", "netral": "yellow",
        }.get(sentiment, "white")

        t.add_row(
            str(i),
            a.get("date") or "n/a",
            (a.get("title") or "-")[:80],
            str(a.get("relevance_score", 0)),
            f"[{sent_color}]{sentiment}[/{sent_color}]",
            (a.get("source") or {}).get("name", "?")[:20]
            if isinstance(a.get("source"), dict)
            else str(a.get("source", "?"))[:20],
        )

    console.print(t)


def print_stats(stats: dict):
    """Tampilkan statistik artikel anggota."""
    if not stats.get("member"):
        console.print("[red]Anggota tidak ditemukan[/red]")
        return

    member = stats["member"]
    console.print(Panel(
        f"[bold cyan]{member['full_name']}[/bold cyan]\n"
        f"[dim]{member.get('jabatan', '-')} • {member.get('fraksi', '-')}[/dim]",
        title="📊 Statistik Anggota",
        border_style="cyan",
    ))

    t = Table(show_header=False, expand=True)
    t.add_column("Metrik", style="bold")
    t.add_column("Nilai", justify="right", style="green")
    t.add_row("📰 Total Artikel", str(stats.get("total_articles", 0)))
    console.print(t)

    by_status = stats.get("by_status", {})
    if by_status:
        console.print("\n[bold]📈 Status Artikel:[/bold]")
        for status, count in by_status.items():
            console.print(f"  • {status}: {count}")

    by_sent = stats.get("by_sentiment", {})
    if by_sent:
        console.print("\n[bold]💭 Sentimen:[/bold]")
        for label, count in by_sent.items():
            color = {"positif": "green", "negatif": "red", "netral": "yellow"}.get(label, "white")
            console.print(f"  • [{color}]{label}[/{color}]: {count}")

    by_cat = stats.get("by_category", {})
    if by_cat:
        console.print("\n[bold]🏷️  Kategori:[/bold]")
        for cat, count in list(by_cat.items())[:5]:
            console.print(f"  • {cat}: {count}")

    by_src = stats.get("by_source", {})
    if by_src:
        console.print("\n[bold]📡 Sumber:[/bold]")
        for src, count in list(by_src.items())[:5]:
            console.print(f"  • {src}: {count}")


def print_all_members():
    """Tampilkan semua anggota."""
    t = Table(title="👥 Daftar Anggota DPRD Kuningan", expand=True)
    t.add_column("#", width=3, justify="right")
    t.add_column("Nama", style="cyan")
    t.add_column("Jabatan", overflow="fold")
    t.add_column("Komisi", width=10)
    t.add_column("Fraksi", overflow="fold")
    t.add_column("Pimpinan", width=8, justify="center")

    for i, m in enumerate(MEMBERS_MASTER, 1):
        t.add_row(
            str(i),
            m["full_name"],
            m.get("jabatan", "-"),
            m.get("komisi") or "-",
            m.get("fraksi", "-"),
            "⭐" if m.get("is_pimpinan") else "",
        )
    console.print(t)


def print_mention_stats(rows: list[dict]):
    """Tampilkan ranking anggota paling sering disebut."""
    if not rows:
        console.print("[yellow]Belum ada data relasi artikel-anggota[/yellow]")
        return

    t = Table(title="🏆 Anggota Paling Sering Disebut", expand=True)
    t.add_column("#", width=3, justify="right")
    t.add_column("Nama", style="cyan")
    t.add_column("Jabatan", overflow="fold")
    t.add_column("Jumlah Artikel", justify="right", style="green")

    for i, r in enumerate(rows, 1):
        t.add_row(
            str(i),
            r["full_name"],
            r.get("jabatan", "-"),
            str(r.get("mention_count", 0)),
        )
    console.print(t)


# =====================================================
# MAIN
# =====================================================
def main():
    parser = argparse.ArgumentParser(
        description="Cari artikel/informasi tentang anggota DPRD Kuningan"
    )
    parser.add_argument("name", nargs="?", help="Nama anggota (parsial OK)")
    parser.add_argument("--google", action="store_true",
                        help="Cari juga di Google/DuckDuckGo")
    parser.add_argument("--stats", action="store_true",
                        help="Tampilkan statistik lengkap")
    parser.add_argument("--list", action="store_true",
                        help="List semua anggota")
    parser.add_argument("--komisi", help="Filter berdasarkan komisi (KOMISI_1, dst)")
    parser.add_argument("--fraksi", help="Filter berdasarkan fraksi")
    parser.add_argument("--mention-stats", action="store_true",
                        help="Ranking anggota paling sering disebut")
    parser.add_argument("--limit", type=int, default=50,
                        help="Batas artikel yang ditampilkan (default: 50)")

    args = parser.parse_args()

    # Mode: list semua
    if args.list:
        print_all_members()
        return

    # Mode: mention stats
    if args.mention_stats:
        if not _SUPABASE_ENABLED:
            console.print("[red]Fitur ini butuh Supabase[/red]")
            return
        rows = query_members_mention_stats(limit=20)
        print_mention_stats(rows)
        return

    # Mode: filter komisi/fraksi
    if args.komisi:
        members = members_by_komisi(args.komisi.upper())
        if not members:
            console.print(f"[yellow]Tidak ada anggota di {args.komisi}[/yellow]")
            return
        console.print(f"\n[bold cyan]{len(members)} anggota {args.komisi}[/bold cyan]\n")
        for m in members:
            print(f"  • {m['full_name']} ({m.get('jabatan', '-')})")
        return

    if args.fraksi:
        members = members_by_fraksi(args.fraksi)
        if not members:
            console.print(f"[yellow]Tidak ada anggota di fraksi {args.fraksi}[/yellow]")
            return
        console.print(f"\n[bold cyan]{len(members)} anggota {args.fraksi}[/bold cyan]\n")
        for m in members:
            print(f"  • {m['full_name']} ({m.get('jabatan', '-')})")
        return

    # Mode: cari berdasarkan nama
    if not args.name:
        parser.print_help()
        return

    # Cari anggota
    member = get_member_by_name(args.name) if _SUPABASE_ENABLED else find_member_by_name(args.name)

    if not member:
        console.print(f"[yellow]Anggota '{args.name}' tidak ditemukan di database[/yellow]")
        console.print("[dim]Mencoba Google search...[/dim]\n")
        if args.google:
            results = search_member_news(args.name)
            console.print(Panel(
                format_search_results(results),
                title=f"🔍 Google Search: {args.name}",
                border_style="blue",
            ))
        return

    # Print profil
    print_member_profile(member)

    # Print statistik
    if args.stats:
        if _SUPABASE_ENABLED:
            stats = query_member_stats(member["full_name"])
            print_stats(stats)
        else:
            console.print("[yellow]Statistik butuh Supabase[/yellow]")

    # Print artikel (dari Supabase)
    if _SUPABASE_ENABLED and query_articles_by_member:
        articles = query_articles_by_member(
            member["full_name"], limit=args.limit,
        )
        print_articles(articles, member["full_name"])
    else:
        console.print("[yellow]Query artikel butuh Supabase[/yellow]")

    # Print Google search (opsional)
    if args.google:
        console.print("\n[bold cyan]🔍 Mencari di Google/DuckDuckGo...[/bold cyan]")
        results = search_member_news(member["full_name"],
                                       jabatan=member.get("jabatan", ""))
        console.print(Panel(
            format_search_results(results),
            title=f"🔍 Google Search: {member['full_name']}",
            border_style="blue",
        ))


if __name__ == "__main__":
    main()