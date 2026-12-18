"""One private cutover step. Offline by default. Never enables purchases, ingress, jobs or IAM."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import timedelta
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
from urllib import request, error
import time
from http.client import HTTPException

HERE = Path(__file__).resolve().parent
S = runpy.run_path(str(HERE / "schedules.py"))
P = S["P"]
R = S["R"]
require = P["require"]
VERSION = "emlis-private-cutover-v2"
LIMIT = "EMLIS_INITIAL_CONCURRENCY"
# The current A5000 bridge shares ten upstream slots and times out after
# three seconds in queue. Leave room for other calls. Keep rollback of an
# older, wider configuration possible without starting another worker.
OPEN_LIMIT = 8


def checked_limit(value):
    require(type(value) is int and 1 <= value <= 20, "initial-concurrency")
    return value


# Exact set of active processes required before each transition.
BEFORE = {"enable-worker": set(), "enable-api": {"worker"},
          "close-api": {"worker", "api"}, "close-worker": {"worker"}}
ROLES = {"api": "Service", "worker": "Worker", "daily": "Job", "push": "Job"}


def connect(config):
    token = P["IMPORT"]["admin_token"](config["project"], config["number"])
    headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
    opener = request.build_opener(P["NoRedirect"]())

    def query(url, body=None, method=None):
        data = None if body is None else json.dumps(body).encode()
        # Cloud Scheduler needs an independent read for every region.
        # A transient failure in any one must not replay a mutation.
        readonly = (method in (None, "GET") and body is None) or (
            method in (None, "POST") and url.endswith(":getIamPolicy"))
        delays = (0, 1, 3, 8) if readonly else (0,)
        for i, delay in enumerate(delays):
            if delay:
                time.sleep(delay)
            try:
                with opener.open(request.Request(url, data, headers, method=method), timeout=45) as response:
                    return json.load(response)
            except error.HTTPError as exc:
                if i == len(delays)-1 or exc.code not in (408, 429, 500, 502, 503, 504):
                    raise
                exc.close()
            except (OSError, ValueError, HTTPException):
                if i == len(delays)-1:
                    raise
    return query


def endpoint(config, role):
    return (P["RUN"] + f'projects/{config["project"]}/locations/{P["REGION"]}/'
            + P["KINDS"][role] + "/emlis-" + role)


def mode(role, spec, active, limit=1):
    """Only the thread flags, API CPU/minimum, worker count and initial concurrency may change."""
    doc = deepcopy(spec)
    container = doc["template"]["containers"][0]
    flags = P["ACTIVE"] if active else P["WORKER_CLOSED"]
    for item in container["env"]:
        if item["name"] in flags:
            item["value"] = flags[item["name"]]
    if role == "api":
        container["resources"]["cpuIdle"] = not active
        doc["template"]["scaling"]["minInstanceCount"] = int(active)
    else:
        checked_limit(limit)
        # One is the image default. Return to the original closed environment on rollback.
        container["env"] = [item for item in container["env"] if item["name"] != LIMIT]
        if active and limit > 1:
            container["env"].append({"name": LIMIT, "value": str(limit)})
        doc["scaling"]["manualInstanceCount"] = int(active)
    return doc


def verify(role, expected, actual, active, limit=1):
    try:
        R["ready"](role, actual)
    except R["Stop"] as exc:
        reasons = {"not ready": "ready", "job retries or parallelism": "tasks",
                   "pinned or split revisions": "traffic", "allocation": "allocation",
                   "revision": "revision"}
        raise SystemExit("Emlis-STOP " + role + "-" + reasons.get(str(exc), "state")) from None
    if not active:
        P["check_state"](role, expected, actual)
        return
    # Verify each active-only difference, then reuse the strict baseline checks.
    view = deepcopy(actual)
    if role == "api":
        unit = view["template"]
        resources = unit["containers"][0]["resources"]
        require(unit["scaling"].get("minInstanceCount") == 1 and
                resources.get("cpuIdle", False) is False, "api-active-cpu")
        resources["cpuIdle"] = True
        unit["scaling"]["minInstanceCount"] = 0
    else:
        require(view["scaling"].get("manualInstanceCount") == 1, "worker-count")
        view["scaling"]["manualInstanceCount"] = 0
    P["check_state"](role, mode(role, expected, True, limit), view)


def inspect(query, config, specs, active, limit=1, *, closing=False):
    project, number = config["project"], config["number"]
    root = P["CRM"] + "projects/" + number
    p = query(root)
    require(p["name"] == "projects/" + number and p["projectId"] == project
            and p["displayName"] == "Emlis Production" and p["state"] == "ACTIVE"
            and p["labels"]["emlis-managed"] == "production-v1", "target")
    policy = query(root + ":getIamPolicy", {"options": {"requestedPolicyVersion": 3}})
    P["private"](policy)
    deployer = f"serviceAccount:emlis-deployer@{project}.iam.gserviceaccount.com"
    runtime = {f"serviceAccount:emlis-{r}@{project}.iam.gserviceaccount.com" for r in ROLES}
    if closing:
        runtime.update("serviceAccount:" + S["account"](project, role) for role in S["JOBS"])
    for binding in policy.get("bindings", []):
        require(not runtime.intersection(binding["members"]) and
                (deployer not in binding["members"] or
                 (binding["role"] == f"projects/{project}/roles/EmlisReleaseOperation"
                  and not binding.get("condition"))), "project-permissions")
    # Only on rollback, retain the two exact paused schedules. Every trigger
    # must still have lost its grant and all Cloud Run work must be settled.
    locations = S["SCHED"] + project + "/locations"
    regions = S["regions_for"](query, project, number)

    def inactive(region):
        schedules = query(locations + "/" + region + "/jobs?pageSize=3")
        rows = schedules.get("jobs", [])
        require(not schedules.get("nextPageToken") and not schedules.get("unreachable")
                and isinstance(rows, list) and
                (not rows or (closing and region == P["REGION"] and len(rows) <= len(S["JOBS"]))),
                "scheduler")
        expected = {S["definition"](project, r)["name"]: r for r in S["JOBS"]}
        paused = {}
        for job in rows:
            key = expected.get(job.get("name"))
            require(key and key not in paused and job.get("state") == "PAUSED", "scheduler")
            S["check_schedule"](project, key, job, state="PAUSED")
            paused[key] = job
        return paused

    with ThreadPoolExecutor(max_workers=4) as pool:
        paused = {r: job for result in pool.map(inactive, regions) for r, job in result.items()}
    docs = {}
    for role, kind in ROLES.items():
        url = endpoint(config, role)
        doc = query(url)
        path = url.removeprefix(P["RUN"])
        require(doc["name"] in {path, path.replace(project, number, 1)}
                and doc.get("uid") and doc.get("etag"), role + "-identity")
        acl = query(url + ":getIamPolicy?options.requestedPolicyVersion=3")
        require(acl.get("bindings") == [{"role": f"projects/{project}/roles/EmlisRelease{kind}",
                                       "members": [deployer]}], role + "-iam")
        view = S["settled_job"](query, url, config, role, doc) if closing and role in S["JOBS"] else doc
        if role in paused:
            current = query(S["SCHED"] + paused[role]["name"].removeprefix("projects/"))
            S["check_schedule"](project, role, current, state="PAUSED")
            S["check_attempt"](role, current, doc)
        verify(role, specs[role], view, role in active, limit)
        docs[role] = doc
    return docs


def approval(config, images, action, docs, limit=1):
    snapshot = {r: [d["uid"], d["etag"], d["generation"]] for r, d in docs.items()}
    for role in S["JOBS"]:
        if docs[role].get("executionCount"):
            snapshot[role].extend((docs[role]["executionCount"], docs[role]["latestCreatedExecution"]))
    heartbeat = {"worker_heartbeat_verified": False} if action == "enable-api" else {}
    return {**heartbeat, "version": VERSION, "project": config["project"], "number": config["number"],
            "images": images, "action": action, "initial_concurrency": checked_limit(limit),
            "snapshot": sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest(),
            "approved_at": "", "approved": False, "render_worker_stopped": False,
            "render_writes_stopped": False, "queue_drained": False, "database_applied": False,
            "google_writes_quiesced": False, "release_lock_held": False}


def transition(query, config, images, action, ack=None, *, limit=1):
    checked_limit(limit)
    if action in {"enable-worker", "enable-api"}:
        require(limit <= OPEN_LIMIT,"initial-concurrency-bridge")
    specs = P["plan"](config, images)
    closing = action in ("close-api", "close-worker")
    docs = inspect(query, config, specs, BEFORE[action], limit, closing=closing)
    required = approval(config, images, action, docs, limit)
    if ack is None:
        return required
    required.update({k: True for k, v in required.items() if v is False})
    required["approved_at"] = ack["approved_at"]
    require(set(ack) == set(required) and all(type(ack[k]) is type(v) and ack[k] == v
            for k, v in required.items()), "cutover-approval")
    require(timedelta(0) <= S["now"]() - S["stamp"](ack["approved_at"]) <= timedelta(minutes=15),
            "approval-expired")
    verb, role = action.split("-")
    prior = docs[role]
    desired = mode(role, prior, verb == "enable", limit)
    body = {"name": prior["name"], "etag": prior["etag"],
            "template": {"containers": desired["template"]["containers"]}}
    if role == "api":
        body["template"]["scaling"] = desired["template"]["scaling"]
        mask = "template.containers,template.scaling"
    else:
        body["scaling"] = {"manualInstanceCount": desired["scaling"]["manualInstanceCount"]}
        mask = "template.containers,scaling"
    # One conditional mutation. Never retry or reverse an ambiguous response.
    op = query(endpoint(config, role) + "?updateMask=" + mask, body, "PATCH")
    P["wait"](query, op, config["project"], config["number"])
    after = inspect(query, config, specs, BEFORE[action] ^ {role}, limit, closing=closing)
    for key, doc in docs.items():
        require(doc["uid"] == after[key]["uid"] and
                (doc["etag"] != after[key]["etag"]) == (role == key), "concurrent-change")
        if key in S["JOBS"]:
            require(all(doc.get(k) == after[key].get(k) for k in ("executionCount", "latestCreatedExecution")),
                    "concurrent-change")
    return {"verified": action}


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("refs", type=Path)
    parser.add_argument("images", type=Path)
    parser.add_argument("action", choices=BEFORE)
    parser.add_argument("--initial-concurrency", type=int, choices=range(1,21), default=1)
    flags = parser.add_mutually_exclusive_group()
    flags.add_argument("--inspect", action="store_true")
    flags.add_argument("--apply", type=Path)
    args = parser.parse_args()

    def load(path):
        return json.loads(path.read_bytes(), object_pairs_hook=P["unique"])

    config, images = load(args.refs), load(args.images)
    P["plan"](config, images)
    if not (args.inspect or args.apply):
        print("Emlis-OFFLINE", args.action)
        return
    ack = load(args.apply) if args.apply else None
    require(args.inspect or isinstance(ack, dict), "approval")
    print(json.dumps(transition(connect(config), config, images, args.action, ack, limit=args.initial_concurrency), indent=2))


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, ValueError, TypeError, IndexError, AttributeError,
            subprocess.SubprocessError, R["Stop"]):
        raise SystemExit("Emlis-STOP verify live state before retry") from None
