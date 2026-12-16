"""Staging only. Verify in a disposable child. Never run the application server or dispatcher."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
# Explicitly exclude unpatched sources, partial candidates and the recovery API.
PATCHES = {
    "api": {"no_local_data.patch", "submit_logging.patch", "initial_job_runtime.patch",
            "atomic_save.patch", "cors_candidate.patch"},
    "worker": {"no_local_data.patch", "submit_logging.patch", "initial_job_runtime.patch",
               "initial_worker_loop.patch", "emotion_notification.patch"},
    "push": {"no_local_data.patch", "push_settings.patch"},
    "daily": {"no_local_data.patch"},
}


async def health(scope, receive, send):
    # Uvicorn has no lifespan or WebSocket support enabled for this probe.
    ok = (scope["type"] == "http" and scope["method"] == "GET"
          and scope["path"] == "/healthz" and scope.get("raw_path", b"/healthz") == b"/healthz"
          and not scope.get("query_string"))
    body = b'{"status":"ok"}' if ok else b""
    await send({"type": "http.response.start", "status": 200 if ok else 404,
                "headers": [(b"content-type", b"application/json"), (b"cache-control", b"no-store"),
                            (b"content-length", str(len(body)).encode("ascii"))]})
    await send({"type": "http.response.body", "body": body})


def main():
    try:
        record = json.loads((ROOT / "manifest.json").read_bytes())
        role, patches = record["role"], record["candidate_patches"]
        if (record["runtime_argv"] is not None or not isinstance(patches, dict)
                or patches.keys() != PATCHES[role]
                or not re.fullmatch("[0-9a-f]{40}", record["commit"])):
            raise ValueError
        if role == "api":
            port = os.environ["PORT"]
            if not re.fullmatch("[1-9][0-9]{0,4}", port) or int(port) > 65535:
                raise ValueError
        # verify.py installs a process-wide socket audit hook. Never weaken
        # that hook to allow the probe server to bind in the same process.
        result = subprocess.run(
            [sys.executable, "-B", "verify.py"], cwd=ROOT, check=True, timeout=120,
            env={"PYTHON_DOTENV_DISABLED": "1"}, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )
        expected = f"{role} {record['commit']} offline startup OK".encode("ascii")
        if result.stdout.splitlines()[-1:] != [expected]:
            raise ValueError
    except (KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError):
        raise SystemExit("Sandbox startup failed") from None

    if role == "api":
        import uvicorn

        uvicorn.run(health, host="0.0.0.0", port=int(port), workers=1, lifespan="off", ws="none",
                    proxy_headers=False, access_log=False, log_config=None, log_level="critical",
                    server_header=False)


if __name__ == "__main__":
    main()
