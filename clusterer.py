"""clusterer.py — Klaster berita multi-media (TF-IDF Jaccard). FIX v2.

Perubahan: pakai kolom aktual DB (canonical_url, tidak source_name —
join ke media_sources via source_id).
"""
from __future__ import annotations
import re
from collections import defaultdict

from supabase_client import get_client


def _tokenize(text: str) -> set[str]:
    text = (text or "").lower()
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    stop = {
        "yang", "dan", "di", "ke", "dari", "untuk", "pada",
        "dengan", "ini", "itu", "adalah", "akan", "juga", "tidak",
        "dalam", "oleh", "atau", "karena", "saat", "para", "kepada",
    }
    return {w for w in text.split() if len(w) > 3 and w not in stop}


def _jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def build_clusters(threshold: float = 0.45, limit: int = 500):
    """Kelompokkan artikel mirip jadi cluster. Tulis ke news_clusters."""
    sb = get_client()

    arts = (
        sb.table("articles")
        .select("id,title,canonical_url,published_at,source_id")
        .order("published_at", desc=True)
        .limit(limit)
        .execute()
        .data or []
    )
    if not arts:
        print("Tidak ada artikel"); return

    print(f"📥 {len(arts)} artikel dimuat")

    parent = {a["id"]: a["id"] for a in arts}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    tokens = {a["id"]: _tokenize(a["title"]) for a in arts}

    for i, a in enumerate(arts):
        for b in arts[i + 1:]:
            if a.get("source_id") == b.get("source_id"):
                continue
            if _jaccard(tokens[a["id"]], tokens[b["id"]]) >= threshold:
                union(a["id"], b["id"])

    groups: dict[str, list] = defaultdict(list)
    for a in arts:
        groups[find(a["id"])].append(a)

    # Hapus cluster lama
    sb.table("news_clusters").delete().neq(
        "id", "00000000-0000-0000-0000-000000000000"
    ).execute()

    inserted = 0
    for root, members in groups.items():
        if len(members) < 2:
            continue
        headline = max(members, key=lambda m: len(m.get("title") or ""))["title"]
        dates = sorted(
            m["published_at"] for m in members if m.get("published_at")
        )
        res = sb.table("news_clusters").insert({
            "cluster_headline": headline,
            "article_count": len(members),
            "first_published_at": dates[0] if dates else None,
            "last_published_at": dates[-1] if dates else None,
        }).execute()
        if res.data:
            cid = res.data[0]["id"]
            for m in members:
                sb.table("articles").update(
                    {"cluster_id": cid}
                ).eq("id", m["id"]).execute()
            inserted += 1
            print(f"  ✅ {len(members)} artikel → {headline[:60]}")

    print(f"\n✅ {inserted} klaster dibuat dari {len(arts)} artikel")


if __name__ == "__main__":
    build_clusters()