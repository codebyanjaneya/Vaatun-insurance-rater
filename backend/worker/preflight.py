"""Startup checks for the production-connected worker. Each check returns (ok, message); messages name settings and
files, never their values. No inference request is made: the provider key is checked for presence and shape only."""
from __future__ import annotations

import hashlib
import importlib
import json
import os
from pathlib import Path
from urllib.parse import parse_qs, urlparse

REQUIRED_MODULES = ("psycopg", "psycopg_pool", "fitz", "pdfplumber", "openpyxl", "pydantic", "httpx")
OCR_MODULES = ("rapidocr_onnxruntime", "onnxruntime")
REQUIRED_TABLES = ("jobs", "documents", "analyses", "extraction_checkpoints", "provider_quota", "worker_heartbeats")


def check_environment(production: bool) -> list[tuple[bool, str]]:
    out = []
    provider = os.environ.get("RATER_PROVIDER", "groq")
    out.append((provider in ("groq", "claude", "mock", "groq-replay"), f"RATER_PROVIDER is {provider!r}"))
    if production:
        out.append((provider in ("groq", "claude"), "production uses a live provider (RATER_PROVIDER=groq or claude)"))
        for bad in ("RATER_ALLOW_MOCK_PROVIDER", "RATER_ALLOW_REPLAY", "RATER_CHECKPOINT_FALLBACK_DIR",
                    "RATER_ALLOW_EXTERNAL_UPLOADS"):
            out.append((not os.environ.get(bad), f"{bad} is not set in production"))
        out.append((os.environ.get("STORAGE_BACKEND") == "supabase", "STORAGE_BACKEND=supabase"))
        out.append((bool(os.environ.get("SUPABASE_SERVICE_ROLE_KEY")), "SUPABASE_SERVICE_ROLE_KEY is set"))
    if provider == "groq":
        key = os.environ.get("GROQ_API_KEY", "")
        out.append((key.startswith("gsk_") and len(key) > 20, "GROQ_API_KEY is set and looks like a Groq key (not called)"))
    if provider == "claude":
        key = os.environ.get("ANTHROPIC_API_KEY", "")
        out.append((key.startswith("sk-ant-") and len(key) > 20,
                    "ANTHROPIC_API_KEY is set and looks like an Anthropic key (not called)"))
        try:
            from extraction.claude_provider import ClaudeProvider
            p = ClaudeProvider.from_env(client=object())              # no network: limits and ledger only
            p.ledger.add(0.0, note="startup check")                  # proves the spend ledger is writable
            b = p.budget_status()
            out.append((True, f"Claude spending limits: ${b['per_document_usd']:.2f} per document, "
                              f"${b['per_24h_usd']:.2f} per 24 h (spent ${b['spent_24h_usd']:.2f}), "
                              f"${b['lifetime_usd']:.2f} lifetime (spent ${b['spent_total_usd']:.2f})"))
        except Exception as e:                                       # noqa: BLE001 - reported, never fatal to the check run
            out.append((False, f"Claude spending limits cannot be enforced: {type(e).__name__}"))
    return out


def check_database_url(url: str, production: bool) -> tuple[bool, str]:
    """Remote databases must use TLS: sslmode=require (or verify-ca / verify-full) in DATABASE_URL."""
    try:
        u = urlparse(url)
    except ValueError:
        return False, "DATABASE_URL is not a valid URL"
    local = u.hostname in ("localhost", "127.0.0.1", "::1")
    mode = (parse_qs(u.query).get("sslmode") or [""])[0]
    if local:
        return True, "DATABASE_URL points at a local database"
    if mode in ("require", "verify-ca", "verify-full"):
        return True, f"DATABASE_URL uses TLS (sslmode={mode})"
    return False, "DATABASE_URL must include sslmode=require for a remote database"


def check_modules(needs_ocr: bool) -> list[tuple[bool, str]]:
    out = []
    for m in REQUIRED_MODULES + (OCR_MODULES if needs_ocr else ()):
        try:
            importlib.import_module(m)
            out.append((True, f"module {m} available"))
        except Exception as e:  # noqa: BLE001 - any import failure is a failed check
            out.append((False, f"module {m} cannot be imported ({type(e).__name__})"))
    return out


def check_bundle(bundle: Path) -> tuple[bool, str]:
    manifest = bundle / "MANIFEST.json"
    if not manifest.exists():
        return False, f"challenge bundle not found (set RATER_BUNDLE_DIR); expected {manifest.name} in it"
    try:
        files = json.loads(manifest.read_text(encoding="utf-8"))["files"]
    except (ValueError, KeyError):
        return False, "challenge bundle MANIFEST.json is unreadable"
    bad = []
    for f in files:
        p = bundle / f["path"]
        if not p.exists() or hashlib.sha256(p.read_bytes()).hexdigest() != f["sha256"]:
            bad.append(f["path"])
    if bad:
        return False, f"challenge bundle: {len(bad)} file(s) missing or changed: {', '.join(bad[:3])}"
    return True, f"challenge bundle verified ({len(files)} files match MANIFEST.json checksums)"


def check_database(db) -> list[tuple[bool, str]]:
    try:
        with db.service_tx() as cur:
            cur.execute("select 1 as ok")
            cur.fetchone()
            cur.execute("select table_name from information_schema.tables where table_schema = 'public'")
            have = {r["table_name"] for r in cur.fetchall()}
    except Exception as e:  # noqa: BLE001
        return [(False, f"database connection failed ({type(e).__name__})")]
    missing = [t for t in REQUIRED_TABLES if t not in have]
    return [(True, "database reachable"),
            (not missing, "database schema up to date" if not missing else f"migrations missing: tables {', '.join(missing)}")]


def run(settings, db, production: bool, bundle: Path) -> list[tuple[bool, str]]:
    provider = os.environ.get("RATER_PROVIDER", "groq")
    results = check_environment(production)
    results.append(check_database_url(settings.database_url, production))
    results += check_modules(needs_ocr=provider != "mock")
    results.append(check_bundle(bundle))
    results += check_database(db)
    return results
