"""Supabase access-token verification (signature, expiry, issuer, audience). Asymmetric keys come from the
project's JWKS endpoint; legacy projects use the HS256 JWT secret."""
from __future__ import annotations

from dataclasses import dataclass

import jwt


class AuthError(Exception):
    pass


@dataclass(frozen=True)
class User:
    id: str
    email: str | None


class TokenVerifier:
    def __init__(self, supabase_url: str, jwt_secret: str = "", jwks_client=None, leeway_s: int = 30):
        if not supabase_url or not supabase_url.startswith(("https://", "http://")):
            # the issuer is always enforced: no URL means no way to verify who issued a token
            raise ValueError("SUPABASE_URL is required for token verification (issuer check)")
        supabase_url = supabase_url.rstrip("/")
        self.issuer = f"{supabase_url}/auth/v1"
        self.secret = jwt_secret
        self.jwks = jwks_client or (None if jwt_secret else
                                    jwt.PyJWKClient(f"{supabase_url}/auth/v1/.well-known/jwks.json",
                                                    cache_keys=True, lifespan=600))
        self.leeway = leeway_s

    def verify(self, token: str) -> User:
        try:
            if self.secret:
                key, algs = self.secret, ["HS256"]
            else:
                key, algs = self.jwks.get_signing_key_from_jwt(token).key, ["ES256", "RS256"]
            claims = jwt.decode(token, key, algorithms=algs, audience="authenticated", issuer=self.issuer,
                                leeway=self.leeway, options={"require": ["exp", "sub", "aud"]})
        except (jwt.PyJWTError, ValueError) as e:
            raise AuthError(f"invalid token ({type(e).__name__})") from None
        if claims.get("role") != "authenticated":
            raise AuthError("not a signed-in user")
        return User(id=claims["sub"], email=claims.get("email"))
