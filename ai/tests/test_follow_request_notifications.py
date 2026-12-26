"""Follow request notification uses the same request that the recipient can approve."""

import asyncio
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import api_follow_graph as graph
import api_follow as follow
import api_self_structure as storage
import astor_worker as worker
import fcm_push_queue as queue

REQUESTER = "00000000-0000-4000-8000-000000000001"
RECIPIENT = "00000000-0000-4000-8000-000000000002"
OTHER = "00000000-0000-4000-8000-000000000003"


@pytest.fixture
def service(monkeypatch):
    requests, relations, jobs, invalidations = {}, set(), {}, []
    table = f"/rest/v1/{storage.FOLLOW_REQUESTS_TABLE}"

    def filtered(rows, params):
        pairs = [(k, v[3:]) for k, v in params.items() if v.startswith("eq.")]
        return [row for row in rows if all(row.get(k) == v for k, v in pairs)]

    async def read(path, *, params):
        if path == table:
            return httpx.Response(200, json=filtered(requests.values(), params))
        if path == "/rest/v1/myprofile_links":
            rows = [{"viewer_user_id": viewer, "owner_user_id": owner} for viewer, owner in relations]
            return httpx.Response(200, json=filtered(rows, params))
        assert path == f"/rest/v1/{storage.VISIBILITY_TABLE}"
        return httpx.Response(200, json=[{"is_private_account": True}])

    async def write(path, *, json, prefer):
        if path == table:
            pair = json["requester_user_id"], json["target_user_id"]
            if any((r["requester_user_id"], r["target_user_id"]) == pair for r in requests.values()):
                return httpx.Response(409)
            requests[json["id"]] = {**json, "created_at": "2026-11-29T03:00:00+00:00"}
        else:
            assert path == "/rest/v1/myprofile_links"
            relations.add((json["viewer_user_id"], json["owner_user_id"]))
        return httpx.Response(201)

    async def delete(path, *, params):
        assert path == table
        for row in filtered(list(requests.values()), params):
            requests.pop(row["id"])
        return httpx.Response(204)

    async def reserve(*, job_key, user_id, payload, **_):
        if job_key in jobs:
            return False
        jobs[job_key] = (user_id, payload)
        return True

    async def invalidate(*ids):
        invalidations.append(ids)

    monkeypatch.setattr(graph, "require_contact_available", AsyncMock(return_value=None))
    monkeypatch.setattr(graph, "_resolve_user_id_from_token", AsyncMock(side_effect=lambda token: token))
    monkeypatch.setattr(graph, "_fetch_profiles_basic_map", AsyncMock(return_value={}))
    monkeypatch.setattr(graph, "_invalidate_friend_api_caches", invalidate)
    for mod in (storage, graph):
        monkeypatch.setattr(mod, "_sb_get", read)
    monkeypatch.setattr(storage, "_sb_post", write)
    monkeypatch.setattr(storage, "_sb_delete", delete)
    monkeypatch.setattr(queue, "_insert_push_job_once", reserve)
    monkeypatch.setattr(worker, "_send_fcm_push", AsyncMock(return_value={"status": "sent"}))

    app = FastAPI()
    graph.register_follow_graph_routes(app)
    return TestClient(app), requests, relations, jobs, invalidations


def send(client, method, path, owner, **kwargs):
    return client.request(method, path, headers={"Authorization": f"Bearer {owner}"}, **kwargs)


def create(service):
    client, requests, _, jobs, _ = service
    response = send(client, "POST", "/follow/create", REQUESTER, json={"owner_user_id": RECIPIENT})
    assert response.status_code == 200 and response.json()["result"] == "requested"
    assert len(requests) == len(jobs) == 1
    return next(iter(requests)), next(iter(jobs.values()))


def test_new_request_notifies_only_the_recipient_and_approval_stops_its_delivery(service, monkeypatch):
    client, _, relations, jobs, invalidations = service
    request_id, (sender, payload) = create(service)
    assert sender == REQUESTER and payload["recipient_user_ids"] == [RECIPIENT]
    assert payload["data"] == {"type": "follow_request", "user_id": RECIPIENT, "request_id": request_id}
    assert not relations
    assert create(service)[0] == request_id
    assert len(jobs) == 1 and invalidations == [(REQUESTER, RECIPIENT)]

    incoming = send(client, "GET", "/follow/requests/incoming", RECIPIENT)
    assert incoming.json()["requests"][0]["request_id"] == request_id
    assert send(client, "GET", "/follow/requests/incoming", OTHER).json()["requests"] == []

    read_profile = AsyncMock(return_value=httpx.Response(200, json=[
        {"id": RECIPIENT, "push_token": "isolated-token", "push_enabled": True},
    ]))
    monkeypatch.setattr(worker, "sb_get", read_profile)
    preference = AsyncMock(return_value=httpx.Response(200, json=True))
    monkeypatch.setattr(worker, "sb_post_rpc", preference)
    result = asyncio.run(worker._handle_send_fcm_push_v1(user_id=sender, payload=payload))
    preference.assert_awaited_once_with(
        "emlis_push_allowed", {"p_owner": RECIPIENT, "p_kind": "follow_request"}, timeout=5.0,
    )
    assert result["status"] == "sent"
    worker._send_fcm_push.assert_awaited_once_with(
        tokens=["isolated-token"], title="Emlis", body=payload["body"], data=payload["data"],
    )

    approval = {"request_id": request_id}
    assert send(client, "POST", "/follow/requests/approve", OTHER, json=approval).status_code == 403
    assert send(client, "POST", "/follow/requests/approve", RECIPIENT, json=approval).json()["result"] == "approved"
    assert relations == {(REQUESTER, RECIPIENT)}
    assert send(client, "GET", "/follow/requests/incoming", RECIPIENT).json()["requests"] == []
    assert invalidations == [(REQUESTER, RECIPIENT), (REQUESTER, RECIPIENT)]
    assert asyncio.run(worker._handle_send_fcm_push_v1(user_id=sender, payload=payload))["status"] == (
        "skipped_stale_follow_request_notification"
    )
    read_profile.assert_awaited_once()
    worker._send_fcm_push.assert_awaited_once()


