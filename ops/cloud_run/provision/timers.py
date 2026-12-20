"""Interactive first scheduling and reversible pause. Never invoke, resume or delete a job."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import fcntl
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import runpy
import sys
import time
from types import SimpleNamespace
from urllib.error import HTTPError

X = runpy.run_path(str(Path(__file__).with_name("api_access.py")))
A, P, require = X["A"], X["P"], X["require"]
S = A["S"]
JOBS = S["JOBS"]
ACL = ":getIamPolicy?options.requestedPolicyVersion=3"


def scheduler(project, role):
    return S["SCHED"] + S["definition"](project, role)["name"].removeprefix("projects/")


def inventory(query, project, number=None):
    base = S["SCHED"] + project + "/locations"
    regions = S["regions_for"](query, project, number)
    names = {S["definition"](project, r)["name"]: r for r in JOBS}

    def scan(region):
        page = query(base + "/" + region + "/jobs?pageSize=3")
        rows = page.get("jobs", [])
        require(not page.get("nextPageToken") and not page.get("unreachable") and isinstance(rows, list)
                and (not rows or region == P["REGION"]), "timer-inventory")
        found = {}
        for row in rows:
            role = names.get(row.get("name"))
            require(role and role not in found, "timer-inventory")
            state = row["state"]
            S["check_schedule"](project, role, row, state=state)
            job = query(scheduler(project, role))
            S["check_schedule"](project, role, job, state=state)
            found[role] = job
        return found

    with ThreadPoolExecutor(max_workers=4) as pool:
        return {key: job for group in pool.map(scan, regions) for key, job in group.items()}


def permissions(query, cfg, role):
    project = cfg["project"]
    endpoint = A["endpoint"](cfg, role)
    doc = query(endpoint)
    name = endpoint.removeprefix(P["RUN"])
    require(doc["name"] in (name, name.replace(project, cfg["number"], 1)) and doc.get("uid")
            and not doc.get("deleteTime") and doc["labels"].get("emlis") == "production"
            and doc["labels"].get("emlis-role") == role, "timer-identity")
    policy = query(endpoint + ACL)
    deploy = {"role": f"projects/{project}/roles/EmlisReleaseJob",
              "members": [f"serviceAccount:emlis-deployer@{project}.iam.gserviceaccount.com"]}
    trigger = {"role": S["INVOKER"], "members": ["serviceAccount:" + S["account"](project, role)]}
    rules = policy.get("bindings")
    require(policy.get("etag") and rules in ([deploy], [deploy, trigger], [trigger, deploy]), "timer-grants")
    return doc, policy, deploy, trigger in rules


def snapshot(query, cfg, *, report=False):
    jobs = inventory(query, cfg["project"], cfg["number"])
    result = {}
    for role in JOBS:
        job = jobs.get(role)
        doc, policy, _, granted = permissions(query, cfg, role)
        state = job["state"] if job else "ABSENT"
        result[role] = (state, doc["uid"], policy["etag"], granted)
        if report:
            settled = "unchecked"
            try:
                S["settled_job"](query, A["endpoint"](cfg, role), cfg, role, doc)
                if job:
                    S["check_attempt"](role, job, doc)
                settled = "matched" if doc.get("executionCount") and job else "no-pair"
            except SystemExit:
                settled = "review"
            print("Emlis-TIMER", role, state, "grant=" + str(int(granted)),
                  "runs=" + str(int(doc.get("executionCount", 0))), settled)
    return result


def closed(query, cfg):
    api = X["identity"](cfg, query(A["endpoint"](cfg, "api")))
    require(X["closed"](api) and not api.get("reconciling"), "timer-close-api-first")
    return api["uid"], api["etag"]


def once(write, read):
    # Never repeat a POST even when the connection drops after Google accepted it.
    try:
        write()
    except (OSError, ValueError, HTTPException):
        pass
    for delay in (0, 1, 2):
        if delay:
            time.sleep(delay)
        try:
            if read():
                return
        except (OSError, ValueError, HTTPException):
            continue
    raise SystemExit("Emlis-STOP timer-inspect")


def pause(query, cfg, confirm):
    project = cfg["project"]
    boundary = closed(query, cfg)
    before = snapshot(query, cfg, report=True)
    if not any(state == "ENABLED" or grant for state, _, _, grant in before.values()):
        return
    confirm()
    require(snapshot(query, cfg) == before and closed(query, cfg) == boundary, "timer-changed")
    # Stop both clocks before removing their job-scoped grants. Do not cancel
    # already started executions. A later closure checks their final outcomes.
    for role, (state, _, _, _) in before.items():
        if state != "ENABLED":
            continue
        url = scheduler(project, role)
        S["check_schedule"](project, role, query(url))
        def paused():
            job = query(url)
            if job.get("state") == "ENABLED":
                return False
            S["check_schedule"](project, role, job, state="PAUSED")
            return True
        once(lambda: query(url + ":pause", method="POST"), paused)

    expected = {r: ("PAUSED" if state == "ENABLED" else state, uid, tag, grant)
                for r, (state, uid, tag, grant) in before.items()}
    for role, (_, uid, tag, grant) in before.items():
        if not grant:
            continue
        require(snapshot(query, cfg) == expected and closed(query, cfg) == boundary, "timer-changed")
        doc, policy, deploy, granted = permissions(query, cfg, role)
        require(granted and doc["uid"] == uid and policy["etag"] == tag, "timer-changed")
        body = {"policy": dict(policy, bindings=[deploy]), "updateMask": "bindings,etag"}
        url = A["endpoint"](cfg, role)
        def revoked():
            current, applied, _, present = permissions(query, cfg, role)
            require(current["uid"] == uid, "timer-changed")
            if present:
                return False
            require(applied["etag"] != tag, "timer-etag")
            expected[role] = (expected[role][0], uid, applied["etag"], False)
            return True
        once(lambda: query(url + ":setIamPolicy", body), revoked)
    require(snapshot(query, cfg, report=True) == expected and closed(query, cfg) == boundary, "timer-changed")


def proposal(cfg, images, role, last_text, raw, moment):
    source, _, period = JOBS[role]
    last = S["stamp"](last_text)
    if role == "daily":
        first = last + period
    else:
        first = moment.replace(minute=moment.minute // 5 * 5, second=0, microsecond=0) + period
    ack = dict(version=S["VERSION"], project=cfg["project"], number=cfg["number"], role=role,
               images=images, render_service=source, render_state="suspended", reconciled=True,
               duplicate_handling_verified=True, approved=True, approved_at=moment.isoformat(timespec="seconds"),
               last_render_slot=last_text, first_google_slot=first.isoformat())
    # A gap needs real aggregate values from the read-only query. Do not
    # move the old window or fill missing evidence with zeroes.
    if role == "push" and first > last + period:
        require(raw and len(raw) <= 1024, "timer-snapshot-required")
        snap = json.loads(raw, object_pairs_hook=P["unique"])
        require(isinstance(snap, dict), "timer-snapshot")
        ack["pause_review"] = dict(missed_slots=(first-last)//period - 1,
            carry_bundles=snap.get("pending_bundles"), render_unconfirmed=0, snapshot=snap)
    else:
        require(not raw, "timer-unexpected-snapshot")
    S["window"](cfg, images, role, ack, moment)
    return ack


def decide(word):
    require(input("全項目を確認し、この操作だけを承認する場合は " + word + " と入力してください。\n").strip()
            == word, "cancelled")


def approve_pause():
    print("東京に登録した通知・日次の定時起動を一時停止し、各処理の起動専用権限だけを外します。")
    print("実行中の処理は止めません。旧側は再開しません。別の更新がないことを確認してください。")
    decide("pause")


def connect_timer(cfg):
    # Same retry policy as private handoff. GET and getIamPolicy only.
    # Preserve the optional GET and error contract expected by schedules.
    remote = A["connect"](cfg)

    def query(url, body=None, optional=False):
        try:
            return remote(url, body)
        except HTTPError as exc:
            exc.close()
            if optional and body is None and exc.code == 404:
                return None
            raise SystemExit("Emlis-STOP HTTP-" + str(exc.code)) from None
    return query


def existing_daily(query, cfg, images, first):
    project = cfg["project"]
    job = query(scheduler(project, "daily"), optional=True)
    if job is None:
        # activate() still requires two independent all-region inventories.
        return False
    S["check_schedule"](project, "daily", job, first)
    jobs = inventory(query, project, cfg["number"])
    require(set(jobs) == {"push", "daily"} and jobs["push"]["state"] == "ENABLED", "timer-inventory")
    S["check_schedule"](project, "daily", jobs["daily"], first)
    doc, _, _, granted = permissions(query, cfg, "daily")
    require(granted, "daily-grant")
    S["check_account"](query, project, "daily")
    P["check_state"]("daily", P["plan"](cfg, images)["daily"], doc)
    S["check_attempt"]("daily", job, doc)
    return True


def start(cfg, images, role, last, raw, *, decide=decide):
    begun = S["now"]()
    draft = proposal(cfg, images, role, last, raw, begun)
    if role == "daily":
        first = S["stamp"](draft["first_google_slot"])
        if existing_daily(connect_timer(cfg), cfg, images, first):
            print("Emlis-SCHEDULE-READY daily", first.isoformat(), "existing")
            return
        print("Emlis-TIMER daily ABSENT")
    gap = draft.get("pause_review")
    print("東京で開始する処理", "5分ごとの通知" if role == "push" else "毎日0時の集計")
    print("Render最終枠", last, "東京初回", draft["first_google_slot"])
    if gap:
        print("途中の空白枠", gap["missed_slots"], "引継ぎ候補", gap["carry_bundles"])
    print("起動専用の権限を設定します。利用料が発生し、実際の通知または集計を開始します。")
    print("旧担当の停止と最終処理完了、結果不明0件、未処理の照合、重複防止の検証を確認してください。")
    decide(role)
    # The consent applies only to the shown slot, never to a later one.
    moment = S["now"]()
    require(timedelta(0) <= moment - begun <= timedelta(minutes=15), "timer-expired")
    draft["approved_at"] = moment.isoformat(timespec="seconds")
    S["window"](cfg, images, role, draft, moment)
    if role == "daily":
        # Avoid racing the first seconds of the five-minute sibling.
        offset = moment.minute % 5 * 60 + moment.second
        if offset < 65 or offset >= 225:
            delay = (65 - offset) % 300
            print("通知処理との重なりを避けるため、次の確認まで", delay, "秒待ちます。")
            time.sleep(delay)
            S["window"](cfg, images, role, draft, S["now"]())
    query = connect_timer(cfg)
    state, _, (api, *_) = X["G"]["inspect"](query, cfg)
    require(state == "enabled" and api["ingress"] == X["EXTERNAL"]
            and api.get("invokerIamDisabled") is True and not api.get("defaultUriDisabled"), "timer-api")
    url = A["endpoint"](cfg, "api")

    def checked(resource, *args, **kwargs):
        doc = query(resource, *args, **kwargs)
        if resource == url:
            require((doc["uid"], doc["etag"]) == (api["uid"], api["etag"])
                    and not doc.get("iapEnabled"), "timer-api-changed")
        return doc

    first = S["activate"](cfg, images, role, draft, checked)
    print("Emlis-SCHEDULE-READY", role, first.isoformat())


def run(images, args):
    require(sys.stdin.isatty() and sys.stdout.isatty(), "private-terminal")
    action = args[0] if args else ""
    require((action in ("inspect", "pause") and len(args) == 1)
            or (action in JOBS and (len(args) == 3 or (action == "push" and len(args) == 4))),
            "timer-options")
    cfg = X["G"]["target"]()
    if action == "inspect":
        snapshot(A["connect"](cfg), cfg, report=True)
        return
    folder = Path.home() / ".emlis-production"
    require(folder.resolve() == folder and folder.stat().st_uid == os.getuid()
            and folder.stat().st_mode & 0o077 == 0, "private-directory")
    lock = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Emlis-STOP handoff-running") from None
        if action == "pause":
            pause(A["connect"](cfg), cfg, approve_pause)
            print("Emlis-TIMERS-OFF")
            return
        flags = SimpleNamespace(initial_concurrency=8, cors_origins=args[1], google_audience="endpoint")
        refs = X["checked_refs"](cfg, flags)
        start(refs, images, action, args[2], args[3] if len(args) == 4 else None)
    finally:
        os.close(lock)
