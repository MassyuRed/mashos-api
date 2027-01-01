"""New diary field limits apply before any write or reply, never on history reads."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx
import pytest

import api_emotion_history_search as history
import api_emotion_submit as submit
import emotion_submit_service as service
import home_gateway.command_gateway as gateway
import initial_submission


@pytest.fixture
def submission(monkeypatch):
    # Keep both the route and the home command on the actual persistence path.
    saved = AsyncMock(return_value={"id": "synthetic", "created_at": "2027-01-01T00:00:00Z"})
    reply = AsyncMock(return_value=SimpleNamespace(comment_text="", meta={}))
    monkeypatch.setattr(submit, "_resolve_user_id_from_token", AsyncMock(return_value="owner"))
    monkeypatch.setattr(initial_submission, "reserve_initial", lambda: True)
    monkeypatch.setattr(service, "_insert_emotion_row", saved)
    monkeypatch.setattr(service, "render_emlis_ai_reply", reply)
    monkeypatch.setattr(service, "get_subscription_tier_for_user", AsyncMock(return_value="free"))
    monkeypatch.setattr(service, "invalidate_prefix", AsyncMock())
    monkeypatch.setattr(gateway, "execute_cache_invalidation", AsyncMock())
    app = FastAPI()
    submit.register_emotion_submit_routes(app)
    with TestClient(app, headers={"Authorization": "Bearer synthetic"}) as client:
        yield client, saved, reply


@pytest.mark.parametrize("alias", ["memo_action", "memoAction"])
@pytest.mark.parametrize("suffix", ["", "🐧", "👩‍🎨", "か\u3099", "\r\n\r\n", "\r\n\r", "　"])
def test_exact_limits_can_be_used_together_without_altering_text(submission, alias, suffix):
    client, saved, reply = submission
    count = len(suffix.replace("\r\n", "\n").replace("\r", "\n"))
    thought = "月" * (3000 - count) + suffix
    action = "雲" * (300 - count) + suffix

    res = client.post("/emotion/submit", json={"emotions": ["平穏"], "memo": thought, alias: action})
    assert res.status_code == 200
    saved.assert_awaited_once()
    assert saved.await_args.kwargs["memo"] == thought
    assert saved.await_args.kwargs["memo_action"] == action
    reply.assert_awaited_once()


@pytest.mark.parametrize("key,limit,label", [
    ("memo", 3000, "考えたこと・感じたこと"),
    ("memo_action", 300, "出来事・行動"),
    ("memoAction", 300, "出来事・行動"),
])
@pytest.mark.parametrize("suffix", ["星", "🐧", "👩‍🎨", "か\u3099", "\r\n", "\r", " "])
def test_one_over_rejects_whole_request_and_never_echoes_input(submission, key, limit, label, suffix):
    client, saved, reply = submission
    count = len(suffix.replace("\r\n", "\n").replace("\r", "\n"))
    raw = "空" * (limit + 1 - count) + suffix
    res = client.post("/emotion/submit", json={"emotions": ["平穏"], key: raw})

    assert res.status_code == 400
    assert res.json() == {"detail": f"{label}は{limit:,}文字以内で入力してください。"}
    saved.assert_not_awaited()
    reply.assert_not_awaited()


def test_old_long_entries_remain_readable(monkeypatch):
    original = {"id": "old", "memo": "日" * 5000, "memo_action": "鈴" * 900}
    monkeypatch.setattr(history, "_resolve_user_id_from_token", AsyncMock(return_value="owner"))
    monkeypatch.setattr(history, "_resolve_history_tier_str_async", AsyncMock(return_value="free"))
    monkeypatch.setattr(history, "_sb_get_emotions", AsyncMock(return_value=httpx.Response(200, json=[original])))
    app = FastAPI()
    history.register_emotion_history_search_routes(app)
    with TestClient(app, headers={"Authorization": "Bearer synthetic"}) as client:
        res = client.post("/emotion/history/search", json={})
    assert res.status_code == 200
    assert res.json()["items"] == [original]
