#!/usr/bin/env python3
"""Healthcheck sebelum scraping: validasi env + koneksi Supabase."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Load .env sebelum import
from dotenv import load_dotenv
load_dotenv(ROOT / ".env")


def main() -> int:
    errors = []

    for key in ("SUPABASE_URL",):
        if not os.getenv(key):
            errors.append(f"Env {key} tidak di-set")

    if not (os.getenv("SUPABASE_SERVICE_KEY") or os.getenv("SUPABASE_KEY")):
        errors.append("Env SUPABASE_SERVICE_KEY / SUPABASE_KEY tidak di-set")

    if errors:
        for e in errors:
            print(f"❌ {e}")
        return 1

    # Koneksi Supabase
    try:
        from supabase_client import get_client
        sb = get_client()
        r = sb.table("articles").select("id", count="exact").limit(1).execute()
        print(f"✅ Supabase OK — articles count={r.count}")
    except Exception as exc:
        print(f"❌ Supabase koneksi gagal: {exc}")
        return 1

    # Cek tabel scrape_runs
    try:
        sb.table("scrape_runs").select("id").limit(1).execute()
        print("✅ Tabel scrape_runs OK")
    except Exception as exc:
        print(f"⚠️  Tabel scrape_runs belum ada: {exc}")
        print("   → Jalankan migration 001_scrape_runs.sql")

    # Cek kolom url_hash
    try:
        sb.table("articles").select("url_hash").limit(1).execute()
        print("✅ Kolom url_hash OK")
    except Exception as exc:
        print(f"❌ Kolom url_hash belum ada: {exc}")
        print("   → Cek schema v2.2")
        return 1

    print("\n🎉 Healthcheck PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())