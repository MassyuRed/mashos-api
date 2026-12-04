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


def test_active_feed_overlaps_reads_and_rechecks_a_withdrawn_native_piece(monkeypatch):
    timestamp = "2026-11-28T23:00:00+00:00"
    own_piece = "piece:30000000-0000-4000-8000-000000000004"
    other_piece = "piece:30000000-0000-4000-8000-000000000005"

    async def verify():
        native_started = asyncio.Event()
        legacy_finished = asyncio.Event()

        async def follow_owners(**kwargs):
            return {AUTHOR}

        async def read_generated(owners, **kwargs):
            assert owners == {VIEWER, AUTHOR}
            await asyncio.wait_for(native_started.wait(), timeout=1)
            return []

        async def complete_generated(**kwargs):
            legacy_finished.set()
            return []

        async def read_native(**kwargs):
            native_started.set()
            return [_native(PIECE, AUTHOR, timestamp), _native(own_piece, VIEWER, timestamp),
                    _native(other_piece, AUTHOR, timestamp)]

        async def eligible_pieces(viewer, ids):
            assert viewer == VIEWER and ids == {PIECE, other_piece}
            assert legacy_finished.is_set()
            return {"eligible_ids": [other_piece], "unread_ids": [other_piece]}

        async def profiles(ids):
            return {}

        monkeypatch.setattr(pieces, "fetch_followed_owner_ids", follow_owners)
        monkeypatch.setattr(pieces, "_fetch_nexus_generated_rows", read_generated)
        monkeypatch.setattr(pieces, "_build_public_piece_items", complete_generated)
        monkeypatch.setattr(pieces, "fetch_native_public_piece_posts", read_native)
        monkeypatch.setattr(pieces, "fetch_native_piece_unread_state", eligible_pieces)
        monkeypatch.setattr(pieces, "fetch_profiles_by_ids", profiles)
        result = await pieces.build_nexus_reflections_payload(
            viewer_user_id=VIEWER, target_user_id=None, sort="latest", limit=20,
            following_only=False, include_piece_v2=True, include_piece_v2_resonance=True,
            include_piece_read_state=True,
        )
        assert [(item["q_instance_id"], item["viewer_state"]["is_new"]) for item in result["items"]] == [
            (other_piece, True), (own_piece, False),
        ]

    asyncio.run(verify())


def test_resonance_history_overlaps_legacy_read_with_retention(monkeypatch):
    timestamp = "2026-11-28T23:00:00+00:00"

    async def verify():
        legacy_started = asyncio.Event()
        completed = set()

        async def viewer(authorization):
            assert authorization == HEADERS["Authorization"]
            return VIEWER

        async def retention(viewer):
            assert viewer == VIEWER
            await asyncio.wait_for(legacy_started.wait(), timeout=1)
            completed.add("retention")
            return "free", {"gte_iso": timestamp}

        async def legacy(app, **kwargs):
            assert kwargs["limit"] == 1 and kwargs["offset"] == 0 and kwargs["order"] == "newest"
            legacy_started.set()
            completed.add("legacy")
            return {"total_items": 1, "items": [{"q_instance_id": LEGACY, "saved_at": timestamp}]}

        async def native(**kwargs):
            assert completed == {"retention", "legacy"}
            assert kwargs == {"viewer_user_id": VIEWER, "order": "newest", "limit": 1,
                              "offset": 0, "retention": {"gte_iso": timestamp}}
            return [{"q_instance_id": PIECE, "saved_at": timestamp}], 1

        monkeypatch.setattr(api_nexus, "_require_nexus_viewer", viewer)
        monkeypatch.setattr(api_nexus, "_resolve_history_retention_for_user", retention)
        monkeypatch.setattr(api_nexus, "_call_registered_route_json", legacy)
        monkeypatch.setattr(api_nexus, "build_native_resonance_history", native)
        result = await api_nexus._mixed_resonance_history(FastAPI(), HEADERS["Authorization"], "newest", 1, 0)
        assert result["total_items"] == 2
        assert result["items"] == [{"q_instance_id": LEGACY, "saved_at": timestamp}]

    asyncio.run(verify())


