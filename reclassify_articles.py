"""reclassify_articles.py — v4 FINAL.

Perbaikan v4 (di atas v3):
- FIX: `verify_db()` pakai paginasi + count="exact" (bukan default limit 1000)
- FIX: batch insert chunked 500 dengan retry 3x
- FIX: dedup (article_id, category_id) sebelum insert
- ADD: `--verify-only` untuk cek DB tanpa re-classify
- ADD: perbandingan distribusi classifier vs DB (deteksi mismatch)

Usage:
    python reclassify_articles.py              # dry-run (preview)
    python reclassify_articles.py --apply      # apply ke DB
    python reclassify_articles.py --verbose    # log per artikel
    python reclassify_articles.py --verify-only # hanya cek DB
"""
from __future__ import annotations

import sys
import time
from collections import Counter

from supabase_client import get_client
from categorizer import classify_article, CATEGORIES


# =====================================================
# HELPER — Paginasi
# =====================================================
def _fetch_all(
    sb,
    table: str,
    select: str = "*",
    page_size: int = 1000,
) -> list[dict]:
    """Fetch SEMUA rows dengan paginasi .range()."""
    all_rows = []
    offset = 0
    while True:
        try:
            chunk = (
                sb.table(table)
                .select(select)
                .range(offset, offset + page_size - 1)
                .execute()
                .data or []
            )
        except Exception as exc:
            print(f"[PAGINATE-ERR] {table} @ {offset}: {exc}")
            break
        if not chunk:
            break
        all_rows.extend(chunk)
        offset += page_size
        if len(chunk) < page_size:
            break
    return all_rows


def _count_exact(sb, table: str) -> int:
    """Count exact via count='exact' — tidak terpengaruh default limit."""
    try:
        r = sb.table(table).select("*", count="exact").limit(1).execute()
        return r.count or 0
    except Exception:
        return 0


# =====================================================
# INSERT — chunked dengan retry
# =====================================================
def _insert_chunked(
    sb,
    rows: list[dict],
    chunk_size: int = 500,
    max_retries: int = 3,
) -> tuple[int, int]:
    """Insert rows dalam chunk. Return (inserted, errors)."""
    if not rows:
        return 0, 0

    # Dedup (article_id, category_id)
    seen = set()
    unique = []
    for r in rows:
        key = (r["article_id"], r["category_id"])
        if key not in seen:
            seen.add(key)
            unique.append(r)

    inserted = 0
    errors = 0

    for i in range(0, len(unique), chunk_size):
        chunk = unique[i:i + chunk_size]
        attempt = 0
        success = False

        while attempt < max_retries and not success:
            try:
                sb.table("article_categories").insert(chunk).execute()
                inserted += len(chunk)
                success = True
            except Exception as exc:
                err = str(exc).lower()
                if "duplicate" in err or "unique" in err:
                    # Fallback: per-row insert
                    for r in chunk:
                        try:
                            sb.table("article_categories").insert(r).execute()
                            inserted += 1
                        except Exception:
                            pass
                    success = True
                else:
                    attempt += 1
                    if attempt < max_retries:
                        wait = 0.5 * attempt
                        print(
                            f"    ⚠️  Chunk {i//chunk_size} retry "
                            f"{attempt}/{max_retries} ({wait:.1f}s): {exc}"
                        )
                        time.sleep(wait)
                    else:
                        print(
                            f"    ❌ Chunk {i//chunk_size} failed: {exc}"
                        )
                        errors += len(chunk)

    return inserted, errors


# =====================================================
# VERIFY — paginasi + count exact
# =====================================================
def verify_db(sb) -> dict:
    """Verifikasi DB state — count exact + distribusi via paginasi."""
    print("\n🔬 Verifikasi DB...")

    total = _count_exact(sb, "article_categories")
    print(f"   Count exact: {total}")

    if total == 0:
        print("   🔴 DB KOSONG")
        return {"total": 0, "by_category": {}}

    # Fetch semua via paginasi
    rels = _fetch_all(sb, "article_categories", "category_id,is_primary")
    print(f"   Fetched via paginasi: {len(rels)}")

    cat_rows = _fetch_all(sb, "dprd_categories", "id,slug")
    cat_ids = {r["id"]: r["slug"] for r in cat_rows}

    total_cnt = Counter()
    primary_cnt = Counter()
    for r in rels:
        slug = cat_ids.get(r.get("category_id"))
        if not slug:
            continue
        total_cnt[slug] += 1
        if r.get("is_primary"):
            primary_cnt[slug] += 1

    print(f"\n   Distribusi DB:")
    for slug, n in total_cnt.most_common():
        prim = primary_cnt.get(slug, 0)
        print(f"   {slug:30s}: {n:4d} (primary={prim})")

    return {
        "total": total,
        "by_category": dict(total_cnt),
        "primary": dict(primary_cnt),
    }


