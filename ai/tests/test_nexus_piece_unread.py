"""Followed posts retain durable read state through the ordinary Nexus routes."""

import asyncio

import httpx
from fastapi import FastAPI

import api_nexus
import piece_public_read_service as pieces
import piece_public_read_store as store


VIEWER = "10000000-0000-4000-8000-000000000001"
AUTHOR = "20000000-0000-4000-8000-000000000002"
PIECE = "piece:30000000-0000-4000-8000-000000000003"
LEGACY = "reflection:legacy"
HEADERS = {"Authorization": "Bearer test"}


def _legacy(public_id, owner, timestamp):
    return {
        "id": public_id, "public_id": public_id, "owner_user_id": owner,
        "source_type": "emotion_generated", "question": "A question", "published_at": timestamp,
    }


def _native(public_id, owner, timestamp):
    return {
        "public_id": public_id, "owner_user_id": owner, "published_at": timestamp,
        "body": "A Piece", "resonances": 0, "is_resonated": False, "can_resonate": owner != VIEWER,
    }


def test_mixed_feed_marks_only_eligible_non_owner_items_and_reloads(monkeypatch):
    state = {"native_viewed": False, "legacy_viewed": False, "eligible": True, "fail": False}
    previous = "2026-11-28T22:00:00+00:00"
    latest = "2026-11-28T23:00:00+00:00"
    legacy = _legacy("legacy", AUTHOR, previous)

    async def resolve(token):
        return VIEWER if token == "test" else None

    async def owners(**kwargs):
        return {AUTHOR} if state["eligible"] else set()

    async def rows(owner, **kwargs):
        if owner == VIEWER:
            return [_legacy("own", VIEWER, latest)]
        return [legacy]

    async def lookup(**kwargs):
        assert kwargs == {"viewer_user_id": VIEWER, "q_instance_id": LEGACY}
        return legacy

    async def fetch_native(**kwargs):
        assert kwargs["viewer_user_id"] == VIEWER
        return [_native(PIECE, AUTHOR, latest)] if state["eligible"] else []

    async def fetch_reads(viewer, ids, **kwargs):
        assert viewer == VIEWER
        return ids & {LEGACY} if state["legacy_viewed"] else set()

    async def rpc(name, params, **kwargs):
        assert params["p_viewer_user_id"] == VIEWER
        if name == "piece_mark_public_read_v2":
            if not state["eligible"]:
                return httpx.Response(400, json={"message": "PIECE_NOT_FOUND"})
            if state["fail"]:
                return httpx.Response(500, json={"message": "internal error"})
            state["native_viewed"] = True
            return httpx.Response(200, json=PIECE)
        assert name == "piece_read_public_unread_v2"
        if params["p_piece_ids"] is None:
            rows = [{"public_id": PIECE, "owner_user_id": AUTHOR,
                     "published_at": latest, "is_new": not state["native_viewed"]}]
            return httpx.Response(200, json={"items": rows if state["eligible"] else []})
        eligible = [PIECE] if state["eligible"] else []
        return httpx.Response(200, json={"eligible_ids": eligible,
                                        "unread_ids": [] if state["native_viewed"] else eligible})

    async def post(path, *, json, prefer):
        assert path == "/rest/v1/" + store.READS_TABLE
        assert (json["viewer_user_id"], json["q_instance_id"]) == (VIEWER, LEGACY)
        assert prefer == "resolution=ignore-duplicates,return=minimal"
        state["legacy_viewed"] = True
        return httpx.Response(201)

    async def no_metadata(*args, **kwargs):
        return {}

    async def no_state(*args, **kwargs):
        return set()

    monkeypatch.setattr(api_nexus, "_resolve_user_id_from_token", resolve)
    monkeypatch.setattr(api_nexus, "piece_feature_flags_for_app", lambda app: {"piece_v2_public_read_enabled": True})
    monkeypatch.setattr(pieces, "fetch_followed_owner_ids", owners)
    monkeypatch.setattr(pieces, "fetch_active_emotion_generated_reflections_for_owner", rows)
    monkeypatch.setattr(pieces, "resolve_generated_reflection_access", lookup)
    monkeypatch.setattr(pieces, "fetch_native_public_piece_posts", fetch_native)
    monkeypatch.setattr(pieces, "fetch_reads", fetch_reads)
    monkeypatch.setattr(pieces, "fetch_profiles_by_ids", no_metadata)
    monkeypatch.setattr(pieces, "fetch_instance_metrics", no_metadata)
    monkeypatch.setattr(pieces, "hidden_share_code_owner_ids", no_state)
    monkeypatch.setattr(pieces, "fetch_resonated_instances", no_state)
    monkeypatch.setattr(pieces, "get_public_generated_reflection_text", lambda row: "Legacy Piece")
    monkeypatch.setattr(store, "_sb_post_rpc_shared", rpc)
    monkeypatch.setattr(store, "_sb_post_shared", post)

    app = FastAPI()
    api_nexus.register_nexus_routes(app)
    status_url = "/nexus/pieces/unread-status?include_piece_v2=true"
    feed_url = ("/nexus/pieces?following_only=false&include_piece_v2=true"
                "&include_piece_v2_resonance=true&include_piece_read_state=true")
    native_mark = "/nexus/pieces/" + PIECE + "/read"
    legacy_mark = "/nexus/pieces/" + LEGACY + "/read"

    async def verify():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://nexus.test") as client:
            assert (await client.put(native_mark)).status_code == 401
            response = await client.get(status_url, headers=HEADERS)
            assert response.headers["cache-control"] == "private, no-store"
            assert response.json()["has_unread"] is True
            assert response.json()["latest_post_id"] == PIECE

            async def reader_states():
                feed = await client.get(feed_url, headers=HEADERS)
                return {item["q_instance_id"]: item["viewer_state"]["is_new"] for item in feed.json()["items"]}

            assert await reader_states() == {LEGACY: True, PIECE: True, "reflection:own": False}
            state["fail"] = True
            assert (await client.put(native_mark, headers=HEADERS)).status_code == 503
            assert (await reader_states())[PIECE] is True
            state["fail"] = False
            for _ in range(2):
                assert (await client.put(native_mark, headers=HEADERS)).json() == {
                    "status": "ok", "q_instance_id": PIECE, "is_new": False,
                }
            assert (await client.get(status_url, headers=HEADERS)).json()["has_unread"] is True
            assert (await client.put(legacy_mark, headers=HEADERS)).json()["is_new"] is False
            assert (await client.get(status_url, headers=HEADERS)).json()["has_unread"] is False
            assert await reader_states() == {LEGACY: False, PIECE: False, "reflection:own": False}
            state["eligible"] = False
            assert (await client.put(native_mark, headers=HEADERS)).status_code == 404
            assert (await client.get(status_url, headers=HEADERS)).json()["latest_post_id"] is None

    asyncio.run(verify())


