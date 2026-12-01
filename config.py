"""Konfigurasi sumber berita DPRD Kuningan — v8 FINAL.

Perbaikan v8:
- HEADERS tidak lagi set Accept-Encoding manual (biar requests handle gzip/br)
- Tambah api_urls & feed_urls untuk semua sumber WordPress
- Selector diselaraskan dengan tema WordPress/JNews/Bootstrap
- Tambah MAX_ARTICLES_*, FETCH_DETAIL_ENABLED, SOURCE_TRUST untuk main.py
- Tambah SUPABASE_URL/KEY (opsional, override dari .env)
"""
from __future__ import annotations

import os

# =====================================================
# KONSTANTA UMUM
# =====================================================
REQUEST_TIMEOUT = 25

BULAN_ID = {
    "januari": 1, "februari": 2, "maret": 3, "april": 4,
    "mei": 5, "juni": 6, "juli": 7, "agustus": 8,
    "september": 9, "oktober": 10, "november": 11, "desember": 12,
}

# =====================================================
# HEADERS — JANGAN set Accept-Encoding manual!
# requests handle gzip/deflate/br otomatis jika brotli terinstall
# =====================================================
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "image/avif,image/webp,*/*;q=0.8"
    ),
    "Accept-Language": "id-ID,id;q=0.9,en-US;q=0.8,en;q=0.7",
    # ⚠️ JANGAN set Accept-Encoding manual — biarkan requests handle
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
    "Cache-Control": "max-age=0",
}

HEADERS_EXTENDED = {
    **HEADERS,
    "DNT": "1",
    "Sec-CH-UA": '"Chromium";v="131", "Not_A Brand";v="24"',
    "Sec-CH-UA-Mobile": "?0",
    "Sec-CH-UA-Platform": '"macOS"',
}

# =====================================================
# KONFIGURASI PIPELINE (dipakai main.py)
# =====================================================
MAX_ARTICLES_OFFICIAL = 1000   # cap artikel per sumber resmi
MAX_ARTICLES_MEDIA = 500      # cap artikel per sumber media

FETCH_DETAIL_ENABLED = True   # fetch halaman detail per artikel
                              # Set False untuk test cepat (2-5 menit vs 30-60 menit)

# Trust score per sumber (0-1) — dipakai scoring.py
SOURCE_TRUST = {
    # === Resmi ===
    "DPRD Kuningan (Resmi)": 1.0,
    "Bappeda Kuningan": 0.95,
    "Pemkab Kuningan — Kategori Daerah": 0.95,
    "Pemkab Kuningan — Publikasi Berita": 0.95,
    "Pemkab Kuningan — Publikasi Pengumuman": 0.9,
    "PPID Kuningan": 0.85,
    # === Media ===
    "Kuningan Mass": 0.75,
    "Kuningan Jabar Info": 0.75,
    "Inilah Kuningan": 0.8,
    "Potret Kuningan": 0.75,
    "Media Kuningan": 0.75,
    "Kuningan Religi": 0.7,
    "Ciremai Today": 0.8,
    "Antara News Jabar": 0.9,
    "RRI Kuningan": 0.85,
    "Radar Kuningan": 0.8,
    "Kabar Kuningan (PR)": 0.75,
    "iNews Kuningan": 0.8,
    "Kuningan News": 0.65,
    "Media Identitas": 0.7,
    "Detik (Tag Kuningan)": 0.85,
}

# =====================================================
# KONSTANTA FILTER WILAYAH
# =====================================================
OTHER_REGIONS = (
    "jakarta", "bandung", "surabaya", "semarang", "yogyakarta",
    "medan", "makassar", "palembang", "denpasar", "balikpapan",
    "cirebon", "tasikmalaya", "garut", "sumedang", "majalengka",
    "indramayu", "subang", "purwakarta", "karawang", "bekasi",
    "bogor", "depok", "tangerang", "serang", "cilegon",
)

NON_KUNINGAN_PENALTY = 50


# =====================================================
# SUMBER RESMI DPRD
# =====================================================
OFFICIAL_SOURCES = [
    {
        "name": "DPRD Kuningan (Resmi)",
        "url": "https://dprd.kuningankab.go.id/berita/page/1",
        "fallback_urls": [],
        "is_official": True,
        "is_official_gov": True,
        "max_pages": 30,
        "selectors": {
            "item": "div.card, div.berita, article, .post, .news-item, .col-md-4",
            "title": "h2, h3, h4, .card-title, .judul",
            "link": "a[href*='/berita/']",
            "date": ".tanggal, .date, time, small",
            "summary": "p, .card-text, .ringkasan",
            "image": "img",
        },
        "detail": {
            "content": "article.newsSingleWrap",
            "content_fallback": "article p, article h2, article h3, article li",
            "author": ".author, .penulis, [rel='author']",
            "date": ".tanggal, time, .date, .post-date",
            "category": ".category, .kategori, .tags a",
            "image": "article img, .newsSingleWrap img",
            "exclude_selectors": (
                "nav, header, footer, aside, "
                ".hdNavWrap, .hdRighterWrap, .swiper, .swiper-slide, .swiper-wrapper, "
                ".profil, .fraksi, .alat-kelengkapan, .pengaduan, "
                ".footerAside, .breadcrumb, .widget"
            ),
        },
    },
    {
        "name": "Bappeda Kuningan",
        "url": "https://bappeda.kuningankab.go.id/category/berita/",
        "fallback_urls": [
            "https://bappeda.kuningankab.go.id/category/berita/page/2/",
            "https://bappeda.kuningankab.go.id/",
        ],
        "api_urls": [
            "https://bappeda.kuningankab.go.id/wp-json/wp/v2/posts?_embed=1",
        ],
        "feed_urls": [
            "https://bappeda.kuningankab.go.id/category/berita/feed/",
            "https://bappeda.kuningankab.go.id/feed/",
        ],
        "is_official": True,
        "is_official_gov": True,
        "max_pages": 10,
        "selectors": {
            "item": "article.jeg_post, .jeg_post, article, .post",
            "title": ".jeg_post_title a, h2 a, h3 a, .entry-title a",
            "link": ".jeg_post_title a, h2 a, h3 a, .entry-title a",
            "date": ".jeg_meta_date, time, .entry-date, .date",
            "summary": ".jeg_post_excerpt, .entry-summary, .excerpt, .jeg_post_content p",
            "image": ".jeg_thumb img, .jeg_post_thumb img, img[data-src], img[data-lazy-src], img",
        },
        "detail": {
            "content": "div.entry-content, article .entry-content, div.post-content, div[class*='content']",
            "content_fallback": "article p, article h2, article h3",
            "author": ".author, .entry-author",
            "date": ".entry-date, time, .posted-on",
            "category": ".cat-links a",
            "image": ".entry-content img, article img",
            "exclude_selectors": "nav, header, footer, aside, .sidebar, .widget, .menu, .breadcrumb",
        },
    },
]


