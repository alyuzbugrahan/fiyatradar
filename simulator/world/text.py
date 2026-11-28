"""Turkish-aware text helpers shared by the catalog builder and the store renderers."""

from __future__ import annotations

_ASCII_FOLD = str.maketrans("şğıöüçŞĞİÖÜÇ", "sgioucSGIOUC")


def turkish_lower(s: str) -> str:
    # Python's lower() maps "İ" to "i" + combining dot and "I" to "i"; Turkish needs İ→i and I→ı.
    return s.replace("İ", "i").replace("I", "ı").lower()


def turkish_upper(s: str) -> str:
    return s.replace("i", "İ").replace("ı", "I").upper()


def strip_turkish(s: str) -> str:
    """Replace Turkish-specific letters by their ASCII look-alikes (ş→s, ğ→g, İ→I, ...)."""
    return s.translate(_ASCII_FOLD)
