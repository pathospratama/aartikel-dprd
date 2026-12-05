"""categorizer.py — Klasifikasi artikel ke kategori domain.

v6 FINAL — tuning bobot untuk hilangkan over-match fungsi-anggaran.

Perubahan v6 (di atas v5):
- FIX: `fungsi-anggaran` 96.8% → target ~40-50%
  * `apbd` bobot 2.0 → 1.0
  * `anggaran` bobot 0.8 → 0.4
  * Hapus `belanja`, `pendapatan`, `pajak`, `retribusi` dari list prioritas
  * Tambah `min_score` per kategori (fungsi-anggaran butuh 3.0)
- FIX: kategori sekunder (`ekonomi`, `infrastruktur`, `pendidikan`,
  `kesehatan`, `sosial`) tidak pernah primary → beri `min_score` lebih
  rendah (1.5) agar bisa jadi primary.
- SINKRON dengan 12 slug di DB `dprd_categories`.
- Self-contained (tidak butuh `config.CATEGORY_KEYWORDS`, tapi
  fallback merge jika ada).

Return: list[dict] {slug, score, is_primary}, sorted by score DESC.
"""
from __future__ import annotations

import logging
import re

log = logging.getLogger("categorizer")


# =====================================================
# DEFINISI KATEGORI — 12 slug (sync dengan dprd_categories)
# =====================================================
CATEGORIES = {
    "fungsi-anggaran": {
        "name": "Fungsi Anggaran",
        "description": "Pembahasan APBD, RAPBD, belanja daerah",
        "display_order": 1,
        "priority": True,
        "min_score": 3.0,
        "keywords": (
            # Priority (bobot tinggi)
            "apbd", "rapbd", "banggar", "badan anggaran",
            "kebijakan umum anggaran", "kua", "ppas",
            "apbd perubahan", "apbd induk", "p-apbd",
            "nota keuangan", "silpa", "pembiayaan daerah",
            "pendapatan asli daerah", "pad",
            # Generic (bobot rendah)
            "anggaran", "belanja daerah", "pendapatan daerah",
            "pagu anggaran", "defisit anggaran", "surplus anggaran",
            "alokasi anggaran", "postur anggaran", "realisasi anggaran",
            "belanja modal", "belanja operasi", "belanja pegawai",
            "belanja barang", "retribusi", "pajak daerah",
            "dana transfer", "dau", "dak", "dbh",
            "subsidi", "hibah", "bantuan keuangan",
        ),
        "keyword_weights": {
            "apbd": 1.0, "rapbd": 1.0, "banggar": 1.5,
            "badan anggaran": 1.5, "kua": 1.5, "ppas": 1.5,
            "apbd perubahan": 1.2, "apbd induk": 1.2,
            "nota keuangan": 1.2, "silpa": 1.0,
            "anggaran": 0.4, "belanja daerah": 0.4,
            "pendapatan daerah": 0.4, "pagu anggaran": 0.5,
            "pajak daerah": 0.3, "retribusi": 0.3,
            "dau": 0.3, "dak": 0.3, "dbh": 0.3,
            "subsidi": 0.4, "hibah": 0.4,
        },
    },
    "fungsi-legislasi": {
        "name": "Fungsi Legislasi",
        "description": "Pembentukan Perda, Raperda, inisiatif DPRD",
        "display_order": 2,
        "priority": True,
        "min_score": 2.0,
        "keywords": (
            "raperda", "perda", "peraturan daerah", "rancangan peraturan",
            "inisiatif dprd", "inisiatif dewan", "pembahasan raperda",
            "pengesahan perda", "penetapan perda", "bapemperda",
            "badan pembentukan perda", "pansus", "panitia khusus",
            "harmonisasi", "fasilitasi", "kajian perda", "evaluasi perda",
            "perda kabupaten", "perda nomor", "peraturan bupati",
            "perbup", "keputusan dprd", "legislasi", "regulasi",
        ),
        "keyword_weights": {
            "raperda": 2.0, "perda": 2.0, "peraturan daerah": 1.5,
            "bapemperda": 1.5, "pansus": 1.2, "legislasi": 1.0,
        },
    },
    "fungsi-pengawasan-komisi": {
        "name": "Fungsi Pengawasan & Komisi",
        "description": "Pengawasan DPRD via komisi, RDP, inspeksi lapangan",
        "display_order": 3,
        "priority": True,
        "min_score": 2.0,
        "keywords": (
            "komisi i", "komisi ii", "komisi iii", "komisi iv",
            "komisi 1", "komisi 2", "komisi 3", "komisi 4",
            "pengawasan", "fungsi pengawasan", "rapat dengar pendapat",
            "rdp", "rdpu", "inspeksi", "tinjauan lapangan", "kunjungan kerja",
            "sidak", "inspeksi mendadak", "temuan", "rekomendasi",
            "klarifikasi", "pemanggilan", "audiensi",
            "dengar pendapat", "mitra kerja", "mitra komisi",
            "badan kehormatan", "bk dprd", "kode etik",
        ),
        "keyword_weights": {
            "komisi": 0.5,
            "pengawasan": 1.5,
            "rdp": 1.5,
            "sidak": 1.5,
            "rekomendasi": 0.8,
        },
    },
    "akd-dan-sidang": {
        "name": "Alat Kelengkapan Dewan & Sidang",
        "description": "Bamus, Banggar, BK, Pansus, paripurna, rapat kerja",
        "display_order": 4,
        "priority": True,
        "min_score": 2.0,
        "keywords": (
            "alat kelengkapan dewan", "akd", "badan musyawarah", "bamus",
            "badan anggaran", "banggar", "badan kehormatan", "bk",
            "badan pembentukan perda", "bapemperda", "pansus",
            "panitia khusus", "rapat paripurna", "paripurna",
            "sidang paripurna", "rapat kerja", "rapat kerja komisi",
            "rapat gabungan", "rapat internal", "rapat pleno",
            "pimpinan dprd", "pimpinan dewan", "ketua dprd",
            "wakil ketua dprd", "sekretariat dprd",
        ),
        "keyword_weights": {
            "paripurna": 1.5,
            "rapat kerja": 1.2,
            "rapat gabungan": 1.2,
            "komisi": 0.5,
            "rapat": 0.5,
        },
    },
    "aspirasi-reses-konstituen": {
        "name": "Aspirasi, Reses & Konstituen",
        "description": "Penyerapan aspirasi, reses, konstituen, dapil",
        "display_order": 5,
        "priority": True,
        "min_score": 2.0,
        "keywords": (
            "aspirasi", "reses", "masa reses", "konstituen", "dapil",
            "daerah pemilihan", "penyerapan aspirasi", "aspirasi masyarakat",
            "aspirasi warga", "aspirasi rakyat", "kunjungan dapil",
            "sosialisasi", "pertemuan warga", "dialog warga",
            "musrenbang", "musyawarah perencanaan", "usulan warga",
            "usulan masyarakat", "keluhan warga", "aduan warga",
            "pokir", "pokok-pokok pikiran", "dokumen pokir",
            "perwakilan rakyat", "anggota dewan",
        ),
        "keyword_weights": {
            "aspirasi": 1.5, "reses": 1.5, "dapil": 1.2,
            "musrenbang": 1.2, "pokir": 1.2,
        },
    },
    "dinamika-fraksi-politik": {
        "name": "Dinamika Fraksi & Politik Daerah",
        "description": "Fraksi, partai, koalisi, oposisi, pilkada",
        "display_order": 6,
        "priority": True,
        "min_score": 2.0,
        "keywords": (
            "fraksi", "fraksi pdip", "fraksi golkar", "fraksi gerindra",
            "fraksi pks", "fraksi pkb", "fraksi demokrat", "fraksi pan",
            "fraksi nasdem", "fraksi ppp", "partai politik", "partai",
            "koalisi", "oposisi", "pendukung pemerintah", "poros",
            "pilkada", "pemilu", "pileg", "pilpres", "kpu", "bawaslu",
            "dpc", "dpd", "dpp", "kader", "kaderisasi", "politik",
            "politik lokal", "politik daerah", "peta politik",
            "dukungan politik", "manuver politik", "tarik menarik",
        ),
        "keyword_weights": {
            "fraksi": 1.2, "pilkada": 1.5, "pemilu": 1.5,
            "partai": 0.8, "politik": 0.5,
        },
    },
    "pendidikan": {
        "name": "Pendidikan",
        "description": "Isu pendidikan, sekolah, beasiswa",
        "display_order": 7,
        "priority": False,
        "min_score": 1.5,
        "keywords": (
            "pendidikan", "sekolah", "siswa", "guru", "kampus", "universitas",
            "beasiswa", "kurikulum", "ujian", "kelulusan", "wisuda",
            "paud", "sd", "smp", "sma", "smk", "perguruan tinggi",
            "disdikbud", "dinas pendidikan", "literasi", "riset",
        ),
        "keyword_weights": {
            "pendidikan": 1.0, "sekolah": 1.2, "siswa": 1.0,
            "guru": 1.0, "beasiswa": 1.5,
        },
    },
    "kesehatan": {
        "name": "Kesehatan",
        "description": "Isu kesehatan, RSUD, BPJS, stunting",
        "display_order": 8,
        "priority": False,
        "min_score": 1.5,
        "keywords": (
            "kesehatan", "rumah sakit", "rsud", "puskesmas", "dokter",
            "perawat", "pasien", "obat", "vaksin", "imunisasi", "stunting",
            "gizi", "posyandu", "bpjs", "dinkes", "dinas kesehatan",
            "penyakit", "wabah", "pandemi", "klinik", "apotek", "gizi buruk",
        ),
        "keyword_weights": {
            "kesehatan": 1.0, "rsud": 1.5, "puskesmas": 1.5,
            "bpjs": 1.2, "stunting": 1.5, "rumah sakit": 1.2,
        },
    },
    "infrastruktur": {
        "name": "Infrastruktur",
        "description": "Jalan, jembatan, pembangunan fisik",
        "display_order": 9,
        "priority": False,
        "min_score": 1.5,
        "keywords": (
            "infrastruktur", "jalan", "jembatan", "gedung", "bangunan",
            "fasilitas", "proyek", "pembangunan", "konstruksi", "aspal",
            "beton", "drainase", "irigasi", "bendungan", "waduk",
            "pelabuhan", "bandara", "terminal", "stasiun", "dishub",
            "pupr", "dinas pekerjaan umum", "tata ruang", "rtrw",
            "pembangunan jalan", "renovasi", "rehabilitasi",
        ),
        "keyword_weights": {
            "jalan": 0.8, "jembatan": 1.2, "gedung": 1.0,
            "infrastruktur": 1.5, "rtrw": 1.5, "pembangunan jalan": 1.5,
        },
    },
    "ekonomi": {
        "name": "Ekonomi",
        "description": "Ekonomi, UMKM, investasi, pertanian",
        "display_order": 10,
        "priority": False,
        "min_score": 1.5,
        "keywords": (
            "ekonomi", "keuangan", "investasi", "usaha", "umkm",
            "perdagangan", "pasar", "harga", "inflasi",
            "perbankan", "koperasi", "industri",
            "pertanian", "perkebunan", "perikanan", "peternakan",
            "pariwisata", "umk", "startup",
            "umr", "upah minimum", "tenaga kerja", "phk",
        ),
        "keyword_weights": {
            "ekonomi": 0.8, "umkm": 1.5, "umk": 1.2,
            "investasi": 1.0, "pasar": 0.5, "inflasi": 1.2,
            "pertanian": 1.0, "pariwisata": 1.0,
            "umr": 1.2, "upah minimum": 1.2, "phk": 1.2,
        },
    },
    "sosial": {
        "name": "Sosial",
        "description": "Isu sosial, bansos, kemiskinan, perlindungan",
        "display_order": 11,
        "priority": False,
        "min_score": 1.5,
        "keywords": (
            "sosial", "masyarakat", "warga", "penduduk", "kemiskinan",
            "bantuan", "santunan", "bansos", "pkh", "blt",
            "pemberdayaan", "perlindungan", "anak", "lansia", "disabilitas",
            "perempuan", "keluarga", "kesejahteraan", "dinsos", "pmi",
            "karang taruna", "panti", "rehabilitasi", "korban",
            "bencana", "bantuan sosial", "pengungsi", "pengemis",
        ),
        "keyword_weights": {
            "sosial": 0.8, "bansos": 1.5, "kemiskinan": 1.5,
            "bantuan": 0.8, "bencana": 1.2, "korban": 1.0,
        },
    },
    "pemerintahan": {
        "name": "Pemerintahan",
        "description": "Tata kelola pemerintahan, ASN, birokrasi",
        "display_order": 12,
        "priority": False,
        "min_score": 1.5,
        "keywords": (
            "pemerintahan", "pemkab", "pemda", "bupati",
            "wakil bupati", "sekda", "aparatur", "birokrasi",
            "pelayanan publik", "perizinan", "dpmptsp", "inspektorat",
            "bappeda", "setda", "reformasi birokrasi", "tata kelola",
            "good governance", "akuntabilitas", "transparansi",
            "dprd", "komisi", "rapat", "sidang", "program", "kebijakan",
            "paripurna", "fraksi", "anggota", "ketua",
        ),
        "keyword_weights": {
            "pemerintahan": 1.0, "pemkab": 0.8, "pemda": 0.8,
            "bupati": 0.5, "birokrasi": 1.2, "pelayanan publik": 1.5,
            "dprd": 0.3, "komisi": 0.3, "rapat": 0.3,
            "sidang": 0.3, "program": 0.3, "kebijakan": 0.3,
            "paripurna": 0.3, "fraksi": 0.3, "anggota": 0.3, "ketua": 0.3,
        },
    },
}


