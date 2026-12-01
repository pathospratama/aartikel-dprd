"""Filter negatif & disambiguasi geo-konteks."""

JAKSEL_MARKERS = [
    "jakarta selatan", "jaksel", "rasuna said", "hr rasuna said",
    "mega kuningan", "kuningan city", "kuningan barat", "kuningan timur",
    "setiabudi", "karet kuningan", "mampang prapatan", "gatot subroto",
    "casablanca", "menteng atas", "sudirman",
    "dki jakarta", "pemprov dki", "dprd dki", "kebon sirih",
    "balaikota jakarta", "monas", "transjakarta", "mrt jakarta",
    "lrt jabodebek",
]

DPRD_PROVINSI_MARKERS = [
    "dprd jabar", "dprd jawa barat", "dprd provinsi", "gedung sate",
    "jalan diponegoro bandung", "dapil jabar 13", "dapil jabar xiii",
    "pemprov jabar", "gubernur jabar",
]
DPRD_PROVINSI_PENALTY = -60

DPRD_TETANGGA_MARKERS = [
    "dprd kabupaten cirebon", "dprd kota cirebon", "dprd majalengka",
    "dprd indramayu", "dprd ciamis", "dprd kota banjar",
    "dprd pangandaran", "dprd tasikmalaya", "dprd sumedang", "dprd brebes",
]
DPRD_TETANGGA_PENALTY = -80

DPR_RI_MARKERS = [
    "dpr ri", "senayan", "komisi i dpr", "komisi ii dpr", "komisi iii dpr",
    "komisi iv dpr", "komisi v dpr", "komisi vi dpr", "komisi vii dpr",
    "komisi viii dpr", "komisi ix dpr", "komisi x dpr", "komisi xi dpr",
    "komisi xii dpr", "komisi xiii dpr", "dpd ri", "mpr ri",
]
DPR_RI_PENALTY = -50

DEWAN_HOMONYM_MARKERS = [
    "dewan kesenian kuningan", "dewan pendidikan", "dewan masjid indonesia",
    "dewan dakwah", "dewan pengupahan", "dewan juri", "dewan hakim",
    "dewan komisaris", "dewan direksi", "dewan pimpinan cabang",
    "dewan pimpinan daerah",
]
DEWAN_HOMONYM_PENALTY = -70

DPRD_KUNINGAN_EXPLICIT = [
    "dprd kuningan", "dprd kabupaten kuningan",
    "sekretariat dprd kuningan", "setwan kuningan",
]


def _contains_any(text, markers):
    low = (text or "").lower()
    return any(m in low for m in markers)


def apply_penalties(title: str, content: str):
    """Return (penalty_total, matched_list, is_hard_drop)."""
    blob = f"{title}\n{content}".lower()
    penalty = 0
    matched = []
    has_explicit = _contains_any(blob, DPRD_KUNINGAN_EXPLICIT)

    # 1. HARD DROP: Jakarta Selatan
    if "kuningan" in blob and _contains_any(blob, JAKSEL_MARKERS) and not has_explicit:
        return -999, ["HARD_DROP:JAKSEL"], True

    # 2. DPRD Provinsi
    if _contains_any(blob, DPRD_PROVINSI_MARKERS) and not has_explicit:
        penalty += DPRD_PROVINSI_PENALTY
        matched.append("PENALTY:DPRD_PROVINSI")

    # 3. DPRD Tetangga
    if _contains_any(blob, DPRD_TETANGGA_MARKERS) and not has_explicit:
        penalty += DPRD_TETANGGA_PENALTY
        matched.append("PENALTY:DPRD_TETANGGA")

    # 4. DPR RI
    if _contains_any(blob, DPR_RI_MARKERS) and not has_explicit:
        penalty += DPR_RI_PENALTY
        matched.append("PENALTY:DPR_RI")

    # 5. Homonim dewan
    if "dewan" in blob and _contains_any(blob, DEWAN_HOMONYM_MARKERS) and "dprd" not in blob:
        penalty += DEWAN_HOMONYM_PENALTY
        matched.append("PENALTY:DEWAN_HOMONYM")

    return penalty, matched, False