# =====================================================
# SUMBER SEMI-RESMI PEMERINTAH
# =====================================================
SEMI_OFFICIAL_SOURCES = [
        # =====================================================
    # PEMKAB KUNINGAN — 3 sumber (dengan API WordPress)
    # =====================================================
    {
        "name": "Pemkab Kuningan — Kategori Daerah",
        "url": "https://kuningankab.go.id/home/category/daerah/",
        "api_urls": [
            "https://kuningankab.go.id/home/wp-json/wp/v2/posts?_embed=1",
        ],
        "feed_urls": [
            "https://kuningankab.go.id/home/feed/",
        ],
        "fallback_urls": [
            "https://kuningankab.go.id/home/publikasi-berita/",
            "https://kuningankab.go.id/home/",
        ],
        "is_official": True,
        "is_official_gov": True,
        "max_pages": 10,
        "selectors": {
            "item": "article.jeg_post",
            "title": ".jeg_post_title a",
            "link": ".jeg_post_title a",
            "date": ".jeg_meta_date",
            "summary": ".jeg_post_excerpt",
            "image": ".jeg_thumb img, .jeg_post_thumb img, img",
        },
        "detail": {
            "content": ".content-inner .content, .jeg_post_content, .entry-content, article",
            "content_fallback": ".jeg_post_content p, .entry-content p, article p, main p",
            "author": ".jeg_meta_author, .author, .entry-author",
            "date": ".jeg_meta_date, time, .entry-date",
            "category": ".jeg_meta_category a, .cat-links a",
            "image": ".content-inner img, .jeg_post_content img, .entry-content img, article img",
            "exclude_selectors": "nav, header, footer, aside, .sidebar, .widget, .jeg_postblock, .jeg_related_post, .breadcrumb, .jeg_share_button",
        },
    },
    {
        "name": "Pemkab Kuningan — Publikasi Berita",
        "url": "https://kuningankab.go.id/home/publikasi-berita/",
        "api_urls": [
            "https://kuningankab.go.id/home/wp-json/wp/v2/posts?_embed=1",
        ],
        "feed_urls": [
            "https://kuningankab.go.id/home/publikasi-berita/feed/",
            "https://kuningankab.go.id/home/feed/",
        ],
        "fallback_urls": [
            "https://kuningankab.go.id/home/category/daerah/",
            "https://kuningankab.go.id/home/",
        ],
        "is_official": True,
        "is_official_gov": True,
        "max_pages": 10,
        "selectors": {
            "item": "article, .post-item, .berita-item, .pengumuman-item, .news-item, .card, .item, [class*='publication-item']",
            "title": "h1 a, h2 a, h3 a, h4 a, .entry-title, .card-title, .title",
            "link": "h1 a, h2 a, h3 a, h4 a, .entry-title a, .card-title a, a[href*='/home/']",
            "date": "time, .date, .entry-date, .tanggal, .post-date",
            "summary": ".entry-summary, .excerpt, .summary, .description, p",
            "image": "img, img[data-src], img[data-lazy-src], img[data-original]",
        },
        "detail": {
            "content": "article, .entry-content, .post-content, .article-content, .detail-content, .content-detail, [class*='detail-berita']",
            "content_fallback": "article p, .entry-content p, .post-content p, main p",
            "author": ".author, .entry-author, .penulis",
            "date": "time, .entry-date, .date, .tanggal",
            "category": ".cat-links a, .category a, .kategori a",
            "image": "article img, .entry-content img, .post-content img",
            "exclude_selectors": "nav, header, footer, aside, .sidebar, .widget, .menu, .breadcrumb",
        },
    },
    {
        "name": "Pemkab Kuningan — Publikasi Pengumuman",
        "url": "https://kuningankab.go.id/home/publikasi-pengumuman/",
        "api_urls": [
            "https://kuningankab.go.id/home/wp-json/wp/v2/posts?_embed=1",
        ],
        "feed_urls": [
            "https://kuningankab.go.id/home/publikasi-pengumuman/feed/",
            "https://kuningankab.go.id/home/feed/",
        ],
        "fallback_urls": [
            "https://kuningankab.go.id/home/",
            "https://kuningankab.go.id/",
        ],
        "is_official": True,
        "is_official_gov": True,
        "max_pages": 10,
        "selectors": {
            "item": "article, .post-item, .berita-item, .pengumuman-item, .news-item, .card, .item, [class*='publication-item']",
            "title": "h1 a, h2 a, h3 a, h4 a, .entry-title, .card-title, .title",
            "link": "h1 a, h2 a, h3 a, h4 a, .entry-title a, .card-title a, a[href*='/home/']",
            "date": "time, .date, .entry-date, .tanggal, .post-date",
            "summary": ".entry-summary, .excerpt, .summary, .description, p",
            "image": "img, img[data-src], img[data-lazy-src], img[data-original]",
        },
        "detail": {
            "content": "article, .entry-content, .post-content, .article-content, .detail-content, .content-detail, [class*='detail-pengumuman']",
            "content_fallback": "article p, .entry-content p, .post-content p, main p",
            "author": ".author, .entry-author, .penulis",
            "date": "time, .entry-date, .date, .tanggal",
            "category": ".cat-links a, .category a, .kategori a",
            "image": "article img, .entry-content img, .post-content img",
            "exclude_selectors": "nav, header, footer, aside, .sidebar, .widget, .menu, .breadcrumb",
        },
    },
    {
        "name": "PPID Kuningan",
        "url": "https://ppid.kuningankab.go.id/artikel",
        "fallback_urls": ["https://ppid.kuningankab.go.id/"],
        "is_official": False,
        "is_official_gov": True,
        "max_pages": 10,
        "selectors": {
            "item": "div[class*='item'], article, .post, .artikel-item, .card, .list-item",
            "title": "article h2, h2, h3, .title, .judul",
            "link": "h2 a, h3 a, a[href*='/artikel/']",
            "date": "time, .date, .tanggal",
            "summary": "p, .ringkasan",
            "image": "article img, img[data-src], img[data-lazy-src]",
        },
        "detail": {
            "content": "div[class*='content'], div.artikel-content, article .content, div.post-content",
            "content_fallback": "article p, article h2, article h3",
            "author": ".author, .penulis",
            "date": "time, .date, .tanggal",
            "category": ".kategori a, .category a",
            "image": "article img, .artikel-content img",
            "exclude_selectors": "nav, header, footer, aside, .sidebar, .menu",
        },
    },
]


