"""Seed master data ke Supabase: kategori, komisi, fraksi, dapil."""
import logging
import sys

from supabase_client import seed_master_data, get_client

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(message)s",
)


def main() -> int:
    print("=" * 70)
    print("🌱 SEED MASTER DATA KE SUPABASE")
    print("=" * 70)

    try:
        seed_master_data()
    except Exception as exc:
        print(f"\n❌ Seed gagal: {type(exc).__name__}: {exc}")
        return 1

    # Verifikasi hasil
    print("\n" + "-" * 70)
    print("📊 Verifikasi isi tabel master:")
    print("-" * 70)

    sb = get_client()
    try:
        cats = sb.table("dprd_categories").select("*").order("display_order").execute()
        comms = sb.table("dprd_commissions").select("*").order("code").execute()
        facs = sb.table("dprd_factions").select("*").order("short_name").execute()
        daps = sb.table("dprd_dapils").select("*").order("dapil_number").execute()

        print(f"   dprd_categories    : {len(cats.data)} rows")
        print(f"   dprd_commissions   : {len(comms.data)} rows")
        print(f"   dprd_factions      : {len(facs.data)} rows")
        print(f"   dprd_dapils        : {len(daps.data)} rows")

        print("\n📂 Kategori:")
        for c in cats.data:
            print(f"   ✓ {c['slug']:35s} {c['name']}")

        print("\n📂 Komisi/AKD:")
        for c in comms.data:
            print(f"   ✓ {c['code']:15s} {c['name']}")

        print("\n📂 Fraksi:")
        for f in facs.data:
            print(f"   ✓ {f['short_name']:15s} {f['full_name']}")

        print("\n📂 Dapil:")
        for d in daps.data:
            print(f"   ✓ Dapil {d['dapil_number']}: {d['name']}")

    except Exception as exc:
        print(f"\n⚠️  Verifikasi gagal: {exc}")

    print("\n" + "=" * 70)
    print("✅ SEED SELESAI!")
    print("=" * 70)
    return 0


if __name__ == "__main__":
    sys.exit(main())