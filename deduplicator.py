"""Story clustering: kemiripan teks 48 jam."""

import re
from difflib import SequenceMatcher

SIMILARITY_THRESHOLD = 0.75
STOP = {
    "yang", "dan", "di", "ke", "dari", "untuk", "pada", "ini", "itu",
    "dengan", "atau", "juga", "akan", "telah", "sudah", "dalam",
    "adalah", "oleh", "kata", "ujar", "menurut", "bisa", "tidak",
}


def _tokenize(text: str, max_chars: int = 600) -> str:
    words = re.findall(r"\w+", (text or "").lower())
    return " ".join(w for w in words if w not in STOP)[:max_chars]


def text_similarity(a: str, b: str) -> float:
    ta, tb = _tokenize(a), _tokenize(b)
    if not ta or not tb:
        return 0.0
    return SequenceMatcher(None, ta, tb).ratio()