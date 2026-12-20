"""One-time Tokyo cutover. Default: validate offline. Creates exactly one schedule per approval."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from http.client import HTTPException
import json
from pathlib import Path
import re
import runpy
import subprocess
import time
from urllib.parse import quote

P = runpy.run_path(str(Path(__file__).with_name("create.py")))
R = runpy.run_path(str(Path(__file__).resolve().parent.parent / "deploy" / "rollout.py"))
require, REGION = P["require"], P["REGION"]
JST = timezone(timedelta(hours=9))
JOBS = {"push": ("report-distribution-push", "*/5 * * * *", timedelta(minutes=5)),
        "daily": ("daily-rollover", "0 0 * * *", timedelta(days=1))}
VERSION = "emlis-schedule-cutover-v1"
SCHED = "https://cloudscheduler.googleapis.com/v1/projects/"
IAM = "https://iam.googleapis.com/v1/projects/"
SCOPE = "https://www.googleapis.com/auth/cloud-platform"
AGENT = "roles/cloudscheduler.serviceAgent"
INVOKER = "roles/run.invoker"


def now():
    return datetime.now(JST)


def stamp(value):
    require(isinstance(value, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+09:00", value), "jst-timestamp")
    return datetime.fromisoformat(value)


def window(config, images, role, ack, moment):
    name, _, period = JOBS[role]
    required = {"version": VERSION, "project": config["project"], "number": config["number"],
                "role": role, "images": images, "render_service": name, "render_state": "suspended",
                "reconciled": True, "duplicate_handling_verified": True, "approved": True}
    fields = set(required) | {"approved_at", "last_render_slot", "first_google_slot"}
    gap = role == "push" and "pause_review" in ack
    if gap:
        fields.add("pause_review")
    require(set(ack) == fields and all(type(ack[k]) is type(v) and ack[k] == v
                                       for k, v in required.items()), "approval")
    approved, last, first = (stamp(ack[k]) for k in ("approved_at", "last_render_slot", "first_google_slot"))
    require(last.second == first.second == 0 and last.minute % 5 == first.minute % 5 == 0
            and (role == "push" or last.hour == last.minute == 0)
            and last <= approved <= moment and moment - approved <= timedelta(minutes=15)
            and timedelta(seconds=60) <= first - moment <= period, "stale-or-overlapping-window")
    if not gap:
        require(first == last + period, "stale-or-overlapping-window")
        return first

    # Only the five-minute notification scan can defer work to the next slot.
    # No invented Render completion, manual replay, or skipped daily rollover.
    review = ack["pause_review"]
    require(type(review) is dict and set(review) == {"missed_slots", "carry_bundles",
            "render_unconfirmed", "snapshot"}, "push-review")
    missed = review["missed_slots"]
    require(type(missed) is int and missed > 0 and (first-last) == (missed+1)*period,
            "push-slot-count")
    snap = review["snapshot"]
    counts = {"pending_bundles", "prior_delivery", "invalid_bundles", "tokyo_slots", "tokyo_permits"}
    require(type(snap) is dict and snap.get("rls_filtered") is False, "push-visibility")
    require(set(snap) == counts | {"checked_at", "rls_filtered"}
            and all(type(snap[k]) is int and snap[k] >= 0 for k in counts)
            and all(snap[k] == 0 for k in counts - {"pending_bundles"})
            and type(review["render_unconfirmed"]) is int and review["render_unconfirmed"] == 0
            and type(review["carry_bundles"]) is int and review["carry_bundles"] == snap["pending_bundles"],
            "push-unresolved")
    require(first - period <= stamp(snap["checked_at"]) <= approved, "push-review-time")
    return first


def account(project, role):
    return f"emlis-trigger-{role}@{project}.iam.gserviceaccount.com"


def definition(project, role):
    location = f"{project}/locations/{REGION}/jobs/emlis-{role}"
    return {"name": "projects/" + location, "description": VERSION + " " + role,
            "schedule": JOBS[role][1], "timeZone": "Asia/Tokyo", "attemptDeadline": "60s",
            "retryConfig": {"retryCount": 0, "maxRetryDuration": "0s"},
            "httpTarget": {"httpMethod": "POST", "uri": P["RUN"] + "projects/" + location + ":run",
                           "headers": {"Content-Type": "application/json"}, "body": "e30=",
                           "oauthToken": {"serviceAccountEmail": account(project, role), "scope": SCOPE}}}


def scheduled_minute(actual, expected):
    # The cron slot is minute-based. Cloud Scheduler can return a projected
    # dispatch a few seconds into it. Never accept an early or adjacent minute.
    return (isinstance(actual, datetime) and actual.tzinfo is not None
            and expected.tzinfo is not None and not expected.second and not expected.microsecond
            and expected <= actual < expected + timedelta(minutes=1))


def check_schedule(project, role, job, first=None, *, state="ENABLED"):
    expected = definition(project, role)
    target, retry = job["httpTarget"], job.get("retryConfig", {})
    # Scheduler inserts its own headers. HTTP header names ignore case. An
    # omitted OAuth scope has the documented cloud-platform default.
    content = [v for k, v in target.get("headers", {}).items() if k.lower() == "content-type"]
    auth = dict(target.get("oauthToken", {}))
    auth.setdefault("scope", SCOPE)
    require(state in ("ENABLED", "PAUSED") and job.get("state") == state
            and content == ["application/json"] and auth == expected["httpTarget"]["oauthToken"]
            and all(job.get(k) == expected[k] for k in ("name", "description", "schedule", "timeZone", "attemptDeadline"))
            and all(target.get(k) == expected["httpTarget"][k] for k in ("uri", "httpMethod", "body"))
            and not target.get("oidcToken") and not job.get("pubsubTarget") and not job.get("appEngineHttpTarget")
            and retry.get("retryCount", 0) == 0 and retry.get("maxRetryDuration", "0s") == "0s", "schedule-drift")
    if first:
        require(state == "ENABLED" and not job.get("lastAttemptTime")
                and job.get("status", {}) in ({}, {"code": 0})
                and scheduled_minute(datetime.fromisoformat(job["scheduleTime"].replace("Z", "+00:00")), first),
                "inspect-first-dispatch")


def check_attempt(role, job, doc):
    """Check the last dispatch against the already validated Cloud Run execution."""
    reason = role + "-dispatch"
    # google.rpc.Status.code is omitted on success in protobuf JSON. The
    # execution itself still needs positive evidence, not just an empty status.
    status = job.get("status", {})
    require(type(status) is dict and type(status.get("code", 0)) is int
            and status.get("code", 0) == 0, reason)
    if not doc.get("executionCount"):
        require(not job.get("lastAttemptTime") and not doc.get("latestCreatedExecution"), reason)
        return
    try:
        attempted = datetime.fromisoformat(job["lastAttemptTime"].replace("Z", "+00:00"))
        created = datetime.fromisoformat(doc["latestCreatedExecution"]["createTime"].replace("Z", "+00:00"))
        # The target is jobs:run, with a 60s attempt deadline. Completion of
        # the task can take longer than the HTTP request that created it.
        require(attempted.tzinfo and created.tzinfo
                and timedelta(0) <= created - attempted <= timedelta(seconds=60), reason)
    except (AttributeError, KeyError, TypeError, ValueError):
        raise SystemExit("Emlis-STOP " + reason) from None


def check_sibling_slots(role, job, timeline, moment):
    """Only for a still-enabled sibling during initial handoff, never for pause."""
    period = JOBS[role][2]
    reason = role + "-schedule-time"

    def instant(key):
        try:
            value = datetime.fromisoformat(job[key].replace("Z", "+00:00"))
            require(value.tzinfo, reason + "-" + key)
            return value
        except (KeyError, AttributeError, TypeError, ValueError):
            raise SystemExit("Emlis-STOP " + reason + "-" + key) from None

    local = moment.astimezone(JST)
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
    due = midnight + ((local - midnight) // period) * period
    require(scheduled_minute(instant("scheduleTime"), due + period), reason)
    if not timeline:
        # No attempt is expected only when this schedule is newer than the
        # most recent boundary. Never infer that from a future schedule alone.
        require(due < instant("userUpdateTime") <= moment, role + "-first-dispatch")
        return

    # The DB accepts claims only during the first 180s / hour. Require one
    # completed creation per visible slot, regardless of list pagination/order.
    span = timedelta(seconds=180 if role == "push" else 3600)
    require(due <= instant("lastAttemptTime") < due + span, role + "-last-slot")
    for index, (start, end, latest) in enumerate(sorted(timeline, reverse=True)):
        slot = due - index * period
        require(latest == (index == 0) and slot <= start < slot + span and end <= moment,
                role + "-slot-history")


def regions_for(query, project, number=None):
    # Only use the region suffix, never a returned name as the request URL.
    # Disagreement, incomplete pages or a missing Tokyo region must fail closed.
    url = SCHED + project + "/locations?pageSize=100"
    regions, tokens, suffix = set(), set(), ""
    reason = "scheduler-locations"
    while True:
        page = query(url + suffix)
        rows = page.get("locations")
        require(isinstance(rows, list) and rows and not page.get("unreachable"), reason)
        for row in rows:
            require(isinstance(row, dict), reason)
            region = row.get("locationId")
            if "name" in row:
                name = row["name"]
                require(isinstance(name, str), reason)
                path = name.split("/")
                require(len(path) == 4 and path[0] == "projects" and path[1] in (project, number)
                        and path[2] == "locations" and ("locationId" not in row or path[3] == region), reason)
                region = path[3]
            require(isinstance(region, str) and re.fullmatch("[a-z][a-z0-9-]*[0-9]", region)
                    and region not in regions, reason)
            regions.add(region)
        token = page.get("nextPageToken", "")
        require(isinstance(token, str), reason)
        if not token:
            break
        require(token not in tokens and len(tokens) < 100, reason)
        tokens.add(token)
        suffix = "&pageToken=" + quote(token, safe="")
    require(REGION in regions, reason)
    return regions


def inspect_schedules(query, project, role, number=None):
    # A scheduler in a different region can target the same Tokyo job.
    base = SCHED + project + "/locations"
    regions = regions_for(query, project, number)
    other = "daily" if role == "push" else "push"

    def inspect(region):
        result = query(base + "/" + region + "/jobs?pageSize=2")
        rows = result.get("jobs", [])
        require(not result.get("nextPageToken") and not result.get("unreachable") and len(rows) <= 1, "unexpected-schedules")
        if rows:
            require(region == REGION and rows[0]["name"] != definition(project, role)["name"],
                    "extra-or-existing-schedule")
            check_schedule(project, other, rows[0])
            return other

    with ThreadPoolExecutor(max_workers=4) as pool:
        return {r for r in pool.map(inspect, regions) if r}


def verify_active_bindings(key, unit, target):
    # The activation command only changes the two thread switches, scale,
    # CPU allocation and (optionally) the worker's bounded concurrency.
    actual, = unit["containers"]
    desired, = deepcopy(target["containers"])
    for item in desired["env"]:
        if item["name"] in P["ACTIVE"]:
            item["value"] = P["ACTIVE"][item["name"]]
    if key == "worker":
        for item in actual["env"]:
            if item["name"] == "EMLIS_INITIAL_CONCURRENCY":
                require(item.get("value") in {str(i) for i in range(2,9)}, "worker-bridge-limit")
                desired["env"].append({"name": item["name"], "value": item["value"]})
                break

    def names(rows):
        return sorted(rows, key=lambda entry: entry["name"])

    def volumes(spec):
        # The server may supply the default file permissions explicitly.
        rows = deepcopy(spec.get("volumes", []))
        for row in rows:
            secret = row["secret"]
            item, = secret["items"]
            require(secret.pop("defaultMode", 0) in (0, 0o444)
                    and item.pop("mode", 0) in (0, 0o444), key + "-file-mode")
        return names(rows)

    require(names(actual["env"]) == names(desired["env"])
            and names(actual.get("volumeMounts", [])) == names(desired.get("volumeMounts", []))
            and volumes(unit) == volumes(target), key + "-settings")


def settled_job(query, url, config, role, doc, *, timeline=None):
    """Require every run to have completed once, for sibling handoff and for rollback."""
    count = doc.get("executionCount", 0)
    require(type(count) is int and count >= 0, role + "-execution-count")
    if not count:
        require("latestCreatedExecution" not in doc, role + "-execution-count")
        return doc
    ref = doc.get("latestCreatedExecution")
    reason = role + "-execution"
    require(isinstance(ref, dict) and ref.get("completionStatus") == "EXECUTION_SUCCEEDED"
            and not ref.get("deleteTime"), reason)
    parent = url.removeprefix(P["RUN"])

    def execution_id(row):
        name = row.get("name", "")
        require(isinstance(name, str), reason)
        key, _, suffix = name.partition("/executions/")
        require(key in (parent, parent.replace(config["project"], config["number"], 1))
                and re.fullmatch("emlis-" + role + "-[a-z0-9-]+", suffix), reason)
        return suffix

    # The latest reference alone cannot exclude an overlapping earlier run.
    # Request only execution status fields, never task environment or logs.
    # A short reference is useful only if a full list row below independently
    # identifies that exact execution on this project, region and job.
    short = ref.get("name")
    latest = short if (isinstance(short, str) and
                       re.fullmatch("emlis-" + role + "-[a-z0-9-]+", short)) else execution_id(ref)
    path = (url + "/executions?pageSize=100&fields=nextPageToken,executions("
            "name,createTime,completionTime,deleteTime,reconciling,taskCount,runningCount,"
            "succeededCount,failedCount,cancelledCount,retriedCount,conditions(type,state))")
    seen, page = set(), ""
    while True:
        result = query(path + page)
        rows = result.get("executions")
        require(isinstance(rows, list) and rows and len(seen) + len(rows) <= count, reason)
        for row in rows:
            key = execution_id(row)
            require(key not in seen and not row.get("deleteTime") and not row.get("reconciling")
                    and all(type(row.get(k, 0)) is int and row.get(k, 0) == want for k, want in
                            (("taskCount", 1), ("succeededCount", 1), ("runningCount", 0),
                             ("failedCount", 0), ("cancelledCount", 0), ("retriedCount", 0)))
                    and [c.get("state") for c in row.get("conditions", []) if c.get("type") == "Completed"]
                    == ["CONDITION_SUCCEEDED"], reason)
            try:
                start, end = (datetime.fromisoformat(row[k].replace("Z", "+00:00"))
                              for k in ("createTime", "completionTime"))
                require(start.tzinfo and end.tzinfo and start <= end, reason)
            except (AttributeError, KeyError, ValueError):
                raise SystemExit("Emlis-STOP " + reason) from None
            if key == latest:
                require(all(row[k] == ref.get(k) for k in ("createTime", "completionTime")), reason)
            if timeline is not None:
                timeline.append((start, end, key == latest))
            seen.add(key)
        token = result.get("nextPageToken")
        if not token:
            break
        require(isinstance(token, str) and len(seen) < count, reason)
        page = "&pageToken=" + quote(token, safe="")
    require(len(seen) == count and latest in seen, reason)
    return {k: v for k, v in doc.items() if k not in ("executionCount", "latestCreatedExecution")}


def validate_roles(query, config, specs, role, scheduled, *, granted=False):
    project, number = config["project"], config["number"]
    siblings = {}
    prefix = P["RUN"] + f"projects/{project}/locations/{REGION}/"
    callers = {r: "serviceAccount:" + account(project, r) for r in JOBS}
    project_policy = query(P["CRM"] + "projects/" + number + ":getIamPolicy",
                           {"options": {"requestedPolicyVersion": 3}})
    P["private"](project_policy)
    agent = f"serviceAccount:service-{number}@gcp-sa-cloudscheduler.iam.gserviceaccount.com"
    require(any(b["role"] == AGENT and agent in b["members"] and not b.get("condition")
                for b in project_policy.get("bindings", [])), "scheduler-service-agent")
    require(not any(set(callers.values()).intersection(b["members"])
                    for b in project_policy.get("bindings", [])), "project-wide-invoker")
    for trigger in set(scheduled) | ({role} if granted else set()):
        check_account(query, project, trigger)
    for key, kind in P["KINDS"].items():
        url = prefix + kind + "/emlis-" + key
        doc = query(url)
        template = doc["template"]
        unit = template["template"] if key in JOBS else template
        container, = unit["containers"]
        target = specs[key]["template"]
        target = target["template"] if key in JOBS else target
        require(doc["name"] in (url[len(P["RUN"]):], url[len(P["RUN"]):].replace(project, number, 1))
                and doc["labels"].items() >= specs[key]["labels"].items()
                and unit["serviceAccount"] == target["serviceAccount"]
                and container["image"] == target["containers"][0]["image"]
                and not container.get("command") and not container.get("args")
                and doc["terminalCondition"]["state"] == "CONDITION_SUCCEEDED"
                and doc["generation"] == doc["observedGeneration"]
                and not doc.get("deleteTime") and not doc.get("reconciling"), "unexpected-" + key)
        if key in JOBS:
            # The first schedule can fire before the second is registered.
            # Preserve the no-history guard for every job not yet scheduled.
            timeline = []
            view = settled_job(query, url, config, key, doc, timeline=timeline) if key in scheduled else doc
            P["check_state"](key, specs[key], view)
            if key in scheduled:
                job = query(SCHED + definition(project, key)["name"].removeprefix("projects/"))
                check_schedule(project, key, job)
                check_attempt(key, job, doc)
                siblings[key] = (job, timeline)
        else:
            # The configured image alone does not establish traffic allocation.
            try:
                R["ready"](key, doc)
            except R["Stop"]:
                raise SystemExit("Emlis-STOP " + key + "-revision") from None
            verify_active_bindings(key, unit, target)
            scaling = doc.get("scaling", {})
            if key == "worker":
                require(scaling.get("manualInstanceCount") == 1 and
                        scaling.get("scalingMode", "MANUAL") == "MANUAL", "worker-not-running")
            else:
                require(scaling.get("scalingMode", "AUTOMATIC") == "AUTOMATIC"
                        and not scaling.get("manualInstanceCount") and not scaling.get("minInstanceCount")
                        and scaling.get("maxInstanceCount") == 1
                        and unit.get("scaling", {}).get("minInstanceCount") == 1
                        and unit["scaling"].get("maxInstanceCount") == 1
                        and not container["resources"].get("cpuIdle"), "api-not-ready")
        policy = query(url + ":getIamPolicy?options.requestedPolicyVersion=3")
        P["private"](policy)
        suffix = {"api": "Service", "worker": "Worker"}.get(key, "Job")
        deploy = {"role": f"projects/{project}/roles/EmlisRelease{suffix}",
                  "members": [f"serviceAccount:emlis-deployer@{project}.iam.gserviceaccount.com"]}
        bindings = policy.get("bindings", [])
        # A previous attempt may have granted access for this exact job but
        # stopped before the schedule was created. No other principals.
        if key in scheduled or (key == role and (granted or len(bindings) == 2)):
            trigger = {"role": INVOKER, "members": [callers[key]]}
            require(len(bindings) == 2 and trigger in bindings and deploy in bindings,
                    "existing-schedule-permissions")
        else:
            require(bindings == [deploy], key + "-iam")
    return siblings


def check_account(query, project, role):
    """Inspect an existing scheduler identity. Missing accounts are never created here."""
    addr = account(project, role)
    path = IAM + project + "/serviceAccounts/" + addr
    obj = query(path)
    require(obj["projectId"] == project and obj["email"] == addr
            and obj["displayName"] == "Emlis Production " + addr.split("@")[0]
            and not obj.get("disabled"), "trigger-identity")
    require(not query(path + "/keys?keyTypes=USER_MANAGED").get("keys")
            and not query(path + ":getIamPolicy", {"options": {"requestedPolicyVersion": 3}}).get("bindings"),
            "trigger-credential")
    return obj


def grant(query, project, role):
    addr = account(project, role)
    service_id = addr.split("@")[0]
    title = "Emlis Production " + service_id
    collection = IAM + project + "/serviceAccounts"
    path = collection + "/" + addr
    if query(path, optional=True) is None:
        query(collection, {"accountId": service_id, "serviceAccount": {"displayName": title}})
        # IAM documents eventual visibility of new accounts. Retry only reads.
        for delay in (0, 1, 2, 4, 8, 16, 32):
            if delay:
                time.sleep(delay)
            if query(path, optional=True) is not None:
                break
        else:
            raise SystemExit("Emlis-STOP trigger-visibility")
    check_account(query, project, role)
    endpoint = P["RUN"] + f"projects/{project}/locations/{REGION}/jobs/emlis-{role}"
    read = endpoint + ":getIamPolicy?options.requestedPolicyVersion=3"
    policy = query(read)
    role_binding = {"role": INVOKER, "members": ["serviceAccount:" + addr]}
    deploy = {"role": f"projects/{project}/roles/EmlisReleaseJob",
              "members": [f"serviceAccount:emlis-deployer@{project}.iam.gserviceaccount.com"]}
    bindings = policy.get("bindings", [])
    require(policy.get("etag") and (bindings == [deploy] or
            (len(bindings) == 2 and role_binding in bindings and deploy in bindings)), "job-access")
    if role_binding not in bindings:
        query(endpoint + ":setIamPolicy", {"policy": dict(policy, bindings=bindings + [role_binding]),
                                          "updateMask": "bindings,etag"})
        for delay in (0, 1, 2, 4, 8):
            if delay:
                time.sleep(delay)
            confirmed = query(read).get("bindings", [])
            if len(confirmed) == 2 and all(b in confirmed for b in (role_binding, deploy)):
                return
            require(confirmed == [deploy], "invoker-verify")
        raise SystemExit("Emlis-STOP invoker-verify")


def activate(config, images, role, ack, query, clock=now):
    specs = P["plan"](config, images)
    project = config["project"]
    window(config, images, role, ack, clock())
    scheduled = inspect_schedules(query, project, role, config["number"])
    def recheck(*, granted=False):
        siblings = validate_roles(query, config, specs, role, scheduled, granted=granted)
        # Take one new time after the potentially slow inventory and IAM reads.
        moment = clock()
        first = window(config, images, role, ack, moment)
        for key, (job, timeline) in siblings.items():
            check_sibling_slots(key, job, timeline, moment)
        return first

    recheck()
    grant(query, project, role)
    require(inspect_schedules(query, project, role, config["number"]) == scheduled, "schedule-changed")
    first = recheck(granted=True)
    # Never call :run, resume an existing job, or retry an ambiguous create.
    collection = SCHED + project + "/locations/" + REGION + "/jobs"
    uncertain = {"Emlis-STOP HTTP-" + str(code) for code in (408, 500, 502, 503, 504)}
    try:
        query(collection, definition(project, role))
    except SystemExit as exc:
        if str(exc) not in uncertain:
            raise
    except (OSError, HTTPException, ValueError, KeyboardInterrupt):
        pass
    # A response may be lost after creation. Never replay the POST. A
    # conflicting, started or missing schedule requires operator inspection.
    for delay in (0, 1, 2, 4):
        if delay:
            time.sleep(delay)
        try:
            current = query(collection + "/emlis-" + role, optional=True)
        except SystemExit as exc:
            if str(exc) not in uncertain:
                raise
            continue
        except (OSError, HTTPException, ValueError):
            continue
        if current is not None:
            check_schedule(project, role, current, first)
            break
    else:
        raise SystemExit("Emlis-STOP inspect-schedule")
    return first


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for arg in ("refs", "images", "acknowledgement"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--activate", choices=sorted(JOBS))
    args = parser.parse_args()
    config, images, ack = (json.loads(p.read_bytes(), object_pairs_hook=P["unique"]) for p in (
        args.refs, args.images, args.acknowledgement))
    P["plan"](config, images)
    role = args.activate or ack["role"]
    window(config, images, role, ack, now())
    if not args.activate:
        print("Emlis-SCHEDULE-PLAN", role, "offline only")
        return
    first = activate(config, images, role, ack, P["connect"](config))
    print("Emlis-SCHEDULE-READY", role, first.isoformat())


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, ValueError, TypeError, IndexError, AttributeError, subprocess.SubprocessError):
        raise SystemExit("Emlis-STOP inspect approval, job and scheduler state before proceeding") from None
