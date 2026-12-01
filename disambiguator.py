"""Filter negatif & disambiguasi geo-konteks.

v2 (di atas v1):
- ADD: `NON_DPRD_TOPIC_MARKERS` — hard-drop topik non-DPRD
       (olahraga, budaya, hiburan, lingkungan, dll.) KECUALI
       "DPRD"/"legislatif" muncul di judul.
- ADD: `apply_penalties()` sekarang return `hard_drop=True` untuk
       topik non-DPRD (skor 0, tidak disimpan).
- KEEP: semua penalty lama (Jaksel, DPRD Provinsi, DPRD Tetangga,
        DPR RI, Homonim Dewan).
"""
from __future__ import annotations


# =====================================================
# 1. JAKARTA SELATAN (homonim "Kuningan" di Jakarta)
# =====================================================
JAKSEL_MARKERS = [
    "jakarta selatan", "jaksel", "rasuna said", "hr rasuna said",
    "mega kuningan", "kuningan city", "kuningan barat", "kuningan timur",
    "setiabudi", "karet kuningan", "mampang prapatan", "gatot subroto",
    "casablanca", "menteng atas", "sudirman",
    "dki jakarta", "pemprov dki", "dprd dki", "kebon sirih",
    "balaikota jakarta", "monas", "transjakarta", "mrt jakarta",
    "lrt jabodebek",
]

# =====================================================
# 2. DPRD PROVINSI (Jabar, dll.)
# =====================================================
DPRD_PROVINSI_MARKERS = [
    "dprd jabar", "dprd jawa barat", "dprd provinsi", "gedung sate",
    "jalan diponegoro bandung", "dapil jabar 13", "dapil jabar xiii",
    "pemprov jabar", "gubernur jabar",
]
DPRD_PROVINSI_PENALTY = -60

# =====================================================
# 3. DPRD TETANGGA (Cirebon, Majalengka, dll.)
# =====================================================
DPRD_TETANGGA_MARKERS = [
    "dprd kabupaten cirebon", "dprd kota cirebon", "dprd majalengka",
    "dprd indramayu", "dprd ciamis", "dprd kota banjar",
    "dprd pangandaran", "dprd tasikmalaya", "dprd sumedang", "dprd brebes",
]
DPRD_TETANGGA_PENALTY = -80

# =====================================================
# 4. DPR RI / DPD / MPR
# =====================================================
DPR_RI_MARKERS = [
    "dpr ri", "senayan", "komisi i dpr", "komisi ii dpr", "komisi iii dpr",
    "komisi iv dpr", "komisi v dpr", "komisi vi dpr", "komisi vii dpr",
    "komisi viii dpr", "komisi ix dpr", "komisi x dpr", "komisi xi dpr",
    "komisi xii dpr", "komisi xiii dpr", "dpd ri", "mpr ri",
]
DPR_RI_PENALTY = -50

# =====================================================
# 5. HOMONIM "DEWAN" (bukan DPRD)
# =====================================================
DEWAN_HOMONYM_MARKERS = [
    "dewan kesenian kuningan", "dewan pendidikan", "dewan masjid indonesia",
    "dewan dakwah", "dewan pengupahan", "dewan juri", "dewan hakim",
    "dewan komisaris", "dewan direksi", "dewan pimpinan cabang",
    "dewan pimpinan daerah",
]
DEWAN_HOMONYM_PENALTY = -70

# =====================================================
# 6. EXPLICIT DPRD KUNINGAN (bypass semua penalty)
# =====================================================
DPRD_KUNINGAN_EXPLICIT = [
    "dprd kuningan", "dprd kabupaten kuningan",
    "sekretariat dprd kuningan", "setwan kuningan",
]

# =====================================================
# 7. NON-DPRD TOPIC (v2: hard-drop topik yang bukan DPRD)
#    Kalau topik ini muncul di JUDUL dan TIDAK ada "dprd" / "legislatif"
#    di judul → hard-drop (skor 0, tidak disimpan).
#    Tujuan: cegah artikel voli/futsal/budaya lolos skor 100 hanya
#    karena "DPRD" disebut di lead.
# =====================================================
NON_DPRD_TOPIC_MARKERS = [
    # Olahraga
    "voli", "bola voli", "futsal", "sepakbola", "sepak bola",
    "bola basket", "bulu tangkis", "atletik", "renang",
    "kejurnas", "kejurda", "peparda", "peparnas", "piala",
    "juara", "kampiun", "runner up", "runner-up", "final",
    "atlet", "pelatih", "kontingen", "olimpiade", "sea games",
    # Budaya / seni
    "paguyuban", "budaya", "seni tradisi", "seni reak", "rampak genjring",
    "festival", "karnaval", "pagelaran", "wayang", "gamelan",
    # Hiburan
    "konser", "dangdut", "artis", "selebritis", "sinetron", "film",
    # Lingkungan (non-DPRD)
    "perhutani", "tncg", "gunung ciremai", "karhutla", "reboisasi",
    "penanaman bibit", "drone termal",
]


def _contains_any(text, markers):
    low = (text or "").lower()
    return any(m in low for m in markers)


def _is_non_dprd_title(title: str) -> bool:
    """True jika judul jelas tentang topik non-DPRD DAN tidak menyebut DPRD/legislatif.

    Logika:
    - Judul mengandung topik non-DPRD (voli, futsal, budaya, dll.)
    - DAN judul TIDAK mengandung "dprd" atau "legislatif" atau "dewan"
    → return True (hard-drop)
    """
    title_low = (title or "").lower()
    if not title_low:
        return False
    if not _contains_any(title_low, NON_DPRD_TOPIC_MARKERS):
        return False
    # Kalau judul menyebut DPRD/legislatif, biarkan lolos
    if any(kw in title_low for kw in ("dprd", "legislatif", "dewan", "paripurna")):
        return False
    return True


def apply_penalties(title: str, content: str):
    """Return (penalty_total, matched_list, is_hard_drop)."""
    blob = f"{title}\n{content}".lower()
    penalty = 0
    matched = []
    has_explicit = _contains_any(blob, DPRD_KUNINGAN_EXPLICIT)

    # === HARD DROP 1: Topik non-DPRD di JUDUL (v2 baru) ===
    if _is_non_dprd_title(title):
        return -999, ["HARD_DROP:non_dprd_topic"], True

    # === HARD DROP 2: Jakarta Selatan (Kuningan homonim) ===
    if "kuningan" in blob and _contains_any(blob, JAKSEL_MARKERS) and not has_explicit:
        return -999, ["HARD_DROP:JAKSEL"], True

    # === PENALTY 1: DPRD Provinsi ===
    if _contains_any(blob, DPRD_PROVINSI_MARKERS) and not has_explicit:
        penalty += DPRD_PROVINSI_PENALTY
        matched.append("PENALTY:DPRD_PROVINSI")

    # === PENALTY 2: DPRD Tetangga ===
    if _contains_any(blob, DPRD_TETANGGA_MARKERS) and not has_explicit:
        penalty += DPRD_TETANGGA_PENALTY
        matched.append("PENALTY:DPRD_TETANGGA")

    # === PENALTY 3: DPR RI ===
    if _contains_any(blob, DPR_RI_MARKERS) and not has_explicit:
        penalty += DPR_RI_PENALTY
        matched.append("PENALTY:DPR_RI")

    # === PENALTY 4: Homonim dewan ===
    if "dewan" in blob and _contains_any(blob, DEWAN_HOMONYM_MARKERS) and "dprd" not in blob:
        penalty += DEWAN_HOMONYM_PENALTY
        matched.append("PENALTY:DEWAN_HOMONYM")

    return penalty, matched, False
