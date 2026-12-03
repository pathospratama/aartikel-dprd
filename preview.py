"""Tampilan preview premium pakai Rich: kartu 2 kolom, detail penuh, tabel.

Perubahan v2:
- Tambahan: panel status Supabase (artikel per status, top kategori, top komisi).
- Tambahan: print_cluster_summary() untuk lihat klaster berita multi-media.
- Semua fungsi lama dipertahankan (backward compatible).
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

# Supabase optional
try:
    from supabase_client import get_client as _sb_get_client, query_articles
    _SUPABASE_ENABLED = True
except ImportError:
    _SUPABASE_ENABLED = False
    _sb_get_client = query_articles = None

console = Console()


# =====================================================
# Image rendering (dipertahankan)
# =====================================================
def _try_render_image(url: str, width: int = 32) -> "Text | None":
    """Render gambar di terminal — 3 fallback: textual-image, Pillow, URL."""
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
# Banner & status (dipertahankan + upgrade)
# =====================================================
def print_banner():
    console.print(
        Panel.fit(
            "[bold cyan]🕵️  Scraper Berita DPRD Kuningan — Premium[/bold cyan]\n"
            "[dim]Filter skor 0-100 • 6 kategori • Supabase • Clustering[/dim]",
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
            str(db_saved), r.get("error") or "-"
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
                status,
                r["source"],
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
# Article card (dipertahankan + tambah kategori)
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

    # === TAMBAHAN v3: indikator anggota ===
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
    """Kartu artikel: gambar kiri, info kanan; detail lengkap di bawah."""
    title = Text(a.get("title") or "(tanpa judul)", style="bold white")

    image_block = None
    if a.get("image"):
        image_block = _try_render_image(a["image"])

    meta = _article_meta(a)
    summary = Text((a.get("summary") or "").strip(), style="dim")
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

    if a.get("content"):
        console.print(
            Panel(
                Text(a["content"], style="white"),
                title="[bold yellow]📄 Isi Lengkap[/bold yellow]",
                border_style="yellow",
                expand=True,
            )
        )

    # === Kategori domain ===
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

    # === TAMBAHAN v3: Panel Anggota DPRD Disebut ===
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

    # === Mapping Komisi/Fraksi/Dapil ===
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

    # === Galeri gambar ===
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
# Stats panel (dipertahankan + tambahan kategori/komisi)
# =====================================================
def print_stats_panel(stats: dict):
    """Tampilkan panel statistik di terminal."""
    sentiments = stats.get("sentiments", {})
    source_label = "Supabase" if stats.get("_source") == "supabase" else "Lokal"

    t = Table(
        title=f"📊 Statistik Dashboard ({source_label})",
        show_header=False, expand=True, border_style="cyan",
    )
    t.add_column("Metrik", style="bold")
    t.add_column("Nilai", justify="right")

    t.add_row("🏛️ Artikel Resmi DPRD", str(stats.get("official_count", 0)))
    t.add_row("📰 Artikel Media (terfilter)", str(stats.get("media_count", 0)))
    t.add_row("📊 Total Artikel", str(stats.get("total", 0)))
    t.add_row("😊 Sentimen Positif", f"[green]{sentiments.get('positif', 0)}[/green]")
    t.add_row("😟 Sentimen Negatif", f"[red]{sentiments.get('negatif', 0)}[/red]")
    t.add_row("😐 Netral", f"[yellow]{sentiments.get('netral', 0)}[/yellow]")

    # Status baru
    by_status = stats.get("by_status") or {}
    if by_status:
        t.add_row("✅ Auto Published", f"[green]{by_status.get('AUTO_PUBLISHED', 0)}[/green]")
        t.add_row("⏳ Pending Review", f"[yellow]{by_status.get('PENDING_REVIEW', 0)}[/yellow]")
        t.add_row("❌ Discarded", f"[red]{by_status.get('DISCARDED', 0)}[/red]")

    console.print(t)

    # Panel kategori
    by_cat = stats.get("by_category") or {}
    if by_cat:
        cat_table = Table(title="🏷️ Top Kategori Domain", show_header=True, expand=True)
        cat_table.add_column("Kategori", style="cyan")
        cat_table.add_column("Jumlah", justify="right", style="green")
        for name, cnt in list(by_cat.items())[:6]:
            cat_table.add_row(str(name), str(cnt))
        console.print(cat_table)

    # Panel komisi
    by_com = stats.get("by_commission") or {}
    if by_com:
        com_table = Table(title="🏛️ Top Komisi/AKD", show_header=True, expand=True)
        com_table.add_column("Komisi", style="blue")
        com_table.add_column("Jumlah", justify="right", style="green")
        for name, cnt in list(by_com.items())[:8]:
            com_table.add_row(str(name), str(cnt))
        console.print(com_table)


# =====================================================
# FUNGSI BARU: Supabase query & cluster
# =====================================================
def print_cluster_summary(limit: int = 10):
    """Tampilkan klaster berita multi-media dari Supabase."""
    if not _SUPABASE_ENABLED:
        console.print("[yellow]Supabase tidak tersedia — tidak bisa query klaster.[/yellow]")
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

def print_member_panel(member: dict):
    """Tampilkan panel profil anggota."""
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

def print_db_articles(category: str | None = None,
                       commission: str | None = None,
                       limit: int = 20):
    """Tampilkan artikel yang sudah tersimpan di Supabase."""
    if not _SUPABASE_ENABLED:
        console.print("[yellow]Supabase tidak tersedia.[/yellow]")
        return

    try:
        arts = query_articles(
            category=category, commission=commission, limit=limit,
        )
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
                a.get("curation_status", "?")[:10],
                (a.get("title") or "")[:60],
                (a.get("source") or {}).get("name", "?"),
            )
        console.print(t)
    except Exception as exc:
        console.print(f"[red]Gagal query artikel: {exc}[/red]")