import os
import logging
from typing import Optional

import httpx
import jwt
from jwt import PyJWKClient
from fastapi import Header, HTTPException

logger = logging.getLogger(__name__)

SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
SUPABASE_JWT_SECRET = os.getenv("SUPABASE_JWT_SECRET", "")

_REST_URL = f"{SUPABASE_URL}/rest/v1/decks"
_REST_HEADERS = {
    "apikey": SUPABASE_SERVICE_ROLE_KEY,
    "Authorization": f"Bearer {SUPABASE_SERVICE_ROLE_KEY}",
    "Content-Type": "application/json",
}

# Projects migrated to Supabase's newer "JWT signing keys" sign access
# tokens asymmetrically (ES256/RS256) and publish the public keys here,
# instead of a shared HS256 secret. Lazily built since it does a network
# fetch on first use.
_JWKS_URL = f"{SUPABASE_URL}/auth/v1/.well-known/jwks.json" if SUPABASE_URL else ""
_jwks_client: Optional[PyJWKClient] = None


def _get_jwks_client() -> Optional[PyJWKClient]:
    global _jwks_client
    if not _JWKS_URL:
        return None
    if _jwks_client is None:
        _jwks_client = PyJWKClient(_JWKS_URL, cache_keys=True)
    return _jwks_client


def get_optional_user_id(authorization: Optional[str] = Header(default=None)) -> Optional[str]:
    """Verify a Supabase access token if one was sent.

    Never blocks the request: a missing or invalid token just means the
    caller is treated as anonymous. Building a deck has to keep working
    without an account — auth only adds persistence on top of that.

    Supabase projects sign access tokens either with a shared HS256 secret
    (legacy) or with a rotating asymmetric key published via JWKS (current
    default for new projects). Support both: pick the verification method
    based on the token's own header instead of assuming one scheme.
    """
    if not authorization or not authorization.startswith("Bearer "):
        return None

    token = authorization[len("Bearer "):]
    try:
        alg = jwt.get_unverified_header(token).get("alg", "HS256")
        if alg == "HS256":
            if not SUPABASE_JWT_SECRET:
                logger.warning("SUPABASE_JWT_SECRET not configured; ignoring auth token")
                return None
            payload = jwt.decode(
                token,
                SUPABASE_JWT_SECRET,
                algorithms=["HS256"],
                audience="authenticated",
            )
        else:
            jwks_client = _get_jwks_client()
            if not jwks_client:
                logger.warning("SUPABASE_URL not configured; ignoring auth token")
                return None
            signing_key = jwks_client.get_signing_key_from_jwt(token)
            payload = jwt.decode(
                token,
                signing_key.key,
                algorithms=[alg],
                audience="authenticated",
            )
        return payload.get("sub")
    except jwt.PyJWTError as e:
        logger.warning("Rejected invalid Supabase token: %s", e)
        return None


def require_user_id(authorization: Optional[str] = Header(default=None)) -> str:
    """Like get_optional_user_id, but for routes that only make sense for a
    signed-in user (viewing/deleting a saved deck) — no token means 401.
    """
    user_id = get_optional_user_id(authorization)
    if not user_id:
        raise HTTPException(401, "Sign in required.")
    return user_id


def insert_deck(user_id: str, name: str, card_count: int, s3_key: str) -> Optional[dict]:
    if not SUPABASE_URL or not SUPABASE_SERVICE_ROLE_KEY:
        logger.warning("Supabase not configured; skipping deck persistence")
        return None
    try:
        resp = httpx.post(
            _REST_URL,
            headers={**_REST_HEADERS, "Prefer": "return=representation"},
            json={"user_id": user_id, "name": name, "card_count": card_count, "s3_key": s3_key},
            timeout=10,
        )
        resp.raise_for_status()
        rows = resp.json()
        return rows[0] if rows else None
    except Exception as e:
        logger.warning("Failed to save deck to Supabase: %s", e)
        return None


def get_deck(deck_id: str, user_id: str) -> Optional[dict]:
    """Fetch a deck, scoped to user_id. service_role bypasses RLS, so this
    filter is what actually stops one user from reaching another's deck.
    """
    if not SUPABASE_URL or not SUPABASE_SERVICE_ROLE_KEY:
        return None
    try:
        resp = httpx.get(
            _REST_URL,
            headers=_REST_HEADERS,
            params={"id": f"eq.{deck_id}", "user_id": f"eq.{user_id}", "select": "*"},
            timeout=10,
        )
        resp.raise_for_status()
        rows = resp.json()
        return rows[0] if rows else None
    except Exception as e:
        logger.warning("Failed to fetch deck from Supabase: %s", e)
        return None


def delete_deck(deck_id: str, user_id: str) -> bool:
    """Delete a deck row, scoped to user_id for the same reason as get_deck."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_ROLE_KEY:
        return False
    try:
        resp = httpx.delete(
            _REST_URL,
            headers={**_REST_HEADERS, "Prefer": "return=representation"},
            params={"id": f"eq.{deck_id}", "user_id": f"eq.{user_id}"},
            timeout=10,
        )
        resp.raise_for_status()
        return len(resp.json()) > 0
    except Exception as e:
        logger.warning("Failed to delete deck from Supabase: %s", e)
        return False
