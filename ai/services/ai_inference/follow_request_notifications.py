"""Notifications for a pending one-way follow request."""

from fcm_push_queue import enqueue_user_push_notification_jobs

FOLLOW_REQUEST_NOTIFICATION = "follow_request"
FOLLOW_REQUEST_NOTIFICATION_BODY = "フォロー申請が届きました。フォローリストの「承認待ち」から確認できます。"


def follow_request_notification_data(recipient_id: str, request_id: str) -> dict[str, str]:
    return {"type": FOLLOW_REQUEST_NOTIFICATION, "user_id": recipient_id, "request_id": request_id}


async def enqueue_follow_request_notification(requester_id: str, recipient_id: str, request_id: str) -> int:
    return await enqueue_user_push_notification_jobs(
        recipient_user_ids=[recipient_id],
        title="Emlis",
        body=FOLLOW_REQUEST_NOTIFICATION_BODY,
        data=follow_request_notification_data(recipient_id, request_id),
        actor_user_id=requester_id,
        event_type=FOLLOW_REQUEST_NOTIFICATION,
        job_key_prefix=f"follow_request:{request_id}",
        priority=6,
        chunk_size=1,
        only_if_absent=True,
    )
