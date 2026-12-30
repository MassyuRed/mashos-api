"""Followed posts retain durable read state through the ordinary Nexus routes."""

import asyncio

import api_nexus
import httpx
import pytest
import piece_public_read_service as pieces
import piece_public_read_store as store
from fastapi import FastAPI

VIEWER = "10000000-0000-4000-8000-000000000001"
AUTHOR = "20000000-0000-4000-8000-000000000002"
PIECE = "piece:30000000-0000-4000-8000-000000000003"
LEGACY = "reflection:legacy"
HEADERS = {"Authorization": "Bearer test"}


def _native(public_id, owner, timestamp):
    return {
        "public_id": public_id, "owner_user_id": owner, "published_at": timestamp,
        "body": "A Piece", "resonances": 0, "is_resonated": False, "can_resonate": owner != VIEWER,
    }


OTHER = "piece:40000000-0000-4000-8000-000000000004"
OWN = "piece:50000000-0000-4000-8000-000000000005"
LATEST = "2026-11-28T23:00:00+00:00"
PREVIOUS = "2026-11-28T22:00:00+00:00"
FEED = "/nexus/pieces?following_only=false"
STATUS = "/nexus/pieces/unread-status"


def _app(monkeypatch, state, rpc):
    async def resolve(token):
        return VIEWER if token == "test" else None

    async def owners(*, viewer_user_id, **kwargs):
        assert viewer_user_id == VIEWER
        return {AUTHOR} if state["eligible"] else set()

    async def allowed(*, viewer_user_id, owner_user_id):
        assert (viewer_user_id, owner_user_id) == (VIEWER, AUTHOR)
        return state["eligible"]

    async def profiles(ids):
        assert state["eligible"] or AUTHOR not in ids
        return {}

    monkeypatch.setattr(api_nexus, "_resolve_user_id_from_token", resolve)
    monkeypatch.setattr(api_nexus, "piece_feature_flags_for_app",
                        lambda app: {"piece_v2_public_read_enabled": state["enabled"]})
    monkeypatch.setattr(pieces, "fetch_followed_owner_ids", owners)
    monkeypatch.setattr(pieces, "has_myprofile_link", allowed)
    monkeypatch.setattr(pieces, "fetch_profiles_by_ids", profiles)
    monkeypatch.setattr(store, "_sb_post_rpc_shared", rpc)
    app = FastAPI()
    api_nexus.register_nexus_routes(app)
    return app


def _candidate(post, *, unread):
    return {key: post[key] for key in ("public_id", "owner_user_id", "published_at")} | {"is_new": unread}


def _plain(post):
    return {key: post[key] for key in ("public_id", "owner_user_id", "published_at", "body")}