# =====================================================
# FALLBACK merge dengan config.CATEGORY_KEYWORDS
# =====================================================
try:
    from config import CATEGORY_KEYWORDS as _CFG_CATEGORY_KEYWORDS
    _HAS_CFG_KEYWORDS = True
except ImportError:
    _CFG_CATEGORY_KEYWORDS = {}
    _HAS_CFG_KEYWORDS = False

if _HAS_CFG_KEYWORDS:
    for _slug, _kws in _CFG_CATEGORY_KEYWORDS.items():
        if _slug not in CATEGORIES:
            CATEGORIES[_slug] = {
                "name": _slug.replace("-", " ").title(),
                "description": "",
                "display_order": 99,
                "priority": False,
                "min_score": 1.0,
                "keywords": tuple(_kws),
            }
        else:
            existing = set(CATEGORIES[_slug]["keywords"])
            existing.update(_kws)
            CATEGORIES[_slug]["keywords"] = tuple(existing)


# =====================================================
# Default bobot
# =====================================================
GENERIC_KEYWORDS_LOW_WEIGHT = {
    "dprd", "komisi", "rapat", "sidang", "program",
    "kebijakan", "paripurna", "fraksi", "anggota", "ketua",
    "masyarakat", "warga", "pasar", "ekonomi", "keuangan",
    "pendapatan", "belanja", "politik", "partai",
}

