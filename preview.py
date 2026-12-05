"""Tampilan preview premium pakai Rich — v6 FINAL.

Perubahan v6 (di atas v5):
- FIX: `print_category_breakdown` layout tanpa bar (max 50 chars) —
  aman untuk terminal 80 cols.
- FIX: `print_stats_panel` overflow="ellipsis" — tidak wrap.
- ADD: `print_category_breakdown_with_bar` — versi bar untuk terminal
  lebar (≥100 cols), pakai console width detection.
- Semua helper paginasi dipertahankan.
"""
import os
import tempfile

import requests
from rich.console import Console, Group
from rich.columns import Columns
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich.rule import Rule

try:
    from supabase_client import get_client as _sb_get_client
    _SUPABASE_ENABLED = True
except ImportError:
    _SUPABASE_ENABLED = False
    _sb_get_client = None

console = Console()


# =====================================================
# HELPER — Paginasi
# =====================================================
def _fetch_all(
    sb,
    table: str,
    select: str = "*",
    page_size: int = 1000,
    order_by: str | None = None,
    desc: bool = False,
) -> list[dict]:
    """Fetch SEMUA rows dengan paginasi .range().

    Supabase PostgREST default limit = 1000 rows.
    """
    all_rows = []
    offset = 0
    while True:
        try:
            q = sb.table(table).select(select).range(
                offset, offset + page_size - 1
            )
            if order_by:
                q = q.order(order_by, desc=desc)
            chunk = q.execute().data or []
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
    """Count exact via count='exact'."""
    try:
        r = sb.table(table).select("*", count="exact").limit(1).execute()
        return r.count or 0
    except Exception:
        return 0


