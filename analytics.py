"""Statistik agregat dashboard; artikel dideduplikasi berdasarkan URL.

Perubahan v2:
- Jika Supabase tersedia & punya data, statistik diambil dari DB.
- Fallback ke perhitungan lokal dari `all_results` (kompatibel lama).
- Tambahan: distribusi per kategori, komisi, fraksi, dapil.
"""
from collections import Counter
from urllib.parse import urlsplit, urlunsplit

# Supabase optional
try:
    from supabase_client import get_client as _sb_get_client
    _SUPABASE_ENABLED = True
except ImportError:
    _SUPABASE_ENABLED = False
    _sb_get_client = None


def _canonical_url(value: str) -> str:
    value = (value or "").strip()
    if not value:
        return ""
    try:
        parts = urlsplit(value)
        host = parts.netloc.lower().removeprefix("www.")
        path = parts.path.rstrip("/") or "/"
        return urlunsplit((parts.scheme.lower(), host, path, "", ""))
    except Exception:
        return value


# =====================================================
# LOKAL: hitung dari all_results (kompatibel lama)
# =====================================================
def _compute_stats_local(all_results: list[dict]) -> dict:
    sources, sentiments, dates, keywords = Counter(), Counter(), Counter(), Counter()
    categories_counter = Counter()
    commissions_counter = Counter()
    factions_counter = Counter()
    dapils_counter = Counter()
    status_counter = Counter()

    total = official_count = media_count = legislative = non_legislative = 0
    seen_urls: set[str] = set()

    for result in all_results or []:
        source_name = str(result.get("source") or "Tidak diketahui")
        is_official = bool(result.get("is_official"))
        for article in result.get("filtered", []) or []:
            url = _canonical_url(str(article.get("link") or article.get("url") or ""))
            if not url or url in seen_urls:
                continue
            title = str(article.get("title") or article.get("judul") or "").strip()
            if not title:
                continue
            seen_urls.add(url)
            total += 1
            sources[source_name] += 1
            if is_official:
                official_count += 1
                if article.get("is_legislative_work"):
                    legislative += 1
                else:
                    non_legislative += 1
            else:
                media_count += 1

            # Sentiment
            sentiment = article.get("sentiment") or {}
            label = str(sentiment.get("label") or "netral").lower()
            if label not in {"positif", "negatif", "netral"}:
                label = "netral"
            sentiments[label] += 1

            # Date
            date_value = str(article.get("date") or "")
            if len(date_value) >= 7 and date_value[4:5] == "-":
                dates[date_value[:7]] += 1

            # Category (lama)
            cats = article.get("category") or []
            if isinstance(cats, str):
                cats = [cats]
            for category in cats:
                category = str(category).strip().lower()
                if category:
                    keywords[category] += 1

            # === FIELD BARU ===
            status = str(article.get("curation_status") or "PENDING_REVIEW")
            status_counter[status] += 1

            # Kategori 6 domain
            for cat in article.get("categories", []) or []:
                if isinstance(cat, dict):
                    slug = cat.get("slug")
                    if slug:
                        categories_counter[slug] += 1

            # Komisi
            for comm in article.get("commissions", []) or []:
                if isinstance(comm, dict):
                    code = comm.get("code")
                    if code:
                        commissions_counter[code] += 1

            # Fraksi
            for fac in article.get("factions", []) or []:
                if isinstance(fac, dict):
                    code = fac.get("code")
                    if code:
                        factions_counter[code] += 1

            # Dapil
            for dap in article.get("dapils", []) or []:
                if isinstance(dap, dict):
                    num = dap.get("dapil_number")
                    if num:
                        dapils_counter[f"Dapil {num}"] += 1

    return {
        "total": total,
        "official_count": official_count,
        "media_count": media_count,
        "legislative_work_count": legislative,
        "non_legislative_work_count": non_legislative,
        "sources": dict(sources.most_common()),
        "sentiments": {key: sentiments.get(key, 0) for key in ("positif", "negatif", "netral")},
        "dates": dict(sorted(dates.items())),
        "top_keywords": dict(keywords.most_common(10)),
        "by_status": dict(status_counter),
        "by_category": dict(categories_counter.most_common()),
        "by_commission": dict(commissions_counter.most_common()),
        "by_faction": dict(factions_counter.most_common()),
        "by_dapil": dict(dapils_counter.most_common()),
        "_source": "local",
        "_sentiment_validation_ok": sum(sentiments.values()) == total,
    }


