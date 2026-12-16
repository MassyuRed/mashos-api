"""Read-only verification from two independent, short-lived validation jobs.

Only the linked Plus diary is used. Emotion notifications belong to the input
worker. The separate scheduled report dispatcher receives no such candidates.
"""
import asyncio
from datetime import datetime, timedelta, timezone
import importlib
import os
from pathlib import Path
import sys
from unittest.mock import AsyncMock, patch

import httpx

from cron_candidate import _check_stage


def _load(role, module):
    stages = Path(os.environ.get("EMLIS_CRON_CONTEXTS") or Path(__file__).resolve().parents[2] / "stages")
    root = (stages / role).resolve()
    _check_stage(root, role)
    directory = root / "ai/services/ai_inference"
    sys.path.insert(0, str(directory))
    candidate = importlib.import_module(module)
    assert Path(candidate.__file__).resolve().parent == directory
    return candidate


def _select(db, query, *params):
    result = db.query(query, list(params))
    assert "code" not in result
    return result["rows"]


def _diary(db, meta):
    if not __debug__ or meta["tier"] != "plus" or meta["notify"] is not True:
        raise ValueError("expected public Plus fixture")
    assert _select(db, "select to_regclass('pg_temp.offline_recovery_fixture') is not null as isolated") == [
        {"isolated": True}]
    diary, = _select(db, """
        select e.id, e.user_id, e.emotion_details,
               to_char(e.created_at,'YYYY-MM-DD"T"HH24:MI:SS.US"Z"') as utc
        from public.emotions e join recovery_model.jobs j on j.input_id=e.id
        join recovery_model.receipts r on r.input_id=e.id and r.owner_id=e.user_id
        where e.id=$1 and e.user_id=$2 and r.submission_id=$3 and not e.is_secret
          and j.state='done' and j.approved_tier='plus'""", meta["key"], meta["user"], meta["receipt"])
    assert diary["emotion_details"] == [{"type": "平穏", "strength": "medium"}]
    return diary


def push(db, meta):
    diary = _diary(db, meta)
    user, viewer, key = diary["user_id"], meta["viewer"], diary["id"]
    assert len({user, viewer, meta["muted"]}) == 3
    assert _select(db, """
        select viewer_user_id, items from public.friend_emotion_feed
        where owner_user_id=$1""", user) == [{"viewer_user_id": viewer, "items": diary["emotion_details"]}]
    assert _select(db, """
        select w.owner_id, w.actor_id, j.status, j.user_id,
               j.payload=jsonb_build_object('event_id',w.id) as linked
        from public.web_push_events w
        left join public.astor_jobs j on j.job_key='web_push:'||w.id::text and j.job_type='send_web_push_v1'
        where w.source_id=$1 and w.kind='emotion_log'""", key) == [
            dict(owner_id=viewer, actor_id=user, status="queued", user_id=viewer, linked=True)]
    assert _select(db, """
        select l.input_id, j.status, j.payload->'recipient_user_ids' as recipients,
               sha256(convert_to(j.payload::text,'UTF8'))=l.payload_tag as intact
        from public.astor_jobs j
        left join recovery_model.notification_links l on j.job_key=l.job_key
        where j.user_id=$1 and j.job_type='send_fcm_push_v1'""", user) == [
            dict(input_id=key, status="queued", recipients=[viewer], intact=True)]
    # No attempt to claim delivery jobs, fetch tokens, or call a provider.
    # Independently check a real report tick with an empty synthetic inbox.
    reports = _load("push", "api_cron_distribution")
    store = reports.ReportDistributionPushStore
    empty = AsyncMock(return_value=[])
    denied = AsyncMock(side_effect=AssertionError("unexpected delivery"))
    with patch.object(store, "list_pending_candidates", empty), \
            patch.object(store, "mark_bundle_delivered", denied), \
            patch.object(reports, "_fetch_push_tokens_for_users", denied), \
            patch.object(reports, "_send_fcm_push", denied):
        request = reports.ReportDistributionPushBatchRequest(limit=300, dry_run=True)
        result = asyncio.run(reports.run_report_distribution_push_once(body=request))
    empty.assert_awaited_once_with(limit=1800)
    denied.assert_not_called()
    assert result.status == "ok" and (result.processed, result.sent, result.errors) == (0, 0, 0)


def daily(db, meta):
    diary = _diary(db, meta)
    user = diary["user_id"]
    assert _select(db, """
        select state from recovery_model.effects
        where input_id=$1 and kind='snapshot'""", diary["id"]) == [{"state": "queued"}]
    reports = _load("daily", "api_analysis_reports")
    # Use the first JST midnight following this actual input. The fixture's
    # timestamp without time zone represents UTC, even when the host is not UTC.
    stamp = datetime.fromisoformat(diary["utc"].replace("Z", "+00:00"))
    local = stamp.astimezone(timezone(timedelta(hours=9)))
    midnight = (local + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    period = reports._build_analysis_target_period("daily", midnight.astimezone(timezone.utc))
    assert period.period_start_utc <= stamp <= period.period_end_utc

    async def read(path, *, params):
        # Only replace the REST transport. Query the shared DB by owner,
        # period and visibility, not by input ID, then check the exact result.
        assert path == "/rest/v1/emotions"
        fields = dict(params)
        assert fields["user_id"] == "eq." + user and fields["is_secret"] == "eq.false"
        assert fields["order"] == "created_at.asc,id.asc"
        assert [v for k, v in params if k == "created_at"] == [
            "gte." + period.period_start_iso, "lte." + period.period_end_iso]
        values = _select(db, """
            select id,user_id,created_at,emotions,emotion_details,memo,memo_action,category,
                   is_secret,emotion_strength_avg from public.emotions
            where user_id=$1 and is_secret is false
              and (created_at at time zone 'UTC') between $2::timestamptz and $3::timestamptz
            order by created_at,id limit $4 offset $5""", user, period.period_start_iso,
            period.period_end_iso, int(fields["limit"]), int(fields["offset"]))
        return httpx.Response(200, json=values)

    with patch.object(reports, "_sb_get", read):
        records = asyncio.run(reports._fetch_emotion_rows(user, period.period_start_iso, period.period_end_iso))
    assert [item["id"] for item in records] == [diary["id"]]
    metrics = reports._build_daily_metrics(records)
    assert metrics["totalAll"] == 2 and metrics["totals"]["calm"] == 2
    assert metrics["dominantKey"] == "calm" and metrics["sharePct"]["calm"] == 100