def test_feed_marks_only_eligible_non_owner_items_and_reloads(monkeypatch):
    state = {"eligible": True, "enabled": True, "fail": False, "muted": False}
    viewed = set()
    own = _native(OWN, VIEWER, LATEST)
    posts = [_native(PIECE, AUTHOR, LATEST), _native(OTHER, AUTHOR, PREVIOUS)]

    async def rpc(name, params, **kwargs):
        assert params["p_viewer_user_id"] == VIEWER
        if name == "piece_mark_public_read_v2":
            public_id = "piece:" + params["p_piece_id"]
            assert public_id in {PIECE, OTHER}
            if not state["eligible"]:
                return httpx.Response(400, json={"message": "PIECE_NOT_FOUND"})
            if state["fail"]:
                return httpx.Response(500, json={"message": "internal error"})
            viewed.add(public_id)
            return httpx.Response(200, json=public_id)
        visible = posts if state["eligible"] and not state["muted"] else []
        if name == "piece_read_public_feed_v2":
            return httpx.Response(200, json=[_plain(row) for row in [own, *visible]])
        if name == "piece_read_resonance_feed_v2":
            assert params["p_following_only"] is False
            if params["p_target_owner_user_id"] == AUTHOR:
                return httpx.Response(200, json=posts if state["eligible"] else [])
            return httpx.Response(200, json=[own, *visible])
        assert name == "piece_read_public_unread_v2"
        if params["p_piece_ids"] is None:
            rows = [_candidate(own, unread=False)]
            rows.extend(_candidate(row, unread=row["public_id"] not in viewed) for row in visible)
            return httpx.Response(200, json={"items": rows})
        # A muted author is still visible on the selected profile.
        assert params["p_piece_ids"] == sorted([PIECE[6:], OTHER[6:]])
        eligible = {PIECE, OTHER} if state["eligible"] else set()
        return httpx.Response(200, json={"eligible_ids": sorted(eligible), "unread_ids": sorted(eligible - viewed)})

    app = _app(monkeypatch, state, rpc)

    async def verify():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://nexus.test") as client:
            async def reader_states(path=FEED):
                feed = await client.get(path, headers=HEADERS)
                assert feed.status_code == 200 and feed.headers["cache-control"] == "private, no-store"
                return {item["q_instance_id"]: item["viewer_state"]["is_new"] for item in feed.json()["items"]}

            mark = "/nexus/pieces/" + PIECE + "/read"
            assert (await client.put(mark)).status_code == 401
            response = await client.get(STATUS, headers=HEADERS)
            assert response.headers["cache-control"] == "private, no-store"
            assert response.json()["has_unread"] is True and response.json()["latest_post_id"] == PIECE
            assert await reader_states() == {PIECE: True, OTHER: True, OWN: False}
            state["muted"] = True
            assert await reader_states() == {OWN: False}
            status = (await client.get(STATUS, headers=HEADERS)).json()
            assert status["has_unread"] is False and status["latest_post_id"] is None
            assert await reader_states(FEED + f"&user_id={AUTHOR}") == {PIECE: True, OTHER: True}
            state["muted"] = False
            assert await reader_states() == {PIECE: True, OTHER: True, OWN: False}
            state["fail"] = True
            error = await client.put(mark, headers=HEADERS)
            assert error.status_code == 503 and "internal error" not in error.text
            assert (await reader_states())[PIECE] is True
            state["fail"] = False
            for _ in range(2):
                assert (await client.put(mark, headers=HEADERS)).json() == {
                    "status": "ok", "q_instance_id": PIECE, "is_new": False,
                }
            assert await reader_states() == {PIECE: False, OTHER: True, OWN: False}
            assert (await client.get(STATUS, headers=HEADERS)).json()["has_unread"] is True
            assert (await client.put(mark.replace(PIECE, OTHER), headers=HEADERS)).json()["is_new"] is False
            assert (await client.get(STATUS, headers=HEADERS)).json()["has_unread"] is False
            assert await reader_states() == {PIECE: False, OTHER: False, OWN: False}
            state["eligible"] = False
            assert (await client.put(mark, headers=HEADERS)).status_code == 404
            assert (await client.get(STATUS, headers=HEADERS)).json()["latest_post_id"] is None
            assert await reader_states() == {OWN: False}

    asyncio.run(verify())


def test_access_withdrawn_after_fetch_hides_the_post_and_retired_routes_cannot_mark_it(monkeypatch):
    state = {"eligible": True, "enabled": True}
    calls = []

    async def rpc(name, params, **kwargs):
        calls.append(name)
        assert params["p_viewer_user_id"] == VIEWER
        if name == "piece_read_resonance_feed_v2":
            state["eligible"] = False
            withdrawn = _native(PIECE, AUTHOR, PREVIOUS) | {"body": "withdrawn"}
            return httpx.Response(200, json=[withdrawn, _native(OWN, VIEWER, LATEST)])
        assert name == "piece_read_public_unread_v2" and params["p_piece_ids"] == [PIECE[6:]]
        assert not state["eligible"]
        return httpx.Response(200, json={"eligible_ids": [], "unread_ids": []})

    app = _app(monkeypatch, state, rpc)

    async def verify():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://nexus.test") as client:
            response = await client.get(FEED, headers=HEADERS)
            assert response.status_code == 200
            body = response.json()
            assert body["total_items"] == 1
            assert [item["q_instance_id"] for item in body["items"]] == [OWN]
            assert all(secret not in response.text for secret in ("withdrawn", AUTHOR, PIECE))
            assert (await client.get(FEED + f"&user_id={AUTHOR}", headers=HEADERS)).status_code == 403
            path = "/nexus/pieces/" + LEGACY
            for verb, suffix in (("GET", "?mark_viewed=true"), ("PUT", "/read"), ("DELETE", "")):
                assert (await client.request(verb, path + suffix)).status_code == 401
                retired = await client.request(verb, path + suffix, headers=HEADERS)
                assert retired.status_code == 410 and "retired" in retired.json()["detail"]
            assert calls == ["piece_read_resonance_feed_v2", "piece_read_public_unread_v2"]

    asyncio.run(verify())


