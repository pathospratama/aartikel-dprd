"""Fix data dprd_members: isi commission_id, faction_id, partai
dari master data & pattern-matching jabatan.

Jalankan: python fix_members_data.py
"""
import logging
import re

logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(message)s")
log = logging.getLogger("fix-members")

from supabase_client import get_client


# =====================================================
# MAP: komisi text → code
# =====================================================
KOMISI_MAP = {
    "KOMISI_1": ["komisi i", "komisi 1", "komisi satu"],
    "KOMISI_2": ["komisi ii", "komisi 2", "komisi dua"],
    "KOMISI_3": ["komisi iii", "komisi 3", "komisi tiga"],
    "KOMISI_4": ["komisi iv", "komisi 4", "komisi empat"],
    "BANGGAR": ["banggar", "badan anggaran"],
    "BK": ["badan kehormatan", "bk"],
    "BAPEMPERDA": ["bapemperda"],
    "PANSUS": ["pansus"],
}

# =====================================================
# MAP: partai keyword → faction short_name
# =====================================================
PARTAI_TO_FACTION = {
    "pdip": "F-PDIP",
    "pdi perjuangan": "F-PDIP",
    "pdi-p": "F-PDIP",
    "golkar": "F-GOLKAR",
    "partai golkar": "F-GOLKAR",
    "gerindra": "F-GERINDRA",
    "partai gerindra": "F-GERINDRA",
    "pks": "F-PKS",
    "keadilan sejahtera": "F-PKS",
    "pkb": "F-PKB",
    "kebangkitan bangsa": "F-PKB",
    "demokrat": "F-DEMOKRAT",
    "partai demokrat": "F-DEMOKRAT",
    "pan": "F-PAN",
    "amanat nasional": "F-PAN",
    "nasdem": "F-NASDEM",
    "nasional demokrat": "F-NASDEM",
    "ppp": "F-PPP",
    "persatuan pembangunan": "F-PPP",
}


def detect_komisi_from_jabatan(jabatan: str) -> str | None:
    """Deteksi kode komisi dari teks jabatan."""
    if not jabatan:
        return None
    jab_lower = jabatan.lower()
    for code, keywords in KOMISI_MAP.items():
        for kw in keywords:
            if kw in jab_lower:
                return code
    return None


def detect_fraksi_from_partai(partai: str) -> str | None:
    """Deteksi short_name fraksi dari nama partai."""
    if not partai:
        return None
    partai_lower = partai.lower().strip()
    # Exact match dulu
    if partai_lower in PARTAI_TO_FACTION:
        return PARTAI_TO_FACTION[partai_lower]
    # Substring
    for keyword, faction in PARTAI_TO_FACTION.items():
        if keyword in partai_lower:
            return faction
    return None


