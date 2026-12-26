"""JST monthly archive of current maps. No per-owner period reports."""
import asyncio
from datetime import datetime, timedelta, timezone
from fastapi import HTTPException

JST = timezone(timedelta(hours=9))


async def _trigger_self_structure_monthly_rollover():
    from analysis_cumulative_service import capture_due_monthly_maps
    try:
        captured = await capture_due_monthly_maps()
    except HTTPException:
        return {"due": True, "status": "failed", "reason": "analysis_monthly_unavailable"}
    return {"due": True, "status": "ok", "captured": captured}


async def _run_rollover_once():
    now = datetime.now(timezone.utc)
    day = now.astimezone(JST).date()
    due = day.day == 1
    maps = (await _trigger_self_structure_monthly_rollover() if due
            else {"due": False, "status": "not_due"})
    # Cloud Run's pinned adapter requires a nonempty date key and derives
    # the archive calendar from monthly_scope. No period job is eligible.
    return {"status": "ok", "requested_at": now.isoformat(),
            "rollover": {"distribution_key": day.isoformat(),
                         "daily_scope": day.isoformat(), "weekly_scope": None,
                         "monthly_scope": day.strftime("%Y-%m") if due else None,
                         "self_structure_monthly_due": due},
            "active_users": 0, "enqueued": dict(daily=0, weekly=0, monthly=0),
            "self_structure_monthly": maps, "errors": []}


def _run_rollover_cli():
    return int(asyncio.run(_run_rollover_once())["self_structure_monthly"]["status"] == "failed")
