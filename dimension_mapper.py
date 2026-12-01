"""Mapping anggota DPRD dari teks artikel — return metadata match lengkap."""
from __future__ import annotations
import re
import unicodedata
from difflib import SequenceMatcher

# Cache member dari Supabase
_MEMBER_CACHE: list[dict] | None = None


def _normalize(text: str) -> str:
    if not text:
        return ""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", text.lower()).strip()


def _load_members() -> list[dict]:
    global _MEMBER_CACHE
    if _MEMBER_CACHE is not None:
        return _MEMBER_CACHE
    try:
        from supabase_client import get_client
        sb = get_client()
        res = (
            sb.table("members")
            .select("id,full_name,aliases")
            .eq("is_active", True)
            .execute()
        )
        _MEMBER_CACHE = res.data or []
    except Exception:
        _MEMBER_CACHE = []
    return _MEMBER_CACHE


def _fuzzy_ratio(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio()


def map_members(article: dict, threshold: float = 0.85) -> list[dict]:
    """Return list of {member_id, full_name, matched_alias,
    match_confidence, match_method, context_snippet}.

    Kompatibel dengan `enrich_article()` di filter_dprd.py — hanya
    perlu di-serialize ke article_members saat save.
    """
    text = " ".join(str(article.get(k) or "") for k in
                    ("title", "summary", "content", "content_clean"))
    if not text.strip():
        return []
    text_norm = _normalize(text)

    members = _load_members()
    if not members:
        return []

    matches: dict[str, dict] = {}

    for m in members:
        mid = m["id"]
        full = m.get("full_name") or ""
        full_norm = _normalize(full)
        if not full_norm:
            continue

        aliases = m.get("aliases") or []
        if isinstance(aliases, str):
            aliases = [aliases]
        alias_list = [a for a in aliases if a]

        # 1. Exact full_name
        if full_norm in text_norm:
            matches[mid] = {
                "member_id": mid,
                "full_name": full,
                "matched_alias": full,
                "match_confidence": 1.0,
                "match_method": "name_exact",
                "context_snippet": _snippet(text, full),
            }
            continue

        # 2. Exact alias
        hit = next((a for a in alias_list
                    if _normalize(a) and _normalize(a) in text_norm), None)
        if hit:
            matches[mid] = {
                "member_id": mid,
                "full_name": full,
                "matched_alias": hit,
                "match_confidence": 0.95,
                "match_method": "alias_exact",
                "context_snippet": _snippet(text, hit),
            }
            continue

        # 3. Fuzzy (sliding window per kalimat)
        best = (0.0, None, None)
        for sentence in re.split(r"[.!?]\s+", text_norm):
            tokens = sentence.split()
            for n in (2, 3, 4):
                for i in range(len(tokens) - n + 1):
                    cand = " ".join(tokens[i:i + n])
                    score = _fuzzy_ratio(cand, full_norm)
                    if score > best[0]:
                        best = (score, cand, full_norm)

        if best[0] >= threshold and best[1]:
            matches[mid] = {
                "member_id": mid,
                "full_name": full,
                "matched_alias": best[1],
                "match_confidence": round(best[0], 4),
                "match_method": "fuzzy",
                "context_snippet": _snippet(text, best[1]),
            }

    return list(matches.values())


def _snippet(text: str, needle: str, radius: int = 60) -> str:
    if not needle:
        return ""
    idx = text.lower().find(needle.lower())
    if idx < 0:
        return ""
    start = max(0, idx - radius)
    end = min(len(text), idx + len(needle) + radius)
    return text[start:end].strip()