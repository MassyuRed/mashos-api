from uuid import UUID

from native_fcm import FcmFailure

def _canonical_id(value):
    return type(value) is str and str(UUID(value)) == value and UUID(value).int != 0


async def _current(job, worker_id):
    """Confirm the original job is still the first running claim on unchanged input."""
    from supabase_client import sb_post_rpc

    viewer = job.payload["recipient_user_ids"][0]
    if (not _canonical_id(viewer) or not _canonical_id(job.user_id) or not job.updated_at
            or not worker_id or job.payload.get("actor_user_id") != job.user_id
            or job.payload.get("recipient_mode") != "user_ids"
            or job.payload.get("exclude_user_ids") != [job.user_id]):
        return False
    response = await sb_post_rpc("emlis_cloud_dispatch", {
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
    except FcmFailure as exc:
        error = str(exc)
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
