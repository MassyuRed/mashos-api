# -*- coding: utf-8 -*-
"""Current Follow graph API entrypoint.

This module now owns the current-vocabulary Follow graph route definitions.
Legacy aggregate entrypoints may still delegate here during the
rename-safe / split-safe phase.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from api_follow import _invalidate_friend_api_caches
from moderation_store import blocked_user_ids, require_contact_available
from api_self_structure import (
    FOLLOW_REQUESTS_TABLE,
    MYPROFILE_FOLLOW_LIST_RPC,
    MyProfileFollowListItem,
    MyProfileFollowListResponse,
    MyProfileFollowRequestCancelBody,
    MyProfileFollowRequestIdBody,
    MyProfileFollowStatsResponse,
    MyProfileIncomingFollowRequestItem,
    MyProfileIncomingFollowRequestsResponse,
    MyProfileLinkActionResponse,
    MyProfileLinkBody,
    MyProfileOutgoingFollowRequestItem,
    MyProfileOutgoingFollowRequestsResponse,
    MyProfileRemoveFollowerBody,
    _delete_follow_request_by_id,
    _delete_follow_request_pair,
    _delete_myprofile_link,
    _extract_bearer_token,
    _fetch_profiles_basic_map,
    _find_existing_follow_request_id,
    _get_follow_request_by_id,
    _has_follow_request,
    _insert_follow_request,
    _insert_myprofile_link,
    _is_already_registered,
    _is_blocked_relationship_error,
    _lookup_profile_by_myprofile_code,
    _requires_follow_approval,
    _resolve_user_id_from_token,
    _sb_count,
    _sb_get,
    _sb_post_rpc,
    logger,
)

from follow_content_visibility import (
    CONTENT_VISIBILITY_FIELDS,
    _visibility_rpc,
    NO_STORE,
    canonical_user_id,
    follower_sharing_enabled,
    hidden_share_code_owner_ids,
    list_author_follower_visibility,
    patch_author_follower_visibility,
)
from follow_request_notifications import enqueue_follow_request_notification


FollowGraphListItem = MyProfileFollowListItem
FollowGraphListResponse = MyProfileFollowListResponse
FollowGraphRequestCancelBody = MyProfileFollowRequestCancelBody
FollowGraphStatsResponse = MyProfileFollowStatsResponse
FollowGraphIncomingRequestItem = MyProfileIncomingFollowRequestItem
FollowGraphIncomingRequestsResponse = MyProfileIncomingFollowRequestsResponse
FollowGraphLinkActionResponse = MyProfileLinkActionResponse
FollowGraphLinkBody = MyProfileLinkBody
FollowGraphOutgoingRequestItem = MyProfileOutgoingFollowRequestItem
FollowGraphOutgoingRequestsResponse = MyProfileOutgoingFollowRequestsResponse
FollowGraphRemoveFollowerBody = MyProfileRemoveFollowerBody

class FollowerContentVisibilityItem(BaseModel):
    follower_user_id: str
    can_view_pieces: bool
    can_receive_emotion_notifications: bool


class FollowerContentVisibilityList(BaseModel):
    items: list[FollowerContentVisibilityItem]


class FollowingContentReceptionItem(BaseModel):
    owner_user_id: str
    receive_piece_posts: bool
    receive_emotion_notifications: bool


_RECEPTION_FIELDS = {"receive_piece_posts", "receive_emotion_notifications"}


async def _require_follow_content_user(request: Request) -> str:
    headers = request.headers.getlist("Authorization")
    access_token = _extract_bearer_token(headers[0]) if len(headers) == 1 else None
    if not access_token:
        raise HTTPException(status_code=401, detail="Missing bearer token", headers=NO_STORE)
    try:
        author_id = canonical_user_id(await _resolve_user_id_from_token(access_token))
    except ValueError:
        raise HTTPException(status_code=401, detail="Invalid bearer token", headers=NO_STORE) from None
    return author_id


async def _require_sharing_author(request: Request) -> str:
    author_id = await _require_follow_content_user(request)
    if not follower_sharing_enabled():
        raise HTTPException(status_code=503, detail="Follower sharing unavailable", headers=NO_STORE)
    return author_id


def _validate_reception_target(request: Request, viewer_id: str, owner_user_id: str) -> str:
    try:
        target_id = canonical_user_id(owner_user_id)
        if target_id == viewer_id or request.query_params:
            raise ValueError
        return target_id
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid reception options", headers=NO_STORE) from None


def _reception_response(row: object, target_id: str, changes: dict) -> JSONResponse:
    if (type(row) is not dict or row.keys() != _RECEPTION_FIELDS | {"owner_user_id"}
            or row["owner_user_id"] != target_id
            or any(type(row[field]) is not bool for field in _RECEPTION_FIELDS)
            or any(row[field] is not value for field, value in changes.items())):
        raise HTTPException(status_code=503, detail="Reception settings unavailable", headers=NO_STORE)
    return JSONResponse(row, headers=NO_STORE)


async def _insert_direct_follow(viewer_user_id: str, owner_user_id: str) -> None:
    # Only the direct route calls this transaction. An approval inserts a bare link.
    response = await _sb_post_rpc("emlis_direct_follow", payload={
        "p_viewer": viewer_user_id, "p_owner": owner_user_id,
    })
    if response.status_code == 403 and _is_blocked_relationship_error(response):
        raise HTTPException(status_code=404, detail="User not found")
    if response.status_code != 200:
        raise HTTPException(status_code=502, detail="Failed to create follow")
    if response.json() is not True:
        raise HTTPException(status_code=409, detail="申請の設定が変わりました。もう一度お試しください。")


def register_follow_graph_routes(app: FastAPI) -> None:
    """Register current Follow graph routes on the given FastAPI app."""

    @app.get("/follow/followers/content-visibility", response_model=FollowerContentVisibilityList)
    async def get_my_follower_content_visibility(request: Request) -> JSONResponse:
        author_id = await _require_sharing_author(request)
        rows = await list_author_follower_visibility(author_id)
        return JSONResponse({"items": rows}, headers=NO_STORE)

    @app.patch("/follow/followers/{follower_user_id}/content-visibility", response_model=FollowerContentVisibilityItem)
    async def patch_my_follower_content_visibility(follower_user_id: str, request: Request) -> JSONResponse:
        author_id = await _require_sharing_author(request)
        try:
            follower_id = canonical_user_id(follower_user_id)
            changes = await request.json()
            if (follower_id == author_id or request.query_params
                    or type(changes) is not dict or not changes or not changes.keys() <= CONTENT_VISIBILITY_FIELDS
                    or any(type(value) is not bool for value in changes.values())):
                raise ValueError
        except (ValueError, UnicodeError):
            raise HTTPException(status_code=400, detail="Invalid sharing options", headers=NO_STORE) from None
        row = await patch_author_follower_visibility(author_id, follower_id, changes)
        if "can_receive_emotion_notifications" in changes:
            from api_emotion_submit import _invalidate_emotion_log_receiver_caches

            await _invalidate_emotion_log_receiver_caches([follower_id])
        return JSONResponse(row, headers=NO_STORE)

    @app.get("/follow/following/{owner_user_id}/content-reception", response_model=FollowingContentReceptionItem)
    async def get_following_content_reception(owner_user_id: str, request: Request) -> JSONResponse:
        viewer_id = await _require_follow_content_user(request)
        target_id = _validate_reception_target(request, viewer_id, owner_user_id)
        row = await _visibility_rpc("follow_reception_get_v1", {
            "p_viewer_user_id": viewer_id,
            "p_owner_user_id": target_id,
        })
        return _reception_response(row, target_id, {})

    @app.patch("/follow/following/{owner_user_id}/content-reception", response_model=FollowingContentReceptionItem)
    async def patch_following_content_reception(owner_user_id: str, request: Request) -> JSONResponse:
        viewer_id = await _require_follow_content_user(request)
        target_id = _validate_reception_target(request, viewer_id, owner_user_id)
        try:
            changes = await request.json()
            if (type(changes) is not dict or not changes or not changes.keys() <= _RECEPTION_FIELDS
                    or any(type(value) is not bool for value in changes.values())):
                raise ValueError
        except (ValueError, UnicodeError):
            raise HTTPException(status_code=400, detail="Invalid reception options", headers=NO_STORE) from None
        row = await _visibility_rpc("follow_reception_patch_v1", {
            "p_viewer_user_id": viewer_id,
            "p_owner_user_id": target_id,
            "p_receive_piece_posts": changes.get("receive_piece_posts"),
            "p_receive_emotion_notifications": changes.get("receive_emotion_notifications"),
        })
        response = _reception_response(row, target_id, changes)
        if "receive_emotion_notifications" in changes:
            from api_emotion_submit import _invalidate_emotion_log_receiver_caches

            await _invalidate_emotion_log_receiver_caches([viewer_id])
        return response

    @app.post("/follow/create", response_model=MyProfileLinkActionResponse)
    async def follow_myprofile(
        body: MyProfileLinkBody,
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
    ) -> MyProfileLinkActionResponse:
        access_token = _extract_bearer_token(authorization)
        if not access_token:
            raise HTTPException(status_code=401, detail="Authorization header with Bearer token is required")

        viewer_user_id = await _resolve_user_id_from_token(access_token)

        owner_user_id = str(body.owner_user_id or "").strip()
        if not owner_user_id:
            code = str(body.connect_code or body.myprofile_code or "").strip()
            if not code:
                raise HTTPException(status_code=400, detail="owner_user_id or connect_code is required")
            target_profile = await _lookup_profile_by_myprofile_code(code)
            if not target_profile:
                raise HTTPException(status_code=404, detail="User not found for the given connect_code")
            owner_user_id = str(target_profile.get("id") or "").strip()

        if not owner_user_id:
            raise HTTPException(status_code=404, detail="Owner user not found")

        if owner_user_id == viewer_user_id:
            raise HTTPException(status_code=400, detail="You cannot follow yourself")
        await require_contact_available(viewer_user_id, owner_user_id)

        # If already following, treat as ok (idempotent).
        try:
            if await _is_already_registered(viewer_user_id, owner_user_id):
                return MyProfileLinkActionResponse(
                    status="ok",
                    viewer_user_id=viewer_user_id,
                    owner_user_id=owner_user_id,
                    is_following=True,
                    is_follow_requested=False,
                    result="followed",
                )
        except Exception:
            # Best-effort; fall through.
            pass

        if await _requires_follow_approval(owner_user_id):
            existing_id = await _find_existing_follow_request_id(viewer_user_id, owner_user_id)
            if existing_id:
                return MyProfileLinkActionResponse(
                    status="ok",
                    viewer_user_id=viewer_user_id,
                    owner_user_id=owner_user_id,
                    is_following=False,
                    is_follow_requested=True,
                    result="requested",
                )

            request_id = await _insert_follow_request(viewer_user_id, owner_user_id)
            if request_id:
                await _invalidate_friend_api_caches(viewer_user_id, owner_user_id)
                try:
                    await enqueue_follow_request_notification(viewer_user_id, owner_user_id, request_id)
                except Exception as exc:
                    logger.warning("Follow request push queue failed: %s", exc)

            return MyProfileLinkActionResponse(
                status="ok",
                viewer_user_id=viewer_user_id,
                owner_user_id=owner_user_id,
                is_following=False,
                is_follow_requested=True,
                result="requested",
            )

        await _insert_direct_follow(viewer_user_id, owner_user_id)

        # If there was a pending request from the same viewer->owner, clean it up (best-effort).
        try:
            await _delete_follow_request_pair(viewer_user_id, owner_user_id)
        except Exception:
            pass
        await _invalidate_friend_api_caches(viewer_user_id, owner_user_id)

        return MyProfileLinkActionResponse(
            status="ok",
            viewer_user_id=viewer_user_id,
            owner_user_id=owner_user_id,
            is_following=True,
            is_follow_requested=False,
            result="followed",
        )

    @app.post("/follow/delete", response_model=MyProfileLinkActionResponse)
    async def unfollow_myprofile(
        body: MyProfileLinkBody,
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
    ) -> MyProfileLinkActionResponse:
        access_token = _extract_bearer_token(authorization)
        if not access_token:
            raise HTTPException(status_code=401, detail="Authorization header with Bearer token is required")

        viewer_user_id = await _resolve_user_id_from_token(access_token)

        owner_user_id = str(body.owner_user_id or "").strip()
        if not owner_user_id:
            code = str(body.connect_code or body.myprofile_code or "").strip()
            if not code:
                raise HTTPException(status_code=400, detail="owner_user_id or connect_code is required")
            target_profile = await _lookup_profile_by_myprofile_code(code)
            if not target_profile:
                raise HTTPException(status_code=404, detail="User not found for the given connect_code")
            owner_user_id = str(target_profile.get("id") or "").strip()

        if not owner_user_id:
            raise HTTPException(status_code=404, detail="Owner user not found")

        # Deleting a non-existing link is treated as ok (idempotent)
        await _delete_myprofile_link(viewer_user_id, owner_user_id)
        await _invalidate_friend_api_caches(viewer_user_id, owner_user_id)
        return MyProfileLinkActionResponse(
            status="ok",
            viewer_user_id=viewer_user_id,
            owner_user_id=owner_user_id,
            is_following=False,
        )
    

    @app.post("/follow/remove-follower", response_model=MyProfileLinkActionResponse)
    async def remove_myprofile_follower(
        body: MyProfileRemoveFollowerBody,
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
    ) -> MyProfileLinkActionResponse:
        access_token = _extract_bearer_token(authorization)
        if not access_token:
            raise HTTPException(status_code=401, detail="Authorization header with Bearer token is required")

        owner_user_id = await _resolve_user_id_from_token(access_token)

        viewer_user_id = str(body.viewer_user_id or "").strip()
        if not viewer_user_id:
            raise HTTPException(status_code=400, detail="viewer_user_id is required")

        if viewer_user_id == owner_user_id:
            raise HTTPException(status_code=400, detail="You cannot remove yourself")

        # Delete follower link: viewer -> owner(me)
        await _delete_myprofile_link(viewer_user_id, owner_user_id)
        await _invalidate_friend_api_caches(viewer_user_id, owner_user_id)
        return MyProfileLinkActionResponse(
            status="ok",
            viewer_user_id=viewer_user_id,
            owner_user_id=owner_user_id,
            is_following=False,
        )


    @app.get("/follow/stats", response_model=MyProfileFollowStatsResponse)
    async def get_myprofile_follow_stats(
        target_user_id: str = Query(..., description="Target user's UUID (profiles.id)"),
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
    ) -> MyProfileFollowStatsResponse:
        """Return follow stats for a target user.

        - following_count: number of users the target is following
        - follower_count: number of users following the target
        - is_following: whether the caller follows the target (false if not authenticated)
        """
        uid = str(target_user_id or "").strip()
        if not uid:
            raise HTTPException(status_code=400, detail="target_user_id is required")

        # Resolve viewer (optional). If no token, is_following is always False.
        viewer_user_id: Optional[str] = None
        access_token = _extract_bearer_token(authorization)
        if access_token:
            try:
                viewer_user_id = await _resolve_user_id_from_token(access_token)
            except Exception:
                viewer_user_id = None

        if viewer_user_id:
            await require_contact_available(viewer_user_id, uid)

        # Count following / followers via service_role (avoid client-side RLS)
        following_count = await _sb_count(
            "/rest/v1/myprofile_links",
            params={
                "select": "owner_user_id",
                "viewer_user_id": f"eq.{uid}",
                "limit": "1",
            },
        )

        follower_count = await _sb_count(
            "/rest/v1/myprofile_links",
            params={
                "select": "viewer_user_id",
                "owner_user_id": f"eq.{uid}",
                "limit": "1",
            },
        )

        is_following = False
        if viewer_user_id and str(viewer_user_id) != uid:
            try:
                is_following = await _is_already_registered(str(viewer_user_id), uid)
            except Exception:
                is_following = False

        is_follow_requested = False
        if viewer_user_id and str(viewer_user_id) != uid and (not is_following):
            try:
                is_follow_requested = bool(await _has_follow_request(str(viewer_user_id), uid))
            except Exception:
                is_follow_requested = False

        return MyProfileFollowStatsResponse(
            status="ok",
            target_user_id=uid,
            following_count=int(following_count or 0),
            follower_count=int(follower_count or 0),
            is_following=bool(is_following),
            is_follow_requested=bool(is_follow_requested),
        )



    @app.post("/follow/request/cancel")
    async def cancel_follow_request(
        body: MyProfileFollowRequestCancelBody,
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
    ) -> Dict[str, Any]:
        access_token = _extract_bearer_token(authorization)
        if not access_token:
            raise HTTPException(status_code=401, detail="Authorization header with Bearer token is required")

        requester_user_id = await _resolve_user_id_from_token(access_token)
        tgt = str(body.target_user_id or "").strip()
        if not tgt:
            return JSONResponse(status_code=400, content={"detail": "target_user_id is required", "code": "invalid_target_user_id"})
        if tgt == str(requester_user_id):
            return JSONResponse(status_code=400, content={"detail": "You cannot cancel for yourself", "code": "invalid_target_user_id"})

        existing_id = await _find_existing_follow_request_id(str(requester_user_id), tgt)
        if not existing_id:
            return JSONResponse(status_code=404, content={"detail": "申請が見つかりません", "code": "request_not_found"})

        await _delete_follow_request_pair(str(requester_user_id), tgt)
        await _invalidate_friend_api_caches(requester_user_id, tgt)
        return {"status": "ok", "result": "canceled", "target_user_id": tgt}


    @app.get("/follow/requests/incoming", response_model=MyProfileIncomingFollowRequestsResponse)
    async def incoming_follow_requests(
        limit: int = Query(default=100, ge=1, le=300, description="Max number of requests"),
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
    ) -> MyProfileIncomingFollowRequestsResponse:
        access_token = _extract_bearer_token(authorization)
        if not access_token:
            raise HTTPException(status_code=401, detail="Authorization header with Bearer token is required")

        me = await _resolve_user_id_from_token(access_token)

        resp = await _sb_get(
            f"/rest/v1/{FOLLOW_REQUESTS_TABLE}",
            params={
                "select": "id,requester_user_id,created_at",
                "target_user_id": f"eq.{me}",
                "order": "created_at.desc",
                "limit": str(int(limit)),
            },
        )
        if resp.status_code >= 300:
            logger.error("Supabase follow_requests incoming failed: %s %s", resp.status_code, resp.text[:1500])
            raise HTTPException(status_code=502, detail="Failed to load follow requests")

        rows = resp.json()
        if not isinstance(rows, list):
            rows = []

        requester_ids = [str((r or {}).get("requester_user_id") or "").strip() for r in rows if isinstance(r, dict)]
        profiles_map = await _fetch_profiles_basic_map(requester_ids)

        items: list[MyProfileIncomingFollowRequestItem] = []
        for r in rows:
            if not isinstance(r, dict):
                continue
            req_id = str(r.get("id") or "").strip()
            requester_id = str(r.get("requester_user_id") or "").strip()
            if not req_id or not requester_id:
                continue
            p = profiles_map.get(requester_id) or {}
            items.append(
                MyProfileIncomingFollowRequestItem(
                    request_id=req_id,
                    requester_user_id=requester_id,
                    requester_display_name=(p.get("display_name") if isinstance(p.get("display_name"), str) else None),
                    requester_connect_code=(p.get("myprofile_code") if isinstance(p.get("myprofile_code"), str) else None),
                    requester_myprofile_code=(p.get("myprofile_code") if isinstance(p.get("myprofile_code"), str) else None),
                    created_at=(str(r.get("created_at")) if r.get("created_at") is not None else None),
                )
            )

        return MyProfileIncomingFollowRequestsResponse(status="ok", total_items=len(items), requests=items)


    @app.get("/follow/requests/outgoing", response_model=MyProfileOutgoingFollowRequestsResponse)
    async def outgoing_follow_requests(
        limit: int = Query(default=100, ge=1, le=300, description="Max number of requests"),
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
    ) -> MyProfileOutgoingFollowRequestsResponse:
        access_token = _extract_bearer_token(authorization)
        if not access_token:
            raise HTTPException(status_code=401, detail="Authorization header with Bearer token is required")

        me = await _resolve_user_id_from_token(access_token)

        resp = await _sb_get(
            f"/rest/v1/{FOLLOW_REQUESTS_TABLE}",
            params={
                "select": "id,target_user_id,created_at",
                "requester_user_id": f"eq.{me}",
                "order": "created_at.desc",
                "limit": str(int(limit)),
            },
        )
        if resp.status_code >= 300:
            logger.error("Supabase follow_requests outgoing failed: %s %s", resp.status_code, resp.text[:1500])
            raise HTTPException(status_code=502, detail="Failed to load follow requests")

        rows = resp.json()
        if not isinstance(rows, list):
            rows = []

        target_ids = [str((r or {}).get("target_user_id") or "").strip() for r in rows if isinstance(r, dict)]
        profiles_map = await _fetch_profiles_basic_map(target_ids)

        items: list[MyProfileOutgoingFollowRequestItem] = []
        for r in rows:
            if not isinstance(r, dict):
                continue
            req_id = str(r.get("id") or "").strip()
            target_id = str(r.get("target_user_id") or "").strip()
            if not req_id or not target_id:
                continue
            p = profiles_map.get(target_id) or {}
            items.append(
                MyProfileOutgoingFollowRequestItem(
                    request_id=req_id,
                    target_user_id=target_id,
                    target_display_name=(p.get("display_name") if isinstance(p.get("display_name"), str) else None),
                    target_connect_code=(p.get("myprofile_code") if isinstance(p.get("myprofile_code"), str) else None),
                    target_myprofile_code=(p.get("myprofile_code") if isinstance(p.get("myprofile_code"), str) else None),
                    created_at=(str(r.get("created_at")) if r.get("created_at") is not None else None),
                )
            )

        return MyProfileOutgoingFollowRequestsResponse(status="ok", total_items=len(items), requests=items)


    @app.post("/follow/requests/approve")
    async def approve_follow_request(
        body: MyProfileFollowRequestIdBody,
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
    ) -> Dict[str, Any]:
        access_token = _extract_bearer_token(authorization)
        if not access_token:
            raise HTTPException(status_code=401, detail="Authorization header with Bearer token is required")

        me = await _resolve_user_id_from_token(access_token)
        request_id = str(body.request_id or "").strip()
        if not request_id:
            return JSONResponse(status_code=400, content={"detail": "request_id is required", "code": "invalid_request_id"})

        req = await _get_follow_request_by_id(request_id)
        if not req:
            return JSONResponse(status_code=404, content={"detail": "申請が見つかりません", "code": "request_not_found"})

        target_user_id = str(req.get("target_user_id") or "").strip()
        requester_user_id = str(req.get("requester_user_id") or "").strip()
        if not target_user_id or not requester_user_id:
            return JSONResponse(status_code=404, content={"detail": "申請が見つかりません", "code": "request_not_found"})

        if str(target_user_id) != str(me):
            raise HTTPException(status_code=403, detail="You are not allowed to approve this request")

        # Create link (requester follows me)
        await _insert_myprofile_link(requester_user_id, str(me))

        # Remove request (best-effort)
        try:
            await _delete_follow_request_by_id(request_id)
        except Exception:
            pass
        await _invalidate_friend_api_caches(requester_user_id, me)

        return {
            "status": "ok",
            "result": "approved",
            "request_id": request_id,
            "requester_user_id": requester_user_id,
            "target_user_id": str(me),
        }


    @app.post("/follow/requests/reject")
    async def reject_follow_request(
        body: MyProfileFollowRequestIdBody,
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
    ) -> Dict[str, Any]:
        access_token = _extract_bearer_token(authorization)
        if not access_token:
            raise HTTPException(status_code=401, detail="Authorization header with Bearer token is required")

        me = await _resolve_user_id_from_token(access_token)
        request_id = str(body.request_id or "").strip()
        if not request_id:
            return JSONResponse(status_code=400, content={"detail": "request_id is required", "code": "invalid_request_id"})

        req = await _get_follow_request_by_id(request_id)
        if not req:
            return JSONResponse(status_code=404, content={"detail": "申請が見つかりません", "code": "request_not_found"})

        target_user_id = str(req.get("target_user_id") or "").strip()
        if str(target_user_id) != str(me):
            raise HTTPException(status_code=403, detail="You are not allowed to reject this request")

        await _delete_follow_request_by_id(request_id)
        await _invalidate_friend_api_caches(req.get("requester_user_id"), me)

        return {
            "status": "ok",
            "result": "rejected",
            "request_id": request_id,
        }


    @app.get("/follow/list", response_model=MyProfileFollowListResponse)
    async def get_myprofile_follow_list(
        target_user_id: str = Query(..., description="Target user's UUID (profiles.id)"),
        tab: str = Query(default="following", description="following | followers"),
        limit: int = Query(default=1000, ge=1, le=1000, description="Max number of rows"),
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
    ) -> MyProfileFollowListResponse:
        """Return follow list (profiles) for a target user.

        - tab=following: users the target is following
        - tab=followers: users who follow the target
        """
        uid = str(target_user_id or "").strip()
        if not uid:
            raise HTTPException(status_code=400, detail="target_user_id is required")

        t = str(tab or "").strip().lower()
        if t not in ("following", "followers"):
            t = "following"

        token = _extract_bearer_token(authorization)
        blocked_ids: set[str] = set()
        if token:
            viewer_user_id = await _resolve_user_id_from_token(token)
            blocked_ids = await blocked_user_ids(viewer_user_id)
            if uid in blocked_ids:
                raise HTTPException(status_code=404, detail="User not found", headers=NO_STORE)

        # Phase2: Fetch follow list via Supabase RPC (single roundtrip)
        fn = (MYPROFILE_FOLLOW_LIST_RPC or "myprofile_follow_list_v1").strip() or "myprofile_follow_list_v1"
        payload = {
            "p_target_user_id": uid,
            "p_tab": t,
            "p_limit": int(limit),
        }
        resp = await _sb_post_rpc(fn, payload=payload)
        if resp.status_code >= 300:
            logger.error(
                "Supabase rpc %s failed: %s %s",
                fn,
                resp.status_code,
                (resp.text or "")[:1500],
            )
            raise HTTPException(status_code=502, detail="Failed to load follow list")

        data = resp.json()
        if not isinstance(data, list):
            data = []

        hidden_code_owners = await hidden_share_code_owner_ids({
            row["id"] for row in data if isinstance(row, dict) and isinstance(row.get("id"), str)
        })
        ordered: list[MyProfileFollowListItem] = []
        for r in data:
            if not isinstance(r, dict):
                continue
            pid = str(r.get("id") or "").strip()
            if not pid or pid in blocked_ids:
                continue
            friend_code = r.get("friend_code") if pid not in hidden_code_owners else None
            ordered.append(
                MyProfileFollowListItem(
                    id=pid,
                    display_name=(r.get("display_name") if isinstance(r.get("display_name"), str) else None),
                    share_code=friend_code if isinstance(friend_code, str) else None,
                    friend_code=friend_code if isinstance(friend_code, str) else None,
                    connect_code=(r.get("myprofile_code") if isinstance(r.get("myprofile_code"), str) else None),
                    myprofile_code=(r.get("myprofile_code") if isinstance(r.get("myprofile_code"), str) else None),
                    is_private_account=bool(r.get("is_private_account") or False),
                )
            )

        return MyProfileFollowListResponse(
            status="ok",
            target_user_id=uid,
            tab=t,
            rows=ordered,
        )

__all__ = [
    "FollowGraphListItem",
    "FollowGraphListResponse",
    "FollowGraphRequestCancelBody",
    "FollowGraphStatsResponse",
    "FollowGraphIncomingRequestItem",
    "FollowGraphIncomingRequestsResponse",
    "FollowGraphLinkActionResponse",
    "FollowGraphLinkBody",
    "FollowGraphOutgoingRequestItem",
    "FollowGraphOutgoingRequestsResponse",
    "FollowGraphRemoveFollowerBody",
    "register_follow_graph_routes",
]
