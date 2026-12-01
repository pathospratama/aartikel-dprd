"""Test koneksi ke Supabase & verifikasi 13 tabel + master data."""
import os
import sys
from dotenv import load_dotenv
from supabase import create_client, Client

# Load .env dari folder proyek
load_dotenv()

# Daftar 13 tabel yang harus ada
EXPECTED_TABLES = [
    "media_sources",
    "dprd_categories",
    "dprd_commissions",
    "dprd_factions",
    "dprd_dapils",
    "dprd_members",
    "news_clusters",
    "articles",
    "article_categories",
    "article_commissions",
    "article_factions",
    "article_dapils",
    "article_members",
]


def _mask(value: str, visible: int = 40) -> str:
    """Tampilkan sebagian string untuk keamanan."""
    if not value:
        return "❌ KOSONG"
    if len(value) <= visible:
        return value
    return value[:visible] + "..."


def main() -> int:
    print("=" * 70)
    print("🔍 CEK KONEKSI SUPABASE — DPRD KUNINGAN MONITOR")
    print("=" * 70)

    # ===== 1. Cek environment variables =====
    url = os.getenv("SUPABASE_URL")
    anon = os.getenv("SUPABASE_ANON_KEY")
    service = os.getenv("SUPABASE_SERVICE_KEY")

    print("\n📁 File .env:")
    print(f"   SUPABASE_URL         : {_mask(url, 50)}")
    print(f"   SUPABASE_ANON_KEY    : {_mask(anon, 40)}")
    print(f"   SUPABASE_SERVICE_KEY : {_mask(service, 40)}")

    missing = []
    if not url:
        missing.append("SUPABASE_URL")
    if not anon:
        missing.append("SUPABASE_ANON_KEY")
    if not service:
        missing.append("SUPABASE_SERVICE_KEY")

    if missing:
        print(f"\n❌ Environment variable kosong: {', '.join(missing)}")
        print("   → Buat file .env di root proyek dengan 3 variable di atas.")
        print("   → Ambil dari Supabase Dashboard → Settings → API")
        return 1

    # Validasi format URL
    if not url.startswith("https://") or not url.endswith(".supabase.co"):
        print(f"\n❌ Format SUPABASE_URL tidak valid: {url}")
        print("   Harus berbentuk: https://xxxxx.supabase.co")
        return 1

    # ===== 2. Test koneksi dengan SERVICE_KEY =====
    print("\n" + "-" * 70)
    print("🔌 [1/3] Test koneksi dengan SERVICE_KEY (backend)...")
    print("-" * 70)

    try:
        sb: Client = create_client(url, service)
        print("   ✅ Client berhasil dibuat")
    except Exception as exc:
        print(f"   ❌ GAGAL buat client: {type(exc).__name__}: {exc}")
        print("\n   Kemungkinan penyebab:")
        print("   - URL salah format")
        print("   - Service key tidak valid / expired")
        print("   - Koneksi internet terblokir")
        return 1

    # ===== 3. Cek 13 tabel ada =====
    print("\n" + "-" * 70)
    print("🔌 [2/3] Verifikasi 13 tabel di database...")
    print("-" * 70)

    tables_ok = 0
    tables_missing = []

    for table in EXPECTED_TABLES:
        try:
            res = sb.table(table).select("*").limit(1).execute()
            count = len(res.data) if res.data else 0
            print(f"   ✅ {table:25s} (sample {count} row)")
            tables_ok += 1
        except Exception as exc:
            err_msg = str(exc)[:80]
            print(f"   ❌ {table:25s} — {err_msg}")
            tables_missing.append(table)

    print(f"\n   📊 Hasil: {tables_ok}/{len(EXPECTED_TABLES)} tabel OK")

    if tables_missing:
        print(f"\n   ⚠️  Tabel yang belum ada: {', '.join(tables_missing)}")
        print("\n   🛠️  SOLUSI:")
        print("      1. Buka Supabase Dashboard → SQL Editor")
        print("      2. Copy-paste seluruh isi schema.sql")
        print("      3. Klik Run")
        print("      4. Ulangi test ini")
        return 1

    # ===== 4. Cek master data ter-seed =====
    print("\n" + "-" * 70)
    print("🔌 [3/3] Verifikasi master data (seed)...")
    print("-" * 70)

    try:
        cats = sb.table("dprd_categories").select("*").execute()
        comms = sb.table("dprd_commissions").select("*").execute()
        facs = sb.table("dprd_factions").select("*").execute()
        daps = sb.table("dprd_dapils").select("*").execute()
        members = sb.table("dprd_members").select("*").execute()

        print(f"   dprd_categories    : {len(cats.data)} rows (expected: 6)")
        print(f"   dprd_commissions   : {len(comms.data)} rows (expected: 9)")
        print(f"   dprd_factions      : {len(facs.data)} rows (expected: 9)")
        print(f"   dprd_dapils        : {len(daps.data)} rows (expected: 5)")
        print(f"   dprd_members       : {len(members.data)} rows (expected: ≥0)")

        seed_ok = (
            len(cats.data) >= 6
            and len(comms.data) >= 9
            and len(facs.data) >= 9
            and len(daps.data) >= 5
        )

        if seed_ok:
            print("\n   ✅ Master data sudah ter-seed dengan benar")
        else:
            print("\n   ⚠️  Master data BELUM lengkap")
            print("   🛠️  Jalankan: python seed.py")

    except Exception as exc:
        print(f"   ❌ Gagal verifikasi seed: {exc}")
        seed_ok = False

    # ===== 5. Cek artikel (opsional) =====
    print("\n" + "-" * 70)
    print("📰 Status artikel di database...")
    print("-" * 70)

    try:
        arts = sb.table("articles").select("id", count="exact").execute()
        total = arts.count or 0
        print(f"   Total artikel: {total}")

        if total > 0:
            # Tampilkan per status
            for status in ("AUTO_PUBLISHED", "PENDING_REVIEW",
                           "MANUAL_PUBLISHED", "DISCARDED"):
                s_res = sb.table("articles").select("id", count="exact").eq(
                    "curation_status", status
                ).execute()
                print(f"   - {status:20s} : {s_res.count or 0}")
        else:
            print("   (Masih kosong — normal sebelum scraping pertama)")
    except Exception as exc:
        print(f"   ⚠️  Tidak bisa query artikel: {exc}")

    # ===== 6. Test anon key (opsional) =====
    print("\n" + "-" * 70)
    print("🔌 Test anon key (untuk frontend)...")
    print("-" * 70)

    try:
        sb_anon = create_client(url, anon)
        res = sb_anon.table("articles").select("id").limit(1).execute()
        print(f"   ✅ ANON_KEY berfungsi (returned {len(res.data)} rows)")
    except Exception as exc:
        print(f"   ⚠️  ANON_KEY warning: {str(exc)[:100]}")

    # ===== 7. Kesimpulan =====
    print("\n" + "=" * 70)
    if tables_ok == len(EXPECTED_TABLES) and seed_ok:
        print("✅ SEMUA TEST LULUS — siap menjalankan scraping!")
        print("\n   Langkah selanjutnya:")
        print("   1. python main.py --no-supabase    (test scraping tanpa DB)")
        print("   2. python main.py                  (scraping + simpan ke Supabase)")
        print("=" * 70)
        return 0
    else:
        print("⚠️  Ada yang perlu diperbaiki. Lihat pesan di atas.")
        print("=" * 70)
        return 1


if __name__ == "__main__":
    sys.exit(main())