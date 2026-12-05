"""verify_final.py — Verifikasi final setelah fix paginasi."""
from __future__ import annotations
from collections import Counter


def main():
    from supabase_client import get_client
    sb = get_client()

    def fetch_all(table, select="*", page_size=1000):
        rows = []
        offset = 0
        while True:
            chunk = sb.table(table).select(select).range(
                offset, offset + page_size - 1
            ).execute().data or []
            if not chunk:
                break
            rows.extend(chunk)
            offset += page_size
            if len(chunk) < page_size:
                break
        return rows

    def count_exact(table):
        r = sb.table(table).select("*", count="exact").limit(1).execute()
        return r.count or 0

    print("=" * 70)
    print("🔬 VERIFIKASI FINAL")
    print("=" * 70)

    total_arts = count_exact("articles")
    total_rels = count_exact("article_categories")
    total_coms = count_exact("article_commissions")
    total_mems = count_exact("article_members")

    print(f"  articles:           {total_arts}")
    print(f"  article_categories: {total_rels}")
    print(f"  article_commissions:{total_coms}")
    print(f"  article_members:    {total_mems}")
    print(f"  Avg kategori/artikel: {total_rels/total_arts:.2f}" if total_arts else "")

    # Kategori distribusi
    print("\n📊 DISTRIBUSI KATEGORI:")
    rels = fetch_all("article_categories", "category_id,is_primary")
    master = {c["id"]: c["slug"] for c in fetch_all("dprd_categories", "id,slug")}
    names = {c["slug"]: c.get("name", c["slug"]) for c in fetch_all("dprd_categories", "id,slug,name")}

    total_cnt = Counter()
    primary_cnt = Counter()
    for r in rels:
        slug = master.get(r.get("category_id"))
        if not slug:
            continue
        total_cnt[slug] += 1
        if r.get("is_primary"):
            primary_cnt[slug] += 1

    for slug, n in total_cnt.most_common():
        pct = n / total_arts * 100
        prim = primary_cnt.get(slug, 0)
        print(f"  {names.get(slug, slug):40s} {n:5d} ({pct:5.1f}%)  primary={prim}")

    # Komisi
    print("\n🏛️ DISTRIBUSI KOMISI:")
    coms = fetch_all("article_commissions", "commission_id")
    com_master = {c["id"]: c["code"] for c in fetch_all("dprd_commissions", "id,code")}
    com_cnt = Counter(com_master.get(r["commission_id"]) for r in coms)
    for code, n in com_cnt.most_common():
        print(f"  {code:20s}: {n}")

    # Sumber
    print("\n📡 DISTRIBUSI SUMBER:")
    src_cnt = Counter()
    for a in fetch_all("articles", "source_id"):
        src_cnt[a.get("source_id")] += 1
    src_master = {s["id"]: s.get("name", "?") for s in fetch_all("media_sources", "id,name")}
    for sid, n in src_cnt.most_common():
        print(f"  {src_master.get(sid, f'id={sid}'):40s}: {n}")

    print("\n" + "=" * 70)
    print("✅ VERIFIKASI SELESAI")
    print("=" * 70)


if __name__ == "__main__":
    main()