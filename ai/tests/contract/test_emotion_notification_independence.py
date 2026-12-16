"""Current clients opt out of sending. No client opt-out may hide a diary entry."""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest


@pytest.mark.parametrize("field", ["send_friend_notification", "send_emotion_notification"])
@pytest.mark.parametrize("enabled", [False, True])
def test_notification_choice_is_independent_of_history(client, monkeypatch, field, enabled):
    import api_emotion_submit as submit
    owner = "00000000-0000-4000-8000-000000000701"
    monkeypatch.setattr(submit, "_resolve_user_id_from_token", AsyncMock(return_value=owner))
    execution = SimpleNamespace(result=SimpleNamespace(data={"id": owner, "created_at": "2026-10-31T11:00:00Z"}))
    save = AsyncMock(return_value=execution)
    monkeypatch.setattr(submit, "execute_home_command", save)
    headers = {"Authorization": "Bearer fixture"}
    body = {"memo": "打合せの準備が終わった。", "category": ["仕事"],
            "emotions": [{"type": "平穏", "strength": "medium"}], field: enabled}
    assert client.post("/emotion/secret", json={"emotion_id": owner, "is_secret": True},
                       headers=headers).status_code == 410
    assert client.post("/emotion/submit", json={**body, "is_secret": True}, headers=headers).status_code == 410
    save.assert_not_awaited()
    for explicit in ({}, {"is_secret": False}):
        assert client.post("/emotion/submit", json={**body, **explicit}, headers=headers).status_code == 200
        payload = save.await_args.kwargs["payload"]
        assert payload["is_secret"] is False and payload["notify_friends"] is enabled
    assert save.await_count == 2