# =====================================================
# SUPABASE: hitung dari database
# =====================================================
def _compute_stats_supabase() -> dict | None:
    """Query statistik dari Supabase. Return None jika gagal."""
    if not _SUPABASE_ENABLED:
        return None
    try:
        sb = _sb_get_client()

        # 1. Total per status
        statuses = ["AUTO_PUBLISHED", "PENDING_REVIEW", "DISCARDED", "MANUAL_PUBLISHED"]
        status_counts = {}
        total = 0
        for s in statuses:
            res = sb.table("articles").select("id", count="exact").eq(
                "curation_status", s
            ).execute()
            cnt = res.count or 0
            status_counts[s] = cnt
            total += cnt

        # 2. Per sumber
        src_res = (
            sb.table("articles")
            .select("source_id,media_sources(name)")
            .execute()
        )
        sources = {}
        for row in src_res.data or []:
            ms = row.get("media_sources") or {}
            name = ms.get("name") or "Unknown"
            sources[name] = sources.get(name, 0) + 1

        # 3. Per kategori (primary only)
        cat_res = (
            sb.table("article_categories")
            .select("category_id,dprd_categories(name),is_primary")
            .eq("is_primary", True)
            .execute()
        )
        categories = {}
        for row in cat_res.data or []:
            dc = row.get("dprd_categories") or {}
            name = dc.get("name") or "Unknown"
            categories[name] = categories.get(name, 0) + 1

        # 4. Per komisi
        com_res = (
            sb.table("article_commissions")
            .select("commission_id,dprd_commissions(code,name)")
            .execute()
        )
        commissions = {}
        for row in com_res.data or []:
            dc = row.get("dprd_commissions") or {}
            code = dc.get("code") or dc.get("name") or "?"
            commissions[code] = commissions.get(code, 0) + 1

        # 5. Per fraksi
        fac_res = (
            sb.table("article_factions")
            .select("faction_id,dprd_factions(short_name)")
            .execute()
        )
        factions = {}
        for row in fac_res.data or []:
            dc = row.get("dprd_factions") or {}
            code = dc.get("short_name") or "?"
            factions[code] = factions.get(code, 0) + 1

        # 6. Per dapil
        dap_res = (
            sb.table("article_dapils")
            .select("dapil_id,dprd_dapils(dapil_number,name)")
            .execute()
        )
        dapils = {}
        for row in dap_res.data or []:
            dd = row.get("dprd_dapils") or {}
            name = dd.get("name") or f"Dapil {dd.get('dapil_number', '?')}"
            dapils[name] = dapils.get(name, 0) + 1

        published_count = (
            status_counts.get("AUTO_PUBLISHED", 0)
            + status_counts.get("MANUAL_PUBLISHED", 0)
        )

        return {
            "total": total,
            "official_count": published_count,  # simplified
            "media_count": total - published_count,
            "legislative_work_count": 0,
            "non_legislative_work_count": 0,
            "sources": dict(sorted(sources.items(), key=lambda x: -x[1])),
            "sentiments": {"positif": 0, "negatif": 0, "netral": 0},
            "dates": {},
            "top_keywords": {},
            "by_status": status_counts,
            "by_category": dict(sorted(categories.items(), key=lambda x: -x[1])),
            "by_commission": dict(sorted(commissions.items(), key=lambda x: -x[1])),
            "by_faction": dict(sorted(factions.items(), key=lambda x: -x[1])),
            "by_dapil": dict(sorted(dapils.items(), key=lambda x: -x[1])),
            "_source": "supabase",
            "_sentiment_validation_ok": True,
        }
    except Exception as exc:
        import logging
        logging.getLogger("analytics").warning(
            "Query Supabase gagal: %s — fallback ke lokal", exc
        )
        return None


# =====================================================
# PUBLIC API
# =====================================================
def compute_stats(all_results: list[dict], use_supabase: bool = True) -> dict:
    """
    Hitung statistik agregat.

    Args:
        all_results: hasil scraping sesi ini (untuk fallback & metadata)
        use_supabase: coba Supabase dulu (default True)

    Returns:
        dict statistik dengan flag `_source` menunjukkan asal data.
    """
    if use_supabase:
        sb_stats = _compute_stats_supabase()
        if sb_stats is not None:
            # Gabungkan sentimen lokal (Supabase belum punya kolom sentiment terpisah)
            local = _compute_stats_local(all_results)
            sb_stats["sentiments"] = local.get("sentiments", sb_stats["sentiments"])
            sb_stats["top_keywords"] = local.get("top_keywords", {})
            return sb_stats

    return _compute_stats_local(all_results)


def compute_stats_local_only(all_results: list[dict]) -> dict:
    """Hitung statistik dari sesi scraping saja (tanpa query DB)."""
    return _compute_stats_local(all_results)