# =====================================================
# MAIN
# =====================================================
def main(
    dry_run: bool = True,
    verbose: bool = False,
    verify_only: bool = False,
):
    sb = get_client()

    if verify_only:
        verify_db(sb)
        return

    # Load artikel
    arts = _fetch_all(sb, "articles", "id,title,content_clean,excerpt")
    print(f"📥 Loaded {len(arts)} artikel")

    cats = _fetch_all(sb, "dprd_categories", "id,slug")
    master = {c["slug"]: c["id"] for c in cats}
    print(f"📋 Master kategori: {len(master)}")

    if not master:
        print("❌ Tidak ada kategori di DB! Jalankan seed_categories.py dulu.")
        sys.exit(1)

    missing = set(CATEGORIES.keys()) - set(master.keys())
    if missing:
        print(f"⚠️  Slug di CATEGORIES tidak ada di DB (skip): {missing}")

    # Clear
    if not dry_run:
        print("\n🗑️  Clearing article_categories...")
        before = _count_exact(sb, "article_categories")
        print(f"   Sebelum: {before}")

        try:
            sb.table("article_categories").delete().neq(
                "article_id", "00000000-0000-0000-0000-000000000000"
            ).execute()
            after = _count_exact(sb, "article_categories")
            print(f"   Sesudah: {after} (harus 0)")

            if after > 0:
                print(f"   ⚠️  Masih ada {after} — delete gagal!")
                print("   → Kemungkinan article_categories adalah VIEW")
                print("   → Cek: SELECT table_type FROM information_schema.tables "
                      "WHERE table_name='article_categories';")
                return
            print("   ✅ Clear OK")
        except Exception as exc:
            print(f"   ❌ Clear error: {exc}")
            return

    # Classify
    print(f"\n🔍 Classifying {len(arts)} artikel...")
    cat_counter = Counter()
    total_inserted = 0
    total_errors = 0
    no_match = 0
    start = time.time()

    for i, a in enumerate(arts, 1):
        try:
            result = classify_article({
                "title": a.get("title") or "",
                "content_clean": a.get("content_clean") or a.get("excerpt") or "",
            })

            if not result:
                no_match += 1
                continue

            rows = []
            seen_slugs = set()
            for c in result:
                slug = c.get("slug")
                if not slug or slug in seen_slugs or slug not in master:
                    continue
                seen_slugs.add(slug)
                rows.append({
                    "article_id": a["id"],
                    "category_id": master[slug],
                    "is_primary": c.get("is_primary", False),
                    "category_score": c.get("score", 0),
                })
                cat_counter[slug] += 1

            if not rows:
                continue

            if not dry_run:
                ins, err = _insert_chunked(sb, rows, chunk_size=500)
                total_inserted += ins
                total_errors += err
            else:
                total_inserted += len(rows)

            if verbose and i <= 10:
                print(
                    f"  [{i}] {(a.get('title') or '')[:50]}: "
                    f"{len(rows)} kategori"
                )

        except Exception as exc:
            total_errors += 1
            if total_errors <= 5:
                print(f"  ❌ {(a.get('title') or '')[:50]}: {exc}")

        if i % 100 == 0:
            elapsed = time.time() - start
            print(
                f"  {i}/{len(arts)} — {elapsed:.1f}s — "
                f"inserted={total_inserted}"
            )

    elapsed = time.time() - start
    print(f"\n✅ Done in {elapsed:.1f}s")
    print(f"   Inserted: {total_inserted}")
    print(f"   Errors: {total_errors}")
    print(f"   No match: {no_match}")

    print(f"\n📊 Distribusi classifier:")
    for slug, n in cat_counter.most_common():
        pct = n / len(arts) * 100
        print(f"   {slug:30s}: {n:4d} ({pct:.1f}%)")

    if dry_run:
        print("\n🔍 DRY RUN — jalankan dengan --apply untuk simpan")
        return

    # Verifikasi final
    result = verify_db(sb)

    print(f"\n📊 PERBANDINGAN:")
    print(f"   Inserted:       {total_inserted}")
    print(f"   Count exact DB: {result['total']}")
    diff = result["total"] - total_inserted
    if abs(diff) <= 50:
        print(f"   ✅ Match (diff={diff})")
    else:
        print(f"   🔴 MISMATCH (diff={diff})!")
        print("   → Kemungkinan artikel_categories adalah VIEW")
        print("   → Atau RLS/trigger memblokir insert")


if __name__ == "__main__":
    if "--verify-only" in sys.argv:
        main(verify_only=True)
    else:
        main(
            dry_run="--apply" not in sys.argv,
            verbose="--verbose" in sys.argv,
        )