def test_global_off_or_unavailable_preference_does_not_fall_back_to_token_only(service, monkeypatch):
    _, (sender, payload) = create(service)
    read_profile = AsyncMock(side_effect=[
        httpx.Response(200, json=[{"id": RECIPIENT, "push_token": "isolated-token", "push_enabled": False}]),
        httpx.Response(503),
    ])
    monkeypatch.setattr(worker, "sb_get", read_profile)
    assert asyncio.run(worker._handle_send_fcm_push_v1(user_id=sender, payload=payload))["status"] == "skipped_no_token"
    with pytest.raises(RuntimeError, match="follow_request_push_profile_unavailable:503"):
        asyncio.run(worker._handle_send_fcm_push_v1(user_id=sender, payload=payload))
    assert read_profile.await_count == 2
    worker._send_fcm_push.assert_not_awaited()


@pytest.mark.parametrize("path,actor,key", [
    ("/follow/request/cancel", REQUESTER, "target_user_id"),
    ("/follow/requests/reject", RECIPIENT, "request_id"),
])
def test_canceled_and_rejected_requests_do_not_deliver(service, monkeypatch, path, actor, key):
    client, _, _, _, invalidations = service
    request_id, (sender, payload) = create(service)
    read_profile = AsyncMock()
    monkeypatch.setattr(worker, "sb_get", read_profile)
    assert send(client, "POST", path, actor, json={key: RECIPIENT if actor == REQUESTER else request_id}).status_code == 200
    assert invalidations == [(REQUESTER, RECIPIENT), (REQUESTER, RECIPIENT)]
    assert asyncio.run(worker._handle_send_fcm_push_v1(user_id=sender, payload=payload))["status"] == (
        "skipped_stale_follow_request_notification"
    )
    read_profile.assert_not_awaited()
    worker._send_fcm_push.assert_not_awaited()


def test_marking_a_viewed_follow_request_preserves_a_later_arrival_and_checks_the_recipient(monkeypatch):
    viewed = "00000000-0000-4000-8000-000000000011"
    latest = "00000000-0000-4000-8000-000000000012"
    stamps = {viewed: "2026-11-29T03:00:00Z", latest: "2026-11-29T03:01:00Z"}
    read_at = {}

    async def read_request(path, *, params):
        assert path == f"/rest/v1/{follow.FOLLOW_REQUESTS_TABLE}"
        request_id = params["id"].removeprefix("eq.")
        rows = [{"created_at": stamps[request_id]}] if params["target_user_id"] == f"eq.{RECIPIENT}" else []
        return httpx.Response(200, json=rows)

    async def save_cursor(table, user_id, timestamp):
        assert table == "friend_request_reads"
        read_at[user_id] = timestamp
        return True

    monkeypatch.setattr(follow, "_resolve_user_id_from_token", AsyncMock(side_effect=lambda token: token))
    monkeypatch.setattr(follow, "_sb_get", read_request)
    monkeypatch.setattr(follow, "_fetch_last_read_at", AsyncMock(side_effect=lambda _table, owner: read_at.get(owner)))
    monkeypatch.setattr(follow, "_upsert_last_read_at", save_cursor)
    monkeypatch.setattr(follow, "_invalidate_friend_api_caches", AsyncMock())
    legacy = AsyncMock(return_value=stamps[latest])
    monkeypatch.setattr(follow, "_latest_friend_request_created_at", legacy)
    app = FastAPI()
    follow.register_follow_routes(app)
    client = TestClient(app)

    route = "/follow/requests/read"
    assert send(client, "POST", route, OTHER, json={"request_id": viewed}).status_code == 404
    result = send(client, "POST", route, RECIPIENT, json={"request_id": viewed})
    assert result.json()["last_read_at"] == stamps[viewed]
    assert read_at == {RECIPIENT: stamps[viewed]}
    assert follow._has_newer_iso(stamps[latest], read_at[RECIPIENT])
    legacy.assert_not_awaited()

    assert send(client, "POST", route, RECIPIENT, json={}).json()["last_read_at"] == stamps[latest]
    assert send(client, "POST", route, RECIPIENT, json={"request_id": viewed}).json()["last_read_at"] == stamps[latest]
    assert read_at == {RECIPIENT: stamps[latest]}
