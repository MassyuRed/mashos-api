"""One-off check of unresolved native deliveries. No replay or send fallback."""
import asyncio
from datetime import datetime, timezone
from uuid import UUID

import httpx

import api_emotion_submit as api
import native_fcm
from supabase_client import sb_get, sb_patch

_START = "2026-12-24T15:00:00Z"
_END = "2026-12-27T10:20:00Z"
_LABELS = {"emotion_delivery_unconfirmed": "emotion_log_once", "native_notification_not_sent": "follow_request"}


async def _check(token):
    try:
        access, _, project, _ = api._get_fcm_oauth_access_token()
        if not project or not access:
            return "oauth_error"
    except Exception:
        return "oauth_error"
    try:
        async with httpx.AsyncClient(timeout=6.0, follow_redirects=False) as client:
            result = await client.post(
                f"https://fcm.googleapis.com/v1/projects/{project}/messages:send",
                headers={"Authorization": "Bearer " + access},
                json={"validate_only": True, "message": {"token": token, "data": {"check": "1"}}},
            )
        return "accepted" if result.status_code == 200 else native_fcm.rejection(result)
    except Exception as exc:
        return native_fcm.connection_failure(exc)


async def _review():
    if not api.FCM_PUSH_ENABLED or not api._has_fcm_v1_credentials():
        return
    response = await sb_get("/rest/v1/astor_jobs", params={
        "select": "job_key,created_at,last_error,owners:payload->recipient_user_ids",
        "job_type": "eq.send_fcm_push_v1", "status": "eq.failed",
        "last_error": "in.(" + ",".join(_LABELS) + ")",
        "and": f"(created_at.gte.{_START},created_at.lt.{_END})", "limit": "10",
    }, timeout=5.0)
    rows = response.json() if response.status_code == 200 else []
    if not isinstance(rows, list) or not 1 <= len(rows) <= 9:
        return
    groups = {}
    for row in rows:
        if (type(row["owners"]) is not list or len(row["owners"]) != 1
                or not row["job_key"].startswith("fcm_push:" + _LABELS[row["last_error"]] + ":")):
            return
        uid = str(UUID(row["owners"][0]))
        groups.setdefault(uid, []).append(row)
    if len(groups) > 2:
        return
    # Read only uniquely owned, enabled native installations. No message content.
    targets = await api._resolve_push_targets(list(groups), emotion=False)
    for token, uid in targets.items():
        jobs = groups[uid]
        profile = await sb_get("/rest/v1/profiles", params={
            "select": "push_token", "id": "eq." + uid, "push_enabled": "eq.true",
            "push_token_updated_at": "lt." + min(j["created_at"] for j in jobs),
        }, timeout=5.0)
        if profile.status_code != 200 or profile.json() != [{"push_token": token}]:
            continue
        reason = await _check(token)
        # Preserve historic error, final status, attempt count and original timing.
        for j in jobs:
            await sb_patch("/rest/v1/astor_jobs", params={
                "job_key": "eq." + j["job_key"], "job_type": "eq.send_fcm_push_v1",
                "status": "eq.failed", "last_error": "eq." + j["last_error"],
            }, json={"last_error": j["last_error"] + ":validation_" + reason}, timeout=4.0)
        if reason == "unregistered":
            await native_fcm.retire(uid, token)


async def once():
    if datetime.now(timezone.utc) < datetime(2026, 12, 28, tzinfo=timezone.utc):
        try:
            await asyncio.wait_for(_review(), timeout=45)
        except Exception:
            # This check is optional and must never interrupt normal deliveries.
            pass
