"""Offline startup inspection. Never consume a queue, send notifications or bind a port."""
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import ssl
import sys
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
APP = ROOT / "ai/services/ai_inference"


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


def check_files(record):
    for name, expected in record["sha256"].items():
        p = ROOT / name
        check(ROOT in p.resolve().parents and not p.is_symlink(), "Unsafe path")
        check(sha256(p.read_bytes()).hexdigest() == expected, "Staged content mismatch")
    check(not (ROOT / "ai/.env").exists() and not (ROOT / "ai/data/raw").exists(),
          "Unexpected local data")
    check(ZoneInfo("Asia/Tokyo").key == "Asia/Tokyo", "Time zone data missing")
    check(ssl.create_default_context().cert_store_stats()["x509_ca"] > 0, "CA bundle missing")


async def check_api():
    import httpx
    from start_api import build_app

    app = build_app()
    from piece_v2_runtime_control import piece_feature_flags_for_app

    enabled = {key for key, value in piece_feature_flags_for_app(app).items() if value}
    check(enabled == {f"piece_v2_{op}_enabled" for op in (
        "preview", "save", "owner_read", "export", "delete")}, "Unexpected Piece flags")
    check(app.state.piece_preview_runtime == {
        "ttl_seconds": 600, "renderer_version": "piece.rn_bitmap_renderer.ios.v1"},
        "Unexpected preview configuration")
    routes = {getattr(r, "path", None) for r in app.routes}
    check({"/emotion/submit", "/emotion/piece/preview", "/emotion/piece/save",
           "/subscription/web/webhook", "/emlis/threads/by-input/{emotion_id}"} <= routes,
          "Required application routes missing")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test",
                                 trust_env=False) as client:
        health = await client.get("/healthz")
        check(health.status_code == 200 and health.json()["status"] == "ok", "Health failed")
        private = await client.get("/emotion/piece/history")
        check(private.status_code == 401, "Owner history must require authentication")


def main():
    os.environ.clear()
    os.environ.update(PYTHON_DOTENV_DISABLED="1", HOME="/nonexistent")
    blocked = []

    def audit(event, args):
        # urllib3 checks IPv6 by binding ::1 port 0 during import. Refuse
        # even this probe without treating it as an outbound request.
        if event == "socket.bind" and args[1][:2] == ("::1", 0):
            raise OSError("IPv6 loopback disabled during verification")
        if event in {"socket.connect", "socket.getaddrinfo", "socket.bind", "socket.sendto"}:
            blocked.append(event)
            raise RuntimeError("External I/O is disabled")

    sys.addaudithook(audit)
    record = json.loads((ROOT / "manifest.json").read_text())
    check_files(record)
    os.chdir(ROOT)
    sys.path.insert(0, str(APP))
    role = record["role"]
    if record["candidate_patches"]:
        check(record["runtime_argv"] is None, "Unexpected candidate launch command")
        rollback = "rollback_key_guard.patch" in record["candidate_patches"]
        if rollback:
            check(role == "api" and set(record["candidate_patches"]) == {
                "rollback_key_guard.patch", "no_local_data.patch", "submit_logging.patch",
                "cors_candidate.patch"} and not (APP / "initial_submission.py").exists(),
                "Mixed rollback and forward API")
        if role in {"api", "worker"} and not rollback:
            from emlis_thread_service import EmlisThreadService
            from emlis_thread_store import EmlisThreadStore
            check(callable(EmlisThreadService.run_initial_job) and
                  callable(EmlisThreadStore.for_initial_job), "Missing initial job support")
        if role == "api" and not rollback:
            import initial_submission
            check(callable(initial_submission.reserve_initial) and
                  asyncio.iscoroutinefunction(initial_submission.save_with_initial),
                  "Missing initial submission candidate")
        if role == "worker":
            import initial_worker
            import post_save
            import aggregate_effects
            import emotion_notification
            import pattern_effects
            check(all(asyncio.iscoroutinefunction(fn) for fn in (
                post_save.poll, aggregate_effects.queue_aggregate,
                emotion_notification.queue_notification, pattern_effects.process_pattern)),
                "Missing post-save handlers")
            check(asyncio.iscoroutinefunction(initial_worker.process_one) and
                  asyncio.iscoroutinefunction(initial_worker.supervise), "Missing worker candidate")
    if role == "api":
        asyncio.run(check_api())
    elif role == "worker":
        import astor_worker
        check(callable(astor_worker.main), "Missing worker entry point")
    elif role in {"daily", "push"}:
        import app
        method = "_run_rollover_cli" if role == "daily" else "_run_report_distribution_push_cli"
        check(callable(getattr(app, method)), "Missing job entry point")
    else:
        raise ValueError("Unknown role")
    check(not blocked, "Unexpected network attempt")
    check(not (ROOT / "ai/data/raw").exists(), "Local raw data created")
    print(role, record["commit"], "offline startup OK")


if __name__ == "__main__":
    main()
