"""Cache Google search results — hemat request & percepat query.

Fitur:
- Cache per nama (case-insensitive)
- TTL default 24 jam
- Auto-cleanup file kadaluarsa
- Graceful fallback jika cache error
- Metadata: cached_at, name, results

Usage:
    from google_cache import search_with_cache
    results = search_with_cache("Rohaman", search_member_news)
"""
from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Any

# =====================================================
# Konfigurasi
# =====================================================
CACHE_DIR = Path(".cache/google_search")
CACHE_TTL_HOURS = 24
CACHE_MAX_FILES = 500  # batas maksimal file cache (auto-cleanup)
_CACHE_VERSION = "1"


# =====================================================
# Helper
# =====================================================
def _cache_key(name: str) -> str:
    """Hash nama jadi filename aman."""
    raw = f"{_CACHE_VERSION}:{name.strip().lower()}"
    return hashlib.md5(raw.encode("utf-8")).hexdigest()


def _cache_path(name: str) -> Path:
    return CACHE_DIR / f"{_cache_key(name)}.json"


def _ensure_dir() -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


# =====================================================
# Public API — Cache operations
# =====================================================
def get_cached(name: str, ttl_hours: int = CACHE_TTL_HOURS) -> list | None:
    """Ambil hasil cache jika masih valid (dalam TTL).

    Return None jika:
    - File tidak ada
    - File rusak/corrupt
    - Sudah expired
    - Version mismatch
    """
    path = _cache_path(name)
    if not path.exists():
        return None

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        # File rusak → hapus, anggap cache miss
        try:
            path.unlink()
        except OSError:
            pass
        return None

    # Validasi shape
    if not isinstance(data, dict):
        return None
    if data.get("version") != _CACHE_VERSION:
        return None
    if data.get("name", "").strip().lower() != name.strip().lower():
        return None

    # Cek TTL
    try:
        cached_at = datetime.fromisoformat(data["cached_at"])
    except (KeyError, ValueError):
        return None

    age = _now_utc() - cached_at
    if age > timedelta(hours=ttl_hours):
        # Expired → hapus
        try:
            path.unlink()
        except OSError:
            pass
        return None

    results = data.get("results")
    return results if isinstance(results, list) else None


def save_cache(name: str, results: list) -> bool:
    """Simpan hasil ke cache. Return True jika sukses."""
    if not isinstance(results, list):
        return False

    try:
        _ensure_dir()
        path = _cache_path(name)
        payload = {
            "version": _CACHE_VERSION,
            "cached_at": _now_utc().isoformat(),
            "name": name.strip(),
            "results": results,
            "result_count": len(results),
        }
        # Write atomic: temp file → rename
        tmp_path = path.with_suffix(".json.tmp")
        tmp_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp_path.replace(path)
        return True
    except (OSError, TypeError, ValueError):
        return False


def clear_cache(name: str | None = None) -> int:
    """Hapus cache. Jika name=None, hapus semua.

    Return jumlah file yang dihapus.
    """
    if not CACHE_DIR.exists():
        return 0

    if name:
        path = _cache_path(name)
        if path.exists():
            try:
                path.unlink()
                return 1
            except OSError:
                return 0
        return 0

    # Hapus semua
    count = 0
    for p in CACHE_DIR.glob("*.json"):
        try:
            p.unlink()
            count += 1
        except OSError:
            pass
    return count


def cleanup_expired(ttl_hours: int = CACHE_TTL_HOURS) -> int:
    """Hapus file cache yang expired. Return jumlah file dihapus."""
    if not CACHE_DIR.exists():
        return 0

    now = _now_utc()
    cutoff = now - timedelta(hours=ttl_hours)
    deleted = 0

    for p in CACHE_DIR.glob("*.json"):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            cached_at = datetime.fromisoformat(data.get("cached_at", ""))
            if cached_at < cutoff:
                p.unlink()
                deleted += 1
        except (json.JSONDecodeError, OSError, ValueError, KeyError):
            # File rusak → hapus
            try:
                p.unlink()
                deleted += 1
            except OSError:
                pass
    return deleted


