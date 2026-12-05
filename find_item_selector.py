"""find_item_selector.py — Probe selector container artikel untuk sumber PARTIAL."""
from bs4 import BeautifulSoup
from scraper import safe_get
from config import SOURCES

TARGETS = ["Inilah Kuningan", "Kabar Kuningan (PR)", "Potret Kuningan"]


def probe(src):
    print(f"\n{'='*70}\n🔍 {src['name']}\n{'='*70}")
    r = safe_get(src["url"])
    if not r:
        print("  FETCH GAGAL"); return
    soup = BeautifulSoup(r.text, "lxml")
    title_sel = src["selectors"]["title"]

    headings = soup.select(title_sel)[:3]
    for h in headings:
        print(f"\n  Heading: {h.get_text(strip=True)[:70]!r}")
        node = h
        for level in range(6):
            parent = node.parent
            if parent is None or parent.name in ("body", "html"):
                break
            node = parent
            cls = " ".join(node.get("class", [])) or "-"
            tag = node.name
            n_links = len(node.select("a[href]"))
            n_time = len(node.select("time, .date, [class*='date']"))
            n_img = len(node.select("img"))
            text_len = len(node.get_text(strip=True))
            if 1 <= n_links <= 5 and text_len < 2000:
                candidate = (
                    f"{tag}.{'.'.join(node.get('class', []))}"
                    if node.get("class") else tag
                )
                print(
                    f"    L{level+1}: <{candidate}>  links={n_links} "
                    f"time={n_time} img={n_img} text={text_len}"
                )

    print("\n  📊 Kandidat selector umum:")
    for sel in [
        "article", ".post", ".post-item", ".news-item", ".card",
        ".td_module_wrap", ".jeg_post", ".entry-card", ".item",
        ".bs-posts-sec-post", ".bs-blog-post", ".elementor-post",
        "li.item", "li.post", "div.post-item",
        "div.indeks-item", "div.hl__b-item", "div.media.media-item",
    ]:
        try:
            n = len(soup.select(sel))
            if n > 0:
                print(f"    {sel:35s} → {n} match")
        except Exception:
            pass


for src in SOURCES:
    if src["name"] in TARGETS:
        probe(src)