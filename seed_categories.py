"""seed_categories.py — Seed 10 kategori ke dprd_categories.

Idempotent: pakai upsert by slug.
"""
from __future__ import annotations

from supabase_client import get_client
from categorizer import list_categories_for_seed, CATEGORIES


def seed():
    sb = get_client()

    # Cek yang sudah ada
    existing = sb.table("dprd_categories").select(
        "id,slug,name"
    ).execute().data or []
    existing_slugs = {c["slug"] for c in existing}

    print(f"📋 Existing: {len(existing)} kategori")
    for c in existing:
        print(f"  ✅ {c['slug']:30s} | {c.get('name', '?')}")

    # Seed semua dari CATEGORIES
    to_seed = list_categories_for_seed()
    print(f"\n🌱 Akan seed {len(to_seed)} kategori...")

    inserted = 0
    updated = 0
    for row in to_seed:
        try:
            res = sb.table("dprd_categories").upsert(
                row, on_conflict="slug"
            ).execute()
            if res.data:
                if row["slug"] in existing_slugs:
                    updated += 1
                    print(f"  🔄 Updated: {row['slug']}")
                else:
                    inserted += 1
                    print(f"  ✅ Inserted: {row['slug']}")
        except Exception as exc:
            print(f"  ❌ {row['slug']}: {exc}")

    print(f"\n📊 Hasil: {inserted} baru, {updated} diupdate")

    # Verifikasi
    final = sb.table("dprd_categories").select(
        "id,slug,name"
    ).order("display_order").execute().data or []
    print(f"\n✅ Total di DB: {len(final)} kategori:")
    for c in final:
        print(f"  id={c['id']:3} | {c['slug']:30s} | {c.get('name', '?')}")

    # Cek slug CATEGORIES vs DB
    db_slugs = {c["slug"] for c in final}
    missing_in_db = set(CATEGORIES.keys()) - db_slugs
    if missing_in_db:
        print(f"\n⚠️  Slug di CATEGORIES tapi tidak di DB: {missing_in_db}")
        print("   → Relasi akan di-skip untuk slug ini")


if __name__ == "__main__":
    seed()