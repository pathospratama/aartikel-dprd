"""Diagnose: kenapa sumber gagal? Cek HTML aktual vs selector."""
import logging
from bs4 import BeautifulSoup
from config import SOURCES
from scraper import safe_get, _listing_diagnostic

logging.basicConfig(level=logging.WARNING)


def diagnose_source(src: dict) -> dict:
    name = src.get("name", "?")
    url = src.get("url", "")
    selectors = src.get("selectors", {})

    result = {
        "name": name,
        "url": url,
        "status": "unknown",
        "bytes": 0,
        "items_found": 0,
        "articles_found": 0,
        "links_found": 0,
        "title_sample": "",
        "note": "",
    }

    resp = safe_get(url)
    if resp is None:
        result["status"] = "FETCH_FAIL"
        result["note"] = "HTTP gagal / DNS / challenge"
        return result

    html = resp.text
    result["bytes"] = len(html)

    soup = BeautifulSoup(html, "lxml")
    result["title_sample"] = (soup.title.get_text(strip=True) if soup.title else "")[:80]

    # Cek selector item
    item_sel = selectors.get("item", "article")
    try:
        items = soup.select(item_sel)
        result["items_found"] = len(items)
    except Exception:
        result["items_found"] = -1

    # Cek selector title
    title_sel = selectors.get("title", "h1, h2, h3, h4")
    try:
        titles = soup.select(title_sel)
        result["articles_found"] = len(titles)
    except Exception:
        result["articles_found"] = -1

    # Cek anchor
    result["links_found"] = len(soup.select("a[href]"))

    # Tentukan status
    if result["items_found"] > 0 and result["articles_found"] > 0:
        result["status"] = "OK"
    elif result["articles_found"] > 0:
        result["status"] = "PARTIAL"  # item selector salah, title OK
        result["note"] = "Item selector tidak match, tapi title OK"
    elif result["links_found"] > 30:
        result["status"] = "SELECTOR_FAIL"
        result["note"] = "HTML ada link, tapi selector item/title tidak match"
    else:
        result["status"] = "CHALLENGE"
        result["note"] = "Kemungkinan halaman challenge/kosong"

    return result


def main():
    print("=" * 100)
    print("🔍 DIAGNOSE SELECTOR SEMUA SUMBER")
    print("=" * 100)
    print()

    results = []
    for i, src in enumerate(SOURCES, 1):
        name = src.get("name", f"src_{i}")[:30]
        print(f"({i}/{len(SOURCES)}) {name}...", end=" ", flush=True)
        r = diagnose_source(src)
        results.append(r)
        print(r["status"])

    print()
    print("=" * 100)
    print("📊 RINGKASAN")
    print("=" * 100)

    for r in results:
        status_icon = {
            "OK": "✅",
            "PARTIAL": "⚠️",
            "SELECTOR_FAIL": "🔴",
            "CHALLENGE": "🚫",
            "FETCH_FAIL": "❌",
        }.get(r["status"], "?")

        print(f"\n{status_icon} {r['name']}")
        print(f"   URL: {r['url'][:80]}")
        print(f"   Bytes: {r['bytes']:,}")
        print(f"   Title: {r['title_sample']}")
        print(f"   Item selector: {r['items_found']} match")
        print(f"   Title selector: {r['articles_found']} match")
        print(f"   Total links: {r['links_found']}")
        if r["note"]:
            print(f"   Note: {r['note']}")

    # Hitung
    ok = sum(1 for r in results if r["status"] == "OK")
    partial = sum(1 for r in results if r["status"] == "PARTIAL")
    sel_fail = sum(1 for r in results if r["status"] == "SELECTOR_FAIL")
    challenge = sum(1 for r in results if r["status"] == "CHALLENGE")
    fetch_fail = sum(1 for r in results if r["status"] == "FETCH_FAIL")

    print()
    print("=" * 100)
    print(f"Total: {len(results)}")
    print(f"✅ OK         : {ok}")
    print(f"⚠️  PARTIAL    : {partial}")
    print(f"🔴 SELECTOR_FAIL: {sel_fail}  ← FIX: update selector")
    print(f"🚫 CHALLENGE  : {challenge}  ← BLOCKED: skip atau pakai cookies")
    print(f"❌ FETCH_FAIL : {fetch_fail}  ← site down/block")


if __name__ == "__main__":
    main()