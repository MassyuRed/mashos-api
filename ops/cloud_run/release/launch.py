"""Entrypoint for an immutable Emlis image. No caller-provided command."""
import asyncio
import json
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent
APP = ROOT / "ai/services/ai_inference"
HOST_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
ORIGIN = re.compile(rf"https://({HOST_LABEL}(?:\.{HOST_LABEL})+)(?::([1-9][0-9]{{0,4}}))?")


def https_origin(url):
    match = ORIGIN.fullmatch(url)
    return bool(match and match[1] != "onrender.com" and not match[1].endswith(".onrender.com")
                and not match[1].split(".")[-1].isnumeric()
                and (not match[2] or (int(match[2]) <= 65535 and match[2] != "443")))


def configured(role, env):
    if (not https_origin(env.get("SUPABASE_URL", "").removesuffix("/"))
            or not env.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()):
        return False
    if role != "api":
        return role in {"worker", "daily", "push"}
    port = env.get("PORT", "")
    mode = env.get("COCOLON_EMLIS_THREAD_MODE")
    return bool(re.fullmatch(r"[1-9][0-9]{0,4}", port) and int(port) <= 65535
                and all(https_origin(v.strip()) for v in env.get("MYMODEL_CORS_ORIGINS", "").split(","))
                and https_origin(env.get("COCOLON_IAP_PUBLIC_API_BASE_URL", "").removesuffix("/"))
                and (mode == "read_only" or (mode == "active" and
                     env.get("COCOLON_EMLIS_THREAD_RELEASE_APPROVED") == "true")))


def run_schedule(role):
    # The legacy CLI prints the entire result. Keep app logs, tracebacks and
    # delayed writes away from Cloud Logging, and emit only validated counts.
    report_fd = os.dup(1)
    with open(os.devnull, "wb") as sink:
        os.dup2(sink.fileno(), 1)
        os.dup2(sink.fileno(), 2)
    try:
        from schedule import execute
        sys.path.insert(0, str(APP))
        import app
        partial, counts = asyncio.run(execute(app))
        code = int(partial)
        report = {"outcome": "partial_review" if partial else "complete", **counts}
    except BaseException:
        code, report = 2, {"outcome": "unknown_review"}
    try:
        os.write(report_fd, (json.dumps({"role": role, **report}) + "\n").encode())
    finally:
        os.close(report_fd)
    return code


def main(argv):
    if len(argv) != 1:
        return 64
    role = argv[0]
    record = json.loads((ROOT / "manifest.json").read_bytes())
    if (record["role"] != role or record["candidate_patches"] != {}
            or record["runtime_argv"] != ["python", "-B", "launch.py", role]
            or not configured(role, os.environ)):
        print("Emlis release role or runtime settings invalid", file=sys.stderr)
        return 78
    os.chdir(ROOT)
    if role in {"push", "daily"}:
        return run_schedule(role)
    # exec keeps SIGTERM delivery and exit status attached to the actual worker.
    script = "start_api.py" if role == "api" else str(APP / "astor_worker.py")
    os.execv(sys.executable, [sys.executable, "-B", script])


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
