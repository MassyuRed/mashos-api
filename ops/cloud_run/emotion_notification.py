"""Offline worker candidate. Only queue_notification may reserve new work.

The DB owns the lease, the final permission check and the atomic write.
notify is the pre-atomic comparison path for regression tests. No queued
result implies actual delivery to a device.
"""
from hashlib import sha256
from uuid import UUID


def _canonical_id(value):
    return type(value) is str and str(UUID(value)) == value and UUID(value).int != 0


async def _read_page(api, table, params, *, offset=0, limit=None):
    # A truncated list of mutes must never be mistaken for permission.
    response = await api._sb_get_shared(
        "/rest/v1/" + table, params=params, prefer="count=exact", timeout=5.0)
    if response.status_code not in (200, 206):
        raise ValueError
    rows = response.json()
    span = response.headers["content-range"]
    total = int(span.split("/")[1])
    size = total if limit is None else min(limit, total - offset)
    expected = f"{offset}-{offset + size - 1}/{total}" if size else "*/0"
    if (type(rows) is not list or len(rows) != size or span != expected
            or (response.status_code == 206 and total == size)):
        raise ValueError
    return rows, total


async def _notification_viewers(api, owner):
    # The per-input opt-in is already required to create the notify claim.
    # Page all followers, then ask the existing sender-side visibility RPC
    # (includes author permission and blocks) before reading receiver mutes.
    viewers = set()
    offset, expected = 0, None
    while True:
        rows, count = await _read_page(api, "myprofile_links", {
            "select": "viewer_user_id", "owner_user_id": "eq." + owner,
            "order": "viewer_user_id.asc", "limit": "200", "offset": str(offset),
        }, offset=offset, limit=200)
        if expected is not None and count != expected:
            raise ValueError
        expected = count
        for row in rows:
            uid = row["viewer_user_id"]
            if not _canonical_id(uid):
                raise ValueError
            if uid != owner:
                viewers.add(uid)
        offset += len(rows)
        if offset == count:
            break

    recipients = []
    approved = await api.permitted_emotion_recipients(owner, sorted(viewers))
    for start in range(0, len(approved), 32):
        group = approved[start:start + 32]
        # A mute of a different author (even if also a viewer) is unrelated.
        pairs = [f"and(viewer_user_id.eq.{uid},owner_user_id.eq.{uid})" for uid in group]
        rows, _ = await _read_page(api, api.EMOTION_NOTIFICATION_SETTINGS_READ_TABLE, {
            "select": "viewer_user_id,owner_user_id,is_enabled",
            "viewer_user_id": "in.(" + api._postgrest_in_quoted_values(group) + ")",
            "is_enabled": "eq.false",
            "or": "(" + ",".join(["owner_user_id.eq." + owner, *pairs]) + ")",
        })
        muted = set()
        for row in rows:
            uid = row["viewer_user_id"]
            if (uid not in group or row["owner_user_id"] not in (uid, owner)
                    or row["is_enabled"] is not False):
                raise ValueError
            muted.add(uid)
        recipients.extend(uid for uid in group if uid not in muted)
    return recipients


async def queue_notification(rpc, task, payload):
    """Read all permissions before one write. Never retry a write here."""
    import api_emotion_submit as api

    try:
        owner = payload["user_id"]
        details = payload["emotion_details"]
        if (task["p_kind"] != "notify" or not payload["created_at"] or type(details) is not list
                or not all(_canonical_id(uid) for uid in (owner, task["p_input_id"], task["p_token"]))):
            return "retry"
        eligible = False
        for item in details:
            if item["type"] == api.SELF_INSIGHT_EMOTION_TYPE:
                continue
            if (item["type"] not in ("喜び", "悲しみ", "怒り", "不安", "平穏")
                    or item["strength"] not in api.STRENGTH_LABEL_JA):
                return "retry"
            eligible = True
        viewers = await _notification_viewers(api, owner) if eligible else []
        push = api.FCM_PUSH_ENABLED
        if viewers:
            import astor_emotion_log_feed_enqueue as feed

            # Use the deployed feed helper's switch and its canonical/legacy
            # alias. It defaults the worker queue off even in high-load mode.
            if (feed.ASTOR_WORKER_QUEUE_ENABLED is not True
                    or feed.ASTOR_EMOTION_LOG_FEED_ENQUEUE_ENABLED is not True
                    or feed.ASTOR_FRIEND_FEED_ENQUEUE_ENABLED is not True
                    or type(push) is not bool
                    or (push and api.FCM_PUSH_QUEUE_ENABLED is not True)):
                return "retry"  # No feed-only downgrade or direct FCM fallback.
        args = {"p_input_id": task["p_input_id"], "p_token": task["p_token"],
                "p_recipients": [{"viewer_user_id": uid, "push_enabled": push} for uid in viewers]}
    except Exception:
        return "retry"

    try:
        if await rpc("emlis_queue_notification", args) is not True:
            return "uncertain"
    except Exception:
        return "uncertain"
    if not viewers:
        return "skipped"
    try:
        await api._invalidate_emotion_log_receiver_caches(viewers)
    except Exception:
        pass  # The queue is committed. Cache eviction must not trigger another reservation.
    return "queued"


