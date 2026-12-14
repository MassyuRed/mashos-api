"""Bound ASTOR's retained board queue to global emotion counts, without a live database."""

import asyncio
from unittest.mock import AsyncMock

import httpx
import pytest


@pytest.mark.parametrize("metric", [
    "input_count", "input_length", "login_streak", "mymodel_questions",
    "mymodel_views", "mymodel_resonances", "mymodel_discoveries",
])
def test_retired_metrics_cannot_enqueue_or_rebuild_from_old_jobs(monkeypatch, metric):
    import astor_job_queue as queue
    import astor_ranking_boards as boards
    import astor_ranking_enqueue as enqueue
    import astor_worker as worker

    monkeypatch.setattr(enqueue, "ASTOR_WORKER_QUEUE_ENABLED", True)
    monkeypatch.setattr(enqueue, "ASTOR_RANKING_ENQUEUE_ENABLED", True)
    io = AsyncMock()
    monkeypatch.setattr(queue, "enqueue_job", io)
    for name in (
        "generate_ranking_board", "upsert_ranking_board_draft", "_fetch_ranking_board_row_by_id",
        "promote_ranking_board", "fail_ranking_board",
    ):
        monkeypatch.setattr(worker, name, io)

    assert not asyncio.run(enqueue.enqueue_ranking_board_refresh(
        metric_key=metric, user_id="owner", trigger="old_event",
    ))
    # No board_id in a skipped refresh result means no follow-up inspect job.
    for handler in (worker._handle_refresh_ranking_board_v1, worker._handle_inspect_ranking_board_v1):
        result = asyncio.run(handler(user_id="owner", payload={"metric_key": metric, "board_id": "old"}))
        assert result == {"status": "skipped_retired_ranking"}
    io.assert_not_awaited()

    assert asyncio.run(boards.fetch_latest_ready_ranking_board(metric)) is None
    with pytest.raises(ValueError, match="Unsupported ranking metric"):
        asyncio.run(boards.upsert_ranking_board_draft(metric, {}))


@pytest.mark.parametrize("payload", [{"board_id": "old"}, {"board_id": "old", "metric_key": "emotions"}])
def test_inspection_cannot_publish_a_legacy_board_by_id(monkeypatch, payload):
    import astor_worker as worker

    old = {"id": "old", "metric_key": "input_count", "payload": {}}
    monkeypatch.setattr(worker, "_fetch_ranking_board_row_by_id", AsyncMock(return_value=old))
    update = AsyncMock()
    monkeypatch.setattr(worker, "promote_ranking_board", update)
    monkeypatch.setattr(worker, "fail_ranking_board", update)
    result = asyncio.run(worker._handle_inspect_ranking_board_v1(user_id="owner", payload=payload))
    assert result == {"status": "skipped_retired_ranking"}
    update.assert_not_awaited()


def test_emotion_job_still_queues_builds_and_promotes_only_aggregate_counts(monkeypatch):
    import astor_job_queue as queue
    import astor_ranking_enqueue as enqueue
    import astor_ranking_kernel as kernel
    import astor_worker as worker

    monkeypatch.setattr(enqueue, "ASTOR_WORKER_QUEUE_ENABLED", True)
    monkeypatch.setattr(enqueue, "ASTOR_RANKING_ENQUEUE_ENABLED", True)
    monkeypatch.setattr(queue, "enqueue_job", AsyncMock())
    assert asyncio.run(enqueue.enqueue_ranking_board_refresh(
        metric_key="emotions", user_id="owner", trigger="emotion_submit",
    ))
    job = queue.enqueue_job.await_args.kwargs
    assert job["job_type"] == "refresh_ranking_board_v1"
    assert job["job_key"] == "ranking_board_refresh_v1:emotions"

    row = {"emotion": "joy", "count": 5, "user_id": "private", "display_name": "private"}
    monkeypatch.setattr(kernel, "ensure_supabase_config", lambda: None)
    monkeypatch.setattr(kernel, "sb_post_rpc", AsyncMock(return_value=httpx.Response(200, json=[row])))
    draft = {"id": "board", "metric_key": "emotions", "status": "draft"}
    monkeypatch.setattr(worker, "upsert_ranking_board_draft", AsyncMock(return_value=draft))
    refresh = asyncio.run(worker._handle_refresh_ranking_board_v1(user_id="owner", payload=job["payload"]))
    assert refresh["board_status"] == "draft"
    metric, board = worker.upsert_ranking_board_draft.await_args.args
    assert metric == "emotions"
    assert board["ranges"] == {
        period: [{"rank": 1, "emotion": "joy", "count": 5, "value": 5}]
        for period in ("day", "week", "month", "year")
    }

    response = httpx.Response(200, json=[{**draft, "payload": board}])
    monkeypatch.setattr(worker, "sb_get", AsyncMock(return_value=response))
    monkeypatch.setattr(worker, "promote_ranking_board", AsyncMock(return_value={"status": "ready"}))
    result = asyncio.run(worker._handle_inspect_ranking_board_v1(
        user_id="owner", payload={"board_id": refresh["board_id"], "metric_key": metric},
    ))
    assert worker.sb_get.await_args.kwargs["params"]["metric_key"] == "eq.emotions"
    assert result["status"] == "ready"
    worker.promote_ranking_board.assert_awaited_once()
