from __future__ import annotations

import asyncio
from typing import Any, Dict, Optional

import pytest
from fastapi import HTTPException


class _FakeResponse:
    def __init__(self, status_code: int, payload: Any):
        self.status_code = status_code
        self._payload = payload
        self.text = ""

    def json(self) -> Any:
        return self._payload


def test_reflection_formatter_masks_pii_and_lightly_normalizes():
    import piece_text_formatter as formatter

    result = formatter.format_reflection_text(
        "  連絡は foo@example.com と 090-1234-5678 へ！！！\r\n\r\nよろしく。  "
    )

    assert result.display_state == formatter.STATE_MASKED
    assert result.display_text is not None
    assert "[メールアドレス]" in result.display_text
    assert "[電話番号]" in result.display_text
    assert "！！！" not in result.display_text
    assert result.changed is True


def test_reflection_formatter_blocks_severe_text():
    import piece_text_formatter as formatter

    result = formatter.format_reflection_text("住所を晒してやる。殺してやる。")

    assert result.display_state == formatter.STATE_BLOCKED
    assert result.display_text is None
    assert "block:severe" in result.actions


def test_saved_piece_profile_source_reads_only_requested_owner_and_preserves_privacy(monkeypatch):
    import piece_profile_source as source

    async def read(path, *, params):
        assert path == f"/rest/v1/{source.ANSWERS_READ_TABLE}"
        assert params["user_id"] == "eq.viewer"
        assert params["question_id"] == "in.(3,7)"
        assert "is_secret" in params["select"] and "reflection_display_text" in params["select"]
        return _FakeResponse(200, [
            {"question_id": 3, "is_secret": True, "reflection_display_text": "非公開"},
            {"question_id": 7, "is_secret": False, "reflection_display_text": "共有用"},
        ])

    monkeypatch.setattr(source, "_sb_get", read)
    rows = asyncio.run(source._fetch_answers(user_id="viewer", question_ids={7, 3}))
    assert rows[3]["is_secret"] is True
    assert rows[7]["reflection_display_text"] == "共有用"
    assert asyncio.run(source._fetch_answers(user_id="")) == {}


def test_qna_detail_uses_public_display_text_and_hides_blocked_rows(client, monkeypatch):
    import api_piece_runtime as piece_runtime_module
    import piece_public_read_service as piece_read_service
    from piece_generated_identity import compute_generated_question_q_key

    reflection_row: Dict[str, Any] = {
        "id": "reflection-row-1",
        "public_id": "reflection:test-1",
        "owner_user_id": "owner-1",
        "question": "Question 1",
        "source_type": piece_runtime_module.EMOTION_GENERATED_SOURCE_TYPE,
    }
    current_body = {"value": "[メールアドレス]"}
    expected_aliases = {
        "reflection:test-1": {"reflection:test-1", "test-1", "reflection:reflection-row-1", "reflection-row-1"},
    }

    async def fake_resolve_user_id_from_token(_access_token: str) -> str:
        return "owner-1"

    async def fake_resolve_generated_reflection_access(*, viewer_user_id: str, q_instance_id: str):
        assert viewer_user_id == "owner-1"
        assert q_instance_id == "reflection:test-1"
        return dict(reflection_row)

    def fake_get_public_generated_reflection_text(row):
        assert row.get("id") == "reflection-row-1"
        return current_body["value"]

    async def fake_fetch_instance_metrics(instance_ids, *, alias_groups=None):
        assert instance_ids == {"reflection:test-1"}
        assert alias_groups == expected_aliases
        return {"reflection:test-1": {"views": 0, "resonances": 0}}

    async def fake_fetch_reads(viewer_user_id: str, q_instance_ids, *, alias_groups=None):
        assert viewer_user_id == "owner-1"
        assert q_instance_ids == {"reflection:test-1"}
        assert alias_groups == expected_aliases
        return set()

    async def fake_is_resonated(viewer_user_id: str, q_instance_id: str, *, alias_groups=None):
        assert viewer_user_id == "owner-1"
        assert q_instance_id == "reflection:test-1"
        assert alias_groups == expected_aliases
        return False

    monkeypatch.setattr(piece_runtime_module, "_resolve_user_id_from_token", fake_resolve_user_id_from_token)
    monkeypatch.setattr(piece_read_service, "resolve_generated_reflection_access", fake_resolve_generated_reflection_access)
    monkeypatch.setattr(piece_read_service, "get_public_generated_reflection_text", fake_get_public_generated_reflection_text)
    monkeypatch.setattr(piece_read_service, "fetch_instance_metrics", fake_fetch_instance_metrics)
    monkeypatch.setattr(piece_read_service, "fetch_reads", fake_fetch_reads)
    monkeypatch.setattr(piece_read_service, "is_resonated", fake_is_resonated)

    response = client.get(
        "/mymodel/qna/detail?q_instance_id=reflection:test-1",
        headers={"Authorization": "Bearer test-token"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["body"] == "[メールアドレス]"
    assert response.json()["q_key"] == compute_generated_question_q_key(reflection_row["question"])

    current_body["value"] = None

    blocked_response = client.get(
        "/mymodel/qna/detail?q_instance_id=reflection:test-1",
        headers={"Authorization": "Bearer test-token"},
    )
    assert blocked_response.status_code == 404, blocked_response.text


def test_qna_reaction_context_uses_display_text(monkeypatch):
    import api_piece_runtime as piece_runtime_module
    from piece_generated_identity import compute_generated_question_q_key

    reflection_row = {
        "id": "reflection-row-ctx",
        "public_id": "reflection:test-ctx",
        "owner_user_id": "owner-ctx",
        "question": "Question 3",
        "source_type": piece_runtime_module.EMOTION_GENERATED_SOURCE_TYPE,
    }
    q_key = compute_generated_question_q_key(reflection_row["question"])

    async def fake_resolve_generated_reflection_access(*, viewer_user_id: str, q_instance_id: str):
        assert viewer_user_id == "owner-ctx"
        assert q_instance_id == "reflection:test-ctx"
        return dict(reflection_row)

    def fake_get_public_generated_reflection_text(row):
        assert row.get("id") == "reflection-row-ctx"
        return "[メールアドレス]"

    monkeypatch.setattr(piece_runtime_module, "resolve_generated_reflection_access", fake_resolve_generated_reflection_access)
    monkeypatch.setattr(piece_runtime_module, "get_public_generated_reflection_text", fake_get_public_generated_reflection_text)

    ctx = asyncio.run(
        piece_runtime_module._resolve_qna_context_for_reaction(
            viewer_user_id="owner-ctx",
            q_instance_id="reflection:test-ctx",
            q_key=q_key,
        )
    )

    assert ctx["kind"] == piece_runtime_module.EMOTION_GENERATED_SOURCE_TYPE
    assert ctx["context_answer"] == "[メールアドレス]"
    assert ctx["q_key"] == q_key
    assert ctx["q_instance_id"] == "reflection:test-ctx"

    with pytest.raises(HTTPException) as mismatch:
        asyncio.run(
            piece_runtime_module._resolve_qna_context_for_reaction(
                viewer_user_id="owner-ctx",
                q_instance_id="reflection:test-ctx",
                q_key=compute_generated_question_q_key("Another question"),
            )
        )
    assert mismatch.value.status_code == 400


def test_legacy_profilecreate_discovery_routes_are_removed(client):
    trending = client.get("/mymodel/qna/trending?limit=5&mode=overall")
    assert trending.status_code == 404, trending.text

    holders = client.get("/mymodel/qna/holders?question_id=7")
    assert holders.status_code == 404, holders.text