# =====================================================
# SUMBER MEDIA — LOKAL & REGIONAL
# =====================================================
MEDIA_SOURCES = [
    # === kuninganmass.com ===
    {
        "name": "Kuningan Mass",
        "url": "https://kuninganmass.com/?s=dprd",
        "api_urls": ["https://kuninganmass.com/wp-json/wp/v2/posts?_embed=1"],
        "feed_urls": ["https://kuninganmass.com/feed/"],
        "fallback_urls": ["https://kuninganmass.com/"],
        "is_official": False,
        "max_pages": 10,
        "selectors": {
            "item": ".post, article, div[class*='post']",
            "title": ".entry-title, h2, h3",
            "link": ".entry-title a, h2 a, h3 a, a[href*='kuninganmass.com']",
            "date": ".posted-on, time, .entry-date",
            "summary": ".entry-summary p, .entry-content p, p",
            "image": "img[src*='wp-content'], img[data-src*='wp-content'], img[data-lazy-src*='wp-content'], img",
        },
        "detail": {
            "content": "div.entry-content, div[itemprop='text'], article .entry-content",
            "content_fallback": "article p, article h2, article h3",
            "author": ".author, .entry-author",
            "date": ".posted-on, time",
            "category": ".cat-links a, .tags-links a",
            "image": ".entry-content img, figure img, article img",
            "exclude_selectors": "nav, header, footer, aside, .sidebar, .widget, .related-posts, .sharedaddy",
        },
    },
    # === kuninganjabarinfo.id ===
    {
        "name": "Kuningan Jabar Info",
        "url": "https://kuninganjabarinfo.id/category/dprd/",
        "api_urls": ["https://kuninganjabarinfo.id/wp-json/wp/v2/posts?_embed=1"],
        "feed_urls": ["https://kuninganjabarinfo.id/feed/"],
        "fallback_urls": ["https://kuninganjabarinfo.id/"],
        "is_official": False,
        "max_pages": 10,
        "selectors": {
            "item": "article, .post, .td_module_wrap, .card, div[class*='post']",
            "title": ".title, h2, h3, .entry-title",
            "link": "a[href], h2 a, h3 a, .entry-title a",
            "date": "time, .date, .entry-date",
            "summary": "p, .entry-summary",
            "image": (
                "img[src*='wp-content'], img[data-src*='wp-content'], "
                "img[data-lazy-src*='wp-content'], img[data-original*='wp-content'], "
                "img[srcset*='wp-content'], img"
            ),
        },
        "detail": {
            "content": "div.entry-content, article .entry-content, div[class*='entry-content']",
            "content_fallback": "article p, article h2, article h3",
            "author": ".author, .td-post-author-name",
            "date": "time, .entry-date",
            "category": ".cat-links a, .td-category a",
            "image": ".entry-content img, article img, figure img",
            "exclude_selectors": "nav, header, footer, aside, .sidebar, .widget, .related-posts",
        },
    },
    # === inilahkuningan.com ===
    {
        "name": "Inilah Kuningan",
        "url": "https://inilahkuningan.com/indeks-berita/",
        "api_urls": ["https://inilahkuningan.com/wp-json/wp/v2/posts?_embed=1"],
        "feed_urls": ["https://inilahkuningan.com/feed/"],
        "fallback_urls": [
            "https://inilahkuningan.com/",
            "https://inilahkuningan.com/category/berita/",
        ],
        "is_official": False,
        "max_pages": 10,
        "selectors": {
            "item": "article, .post, .news-item, .card, .berita-item, div[class*='post']",
            "title": "h2, h3, .title, .entry-title",
            "link": "h2 a, h3 a, .title a, a[href*='inilahkuningan.com']",
            "date": ".date, time, .tanggal, .entry-date",
            "summary": "p, .summary, .excerpt",
            "image": "img, img[data-src], img[data-lazy-src]",
        },
        "detail": {
            "content": (
                "div.entry-content, div.post-content, div.article-content, "
                "div.detail-content, article .content, div.isi, div[class*='content']"
            ),
            "content_fallback": "article p, article h2, article h3",
            "author": ".author, .penulis",
            "date": ".date, time, .tanggal",
            "category": ".cat-links a, .category a, .kategori a",
            "image": ".entry-content img, article img",
            "exclude_selectors": "nav, header, footer, aside, .sidebar, .widget, .menu",
        },
    },
    # === jabar.antaranews.com ===
    {
        "name": "Antara News Jabar",
        "url": "https://jabar.antaranews.com/tag/kuningan",
        "fallback_urls": ["https://jabar.antaranews.com/"],
        "is_official": False,
        "max_pages": 10,
        "selectors": {
            "item": "div[class*='card'], article, .post, .news-item",
            "title": "h2, h3, .title, .entry-title",
            "link": "h2 a, h3 a, a[href*='/berita/']",
            "date": ".date, time, .entry-date",
            "summary": "p, .summary, .excerpt",
            "image": "img, img[data-src], img[data-lazy-src]",
        },
        "detail": {
            "content": (
                "div.post-content, div.entry-content, div.article-content, "
                "div[class*='content'], article .content"
            ),
            "content_fallback": "article p, article h2, article h3",
            "author": ".author, .entry-author",
            "date": ".date, time, .entry-date",
            "category": ".cat-links a, .category a",
            "image": ".entry-content img, article img",
            "exclude_selectors": "nav, header, footer, aside, .sidebar, .widget, .related-posts",
        },
    },
    # === rri.co.id ===
    {
        "name": "RRI Kuningan",
        "url": "https://rri.co.id/kuningan",
        "fallback_urls": [
            "https://rri.co.id/",
            "https://rri.co.id/berita",
        ],
        "is_official": False,
        "max_pages": 10,
        "selectors": {
            "item": "article, .post, .news-item, .card, div[class*='post'], div[class*='news']",
            "title": "h2, h3, .title, .entry-title",
            "link": "h2 a, h3 a, a[href*='/kuningan/'], a[href*='/berita/']",
            "date": ".date, time, .entry-date",
            "summary": "p, .summary, .excerpt",
            "image": "img, img[data-src], img[data-lazy-src]",
        },
        "detail": {
            "content": (
                "div.entry-content, div.post-content, div.article-content, "
                "div.detail-content, div[class*='content'], article .content"
            ),
            "content_fallback": "article p, article h2, article h3",
            "author": ".author, .penulis",
            "date": ".date, time, .entry-date",
            "category": ".cat-links a, .category a, .kategori a",
            "image": ".entry-content img, article img",
            "exclude_selectors": "nav, header, footer, aside, .sidebar, .widget, .menu",
        },
    },
    # === Radar Kuningan ===
    {
        "name": "Radar Kuningan",
        "url": "https://radarkuningan.disway.id/",
        "fallback_urls": [],
        "is_official": False,
        "max_pages": 10,
        "selectors": {
            "item": "div[class*='post'], article, .news-item",
            "title": "a[title], h2, h3, .title, .entry-title",
            "link": "a[href*='/read/']",
            "date": ".date, time, .entry-date, .post-date",
            "summary": "p, .summary, .excerpt",
            "image": "img, img[data-src], img[data-lazy-src], img[data-original]",
        },
        "detail": {
            "content": "div.entry-content, div[class*='entry-content']",
            "content_fallback": "article p, article h2, article h3",
            "author": ".author, .entry-author",
            "date": ".date, time, .entry-date",
            "category": ".cat-links a, .category a",
            "image": "article img, .entry-content img",
            "exclude_selectors": "nav, header, footer, aside, .sidebar, .widget, .related-posts, .sharedaddy, .menu",
        },
    },
    # === Kabar Kuningan (PR) ===
    {
        "name": "Kabar Kuningan (PR)",
        "url": "https://kabarkuningan.pikiran-rakyat.com/",
        "fallback_urls": ["https://kabarkuningan.pikiran-rakyat.com/kabar-kuningan"],
        "is_official": False,
        "max_pages": 10,
        "selectors": {
            "item": "div.pt-10, li.pt-10, div[class*='pt-10'], div[class*='card'], article, .post",
            "title": "h2, h3, .title, .entry-title",
            "link": "a[href*='/kabar-kuningan/'], a[href*='pikiran-rakyat.com/'], h2 a, h3 a",
            "date": ".date, time, .entry-date, .post-date",
            "summary": "p, .summary, .excerpt",
            "image": "img, img[data-src], img[data-lazy-src]",
        },
        "detail": {
            "content": "div.entry-content, div.post-content, div.article-content, div.detail-content, div.txt-article, div[class*='content']",
            "content_fallback": "article p, article h2, article h3",
            "author": ".author, .entry-author",
            "date": ".date, time, .entry-date",
            "category": ".cat-links a",
            "image": ".entry-content img, article img",
            "exclude_selectors": "nav, header, footer, aside, .sidebar, .widget, .related-posts, .sharedaddy, .menu",
        },
    },
    # === Potret Kuningan ===
    {
        "name": "Potret Kuningan",
        "url": "https://potretkuningan.com/category/headline/",
        "api_urls": ["https://potretkuningan.com/wp-json/wp/v2/posts?_embed=1"],
        "feed_urls": ["https://potretkuningan.com/feed/"],
        "fallback_urls": [
            "https://potretkuningan.com/",
            "https://potretkuningan.com/?s=dprd",
        ],
        "is_official": False,
        "max_pages": 10,
        "selectors": {
            "item": "article, .post, .td_module_wrap, .card, .news-item, div[class*='post']",
            "title": "h2, h3, .entry-title, .title",
            "link": "h2 a, h3 a, .entry-title a, a[href*='potretkuningan.com']",
            "date": ".date, time, .entry-date",
            "summary": "p, .entry-summary",
            "image": "img, img[data-src], img[data-lazy-src]",
        },
        "detail": {
            "content": "div.entry-content, article .entry-content, div.post-content, div[class*='content']",
            "content_fallback": "article p, article h2, article h3",
            "author": ".author, .td-post-author-name",
            "date": ".entry-date, time",
            "category": ".cat-links a, .td-category a",
            "image": ".entry-content img, article img",
            "exclude_selectors": "nav, header, footer, aside, .sidebar, .widget, .related-posts, .sharedaddy",
        },
    },
    # === Media Kuningan ===
    {
        "name": "Media Kuningan",
        "url": "https://mediakuningan.com/",
        "api_urls": ["https://mediakuningan.com/wp-json/wp/v2/posts?_embed=1"],
        "feed_urls": ["https://mediakuningan.com/feed/"],
        "fallback_urls": [
            "https://mediakuningan.com/category/berita/",
            "https://mediakuningan.com/?s=dprd",
        ],
        "is_official": False,
        "max_pages": 10,
        "selectors": {
            "item": "article, .post, .td_module_wrap, .card, div[class*='post']",
            "title": "h2, h3, .entry-title",
            "link": "h2 a, h3 a, .entry-title a",
            "date": ".date, time, .entry-date",
            "summary": "p, .entry-summary",
            "image": "img, img[data-src], img[data-lazy-src]",
        },
        "detail": {
            "content": "div.entry-content, article .entry-content, div[class*='content']",
            "content_fallback": "article p, article h2, article h3",
            "author": ".author, .td-post-author-name",
            "date": ".entry-date, time",
            "category": ".cat-links a, .td-category a",
            "image": ".entry-content img, article img",
            "exclude_selectors": "nav, header, footer, aside, .sidebar, .widget, .related-posts",
        },
    },
    # === Ciremai Today ===
    {
        "name": "Ciremai Today",
        "url": "https://ciremaitoday.com/",
        "api_urls": ["https://ciremaitoday.com/wp-json/wp/v2/posts?_embed=1"],
        "feed_urls": ["https://ciremaitoday.com/feed/"],
        "fallback_urls": [
            "https://ciremaitoday.com/tag/kuningan/",
            "https://ciremaitoday.com/category/berita/",
        ],
        "is_official": False,
        "max_pages": 10,
        "selectors": {
            "item": "div[class*='post'], article, .td_module_wrap",
            "title": "h2, h3, .entry-title, .title",
            "link": "a[href], h2 a, h3 a, .entry-title a",
            "date": "time, .date, .entry-date",
            "summary": "p, .entry-summary",
            "image": "img, img[data-src], img[data-lazy-src]",
        },
        "detail": {
            "content": "div.entry-content, article .entry-content, div[class*='content'], div[class*='detail'], div[class*='article'], div[class*='body']",
            "content_fallback": "article p, article h2, article h3, main p, main h2, main h3",
            "author": ".author, .td-post-author-name",
            "date": "time, .entry-date, .date",
            "category": ".cat-links a, .td-category a",
            "image": "article img, .entry-content img",
            "exclude_selectors": "nav, header, footer, aside, .sidebar, .widget, .related-posts, .list-content",
        },
    },
    # === iNews Kuningan ===
    {
        "name": "iNews Kuningan",
        "url": "https://kuningan.inews.id/",
        "fallback_urls": [
            "https://kuningan.inews.id/news",
            "https://kuningan.inews.id/peristiwa",
        ],
        "is_official": False,
        "max_pages": 10,
        "selectors": {
            "item": "article, .post, .news-item, .card, .list-news, div[class*='card']",
            "title": "article h2, h2, h3, .title, .entry-title",
            "link": "a[href*='/read/'], h2 a, h3 a, .title a",
            "date": ".date, time, .entry-date, .post-date",
            "summary": "p, .summary, .excerpt",
            "image": "article img, img[data-src]",
        },
        "detail": {
            "content": "div.entry-content, div.post-content, div.article-content, div.detail-content, div.content-detail, div[class*='content']",
            "content_fallback": "article p, article h2, article h3",
            "author": ".author, .entry-author",
            "date": ".date, time, .entry-date",
            "category": ".cat-links a, .category a",
            "image": ".entry-content img, article img",
            "exclude_selectors": "nav, header, footer, aside, .sidebar, .widget, .related-posts, .menu",
        },
    },
    # === Kuningan Religi ===
    {
        "name": "Kuningan Religi",
        "url": "https://kuninganreligi.com/",
        "api_urls": ["https://kuninganreligi.com/wp-json/wp/v2/posts?_embed=1"],
        "feed_urls": ["https://kuninganreligi.com/feed/"],
        "fallback_urls": [
            "https://kuninganreligi.com/category/kuningan/",
            "https://kuninganreligi.com/?s=dprd",
        ],
        "is_official": False,
        "max_pages": 10,
        "selectors": {
            "item": "article, .post, .td_module_wrap, div[class*='post']",
            "title": "h2, h3, .entry-title",
            "link": "h2 a, h3 a, .entry-title a",
            "date": ".date, time, .entry-date",
            "summary": "p, .entry-summary",
            "image": "img, img[data-src], img[data-lazy-src]",
        },
        "detail": {
            "content": "div.entry-content, article .entry-content, div[class*='content']",
            "content_fallback": "article p, article h2, article h3",
            "author": ".author, .td-post-author-name",
            "date": ".entry-date, time",
            "category": ".cat-links a, .td-category a",
            "image": ".entry-content img, article img",
            "exclude_selectors": "nav, header, footer, aside, .sidebar, .widget",
        },
    },
    # === Media Identitas ===
    {
        "name": "Media Identitas",
        "url": "https://mediaidentitas.com/",
        "fallback_urls": ["https://mediaidentitas.com/category/berita/"],
        "is_official": False,
        "max_pages": 10,
        "selectors": {
            "item": ".post, article, .td_module_wrap, div[class*='post']",
            "title": ".entry-title, h2, h3",
            "link": "a[href], h2 a, h3 a, .entry-title a",
            "date": "time, .entry-date",
            "summary": "p, .entry-summary",
            "image": "article img, img[data-src], img[data-lazy-src], img",
        },
        "detail": {
            "content": "div.entry-content, article .entry-content, div[class*='entry-content'], div[class*='post-content']",
            "content_fallback": "article p, article h2, article h3",
            "author": ".author, .td-post-author-name",
            "date": "time, .entry-date",
            "category": ".cat-links a, .td-category a",
            "image": ".entry-content img, article img",
            "exclude_selectors": "nav, header, footer, aside, .sidebar, .widget",
        },
    },
    # === Kuningan News ===
    {
        "name": "Kuningan News",
        "url": "https://www.kuningannews.com/",
        "fallback_urls": [
            "https://kuningannews.com/",
            "https://www.kuningannews.com/search/label/Politik",
        ],
        "is_official": False,
        "max_pages": 10,
        "selectors": {
            "item": "div[class*='post'], .post, .post-outer, article",
            "title": "h2, h3, .post-title, .entry-title",
            "link": "a[href*='.html'], .post-title a, h2 a, h3 a",
            "date": ".date-header, time, .post-date",
            "summary": ".post-body, .snippet, p",
            "image": "img, img[data-src], img[data-lazy-src]",
        },
        "detail": {
            "content": "article.post-outer-container .post-content, article.post-outer-container .post-body.entry-content, div.post-content",
            "content_fallback": "article.post-outer-container p, article.post-outer-container h2",
            "author": ".post-author, .author",
            "date": ".date-header, time, .post-date",
            "category": ".post-labels a, .category a",
            "image": ".post-body img, .post-content img",
            "exclude_selectors": "nav, header, footer, aside, .widget, .PopularPosts, .post-snippet, .list-label-widget-content, .blog-pager, .sidebar-invisible, .header-image-wrapper",
        },
    },
    # === Detik (Tag Kuningan) ===
    {
        "name": "Detik (Tag Kuningan)",
        "url": "https://www.detik.com/tag/kuningan",
        "fallback_urls": ["https://www.detik.com/tag/kabupaten-kuningan"],
        "is_official": False,
        "max_pages": 10,
        "selectors": {
            "item": "article",
            "title": ".title, h2, h3",
            "link": "a[href*='/berita/']",
            "date": ".date",
            "summary": "article p",
            "image": "article img",
        },
        "detail": {
            "content": "div.detail__body-text, div.itp_bodycontent, div[class*='body-text'], article.detail",
            "content_fallback": "article.detail p, article.detail h2",
            "author": ".author, .detail__author",
            "date": ".detail__date, .date",
            "category": ".detail__category, .breadcrumb a",
            "image": ".detail__media img, article.detail img",
            "exclude_selectors": "nav, header, footer, aside, .list-content, .list-content__item, .box, .cb-artikel-lainnya",
        },
    },
]