def test_opt_in_badge_matches_legacy_feed_window_when_native_runtime_disabled(monkeypatch):
    own_count = pieces.NEXUS_PUBLIC_FEED_DEFAULT_LIMIT

    async def resolve(token):
        return VIEWER if token == "test" else None

    async def owners(**kwargs):
        return {AUTHOR}

    async def rows(owner, **kwargs):
        if owner == AUTHOR:
            return [_legacy("before-visible-window", AUTHOR, "2026-11-28T22:00:00+00:00")]
        return [
            _legacy(f"own-{index}", VIEWER, "2026-11-28T23:00:00+00:00")
            for index in range(own_count)
        ]

    async def reads(*args, **kwargs):
        return set()

    async def native_unavailable(*args, **kwargs):
        raise AssertionError("native runtime disabled")

    monkeypatch.setattr(api_nexus, "_resolve_user_id_from_token", resolve)
    monkeypatch.setattr(api_nexus, "piece_feature_flags_for_app", lambda app: {"piece_v2_public_read_enabled": False})
    monkeypatch.setattr(pieces, "fetch_followed_owner_ids", owners)
    monkeypatch.setattr(pieces, "fetch_active_emotion_generated_reflections_for_owner", rows)
    monkeypatch.setattr(pieces, "fetch_reads", reads)
    monkeypatch.setattr(pieces, "fetch_native_piece_unread_state", native_unavailable)

    app = FastAPI()
    api_nexus.register_nexus_routes(app)
    status_url = "/nexus/pieces/unread-status"
    async def verify():
        nonlocal own_count
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://nexus.test") as client:
            compatibility = (await client.get(status_url, headers=HEADERS)).json()
            assert compatibility["has_unread"] is True
            opted_in = status_url + "?include_piece_v2=true"
            limited = (await client.get(opted_in, headers=HEADERS)).json()
            assert limited["has_unread"] is False and limited["latest_post_id"] is None
            own_count -= 1
            limited = (await client.get(opted_in, headers=HEADERS)).json()
            assert limited["has_unread"] is True
            assert limited["latest_post_id"] == "reflection:before-visible-window"

    asyncio.run(verify())
