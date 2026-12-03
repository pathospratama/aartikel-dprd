"""Test end-to-end perbaikan member relations."""
import logging
from supabase_client import (
    get_client, save_article_members,
    diagnose_member_schema, query_articles_by_member,
)
from dimension_mapper import map_members

logging.basicConfig(level=logging.INFO)

print("=" * 70)
print("🔬 TEST MEMBERS FIX")
print("=" * 70)

# 1. Diagnosa schema
print("\n[1] Diagnosa schema...")
diag = diagnose_member_schema()
print(f"   OK: {diag['ok']}")
print(f"   Row counts: {diag.get('row_counts')}")
if diag.get("missing_columns"):
    print(f"   ⚠️ Missing: {diag['missing_columns']}")

# 2. Test map_members
print("\n[2] Test map_members...")
sample_article = {
    "title": "Ketua DPRD Kuningan Nuzul Rachdy Pimpin Paripurna",
    "content": (
        "Nuzul Rachdy memimpin rapat paripurna didampingi "
        "Hj. Rina Marlina dan anggota komisi I."
    ),
}
found = map_members(sample_article)
print(f"   Ditemukan: {len(found)} anggota")
for m in found:
    print(f"     • {m.get('full_name')} (id={m.get('member_id')})")

if not found:
    print("   ❌ map_members gagal — cek members_master & dprd_members")
    exit(1)

# 3. Test save relasi ke artikel nyata
print("\n[3] Test save ke artikel nyata...")
sb = get_client()
art = (
    sb.table("articles")
    .select("id, title, canonical_url")
    .limit(1)
    .execute()
)
if not art.data:
    print("   ⚠️ Tidak ada artikel di DB — skip test save")
else:
    art_id = art.data[0]["id"]
    art_title = art.data[0]["title"][:60]
    print(f"   Artikel: {art_title}")
    print(f"   ID: {art_id} (type={type(art_id).__name__})")

    n = save_article_members(art_id, found)
    print(f"   Tersimpan: {n} relasi")

    check = (
        sb.table("article_members")
        .select("*")
        .eq("article_id", art_id)
        .execute()
    )
    print(f"   Di DB: {len(check.data)} relasi")
    if check.data:
        for row in check.data[:3]:
            print(
                f"     • member_id={row['member_id']} "
                f"(type={type(row['member_id']).__name__})"
            )

# 4. Test query balik
print("\n[4] Test query_articles_by_member...")
if found:
    name = found[0]["full_name"]
    arts = query_articles_by_member(name, limit=10)
    print(f"   Artikel untuk '{name}': {len(arts)}")
    for a in arts[:3]:
        print(f"     • {a.get('title', '?')[:60]}")

print("\n" + "=" * 70)
print("✅ SELESAI — kalau semua angka > 0, perbaikan berhasil")
print("=" * 70)