def test_badge_matches_visible_page_and_disabled_reading_has_no_legacy_fallback(monkeypatch):
    state = {"eligible": True, "enabled": True}
    limit = pieces.NEXUS_PUBLIC_FEED_DEFAULT_LIMIT
    own = [_native(f"piece:50000000-0000-4000-8000-{i:012d}", VIEWER, LATEST) for i in range(limit)]
    calls = []

    async def rpc(name, params, **kwargs):
        calls.append(name)
        assert params["p_viewer_user_id"] == VIEWER
        posts = [*own, _native(PIECE, AUTHOR, PREVIOUS)]
        if name == "piece_read_public_feed_v2":
            assert params["p_limit"] == limit + 1
            return httpx.Response(200, json=[_plain(row) for row in posts])
        if name == "piece_read_resonance_feed_v2":
            assert params["p_limit"] == limit + 1
            return httpx.Response(200, json=posts)
        assert name == "piece_read_public_unread_v2"
        if params["p_piece_ids"] is not None:
            assert params["p_piece_ids"] == [PIECE[6:]]
            return httpx.Response(200, json={"eligible_ids": [PIECE], "unread_ids": [PIECE]})
        assert params["p_feed_limit"] == limit + 1
        rows = [_candidate(post, unread=post["owner_user_id"] != VIEWER) for post in posts]
        return httpx.Response(200, json={"items": rows})

    app = _app(monkeypatch, state, rpc)

    async def verify():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://nexus.test") as client:
            for expected in (False, True):
                status = (await client.get(STATUS, headers=HEADERS)).json()
                feed = (await client.get(FEED, headers=HEADERS)).json()
                assert len(feed["items"]) == limit
                assert any(item["viewer_state"]["is_new"] for item in feed["items"]) == expected
                assert status["has_unread"] == expected
                assert status["latest_post_id"] == (PIECE if expected else None)
                own.pop()
            calls.clear()
            for enabled, opt_in in ((True, "false"), (False, "true")):
                state["enabled"] = enabled
                status = (await client.get(STATUS + "?include_piece_v2=" + opt_in, headers=HEADERS)).json()
                assert status["has_unread"] is False and status["latest_post_id"] is None
                assert (await client.get(FEED + "&include_piece_v2=" + opt_in, headers=HEADERS)).json()["items"] == []
            assert (await client.put("/nexus/pieces/" + PIECE + "/read", headers=HEADERS)).status_code == 404
            assert not calls

    asyncio.run(verify())


@pytest.mark.parametrize("first_body, expected", [("父が明日から入院らしい", True), ("A Piece", False)])
def test_badge_keeps_feed_boundary_after_own_post_changes(monkeypatch, first_body, expected):
    limit = pieces.NEXUS_PUBLIC_FEED_DEFAULT_LIMIT
    own = [_native(f"piece:50000000-0000-4000-8000-{i:012d}", VIEWER, LATEST) for i in range(limit)]
    posts = [*own, _native(PIECE, AUTHOR, PREVIOUS)]

    async def rpc(name, params, **kwargs):
        if name == "piece_read_public_unread_v2":
            if params["p_piece_ids"] is not None:
                return httpx.Response(200, json={"eligible_ids": [PIECE], "unread_ids": [PIECE]})
            rows = [_candidate(row, unread=row["owner_user_id"] != VIEWER) for row in posts]
            own[0].update(body=first_body, published_at="2026-11-29T00:00:00+00:00")
            return httpx.Response(200, json={"items": rows})
        if name == "piece_read_public_feed_v2":
            return httpx.Response(200, json=[_plain(row) for row in posts])
        assert name == "piece_read_resonance_feed_v2"
        return httpx.Response(200, json=posts)

    app = _app(monkeypatch, {"eligible": True, "enabled": True}, rpc)

    async def verify():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://nexus.test") as client:
            status = (await client.get(STATUS, headers=HEADERS)).json()
            feed = (await client.get(FEED, headers=HEADERS)).json()
            assert len(feed["items"]) == limit
            assert any(item["viewer_state"]["is_new"] for item in feed["items"]) is expected
            assert status["has_unread"] is expected
            assert status["latest_post_id"] == (PIECE if expected else None)

    asyncio.run(verify())


@pytest.mark.parametrize('memo', ['三角晴代と明日どこ行こ。', '父が明日から入院らしい', '弟の通院に付き添う', '妹が緊急入院', '弟の再手術が決まった'])
def test_previously_saved_private_detail_does_not_reappear_in_feed_or_resonance(monkeypatch, memo):
    async def profiles(ids):
        assert ids == [AUTHOR]
        return {}

    monkeypatch.setattr(pieces, 'fetch_profiles_by_ids', profiles)
    old = _native(PIECE, VIEWER, '2026-12-20T01:00:00Z')
    old['body'] = memo
    safe = _native('other', AUTHOR, '2026-12-21T01:00:00Z')
    safe['body'] = '友達と明日どこ行こ。'
    for history in (False, True):
        if history:
            old['saved_at'] = safe['saved_at'] = '2026-12-21T01:10:00Z'
        assert asyncio.run(pieces._project_native_posts([old])) == []
        item, = asyncio.run(pieces._project_native_posts([old, safe]))
        assert item['body'] == safe['body']
        assert ('saved_at' in item) == history
    assert old['body'] == memo


