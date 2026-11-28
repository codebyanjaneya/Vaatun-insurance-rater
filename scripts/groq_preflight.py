"""Check Groq configuration WITHOUT sending any document data. Never prints the API key.

Usage: python scripts/groq_preflight.py
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _env import load_env  # noqa: E402

load_env()
from extraction.provider import ProviderError, create_provider  # noqa: E402

print("GROQ_API_KEY:", "set" if os.environ.get("GROQ_API_KEY") else "NOT SET")
print("GROQ_MODEL:", os.environ.get("GROQ_MODEL") or "(default qwen/qwen3.8-27b)")
try:
    p = create_provider("groq")
    print("model:", p.verify_model())
    limits = p.probe_limits()
    print("rate limits (from response headers):", limits)
    print("images per request at this TPM:", p.max_images_for(4000))
except ProviderError as e:
    print("PREFLIGHT FAILED:", e)
    sys.exit(1)
