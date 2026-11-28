"""Deterministic motor-commission rating core (no LLM, no I/O beyond reading the supplied grid files)."""
from .engine import ENGINE_VERSION, rate_policy  # noqa: F401