@pytest.mark.parametrize("secret", ["父が明日から入院らしい", "三角晴代と明日どこ行こ。", "弟の通院に付き添う", "弟の再手術が決まった"])
def test_hidden_saved_piece_cannot_light_badge_or_be_latest(monkeypatch, secret):
    state = {"eligible": True, "enabled": True}
    hidden = _native(PIECE, AUTHOR, LATEST) | {"body": secret}
    visible = _native(OTHER, AUTHOR, PREVIOUS)
    posts = [hidden]
    unread = {PIECE}
    calls = []

    async def rpc(name, params, **kwargs):
        calls.append(name)
        assert params["p_viewer_user_id"] == VIEWER
        if name == "piece_read_public_unread_v2":
            if params["p_piece_ids"] is None:
                return httpx.Response(200, json={"items": [
                    _candidate(row, unread=row["public_id"] in unread) for row in posts]})
            ids = {"piece:" + item for item in params["p_piece_ids"]}
            return httpx.Response(200, json={"eligible_ids": sorted(ids), "unread_ids": sorted(ids & unread)})
        assert params["p_limit"] == pieces.NEXUS_PUBLIC_FEED_DEFAULT_LIMIT + 1
        assert params["p_target_owner_user_id"] is None and params["p_following_only"] is False
        assert params["p_sort"] == "latest"
        if name == "piece_read_public_feed_v2":
            return httpx.Response(200, json=[_plain(row) for row in posts])
        assert name == "piece_read_resonance_feed_v2"
        return httpx.Response(200, json=posts)

    app = _app(monkeypatch, state, rpc)

    async def verify():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://nexus.test") as client:
            for expected_latest, expected_unread in [(None, False), (OTHER, False), (OTHER, True)]:
                feed = await client.get(FEED, headers=HEADERS)
                assert feed.status_code == 200
                items = feed.json()["items"]
                assert [row["q_instance_id"] for row in items] == ([expected_latest] if expected_latest else [])
                assert any(row["viewer_state"]["is_new"] for row in items) is expected_unread
                calls.clear()
                response = await client.get(STATUS, headers=HEADERS)
                assert response.status_code == 200 and response.headers["cache-control"] == "private, no-store"
                assert PIECE not in response.text and secret not in response.text
                status = response.json()
                assert status["latest_post_id"] == expected_latest
                assert status["has_unread"] is status["following_has_unread"] is expected_unread
                assert calls == ["piece_read_public_unread_v2", "piece_read_public_feed_v2"]
                if not expected_latest:
                    posts.append(visible)
                else:
                    unread.add(OTHER)
            assert unread == {PIECE, OTHER}

    asyncio.run(verify())


@pytest.mark.parametrize("mode", ["new_date", "new_owner", "withdrawn", "failure", "self_only"])
def test_badge_needs_the_same_publication_in_both_reads(monkeypatch, mode):
    state = {"eligible": True, "enabled": True}
    calls = []
    post = _native(PIECE, VIEWER if mode == "self_only" else AUTHOR, PREVIOUS)

    async def rpc(name, params, **kwargs):
        calls.append(name)
        if name == "piece_read_public_unread_v2":
            return httpx.Response(200, json={"items": [_candidate(post, unread=mode != "self_only")]})
        assert name == "piece_read_public_feed_v2"
        if mode == "failure":
            return httpx.Response(500, json={"message": "PRIVATE TEXT"})
        if mode == "withdrawn":
            return httpx.Response(200, json=[])
        if mode == "new_owner":
            return httpx.Response(200, json=[_plain(post) | {"owner_user_id": VIEWER}])
        return httpx.Response(200, json=[_plain(post) | {"published_at": LATEST}])

    app = _app(monkeypatch, state, rpc)

    async def verify():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://nexus.test") as client:
            response = await client.get(STATUS, headers=HEADERS)
            assert PIECE not in response.text and "PRIVATE TEXT" not in response.text
            if mode == "failure":
                assert response.status_code == 503 and "no-store" in response.headers["cache-control"]
            else:
                assert response.status_code == 200
                assert response.json()["has_unread"] is False and response.json()["latest_post_id"] is None
            if mode == "self_only":
                assert calls == ["piece_read_public_unread_v2"]

    asyncio.run(verify())