SOURCES = OFFICIAL_SOURCES + SEMI_OFFICIAL_SOURCES + MEDIA_SOURCES


# =====================================================
# HTML SNAPSHOT PROFILES (untuk fallback lokal)
# =====================================================
HTML_SNAPSHOT_PROFILES = {
    "DPRD Kuningan (Resmi)": {
        "url": "https://dprd.kuningankab.go.id/berita/page/1",
        "selectors": {
            "item": "article.npbColumn",
            "title": ".npbDescriptionWrap h3 a",
            "link": ".npbDescriptionWrap h3 a",
            "date": "time.npbTimeTag",
            "summary": ".npbDescriptionWrap p",
            "image": ".image-news img",
        },
        "detail": {
            "content": ".newsSingleWrap, .newsSingleWrap .textWrap, article.newsSingleWrap, .newsContent, .article-content",
            "content_fallback": ".newsSingleWrap p, article p, main p",
            "image": ".newsSingleWrap img, article img",
            "date": ".newsSingleWrap time, .newsSingleWrap .npbTimeTag, time",
            "exclude_selectors": "nav, header, footer, aside, .sidebar, .widget, .breadcrumb, .pagination",
        },
    },
    "Bappeda Kuningan": {
        "url": "https://bappeda.kuningankab.go.id/category/berita/",
        "selectors": {
            "item": "article.jeg_post",
            "title": ".jeg_post_title a",
            "link": ".jeg_post_title a",
            "date": ".jeg_meta_date, .jeg_post_meta time, time",
            "summary": ".jeg_post_excerpt, .jeg_postblock_content p",
            "image": ".jeg_thumb img, .jeg_post_thumb img, img",
            "fallback_title_links": True,
        },
        "detail": {
            "content": ".jeg_post_content, .content-inner .content, .entry-content, article .content",
            "content_fallback": ".jeg_post_content p, .content-inner p, .entry-content p, article p",
            "date": ".jeg_meta_date, time, .entry-date",
            "image": ".jeg_post_content img, .content-inner img, .entry-content img",
            "exclude_selectors": "nav, header, footer, aside, .jeg_sidebar, .sidebar, .widget, .jeg_postblock, .jeg_related_post, .breadcrumb",
        },
    },
}


