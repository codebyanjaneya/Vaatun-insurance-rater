"""Production configuration and token-issuer hardening. No database needed."""
import time

import jwt
import pytest

from backend.app.auth import AuthError, TokenVerifier
from backend.app.config import ConfigError, Settings, validate_settings

SECRET = "test-secret-not-a-real-key-0123456789abcdef"
BASE = "https://proj.supabase.test"


def tok(iss=f"{BASE}/auth/v1", aud="authenticated", exp_in=600, role="authenticated", secret=SECRET):
    now = int(time.time())
    claims = {"sub": "u1", "aud": aud, "role": role, "iss": iss, "iat": now, "exp": now + exp_in}
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, secret, "HS256")   # iss=None: no issuer


def settings(**kw):
    base = dict(database_url="postgresql://app:pw@db.example.test:5432/postgres", supabase_url=BASE,
                supabase_jwt_secret="", storage_backend="local")
    return Settings(**{**base, **kw})


def test_valid_production_configuration_passes():
    validate_settings(settings(), production=True)


@pytest.mark.parametrize("db", ["", "not a url", "mysql://h/db", "postgresql:///db", "postgresql://host"])
def test_production_requires_a_valid_database_url_without_echoing_it(db):
    with pytest.raises(ConfigError) as e:
        validate_settings(settings(database_url=db), production=True)
    assert "DATABASE_URL" in str(e.value) and (not db or db not in str(e.value))


@pytest.mark.parametrize("url", ["", "proj.supabase.co", "http://proj.supabase.co", "https://proj.supabase.co/auth/v1",
                                 "ftp://proj.supabase.co"])
def test_production_requires_a_valid_supabase_url(url):
    with pytest.raises(ConfigError, match="SUPABASE_URL"):
        validate_settings(settings(supabase_url=url), production=True)


def test_secret_values_never_appear_in_errors():
    with pytest.raises(ConfigError) as e:
        validate_settings(settings(database_url="postgresql://app:hunter2@/x", supabase_url=""), production=True)
    assert "hunter2" not in str(e.value)


def test_local_development_is_not_blocked():
    validate_settings(settings(supabase_url="http://127.0.0.1:54321"), production=True)    # local stack over http
    validate_settings(settings(database_url=""), production=False)                        # dev: no fail-fast


@pytest.mark.parametrize("url", ["", None, "proj.supabase.co"])
def test_issuer_check_is_never_silently_disabled(url):
    with pytest.raises(ValueError, match="SUPABASE_URL"):
        TokenVerifier(url, SECRET)


def test_valid_token_and_wrong_issuer_audience_expiry_signature():
    v = TokenVerifier(BASE + "/", SECRET)                         # trailing slash tolerated
    assert v.verify(tok()).id == "u1"
    for bad in (tok(iss="https://evil.test/auth/v1"), tok(iss=None), tok(aud="anon"), tok(exp_in=-120),
                tok(secret="another-secret-0123456789abcdef-xyz"), tok(role="anon")):
        with pytest.raises(AuthError):
            v.verify(bad)


def test_production_requires_the_bundle_manifest_for_sample_recognition(monkeypatch, tmp_path):
    from rater import registry
    monkeypatch.setattr(registry, "BUNDLE_DIR", tmp_path)
    with pytest.raises(ConfigError, match="MANIFEST.json"):
        validate_settings(settings(), production=True)
    validate_settings(settings(), production=False)          # development: no fail-fast
