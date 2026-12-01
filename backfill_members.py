"""Backfill article_members — extract nama anggota dari artikel yang sudah ada di Supabase.

Usage:
    python backfill_members.py                # proses semua artikel
    python backfill_members.py --limit 100    # proses 100 artikel terbaru
    python backfill_members.py --reset        # hapus semua relasi dulu, lalu rebuild
"""
import argparse
import logging
import sys

from rich.console import Console
from rich.progress import (
    Progress, SpinnerColumn, TextColumn,
    BarColumn, TaskProgressColumn, TimeElapsedColumn,
)

logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(message)s")
console = Console()

from members_master import find_members_in_text
from supabase_client import get_client, save_article_members


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0,
                        help="Batas artikel (0 = semua)")
    parser.add_argument("--reset", action="store_true",
                        help="Hapus semua relasi dulu, lalu rebuild")
    parser.add_argument("--offset", type=int, default=0)
    args = parser.parse_args()

    sb = get_client()

    # Reset kalau diminta
    if args.reset:
        console.print("[yellow]🗑️  Reset article_members...[/yellow]")
        try:
            # Delete semua
            sb.table("article_members").delete().neq(
                "article_id", "00000000-0000-0000-0000-000000000000"
            ).execute()
            console.print("[green]✅ Reset selesai[/green]")
        except Exception as exc:
            console.print(f"[red]Reset gagal: {exc}[/red]")
            return

    # Fetch artikel (paginated)
    page_size = 500
    offset = args.offset
    total_processed = 0
    total_with_members = 0
    total_relations = 0
    total_articles = None

    # Hitung total
    try:
        r = sb.table("articles").select("id", count="exact").execute()
        total_articles = r.count or 0
        console.print(f"[cyan]📚 Total artikel di DB: {total_articles}[/cyan]\n")
    except Exception:
        total_articles = 0

    limit = args.limit if args.limit > 0 else total_articles

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TaskProgressColumn(),
        TimeElapsedColumn(),
    ) as progress:
        task = progress.add_task("Backfilling...", total=limit)

        while offset < limit:
            batch_limit = min(page_size, limit - offset)
            try:
                res = (
                    sb.table("articles")
                    .select("id, title, content_clean, excerpt")
                    .order("published_at", desc=True)
                    .range(offset, offset + batch_limit - 1)
                    .execute()
                )
            except Exception as exc:
                console.print(f"[red]Fetch gagal: {exc}[/red]")
                break

            articles = res.data or []
            if not articles:
                break

            for art in articles:
                text = " ".join([
                    art.get("title") or "",
                    art.get("excerpt") or "",
                    art.get("content_clean") or "",
                ])
                members_found = find_members_in_text(text)
                if members_found:
                    n = save_article_members(art["id"], members_found)
                    total_relations += n
                    if n > 0:
                        total_with_members += 1
                total_processed += 1
                progress.update(task, advance=1)

            offset += len(articles)
            if len(articles) < batch_limit:
                break

    console.print(f"\n[bold green]🎉 Selesai![/bold green]")
    console.print(f"  📄 Artikel diproses: [cyan]{total_processed}[/cyan]")
    console.print(f"  👥 Artikel dengan anggota: [cyan]{total_with_members}[/cyan]")
    console.print(f"  🔗 Relasi tersimpan: [cyan]{total_relations}[/cyan]")
    console.print()


if __name__ == "__main__":
    main()