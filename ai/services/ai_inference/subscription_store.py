# -*- coding: utf-8 -*-
"""Read effective subscription access and manage legacy profile tiers."""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, Optional

import httpx

from subscription import SubscriptionTier, TierLike, normalize_subscription_tier

# Shared Supabase HTTP client (connection pooled)
from supabase_client import (
    ensure_supabase_config as _ensure_supabase_config_shared,
    sb_auth_headers as _sb_auth_headers_shared,
    sb_get as _sb_get_shared,
    sb_patch as _sb_patch_shared,
    sb_post_rpc,
    sb_service_role_headers as _sb_headers_shared,
)

logger = logging.getLogger("subscription_store")

SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")

# Table / column knobs (keep simple for now)
PROFILES_TABLE = os.getenv("COCOLON_SUBSCRIPTION_TABLE", "profiles")
TIER_COLUMN = os.getenv("COCOLON_SUBSCRIPTION_TIER_COLUMN", "subscription_tier")


def _ensure_supabase_config() -> None:
    # Delegate to the shared config check (single source of truth)
    _ensure_supabase_config_shared()


def _sb_headers() -> Dict[str, str]:
    return _sb_headers_shared()


async def _fetch_profile_row(user_id: str) -> Optional[Dict[str, Any]]:
    """Fetch a single profile row for the given user id.

    Returns dict row or None.
    """
    _ensure_supabase_config()
    uid = str(user_id or "").strip()
    if not uid:
        return None

    params = {
        # Keep '*' to be schema-tolerant (column might not exist in some envs).
        "select": "*",
        "id": f"eq.{uid}",
        "limit": "1",
    }

    try:
        resp = await _sb_get_shared(
            f"/rest/v1/{PROFILES_TABLE}",
            params=params,
            headers=_sb_headers(),
            timeout=5.0,
        )
    except Exception as exc:
        logger.warning("Supabase profile fetch failed (network): %s", exc)
        return None

    if resp.status_code >= 300:
        logger.warning(
            "Supabase profile fetch failed: status=%s body=%s",
            resp.status_code,
            resp.text[:800],
        )
        return None

    try:
        rows = resp.json()
    except Exception:
        logger.warning("Supabase profile fetch returned non-JSON")
        return None

    if isinstance(rows, list) and rows:
        row0 = rows[0]
        return row0 if isinstance(row0, dict) else None

    if isinstance(rows, dict):
        return rows

    return None


async def get_profile_subscription_tier(user_id: str) -> SubscriptionTier:
    """Read the stored profile tier for the administrator-managed legacy fallback."""
    row = await _fetch_profile_row(user_id)
    return normalize_subscription_tier((row or {}).get(TIER_COLUMN))


async def get_subscription_tier_for_user(
    user_id: str, *, default: SubscriptionTier = SubscriptionTier.FREE, fresh: bool = True,
) -> SubscriptionTier:
    """Read effective access using the database clock and latest entitlement."""
    uid = str(user_id or "").strip()
    if not uid:
        return default

    # Keep the existing keyword for callers. Authorization reads always use
    # current database state so that updates from another process take effect.
    try:
        response = await sb_post_rpc("subscription_effective_tier", {"p_user_id": uid}, timeout=5.0)
        response.raise_for_status()
        return SubscriptionTier(response.json())
    except (httpx.HTTPError, TimeoutError, TypeError, ValueError, RuntimeError) as exc:
        logger.warning("Subscription access lookup failed: %s", type(exc).__name__)
        return SubscriptionTier.FREE


async def get_subscription_tier_from_access_token(
    access_token: str,
    *,
    default: SubscriptionTier = SubscriptionTier.FREE,
) -> SubscriptionTier:
    """Convenience: resolve user id from Supabase access token, then return tier.

    This mirrors existing code that uses Supabase Auth `/auth/v1/user`.
    """
    _ensure_supabase_config()
    tok = str(access_token or "").strip()
    if not tok:
        return default

    try:
        resp = await _sb_get_shared(
            "/auth/v1/user",
            headers=_sb_auth_headers_shared(tok),
            timeout=5.0,
        )
    except Exception as exc:
        logger.warning("Supabase auth user lookup failed (network): %s", exc)
        return default

    if resp.status_code != 200:
        logger.warning(
            "Supabase auth user lookup failed: status=%s body=%s",
            resp.status_code,
            resp.text[:800],
        )
        return default

    try:
        data = resp.json()
    except Exception:
        return default

    uid = str(data.get("id") or "").strip()
    if not uid:
        return default

    return await get_subscription_tier_for_user(uid, default=default)


# -----------------
# Tier update (IAP)
# -----------------


async def _patch_profile_row(user_id: str, patch: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """PATCH a single profile row.

    Uses Supabase PostgREST with service_role.
    Returns the updated row (dict) when possible.
    """
    _ensure_supabase_config()
    uid = str(user_id or "").strip()
    if not uid:
        return None

    params = {"id": f"eq.{uid}"}
    headers = {
        **_sb_headers(),
        "Content-Type": "application/json",
        "Prefer": "return=representation",
    }

    try:
        resp = await _sb_patch_shared(
            f"/rest/v1/{PROFILES_TABLE}",
            params=params,
            json=patch,
            headers=headers,
            timeout=6.0,
        )
    except Exception as exc:
        logger.warning("Supabase profile update failed (network): %s", exc)
        return None

    if resp.status_code >= 300:
        logger.warning(
            "Supabase profile update failed: status=%s body=%s",
            resp.status_code,
            resp.text[:1200],
        )
        return None

    try:
        data = resp.json()
    except Exception:
        # Some PostgREST configs may return empty body.
        return {}

    if isinstance(data, list) and data:
        row0 = data[0]
        return row0 if isinstance(row0, dict) else {}
    if isinstance(data, dict):
        return data
    return {}


async def set_subscription_tier_for_user(
    user_id: str,
    tier: TierLike,
    *,
    default: SubscriptionTier = SubscriptionTier.FREE,
) -> SubscriptionTier:
    """Update a user's subscription tier in `public.profiles`.

    Notes:
    - Uses service_role key, so RLS will be bypassed.
    - Returns the normalized tier that was requested.
    - Raises RuntimeError on failure (network / schema / permission).

    This function intentionally does NOT do purchase verification.
    Verification should be handled at the API layer (or upstream service).
    """
    uid = str(user_id or "").strip()
    if not uid:
        raise ValueError("user_id is required")

    t = normalize_subscription_tier(tier, default=default)

    # PATCH profiles where id == user_id
    updated = await _patch_profile_row(uid, {TIER_COLUMN: t.value})
    if updated is None:
        raise RuntimeError(
            "Failed to update subscription tier in Supabase. "
            "Ensure public.profiles has column 'subscription_tier' and SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY are set."
        )

    return t


async def downgrade_legacy_subscription_to_free(user_id: str) -> str:
    """Release a profile-only tier after the database checks store ownership."""
    response = await sb_post_rpc(
        "subscription_downgrade_legacy_to_free", {"p_user_id": user_id}, timeout=6.0
    )
    response.raise_for_status()
    status = response.json()
    if status not in ("changed", "already_free", "profile_missing", "store_managed"):
        raise RuntimeError("Unexpected response while switching to Free")
    return status
