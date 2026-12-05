"""cleanup_sports.py — Hapus artikel olahraga/hiburan/seremonial dari DB."""
from __future__ import annotations
import re
from supabase_client import get_client

SPORTS_STRICT = re.compile(
    r"\b(voli|futsal|sepak\s*bola|sepakbola|persib|persija|persebaya|"
    r"liga|kejurnas|kejuaraan|runner[\s-]?up|juara|turnamen|"
    r"motogp|pembalap|sirkuit|kualifikasi|piala|medali|atlet|"
    r"bola\s*voli|bola\s*kaki|basket|bulu\s*tangkis|renang|"
    r"porprov|pon|sea\s*games|olimpiade|asian\s*games)\b",
    re.I,
)
ENTERTAINMENT_STRICT = re.compile(
    r"\b(artis|selebritis|sinetron|dangdut|konser|panggung\s*hiburan|"
    r"film|bioskop|teater|drama|pagelaran\s*seni|festival\s*musik)\b",
    re.I,
)
SEREMONIAL_STRICT = re.compile(
    r"\b(pisah\s*sambut|pesta\s*dadung|istighosah|karangan\s*bunga|"
    r"kunjungan\s*siswa|kunjungan\s*ra|wisuda|pawai|arak-arakan)\b",
    re.I,
)
LEGISLATIVE_CONTEXT = re.compile(
    r"\b(dprd|dewan|komisi|banggar|bapemperda|raperda|perda|apbd|"
    r"paripurna|pansus|fraksi|aspirasi|reses|legislasi|pengawasan|"
    r"anggaran|rapat|rdp|audiensi|sidang)\b",
    re.I,
)


def should_delete(title: str, content: str) -> tuple[bool, str]:
    """Return (should_delete, reason)."""
    text = (title + " " + content).lower()
    title_low = title.lower()

    if SPORTS_STRICT.search(title_low):
        if not LEGISLATIVE_CONTEXT.search(text):
            return True, "SPORTS"
        if not re.search(
            r"\b(apbd|raperda|perda|anggaran|bonus|hadiah|insentif)\b",
            text, re.I,
        ):
            return True, "SPORTS_WITH_LEGIS"

    if ENTERTAINMENT_STRICT.search(title_low) and not LEGISLATIVE_CONTEXT.search(text):
        return True, "ENTERTAINMENT"

    if SEREMONIAL_STRICT.search(title_low) and not LEGISLATIVE_CONTEXT.search(text):
        return True, "SEREMONIAL"

    return False, ""


def main(dry_run: bool = True):
    sb = get_client()
    arts = sb.table("articles").select(
        "id,title,content_clean"
    ).execute().data or []

    print(f"Memindai {len(arts)} artikel...\n")

    to_delete = []
    for a in arts:
        title = a.get("title") or ""
        content = a.get("content_clean") or ""
        should, reason = should_delete(title, content)
        if should:
            to_delete.append({"id": a["id"], "title": title, "reason": reason})

    print(f"📋 Akan dihapus: {len(to_delete)} artikel")
    for d in to_delete[:30]:
        print(f"  [{d['reason']:20s}] {d['title'][:70]}")
    if len(to_delete) > 30:
        print(f"  ... dan {len(to_delete) - 30} lainnya")

    if dry_run:
        print(f"\n🔍 DRY RUN — jalankan dengan --apply untuk hapus")
        return

    print(f"\n🗑️  Menghapus {len(to_delete)} artikel...")
    deleted = 0
    errors = 0
    for d in to_delete:
        try:
            sb.table("article_members").delete().eq("article_id", d["id"]).execute()
            sb.table("article_categories").delete().eq("article_id", d["id"]).execute()
            sb.table("article_commissions").delete().eq("article_id", d["id"]).execute()
            sb.table("article_factions").delete().eq("article_id", d["id"]).execute()
            sb.table("article_dapils").delete().eq("article_id", d["id"]).execute()
            sb.table("articles").delete().eq("id", d["id"]).execute()
            deleted += 1
        except Exception as exc:
            errors += 1
            print(f"  ❌ {d['title'][:50]}: {exc}")

    print(f"\n✅ Dihapus: {deleted} | ❌ Error: {errors}")


if __name__ == "__main__":
    import sys
    main(dry_run="--apply" not in sys.argv)