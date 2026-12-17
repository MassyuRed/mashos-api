"""Create four private Emlis resources once. Default is local validation only."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import runpy
import subprocess
import time
from urllib import error, request

REGION = "asia-northeast1"
REPO = "emlis-production"
IMPORT = runpy.run_path(str(Path(__file__).with_name("import_secrets.py")))
KINDS = {"push": "jobs", "daily": "jobs", "worker": "workerPools", "api": "services"}
MOUNTS = {"FCM_SERVICE_ACCOUNT_FILE": ("fcm", "account.json"),
          "COCOLON_IAP_APPLE_PRIVATE_KEY_FILE": ("iap-apple", "auth.p8"),
          "COCOLON_IAP_GOOGLE_SERVICE_ACCOUNT_JSON_FILE": ("iap-google", "account.json")}
CLOSED = {"EMLIS_STRIPE_CHECKOUT_ENABLED": "false",
          "EMLIS_STRIPE_PREMIUM_CHECKOUT_ENABLED": "false",
          "COCOLON_EMLIS_THREAD_MODE": "read_only",
          "COCOLON_EMLIS_THREAD_RELEASE_APPROVED": "false"}
WORKER_CLOSED = {key: value for key, value in CLOSED.items() if key.startswith("COCOLON_EMLIS_THREAD_")}
ACTIVE = {"COCOLON_EMLIS_THREAD_MODE": "active", "COCOLON_EMLIS_THREAD_RELEASE_APPROVED": "true"}
RUN = "https://run.googleapis.com/v2/"
AR = "https://artifactregistry.googleapis.com/v1/"
SM = "https://secretmanager.googleapis.com/v1/"
CRM = "https://cloudresourcemanager.googleapis.com/v3/"


def require(ok, reason):
    if not ok:
        raise SystemExit("Emlis-STOP " + reason)


def unique(pairs):
    d = dict(pairs)
    require(len(d) == len(pairs), "duplicate-field")
    return d


def resource(project, role, digest, refs):
    name = "emlis-" + role
    env, volumes, mounts = [], [], []
    for key, ref in sorted(refs.items()):
        sid = name + "-" + key.lower().replace("_", "-")
        require(re.fullmatch("[A-Z][A-Z0-9_]{0,114}", key) and key not in CLOSED
                and isinstance(ref, dict) and set(ref) == {"secret", "version"}
                and ref["secret"] == sid and isinstance(ref["version"], str)
                and ref["version"] == "1", role + "-secret-reference")
        if key in MOUNTS:
            mount, filename = MOUNTS[key]
            path = "/etc/emlis/" + mount
            mounts.append({"name": mount, "mountPath": path})
            volumes.append({"name": mount, "secret": {"secret": sid, "items": [
                {"path": filename, "version": ref["version"]}]}})
            env.append({"name": key, "value": path + "/" + filename})
        else:
            env.append({"name": key, "valueSource": {"secretKeyRef": ref}})
    if role == "api":
        env.extend({"name": key, "value": value} for key, value in CLOSED.items())
    if role == "worker":
        env.extend({"name": key, "value": value} for key, value in WORKER_CLOSED.items())
    image = f"{REGION}-docker.pkg.dev/{project}/{REPO}/{name}@{digest}"
    container = {"image": image, "env": env, "resources": {"limits": {"cpu": "1", "memory": "2Gi"}}}
    unit = {"containers": [container], "serviceAccount": name + "@" + project + ".iam.gserviceaccount.com"}
    if volumes:
        container["volumeMounts"], unit["volumes"] = mounts, volumes
    spec = {"labels": {"emlis": "production", "emlis-role": role}, "template": unit}
    if role == "api":
        spec.update(ingress="INGRESS_TRAFFIC_INTERNAL_ONLY", invokerIamDisabled=False,
                    scaling={"scalingMode": "AUTOMATIC", "maxInstanceCount": 1})
        unit.update(scaling={"minInstanceCount": 0, "maxInstanceCount": 1}, timeout="300s")
        container["resources"]["cpuIdle"] = True
        container["ports"] = [{"containerPort": 8080}]
        container["startupProbe"] = {"httpGet": {"path": "/healthz", "port": 8080},
                                     "periodSeconds": 5, "timeoutSeconds": 3, "failureThreshold": 24}
    elif role == "worker":
        spec["scaling"] = {"manualInstanceCount": 0}
    else:
        unit.update(maxRetries=0, timeout="240s" if role == "push" else "600s")
        spec["template"] = {"taskCount": 1, "parallelism": 1, "template": unit}
    return spec


def plan(config, digests):
    require(set(config) == {"project", "number", "secrets"}
            and re.fullmatch("emlis-prod-[a-f0-9]{16}", config["project"])
            and re.fullmatch("[1-9][0-9]{4,19}", config["number"]), "target")
    require(set(digests) == set(config["secrets"]) == set(KINDS)
            and all(re.fullmatch(r"sha256:[a-f0-9]{64}", d) and d != "sha256:" + "0" * 64
                    for d in digests.values()) and len(set(digests.values())) == 4, "image-set")
    allowed = IMPORT["ALLOWED"]
    for role, env in config["secrets"].items():
        require(set(env) == set(allowed[role]), role + "-keys")
    return {r: resource(config["project"], r, digests[r], config["secrets"][r]) for r in KINDS}


def check_state(role, expected, state):
    require(not state.get("reconciling") and not state.get("deleteTime") and state.get("generation")
            and state["terminalCondition"]["state"] == "CONDITION_SUCCEEDED"
            and state["generation"] == state["observedGeneration"]
            and state["labels"].items() >= expected["labels"].items(), role + "-readiness")
    unit, target = state["template"], expected["template"]
    if role == "api":
        require(state["ingress"] == "INGRESS_TRAFFIC_INTERNAL_ONLY" and not state.get("invokerIamDisabled")
                and state["scaling"]["maxInstanceCount"] == 1
                and state["scaling"].get("scalingMode", "AUTOMATIC") == "AUTOMATIC"
                and not state["scaling"].get("minInstanceCount") and not state["scaling"].get("manualInstanceCount")
                and not unit["scaling"].get("minInstanceCount") and unit["scaling"]["maxInstanceCount"] == 1
                and unit["containers"][0]["resources"].get("cpuIdle") is True
                and unit["containers"][0]["startupProbe"]["httpGet"]["path"] == "/healthz"
                and state["latestReadyRevision"] == state["latestCreatedRevision"], "api-boundary")
    elif role == "worker":
        require(state["scaling"].get("manualInstanceCount") == 0
                and state["scaling"].get("scalingMode", "MANUAL") == "MANUAL"
                and state["latestReadyRevision"] == state["latestCreatedRevision"], "worker-disabled")
    else:
        require(not state.get("executionCount") and not state.get("latestCreatedExecution")
                and unit["taskCount"] == unit["parallelism"] == 1
                and unit["template"].get("maxRetries") == 0, role + "-disabled")
        unit, target = unit["template"], target["template"]
    container, = unit["containers"]
    source = target["containers"][0]
    limits = container["resources"]["limits"]
    def by_name(values):
        return sorted(values, key=lambda item: item["name"])

    def volumes(task):
        normalized = []
        for volume in task.get("volumes", []):
            secret = volume["secret"]
            item, = secret["items"]
            require(secret.get("defaultMode", 0) in (0, 0o444)
                    and item.get("mode", 0) in (0, 0o444), role + "-file-mode")
            normalized.append((volume["name"], secret["secret"], item["path"], item["version"]))
        return sorted(normalized)

    require(unit["serviceAccount"] == target["serviceAccount"] and unit.get("timeout") == target.get("timeout")
            and container["image"] == source["image"]
            and limits.get("cpu") in {"1", "1000m"} and limits.get("memory") in {"2Gi", "2048Mi"}
            and set(limits) == {"cpu", "memory"}
            and not any(container.get(key) for key in ("command", "args", "workingDir"))
            and by_name(container["env"]) == by_name(source["env"])
            and by_name(container.get("volumeMounts", [])) == by_name(source.get("volumeMounts", []))
            and volumes(unit) == volumes(target), role + "-template")


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def connect(config):
    token = IMPORT["admin_token"](config["project"], config["number"])
    headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
    def query(url, body=None, optional=False):
        data = None if body is None else json.dumps(body).encode()
        try:
            with request.build_opener(NoRedirect()).open(request.Request(url, data, headers), timeout=45) as r:
                return json.load(r)
        except error.HTTPError as exc:
            if optional and exc.code == 404:
                return None
            raise SystemExit("Emlis-STOP HTTP-" + str(exc.code)) from None
    return query


def private(policy):
    require(not any(set(binding["members"]) & {"allUsers", "allAuthenticatedUsers"}
                    for binding in policy.get("bindings", [])), "public-binding")


def validated(op, project, number):
    # A validateOnly response is not a durable operation. Never GET its name.
    # Real writes still require completion AND verification of the live object.
    require(not op.get("error"), "operation-failed")
    if op.get("done") is not True:
        require(re.fullmatch(rf"projects/({project}|{number})/locations/{REGION}/operations/[a-zA-Z0-9_.:-]+",
                             op.get("name", "")), "validation-response")


def wait(query, op, project, number):
    limit = time.monotonic() + 360
    while not op.get("done"):
        path = op["name"]
        require(time.monotonic() < limit and re.fullmatch(
            rf"projects/({project}|{number})/locations/{REGION}/operations/[a-zA-Z0-9_.:-]+", path), "operation")
        time.sleep(3)
        op = query(RUN + path)
    require(not op.get("error"), "operation-failed")


def provision(config, specs, query):
    project, number = config["project"], config["number"]
    loc = f"projects/{project}/locations/{REGION}"
    project_url = CRM + "projects/" + number
    p = query(project_url)
    require(p["name"] == "projects/" + number and p["projectId"] == project
            and p["displayName"] == "Emlis Production" and p["state"] == "ACTIVE"
            and p.get("labels", {}).get("emlis-managed") == "production-v1", "project")
    policy = query(project_url + ":getIamPolicy", {"options": {"requestedPolicyVersion": 3}})
    private(policy)
    execution = {f"serviceAccount:emlis-{r}@{project}.iam.gserviceaccount.com" for r in KINDS}
    require(not any(set(binding["members"]) & execution for binding in policy.get("bindings", [])),
            "project-wide-runtime-role")
    scheduler = query("https://cloudscheduler.googleapis.com/v1/" + loc + "/jobs?pageSize=1")
    require(not scheduler.get("jobs") and not scheduler.get("nextPageToken"), "scheduler-not-empty")

    def secret_permission(pair):
        role, ref = pair
        path = f"projects/{number}/secrets/" + ref["secret"]
        info = query(SM + path)
        require(info["name"] == path and info["replication"] == IMPORT["REPLICA"]
                and info["labels"] == {"emlis": "production", "role": role}, role + "-secret-location")
        version = path + "/versions/" + ref["version"]
        metadata = query(SM + version)
        require(metadata["name"] == version and metadata["state"] == "ENABLED", role + "-secret-disabled")
        member = f"serviceAccount:emlis-{role}@{project}.iam.gserviceaccount.com"
        policy = query(SM + path + ":getIamPolicy?options.requestedPolicyVersion=3")
        require(policy.get("bindings") == [{"role": "roles/secretmanager.secretAccessor",
                                             "members": [member]}], role + "-secret-policy")

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(secret_permission, [(r, ref) for r in KINDS for ref in config["secrets"][r].values()]))
    pending = {}
    for role, kind in KINDS.items():
        name = "emlis-" + role
        account = f"{name}@{project}.iam.gserviceaccount.com"
        sa = query(f"https://iam.googleapis.com/v1/projects/{project}/serviceAccounts/{account}")
        require(sa["email"] == account and not sa.get("disabled")
                and sa["displayName"] == "Emlis Production " + name, role + "-identity")
        unit = specs[role]["template"]
        image = unit.get("template", unit)["containers"][0]["image"]
        path = f"/repositories/{REPO}/packages/{name}/versions/" + image.split("@")[-1]
        ar_image = query(AR + loc + path)
        require(ar_image["name"] in {loc + path, f"projects/{number}/locations/{REGION}" + path},
                role + "-image")
        root = RUN + loc + "/" + kind
        endpoint = root + "/" + name
        existing = query(endpoint, optional=True)
        if existing is not None:
            check_state(role, specs[role], existing)
            private(query(endpoint + ":getIamPolicy"))
        else:
            pending[role] = (root + "?" + kind[:-1] + "Id=" + name, endpoint)
    for role, (url, _) in pending.items():
        validated(query(url + "&validateOnly=true", specs[role]), project, number)
    for role, (url, endpoint) in pending.items():
        print("Creating", role, flush=True)
        wait(query, query(url, specs[role]), project, number)
        check_state(role, specs[role], query(endpoint))
        private(query(endpoint + ":getIamPolicy"))
    return len(pending)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("refs", type=Path)
    parser.add_argument("images", type=Path)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    config, digests = [json.loads(path.read_bytes(), object_pairs_hook=unique) for path in (args.refs, args.images)]
    specs = plan(config, digests)
    if args.apply:
        print("Emlis-PRIVATE-READY created", provision(config, specs, connect(config)))
    else:
        print("Emlis-PRIVATE-PLAN offline only")


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, ValueError, TypeError, IndexError, AttributeError, subprocess.SubprocessError):
        raise SystemExit("Emlis-STOP check input, identity or resource response") from None
