"""Render Cloud Run v1 configurations for Emlis probes. Only read project metadata.

Use image digests obtained from the validation registry. This checks the destination
and shape of a reference, not the origin or attestation of its content.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

# Bind to the dedicated project whose ACTIVE state was observed on 2026-12-16.
PROJECT_HASH = "d3119c0afbf2553bb12603a2bbc8bb65fe36488106747a280669ec645f271faf"
REGION = "asia-northeast1"
ROLES = ("api", "worker", "push", "daily")


def render(project, images, describe):
    if sha256(project.encode()).hexdigest() != PROJECT_HASH:
        raise ValueError("Check validation project")
    if (type(images) is not dict or set(images) != set(ROLES)
            or any(type(x) is not str or not re.fullmatch(r"sha256:[0-9a-f]{64}", x)
                   for x in images.values()) or len(set(images.values())) != len(ROLES)):
        raise ValueError("Need four separate immutable registry digests")
    info = describe(project, "projects", "describe", project,
                    "--format=json(projectId,lifecycleState,projectNumber)")
    number = str(info.get("projectNumber"))
    if (info.get("projectId") != project or info.get("lifecycleState") != "ACTIVE"
            or not re.fullmatch(r"[1-9][0-9]{4,19}", number)):
        raise ValueError("Could not verify active validation project and number")
    results = {}
    for role in ROLES:
        name = "emlis-probe-" + role
        meta = {"name":name, "namespace":number, "labels":{"cloud.googleapis.com/location":REGION}}
        container = {"image": f"{REGION}-docker.pkg.dev/{project}/emlis-check/{name}@{images[role]}",
                     "resources":{"limits":{"cpu":"1", "memory":"1Gi"}}}
        unit = {"serviceAccountName":f"{name}@{project}.iam.gserviceaccount.com",
                "containers":[container], "timeoutSeconds":180}
        if role == "api":
            meta["annotations"] = {"run.googleapis.com/ingress":"internal",
                                   "run.googleapis.com/invoker-iam-disabled":"false"}
            unit["containerConcurrency"] = 1
            container["ports"] = [{"name":"http1", "containerPort":8080}]
            container["startupProbe"] = {"httpGet":{"path":"/healthz","port":8080},
                                         "failureThreshold":18, "periodSeconds":10, "timeoutSeconds":3}
            scaling = {"autoscaling.knative.dev/minScale":"0", "autoscaling.knative.dev/maxScale":"1",
                       "run.googleapis.com/cpu-throttling":"true", "run.googleapis.com/startup-cpu-boost":"false"}
            template = {"metadata":{"annotations":scaling}, "spec":unit}
            version, kind = "serving.knative.dev/v1", "Service"
        else:
            # Test jobs have no scheduler. The worker probe never joins the live work queue.
            unit["maxRetries"] = 0
            template = {"spec":{"parallelism":1, "taskCount":1, "template":{"spec":unit}}}
            version, kind = "run.googleapis.com/v1", "Job"
        results[role] = {"apiVersion":version, "kind":kind, "metadata":meta, "spec":{"template":template}}
    return results


def save(plans, path):
    # These files contain deployment identifiers. Keep them out of the source checkout.
    if path.resolve().is_relative_to(Path(__file__).resolve().parents[2]):
        raise ValueError("Use an external destination")
    path.mkdir(mode=0o700)
    for role, plan in plans.items():
        with (path / (role + ".yaml")).open("x") as stream:
            # JSON is a subset of YAML. Quote all string values, including project numbers.
            json.dump(plan, stream, indent=2, sort_keys=True)
            stream.write("\n")


if __name__ == "__main__":
    from project_check import _object

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--digests", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        save(render(args.project, json.loads(args.digests.read_text()), _object), args.out)
    except (TypeError, OSError, ValueError):
        sys.exit("No deployment attempted. Check validation project, digests and unused destination.")