HISTORY = "/nexus/history/resonances"
HIDDEN_MEMO = "父が明日から入院らしい"


def _resonance(index, body):
    public_id = f"piece:60000000-0000-4000-8000-{index:012d}"
    return _native(public_id, AUTHOR, PREVIOUS) | {
        "body": body, "saved_at": f"2026-11-28T23:00:00.{index:06d}+00:00",
        "resonances": 1, "is_resonated": True,
    }


def _history_client(monkeypatch, rows, calls, on_retry=None):
    async def retention(viewer_id):
        assert viewer_id == VIEWER
        return "free", {"gte_iso": PREVIOUS}

    async def rpc(name, params, **kwargs):
        assert name == "piece_read_resonance_history_v2"
        assert params["p_viewer_user_id"] == VIEWER and params["p_since"] == PREVIOUS
        start, size = params["p_offset"], params["p_limit"]
        calls.append((start, size))
        if on_retry and len(calls) == 2:
            on_retry()
        ordered = rows if params["p_order"] == "oldest" else rows[::-1]
        return httpx.Response(200, json={"total_items": len(rows), "items": ordered[start:start + size]})

    monkeypatch.setattr(api_nexus, "_resolve_history_retention_for_user", retention)
    app = _app(monkeypatch, {"eligible": True, "enabled": True}, rpc)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://nexus.test", headers=HEADERS)


@pytest.mark.parametrize("order", ["newest", "oldest"])
@pytest.mark.parametrize("status", [True, False])
def test_resonance_head_and_pages_skip_hidden_entries_without_losing_or_repeating_posts(monkeypatch, order, status):
    rows = [_resonance(i, "今日は晴れ" if i in (2, 4, 5) else HIDDEN_MEMO) for i in range(7)]
    calls = []

    async def verify():
        async with _history_client(monkeypatch, rows, calls) as client:
            cursor = 0
            found = []
            while cursor is not None:
                params = {"limit": 1, "offset": cursor, "order": order, "status_only": status}
                response = await client.get(HISTORY, params=params)
                assert response.status_code == 200 and "no-store" in response.headers["cache-control"]
                assert HIDDEN_MEMO not in response.text
                for row in rows:
                    if row["body"] == HIDDEN_MEMO:
                        assert row["public_id"] not in response.text and row["saved_at"] not in response.text
                page = response.json()
                for item in page["items"]:
                    if status:
                        assert set(item) == {"q_instance_id", "saved_at"}
                    else:
                        assert item["body"] == "今日は晴れ" and item["viewer_state"]["is_resonated"]
                    found.append(item["q_instance_id"])
                start = cursor
                cursor = page.get("next_offset", start + 1 if page["items"] else None)
                assert cursor is None or start < cursor <= len(rows)
            expected = [rows[i]["public_id"] for i in (2, 4, 5)]
            assert found == (expected if order == "oldest" else expected[::-1])
            assert calls[0] == (0, 1) and calls[1][0] == 0

    asyncio.run(verify())


@pytest.mark.parametrize("status", [True, False])
def test_resonance_bounds_hidden_scan_and_can_continue_after_an_empty_page(monkeypatch, status):
    rows = [_resonance(0, "海が見えた")] + [_resonance(i, HIDDEN_MEMO) for i in range(1, 106)]
    calls = []

    async def verify():
        async with _history_client(monkeypatch, rows, calls) as client:
            params = {"limit": 1, "status_only": status}
            first = (await client.get(HISTORY, params=params)).json()
            assert first["items"] == [] and first["next_offset"] == 101
            assert calls == [(0, 1), (0, 101)]
            second = (await client.get(HISTORY, params={**params, "offset": first["next_offset"]})).json()
            assert [item["q_instance_id"] for item in second["items"]] == [rows[0]["public_id"]]
            assert second["next_offset"] is None

    asyncio.run(verify())


@pytest.mark.parametrize("status", [True, False])
def test_resonance_refill_discards_first_snapshot_when_access_changes(monkeypatch, status):
    rows = [_resonance(0, "残る投稿"), _resonance(1, "取り下げる投稿"), _resonance(2, HIDDEN_MEMO)]
    calls = []

    async def verify():
        async with _history_client(monkeypatch, rows, calls, lambda: rows.pop(1)) as client:
            response = await client.get(HISTORY, params={"limit": 2, "status_only": status})
            assert [item["q_instance_id"] for item in response.json()["items"]] == [rows[0]["public_id"]]
            assert len(calls) == 2 and response.json()["next_offset"] is None

    asyncio.run(verify())
