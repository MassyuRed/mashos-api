"""Isolated schedule adapter. No credentials, provider, or database defaults.

A snapshot is keyed by recipient and the target period, not by invocation time.
A push is one bundle per recipient and distribution day, even on a later tick.
A successful provider response is not proof the candidate rows were closed.
"""
from datetime import date
from uuid import UUID, uuid4


class ReviewRequired(Exception):
    """Check records before any further dispatch."""


def _day(raw):
    if date.fromisoformat(raw).isoformat() != raw:
        raise ValueError("invalid period")
    return raw


class Schedule:
    def __init__(self, step):
        # Each call commits independently before returning (no enclosing tx).
        self.step = step

    async def _run(self, unit, work, *, push):
        key = (*unit, str(uuid4()))
        status = await self.step(*key, "prepare")
        if status == "duplicate" and not push:
            return False
        # A still-pending push after provider success needs reconciliation.
        # Never synthesize a second success or consume a changed bundle.
        if status != "prepared" or await self.step(*key, "start") != "started":
            raise ReviewRequired()
        result = await work()
        if push and result["send_status"] not in {"sent", "skipped_no_recipient"}:
            raise ReviewRequired()
        if await self.step(*key, "finish") != "done":
            raise ReviewRequired()
        return result

    async def snapshot(self, enqueue, **job):
        item = job["payload"]
        owner = str(UUID(job["user_id"]))
        scope = item["scope"]
        kind, period = scope.split(":")
        if (kind not in {"emotion_daily", "emotion_weekly", "emotion_monthly"}
                or item.get("trigger") != "internal_rollover"
                or job["job_type"] != "snapshot_generate_v1"
                or job["job_key"] != f"snapshot_generate_v1:{owner}:{scope}"):
            raise ValueError("invalid snapshot")
        if kind == "emotion_monthly":
            period += "-01"
        return await self._run((owner, kind, _day(period)), lambda: enqueue(**job), push=False)

    async def bundle(self, send, **bundle):
        if bundle["dry_run"] is True:
            return await send(**bundle)
        if bundle["dry_run"] is not False or not bundle["bundle_rows"]:
            raise ValueError("invalid bundle")
        owner, day = str(UUID(bundle["user_id"])), _day(bundle["distribution_key"])
        if any(r["user_id"] != owner or r["distribution_key"] != day for r in bundle["bundle_rows"]):
            raise ValueError("mixed bundle")
        return await self._run((owner, "bundle", day), lambda: send(**bundle), push=True)
