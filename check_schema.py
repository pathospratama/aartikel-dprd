"""check_schema.py — Cek skema aktual DB & distribusi skor."""
from __future__ import annotations
from collections import Counter
from supabase_client import get_client


def check_articles_schema():
    sb = get_client()
    r = sb.table("articles").select("*").limit(1).execute()
    if not r.data:
        print("⚠️  Tabel articles kosong"); return
    print("=" * 70)
    print("📋 KOLOM AKTUAL DI TABEL articles")
    print("=" * 70)
    for k, v in r.data[0].items():
        t = type(v).__name__
        sample = str(v)[:60] if v is not None else "NULL"
        print(f"  {k:30s} ({t:10s}) = {sample}")


def check_score_distribution():
    sb = get_client()
    data = sb.table("articles").select(
        "relevance_score,curation_status"
    ).execute().data or []
    print("\n" + "=" * 70)
    print(f"📊 DISTRIBUSI SKOR ({len(data)} artikel)")
    print("=" * 70)

    buckets = Counter()
    status = Counter()
    for a in data:
        s = float(a.get("relevance_score") or 0)
        b = ("100" if s >= 100 else "90-99" if s >= 90 else
             "80-89" if s >= 80 else "60-79" if s >= 60 else
             "40-59" if s >= 40 else "<40")
        buckets[b] += 1
        status[a.get("curation_status") or "UNKNOWN"] += 1

    for k in ["100", "90-99", "80-89", "60-79", "40-59", "<40"]:
        print(f"  {k:8s}: {buckets.get(k, 0):4d}")
    print("\n  Status kurasi:")
    for k, v in status.most_common():
        print(f"    {k:20s}: {v:4d}")


def check_sources():
    sb = get_client()
    print("\n" + "=" * 70)
    print("📡 DISTRIBUSI SUMBER")
    print("=" * 70)
    arts = sb.table("articles").select("source_id").execute().data or []
    cnt = Counter(a.get("source_id") for a in arts)
    srcs = sb.table("media_sources").select("id,name,tier").execute().data or []
    name_by_id = {s["id"]: s.get("name") or "?" for s in srcs}
    for sid, n in cnt.most_common():
        # FIX: sid adalah int, gunakan {sid:>3} bukan {sid:3s}
        name = name_by_id.get(sid, "?")
        print(f"  id={sid:>3} | {str(name)[:40]:40s} | {n:4d} artikel")


def check_members():
    sb = get_client()
    print("\n" + "=" * 70)
    print("👥 MEMBERS & RELASI")
    print("=" * 70)
    try:
        mem = sb.table("dprd_members").select("id").execute().data or []
        print(f"  dprd_members: {len(mem)}")
    except Exception as exc:
        print(f"  dprd_members: ERROR {exc}")
    try:
        rel = sb.table("article_members").select("article_id").execute().data or []
        print(f"  article_members: {len(rel)} relasi")
    except Exception as exc:
        print(f"  article_members: ERROR {exc}")


def check_clusters():
    sb = get_client()
    print("\n" + "=" * 70)
    print("🗞️  CLUSTERS")
    print("=" * 70)
    try:
        c = sb.table("news_clusters").select("id,article_count,cluster_headline").execute().data or []
        print(f"  news_clusters: {len(c)} cluster")
        for cl in c[:5]:
            print(f"    • {cl.get('article_count', 0)} artikel: {(cl.get('cluster_headline') or '')[:60]}")
    except Exception as exc:
        print(f"  news_clusters: ERROR {exc}")


if __name__ == "__main__":
    check_articles_schema()
    check_score_distribution()
    check_sources()
    check_members()
    check_clusters()