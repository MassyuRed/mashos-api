"""Service-role access to moderation state shared by social routes."""

from uuid import UUID

from fastapi import HTTPException

from supabase_client import sb_post_rpc

NO_STORE = {"Cache-Control": "private, no-store"}


async def moderation_rpc(name: str, args: dict):
    try:
        response = await sb_post_rpc(name, args, timeout=8.0)
        payload = response.json()
    except Exception:
        raise HTTPException(503, "Moderation unavailable", headers=NO_STORE) from None
    if response.is_success:
        return payload
    if isinstance(payload, dict) and payload.get("code") == "P0002":
        raise HTTPException(404, "Moderation target not found", headers=NO_STORE)
    if isinstance(payload, dict) and payload.get("code") == "22023":
        raise HTTPException(422, "Invalid moderation target", headers=NO_STORE)
    raise HTTPException(503, "Moderation unavailable", headers=NO_STORE)


async def blocked_user_ids(user_id: str, target_user_id: str | None = None) -> set[str]:
    try:
        user_id = str(UUID(user_id))
        target_user_id = str(UUID(target_user_id)) if target_user_id is not None else None
    except (AttributeError, ValueError, TypeError):
        raise HTTPException(400, "Invalid account ID", headers=NO_STORE) from None
    if user_id == target_user_id:
        return set()
    result = await moderation_rpc("moderation_blocked_user_ids_v1", {
        "p_user_id": user_id, "p_target_user_id": target_user_id,
    })
    try:
        if not isinstance(result, list):
            raise ValueError
        return {str(UUID(item)) for item in result}
    except (AttributeError, ValueError, TypeError):
        raise HTTPException(503, "Moderation unavailable", headers=NO_STORE) from None


async def require_contact_available(user_id: str, target_user_id: str) -> None:
    if await blocked_user_ids(user_id, target_user_id):
        raise HTTPException(404, "User not found", headers=NO_STORE)