def main():
    sb = get_client()

    print("=" * 70)
    print("🔧 FIX dprd_members DATA")
    print("=" * 70)

    # =====================================================
    # 1. Load master
    # =====================================================
    print("\n[1] Load master data...")
    comm_res = sb.table("dprd_commissions").select("id, code").execute()
    fact_res = sb.table("dprd_factions").select("id, short_name").execute()
    
    comm_map = {r["code"]: r["id"] for r in comm_res.data}
    fact_map = {r["short_name"]: r["id"] for r in fact_res.data}
    
    print(f"   Commissions: {len(comm_map)}")
    print(f"   Factions:    {len(fact_map)}")
    
    if not comm_map or not fact_map:
        print("❌ Master kosong — jalankan: python main.py --seed")
        return

    # =====================================================
    # 2. Load semua members
    # =====================================================
    print("\n[2] Load semua dprd_members...")
    members_res = sb.table("dprd_members").select(
        "id, full_name, gelar, jabatan, komisi, fraksi, partai, "
        "commission_id, faction_id, is_pimpinan"
    ).execute()
    members = members_res.data or []
    print(f"   Total: {len(members)}")

    # =====================================================
    # 3. Tentukan update untuk tiap member
    # =====================================================
    print("\n[3] Hitung update yang diperlukan...")
    updates = []
    
    for m in members:
        patch = {}
        mid = m["id"]
        name = m.get("full_name", "?")
        jabatan = m.get("jabatan") or ""

        # === COMMISSION ===
        if not m.get("commission_id"):
            # Coba dari komisi text dulu
            komisi_text = m.get("komisi")
            comm_code = None
            if komisi_text:
                comm_code = komisi_text.upper()
                if comm_code not in comm_map:
                    # fuzzy
                    for code in comm_map.keys():
                        if code.lower() in komisi_text.lower() or \
                           komisi_text.lower() in code.lower():
                            comm_code = code
                            break
            # Kalau masih kosong, coba dari jabatan (ketua komisi I, dst)
            if not comm_code:
                comm_code = detect_komisi_from_jabatan(jabatan)
            
            if comm_code and comm_code in comm_map:
                patch["commission_id"] = comm_map[comm_code]
                if not komisi_text:
                    patch["komisi"] = comm_code

        # === FACTION ===
        if not m.get("faction_id"):
            # Coba dari fraksi text dulu
            fraksi_text = m.get("fraksi")
            fact_short = None
            if fraksi_text:
                # Exact
                if fraksi_text in fact_map:
                    fact_short = fraksi_text
                else:
                    # Fuzzy match
                    fraksi_clean = fraksi_text.lower().replace("fraksi", "").strip()
                    for short in fact_map.keys():
                        # F-PDIP → pdip
                        short_clean = short.replace("F-", "").lower()
                        if short_clean in fraksi_clean or fraksi_clean in short_clean:
                            fact_short = short
                            break
            # Kalau masih kosong, coba dari partai
            if not fact_short and m.get("partai"):
                fact_short = detect_fraksi_from_partai(m["partai"])
            
            if fact_short and fact_short in fact_map:
                patch["faction_id"] = fact_map[fact_short]
                if not fraksi_text:
                    patch["fraksi"] = fact_short

        # === PARTAI (backfill dari faction) ===
        if not m.get("partai") and m.get("faction_id"):
            # Reverse: faction_id → partai name
            for short, fid in fact_map.items():
                if fid == m["faction_id"]:
                    # F-PDIP → PDI Perjuangan
                    partai_name = short.replace("F-", "").replace("-", " ").title()
                    patch["partai"] = partai_name
                    break

        if patch:
            updates.append({"id": mid, "name": name, "patch": patch})

    print(f"   Akan update: {len(updates)} dari {len(members)} members")
    
    # Preview
    print("\n   Preview 10 pertama:")
    for u in updates[:10]:
        print(f"     • {u['name']}: {u['patch']}")

    if not updates:
        print("\n✅ Semua data sudah lengkap, tidak ada update")
        return

    # =====================================================
    # 4. Apply updates
    # =====================================================
    print(f"\n[4] Apply {len(updates)} update...")
    success = 0
    failed = 0
    for u in updates:
        try:
            sb.table("dprd_members").update(u["patch"]).eq(
                "id", u["id"]
            ).execute()
            success += 1
        except Exception as exc:
            failed += 1
            log.warning(f"   ❌ {u['name']}: {exc}")

    print(f"   ✅ Success: {success}")
    print(f"   ❌ Failed:  {failed}")

    # =====================================================
    # 5. Verifikasi
    # =====================================================
    print("\n[5] Verifikasi akhir:")
    final = sb.table("dprd_members").select(
        "commission_id, faction_id, partai"
    ).execute()
    data = final.data or []
    
    n_comm = sum(1 for m in data if m.get("commission_id"))
    n_fact = sum(1 for m in data if m.get("faction_id"))
    n_part = sum(1 for m in data if m.get("partai"))
    total = len(data)
    
    print(f"   Total members:        {total}")
    print(f"   Punya commission_id:  {n_comm}/{total} ({n_comm*100//max(total,1)}%)")
    print(f"   Punya faction_id:     {n_fact}/{total} ({n_fact*100//max(total,1)}%)")
    print(f"   Punya partai:         {n_part}/{total} ({n_part*100//max(total,1)}%)")

    print("\n" + "=" * 70)
    if n_comm == total and n_fact == total:
        print("🎉 SELESAI — semua data lengkap!")
    else:
        print(f"⚠️  Selesai — masih ada {total - n_comm} tanpa komisi, {total - n_fact} tanpa fraksi")
        print("   Sisa yang kosong mungkin butuh input manual.")
    print("=" * 70)


if __name__ == "__main__":
    main()