# =====================================================
# Image rendering
# =====================================================
def _try_render_image(url: str, width: int = 32) -> "Text | None":
    try:
        r = requests.get(url, timeout=8, stream=True)
        if r.status_code != 200:
            return None
        fd, path = tempfile.mkstemp(suffix=os.path.splitext(url)[1] or ".jpg")
        with os.fdopen(fd, "wb") as f:
            for chunk in r.iter_content(8192):
                f.write(chunk)
    except Exception:
        return None

    try:
        from textual_image.renderable import Image as TerminalImage  # type: ignore
        return TerminalImage(path, width=width)  # type: ignore[return-value]
    except Exception:
        pass

    try:
        from PIL import Image as PILImage  # type: ignore
        img = PILImage.open(path).convert("L")
        img.thumbnail((width, width // 2))
        chars = " .:-=+*#%@"
        lines = []
        for y in range(img.height):
            line = "".join(
                chars[img.getpixel((x, y)) * (len(chars) - 1) // 255]
                for x in range(img.width)
            )
            lines.append(line)
        return Text("\n".join(lines), style="white")
    except Exception:
        pass

    return Text(f"🖼️  {url}", style="blue underline")


# =====================================================
# Banner & status
# =====================================================
def print_banner():
    console.print(
        Panel.fit(
            "[bold cyan]🕵️  Scraper Berita DPRD Kuningan — Premium[/bold cyan]\n"
            "[dim]Filter skor 0-100 • 12 kategori • Supabase • Clustering[/dim]",
            border_style="cyan",
        )
    )


def print_source_status(results: list[dict]):
    t = Table(title="📡 Status Sumber", show_lines=True, expand=True)
    t.add_column("Sumber", style="bold")
    t.add_column("Tipe", justify="center")
    t.add_column("Status", justify="center")
    t.add_column("Total", justify="right")
    t.add_column("Ditampilkan", justify="right", style="green")
    t.add_column("DB", justify="right", style="cyan")
    t.add_column("Error", style="red", overflow="fold")

    for r in results:
        if r["status"] == "ok":
            status = "✅ OK"
        elif r["status"] == "partial":
            status = "⚠️ PARSIAL"
        else:
            status = "❌ GAGAL"
        tipe = "🏛️ Resmi" if r.get("is_official") else "📰 Media"
        shown = len(r.get("filtered", []))
        db_saved = r.get("db_saved", 0)
        t.add_row(
            r["source"], tipe, status, str(r["count"]), str(shown),
            str(db_saved), r.get("error") or "-",
        )
    console.print(t)


def print_summary_table(all_results: list[dict]):
    rows = []
    n = 0
    for r in all_results:
        for a in r.get("filtered", []):
            n += 1
            tipe = "🏛️" if r.get("is_official") else "📰"
            status = a.get("curation_status", "?")[:6]
            rows.append((
                n, tipe, a.get("date") or "n/a",
                a.get("title") or "-",
                a.get("relevance_score", 0),
                status, r["source"],
            ))
    if not rows:
        console.print("[yellow]Tidak ada artikel untuk ditampilkan.[/yellow]")
        return

    t = Table(title="🎯 Ringkasan Semua Artikel", show_lines=True, expand=True)
    t.add_column("#", width=3, justify="right")
    t.add_column("Tipe", width=4, justify="center")
    t.add_column("Tanggal", width=12)
    t.add_column("Judul", overflow="fold")
    t.add_column("Skor", width=6, justify="right", style="green")
    t.add_column("Status", width=8, justify="center")
    t.add_column("Sumber", width=18)
    for row in rows:
        t.add_row(*map(str, row))
    console.print(t)


# =====================================================
# Article card
# =====================================================
def _article_meta(a: dict) -> Text:
    m = Text()
    m.append("📅 ", style="yellow")
    m.append(str(a.get("date") or "n/a"), style="yellow")

    m.append("   🏷️ ", style="magenta")
    cats = a.get("category") or []
    new_cats = [
        c.get("slug", "") for c in (a.get("categories") or [])
        if isinstance(c, dict)
    ]
    all_cats = list(cats) + [c for c in new_cats if c not in cats]
    m.append(", ".join(all_cats) if all_cats else "-", style="magenta")

    m.append("   ✍️ ", style="cyan")
    m.append(str(a.get("author") or "n/a"), style="cyan")

    score = a.get("relevance_score", 0)
    status = a.get("curation_status", "")
    status_color = {
        "AUTO_PUBLISHED": "green",
        "PENDING_REVIEW": "yellow",
        "MANUAL_PUBLISHED": "cyan",
        "DISCARDED": "red",
    }.get(status, "white")
    m.append(f"   ⭐ {score}", style="green")
    if status:
        m.append(f" [{status}]", style=status_color)

    members = a.get("members") or []
    if members:
        names = [
            mm.get("full_name", "?")
            for mm in members if isinstance(mm, dict)
        ]
        preview = ", ".join(names[:2])
        if len(names) > 2:
            preview += f" +{len(names) - 2}"
        m.append(f"   👥 {preview}", style="bold magenta")

    return m


def print_article_premium(a: dict, idx: int):
    title = Text(a.get("title") or "(tanpa judul)", style="bold white")

    image_block = None
    img_url = a.get("image") or a.get("thumbnail_url")
    if img_url:
        image_block = _try_render_image(img_url)

    meta = _article_meta(a)
    summary = Text((a.get("summary") or a.get("excerpt") or "").strip(), style="dim")
    link_url = a.get("link") or a.get("canonical_url") or ""
    link = Text(link_url, style="blue underline")

    right = Group(title, "", meta, "", summary, "", link)
    body = Columns([image_block, right], expand=True, padding=(0, 2)) \
        if image_block else right

    status = a.get("curation_status", "PENDING_REVIEW")
    border = {
        "AUTO_PUBLISHED": "green",
        "PENDING_REVIEW": "yellow",
        "MANUAL_PUBLISHED": "cyan",
        "DISCARDED": "red",
    }.get(status, "green")

    console.print(
        Panel(
            body,
            title=f"[bold {border}]#{idx}[/bold {border}]",
            subtitle=f"[dim]{a.get('source', a.get('source_name', ''))}[/dim]",
            border_style=border,
            expand=True,
        )
    )

    content = a.get("content") or a.get("content_clean")
    if content:
        console.print(
            Panel(
                Text(content, style="white"),
                title="[bold yellow]📄 Isi Lengkap[/bold yellow]",
                border_style="yellow",
                expand=True,
            )
        )

    cats = a.get("categories") or []
    if cats:
        cat_table = Table(
            show_header=True, header_style="bold cyan", expand=True,
        )
        cat_table.add_column("Kategori", style="cyan")
        cat_table.add_column("Skor", justify="right")
        cat_table.add_column("Utama", justify="center")
        for c in cats:
            if isinstance(c, dict):
                cat_table.add_row(
                    c.get("slug", "?"),
                    str(c.get("score", 0)),
                    "✅" if c.get("is_primary") else "",
                )
        console.print(Panel(
            cat_table, title="🏷️ Kategori Domain", border_style="cyan",
        ))

    members = a.get("members") or []
    if members:
        mem_table = Table(
            show_header=True, header_style="bold magenta", expand=True,
        )
        mem_table.add_column("#", width=3, justify="right")
        mem_table.add_column("Nama", style="bold magenta", overflow="fold")
        mem_table.add_column("Jabatan", style="cyan", overflow="fold")
        mem_table.add_column("Fraksi", style="blue", width=10)
        mem_table.add_column("Partai", style="yellow", width=10)
        mem_table.add_column("Alias", style="green", overflow="fold")

        for j, mem in enumerate(members, 1):
            if not isinstance(mem, dict):
                continue
            mem_table.add_row(
                str(j),
                mem.get("full_name") or mem.get("name") or "?",
                mem.get("jabatan") or "-",
                mem.get("fraksi") or "-",
                mem.get("partai") or "-",
                mem.get("matched_alias") or "-",
            )
        console.print(Panel(
            mem_table,
            title=f"👥 Anggota DPRD Disebut ({len(members)})",
            border_style="magenta",
        ))

    mapping_lines = []
    if a.get("commissions"):
        codes = [c.get("code") for c in a["commissions"] if isinstance(c, dict)]
        if codes:
            mapping_lines.append(f"🏛️ Komisi: {', '.join(codes)}")
    if a.get("factions"):
        codes = [f.get("code") for f in a["factions"] if isinstance(f, dict)]
        if codes:
            mapping_lines.append(f"🎯 Fraksi: {', '.join(codes)}")
    if a.get("dapils"):
        nums = [str(d.get("dapil_number")) for d in a["dapils"] if isinstance(d, dict)]
        if nums:
            mapping_lines.append(f"📍 Dapil: {', '.join(nums)}")

    if mapping_lines:
        console.print(Panel(
            Text("\n".join(mapping_lines), style="white"),
            title="🗂️ Pemetaan Dimensi", border_style="blue",
        ))

    images = a.get("images") or []
    if images:
        gallery = Table(
            show_header=True, header_style="bold magenta", expand=True,
        )
        gallery.add_column("#", justify="right", width=3)
        gallery.add_column("Gambar", overflow="fold")
        for j, u in enumerate(images, 1):
            gallery.add_row(str(j), Text(u, style="blue underline"))
        console.print(Panel(
            gallery, title="🖼️  Galeri Gambar", border_style="magenta",
        ))

    console.print(Rule(style="dim"))


# =====================================================
# Stats panel — v6 (overflow ellipsis)
# =====================================================
def print_stats_panel(stats: dict):
    sentiments = stats.get("sentiments", {})
    source_label = "Supabase" if stats.get("_source") == "supabase" else "Lokal"

    t = Table(
        title=f"📊 Statistik Dashboard ({source_label})",
        show_header=False, expand=False, border_style="cyan",
    )
    t.add_column("Metrik", style="bold", width=32, overflow="ellipsis")
    t.add_column("Nilai", justify="right", width=10)

    t.add_row("🏛️ Artikel Resmi DPRD", str(stats.get("official_count", 0)))
    t.add_row("📰 Artikel Media (terfilter)", str(stats.get("media_count", 0)))
    t.add_row("📊 Total Artikel", str(stats.get("total", 0)))
    t.add_row("😊 Sentimen Positif", f"[green]{sentiments.get('positif', 0)}[/green]")
    t.add_row("😟 Sentimen Negatif", f"[red]{sentiments.get('negatif', 0)}[/red]")
    t.add_row("😐 Netral", f"[yellow]{sentiments.get('netral', 0)}[/yellow]")

    by_status = stats.get("by_status") or {}
    if by_status:
        t.add_row("✅ Auto Published", f"[green]{by_status.get('AUTO_PUBLISHED', 0)}[/green]")
        t.add_row("⏳ Pending Review", f"[yellow]{by_status.get('PENDING_REVIEW', 0)}[/yellow]")
        t.add_row("❌ Discarded", f"[red]{by_status.get('DISCARDED', 0)}[/red]")

    console.print(t)

    by_cat = stats.get("by_category") or {}
    if by_cat:
        total_art = stats.get("total", 1) or 1
        cat_table = Table(
            title=f"🏷️ Kategori Domain ({len(by_cat)} kategori)",
            show_header=True, expand=False,
        )
        cat_table.add_column("Kategori", style="cyan", width=28, overflow="ellipsis")
        cat_table.add_column("Artikel", justify="right", style="green", width=8)
        cat_table.add_column("%", justify="right", style="dim", width=6)
        for name, cnt in by_cat.items():
            pct = cnt / total_art * 100
            cat_table.add_row(str(name), str(cnt), f"{pct:.1f}%")
        console.print(cat_table)

    by_com = stats.get("by_commission") or {}
    if by_com:
        com_table = Table(
            title="🏛️ Top Komisi/AKD",
            show_header=True, expand=False,
        )
        com_table.add_column("Komisi", style="blue", width=20, overflow="ellipsis")
        com_table.add_column("Jumlah", justify="right", style="green", width=8)
        for name, cnt in by_com.items():
            com_table.add_row(str(name), str(cnt))
        console.print(com_table)


# =====================================================
# fetch_stats_from_db — v6
# =====================================================
def fetch_stats_from_db() -> dict:
    """Query Supabase — paginasi untuk semua tabel > 1000 rows."""
    if not _SUPABASE_ENABLED:
        return {}
    sb = _sb_get_client()

    arts = _fetch_all(
        sb, "articles", "id,curation_status,sentiment,source_id"
    )
    total = len(arts)

    srcs = _fetch_all(sb, "media_sources", "id,tier")
    official_ids = {s["id"] for s in srcs if (s.get("tier") or 2) == 1}
    official = sum(1 for a in arts if a.get("source_id") in official_ids)
    media = total - official

    by_status: dict = {}
    for a in arts:
        s = a.get("curation_status") or "UNKNOWN"
        by_status[s] = by_status.get(s, 0) + 1

    sentiments = {"positif": 0, "negatif": 0, "netral": 0}
    for a in arts:
        s = a.get("sentiment") or {}
        if isinstance(s, dict):
            label = (s.get("label") or "netral").lower()
            if label in sentiments:
                sentiments[label] += 1

    by_category: dict = {}
    try:
        rels = _fetch_all(sb, "article_categories", "category_id")
        cat_rows = _fetch_all(sb, "dprd_categories", "id,slug")
        cat_ids = {r["id"]: r["slug"] for r in cat_rows}

        raw = {}
        for r in rels:
            slug = cat_ids.get(r.get("category_id"))
            if slug:
                raw[slug] = raw.get(slug, 0) + 1
        by_category = dict(sorted(raw.items(), key=lambda x: -x[1]))
    except Exception as exc:
        print(f"[STATS] kategori error: {exc}")

    by_commission: dict = {}
    try:
        rels = _fetch_all(sb, "article_commissions", "commission_id")
        com_rows = _fetch_all(sb, "dprd_commissions", "id,code")
        com_ids = {r["id"]: r["code"] for r in com_rows}

        raw = {}
        for r in rels:
            code = com_ids.get(r.get("commission_id"))
            if code:
                raw[code] = raw.get(code, 0) + 1
        by_commission = dict(sorted(raw.items(), key=lambda x: -x[1]))
    except Exception as exc:
        print(f"[STATS] komisi error: {exc}")

    return {
        "_source": "supabase",
        "total": total,
        "official_count": official,
        "media_count": media,
        "by_status": by_status,
        "sentiments": sentiments,
        "by_category": by_category,
        "by_commission": by_commission,
    }


# =====================================================
# Cluster summary
# =====================================================
def print_cluster_summary(limit: int = 10):
    if not _SUPABASE_ENABLED:
        console.print("[yellow]Supabase tidak tersedia.[/yellow]")
        return

    try:
        sb = _sb_get_client()
        res = (
            sb.table("news_clusters")
            .select("id,cluster_headline,article_count,first_published_at,last_published_at")
            .order("last_published_at", desc=True)
            .limit(limit)
            .execute()
        )
        clusters = res.data or []

        if not clusters:
            console.print("[yellow]Belum ada klaster berita di database.[/yellow]")
            return

        t = Table(title=f"🗞️ Klaster Berita Terbaru (Top {limit})", expand=True)
        t.add_column("#", width=3, justify="right")
        t.add_column("Media", justify="center", style="cyan")
        t.add_column("Headline", overflow="fold")
        t.add_column("Terbit Pertama", width=20, style="yellow")
        for i, c in enumerate(clusters, 1):
            t.add_row(
                str(i),
                f"{c.get('article_count', 0)} media",
                (c.get("cluster_headline") or "")[:80],
                (c.get("first_published_at") or "")[:19],
            )
        console.print(t)
    except Exception as exc:
        console.print(f"[red]Gagal query klaster: {exc}[/red]")


# =====================================================
# Member panel
# =====================================================
def print_member_panel(member: dict):
    lines = [
        f"[bold cyan]{member['full_name']}[/bold cyan]",
        f"[dim]{member.get('gelar', '-')}[/dim]",
        "",
        f"🏛️  {member.get('jabatan', '-')}",
        f"🎯 {member.get('fraksi', '-')}",
    ]
    if member.get("komisi"):
        lines.append(f"📋 {member['komisi']}")
    if member.get("is_pimpinan"):
        lines.append("[bold red]⭐ PIMPINAN[/bold red]")

    console.print(Panel(
        "\n".join(lines),
        title="👤 Anggota",
        border_style="cyan",
    ))


# =====================================================
# query_articles
# =====================================================
def query_articles(
    category: str | None = None,
    commission: str | None = None,
    limit: int = 20,
) -> list[dict]:
    if not _SUPABASE_ENABLED:
        return []
    sb = _sb_get_client()

    q = (
        sb.table("articles")
        .select(
            "id,title,excerpt,content_clean,canonical_url,thumbnail_url,"
            "author,published_at,relevance_score,curation_status,source_id"
        )
        .order("published_at", desc=True)
        .limit(limit)
    )
    rows = q.execute().data or []

    srcs = _fetch_all(sb, "media_sources", "id,name")
    name_by_id = {s["id"]: s.get("name") for s in srcs}
    for r in rows:
        r["source"] = {"name": name_by_id.get(r.get("source_id"), "?")}
        r["summary"] = r.get("excerpt")
        r["content"] = r.get("content_clean")
        r["link"] = r.get("canonical_url")
        r["image"] = r.get("thumbnail_url")
        r["date"] = r.get("published_at")

    return rows


def print_db_articles(
    category: str | None = None,
    commission: str | None = None,
    limit: int = 20,
):
    if not _SUPABASE_ENABLED:
        console.print("[yellow]Supabase tidak tersedia.[/yellow]")
        return

    try:
        arts = query_articles(category=category, commission=commission, limit=limit)
        if not arts:
            console.print("[yellow]Tidak ada artikel di database.[/yellow]")
            return

        t = Table(title=f"🗄️ Artikel di Database ({len(arts)})", expand=True)
        t.add_column("#", width=3, justify="right")
        t.add_column("Skor", width=6, justify="right", style="green")
        t.add_column("Status", width=12)
        t.add_column("Judul", overflow="fold")
        t.add_column("Sumber", width=20, style="cyan")
        for i, a in enumerate(arts, 1):
            t.add_row(
                str(i),
                str(a.get("relevance_score", "?")),
                (a.get("curation_status") or "?")[:10],
                (a.get("title") or "")[:60],
                (a.get("source") or {}).get("name", "?"),
            )
        console.print(t)
    except Exception as exc:
        console.print(f"[red]Gagal query artikel: {exc}[/red]")


# =====================================================
# print_category_breakdown — v6 (layout kompak tanpa bar)
# =====================================================
def _load_category_data(sb) -> dict:
    """Load semua data kategori — return dict siap render."""
    total_arts = _count_exact(sb, "articles")
    total_rels = _count_exact(sb, "article_categories")
    cat_rows = _fetch_all(sb, "dprd_categories", "id,slug,name")
    cat_ids = {r["id"]: r["slug"] for r in cat_rows}
    cat_names = {r["slug"]: r.get("name", r["slug"]) for r in cat_rows}

    rels = _fetch_all(sb, "article_categories", "category_id,is_primary")

    from collections import Counter
    total_per_cat = Counter()
    primary_per_cat = Counter()
    for r in rels:
        slug = cat_ids.get(r.get("category_id"))
        if not slug:
            continue
        total_per_cat[slug] += 1
        if r.get("is_primary"):
            primary_per_cat[slug] += 1

    return {
        "total_arts": total_arts,
        "total_rels": total_rels,
        "total_per_cat": total_per_cat,
        "primary_per_cat": primary_per_cat,
        "cat_names": cat_names,
    }


def print_category_breakdown():
    """Tampilkan breakdown kategori — layout kompak (max ~50 chars).

    Aman untuk terminal 80 cols. Tanpa bar chart.
    """
    if not _SUPABASE_ENABLED:
        console.print("[yellow]Supabase tidak tersedia.[/yellow]")
        return

    sb = _sb_get_client()
    data = _load_category_data(sb)

    total_arts = data["total_arts"]
    total_rels = data["total_rels"]
    total_per_cat = data["total_per_cat"]
    primary_per_cat = data["primary_per_cat"]
    cat_names = data["cat_names"]

    avg = total_rels / total_arts if total_arts else 0
    console.print(Panel.fit(
        f"[bold cyan]🏷️ Breakdown Kategori[/bold cyan]\n"
        f"[dim]Artikel: {total_arts} | Relasi: {total_rels} | "
        f"Rata-rata: {avg:.2f} kategori/artikel[/dim]",
        border_style="cyan",
    ))

    # Kolom ringkas — total ~50 chars
    t = Table(show_header=True, header_style="bold cyan", expand=False)
    t.add_column("#", width=2, justify="right")
    t.add_column("Kategori", width=24, overflow="ellipsis")
    t.add_column("Total", justify="right", width=5)
    t.add_column("%", justify="right", width=5)
    t.add_column("Pri", justify="right", width=4)

    for i, (slug, cnt) in enumerate(total_per_cat.most_common(), 1):
        pct = cnt / total_arts * 100 if total_arts else 0
        t.add_row(
            str(i),
            cat_names.get(slug, slug)[:24],
            str(cnt),
            f"{pct:.1f}",
            str(primary_per_cat.get(slug, 0)),
        )
    console.print(t)

    console.print(Panel(
        f"[bold]Total artikel:[/bold] {total_arts} | "
        f"[bold]Total relasi:[/bold] {total_rels} | "
        f"[bold]Primary/artikel:[/bold] 1",
        border_style="dim",
    ))


def print_category_breakdown_with_bar():
    """Versi dengan bar chart — hanya untuk terminal ≥100 cols.

    Jika terminal <100 cols, fallback ke versi kompak.
    """
    if not _SUPABASE_ENABLED:
        console.print("[yellow]Supabase tidak tersedia.[/yellow]")
        return

    if console.width < 100:
        console.print(
            "[dim]Terminal <100 cols — fallback ke layout kompak[/dim]"
        )
        print_category_breakdown()
        return

    sb = _sb_get_client()
    data = _load_category_data(sb)

    total_arts = data["total_arts"]
    total_rels = data["total_rels"]
    total_per_cat = data["total_per_cat"]
    primary_per_cat = data["primary_per_cat"]
    cat_names = data["cat_names"]

    avg = total_rels / total_arts if total_arts else 0
    console.print(Panel.fit(
        f"[bold cyan]🏷️ Breakdown Kategori (dengan Bar)[/bold cyan]\n"
        f"[dim]Artikel: {total_arts} | Relasi: {total_rels} | "
        f"Rata-rata: {avg:.2f} kategori/artikel[/dim]",
        border_style="cyan",
    ))

    # Layout lebar — hanya untuk terminal ≥100 cols
    t = Table(show_header=True, header_style="bold cyan", expand=False)
    t.add_column("#", width=2, justify="right")
    t.add_column("Kategori", width=28, overflow="ellipsis")
    t.add_column("Total", justify="right", width=6)
    t.add_column("%", justify="right", width=6)
    t.add_column("Pri", justify="right", width=5)
    t.add_column("Bar", width=20)

    for i, (slug, cnt) in enumerate(total_per_cat.most_common(), 1):
        pct = cnt / total_arts * 100 if total_arts else 0
        bar_len = max(1, int(pct * 20 / 100))
        bar = "█" * bar_len
        t.add_row(
            str(i),
            cat_names.get(slug, slug)[:28],
            str(cnt),
            f"{pct:.1f}",
            str(primary_per_cat.get(slug, 0)),
            f"[green]{bar}[/green]",
        )
    console.print(t)

    console.print(Panel(
        f"[bold]Total artikel:[/bold] {total_arts} | "
        f"[bold]Total relasi:[/bold] {total_rels} | "
        f"[bold]Primary/artikel:[/bold] 1",
        border_style="dim",
    ))