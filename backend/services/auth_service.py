"""Authentication for the Companion API.

The user is ALWAYS derived from the Supabase session access token in
the ``Authorization: Bearer <token>`` header. A ``user_id`` supplied
in a request body is never trusted for identity (routes accept it
only as an optional explicit override that is ignored unless it
exactly matches the token user).

Method (primary): local JWT verification against Supabase JWKS.
  * JWKS fetched from ``<SUPABASE_URL>/auth/v1/.well-known/jwks.json``,
    cached in memory for 1 hour.
  * The token's ``kid`` selects the key; the key is built with
    ``jwt.PyJWK`` so both RSA (RS256) and EC (ES256) signing keys work
    — this project signs with ES256. Signature, ``exp``,
    ``aud == "authenticated"`` and ``iss`` are verified (PyJWT).
  * On success returns (user_id, "jwt-jwks").

Method (fallback): Supabase Auth ``getUser``.
  * If PyJWT/cryptography is unavailable, the JWKS fetch fails, or no
    key matches, we call ``GET <SUPABASE_URL>/auth/v1/user`` with the
    Bearer token. Supabase validates the token server-side and returns
    the user; the returned ``id`` is used.
  * On success returns (user_id, "auth-getuser").

Anything else -> (None, <reason>); routes answer 401.
"""
import os
import time

import requests

# NOTE: env vars are read lazily (getters), never at import time —
# app.py imports this module before load_dotenv() runs.


def _supabase_url():
    return os.getenv("SUPABASE_URL", "")


def _supabase_key():
    return os.getenv("SUPABASE_KEY", "")  # anon key


def _jwks_url():
    url = _supabase_url()
    return f"{url}/auth/v1/.well-known/jwks.json" if url else ""


_JWKS_CACHE = {"keys": None, "fetched_at": 0.0}
_JWKS_TTL_SECONDS = 3600


def get_bearer_token(flask_request):
    """Extract the Bearer token from the Authorization header."""
    auth = flask_request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        return None
    token = auth[len("Bearer "):].strip()
    return token or None


def _fetch_jwks():
    now = time.time()
    if _JWKS_CACHE["keys"] is not None and now - _JWKS_CACHE["fetched_at"] < _JWKS_TTL_SECONDS:
        return _JWKS_CACHE["keys"]
    resp = requests.get(_jwks_url(), timeout=10)
    resp.raise_for_status()
    keys = resp.json().get("keys", [])
    _JWKS_CACHE["keys"] = keys
    _JWKS_CACHE["fetched_at"] = now
    return keys


def _verify_jwt_jwks(token):
    """Verify the Supabase JWT locally against the JWKS. Returns the
    ``sub`` (user id) or raises. Works for both RSA (RS256) and EC
    (ES256) signing keys — PyJWK builds the right key type."""
    import jwt  # PyJWT (+ cryptography for RS256/ES256); optional dependency

    header = jwt.get_unverified_header(token)
    kid = header.get("kid")
    if not kid:
        raise ValueError("token has no kid")
    keys = _fetch_jwks()
    jwk = next((k for k in keys if k.get("kid") == kid), None)
    if jwk is None:
        raise ValueError("no matching JWKS key")
    alg = jwk.get("alg") or header.get("alg")
    if not alg:
        raise ValueError("token/JWKS carry no alg")
    key = jwt.PyJWK(jwk).key
    claims = jwt.decode(
        token, key, algorithms=[alg],
        audience="authenticated",
        issuer=f"{_supabase_url()}/auth/v1",
        options={"require": ["exp", "sub"]},
    )
    return claims["sub"]


def _verify_via_get_user(token):
    """Fallback: ask Supabase Auth to validate the token. Returns the
    user id, or raises."""
    resp = requests.get(
        f"{_supabase_url()}/auth/v1/user",
        headers={"apikey": _supabase_key(), "Authorization": f"Bearer {token}"},
        timeout=10)
    resp.raise_for_status()
    return resp.json()["id"]


def verify_token(token):
    """Verify a Supabase access token.

    Returns ``(user_id, method)`` where method is ``"jwt-jwks"`` or
    ``"auth-getuser"``; on failure returns ``(None, reason)``.
    """
    if not token:
        return None, "missing token"
    if not _supabase_url():
        return None, "supabase not configured"
    try:
        return _verify_jwt_jwks(token), "jwt-jwks"
    except Exception as e:
        jwks_error = str(e)
    try:
        return _verify_via_get_user(token), "auth-getuser"
    except Exception as e:
        return None, f"jwt-jwks failed ({jwks_error}); getUser failed ({e})"


def require_auth(flask_request):
    """Flask helper: returns ``(user_id, token, method)`` or
    ``(None, None, reason)`` when the request is unauthenticated."""
    token = get_bearer_token(flask_request)
    user_id, method_or_reason = verify_token(token)
    if user_id is None:
        return None, None, method_or_reason
    return user_id, token, method_or_reason


def check_body_user_id_matches(body, token_user_id):
    """A client-supplied user_id is accepted only as an explicit
    override that must exactly match the token user; anything else is
    ignored (identity always comes from the token). Returns True when
    the body either has no user_id or it matches."""
    if not isinstance(body, dict):
        return True
    supplied = body.get("user_id")
    if supplied is None:
        return True
    return str(supplied) == str(token_user_id)
