"""Both emotion input routes accept older request shapes with an authenticated owner."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

import api_emotion_piece as piece
import api_emotion_submit as submit
import emotion_submit_service as service


OWNER = "10000000-0000-4000-8000-000000000001"
OTHER = "20000000-0000-4000-8000-000000000002"


@pytest.fixture
def routes(monkeypatch):
    verify = AsyncMock(return_value=OWNER)
    monkeypatch.setattr(submit, "_resolve_user_id_from_token", verify)
    monkeypatch.setattr(service, "_resolve_user_id_from_token", verify)
    # Treat the old switch as enabled to catch any reintroduction of that fallback.
    monkeypatch.setenv("EMOTION_SUBMIT_ALLOW_LEGACY_USER_ID", "true")
    monkeypatch.setattr(submit, "ALLOW_LEGACY_USER_ID", True, raising=False)
    monkeypatch.setattr(service, "ALLOW_LEGACY_USER_ID", True, raising=False)

    result = {"inserted": {"id": "saved-input"}, "created_at": "2026-11-30T00:00:00Z"}
    persist = AsyncMock(return_value=SimpleNamespace(result=SimpleNamespace(data=result)))
    monkeypatch.setattr(submit, "execute_home_command", persist)
    monkeypatch.setattr(piece, "GenerateEmotionPiecePreview", lambda **_: {
        "question": "架空の問い",
        "q_key": "synthetic-question",
        "raw_answer": "架空の記録",
        "display_result": {},
        "answer_display_text": "架空の記録",
        "answer_display_state": "ready",
    })
    draft = AsyncMock(return_value={"id": "saved-preview"})
    monkeypatch.setattr(piece, "CreateEmotionPiecePreviewDraft", draft)
    monkeypatch.setattr(piece, "BuildEmotionPieceQuotaStatus", AsyncMock(return_value={
        "subscription_tier": "free",
        "month_key": "2026-11",
        "published_count": 0,
        "can_publish": True,
    }))

    app = FastAPI()
    submit.register_emotion_submit_routes(app)
    piece.register_emotion_piece_routes(app)
    return TestClient(app), verify, persist, draft


@pytest.mark.parametrize("path", ["/emotion/submit", "/emotion/piece/preview"])
def test_emotion_input_requires_session_even_with_older_owner_field(routes, path):
    client, verify, persist, draft = routes
    response = client.post(path, json={
        "user_id": OTHER, "emotions": [{"type": "平穏", "strength": "medium"}],
    })

    assert response.status_code == 401
    verify.assert_not_awaited()
    persist.assert_not_awaited()
    draft.assert_not_awaited()


@pytest.mark.parametrize("path", ["/emotion/submit", "/emotion/piece/preview"])
@pytest.mark.parametrize("old_owner", [None, OTHER])
def test_emotion_input_uses_the_authenticated_owner(routes, path, old_owner):
    client, verify, persist, draft = routes
    body = {"emotions": [{"type": "平穏", "strength": "medium"}]}
    if old_owner is not None:
        body["user_id"] = old_owner

    response = client.post(path, json=body, headers={"Authorization": "Bearer synthetic"})

    assert response.status_code == 200, response.text
    verify.assert_awaited_once_with("synthetic")
    saved = persist if path == "/emotion/submit" else draft
    saved.assert_awaited_once()
    assert saved.await_args.kwargs["user_id"] == OWNER
