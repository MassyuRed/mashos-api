"""Server-side handoff, for the isolated API build only."""
from hashlib import sha256
import json
from uuid import UUID, uuid4

import httpx

from fastapi import HTTPException


def reserve_initial():
    """Only the approved active natural-response flow runs on the worker."""
    from emlis_thread_config import application_mode
    if application_mode() != "active":
        return False
    from emlis_thread_factory import application_thread_service
    try:
        owner = application_thread_service()
        return bool(owner.response_profile and callable(owner.natural_reply_source))
    except (ValueError, RuntimeError):
        # A missing provider must not prevent saving the original input.
        return False


def make_proof(payload, receipt):
    key = receipt["key"]
    try:
        parsed = UUID(key)
    except (ValueError, TypeError, AttributeError):
        parsed = None
    # Legacy v4 has no issuance time. For v7 the database owns the clock,
    # including the stale-key denial after its receipt is removed.
    if not parsed or parsed.version not in (4, 7) or str(parsed) != key:
        raise HTTPException(400, "Invalid submission key")
    # Include the user's requested time and notification preference. Exclude
    # the changing server timestamp. Never log the fingerprint or its source.
    material = {**payload, "created_at": receipt["requested_at"],
                "notify_friends": receipt["notify"], "submission_id": key}
    encoded = json.dumps(material, allow_nan=False, sort_keys=True, separators=(",", ":"))
    return {"p_user_id": payload["user_id"], "p_submission_id": key,
            "p_fingerprint": sha256(encoded.encode("utf-8")).hexdigest()}


from emlis_cloud_transport import save_with_initial
