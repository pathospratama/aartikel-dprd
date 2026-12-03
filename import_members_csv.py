"""Import anggota DPRD dari CSV — fix data corrupt di Supabase.

Disesuaikan dengan struktur DB aktual:
- dprd_factions: id, short_name, full_name, period_year, accent_color
  (TIDAK ada kolom 'code')
- dprd_members: sudah di-reset (fraksi=NULL, faction_id=NULL)

Usage:
    python import_members_csv.py "gelar,nama,bagian,fraksi partai.txt" --dry-run
    python import_members_csv.py "gelar,nama,bagian,fraksi partai.txt"
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

console = Console()


# =====================================================
# Mapping partai (dari CSV) → short_name fraksi di DB
# =====================================================
# Struktur CSV: "Fraksi X / Partai Y" → bagian kanan = nama partai
PARTAI_NORMALIZE = {
    # PDI Perjuangan
    "pdi perjuangan": "PDI Perjuangan",
    "pdip": "PDI Perjuangan",
    "pdi-p": "PDI Perjuangan",
    "pdi": "PDI Perjuangan",
    # Golkar
    "partai golkar": "Partai Golkar",
    "golkar": "Partai Golkar",
    "partai golongan karya": "Partai Golkar",
    # Gerindra
    "partai gerindra": "Partai Gerindra",
    "gerindra": "Partai Gerindra",
    # PKS
    "pks": "PKS",
    "partai keadilan sejahtera": "PKS",
    # PKB
    "pkb": "PKB",
    "partai kebangkitan bangsa": "PKB",
    # Demokrat
    "partai demokrat": "Partai Demokrat",
    "demokrat": "Partai Demokrat",
    # PAN
    "pan": "PAN",
    "partai amanat nasional": "PAN",
    # NasDem
    "partai nasdem": "Partai NasDem",
    "nasdem": "Partai NasDem",
    "partai nasional demokrat": "Partai NasDem",
    # PPP
    "ppp": "PPP",
    "partai persatuan pembangunan": "PPP",
}

# Canonical partai → short_name di dprd_factions
# (Berdasarkan output DB: id 1-9)
PARTAI_TO_FACTION = {
    "PDI Perjuangan": "F-PDIP",
    "Partai Golkar":  "F-GOLKAR",
    "Partai Gerindra": "F-GERINDRA",
    "PKS":            "F-PKS",
    "PKB":            "F-PKB",
    "Partai Demokrat": "F-DEMOKRAT",
    "PAN":            "F-PAN",
    "Partai NasDem":  "F-NASDEM",
    "PPP":            "F-PPP",
}


def parse_fraksi_partai(raw: str) -> tuple[str | None, str | None]:
    """Parse 'Fraksi Golkar / Partai Golkar' → ('Partai Golkar', 'F-GOLKAR').

    Return (partai_display, faction_short_name) atau (None, None) untuk ASN.
    """
    raw = (raw or "").strip()
    if not raw:
        return (None, None)
    if "ASN" in raw.upper():
        return (None, None)

    # Format CSV: "Fraksi X / Partai Y"
    if "/" not in raw:
        return (None, None)

    parts = [p.strip() for p in raw.split("/", 1)]
    partai_raw = parts[1] if len(parts) > 1 else ""

    # Normalisasi
    key = partai_raw.strip().lower()
    partai_canonical = PARTAI_NORMALIZE.get(key)

    if not partai_canonical:
        return (partai_raw, None)  # partai tetap disimpan, tapi fraksi unknown

    faction_short = PARTAI_TO_FACTION.get(partai_canonical)
    return (partai_canonical, faction_short)


# =====================================================
# Load factions dari DB
# =====================================================
def load_factions(sb) -> dict[str, dict]:
    """Load dprd_factions → lookup short_name → row."""
    try:
        rows = (
            sb.table("dprd_factions")
            .select("id,short_name,full_name")
            .execute()
            .data or []
        )
    except Exception as exc:
        console.print(f"[red]❌ Gagal load factions: {exc}[/red]")
        return {}

    lookup = {}
    for r in rows:
        short = (r.get("short_name") or "").strip()
        if short:
            lookup[short.upper()] = {
                "id": r["id"],
                "short_name": short,
                "full_name": r.get("full_name"),
            }
    return lookup


def load_members(sb) -> dict[str, dict]:
    """Load dprd_members, index by full_name lowercase."""
    try:
        rows = (
            sb.table("dprd_members")
            .select("id,full_name,gelar,partai,fraksi,faction_id,jabatan")
            .execute()
            .data or []
        )
    except Exception as exc:
        console.print(f"[red]❌ Gagal load members: {exc}[/red]")
        return {}

    by_name = {}
    for r in rows:
        name = (r.get("full_name") or "").strip().lower()
        if name:
            by_name[name] = r
    return by_name


# =====================================================
# Main
# =====================================================
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("csv_path", help="Path ke CSV file")
    parser.add_argument("--dry-run", action="store_true", help="Preview saja")
    parser.add_argument("--force", action="store_true",
                        help="Overwrite even if sudah sama")
    args = parser.parse_args()

    csv_path = Path(args.csv_path)
    if not csv_path.exists():
        console.print(f"[red]❌ File tidak ada: {csv_path}[/red]")
        sys.exit(1)

    # === Connect ===
    try:
        from supabase_client import get_client
        sb = get_client()
    except Exception as exc:
        console.print(f"[red]❌ Gagal koneksi Supabase: {exc}[/red]")
        sys.exit(1)

    # === Step 1: Load factions ===
    console.print(Panel.fit(
        "[bold cyan]📋 Step 1: Load dprd_factions[/bold cyan]",
        border_style="cyan",
    ))
    factions = load_factions(sb)
    console.print(f"  ✅ {len(factions)} factions loaded:")
    for short, info in sorted(factions.items()):
        console.print(
            f"     • {info['short_name']:15s} (id={info['id']}) → {info['full_name']}"
        )

    if not factions:
        console.print("[red]❌ Tidak ada factions — abort[/red]")
        sys.exit(1)

    # === Step 2: Parse CSV ===
    console.print(Panel.fit(
        "[bold cyan]📄 Step 2: Parse CSV[/bold cyan]",
        border_style="cyan",
    ))
    rows = []
    asn = []
    unmatched = []

    with open(csv_path, encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for raw in reader:
            nama = (raw.get("nama") or "").strip()
            if not nama:
                continue

            fraksi_raw = raw.get("fraksi partai") or ""
            partai, faction_short = parse_fraksi_partai(fraksi_raw)

            if partai is None and faction_short is None:
                asn.append(nama)
                continue

            if not faction_short:
                unmatched.append({
                    "nama": nama,
                    "raw": fraksi_raw,
                    "reason": f"partai '{partai}' tidak ada di mapping",
                })
                continue

            faction = factions.get(faction_short.upper())
            if not faction:
                unmatched.append({
                    "nama": nama,
                    "raw": fraksi_raw,
                    "reason": f"faction '{faction_short}' tidak ada di DB",
                })
                continue

            rows.append({
                "nama": nama,
                "partai": partai,
                "fraksi": faction["short_name"],
                "faction_id": faction["id"],
            })

    console.print(f"  ✅ Parsed: {len(rows)} anggota siap update")
    console.print(f"  ⏭️  Skip ASN: {len(asn)} → {', '.join(asn) if asn else '-'}")
    if unmatched:
        console.print(f"  [yellow]⚠️  Tidak match: {len(unmatched)}[/yellow]")
        for u in unmatched:
            console.print(f"     • {u['nama']}: {u['reason']}")

    # === Step 3: Match ke members DB ===
    console.print(Panel.fit(
        "[bold cyan]🔗 Step 3: Match ke dprd_members[/bold cyan]",
        border_style="cyan",
    ))
    members_by_name = load_members(sb)
    console.print(f"  Loaded {len(members_by_name)} members dari DB")

    to_update = []
    not_found = []
    for r in rows:
        key = r["nama"].lower()
        member = members_by_name.get(key)
        if not member:
            not_found.append(r["nama"])
            continue

        current = {
            "partai": member.get("partai"),
            "fraksi": member.get("fraksi"),
            "faction_id": member.get("faction_id"),
        }
        target = {
            "partai": r["partai"],
            "fraksi": r["fraksi"],
            "faction_id": r["faction_id"],
        }
        needs_update = args.force or any(
            current[k] != target[k] for k in target
        )

        to_update.append({
            "id": member["id"],
            "nama": member["full_name"],
            "current": current,
            "target": target,
            "needs_update": needs_update,
        })

    if not_found:
        console.print(
            f"  [yellow]⚠️  {len(not_found)} nama di CSV tidak ada di DB:[/yellow]"
        )
        for n in not_found:
            console.print(f"     • {n}")

    need = sum(1 for r in to_update if r["needs_update"])
    console.print(
        f"  ✅ {len(to_update)} match, [bold]{need}[/bold] perlu update"
    )

    # === Step 4: Preview ===
    if to_update:
        console.print(Panel.fit(
            "[bold cyan]📋 Step 4: Preview perubahan[/bold cyan]",
            border_style="cyan",
        ))
        t = Table(show_header=True, header_style="bold cyan")
        t.add_column("ID", width=4, justify="right")
        t.add_column("Nama", style="cyan", overflow="fold")
        t.add_column("Partai", overflow="fold")
        t.add_column("Fraksi", overflow="fold")
        t.add_column("Status", width=12, justify="center")

        for r in to_update:
            old_p = r["current"]["partai"] or "-"
            new_p = r["target"]["partai"] or "-"
            old_f = r["current"]["fraksi"] or "-"
            new_f = r["target"]["fraksi"] or "-"

            if old_p == new_p and old_f == new_f:
                status = "[dim]skip[/dim]"
            elif old_f == "-":
                status = "[green]NEW[/green]"
            else:
                status = "[yellow]FIX[/yellow]"

            t.add_row(
                str(r["id"]), r["nama"],
                f"{old_p} → [green]{new_p}[/green]",
                f"{old_f} → [green]{new_f}[/green]",
                status,
            )
        console.print(t)

    if args.dry_run:
        console.print(
            "\n[yellow]🔍 DRY RUN — tidak ada perubahan disimpan[/yellow]"
        )
        return

    # === Step 5: Apply ===
    console.print(Panel.fit(
        "[bold cyan]💾 Step 5: Update DB[/bold cyan]",
        border_style="cyan",
    ))
    updated = 0
    failed = 0
    skipped = 0

    for r in to_update:
        if not r["needs_update"]:
            skipped += 1
            continue
        try:
            sb.table("dprd_members").update(r["target"]).eq(
                "id", r["id"]
            ).execute()
            updated += 1
            console.print(
                f"  ✅ [{r['id']:>2}] {r['nama']:30s} → "
                f"{r['target']['fraksi']:12s} | {r['target']['partai']}"
            )
        except Exception as exc:
            failed += 1
            console.print(f"  [red]❌ [{r['id']}] {r['nama']}: {exc}[/red]")

    console.print(
        f"\n[green]✅ Updated: {updated}[/green] | "
        f"[yellow]⏭️  Skipped: {skipped}[/yellow] | "
        f"[red]❌ Failed: {failed}[/red]"
    )

    # === Step 6: Verify ===
    console.print(Panel.fit(
        "[bold cyan]🔬 Step 6: Verifikasi final[/bold cyan]",
        border_style="cyan",
    ))
    try:
        final = (
            sb.table("dprd_members")
            .select("id,full_name,partai,fraksi,faction_id,jabatan")
            .execute()
            .data or []
        )
        total = len(final)
        filled_partai = sum(1 for r in final if r.get("partai"))
        filled_fraksi = sum(1 for r in final if r.get("fraksi"))
        filled_fid = sum(1 for r in final if r.get("faction_id"))

        console.print(f"  Total members:      {total}")
        console.print(f"  Punya partai:       [green]{filled_partai}[/green]")
        console.print(f"  Punya fraksi:       [green]{filled_fraksi}[/green]")
        console.print(f"  Punya faction_id:   [green]{filled_fid}[/green]")

        if filled_fid == total:
            console.print(
                "[bold green]✅ SEMUA anggota punya faction_id[/bold green]"
            )
        else:
            console.print(
                f"[yellow]⚠️  {total - filled_fid} anggota tanpa faction_id "
                f"(staf ASN — normal)[/yellow]"
            )

        # Sampel verify — sesuai CSV master
        console.print("\n[cyan]Sampel cek (vs CSV master):[/cyan]")
        samples = {
            "Raka Maulana Wijaya": "F-GOLKAR",
            "Eman Suherman":       "F-GERINDRA",
            "Tika Evian":          "F-PDIP",
            "Rohaman":             "F-PDIP",
            "Dede Ismail":         "F-GERINDRA",
            "Atif Mukhlis":        "F-PDIP",
            "Peri Arianto":        "F-PDIP",
            "Jajang Jana":         "F-PKS",
            "Nuzul Rachdy":        "F-PDIP",
        }
        by_name = {(r["full_name"] or "").lower(): r for r in final}
        all_ok = True
        for name, expected in samples.items():
            row = by_name.get(name.lower())
            if not row:
                console.print(f"  [red]✗ {name}: tidak ada di DB[/red]")
                all_ok = False
                continue
            actual = row.get("fraksi")
            if actual == expected:
                console.print(
                    f"  [green]✓[/green] {name:25s} → {actual:12s} "
                    f"({row.get('partai')})"
                )
            else:
                console.print(
                    f"  [red]✗[/red] {name:25s} → {actual or 'NULL':12s} "
                    f"(expected {expected})"
                )
                all_ok = False

        if all_ok:
            console.print("\n[bold green]🎉 SEMUA SAMPEL SESUAI CSV MASTER[/bold green]")
    except Exception as exc:
        console.print(f"[red]❌ Verify gagal: {exc}[/red]")


if __name__ == "__main__":
    main()