"""Worker-only candidate. Call once under the submitted input's durable claim.

Only 'retry' means no write was attempted. Keep the outer claim closed after
a crash or a lost acknowledgement. No raw memo, category or response travels
through this interface. A queued job is not evidence of device delivery.
"""
from hashlib import sha256
from uuid import UUID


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


async def settle_once(job, worker_id, deliver, mark_done, mark_failed):
    """Never re-dispatch after a lost settlement, partial acceptance or lost response."""
    error = "emotion_delivery_unconfirmed"
    try:
        payload = job.payload
        if (job.attempts == job.max_attempts == 1 and payload.get("event_type") == "emotion_log"
                and payload.get("data") == {"type": "emotion_log", "target": "emotion_log"}
                and type(payload.get("recipient_user_ids")) is list and len(payload["recipient_user_ids"]) == 1):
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