def test_mixed_feed_marks_only_eligible_non_owner_items_and_reloads(monkeypatch):
    state = {"native_viewed": False, "legacy_viewed": False, "eligible": True, "fail": False}
    previous = "2026-11-28T22:00:00+00:00"
    latest = "2026-11-28T23:00:00+00:00"
    legacy = _legacy("legacy", AUTHOR, previous)

    async def resolve(token):
        return VIEWER if token == "test" else None

    async def owners(**kwargs):
        return {AUTHOR} if state["eligible"] else set()

    async def visible_owners(viewer, candidates):
        assert viewer == VIEWER
        return candidates & ({AUTHOR, VIEWER} if state["eligible"] else {VIEWER})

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
    monkeypatch.setattr(pieces, "filter_piece_visible_owner_ids", visible_owners)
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


def test_legacy_feed_and_detail_hide_a_piece_when_access_is_withdrawn(monkeypatch):
    state = {"withdrawn": False}
    timestamp = "2026-11-28T22:00:00+00:00"

    async def resolve(token):
        return VIEWER if token == "test" else None

    async def owners(**kwargs):
        return set() if state["withdrawn"] else {AUTHOR}

    async def rows(owner, **kwargs):
        if owner == AUTHOR:
            state["withdrawn"] = True
            return [_legacy("withdrawn", AUTHOR, timestamp)]
        assert owner == VIEWER
        return [_legacy("own", VIEWER, timestamp)]

    async def visible_owners(viewer, candidates):
        assert viewer == VIEWER and candidates == {AUTHOR, VIEWER} and state["withdrawn"]
        return {VIEWER}

    async def lookup(**kwargs):
        assert kwargs == {"viewer_user_id": VIEWER, "q_instance_id": "reflection:withdrawn"}
        return _legacy("withdrawn", AUTHOR, timestamp)

    async def allowed(**kwargs):
        assert kwargs == {"viewer_user_id": VIEWER, "owner_user_id": AUTHOR}
        assert state["withdrawn"]
        return False

    async def record_view(*args, **kwargs):
        raise AssertionError("withdrawn piece must not be marked as viewed")

    async def no_metadata(*args, **kwargs):
        return {}

    async def no_state(*args, **kwargs):
        return set()

    def display_text(row):
        return "Own piece" if row["owner_user_id"] == VIEWER else "Withdrawn piece"

    monkeypatch.setattr(api_nexus, "_resolve_user_id_from_token", resolve)
    monkeypatch.setattr(pieces, "fetch_followed_owner_ids", owners)
    monkeypatch.setattr(pieces, "fetch_active_emotion_generated_reflections_for_owner", rows)
    monkeypatch.setattr(pieces, "filter_piece_visible_owner_ids", visible_owners)
    monkeypatch.setattr(pieces, "resolve_generated_reflection_access", lookup)
    monkeypatch.setattr(pieces, "has_myprofile_link", allowed)
    monkeypatch.setattr(pieces, "upsert_read", record_view)
    monkeypatch.setattr(pieces, "fetch_profiles_by_ids", no_metadata)
    monkeypatch.setattr(pieces, "fetch_instance_metrics", no_metadata)
    monkeypatch.setattr(pieces, "hidden_share_code_owner_ids", no_state)
    monkeypatch.setattr(pieces, "fetch_reads", no_state)
    monkeypatch.setattr(pieces, "fetch_resonated_instances", no_state)
    monkeypatch.setattr(pieces, "get_public_generated_reflection_text", display_text)

    app = FastAPI()
    api_nexus.register_nexus_routes(app)

    async def verify():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://nexus.test") as client:
            response = await client.get("/nexus/pieces?following_only=false", headers=HEADERS)
            assert response.status_code == 200
            body = response.json()
            assert body["total_items"] == 1
            assert [item["q_instance_id"] for item in body["items"]] == ["reflection:own"]
            assert "withdrawn" not in response.text.lower() and AUTHOR not in response.text
            detail = await client.get("/nexus/pieces/reflection:withdrawn?mark_viewed=true", headers=HEADERS)
            assert detail.status_code == 404 and detail.json() == {"detail": "Reflection not found"}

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
