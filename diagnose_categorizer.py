"""diagnose_categorizer.py — Cek kategori di DB & modul categorizer."""
from __future__ import annotations


def check_db_categories():
    print("=" * 70)
    print("📋 KATEGORI DI DB (dprd_categories)")
    print("=" * 70)
    try:
        from supabase_client import get_client
        sb = get_client()
        cats = sb.table("dprd_categories").select(
            "id,slug,name,display_order"
        ).order("display_order").execute().data or []
        if not cats:
            print("  ⚠️  Tabel kosong — perlu seed!")
            return set()
        print(f"  {len(cats)} kategori:")
        for c in cats:
            print(f"    id={c['id']:3} | {c['slug']:30s} | {c.get('name', '?')}")
        return {c["slug"] for c in cats}
    except Exception as exc:
        print(f"  ❌ ERROR: {exc}")
        return set()


def check_categorizer_module():
    print("\n" + "=" * 70)
    print("🔍 ISI MODUL categorizer.py")
    print("=" * 70)
    try:
        import categorizer
        print(f"  File: {categorizer.__file__}")
        print(f"  Variabel publik: {[x for x in dir(categorizer) if not x.startswith('_')]}")
        print()
        for name in ["CATEGORY_KEYWORDS", "CATEGORIES", "CATEGORY_RULES",
                     "classify_article"]:
            if hasattr(categorizer, name):
                obj = getattr(categorizer, name)
                if callable(obj):
                    print(f"  ✅ {name}: function")
                else:
                    print(f"  ✅ {name}: {type(obj).__name__}, {len(obj)} item")
            else:
                print(f"  ❌ {name}: TIDAK ADA")
    except Exception as exc:
        print(f"  ❌ ERROR import: {exc}")


def check_article_categories_relations():
    print("\n" + "=" * 70)
    print("🔗 RELASI article_categories")
    print("=" * 70)
    try:
        from supabase_client import get_client
        sb = get_client()
        rel = sb.table("article_categories").select(
            "category_id"
        ).execute().data or []
        print(f"  Total relasi: {len(rel)}")
        from collections import Counter
        cnt = Counter(r.get("category_id") for r in rel)
        # Map id → slug
        cats = sb.table("dprd_categories").select("id,slug").execute().data or []
        slug_by_id = {c["id"]: c["slug"] for c in cats}
        for cid, n in cnt.most_common():
            print(f"    {slug_by_id.get(cid, f'id={cid}'):30s}: {n:4d} artikel")
    except Exception as exc:
        print(f"  ❌ ERROR: {exc}")


def check_distribution():
    print("\n" + "=" * 70)
    print("📊 DISTRIBUSI RELASI (dari preview)")
    print("=" * 70)
    try:
        from preview import fetch_stats_from_db, print_stats_panel
        stats = fetch_stats_from_db()
        print(f"  Total artikel: {stats.get('total', 0)}")
        by_cat = stats.get("by_category") or {}
        if not by_cat:
            print("  ⚠️  Tidak ada kategori terdeteksi")
        for k, v in by_cat.items():
            print(f"    {k:30s}: {v:4d}")
    except Exception as exc:
        print(f"  ❌ ERROR: {exc}")


if __name__ == "__main__":
    db_slugs = check_db_categories()
    check_categorizer_module()
    check_article_categories_relations()
    check_distribution()

    print("\n" + "=" * 70)
    print("💡 REKOMENDASI")
    print("=" * 70)
    if db_slugs:
        print(f"  Gunakan slug yang ADA di DB: {sorted(db_slugs)}")
    print("  Jika slug yang dihasilkan categorizer.py tidak ada di DB,")
    print("  → relasi FK akan gagal / di-skip oleh supabase_client.py")