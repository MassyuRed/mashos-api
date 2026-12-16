"""Keep the active emotion counts and Piece clients independent of retired rankings."""

from __future__ import annotations

import asyncio
from collections import Counter, OrderedDict
from unittest.mock import AsyncMock, call

import httpx
import pytest


def test_piece_and_ranking_routes_are_registered_once(app_module):
    routes = Counter(
        (method, route.path)
        for route in app_module.app.routes
        for method in getattr(route, "methods", ())
    )
    for path in (
        "/piece/library", "/piece/detail", "/piece/resonances/pieces",
        "/mymodel/qna/list", "/mymodel/qna/detail", "/mymodel/qna/echoes/reflections",
        "/ranking/emotions", "/ranking/emotions/self", "/nexus/emotion-ranking",
    ):
        assert routes["GET", path] == 1, path
    assert not any(
        path.startswith(("/_compat-retired/ranking/", "/_compat-retired/mymodel/qna/"))
        for _, path in routes
    )


@pytest.mark.parametrize("method,path", [
    ("GET", "/account/profile-create"),
    ("GET", "/profile-create/questions"),
    ("POST", "/profile-create/answers"),
    ("POST", "/emotion/secret"),
    ("GET", "/ranking/input_count"),
    ("GET", "/ranking/input_length"),
    ("GET", "/ranking/login_streak"),
    ("GET", "/ranking/piece_views"),
    ("GET", "/ranking/piece_resonances"),
    ("GET", "/ranking/mymodel_resonances"),
    ("GET", "/ranking/mymodel_questions"),
    ("GET", "/ranking/mymodel_used"),
    ("GET", "/ranking/mymodel_discoveries"),
    ("GET", "/mymodel/qna/discoveries/history"),
    ("GET", "/mymodel/qna/discoveries/reflections"),
    ("POST", "/mymodel/qna/discoveries/submit"),
    ("POST", "/mymodel/qna/discoveries/delete"),
])
def test_retired_routes_only_return_gone(app_module, client, method, path):
    from api_contract_registry import get_contract_entry

    entry = get_contract_entry(method=method, path=path)
    assert entry.deprecated and not entry.replacement
    matching = [
        r.endpoint for r in app_module.app.routes
        if getattr(r, "path", None) == path and method in getattr(r, "methods", ())
    ]
    assert len(matching) == 1
    assert matching[0].__module__ == "api_retired_legacy_compat"
    assert client.request(method, path).status_code == 410


@pytest.fixture
def ranking(monkeypatch):
    import api_ranking

    async def resolve(token):
        return {"a": "viewer-a", "b": "viewer-b"}[token]

    monkeypatch.setattr(api_ranking, "_resolve_user_id_from_token", resolve)
    monkeypatch.setattr(api_ranking, "_ranking_cache", OrderedDict())
    monkeypatch.setattr(api_ranking, "_RANKING_CACHE_TTL_SECONDS", 30)
    monkeypatch.setattr(api_ranking, "sb_post_rpc", AsyncMock())
    monkeypatch.setattr(api_ranking, "fetch_latest_ready_ranking_board", AsyncMock())
    return api_ranking


@pytest.mark.parametrize("path", ["/ranking/emotions", "/nexus/emotion-ranking"])
@pytest.mark.parametrize("has_board", [True, False])
def test_global_emotions_preserve_nexus_and_rpc_fallback(client, ranking, path, has_board):
    rows = [{"rank": 1, "emotion": "joy", "count": 7, "user_id": "ignore"}]
    ranking.fetch_latest_ready_ranking_board.return_value = (
        {"ranges": {"day": rows}} if has_board else None
    )
    ranking.sb_post_rpc.return_value = httpx.Response(200, json=rows)
    assert client.get(path).status_code == 401
    ranking.fetch_latest_ready_ranking_board.assert_not_awaited()

    response = client.get(path + "?range=day", headers={"Authorization": "Bearer a"})
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok", "range": "day", "timezone": "Asia/Tokyo",
        "items": [{"emotion": "joy", "count": 7, "rank": 1, "value": 7}],
    }
    ranking.fetch_latest_ready_ranking_board.assert_awaited_once_with("emotions")
    if has_board:
        ranking.sb_post_rpc.assert_not_awaited()
    else:
        ranking.sb_post_rpc.assert_awaited_once_with("rank_emotions", {"p_range": "day"}, timeout=8.0)
    assert client.get(path + "?range=day").status_code == 401


def test_personal_emotion_cache_is_scoped_to_viewer(client, ranking):
    ranking.sb_post_rpc.side_effect = [
        httpx.Response(200, json=[{"emotion": mood, "count": 2, "rank": 1}])
        for mood in ["joy", "trust"]
    ]
    path = "/ranking/emotions/self?range=week"
    for token, expected in (("a", "joy"), ("b", "trust"), ("a", "joy")):
        response = client.get(path, headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 200
        assert response.json()["items"] == [{"emotion": expected, "count": 2, "rank": 1, "value": 2}]
    ranking.fetch_latest_ready_ranking_board.assert_not_awaited()
    assert ranking.sb_post_rpc.await_args_list == [
        call("rank_user_emotions", {"p_user_id": uid, "p_range": "week"}, timeout=8.0)
        for uid in ("viewer-a", "viewer-b")
    ]
    assert client.get(path).status_code == 401


def test_account_deletion_refreshes_only_global_emotions_and_summary(monkeypatch):
    import account_delete_service as delete
    import astor_global_summary_enqueue as summary
    import astor_ranking_enqueue as ranking

    enqueue = AsyncMock()
    refresh = AsyncMock()
    monkeypatch.setattr(ranking, "enqueue_ranking_board_refresh", enqueue)
    monkeypatch.setattr(summary, "enqueue_global_summary_refresh", refresh)
    asyncio.run(delete._refresh_global_surfaces("removed-account"))
    enqueue.assert_awaited_once_with(
        metric_key="emotions", user_id="removed-account", trigger="account_delete", debounce=True,
    )
    refresh.assert_awaited_once_with(
        trigger="account_delete", actor_user_id="removed-account", debounce=True,
    )


def test_worker_builds_only_global_emotion_boards(monkeypatch):
    import astor_ranking_kernel as kernel
    import astor_worker as worker

    rpc = AsyncMock(return_value=httpx.Response(200, json=[{"emotion": "joy", "count": 7, "rank": 1}]))
    monkeypatch.setattr(kernel, "ensure_supabase_config", lambda: None)
    monkeypatch.setattr(kernel, "sb_post_rpc", rpc)
    assert tuple(kernel.SUPPORTED_RANKING_METRICS) == ("emotions",)
    for retired in ("mymodel_questions", "mymodel_discoveries", "input_count", "mymodel_resonances"):
        with pytest.raises(ValueError, match="Unsupported ranking metric"):
            asyncio.run(kernel.generate_ranking_board(retired))
    rpc.assert_not_awaited()

    emotions = asyncio.run(kernel.generate_ranking_board("emotions"))
    assert not worker._validate_ranking_board_payload("emotions", emotions)
    assert rpc.await_args_list == [
        call("rank_emotions", {"p_range": k}, timeout=10.0) for k in ("day", "week", "month", "year")
    ]
    assert emotions["ranges"]["week"] == [{"emotion": "joy", "count": 7, "rank": 1, "value": 7}]
