"""The same checkout must support API registration and worker delivery."""
import asyncio
import base64
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec


OWNER = "00000000-0000-4000-8000-000000000001"
EVENT = "00000000-0000-4000-8000-000000000002"


def test_api_registers_for_authenticated_owner_only(client, monkeypatch):
    import api_web_push as api
    import health_consent_guard as consent
    import health_consent_middleware as gate
    from web_push import subscription_args

    config = SimpleNamespace(key_id="trial-key", public_key="trial-key")
    monkeypatch.setattr(api, "_fetch_auth_user", AsyncMock(return_value={"id": OWNER}))
    monkeypatch.setattr(api, "web_push_config", lambda: config)
    verified = AsyncMock(return_value=OWNER)
    receipt = AsyncMock(return_value=httpx.Response(200, json={"granted": True, "version": "v1", "revision": 1}))
    monkeypatch.setattr(gate, "resolve_user_id_verified_fresh", verified)
    monkeypatch.setattr(consent, "sb_post_rpc", receipt)
    rpc = AsyncMock(return_value={"registered": True})
    monkeypatch.setattr(api, "web_push_rpc", rpc)

    def encode(data):
        return base64.urlsafe_b64encode(data).decode().rstrip("=")

    point = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    subscription = {
        "endpoint": "https://web.push.apple.com/opaque-notice-test-only",
        "keys": {"p256dh": encode(point), "auth": encode(bytes(16))},
    }
    path = "/account/web-push/subscriptions"
    payload = {"subscription": subscription, "owner": EVENT}
    assert client.post(path, json=payload).status_code == 401
    rpc.assert_not_awaited()
    receipt.assert_not_awaited()
    response = client.post(path, headers={"Authorization": "Bearer synthetic"}, json=payload)
    receipt.assert_awaited_once_with("emlis_server_health_consent", {"p_user_id": OWNER}, timeout=8.0)
    assert response.status_code == 200 and response.json() == {"registered": True}
    rpc.assert_awaited_once_with("web_push_register_subscription",
        {**subscription_args(subscription), "p_owner": OWNER, "p_key_id": "trial-key"})


@pytest.mark.parametrize("profile, enabled", [("notification", True), ("all", True), ("analysis", False)])
def test_worker_routes_the_registered_transport(monkeypatch, profile, enabled):
    import astor_worker as worker
    from astor_job_types import PUSH_JOB_TYPES, WEB_PUSH_JOB_TYPE

    monkeypatch.delenv("ASTOR_WORKER_JOB_TYPES", raising=False)
    monkeypatch.setenv("ASTOR_WORKER_PROFILE", profile)
    assert WEB_PUSH_JOB_TYPE in PUSH_JOB_TYPES
    job_types = worker._resolve_worker_job_types()
    assert (WEB_PUSH_JOB_TYPE in job_types) is enabled
    assert ("send_fcm_push_v1" in job_types) is enabled


@pytest.mark.parametrize("outcome", ["sent", "updated", "retry", "exhausted"])
def test_web_delivery_keeps_the_original_claim_on_success_or_failure(monkeypatch, outcome):
    import astor_job_queue as queue
    import astor_worker as worker
    from astor_job_types import WEB_PUSH_JOB_TYPE

    stamp = "2026-12-14T00:00:00Z"
    job = queue.AstorJob(
        job_key="web-push-test", job_type=WEB_PUSH_JOB_TYPE, user_id=OWNER,
        worker_id="test-worker", attempts=1, max_attempts=1 if outcome == "exhausted" else 3,
        payload={"event_id": EVENT}, status="running", priority=1,
        run_after=stamp, started_at=stamp, updated_at=stamp,
    )
    monkeypatch.setenv("ASTOR_WORKER_ID", job.worker_id)
    monkeypatch.setenv("ASTOR_WORKER_JOB_TYPES", WEB_PUSH_JOB_TYPE)
    monkeypatch.setattr(worker, "_run_worker_maintenance", AsyncMock())
    monkeypatch.setattr(queue, "ensure_supabase_config", lambda: None)
    deliver = AsyncMock(return_value={"status": "settled"})
    if outcome in ("retry", "exhausted"):
        deliver.side_effect = RuntimeError("provider timeout")
    monkeypatch.setattr(worker, "deliver_web_push_job", deliver)

    writes = []
    async def patch(path, *, params, json, **kwargs):
        writes.append((params, json))
        # The original revision no longer matches after another enqueue.
        rows = [] if outcome == "updated" else [{"job_key": job.job_key}]
        return httpx.Response(200, json=rows)
    monkeypatch.setattr(queue, "sb_patch", patch)

    async def drive():
        stop = asyncio.Event()

        async def claim(**kwargs):
            stop.set()
            return job

        async def fetch(*, job_types):
            assert WEB_PUSH_JOB_TYPE in job_types
            return job

        monkeypatch.setattr(worker, "fetch_next_queued_job", fetch)
        monkeypatch.setattr(worker, "claim_job", claim)
        await worker._aggregate_loop(stop)

    asyncio.run(drive())
    deliver.assert_awaited_once_with(OWNER, job.payload)
    for params, _ in writes:
        assert params["job_type"] == "eq." + WEB_PUSH_JOB_TYPE
        assert params["worker_id"] == "eq.test-worker"
        assert params["user_id"] == "eq." + OWNER
        assert params["attempts"] == "eq.1"
        assert params["started_at"] == "eq." + stamp
        assert params["status"] == "eq.running"
    assert writes[0][0]["updated_at"] == "eq." + stamp
    if outcome == "updated":
        assert writes[-1][0]["updated_at"] == "neq." + stamp
        assert writes[-1][1]["attempts"] == 0
    assert writes[-1][1]["status"] == {
        "sent": "done", "updated": "queued", "retry": "queued", "exhausted": "failed",
    }[outcome]


def test_status_and_worker_share_all_profiles_and_preserve_manual_recovery(monkeypatch):
    import runpy
    from pathlib import Path
    import astor_worker as worker
    import astor_job_queue as queue
    from astor_job_types import JOB_TYPE_PROFILES, WEB_PUSH_JOB_TYPE

    monkeypatch.delenv("ASTOR_WORKER_JOB_TYPES", raising=False)
    recover = AsyncMock(return_value=0)
    stats = AsyncMock(return_value={})
    monkeypatch.setattr(queue, "fetch_queue_stats", stats)
    monkeypatch.setattr(queue, "requeue_stale_running_jobs", recover)
    status = runpy.run_path(str(Path(__file__).resolve().parents[3] / "scripts/astor_worker_status.py"))
    for profile in JOB_TYPE_PROFILES:
        monkeypatch.setenv("ASTOR_WORKER_PROFILE", profile)
        assert status["_parse_job_types"](None, profile) == worker._resolve_worker_job_types()

    args = SimpleNamespace(worker_id="fixture", job_types=None, profile="notification", requeue_stale=True,
        stale_running_seconds=900, requeue_limit=25, limit=100, json=True, fail_on_pressure=False)
    asyncio.run(status["_main_async"](args))
    assert recover.await_args.kwargs["job_types"] == ["send_fcm_push_v1"]
    assert WEB_PUSH_JOB_TYPE in stats.await_args.kwargs["job_types"]
    args.job_types = WEB_PUSH_JOB_TYPE
    asyncio.run(status["_main_async"](args))
    assert recover.await_args.kwargs["job_types"] == [WEB_PUSH_JOB_TYPE]