PRIORITY_KEYWORDS = {
    "raperda", "perda", "apbd", "rapbd", "reses", "aspirasi",
    "paripurna", "banggar", "bapemperda", "pansus",
    "kua", "ppas", "perda nomor", "perda kabupaten",
}


# =====================================================
# Helper — match score
# =====================================================
def _match_score(
    text: str,
    title: str,
    keywords: tuple,
    is_priority: bool,
    keyword_weights: dict | None = None,
) -> float:
    """Hitung skor match — bobot per jenis keyword."""
    score = 0.0
    weights = keyword_weights or {}

    for kw in keywords:
        kw_lower = kw.lower()

        if kw_lower in weights:
            base_weight = weights[kw_lower]
        elif kw_lower in GENERIC_KEYWORDS_LOW_WEIGHT:
            base_weight = 0.3
        elif kw_lower in PRIORITY_KEYWORDS:
            base_weight = 2.0
        else:
            base_weight = 1.0

        if kw_lower in title:
            title_bonus = 2.0 if is_priority else 1.5
            score += base_weight + title_bonus
        elif kw_lower in text:
            score += base_weight

    return score


# =====================================================
# classify_article — entry point
# =====================================================
def classify_article(
    article: dict,
    max_categories: int = 4,
) -> list[dict]:
    """Klasifikasi artikel ke kategori domain.

    Args:
        article: dict dengan `title` dan `content_clean`/`content`/`excerpt`
        max_categories: maksimal kategori per artikel (default 4)

    Returns:
        list[dict] — [{slug, score, is_primary}], sorted by score DESC.
    """
    title = (article.get("title") or "").lower()
    content = (
        article.get("content_clean")
        or article.get("content")
        or article.get("excerpt")
        or ""
    ).lower()
    text = f"{title} {content}"

    if not text.strip():
        return []

    scores = []
    for slug, cfg in CATEGORIES.items():
        keywords = cfg.get("keywords") or ()
        is_priority = bool(cfg.get("priority"))
        weights = cfg.get("keyword_weights") or {}
        min_score = float(cfg.get("min_score", 1.0))
        score = _match_score(text, title, keywords, is_priority, weights)
        if score >= min_score:
            scores.append({
                "slug": slug,
                "score": round(score, 2),
                "is_priority": is_priority,
            })

    scores.sort(key=lambda x: (x["is_priority"], x["score"]), reverse=True)
    top = scores[:max_categories]

    if top:
        top[0]["is_primary"] = True
        for c in top[1:]:
            c["is_primary"] = False

    for c in top:
        c.pop("is_priority", None)

    log.debug(
        "[CLASSIFY] %s → %s",
        (article.get("title") or "")[:60],
        [(c["slug"], c["score"]) for c in top],
    )
    return top


# =====================================================
# Aliases
# =====================================================
classify = classify_article
classify_categories = classify_article


# =====================================================
# Helper seed
# =====================================================
def list_categories_for_seed() -> list[dict]:
    out = []
    for slug, cfg in CATEGORIES.items():
        out.append({
            "slug": slug,
            "name": cfg["name"],
            "description": cfg.get("description", ""),
            "display_order": cfg.get("display_order", 99),
        })
    return out