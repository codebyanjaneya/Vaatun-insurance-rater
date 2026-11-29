"""Settings from environment variables (loaded from the git-ignored .env by the entry points). No secrets in code."""
from __future__ import annotations

import os
from pathlib import Path
import secrets
from dataclasses import dataclass, field

CONSENT_VERSION = "2026-11-29.1"
CONSENT_TEXT = (
    "I confirm that this PDF is a synthetic or de-identified motor policy that I am authorised to upload. "
    "I understand that it is stored privately until I delete it; that pages may be redacted locally and then sent "
    "to an external AI provider (Claude by Anthropic, United States) for fact extraction only if the operator has authorised "
    "external processing for my account; and that commission rates are computed deterministically from the "
    "supplied rate files."
)
CONSENT_STATEMENTS = ("synthetic_or_deidentified", "authorised_to_upload", "storage_and_processing_understood")


class ConfigError(RuntimeError):
    """Startup configuration problem. Messages name the variable, never its value."""


def _valid_db_url(url: str) -> bool:
    from urllib.parse import urlparse
    try:
        u = urlparse(url)
        return u.scheme in ("postgres", "postgresql") and bool(u.hostname) and bool(u.path.strip("/"))
    except ValueError:
        return False


def valid_supabase_url(url: str, production: bool) -> bool:
    from urllib.parse import urlparse
    try:
        u = urlparse(url)
    except ValueError:
        return False
    if not u.hostname or u.path.strip("/") or u.query:
        return False
    local = u.hostname in ("localhost", "127.0.0.1", "::1")
    return u.scheme == "https" or (u.scheme == "http" and (local or not production))


def is_production() -> bool:
    return os.environ.get("APP_ENV", "").strip().lower() == "production"


def validate_settings(s: "Settings", production: bool | None = None) -> None:
    """Fail fast in production on missing/invalid DATABASE_URL or SUPABASE_URL (values are never echoed)."""
    production = is_production() if production is None else production
    problems = []
    if not s.database_url or not _valid_db_url(s.database_url):
        problems.append("DATABASE_URL must be a postgres:// or postgresql:// URL with host and database")
    if not s.supabase_url or not valid_supabase_url(s.supabase_url, production):
        problems.append("SUPABASE_URL must be the project base URL (https in production)")
    if production:
        from rater import registry   # read at call time (tests may point it elsewhere)
        if not (Path(registry.BUNDLE_DIR) / "MANIFEST.json").is_file():
            # the API marks uploads as challenge samples by their SHA-256 in this manifest; without it every sample
            # upload would be treated as a reviewer document and refused while external processing is off
            problems.append("RATER_BUNDLE_DIR must contain the challenge bundle's MANIFEST.json")
    if problems and production:
        raise ConfigError("invalid production configuration: " + "; ".join(problems))


def _flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes")


@dataclass
class Settings:
    database_url: str = field(default_factory=lambda: os.environ.get("DATABASE_URL", ""))
    supabase_url: str = field(default_factory=lambda: os.environ.get("SUPABASE_URL", "").rstrip("/"))
    # service-role key: backend-only (storage writes, signed URLs). Never sent to a browser.
    supabase_service_key: str = field(default_factory=lambda: os.environ.get("SUPABASE_SERVICE_ROLE_KEY", ""))
    # legacy HS256 projects: the JWT secret; otherwise asymmetric keys from the project's JWKS endpoint
    supabase_jwt_secret: str = field(default_factory=lambda: os.environ.get("SUPABASE_JWT_SECRET", ""))
    storage_backend: str = field(default_factory=lambda: os.environ.get("STORAGE_BACKEND", "supabase"))
    storage_bucket: str = field(default_factory=lambda: os.environ.get("STORAGE_BUCKET", "policies"))
    local_storage_dir: str = field(default_factory=lambda: os.environ.get("LOCAL_STORAGE_DIR", "runtime/storage"))
    file_url_secret: str = field(default_factory=lambda: os.environ.get("FILE_URL_SECRET") or secrets.token_hex(32))
    public_base_url: str = field(default_factory=lambda: os.environ.get("PUBLIC_BASE_URL", "http://127.0.0.1:8000"))
    cors_origins: list[str] = field(default_factory=lambda: [o for o in os.environ.get(
        "CORS_ORIGINS", "http://localhost:3000").split(",") if o])
    # server-wide switch for sending NON-sample uploads to the external extractor. Off until the provider's
    # privacy terms and authorization requirements are reviewed. Per-user approval is needed as well.
    allow_external_uploads: bool = field(default_factory=lambda: _flag("ALLOW_EXTERNAL_UPLOADS"))
    max_upload_bytes: int = 25 * 1024 * 1024
    max_pages: int = 40
    max_uploads_per_day: int = field(default_factory=lambda: int(os.environ.get("MAX_UPLOADS_PER_DAY", "20")))
    max_reprocess_per_day: int = field(default_factory=lambda: int(os.environ.get("MAX_REPROCESS_PER_DAY", "10")))
    signed_url_ttl_s: int = 120
    lease_s: int = 600
    heartbeat_s: int = 60
    poll_s: float = 5.0
    retry_backoff_s: tuple = (60, 300, 1500)
    default_quota_wait_s: int = 3600
