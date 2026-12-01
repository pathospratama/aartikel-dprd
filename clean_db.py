"""Bersihkan database Supabase — hapus artikel, relasi, dan sources.

Master data (categories, commissions, factions, dapils) TETAP.
Members TETAP (kecuali --include-members).

Usage:
    python clean_db.py --dry-run          # preview
    python clean_db.py                    # hapus artikel + relasi + sources
    python clean_db.py --include-members  # hapus juga members
"""
import argparse
import sys

from rich.console import Console

console = Console()


def _count_rows(sb, table: str) -> int:
    """Hitung rows di tabel — return 0 kalau error."""
    try:
        r = sb.table(table).select("*", count="exact").limit(1).execute()
        return r.count or 0
    except Exception:
        return 0


def _table_exists(sb, table: str) -> bool:
    """Cek apakah tabel ada di Supabase."""
    try:
        sb.table(table).select("*").limit(1).execute()
        return True
    except Exception as exc:
        err = str(exc).lower()
        if "does not exist" in err or "relation" in err or "42p01" in err:
            return False
        return True


def _delete_all(sb, table: str) -> bool:
    """Hapus semua rows — support UUID PK dan BIGINT PK."""
    try:
        # Try UUID pattern
        sb.table(table).delete().neq(
            "id", "00000000-0000-0000-0000-000000000000"
        ).execute()
        return True
    except Exception as exc:
        err = str(exc).lower()
        # BIGINT id — coba gt(id, 0)
        if "bigint" in err or "invalid input syntax" in err:
            try:
                sb.table(table).delete().gt("id", 0).execute()
                return True
            except Exception as exc2:
                console.print(f"  ❌ {table}: {exc2}")
                return False
        elif "column" in err and "id" in err:
            # Tabel tanpa kolom `id` — misal junction table
            try:
                # Hapus berdasarkan kolom NOT NULL apa saja
                # Fallback: skip (junction akan cascade dari parent)
                console.print(f"  ⚠️  {table}: tidak ada kolom id, skip")
                return True
            except Exception as exc2:
                console.print(f"  ❌ {table}: {exc2}")
                return False
        else:
            console.print(f"  ❌ {table}: {exc}")
            return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true",
                        help="Preview tanpa hapus")
    parser.add_argument("--include-members", action="store_true",
                        help="Hapus juga tabel members")
    args = parser.parse_args()

    try:
        from supabase_client import get_client
        sb = get_client()
    except Exception as exc:
        console.print(f"[red]❌ Gagal koneksi Supabase: {exc}[/red]")
        sys.exit(1)

    # Urutan hapus: relasi dulu, lalu parent
    tables = [
        "article_members",
        "article_categories",
        "article_commissions",
        "article_factions",
        "article_dapils",
        "articles",
        "news_clusters",
        "media_sources",
    ]
    if args.include_members:
        tables.append("members")

    if args.dry_run:
        console.print("[yellow]🔍 DRY RUN — preview saja[/yellow]\n")
        for tbl in tables:
            exists = _table_exists(sb, tbl)
            if exists:
                count = _count_rows(sb, tbl)
                console.print(f"  {tbl:30s}: {count} rows")
            else:
                console.print(f"  {tbl:30s}: [dim](tabel belum ada)[/dim]")
        console.print(f"\n[dim]Jalankan tanpa --dry-run untuk hapus[/dim]")
        return

    console.print("[bold red]🗑️  Membersihkan database...[/bold red]\n")

    for tbl in tables:
        if not _table_exists(sb, tbl):
            console.print(f"  [dim]⚠️  {tbl:30s}: tabel belum ada (skip)[/dim]")
            continue
        if _delete_all(sb, tbl):
            console.print(f"  ✅ {tbl:30s}: dibersihkan")

    console.print("\n[bold green]🎉 Selesai![/bold green]")
    if not args.include_members:
        console.print("[dim]Members TETAP ada. Pakai --include-members untuk hapus.[/dim]")

    # Verifikasi
    console.print("\n[cyan]📊 Verifikasi:[/cyan]")
    for tbl in ["articles", "article_members", "media_sources", "members"]:
        if _table_exists(sb, tbl):
            count = _count_rows(sb, tbl)
            console.print(f"  {tbl:30s}: {count} rows")
        else:
            console.print(f"  {tbl:30s}: [dim](belum ada)[/dim]")


if __name__ == "__main__":
    main()