"""Offline, process-only launcher prototype for two pinned Emlis cron jobs.

The CLI cannot import a live app. Tests inject synthetic adapters into entry()
in a new process. No automatic retry is safe, including for nonzero exits.
0 = counts consistent, 1 = partial failure, 2 = unknown result, 64 = disabled.
"""
import asyncio
import json
import os
import sys


def _count(value, upper=2**31 - 1):
    if type(value) is not int or not 0 <= value <= upper:
        raise ValueError
    return value


async def _push(app):
    # Same request as report_distribution_push 300 at 72f867ef. Never
    # call the legacy CLI: its stdout includes per-user lists and errors.
    body = app.ReportDistributionPushBatchRequest(limit=300, dry_run=False)
    result = await app.run_report_distribution_push_once(body=body)
    raw = app._model_to_jsonable(result)
    if raw["status"] != "ok":
        raise ValueError
    n = _count(raw["processed"], 300)
    counts = {k: _count(raw[k], n) for k in ("sent", "skipped", "errors")}
    if _count(raw["bundles"], 300) != n or counts["sent"] + counts["skipped"] > n:
        raise ValueError
    # A skipped bundle can also fail during the delivery-state write.
    if sum(counts.values()) < n or counts["sent"] + counts["errors"] > n:
        raise ValueError
    return bool(counts["errors"]), {"processed": n, **counts}


async def _daily(app):
    # 599b1537 returns at most 100 error samples. Derive the number of
    # missing enqueues from the due scopes, never from just the sample list.
    raw = await app._run_rollover_once()
    plan, maps = raw["rollover"], raw["self_structure_monthly"]
    if raw["status"] != "ok" or not plan["daily_scope"] or type(raw["errors"]) is not list:
        raise ValueError
    active = _count(raw["active_users"])
    missed = 0
    counts = {"active_users": active}
    for key in ("daily", "weekly", "monthly"):
        scope = plan[key + "_scope"]
        if scope is not None and (type(scope) is not str or not scope.strip()):
            raise ValueError
        due = active if scope else 0
        counts[key] = _count(raw["enqueued"][key], due)
        missed += due - counts[key]
    monthly = bool(plan["monthly_scope"])
    if (plan["self_structure_monthly_due"] is not monthly or maps["due"] is not monthly
            or len(raw["errors"]) != min(100, missed)):
        raise ValueError
    if maps["status"] not in (("ok", "failed") if monthly else ("not_due",)):
        raise ValueError
    if maps["status"] == "ok":
        counts["maps_captured"] = _count(maps["captured"])
    counts["enqueue_errors"] = missed
    counts["map_failure"] = int(maps["status"] == "failed")
    return bool(missed or counts["map_failure"]), counts


def entry(argv, *, load_fixture=None):
    """Use only in a fresh test subprocess. File descriptors stay muted until exit."""
    if argv not in (["push"], ["daily"]) or load_fixture is None:
        print('{"outcome":"disabled"}')
        return 64

    # Mute *before* loading any app code. This covers logging, os.write,
    # tracebacks, buffered writes, and delayed atexit handlers on fd 1/2.
    report_fd = os.dup(1)
    with open(os.devnull, "wb") as sink:
        os.dup2(sink.fileno(), 1)
        os.dup2(sink.fileno(), 2)
    os.environ.clear()
    os.environ.update(PYTHON_DOTENV_DISABLED="1", HOME="/nonexistent")
    attempted_io = False

    def offline(event, args):
        nonlocal attempted_io
        # urllib3 probes IPv6 at import. Deny even the loopback probe.
        if event == "socket.bind" and args[1][:2] == ("::1", 0):
            raise OSError("IPv6 loopback disabled during verification")
        if event in {"socket.connect", "socket.bind", "socket.getaddrinfo",
                     "socket.sendto", "subprocess.Popen", "os.system"}:
            attempted_io = True
            raise RuntimeError

    sys.addaudithook(offline)
    try:
        adapter = _push if argv == ["push"] else _daily
        partial, counts = asyncio.run(adapter(load_fixture()))
        if attempted_io:
            raise RuntimeError
        code = int(partial)
        report = {"outcome": "partial_review" if partial else "complete", **counts}
    except BaseException:
        # A lost receipt does not establish whether a job already sent a
        # notification or wrote a snapshot. Require reconciliation.
        code, report = 2, {"outcome": "unknown_review"}
    try:
        os.write(report_fd, (json.dumps(report, separators=(",", ":")) + "\n").encode())
    finally:
        os.close(report_fd)
    return code


if __name__ == "__main__":
    raise SystemExit(entry(sys.argv[1:]))
