"""Regression tests for the retained account total after leaderboard removal."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import piece_generated_metrics as metrics


def test_published_total_is_scoped_to_one_owner(monkeypatch):
    read = AsyncMock(return_value=SimpleNamespace(status_code=206, headers={"content-range": "*/6"}))
    monkeypatch.setattr(metrics, "ensure_supabase_config", lambda: None)
    monkeypatch.setattr(metrics, "sb_get", read)
    assert asyncio.run(metrics.count_piece_generated_total_for_owner("  ")) == 0
    read.assert_not_awaited()
    assert asyncio.run(metrics.count_piece_generated_total_for_owner("owner")) == 6
    read.assert_awaited_once_with(
        f"/rest/v1/{metrics.MYMODEL_REFLECTIONS_READ_TABLE}",
        params={"select": "id", "owner_user_id": "eq.owner", "source_type": "eq.emotion_generated",
                "is_active": "eq.true", "status": "in.(ready,published)", "limit": "0"},
        prefer="count=exact", timeout=10.0,
    )