async def notify(*, owner_user_id, input_id, emotion_details, created_at):
    import api_emotion_submit as api
    import fcm_push_queue as push

    try:
        if (not isinstance(emotion_details, list) or not created_at or
                any(str(UUID(value)) != value or not UUID(value).int for value in (owner_user_id, input_id))):
            return "inspect"
        items = []
        for item in emotion_details:
            if type(item) is not dict:
                return "inspect"
            label, strength = item.get("type"), item.get("strength")
            if label == api.SELF_INSIGHT_EMOTION_TYPE:
                continue
            if label not in ("喜び", "悲しみ", "怒り", "不安", "平穏") or strength not in api.STRENGTH_LABEL_JA:
                return "inspect"
            items.append({"type": label, "strength": strength})
        if not items:
            return "skipped"
        viewers = await api._fetch_follow_viewer_ids(owner_user_id, strict=True)
        recipients = await api._filter_current_emotion_recipients(
            viewer_user_ids=sorted(viewers), owner_user_id=owner_user_id)
        if not recipients:
            return "skipped"
        owner = await api._fetch_profile_display_name(owner_user_id, strict=True)
    except Exception:
        return "retry"

    try:
        if not await api._insert_emotion_log_feed_rows(
                viewer_user_ids=recipients, owner_user_id=owner_user_id,
                owner_name=owner, items=items, created_at=created_at):
            return "inspect"
        await api._invalidate_emotion_log_receiver_caches(recipients)
        results = await api.enqueue_emotion_log_feed_refresh_many(
            viewer_user_ids=recipients, trigger="emotion_submit", requested_at=created_at,
            owner_user_id=owner_user_id, debounce=True, debounce_seconds=10)
        confirmed = all(results.get(uid) is True for uid in recipients)
        if api.FCM_PUSH_ENABLED:
            if not api.FCM_PUSH_QUEUE_ENABLED:
                return "inspect"  # No direct fallback, even on a lost queue acknowledgement.
            label = "ユーザー" if owner == "Friend" else owner
            body = f"{label}さんが{api._format_emotion_push_body(items)}を入力しました"[:512]
            for uid in recipients:
                # Names, ordering and batching may change. The identity must not.
                digest = sha256(f"{owner_user_id}:{input_id}:{uid}".encode()).hexdigest()
                inserted = await push._insert_push_job_once(
                    job_key=f"fcm_push:emotion_log_once:{digest}", user_id=owner_user_id,
                    priority=5, max_attempts=1,
                    payload={"schema_version": "fcm.push.job.v1", "recipient_mode": "user_ids",
                             "recipient_user_ids": [uid], "exclude_user_ids": [owner_user_id],
                             "title": "Emlis", "body": body,
                             "data": {"type": "emotion_log", "target": "emotion_log"},
                             "event_type": "emotion_log", "actor_user_id": owner_user_id,
                             "queued_at": push._now_iso_z(), "chunk_index": 0, "chunk_count": 1})
                confirmed = confirmed and inserted
        return "queued" if confirmed else "inspect"
    except Exception:
        return "inspect"


async def _current(job, worker_id):
    """Confirm the original job is still the first running claim on unchanged input."""
    from supabase_client import sb_post_rpc

    viewer = job.payload["recipient_user_ids"][0]
    if (not _canonical_id(viewer) or not _canonical_id(job.user_id) or not job.updated_at
            or not worker_id or job.payload.get("actor_user_id") != job.user_id
            or job.payload.get("recipient_mode") != "user_ids"
            or job.payload.get("exclude_user_ids") != [job.user_id]):
        return False
    response = await sb_post_rpc("emlis_notification_current", {
        "p_job_key": job.job_key, "p_worker_id": worker_id, "p_updated_at": job.updated_at,
        "p_owner": job.user_id, "p_viewer": viewer,
    }, timeout=5.0)
    return response.status_code == 200 and response.json() is True


async def settle_once(job, worker_id, deliver, mark_done, mark_failed):
    """Never re-dispatch after a lost settlement, partial acceptance or lost response."""
    error = "emotion_delivery_unconfirmed"
    try:
        payload = job.payload
        if (job.attempts == job.max_attempts == 1 and payload.get("event_type") == "emotion_log"
                and payload.get("data") == {"type": "emotion_log", "target": "emotion_log"}
                and type(payload.get("recipient_user_ids")) is list and len(payload["recipient_user_ids"]) == 1):
            if not await _current(job, worker_id):
                raise ValueError("notification_no_longer_confirmed")
            result = await deliver(user_id=job.user_id, payload=payload)
            status = result["status"]
            if status in ("skipped_no_recipient", "skipped_no_token"):
                error = None
            elif status == "sent":
                fcm = result["fcm_result"]
                if fcm["success"] == result["token_count"] > 0 and fcm["failure"] == 0:
                    error = None
                elif fcm["success"] > 0:
                    error = "emotion_delivery_partial"
    except Exception:
        pass
    try:
        if error:
            await mark_failed(job_key=job.job_key, worker_id=worker_id, error=error, claim=job)
        else:
            await mark_done(job_key=job.job_key, worker_id=worker_id,
                            expected_updated_at=job.updated_at, claim=job)
    except Exception:
        # Never enter the ordinary FCM requeue path. Stale claims can only close.
        from logging import getLogger
        getLogger("emotion_notification").warning("Emotion notification settlement unavailable")
