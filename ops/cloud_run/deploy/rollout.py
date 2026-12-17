"""One explicit image replacement on an existing Tokyo resource. No creates or invocations of jobs."""
import copy
import re

ROLES = {"api": "services", "worker": "workerPools", "push": "jobs", "daily": "jobs"}
LOCATION = "asia-northeast1"
HOST = LOCATION + "-docker.pkg.dev"
DIGEST = r"sha256:[a-f0-9]{64}"


class Stop(Exception):
    """Only hard-coded explanations, never cloud responses or application logs."""


def check(ok, reason):
    if not ok:
        raise Stop(reason)


def image_base(project, role):
    check(role in ROLES, "role")
    return f"{HOST}/{project}/emlis-production/emlis-{role}"


def unit(role, doc):
    return doc["template"] if role in ("api", "worker") else doc["template"]["template"]


def container(role, doc):
    containers = unit(role, doc)["containers"]
    check(len(containers) == 1 and not containers[0].get("command")
          and not containers[0].get("args"), "container overrides")
    return containers[0]


def current(project, role, doc):
    base = image_base(project, role) + "@"
    resource = doc["name"].split("/")
    check(len(resource) == 6 and resource[0] == "projects"
          and resource[2:] == ["locations", LOCATION, ROLES[role], "emlis-" + role]
          and doc.get("labels", {}).get("emlis-role") == role
          and not doc.get("deleteTime") and doc.get("etag"), "resource")
    check(unit(role, doc).get("serviceAccount") ==
          f"emlis-{role}@{project}.iam.gserviceaccount.com", "runtime identity")
    image = container(role, doc)["image"]
    check(image.startswith(base) and re.fullmatch(DIGEST, image[len(base):]), "image path")
    return image[len(base):]


def ready(role, doc):
    check(not doc.get("reconciling") and doc.get("generation")
          and doc.get("observedGeneration") == doc["generation"]
          and doc.get("terminalCondition", {}).get("state") == "CONDITION_SUCCEEDED", "not ready")
    if role in ("daily", "push"):
        check(unit(role, doc).get("maxRetries") == 0
              and doc["template"].get("taskCount", 1) == 1
              and doc["template"].get("parallelism", 1) in (0, 1), "job retries or parallelism")
        return
    worker = role == "worker"
    split = "instanceSplits" if worker else "traffic"
    kind = "INSTANCE_SPLIT" if worker else "TRAFFIC_TARGET"
    parts = doc.get(split, [])
    check(not parts or (len(parts) == 1 and parts[0].get("percent") == 100
          and parts[0]["type"] == kind + "_ALLOCATION_TYPE_LATEST"), "pinned or split revisions")
    revision = doc.get("latestReadyRevision")
    check(revision and revision == doc.get("latestCreatedRevision"), "revision")
    if not worker or doc.get("scaling", {}).get("manualInstanceCount", 0):
        statuses = doc.get("instanceSplitStatuses" if worker else "trafficStatuses", [])
        check(len(statuses) == 1 and statuses[0].get("percent") == 100
              and statuses[0].get("revision", "").split("/")[-1] == revision.split("/")[-1],
              "allocation")


def patch(role, doc, image=None, count=None):
    check((count is None) != (image is None), "one change")
    data = {"name": doc["name"], "etag": doc["etag"]}
    if count is not None:
        check(role == "worker" and count in (0, 1), "worker count")
        data["scaling"] = {"manualInstanceCount": count}
        return data, "scaling"
    if role in ("api", "worker"):
        data["template"] = {"containers": [copy.deepcopy(container(role, doc))]}
        mask = "template.containers"
    else:
        # v2 projects.locations.jobs.patch has no updateMask. Preserve the
        # entire mutable specification including all secret version bindings.
        for k in ("labels", "annotations", "client", "clientVersion", "launchStage",
                  "binaryAuthorization", "template", "startExecutionToken", "runExecutionToken"):
            if k in ("startExecutionToken", "runExecutionToken"):
                check(not doc.get(k), "job with execution token")
            elif k in doc:
                data[k] = copy.deepcopy(doc[k])
        mask = ""
    container(role, data)["image"] = image
    return data, mask


def switch(cloud, role, expected, desired):
    check(all(re.fullmatch(DIGEST, d) for d in (expected, desired)) and expected != desired, "digest")
    project = cloud.project
    base = image_base(project, role)
    before = cloud.read(role)
    check(current(project, role, before) == expected, "stale version")
    ready(role, before)
    cloud.has_image(role, expected)
    cloud.has_image(role, desired)
    if role == "api":
        cloud.health(before)
    original = before.get("scaling", {}).get("manualInstanceCount", 0) if role == "worker" else 0
    check(original in (0, 1), "worker count changed")
    active = before

    def change(digest, count=None):
        nonlocal active
        prior = active
        data, mask = patch(role, prior, base + "@" + digest if count is None else None, count)
        cloud.write(role, data, mask)
        active = cloud.read(role)
        check(current(project, role, active) == digest and active["uid"] == before["uid"]
              and active["etag"] != prior["etag"], "unexpected version")
        ready(role, active)
        if role == "worker":
            check(active.get("scaling", {}).get("manualInstanceCount", 0)
                  == (0 if count is None else count), "unexpected count")

    def replace(old, new):
        if original:
            change(old, 0)
            # Do not assign the new process until shutdown grace has elapsed.
            cloud.wait_shutdown()
        change(new)
        if original:
            change(new, 1)
        if role == "api":
            cloud.health(active)

    try:
        replace(expected, desired)
    except Exception as exc:
        # Never blindly repeat a request with an unknown outcome. Only roll
        # back our own settled change. A changed etag belongs to another actor.
        seen = cloud.read(role)
        check(seen["etag"] == active["etag"] and seen["uid"] == before["uid"],
              "ambiguous update: inspect before retry")
        now = current(project, role, seen)
        ready(role, seen)
        if now == desired:
            if role == "worker" and original and not seen.get("scaling", {}).get("manualInstanceCount", 0):
                change(expected)
                change(expected, 1)
            else:
                replace(desired, expected)
        elif now == expected and original and not seen.get("scaling", {}).get("manualInstanceCount", 0):
            change(expected, 1)
        else:
            raise
        raise Stop("update failed; previous image restored") from exc
    return desired
