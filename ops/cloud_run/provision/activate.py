"""One private cutover step. Offline by default. Never enables purchases, ingress, jobs or IAM."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
import re
import runpy
import subprocess
from urllib import request
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
S = runpy.run_path(str(HERE / "schedules.py"))
P = S["P"]
R = runpy.run_path(str(HERE.parent / "deploy" / "rollout.py"))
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
        with opener.open(request.Request(url, data, headers, method=method), timeout=45) as response:
            return json.load(response)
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
    R["ready"](role, actual)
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


def settled_job(query, url, config, role, doc):
    """Only rollback can tolerate a complete, successful execution history."""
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
            seen.add(key)
        token = result.get("nextPageToken")
        if not token:
            break
        require(isinstance(token, str) and len(seen) < count, reason)
        page = "&pageToken=" + quote(token, safe="")
    require(len(seen) == count and latest in seen, reason)
    return {k: v for k, v in doc.items() if k not in ("executionCount", "latestCreatedExecution")}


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
    for binding in policy.get("bindings", []):
        require(not runtime.intersection(binding["members"]) and
                (deployer not in binding["members"] or
                 (binding["role"] == f"projects/{project}/roles/EmlisReleaseOperation"
                  and not binding.get("condition"))), "project-permissions")
    # Rollback also requires all schedules and trigger grants to be removed.
    locations = S["SCHED"] + project + "/locations"
    listing = query(locations + "?pageSize=100")
    regions = {item["locationId"] for item in listing["locations"]}
    require(not listing.get("nextPageToken") and P["REGION"] in regions
            and all(re.fullmatch("[a-z][a-z0-9-]*[0-9]", x) for x in regions), "regions")

    def empty(region):
        schedules = query(locations + "/" + region + "/jobs?pageSize=1")
        require(not schedules.get("jobs") and not schedules.get("nextPageToken"), "scheduler")

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(empty, regions))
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
        view = settled_job(query, url, config, role, doc) if closing and role in S["JOBS"] else doc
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
