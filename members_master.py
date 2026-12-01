"""Master data anggota DPRD Kuningan & ASN Sekretariat DPRD.

Sumber: daftar_dprd_setwan_kuningan.csv
Format nama: normalized (tanpa gelar) + aliases (dengan gelar, nama pendek, dll.)
"""

# =====================================================
# MASTER DATA ANGGOTA DPRD KUNINGAN
# =====================================================
MEMBERS_MASTER = [
    # === PIMPINAN DPRD ===
    {
        "full_name": "Nuzul Rachdy",
        "gelar": "S.E.",
        "jabatan": "Ketua DPRD",
        "komisi": None,
        "fraksi": "Fraksi PDI Perjuangan",
        "partai": "PDI Perjuangan",
        "aliases": ["Nuzul Rachdy", "Nuzul", "Ketua DPRD Kuningan"],
        "is_pimpinan": True,
        "is_active": True,
    },
    {
        "full_name": "Ujang Kosasih",
        "gelar": "Drs., H., M.Si.",
        "jabatan": "Wakil Ketua I DPRD",
        "komisi": None,
        "fraksi": "Fraksi PKB",
        "partai": "PKB",
        "aliases": ["Ujang Kosasih", "Ujang", "Wakil Ketua I DPRD"],
        "is_pimpinan": True,
        "is_active": True,
    },
    {
        "full_name": "Dwi Basyuni Natsir",
        "gelar": "H., Lc.",
        "jabatan": "Wakil Ketua II DPRD",
        "komisi": None,
        "fraksi": "Fraksi PKS",
        "partai": "PKS",
        "aliases": ["Dwi Basyuni Natsir", "Dwi Basyuni", "Wakil Ketua II DPRD"],
        "is_pimpinan": True,
        "is_active": True,
    },
    {
        "full_name": "Saw Tresna Septiani",
        "gelar": "S.H.",
        "jabatan": "Wakil Ketua III DPRD",
        "komisi": None,
        "fraksi": "Fraksi Golkar",
        "partai": "Partai Golkar",
        "aliases": ["Saw Tresna Septiani", "Saw Tresna", "Wakil Ketua III DPRD"],
        "is_pimpinan": True,
        "is_active": True,
    },

    # === KOMISI I ===
    {
        "full_name": "Rohaman", "gelar": "-",
        "jabatan": "Ketua Komisi I", "komisi": "KOMISI_1",
        "fraksi": "Fraksi PDI Perjuangan", "partai": "PDI Perjuangan",
        "aliases": ["Rohaman", "Ketua Komisi I"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Doni Nur Kamaludin", "gelar": "-",
        "jabatan": "Wakil Ketua Komisi I", "komisi": "KOMISI_1",
        "fraksi": "Fraksi Golkar", "partai": "Partai Golkar",
        "aliases": ["Doni Nur Kamaludin", "Doni Nur", "Doni"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Dede Ismail", "gelar": "H., S.I.P.",
        "jabatan": "Sekretaris Komisi I", "komisi": "KOMISI_1",
        "fraksi": "Fraksi Gerindra", "partai": "Partai Gerindra",
        "aliases": ["Dede Ismail", "Dede"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Harnida Darius Haryanto", "gelar": "S.H.",
        "jabatan": "Anggota Komisi I", "komisi": "KOMISI_1",
        "fraksi": "Fraksi Golkar", "partai": "Partai Golkar",
        "aliases": ["Harnida Darius Haryanto", "Harnida Darius", "Harnida"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Uba Subari", "gelar": "H.",
        "jabatan": "Anggota Komisi I", "komisi": "KOMISI_1",
        "fraksi": "Fraksi Amanat Restorasi", "partai": "PAN",
        "aliases": ["Uba Subari", "Uba"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Chartam Sulaiman", "gelar": "H., S.T.",
        "jabatan": "Anggota Komisi I", "komisi": "KOMISI_1",
        "fraksi": "Fraksi Amanat Restorasi", "partai": "Partai NasDem",
        "aliases": ["Chartam Sulaiman", "Chartam"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Agus Sugiono", "gelar": "Dr., S.E., M.M., Ak.",
        "jabatan": "Anggota Komisi I", "komisi": "KOMISI_1",
        "fraksi": "Fraksi Gerindra", "partai": "Partai Gerindra",
        "aliases": ["Agus Sugiono", "Agus"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Kokom Komariyah", "gelar": "Hj.",
        "jabatan": "Anggota Komisi I", "komisi": "KOMISI_1",
        "fraksi": "Fraksi PKS", "partai": "PKS",
        "aliases": ["Kokom Komariyah", "Kokom"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Lia Yulianengsih", "gelar": "A.Md.Keb.",
        "jabatan": "Anggota Komisi I", "komisi": "KOMISI_1",
        "fraksi": "Fraksi PDI Perjuangan", "partai": "PDI Perjuangan",
        "aliases": ["Lia Yulianengsih", "Lia"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Inayah Hadiatnika", "gelar": "Hj., S.Pd.I.",
        "jabatan": "Anggota Komisi I", "komisi": "KOMISI_1",
        "fraksi": "Fraksi PKB", "partai": "PKB",
        "aliases": ["Inayah Hadiatnika", "Inayah"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Susanto", "gelar": "-",
        "jabatan": "Anggota Komisi I", "komisi": "KOMISI_1",
        "fraksi": "Fraksi PKB", "partai": "PKB",
        "aliases": ["Susanto"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Ikah Nurbarkah", "gelar": "S.E.",
        "jabatan": "Anggota Komisi I", "komisi": "KOMISI_1",
        "fraksi": "Fraksi Persatuan Pembangunan Demokrat", "partai": "Partai Demokrat",
        "aliases": ["Ikah Nurbarkah", "Ikah"],
        "is_pimpinan": False, "is_active": True,
    },

    # === KOMISI II ===
    {
        "full_name": "Jajang Jana", "gelar": "H., S.H.I.",
        "jabatan": "Ketua Komisi II", "komisi": "KOMISI_2",
        "fraksi": "Fraksi PKS", "partai": "PKS",
        "aliases": ["Jajang Jana", "Jajang"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Tika Evian", "gelar": "-",
        "jabatan": "Wakil Ketua Komisi II", "komisi": "KOMISI_2",
        "fraksi": "Fraksi PDI Perjuangan", "partai": "PDI Perjuangan",
        "aliases": ["Tika Evian", "Tika"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Reni Parlina", "gelar": "S.E., S.Y.",
        "jabatan": "Sekretaris Komisi II", "komisi": "KOMISI_2",
        "fraksi": "Fraksi Persatuan Pembangunan Demokrat", "partai": "Partai Demokrat",
        "aliases": ["Reni Parlina", "Reni"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Rana Suparman", "gelar": "S.Sos.",
        "jabatan": "Anggota Komisi II", "komisi": "KOMISI_2",
        "fraksi": "Fraksi PDI Perjuangan", "partai": "PDI Perjuangan",
        "aliases": ["Rana Suparman", "Rana"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Ali Akbar", "gelar": "-",
        "jabatan": "Anggota Komisi II", "komisi": "KOMISI_2",
        "fraksi": "Fraksi Persatuan Pembangunan Demokrat", "partai": "PPP",
        "aliases": ["Ali Akbar", "Ali"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Moch. Gozali", "gelar": "Drs., H., M.Si.",
        "jabatan": "Anggota Komisi II", "komisi": "KOMISI_2",
        "fraksi": "Fraksi PKB", "partai": "PKB",
        "aliases": ["Moch. Gozali", "Moch Gozali", "Gozali"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Wawan Romliansah", "gelar": "S.Pd.I.",
        "jabatan": "Anggota Komisi II", "komisi": "KOMISI_2",
        "fraksi": "Fraksi PKS", "partai": "PKS",
        "aliases": ["Wawan Romliansah", "Wawan"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Dewi Anggraeni Firdaus", "gelar": "S.E., S.Pd.",
        "jabatan": "Anggota Komisi II", "komisi": "KOMISI_2",
        "fraksi": "Fraksi Amanat Restorasi", "partai": "Partai NasDem",
        "aliases": ["Dewi Anggraeni Firdaus", "Dewi Anggraeni", "Dewi"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Saodah", "gelar": "Hj., S.ST.",
        "jabatan": "Anggota Komisi II", "komisi": "KOMISI_2",
        "fraksi": "Fraksi Golkar", "partai": "Partai Golkar",
        "aliases": ["Saodah"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Sri Laelasari", "gelar": "-",
        "jabatan": "Anggota Komisi II", "komisi": "KOMISI_2",
        "fraksi": "Fraksi Gerindra", "partai": "Partai Gerindra",
        "aliases": ["Sri Laelasari", "Sri Laela"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Wiwin", "gelar": "M.Pd.",
        "jabatan": "Anggota Komisi II", "komisi": "KOMISI_2",
        "fraksi": "Fraksi Amanat Restorasi", "partai": "PAN",
        "aliases": ["Wiwin"],
        "is_pimpinan": False, "is_active": True,
    },

    # === KOMISI III ===
    {
        "full_name": "Didit Pamungkas", "gelar": "H., S.E., M.M.",
        "jabatan": "Ketua Komisi III", "komisi": "KOMISI_3",
        "fraksi": "Fraksi Golkar", "partai": "Partai Golkar",
        "aliases": ["Didit Pamungkas", "Didit"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Lin Yulyanti", "gelar": "Hj., S.E.",
        "jabatan": "Sekretaris Komisi III", "komisi": "KOMISI_3",
        "fraksi": "Fraksi Amanat Restorasi", "partai": "PAN",
        "aliases": ["Lin Yulyanti", "Lin"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Toto Tohari", "gelar": "S.E.",
        "jabatan": "Anggota Komisi III", "komisi": "KOMISI_3",
        "fraksi": "Fraksi Gerindra", "partai": "Partai Gerindra",
        "aliases": ["Toto Tohari", "Toto"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Saipuddin", "gelar": "S.Si.",
        "jabatan": "Anggota Komisi III", "komisi": "KOMISI_3",
        "fraksi": "Fraksi PKS", "partai": "PKS",
        "aliases": ["Saipuddin"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Peri Arianto", "gelar": "S.Kom.",
        "jabatan": "Anggota Komisi III", "komisi": "KOMISI_3",
        "fraksi": "Fraksi PDI Perjuangan", "partai": "PDI Perjuangan",
        "aliases": ["Peri Arianto", "Peri"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Momon Suherman", "gelar": "Drs., H.",
        "jabatan": "Anggota Komisi III", "komisi": "KOMISI_3",
        "fraksi": "Fraksi Persatuan Pembangunan Demokrat", "partai": "PPP",
        "aliases": ["Momon Suherman", "Momon"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Hariri", "gelar": "H.",
        "jabatan": "Anggota Komisi III", "komisi": "KOMISI_3",
        "fraksi": "Fraksi PKB", "partai": "PKB",
        "aliases": ["Hariri"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Atif Mukhlis", "gelar": "H., S.Ag., M.Si.",
        "jabatan": "Anggota Komisi III", "komisi": "KOMISI_3",
        "fraksi": "Fraksi PDI Perjuangan", "partai": "PDI Perjuangan",
        "aliases": ["Atif Mukhlis", "Atif"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Uus Yusuf", "gelar": "S.E.",
        "jabatan": "Anggota Komisi III", "komisi": "KOMISI_3",
        "fraksi": "Fraksi Persatuan Pembangunan Demokrat", "partai": "PPP",
        "aliases": ["Uus Yusuf", "Uus"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Titi Huryasih", "gelar": "Hj.",
        "jabatan": "Anggota Komisi III", "komisi": "KOMISI_3",
        "fraksi": "Fraksi PKB", "partai": "PKB",
        "aliases": ["Titi Huryasih", "Titi"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Eman Suherman", "gelar": "H., S.H., M.H.",
        "jabatan": "Anggota Komisi III", "komisi": "KOMISI_3",
        "fraksi": "Fraksi Gerindra", "partai": "Partai Gerindra",
        "aliases": ["Eman Suherman", "Eman"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Raka Maulana Wijaya", "gelar": "-",
        "jabatan": "Anggota Komisi III", "komisi": "KOMISI_3",
        "fraksi": "Fraksi Golkar", "partai": "Partai Golkar",
        "aliases": ["Raka Maulana Wijaya", "Raka Maulana", "Raka"],
        "is_pimpinan": False, "is_active": True,
    },

    # === KOMISI IV ===
    {
        "full_name": "Neneng Hermawati", "gelar": "Hj., S.E., M.A.",
        "jabatan": "Ketua Komisi IV", "komisi": "KOMISI_4",
        "fraksi": "Fraksi PKB", "partai": "PKB",
        "aliases": ["Neneng Hermawati", "Neneng"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Yaya", "gelar": "S.E.",
        "jabatan": "Wakil Ketua Komisi IV", "komisi": "KOMISI_4",
        "fraksi": "Fraksi PKS", "partai": "PKS",
        "aliases": ["Yaya"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Rosalina Devi Yanti", "gelar": "S.ST.",
        "jabatan": "Sekretaris Komisi IV", "komisi": "KOMISI_4",
        "fraksi": "Fraksi PDI Perjuangan", "partai": "PDI Perjuangan",
        "aliases": ["Rosalina Devi Yanti", "Rosalina Devi", "Rosalina"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Nurcholis Mauludin Syah", "gelar": "-",
        "jabatan": "Anggota Komisi IV", "komisi": "KOMISI_4",
        "fraksi": "Fraksi Gerindra", "partai": "Partai Gerindra",
        "aliases": ["Nurcholis Mauludin Syah", "Nurcholis", "Nur"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Siti Mahmudah", "gelar": "Hj., M.Pd.I.",
        "jabatan": "Anggota Komisi IV", "komisi": "KOMISI_4",
        "fraksi": "Fraksi PKS", "partai": "PKS",
        "aliases": ["Siti Mahmudah", "Siti"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Nono Sujono", "gelar": "H., S.E.",
        "jabatan": "Anggota Komisi IV", "komisi": "KOMISI_4",
        "fraksi": "Fraksi PDI Perjuangan", "partai": "PDI Perjuangan",
        "aliases": ["Nono Sujono", "Nono"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Satria Rizky Utama", "gelar": "S.E.",
        "jabatan": "Anggota Komisi IV", "komisi": "KOMISI_4",
        "fraksi": "Fraksi Golkar", "partai": "Partai Golkar",
        "aliases": ["Satria Rizky Utama", "Satria Rizky", "Satria"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Rudi Permana", "gelar": "S.E.",
        "jabatan": "Anggota Komisi IV", "komisi": "KOMISI_4",
        "fraksi": "Fraksi Persatuan Pembangunan Demokrat", "partai": "Partai Demokrat",
        "aliases": ["Rudi Permana", "Rudi"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Toto Taufikurohman", "gelar": "Dr., H.",
        "jabatan": "Anggota Komisi IV", "komisi": "KOMISI_4",
        "fraksi": "Fraksi Persatuan Pembangunan Demokrat", "partai": "PPP",
        "aliases": ["Toto Taufikurohman", "Toto Taufik"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Uci Suryana", "gelar": "H., S.E.",
        "jabatan": "Anggota Komisi IV", "komisi": "KOMISI_4",
        "fraksi": "Fraksi PKB", "partai": "PKB",
        "aliases": ["Uci Suryana", "Uci"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Desi Sri Prihatini", "gelar": "Hj.",
        "jabatan": "Anggota Komisi IV", "komisi": "KOMISI_4",
        "fraksi": "Fraksi Amanat Restorasi", "partai": "Partai NasDem",
        "aliases": ["Desi Sri Prihatini", "Desi Sri", "Desi"],
        "is_pimpinan": False, "is_active": True,
    },

    # === SEKRETARIAT DPRD (ASN) ===
    {
        "full_name": "Guruh Irawan Zulkarnaen", "gelar": "S.STP., M.Si.",
        "jabatan": "Sekretaris DPRD (Sekwan)", "komisi": None,
        "fraksi": "Sekretariat DPRD (ASN)", "partai": None,
        "aliases": ["Guruh Irawan Zulkarnaen", "Guruh Irawan", "Guruh"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Wibawa Gumbira", "gelar": "S.Sos., M.Pd.",
        "jabatan": "Kepala Bagian Umum", "komisi": None,
        "fraksi": "Sekretariat DPRD (ASN)", "partai": None,
        "aliases": ["Wibawa Gumbira", "Wibawa"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Deasy Muriawaty", "gelar": "Dr., Hj.",
        "jabatan": "Kepala Bagian Program dan Keuangan", "komisi": None,
        "fraksi": "Sekretariat DPRD (ASN)", "partai": None,
        "aliases": ["Deasy Muriawaty", "Deasy"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Any Saptarini", "gelar": "Hj., S.H., M.Si.",
        "jabatan": "Kepala Bagian Persidangan dan Perundang-undangan", "komisi": None,
        "fraksi": "Sekretariat DPRD (ASN)", "partai": None,
        "aliases": ["Any Saptarini", "Any"],
        "is_pimpinan": False, "is_active": True,
    },
    {
        "full_name": "Sarif Rochijat", "gelar": "S.E., M.Si.",
        "jabatan": "Kepala Bagian Fasilitasi Penganggaran dan Pengawasan", "komisi": None,
        "fraksi": "Sekretariat DPRD (ASN)", "partai": None,
        "aliases": ["Sarif Rochijat", "Sarif"],
        "is_pimpinan": False, "is_active": True,
    },
]


# =====================================================
# HELPER: Deteksi nama anggota dalam teks artikel
# =====================================================
def find_members_in_text(text: str) -> list[dict]:
    """Cari nama anggota yang muncul dalam teks artikel.

    Return: list of dict {full_name, jabatan, komisi, matched_alias}
    """
    if not text:
        return []

    text_low = text.lower()
    found = []
    seen_names = set()

    for member in MEMBERS_MASTER:
        if not member.get("is_active", True):
            continue

        for alias in member.get("aliases", []):
            if not alias or len(alias) < 4:
                continue
            # Case-insensitive substring match
            if alias.lower() in text_low:
                if member["full_name"] not in seen_names:
                    seen_names.add(member["full_name"])
                    found.append({
                        "full_name": member["full_name"],
                        "jabatan": member.get("jabatan", ""),
                        "komisi": member.get("komisi"),
                        "fraksi": member.get("fraksi", ""),
                        "partai": member.get("partai"),
                        "matched_alias": alias,
                    })
                break

    return found


# =====================================================
# HELPER: Cari anggota berdasarkan nama
# =====================================================
def find_member_by_name(query: str) -> dict | None:
    """Cari anggota berdasarkan nama/alias parsial.

    Return: dict member atau None
    """
    if not query:
        return None
    q = query.lower().strip()

    # Exact match on full_name
    for m in MEMBERS_MASTER:
        if m["full_name"].lower() == q:
            return m

    # Substring match on full_name atau alias
    for m in MEMBERS_MASTER:
        if q in m["full_name"].lower():
            return m
        for alias in m.get("aliases", []):
            if q in alias.lower():
                return m

    return None


# =====================================================
# HELPER: List anggota per komisi
# =====================================================
def members_by_komisi(komisi: str) -> list[dict]:
    """List anggota dalam komisi tertentu (KOMISI_1, KOMISI_2, ...)."""
    return [m for m in MEMBERS_MASTER if m.get("komisi") == komisi]


def members_by_fraksi(fraksi: str) -> list[dict]:
    """List anggota dalam fraksi tertentu."""
    return [m for m in MEMBERS_MASTER if fraksi.lower() in m.get("fraksi", "").lower()]