"""Minimal PostgREST client for the Companion services.

Every call authenticates as the *user* whose token was verified by
auth_service: ``apikey`` is the public anon key, ``Authorization`` is
``Bearer <user access token>``. PostgREST then runs as that user, so
RLS policies (``auth.uid() = user_id``) apply. No service-role key is
used or needed here, and the backend never impersonates a user.
"""
import os

import requests

# NOTE: env vars are read lazily (getters below), never at import time —
# app.py imports this module before load_dotenv() runs, so module-level
# os.getenv() calls would see empty values and every call would 401.


def _supabase_url():
    return os.getenv("SUPABASE_URL", "")


def _supabase_key():
    return os.getenv("SUPABASE_KEY", "")  # anon key (public)


class SupabaseRestError(Exception):
    def __init__(self, status, text):
        super().__init__(f"Supabase REST {status}: {text[:300]}")
        self.status = status
        self.text = text


def _headers(token, prefer=None):
    headers = {
        "apikey": _supabase_key(),
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    if prefer:
        headers["Prefer"] = prefer
    return headers


def _url(table):
    return f"{_supabase_url()}/rest/v1/{table}"


def rest_get(token, table, params=None):
    """GET rows. Returns a list (empty on any non-2xx, never raises for
    a missing table — callers treat [] as 'no data')."""
    if not _supabase_url() or not _supabase_key():
        return []
    try:
        resp = requests.get(_url(table), headers=_headers(token),
                            params=params or {}, timeout=10)
    except Exception:
        return []
    if resp.status_code in (200, 206):
        try:
            return resp.json()
        except Exception:
            return []
    return []


def rest_get_one(token, table, params=None):
    rows = rest_get(token, table, params)
    return rows[0] if rows else None


def rest_post(token, table, data, prefer="return=representation"):
    """INSERT one row. Returns the created row dict, or None on failure."""
    if not _supabase_url() or not _supabase_key():
        return None
    try:
        resp = requests.post(_url(table), headers=_headers(token, prefer),
                             json=data, timeout=10)
    except Exception:
        return None
    if resp.status_code in (200, 201):
        try:
            body = resp.json()
        except Exception:
            return {}
        if isinstance(body, list):
            return body[0] if body else {}
        return body
    return None


def rest_upsert(token, table, data, on_conflict=None):
    """INSERT ... ON CONFLICT merge (PostgREST resolution). Returns the
    row dict, or None on failure. ``on_conflict`` names the unique
    columns (e.g. "user_id,fact_key") — without it PostgREST only
    detects conflicts on the primary key and a correction to an
    existing fact would fail with 409 instead of updating. Used for
    user_memory (unique user_id+fact_key) and companion_consent (PK
    user_id)."""
    if not _supabase_url() or not _supabase_key():
        return None
    params = {}
    if on_conflict:
        params["on_conflict"] = on_conflict
    try:
        resp = requests.post(
            _url(table),
            headers=_headers(token, "return=representation,resolution=merge-duplicates"),
            params=params,
            json=data, timeout=10)
    except Exception:
        return None
    if resp.status_code in (200, 201):
        try:
            body = resp.json()
        except Exception:
            return {}
        if isinstance(body, list):
            return body[0] if body else {}
        return body
    return None


def rpc_post(token, function, body, _post_fn=None):
    """Call a PostgREST RPC function as the user (RLS applies via the
    user token, same as every other helper here). Returns the parsed
    JSON body on 2xx, else None. ``_post_fn`` is a test injection."""
    if not _supabase_url() or not _supabase_key():
        return None
    post = _post_fn or requests.post
    try:
        resp = post(f"{_supabase_url()}/rest/v1/rpc/{function}",
                    headers=_headers(token), json=body, timeout=10)
    except Exception:
        return None
    if resp.status_code in (200, 201):
        try:
            return resp.json()
        except Exception:
            return None
    return None


def rest_patch(token, table, match_field, match_value, data):
    """UPDATE rows matching match_field = match_value. Returns True on
    success (200/204)."""
    if not _supabase_url() or not _supabase_key():
        return False
    try:
        resp = requests.patch(
            _url(table), headers=_headers(token, "return=representation"),
            params={match_field: f"eq.{match_value}"}, json=data, timeout=10)
    except Exception:
        return False
    return resp.status_code in (200, 204)


def rest_delete(token, table, match_field, match_value):
    """DELETE rows matching match_field = match_value. Returns True on
    success (200/204)."""
    if not _supabase_url() or not _supabase_key():
        return False
    try:
        resp = requests.delete(
            _url(table), headers=_headers(token),
            params={match_field: f"eq.{match_value}"}, timeout=10)
    except Exception:
        return False
    return resp.status_code in (200, 204)
