#!/usr/bin/env python3
"""
Post-Scrape Thumbnail Enricher
Mengecek artikel baru yang masuk setelah proses scraping dan mengisi kolom `thumbnail_url`
jika masih kosong (NULL atau string kosong) menggunakan og:image, twitter:image, JSON-LD,
dan fallback tag <img> artikel.
"""

import json
import os
import re
import ssl
import sys
from datetime import datetime, timedelta, timezone
from html import unescape
from urllib.parse import quote, urljoin, urlsplit, urlunsplit
from urllib.request import Request, urlopen

SUPABASE_URL = os.getenv("SUPABASE_URL", "https://iwqvlyuzfmodtdislxdg.supabase.co").strip()
SUPABASE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
LOOKBACK_HOURS = int(os.getenv("THUMBNAIL_LOOKBACK_HOURS", "48"))
MAX_BATCH = int(os.getenv("THUMBNAIL_MAX_BATCH", "150"))

SB_HEADERS = {
    "apikey": SUPABASE_KEY,
    "Authorization": f"Bearer {SUPABASE_KEY}",
    "Content-Type": "application/json",
    "Prefer": "return=minimal",
}

WEB_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "id-ID,id;q=0.9,en-US;q=0.8,en;q=0.7",
}

SSL_CTX = ssl.create_default_context()
SSL_CTX.check_hostname = False
SSL_CTX.verify_mode = ssl.CERT_NONE

IMAGE_PATTERNS = [
    # 1. OpenGraph & Twitter Card
    re.compile(r'<meta[^>]+property=["\']og:image(?::secure_url)?["\'][^>]+content=["\']([^"\']+)["\']', re.I),
    re.compile(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image(?::secure_url)?["\']', re.I),
    re.compile(r'<meta[^>]+name=["\']twitter:image(?::src)?["\'][^>]+content=["\']([^"\']+)["\']', re.I),
    re.compile(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+name=["\']twitter:image(?::src)?["\']', re.I),
    re.compile(r'<link[^>]+rel=["\']image_src["\'][^>]+href=["\']([^"\']+)["\']', re.I),
    # 2. JSON-LD Schema.org
    re.compile(r'"image"\s*:\s*\{\s*"@type"\s*:\s*"ImageObject"\s*,\s*"url"\s*:\s*"([^"]+)"', re.I),
    re.compile(r'"image"\s*:\s*\[\s*"([^"]+)"', re.I),
    re.compile(r'"image"\s*:\s*"(https?://[^"]+)"', re.I),
    # 3. Fallback tag <img> / lazy-load
    re.compile(
        r'<img[^>]+(?:src|data-src|data-original|data-lazy-src)=["\'](https?://[^"\']+(?:\.jpg|\.jpeg|\.png|\.webp)[^"\']*)["\']',
        re.I,
    ),
]

SKIP_IMG_KEYWORDS = (
    "logo",
    "icon",
    "favicon",
    "avatar",
    "spinner",
    "pixel",
    "ads",
    "banner-iklan",
    "placeholder",
    "default-thumb",
)


def encode_iri(url: str) -> str:
    parts = urlsplit(url.strip())
    return urlunsplit(
        (
            parts.scheme,
            parts.netloc,
            quote(parts.path, safe="/:@!$&'()*+,;=-._~"),
            quote(parts.query, safe="=&?:@!$'()*+,;/-._~"),
            parts.fragment,
        )
    )


def extract_image_from_url(page_url: str) -> str | None:
    try:
        safe_url = encode_iri(page_url)
        req = Request(safe_url, headers=WEB_HEADERS)
        with urlopen(req, timeout=20, context=SSL_CTX) as resp:
            final_url = resp.geturl()
            html = resp.read().decode("utf-8", errors="ignore")

        for pattern in IMAGE_PATTERNS:
            for match in pattern.finditer(html):
                raw = unescape(match.group(1)).replace("\\/", "/").strip()
                if not raw or raw.startswith("data:"):
                    continue
                if any(bad in raw.lower() for bad in SKIP_IMG_KEYWORDS):
                    continue
                abs_url = urljoin(final_url, raw)
                if abs_url.startswith("http://"):
                    abs_url = "https://" + abs_url[7:]
                if abs_url.startswith("https://"):
                    return abs_url
    except Exception as exc:
        print(f"   [WARN] Gagal mengambil HTML ({page_url}): {exc}")
    return None


def fetch_recent_articles_without_thumbnail() -> list[dict]:
    cutoff_iso = (datetime.now(timezone.utc) - timedelta(hours=LOOKBACK_HOURS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    query_url = (
        f"{SUPABASE_URL}/rest/v1/articles"
        "?select=id,title,canonical_url,thumbnail_url,published_at,curation_status"
        "&curation_status=neq.DISCARDED"
        "&or=(thumbnail_url.is.null,thumbnail_url.eq.)"
        f"&published_at=gte.{quote(cutoff_iso)}"
        "&order=published_at.desc"
        f"&limit={MAX_BATCH}"
    )
    req = Request(query_url, headers=SB_HEADERS)
    with urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def patch_article_thumbnail(article_id: str, thumbnail_url: str) -> bool:
    patch_url = f"{SUPABASE_URL}/rest/v1/articles?id=eq.{article_id}"
    payload = json.dumps({"thumbnail_url": thumbnail_url}).encode("utf-8")
    req = Request(patch_url, data=payload, headers=SB_HEADERS, method="PATCH")
    try:
        with urlopen(req, timeout=20) as resp:
            return resp.status in (200, 204)
    except Exception as exc:
        print(f"   [ERROR] Gagal update Supabase untuk ID {article_id}: {exc}")
        return False


def main() -> int:
    if not SUPABASE_KEY:
        print("[ERROR] Environment variable SUPABASE_SERVICE_ROLE_KEY belum diatur.", file=sys.stderr)
        return 1

    print(f"=== Post-Scrape Thumbnail Check (Lookback: {LOOKBACK_HOURS} jam terakhir) ===")
    articles = fetch_recent_articles_without_thumbnail()
    total = len(articles)
    print(f"Ditemukan {total} artikel baru tanpa gambar.\n")

    if total == 0:
        print("Semua artikel baru sudah memiliki gambar. Selesai.")
        return 0

    updated = 0
    skipped = 0

    for idx, art in enumerate(articles, 1):
        art_id = art.get("id")
        link = art.get("canonical_url")
        title = (art.get("title") or "").strip()[:65]

        if not art_id or not link:
            skipped += 1
            continue

        print(f"[{idx}/{total}] Cek gambar: {title}...")
        img_url = extract_image_from_url(link)

        if img_url and patch_article_thumbnail(art_id, img_url):
            updated += 1
            print(f"   -> TERISI: {img_url[:85]}")
        else:
            skipped += 1
            print("   -> Belum tersedia / terblokir proteksi portal")

    print("\n=== Ringkasan Pengecekan Gambar ===")
    print(f"Total diperiksa : {total}")
    print(f"Berhasil diisi  : {updated}")
    print(f"Tidak tersedia  : {skipped}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
