"""Klasifikasi 6 kategori domain DPRD Kuningan."""

CATEGORIES = {
    "fungsi-legislasi": {
        "name": "Fungsi Legislasi",
        "description": "Raperda, Bapemperda, harmonisasi, pengesahan Perda",
        "display_order": 1,
        "keywords": {
            "tier1": {"raperda": 15, "rancangan peraturan daerah": 15, "perda": 15,
                      "peraturan daerah": 15, "bapemperda": 15,
                      "badan pembentukan peraturan daerah": 15, "propemperda": 15,
                      "program pembentukan peraturan daerah": 15,
                      "perda inisiatif": 15, "inisiatif dprd": 15,
                      "pengesahan perda": 15, "ketok palu perda": 15},
            "tier2": {"naskah akademik": 8, "harmonisasi aturan": 8, "uji publik": 8,
                      "fasilitasi gubernur": 8, "register perda": 8, "draf regulasi": 8,
                      "payung hukum": 8, "revisi perda": 8, "perubahan perda": 8,
                      "pencabutan perda": 8, "peraturan bupati": 8, "perbup": 8},
            "tier3": {"bagian hukum setda": 5, "kemenkumham jabar": 5,
                      "perda rtrw": 5, "perda retribusi": 5, "perda pajak daerah": 5,
                      "perda pondok pesantren": 5, "perda lp2b": 5, "perda sampah": 5,
                      "perda kawasan tanpa rokok": 5},
        },
    },
    "fungsi-anggaran": {
        "name": "Fungsi Anggaran",
        "description": "APBD, Banggar, KUA-PPAS, serapan anggaran",
        "display_order": 2,
        "keywords": {
            "tier1": {"apbd": 15, "rapbd": 15, "apbd perubahan": 15, "apbd-p": 15,
                      "kua-ppas": 15, "kebijakan umum anggaran": 15, "banggar": 15,
                      "badan anggaran": 15, "tapd": 15,
                      "tim anggaran pemerintah daerah": 15, "nota keuangan": 15,
                      "pertanggungjawaban apbd": 15, "raperda apbd": 15},
            "tier2": {"pad": 8, "pendapatan asli daerah": 8, "belanja daerah": 8,
                      "defisit anggaran": 8, "silpa": 8,
                      "sisa lebih pembiayaan anggaran": 8, "tunda bayar": 8,
                      "gagal bayar": 8, "refocusing anggaran": 8,
                      "rasionalisasi anggaran": 8, "dana transfer": 8,
                      "dau": 8, "dak": 8, "dbh": 8, "serapan anggaran": 8,
                      "postur anggaran": 8, "bantuan keuangan provinsi": 8, "banprov": 8},
            "tier3": {"bpkad": 5, "bappenda": 5, "inspektorat": 5, "opini wtp": 5,
                      "wajar tanpa pengecualian": 5, "lhp bpk": 5,
                      "penyertaan modal bumd": 5, "deviden bumd": 5,
                      "belanja pegawai": 5, "belanja modal": 5},
        },
    },
    "fungsi-pengawasan-komisi": {
        "name": "Fungsi Pengawasan & Komisi",
        "description": "Sidak, RDP, evaluasi OPD, Komisi I-IV",
        "display_order": 3,
        "keywords": {
            "tier1": {"sidak": 15, "inspeksi mendadak": 15, "rdp": 15,
                      "rapat dengar pendapat": 15, "rapat kerja komisi": 15,
                      "komisi i": 15, "komisi ii": 15, "komisi iii": 15,
                      "komisi iv": 15, "komisi 1": 15, "komisi 2": 15,
                      "komisi 3": 15, "komisi 4": 15, "fungsi pengawasan": 15,
                      "evaluasi kinerja opd": 15, "pemanggilan dinas": 15},
            "tier2": {"mitra kerja": 8, "kunjungan lapangan": 8, "tinjauan lapangan": 8,
                      "rekomendasi komisi": 8, "teguran dewan": 8, "soroti kinerja": 8,
                      "temuan lapangan": 8, "lkpj bupati": 8,
                      "laporan keterangan pertanggungjawaban": 8,
                      "pelayanan publik": 8, "pengawasan proyek": 8},
            "tier3": {"proyek infrastruktur": 5, "jalan rusak": 5, "irigasi": 5,
                      "taman nasional gunung ciremai": 5, "tngc": 5,
                      "polemik wisata": 5, "izin galian c": 5, "perizinan tambang": 5,
                      "ppdb": 5, "stunting": 5, "rsud 45": 5, "rsud linggajati": 5,
                      "pam tirta kamuning": 5, "bank kuningan": 5,
                      "pupuk subsidi": 5, "harga kepokmas": 5},
        },
    },
    "akd-dan-sidang": {
        "name": "Alat Kelengkapan Dewan (AKD) & Sidang",
        "description": "Paripurna, Banmus, BK, Pansus, PAW",
        "display_order": 4,
        "keywords": {
            "tier1": {"rapat paripurna": 15, "sidang paripurna": 15,
                      "paripurna istimewa": 15, "banmus": 15, "badan musyawarah": 15,
                      "badan kehormatan": 15, "bk dprd": 15, "pansus": 15,
                      "panitia khusus": 15, "paw": 15, "pengganti antarwaktu": 15,
                      "pelantikan anggota dprd": 15, "pengucapan sumpah janji": 15,
                      "pimpinan dprd": 15},
            "tier2": {"masa sidang": 8, "pembukaan masa sidang": 8,
                      "penutupan masa sidang": 8, "jadwal sidang": 8,
                      "tata tertib dprd": 8, "tatib dewan": 8, "kode etik dewan": 8,
                      "alat kelengkapan dewan": 8, "akd": 8, "kunjungan kerja": 8,
                      "kunker": 8, "studi banding": 8, "bimtek dprd": 8,
                      "rapat gabungan komisi": 8},
            "tier3": {"sekwan": 5, "sekretaris dprd": 5, "risalah rapat": 5,
                      "kuorum": 5, "skorsing sidang": 5, "interupsi sidang": 5,
                      "gedung dprd ancaran": 5},
        },
    },
    "aspirasi-reses-konstituen": {
        "name": "Aspirasi, Reses & Konstituen",
        "description": "Reses, Pokir, audiensi, demo ke DPRD",
        "display_order": 5,
        "keywords": {
            "tier1": {"reses": 15, "masa reses": 15, "jaring aspirasi": 15,
                      "asmara": 15, "aspirasi masyarakat": 15, "pokir": 15,
                      "pokok-pokok pikiran": 15, "audiensi": 15,
                      "unjuk rasa di dprd": 15, "aksi massa di dprd": 15,
                      "demo ke dprd": 15, "dapil 1": 15, "dapil 2": 15,
                      "dapil 3": 15, "dapil 4": 15, "dapil 5": 15},
            "tier2": {"konstituen": 8, "serap aspirasi": 8, "keluhan warga": 8,
                      "tuntutan massa": 8, "perwakilan pengunjuk rasa": 8,
                      "diterima komisi": 8, "rumah aspirasi": 8, "musrenbang": 8,
                      "usulan masyarakat": 8, "desa binaan": 8, "dialog warga": 8},
            "tier3": {"pmii kuningan": 5, "hmi kuningan": 5, "gmni kuningan": 5,
                      "bem kuningan": 5, "aliansi mahasiswa": 5, "apdesi kuningan": 5,
                      "ppdi kuningan": 5, "perangkat desa": 5, "guru honorer": 5,
                      "p3k": 5, "pppk": 5, "buruh": 5, "petani": 5,
                      "pedagang pasar": 5},
        },
    },
    "dinamika-fraksi-politik": {
        "name": "Dinamika Fraksi & Politik Daerah",
        "description": "Pandangan fraksi, sikap politik, legislatif-eksekutif",
        "display_order": 6,
        "keywords": {
            "tier1": {"pandangan umum fraksi": 15, "pendapat akhir fraksi": 15,
                      "fraksi pdip": 15, "fraksi gerindra": 15, "fraksi pks": 15,
                      "fraksi pkb": 15, "fraksi golkar": 15, "fraksi pan": 15,
                      "fraksi demokrat": 15, "fraksi nasdem": 15, "fraksi ppp": 15,
                      "ketua fraksi": 15, "juru bicara fraksi": 15,
                      "hak interpelasi": 15, "hak angket": 15,
                      "hak menyatakan pendapat": 15},
            "tier2": {"sikap politik fraksi": 8, "koalisi": 8, "oposisi": 8,
                      "penyeimbang pemerintah": 8, "kritik tajam dewan": 8,
                      "lobi politik": 8, "dinamika parlemen": 8,
                      "catatan kritis fraksi": 8,
                      "hubungan legislatif eksekutif": 8, "voting": 8,
                      "mufakat": 8, "walk out": 8},
            "tier3": {"bupati kuningan": 5, "wakil bupati kuningan": 5,
                      "sekda kuningan": 5, "mutasi rotasi pejabat": 5,
                      "open bidding": 5, "jpt pratama": 5, "kekosongan jabatan": 5,
                      "pilkada kuningan": 5},
        },
    },
}

