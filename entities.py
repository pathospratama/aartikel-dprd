"""Entitas kelembagaan DPRD Kuningan: Dapil, Komisi, Fraksi, Anggota."""

DAPILS = {
    1: {"name": "Dapil Kuningan 1", "districts": ["kuningan", "cigugur", "garawangi", "sindangagung", "ciniru", "hantara"]},
    2: {"name": "Dapil Kuningan 2", "districts": ["jalaksana", "kramatmulya", "cilimus", "cigandamekar", "mandirancan", "pancalang", "japara", "pasawahan"]},
    3: {"name": "Dapil Kuningan 3", "districts": ["ciawigebang", "cidahu", "kalimanggis", "maleber", "lebakwangi", "cipicung"]},
    4: {"name": "Dapil Kuningan 4", "districts": ["ciwaru", "karangkancana", "cibingbin", "cibeureum", "luragung", "cimahi"]},
    5: {"name": "Dapil Kuningan 5", "districts": ["kadugede", "nusaherang", "darma", "selajambe", "subang", "cilebak"]},
}

DISTRICT_TO_DAPIL = {
    d: num for num, info in DAPILS.items() for d in info["districts"]
}

COMMISSIONS = {
    "KOMISI_1": {"name": "Komisi I - Pemerintahan & Hukum", "body_type": "KOMISI",
        "sector_keywords": ["bkpsdm", "satpol pp", "disdukcapil", "dpmd", "kesbangpol",
                            "bagian hukum", "kecamatan", "desa", "kepegawaian", "honorer",
                            "pppk", "perizinan", "dpmptsp"]},
    "KOMISI_2": {"name": "Komisi II - Perekonomian & Keuangan", "body_type": "KOMISI",
        "sector_keywords": ["diskatan", "pertanian", "peternakan", "perikanan",
                            "diskopdagperin", "umkm", "pasar", "disporapar", "pariwisata",
                            "bappenda", "bpkad", "bumd", "bank kuningan", "pdau", "pupuk"]},
    "KOMISI_3": {"name": "Komisi III - Pembangunan & Infrastruktur", "body_type": "KOMISI",
        "sector_keywords": ["dputr", "pekerjaan umum", "jalan", "jembatan", "irigasi",
                            "dishub", "perhubungan", "pju", "dlh", "lingkungan hidup",
                            "sampah", "tpa ciniru", "disperkimtan", "tata ruang", "rtrw",
                            "pam tirta kamuning"]},
    "KOMISI_4": {"name": "Komisi IV - Kesejahteraan Rakyat", "body_type": "KOMISI",
        "sector_keywords": ["disdikbud", "pendidikan", "sekolah", "dinkes", "kesehatan",
                            "rsud 45", "rsud linggajati", "puskesmas", "bpjs", "dinsos",
                            "bansos", "disnakertrans", "tenaga kerja", "dppkbp3a", "stunting"]},
    "BANGGAR": {"name": "Badan Anggaran", "body_type": "AKD", "sector_keywords": []},
    "BANMUS": {"name": "Badan Musyawarah", "body_type": "AKD", "sector_keywords": []},
    "BAPEMPERDA": {"name": "Bapemperda", "body_type": "AKD", "sector_keywords": []},
    "BK": {"name": "Badan Kehormatan", "body_type": "AKD", "sector_keywords": []},
    "PANSUS": {"name": "Panitia Khusus", "body_type": "AKD", "sector_keywords": []},
}

FACTIONS = {
    "F-PDIP": {"full_name": "Fraksi PDI Perjuangan", "period_year": "2024-2029", "accent_color": "#D32F2F"},
    "F-GERINDRA": {"full_name": "Fraksi Gerindra", "period_year": "2024-2029", "accent_color": "#B71C1C"},
    "F-PKS": {"full_name": "Fraksi Partai Keadilan Sejahtera", "period_year": "2024-2029", "accent_color": "#1B5E20"},
    "F-PKB": {"full_name": "Fraksi Partai Kebangkitan Bangsa", "period_year": "2024-2029", "accent_color": "#00695C"},
    "F-GOLKAR": {"full_name": "Fraksi Partai Golkar", "period_year": "2024-2029", "accent_color": "#F9A825"},
    "F-PAN": {"full_name": "Fraksi Partai Amanat Nasional", "period_year": "2024-2029", "accent_color": "#0D47A1"},
    "F-DEMOKRAT": {"full_name": "Fraksi Partai Demokrat", "period_year": "2024-2029", "accent_color": "#01579B"},
    "F-NASDEM": {"full_name": "Fraksi Partai NasDem", "period_year": "2024-2029", "accent_color": "#004D40"},
    "F-PPP": {"full_name": "Fraksi Partai Persatuan Pembangunan", "period_year": "2024-2029", "accent_color": "#1A237E"},
}

# ⚠️ ISI DENGAN DATA RIIL ANGGOTA DPRD KUNINGAN PERIODE AKTIF
MEMBERS = [
    # Contoh format (ganti dengan data riil):
    # {
    #     "full_name": "H. Nama Lengkap, S.H., M.Si.",
    #     "aliases": ["Nama Lengkap", "Pak Nama", "H. Nama"],
    #     "leadership_role": "Ketua DPRD",
    #     "faction_code": "F-PDIP",
    #     "commission_code": None,
    #     "dapil_number": 1,
    #     "is_active": True,
    # },
]

LOCATION_ANCHORS = [
    "ancaran", "jalan re martadinata", "re martadinata",
    "pendopo kuningan", "pemkab kuningan", "bupati kuningan",
    "pj bupati kuningan",
]