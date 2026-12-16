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


async def save_with_initial(payload, receipt):
    """Preserve the row shape used by the API and reflection publication."""
    from supabase_client import sb_post_rpc

    identity = {"p_user_id": payload["user_id"], "p_input_id": str(uuid4())}
    record = {key: value for key, value in payload.items() if key != "user_id"}
    record["notify_followers"] = receipt["notify"]
    if "key" in receipt:
        proof = make_proof(payload, receipt)
        calls = (("emlis_submit_once", {**identity, **proof, "p_record": record}),
                 ("emlis_read_submission", proof))
    else:
        proof = None
        calls = (("emlis_save_with_initial", {**identity, "p_record": record}),
                 ("emlis_saved_initial", identity))
    for name, body in calls:
        try:
            response = await sb_post_rpc(name, body, timeout=5.0)
            if response.status_code >= 300:
                continue
            result = response.json()
        except (httpx.HTTPError, TimeoutError, OSError, ValueError):
            # A lost response can mean a committed write. Only read it back.
            continue
        if type(result) is not dict:
            continue
        if proof and result.get("conflict") is True:
            raise HTTPException(409, "Submission key unavailable")
        row = result.get("inserted")
        if (type(row) is not dict or row.get("user_id") != identity["p_user_id"]
                or not row.get("created_at") or type(result.get("initial_queued")) is not bool):
            continue
        if proof:
            if result.get("submission_id") != proof["p_submission_id"]:
                continue
            try:
                if str(UUID(str(row.get("id")))) != row["id"]:
                    continue
            except ValueError:
                continue
        elif row.get("id") != identity["p_input_id"]:
            continue
        return row, result["initial_queued"]
    raise HTTPException(502, "Input save could not be confirmed")
