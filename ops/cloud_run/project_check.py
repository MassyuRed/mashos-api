"""Run in an already authorized Cloud Shell for the dedicated validation project.

python3 -B ops/cloud_run/project_check.py --validation-project PROJECT_ID

Reports selected metadata, not project isolation, IAM, costs or deployment readiness.
Uses https://docs.cloud.google.com/sdk/gcloud/reference/ with projects/describe,
billing/projects/describe and services/list. No login, config changes or writes.
"""
from hashlib import sha256
import json
import os
import re
import subprocess
import sys


# Existing mobile Firebase and Play notification targets from the project record.
# Keep their names out of the utility and reject them before invoking gcloud.
EXCLUDED = {
    "fb19bbae44017e26acace53b0c3b6d3270e5e731d8c5fc4b7496d6243b6cdb63",
    "bb62a4de7866c34fcfa118d4475e0fc4aef728dcffe7d401b6a0c754fa03ab1f",
}
# Validation plan: external image build, monitoring and GitHub federation in this project.
REQUIRED = frozenset(name + ".googleapis.com" for name in (
    "run", "artifactregistry", "secretmanager", "cloudscheduler", "logging", "monitoring",
    "iam", "iamcredentials", "sts", "cloudresourcemanager",
))


def _read(project, *args):
    env = dict(os.environ, CLOUDSDK_CORE_DISABLE_FILE_LOGGING="true", CLOUDSDK_CORE_LOG_HTTP="false",
               CLOUDSDK_CORE_DISABLE_USAGE_REPORTING="true", CLOUDSDK_COMPONENT_MANAGER_DISABLE_UPDATE_CHECK="true")
    try:
        result = subprocess.run(
            ["gcloud", *args, f"--project={project}", "--quiet", "--verbosity=none"],
            env=env, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdout=subprocess.PIPE,
            encoding="utf-8", timeout=30, check=False)
    except (OSError, UnicodeError, subprocess.SubprocessError):
        return None
    return result.stdout if result.returncode == 0 else None


def _object(project, *args):
    try:
        data = json.loads(_read(project, *args) or "null")
    except (ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def main(argv):
    if (len(argv) != 2 or argv[0] != "--validation-project"
            or not re.fullmatch("[a-z][a-z0-9-]{4,28}[a-z0-9]", argv[1])
            or sha256(argv[1].encode()).hexdigest() in EXCLUDED):
        print("Specify --validation-project PROJECT_ID for a separate Emlis test project.", file=sys.stderr)
        return 2
    project = argv[1]
    report = dict(project_id=project, project_match="unknown", lifecycle="unknown",
                  project_number_present="unknown", billing_enabled="unknown",
                  enabled_required_apis=None, missing_required_apis=None)
    info = _object(project, "projects", "describe", project,
                   "--format=json(projectId,lifecycleState,projectNumber)")
    if info.get("projectId") == project:
        report["project_match"] = "yes"
        if info.get("lifecycleState") in ("ACTIVE", "DELETE_REQUESTED", "DELETE_IN_PROGRESS"):
            report["lifecycle"] = info["lifecycleState"]
        number = info.get("projectNumber")
        report["project_number_present"] = "yes" if re.fullmatch("[1-9][0-9]*", str(number)) else "no"
    elif info.get("projectId"):
        report["project_match"] = "no"
    if report["lifecycle"] == "ACTIVE" and report["project_number_present"] == "yes":
        billing = _object(project, "billing", "projects", "describe", project,
                          "--format=json(projectId,billingEnabled)")
        if billing.get("projectId") == project and type(billing.get("billingEnabled")) is bool:
            report["billing_enabled"] = "yes" if billing["billingEnabled"] else "no"
        services = _read(project, "services", "list", "--enabled", "--format=value(config.name)")
        if services is not None:
            names = set(services.splitlines())
            if all(re.fullmatch(r"[A-Za-z0-9_.-]+\.[A-Za-z0-9_-]+", name) for name in names):
                report["enabled_required_apis"] = sorted(REQUIRED & names)
                report["missing_required_apis"] = sorted(REQUIRED - names)
    print(json.dumps(report, indent=2))
    return 0 if report["billing_enabled"] == "yes" and report["missing_required_apis"] == [] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
