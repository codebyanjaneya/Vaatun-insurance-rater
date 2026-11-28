"""Locates the supplied raters/ bundle, parses each original grid once, and pairs it with its adapter."""
from __future__ import annotations

import hashlib
import os
from functools import lru_cache
from pathlib import Path

BUNDLE_DIR = Path(os.environ.get("RATER_BUNDLE_DIR",
                                 Path(__file__).resolve().parent.parent / "insurance-rater-agent-challenge"))


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _modules():
    from .insurers import go_digit, hdfc_ergo, reliance, tata_aig
    return (hdfc_ergo, go_digit, reliance, tata_aig)


@lru_cache(maxsize=4)
def load_grid(insurer_id: str, bundle: str = str(BUNDLE_DIR)):
    mod = {m.INSURER_ID: m for m in _modules()}[insurer_id]
    return mod.parse(Path(bundle))


@lru_cache(maxsize=1)
def default_registry(bundle: str = str(BUNDLE_DIR)):
    out = {}
    for m in _modules():
        grid = load_grid(m.INSURER_ID, bundle)
        out[m.INSURER_ID] = (grid, m.Adapter(grid))
    return out
