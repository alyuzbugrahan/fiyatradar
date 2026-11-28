"""Deterministic random number generators keyed by entity.

Every random value in the world model comes from a generator derived from a stable hash of its keys
(seed, purpose, entity, store, ...). No generator is shared between entities, so a value never depends on
how many other values were drawn before it.
"""

from __future__ import annotations

import hashlib

import numpy as np


def hash_to_int(*keys: object) -> int:
    """Stable 64-bit integer from the keys (Python's built-in hash() is salted per process)."""
    digest = hashlib.sha256("|".join(map(str, keys)).encode()).digest()
    return int.from_bytes(digest[:8], "big")


def rng(*keys: object) -> np.random.Generator:
    return np.random.default_rng(hash_to_int(*keys))
