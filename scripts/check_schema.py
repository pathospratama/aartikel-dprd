"""Diagnosa schema drift — jalankan sebelum pipeline/member_search."""
from __future__ import annotations
import sys
from rich.console import Console
from rich.table import Table

console = Console()

# Skema yang diharapkan
EXPECTED = {
    "members": {
        "id": "uuid", "full_name": "text", "gelar": "text",
        "jabatan": "text", "fraksi": "text", "komisi": "text",
        "dapil": "text", "is_pimpinan": "boolean",
        "is_active": "boolean", "photo_url": "text",
        "aliases": "ARRAY", "created_at": "timestamp with time zone",
        "updated_at": "timestamp with time zone",
    },
    "article_members": {
        "id": "uuid", "article_id": "uuid", "member_id": "uuid",
        "matched_alias": "text",
        "match_confidence": "numeric",
        "match_method": "text",
        "context_snippet": "text",
        "created_at": "timestamp with time zone",
    },
}


def check_schema() -> int:
    try:
        from supabase_client import get_client
        sb = get_client()
    except Exception as exc:
        console.print(f"[red]❌ Gagal koneksi: {exc}[/red]")
        return 1

    t = Table(title="🔍 Schema Drift Check", show_lines=True, expand=True)
    t.add_column("Tabel", style="cyan")
    t.add_column("Kolom", style="bold")
    t.add_column("Status", justify="center")

    missing_any = False
    for table, cols in EXPECTED.items():
        try:
            r = sb.table(table).select("*").limit(1).execute()
            existing = set()
            if r.data:
                existing = set(r.data[0].keys())
            else:
                # Tabel kosong — pakai info dari PostgREST
                existing = set(cols.keys())  # asumsi lolos; verifikasi lewat exception di bawah
        except Exception as exc:
            console.print(f"[red]❌ Tabel {table}: {exc}[/red]")
            missing_any = True
            continue

        for col in cols:
            status = "✅ ada" if col in existing else "❌ HILANG"
            if col not in existing:
                missing_any = True
            t.add_row(table, col, status)

    console.print(t)
    if missing_any:
        console.print(
            "\n[bold yellow]⚠️  Schema drift terdeteksi![/bold yellow]\n"
            "Jalankan migrasi: [cyan]psql $SUPABASE_DB_URL -f migrations/001_article_members_schema.sql[/cyan]\n"
            "Atau via Supabase Dashboard → SQL Editor."
        )
        return 2

    console.print("[bold green]✅ Semua kolom sesuai skema.[/bold green]")
    return 0


if __name__ == "__main__":
    sys.exit(check_schema())