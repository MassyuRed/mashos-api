"""Exercise real candidate jobs using synthetic transports in a fresh process.

Only --verify-offline ROLE STAGE SCENARIO is accepted. No connection configuration
or application imports are accepted from the command line or environment.
"""
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace

from cron_entry import entry

# SHA-256 of the sorted {relative_path: sha256} for the complete staged ai/
# tree, after application of the candidate patches. Reject other releases.
DIGESTS = {
    "daily": "fb38b16cd5ed05718a4fa33d75f2513029e9ed587fccb92f1ce6d4eb3c7e0109",
    "push": "5daaa754ee73f36745c3cd1af7f7f01855cd8cfce0b02873501c436e44de6063",
}
CASES = {"push": {"ok", "settings_error", "delivery_error", "receipt_error"},
         "daily": {"ok", "ordinary", "queue_error", "map_error", "unknown"}}
CANARY = "SYNTHETIC_PRIVATE_9c20"


def _check_stage(root, role):
    paths = {}
    for path in (root / "ai").rglob("*"):
        if path.is_symlink():
            raise ValueError
        if path.is_file():
            paths[path.relative_to(root).as_posix()] = sha256(path.read_bytes()).hexdigest()
    digest = sha256(json.dumps(paths, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    if digest != DIGESTS[role]:
        raise ValueError


def _push(case):
    import api_cron_distribution as push
    import report_distribution_settings_store as settings

    async def candidates(self, *, limit):
        if limit != 1800:  # Six candidates per bundle, batch limit 300.
            raise ValueError
        return [dict(user_id=CANARY + suffix, distribution_key="2026-11-01",
                     report_family="fixture_eligible") for suffix in ("off", "on")]

    async def preferences(*args, **kwargs):
        if case == "settings_error":
            raise TimeoutError(CANARY)
        rows = [dict(user_id=CANARY + suffix, notification_enabled=enabled,
                     timezone_name="Asia/Tokyo", delivery_time_local="00:00")
                for suffix, enabled in [("off", False), ("on", True)]]
        return SimpleNamespace(status_code=200, headers={"content-range": "0-1/2"}, json=lambda: rows)

    async def tokens(users):
        if users != [CANARY + "on"]:
            raise ValueError
        return {users[0]: CANARY}

    async def send(**kwargs):
        if case == "delivery_error":
            raise TimeoutError(CANARY)
        return {"status": "sent", "private": CANARY}

    async def mark(self, **kwargs):
        if case == "receipt_error" and kwargs["payload"]["send_status"] == "sent":
            raise TimeoutError(CANARY)

    settings.ensure_supabase_config = lambda: None
    settings.sb_get = preferences
    push.ReportDistributionPushStore.list_pending_candidates = candidates
    push.ReportDistributionPushStore.mark_bundle_delivered = mark
    push._fetch_push_tokens_for_users = tokens
    push._send_fcm_push = send


def _daily(app, case):
    import analysis_cumulative_service as maps

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            # 2026-11-01 is the first day of a month and a Sunday in Tokyo.
            day = 2 if case == "ordinary" else 1
            return cls(2026, 11, day, 0, tzinfo=app.JST).astimezone(tz)

    async def active(*args, **kwargs):
        if case == "unknown":
            raise RuntimeError(CANARY)
        return SimpleNamespace(status_code=200, json=lambda: [{"user_id": CANARY}])

    async def enqueue(**kw):
        if case == "queue_error" and kw["payload"]["scope"].startswith("emotion_weekly:"):
            raise RuntimeError(CANARY)

    async def capture(name, payload):
        if name != "analysis_cumulative_capture_saved_month":
            raise ValueError
        return None if case == "map_error" else 1

    app.datetime = Clock
    app._sb_get = active
    app.enqueue_job = enqueue
    maps._rpc = capture


def _isolated(role, source, case):
    # entry has already muted fd 1/2, cleared credentials and denied networking.
    root = Path(source).resolve()
    _check_stage(root, role)
    os.chdir(root)
    sys.path.insert(0, str(root / "ai/services/ai_inference"))
    sys.dont_write_bytecode = True
    import app
    if role == "push":
        _push(case)
    else:
        _daily(app, case)
    return app


def main(args):
    if len(args) != 4 or args[0] != "--verify-offline" or args[3] not in CASES.get(args[1], ()):
        return entry([])
    _, role, source, case = args
    return entry([role], load_fixture=lambda: _isolated(role, source, case))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
