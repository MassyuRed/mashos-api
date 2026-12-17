"""One-time Tokyo cutover. Default: validate offline. Creates exactly one schedule per approval."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import runpy
import subprocess
import time

P = runpy.run_path(str(Path(__file__).with_name("create.py")))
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
    require(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+09:00", value), "jst-timestamp")
    return datetime.fromisoformat(value)


def window(config, images, role, ack, moment):
    name, _, period = JOBS[role]
    required = {"version": VERSION, "project": config["project"], "number": config["number"],
                "role": role, "images": images, "render_service": name, "render_state": "suspended",
                "reconciled": True, "duplicate_handling_verified": True, "approved": True}
    require(set(ack) == set(required) | {"approved_at", "last_render_slot", "first_google_slot"}
            and all(type(ack[k]) is type(v) and ack[k] == v for k, v in required.items()), "approval")
    approved, last, first = (stamp(ack[k]) for k in ("approved_at", "last_render_slot", "first_google_slot"))
    require(last.second == 0 and last.minute % 5 == 0
            and (role == "push" or last.hour == last.minute == 0)
            and first == last + period and last <= approved <= moment
            and moment - approved <= timedelta(minutes=15)
            and first - moment >= timedelta(seconds=60), "stale-or-overlapping-window")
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


def check_schedule(project, role, job, first=None):
    expected = definition(project, role)
    target, retry = job["httpTarget"], job.get("retryConfig", {})
    require(job.get("state") == "ENABLED"
            and all(job.get(k) == expected[k] for k in ("name", "description", "schedule", "timeZone", "attemptDeadline"))
            and all(target.get(k) == expected["httpTarget"][k] for k in ("uri", "httpMethod", "body", "oauthToken"))
            and not target.get("oidcToken") and not job.get("pubsubTarget") and not job.get("appEngineHttpTarget")
            and retry.get("retryCount", 0) == 0 and retry.get("maxRetryDuration", "0s") == "0s", "schedule-drift")
    if first:
        require(not job.get("lastAttemptTime")
                and datetime.fromisoformat(job["scheduleTime"].replace("Z", "+00:00")) == first,
                "inspect-first-dispatch")


def inspect_schedules(query, project, role):
    # A scheduler in a different region can target the same Tokyo job.
    base = SCHED + project + "/locations"
    data = query(base + "?pageSize=100")
    regions = {item["locationId"] for item in data["locations"]}
    require(not data.get("nextPageToken") and REGION in regions
            and all(re.fullmatch("[a-z][a-z0-9-]*[0-9]", x) for x in regions), "scheduler-locations")
    other = "daily" if role == "push" else "push"

    def inspect(region):
        result = query(base + "/" + region + "/jobs?pageSize=2")
        rows = result.get("jobs", [])
        require(not result.get("nextPageToken") and len(rows) <= 1, "unexpected-schedules")
        if rows:
            require(region == REGION and rows[0]["name"] != definition(project, role)["name"],
                    "extra-or-existing-schedule")
            check_schedule(project, other, rows[0])

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(inspect, regions))


def validate_roles(query, config, specs, role):
    project, number = config["project"], config["number"]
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
        if key == role:
            P["check_state"](key, specs[key], doc)
        elif key == "worker":
            flags = {x["name"]: x.get("value") for x in container["env"]}
            require(all(flags.get(k) == v for k, v in P["ACTIVE"].items()), "worker-not-enabled")
            require(doc["scaling"]["manualInstanceCount"] == 1 and
                    doc["scaling"].get("scalingMode", "MANUAL") == "MANUAL", "worker-not-running")
        elif key == "api":
            flags = {x["name"]: x.get("value") for x in container["env"]}
            require(all(flags.get(k) == v for k, v in dict(P["CLOSED"], COCOLON_EMLIS_THREAD_MODE="active",
                    COCOLON_EMLIS_THREAD_RELEASE_APPROVED="true").items())
                    and not container["resources"].get("cpuIdle"), "api-not-ready")
        else:
            require(unit["maxRetries"] == 0, "sibling-retries")
        policy = query(url + ":getIamPolicy?options.requestedPolicyVersion=3")
        if key in JOBS:
            P["private"](policy)
        for binding in policy.get("bindings", []):
            for caller, member in callers.items():
                if member in binding["members"]:
                    require(key == caller and binding["role"] == INVOKER and not binding.get("condition"),
                            "trigger-access")


def grant(query, project, role):
    addr = account(project, role)
    service_id = addr.split("@")[0]
    title = "Emlis Production " + service_id
    collection = IAM + project + "/serviceAccounts"
    path = collection + "/" + addr
    obj = query(path, optional=True)
    if obj is None:
        obj = query(collection, {"accountId": service_id, "serviceAccount": {"displayName": title}})
    require(obj["projectId"] == project and obj["email"] == addr and obj["displayName"] == title
            and not obj.get("disabled"), "trigger-identity")
    require(not query(path + "/keys?keyTypes=USER_MANAGED").get("keys")
            and not query(path + ":getIamPolicy", {"options": {"requestedPolicyVersion": 3}}).get("bindings"),
            "trigger-credential")
    endpoint = P["RUN"] + f"projects/{project}/locations/{REGION}/jobs/emlis-{role}"
    read = endpoint + ":getIamPolicy?options.requestedPolicyVersion=3"
    policy = query(read)
    role_binding = {"role": INVOKER, "members": ["serviceAccount:" + addr]}
    deploy = {"role": f"projects/{project}/roles/EmlisReleaseJob",
              "members": [f"serviceAccount:emlis-deployer@{project}.iam.gserviceaccount.com"]}
    bindings = policy.get("bindings", [])
    require(policy.get("etag") and deploy in bindings and all(b in (role_binding, deploy) for b in bindings),
            "job-access")
    if role_binding not in bindings:
        query(endpoint + ":setIamPolicy", {"policy": dict(policy, bindings=bindings + [role_binding]),
                                          "updateMask": "bindings,etag"})
        confirmed = query(read).get("bindings", [])
        require(len(confirmed) == 2 and all(b in confirmed for b in (role_binding, deploy)), "invoker-verify")


def activate(config, images, role, ack, query, clock=now):
    specs = P["plan"](config, images)
    project = config["project"]
    window(config, images, role, ack, clock())
    inspect_schedules(query, project, role)
    validate_roles(query, config, specs, role)
    window(config, images, role, ack, clock())
    grant(query, project, role)
    inspect_schedules(query, project, role)
    validate_roles(query, config, specs, role)
    first = window(config, images, role, ack, clock())
    # Never call :run, resume an existing job, or retry an ambiguous create.
    collection = SCHED + project + "/locations/" + REGION + "/jobs"
    query(collection, definition(project, role))
    check_schedule(project, role, query(collection + "/emlis-" + role), first)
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