POSITION_MULTIPLIER = {"title": 3.0, "lead": 2.0, "body": 1.0}
SECONDARY_THRESHOLD = 0.40
SECONDARY_MIN = 25
TIE_BREAK = ["fungsi-legislasi", "fungsi-anggaran", "fungsi-pengawasan-komisi",
             "akd-dan-sidang", "aspirasi-reses-konstituen", "dinamika-fraksi-politik"]


def _count(kw: str, text: str) -> int:
    return (text or "").lower().count((kw or "").lower())


def _weighted(kw: str, base: int, title: str, lead: str, body: str) -> float:
    return (_count(kw, title) * base * POSITION_MULTIPLIER["title"]
            + _count(kw, lead) * base * POSITION_MULTIPLIER["lead"]
            + _count(kw, body) * base * POSITION_MULTIPLIER["body"])


def classify_article(article: dict) -> list:
    """Return [{slug, score, is_primary}, ...] sorted desc."""
    title = article.get("title") or ""
    content = article.get("content_clean") or article.get("content") or ""
    lead = " ".join(content.split()[:150])

    scores = {}
    for slug, cfg in CATEGORIES.items():
        total = 0.0
        for _tier_name, kws in cfg["keywords"].items():
            for kw, base in kws.items():
                total += _weighted(kw, base, title, lead, content)
        scores[slug] = total

    sorted_slugs = sorted(scores.keys(),
                          key=lambda s: (-scores[s], TIE_BREAK.index(s)))

    if not sorted_slugs or scores[sorted_slugs[0]] <= 0:
        return []

    top = sorted_slugs[0]
    top_score = scores[top]
    result = [{"slug": top, "score": round(top_score, 2), "is_primary": True}]

    threshold = max(top_score * SECONDARY_THRESHOLD, SECONDARY_MIN)
    for slug in sorted_slugs[1:]:
        if scores[slug] >= threshold:
            result.append({"slug": slug, "score": round(scores[slug], 2), "is_primary": False})

    return result