def cleanup_max_files(max_files: int = CACHE_MAX_FILES) -> int:
    """Hapus file terlama jika jumlah cache > max_files."""
    if not CACHE_DIR.exists():
        return 0

    files = sorted(
        CACHE_DIR.glob("*.json"),
        key=lambda p: p.stat().st_mtime,
    )
    excess = len(files) - max_files
    if excess <= 0:
        return 0

    deleted = 0
    for p in files[:excess]:
        try:
            p.unlink()
            deleted += 1
        except OSError:
            pass
    return deleted


def cache_stats() -> dict:
    """Info cache: jumlah file, ukuran total, TTL."""
    stats = {
        "dir": str(CACHE_DIR),
        "file_count": 0,
        "total_bytes": 0,
        "ttl_hours": CACHE_TTL_HOURS,
        "max_files": CACHE_MAX_FILES,
    }
    if not CACHE_DIR.exists():
        return stats

    for p in CACHE_DIR.glob("*.json"):
        try:
            stats["file_count"] += 1
            stats["total_bytes"] += p.stat().st_size
        except OSError:
            pass
    return stats


# =====================================================
# Main entry: search dengan cache
# =====================================================
def search_with_cache(
    name: str,
    search_fn: Callable[..., list],
    *,
    ttl_hours: int = CACHE_TTL_HOURS,
    force_refresh: bool = False,
    on_hit: Callable[[str], None] | None = None,
    on_miss: Callable[[str], None] | None = None,
    **search_kwargs: Any,
) -> tuple[list, bool]:
    """Cari dengan cache. Return (results, from_cache).

    Args:
        name: Nama yang dicari
        search_fn: Fungsi search (misal search_member_news)
        ttl_hours: TTL cache (default 24 jam)
        force_refresh: Paksa fetch baru, abaikan cache
        on_hit: Callback saat cache hit (misal untuk print log)
        on_miss: Callback saat cache miss
        **search_kwargs: Argumen tambahan ke search_fn

    Returns:
        (results, from_cache)
        - results: list hasil
        - from_cache: True jika dari cache, False jika fetch baru
    """
    # Coba cache (kecuali force_refresh)
    if not force_refresh:
        cached = get_cached(name, ttl_hours=ttl_hours)
        if cached is not None:
            if on_hit:
                on_hit(name)
            return cached, True

    # Cache miss → fetch baru
    if on_miss:
        on_miss(name)
    try:
        results = search_fn(name, **search_kwargs)
    except Exception as exc:
        print(f"[cache] search_fn error untuk '{name}': {exc}")
        return [], False

    if not isinstance(results, list):
        results = []

    # Simpan ke cache (hanya kalau ada hasil)
    if results:
        save_cache(name, results)
        # Auto cleanup: expired + max files
        try:
            cleanup_expired(ttl_hours)
            cleanup_max_files()
        except Exception:
            pass

    return results, False


# =====================================================
# CLI untuk maintenance (optional)
# =====================================================
if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Google cache maintenance")
    parser.add_argument("--stats", action="store_true", help="Info cache")
    parser.add_argument("--clear", action="store_true", help="Hapus semua cache")
    parser.add_argument("--clear-name", help="Hapus cache untuk 1 nama")
    parser.add_argument("--cleanup", action="store_true", help="Hapus expired")
    args = parser.parse_args()

    if args.clear:
        n = clear_cache()
        print(f"✅ Dihapus {n} file cache")
    elif args.clear_name:
        n = clear_cache(args.clear_name)
        print(f"✅ Dihapus {n} file cache untuk '{args.clear_name}'")
    elif args.cleanup:
        n = cleanup_expired()
        print(f"✅ Dihapus {n} file cache expired")
    elif args.stats:
        s = cache_stats()
        print(f"📁 Cache dir: {s['dir']}")
        print(f"📄 File count: {s['file_count']}")
        print(f"💾 Total size: {s['total_bytes'] / 1024:.1f} KB")
        print(f"⏱️  TTL: {s['ttl_hours']} jam")
        print(f"📊 Max files: {s['max_files']}")
    else:
        parser.print_help()