# =====================================================
# SUPABASE (override dari .env jika tersedia)
# =====================================================
SUPABASE_URL = os.getenv("SUPABASE_URL", "")
SUPABASE_KEY = os.getenv("SUPABASE_KEY", "")

# =====================================================
# SENTIMENT KEYWORDS (dipakai sentiment.py)
# =====================================================
# =====================================================
# SENTIMENT KEYWORDS (dipakai sentiment.py)
# Format: {kategori: {kata: bobot}} — bobot 0.5 s/d 1.5
# =====================================================
SENTIMENT_KEYWORDS = {
    "positif": {
        # Prestasi & capaian (bobot tinggi)
        "berhasil": 1.2,
        "sukses": 1.2,
        "maju": 0.8,
        "prestasi": 1.3,
        "juara": 1.3,
        "menang": 1.2,
        "apresiasi": 1.1,
        "pujian": 1.1,
        "terbaik": 1.3,
        "unggul": 1.0,
        "inovatif": 1.0,
        "kreatif": 0.9,
        "inspiratif": 1.1,
        "bermanfaat": 1.0,
        "efektif": 0.9,
        "efisien": 0.9,

        # Pembangunan & perbaikan
        "pembangunan": 1.0,
        "perbaikan": 1.0,
        "peningkatan": 1.0,
        "kemajuan": 1.1,
        "peresmian": 0.9,
        "diresmikan": 0.9,
        "diluncurkan": 0.9,
        "dibangun": 0.8,
        "direnovasi": 0.8,
        "diperbaiki": 0.9,
        "ditingkatkan": 0.9,
        "diperluas": 0.8,

        # Program & bantuan
        "bantuan": 1.0,
        "santunan": 0.9,
        "beasiswa": 1.1,
        "subsidi": 0.8,
        "stimulus": 0.8,
        "program": 0.6,
        "peluncuran": 0.8,
        "pelatihan": 0.9,
        "pemberdayaan": 1.0,
        "sosialisasi": 0.7,
        "edukasi": 0.9,
        "penyuluhan": 0.8,
        "fasilitas": 0.9,

        # Pelayanan publik
        "pelayanan": 0.9,
        "layanan": 0.9,
        "transparan": 1.1,
        "akuntabel": 1.1,
        "responsif": 1.0,
        "cepat": 0.7,
        "ramah": 0.9,
        "memuaskan": 1.2,
        "terpadu": 0.8,
        "digitalisasi": 0.8,
        "modernisasi": 0.9,
        "inovasi": 0.9,

        # Dukungan & kolaborasi
        "dukungan": 0.9,
        "sinergi": 1.0,
        "kolaborasi": 1.0,
        "kerja sama": 0.9,
        "kerjasama": 0.9,
        "gotong royong": 1.0,
        "partisipasi": 0.8,
        "kemitraan": 0.9,

        # Kesehatan & kesejahteraan
        "sehat": 0.9,
        "sejahtera": 1.1,
        "makmur": 1.1,
        "bahagia": 1.0,
        "pulih": 0.9,
        "pemulihan": 0.9,
        "penanganan": 0.7,
        "penanggulangan": 0.7,

        # Pendidikan
        "pendidikan": 0.7,
        "sekolah": 0.5,
        "kampus": 0.6,
        "lulus": 1.0,
        "wisuda": 0.9,
        "riset": 0.7,
        "penelitian": 0.7,

        # Ekonomi
        "ekonomi": 0.6,
        "pertumbuhan": 1.0,
        "investasi": 0.9,
        "usaha": 0.6,
        "UMKM": 0.9,
        "lapangan kerja": 1.1,
        "pendapatan": 0.8,
        "kesejahteraan": 1.1,
    },
    "negatif": {
        # Masalah & kegagalan (bobot tinggi)
        "gagal": 1.3,
        "kegagalan": 1.3,
        "buruk": 1.2,
        "rusak": 1.1,
        "hancur": 1.3,
        "ambruk": 1.3,
        "kecelakaan": 1.2,
        "bencana": 1.2,
        "musibah": 1.2,
        "korban": 1.0,
        "tewas": 1.3,
        "meninggal": 1.2,
        "luka": 1.0,
        "cedera": 1.0,
        "kritis": 1.0,
        "darurat": 1.1,

        # Korupsi & penyimpangan (bobot sangat tinggi)
        "korupsi": 1.5,
        "suap": 1.5,
        "gratifikasi": 1.4,
        "penyelewengan": 1.4,
        "penyalahgunaan": 1.4,
        "mark-up": 1.3,
        "markup": 1.3,
        "penggelapan": 1.4,
        "pencucian uang": 1.5,
        "penipuan": 1.4,
        "tipu": 1.2,
        "curang": 1.3,
        "manipulasi": 1.3,
        "rekayasa": 1.0,

        # Konflik & perselisihan
        "konflik": 1.1,
        "sengketa": 1.1,
        "perselisihan": 1.0,
        "pertikaian": 1.1,
        "bentrokan": 1.2,
        "kerusuhan": 1.3,
        "demo": 0.9,
        "protes": 1.1,
        "mogok": 1.0,
        "tuntutan": 0.9,
        "gugatan": 1.0,
        "somasi": 1.0,
        "dilaporkan": 0.9,
        "tersangka": 1.2,

        # Kritik & kecaman
        "kritik": 1.1,
        "kecaman": 1.2,
        "kecam": 1.1,
        "tolak": 1.0,
        "menolak": 1.0,
        "kekecewaan": 1.2,
        "kecewa": 1.1,
        "keluhan": 1.0,
        "mengeluh": 1.0,
        "komplain": 1.0,
        "masalah": 0.8,
        "persoalan": 0.8,
        "problematika": 0.9,
        "permasalahan": 0.9,

        # Hukum & pidana
        "pidana": 1.1,
        "hukum": 0.5,
        "penjara": 1.2,
        "dipenjara": 1.2,
        "ditahan": 1.1,
        "ditangkap": 1.2,
        "ditetapkan": 0.8,
        "terdakwa": 1.1,
        "vonis": 1.0,
        "putusan": 0.7,
        "sidang": 0.5,
        "penyelidikan": 0.8,
        "penyidikan": 0.9,
        "kasus": 0.7,
        "perkara": 0.7,

        # Buruk & merugikan
        "rugi": 1.2,
        "kerugian": 1.2,
        "merugikan": 1.2,
        "bangkrut": 1.4,
        "pailit": 1.4,
        "krisis": 1.3,
        "kemiskinan": 1.2,
        "miskin": 1.0,
        "pengangguran": 1.2,

        # Kesehatan
        "sakit": 1.0,
        "penyakit": 1.0,
        "wabah": 1.3,
        "pandemi": 1.3,
        "infeksi": 1.1,
        "stunting": 1.2,
        "gizi buruk": 1.3,
        "malnutrisi": 1.2,
        "kematian": 1.3,

        # Infrastruktur
        "jalan rusak": 1.3,
        "jembatan rusak": 1.3,
        "banjir": 1.2,
        "longsor": 1.2,
        "kebakaran": 1.2,
        "kemacetan": 0.9,
        "polusi": 1.0,
        "pencemaran": 1.2,
        "limbah": 1.0,

        # Tata kelola
        "tidak transparan": 1.2,
        "tidak akuntabel": 1.2,
        "tidak profesional": 1.1,
        "tidak kompeten": 1.1,
        "tidak responsif": 1.0,
        "lambat": 0.9,
        "lamban": 0.9,
        "berbelit": 1.0,
        "rumit": 0.8,
        "tidak jelas": 0.9,
        "tidak pasti": 0.8,
    },
    "netral": {
        # Kegiatan & proses (bobot rendah — hanya penanda, bukan sentiment)
        "rapat": 0.5,
        "sidang": 0.5,
        "paripurna": 0.5,
        "musyawarah": 0.5,
        "diskusi": 0.4,
        "pertemuan": 0.4,
        "kunjungan": 0.4,
        "studi": 0.4,
        "banding": 0.4,
        "evaluasi": 0.5,
        "monitoring": 0.5,
        "pengawasan": 0.5,
        "verifikasi": 0.4,
        "klarifikasi": 0.4,
        "audiensi": 0.4,
        "konsultasi": 0.4,
        "koordinasi": 0.4,
        "sosialisasi": 0.4,

        # Administrasi
        "peraturan": 0.4,
        "undang-undang": 0.4,
        "kebijakan": 0.4,
        "regulasi": 0.4,
        "perda": 0.4,
        "raperda": 0.4,
        "keputusan": 0.4,
        "surat": 0.3,
        "dokumen": 0.3,
        "laporan": 0.4,
        "data": 0.3,
        "informasi": 0.3,
        "pengumuman": 0.3,

        # Angka & statistik
        "persen": 0.3,
        "jumlah": 0.3,
        "total": 0.3,
        "statistik": 0.3,
        "target": 0.4,
        "realisasi": 0.4,
        "anggaran": 0.4,
        "APBD": 0.4,
        "pagu": 0.4,

        # Jabatan & institusi
        "komisi": 0.3,
        "fraksi": 0.3,
        "badan": 0.3,
        "dprd": 0.3,
        "pemkab": 0.3,
        "pemda": 0.3,
        "dinas": 0.3,
        "bupati": 0.3,
        "wakil": 0.3,
        "anggota": 0.3,
        "ketua": 0.3,

        # Proses hukum (netral)
        "pemeriksaan": 0.4,
        "peninjauan": 0.4,
        "penelitian": 0.4,
        "kajian": 0.4,
        "pembahasan": 0.4,
        "pengesahan": 0.4,
        "penetapan": 0.4,
        "pelantikan": 0.4,
    },
}
# =====================================================
# KATEGORI DOMAIN (6 domain — dipakai categorizer.py)
# =====================================================
CATEGORY_KEYWORDS = {
    "pendidikan": (
        "pendidikan", "sekolah", "siswa", "guru", "kampus", "universitas",
        "beasiswa", "kurikulum", "ujian", "kelulusan", "wisuda",
        "paud", "sd", "smp", "sma", "smk", "perguruan tinggi",
        "disdikbud", "dinas pendidikan", "literasi", "riset",
    ),
    "kesehatan": (
        "kesehatan", "rumah sakit", "puskesmas", "dokter", "perawat",
        "pasien", "obat", "vaksin", "imunisasi", "stunting",
        "gizi", "posyandu", "bpjs", "dinkes", "dinas kesehatan",
        "penyakit", "wabah", "pandemi", "klinik", "apotek",
    ),
    "infrastruktur": (
        "infrastruktur", "jalan", "jembatan", "gedung", "bangunan",
        "fasilitas", "proyek", "pembangunan", "konstruksi", "aspal",
        "beton", "drainase", "irigasi", "bendungan", "waduk",
        "pelabuhan", "bandara", "terminal", "stasiun", "dishub",
        "pupr", "dinas pekerjaan umum", "tata ruang",
    ),
    "ekonomi": (
        "ekonomi", "keuangan", "investasi", "usaha", "UMKM",
        "perdagangan", "pasar", "harga", "inflasi", "pajak",
        "retribusi", "pendapatan", "belanja", "APBD", "anggaran",
        "perbankan", "koperasi", "industri", "pertanian", "perkebunan",
        "perikanan", "peternakan", "pariwisata", "UMK", "startup",
    ),
    "sosial": (
        "sosial", "masyarakat", "warga", "penduduk", "kemiskinan",
        "bantuan", "santunan", "bansos", "pkh", "blt", "subsidi",
        "pemberdayaan", "perlindungan", "anak", "lansia", "disabilitas",
        "perempuan", "keluarga", "kesejahteraan", "dinsos", "pmi",
        "karang taruna", "panti", "rehabilitasi", "korban",
    ),
    "pemerintahan": (
        "pemerintahan", "pemkab", "pemda", "dprd", "bupati", "wakil bupati",
        "sekda", "asn", "aparatur", "birokrasi", "pelayanan publik",
        "perizinan", "dpmptsp", "inspektorat", "bappeda", "setda",
        "peraturan", "perda", "raperda", "kebijakan", "program",
        "rapat", "sidang", "paripurna", "komisi", "fraksi", "pansus",
        "banggar", "bapemperda", "musrenbang", " Musrenbang",
    ),
}