"""One-time Emlis Google Cloud administrator setup. Run in Cloud Shell.

Use a dedicated, billing-linked project named Emlis Production. Pass --project
ID --number NUMBER --policy-sha COMMIT. The full commit must contain the
reviewed emlis-publish.yml reusable workflow. The default checks existing state.
--apply prepares identities and a private empty repository. After the first four
resources exist, --apply --bind grants updates on those resources alone.
No application secrets, keys, workloads, public endpoints or schedules created.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import time

VALIDATION = "d3119c0afbf2553bb12603a2bbc8bb65fe36488106747a280669ec645f271faf"
# Also excluded by project_check.py. Never modify Firebase or Play notification projects.
EXCLUDED = {
    "fb19bbae44017e26acace53b0c3b6d3270e5e731d8c5fc4b7496d6243b6cdb63",
    "bb62a4de7866c34fcfa118d4475e0fc4aef728dcffe7d401b6a0c754fa03ab1f",
}
MARK = "Emlis Production"
REGION = "asia-northeast1"
POOL = REGISTRY = "emlis-production"
PROVIDER = "github"
ISSUER = "https://token.actions.githubusercontent.com"
REF = "refs/heads/agent/emlis-cloud-run-prep-20261216"
REPO = "MassyuRed/mashos-api"
REPO_ID = "1110966051"
OWNER = "175191163"
PUBLISH, DEPLOY = "emlis-publisher", "emlis-deployer"
RUN = {"emlis-api": "services", "emlis-worker": "worker-pools",
       "emlis-push": "jobs", "emlis-daily": "jobs"}
ROLES = {
    "EmlisReleaseOperation": ("run.operations.get",),
    "EmlisReleaseService": ("run.services.get", "run.services.update", "run.revisions.get"),
    "EmlisReleaseWorker": ("run.workerpools.get", "run.workerpools.update", "run.revisions.get"),
    "EmlisReleaseJob": ("run.jobs.get", "run.jobs.update"),
}
RUN_ROLES = {"services": "EmlisReleaseService", "worker-pools": "EmlisReleaseWorker",
             "jobs": "EmlisReleaseJob"}
APIS = {s + ".googleapis.com" for s in (
    "iam", "iamcredentials", "cloudresourcemanager", "sts", "artifactregistry", "run",
    "secretmanager", "cloudscheduler",
)}
SA = ("iam", "service-accounts")
AR = ("artifacts", "repositories")
WIP = ("iam", "workload-identity-pools")
REGION_FLAG = "--region=" + REGION
AR_FLAG = "--location=" + REGION


def require(ok, step):
    if not ok:
        raise SystemExit("Emlis-STOP " + step)


def identity(pin):
    require(re.fullmatch("[0-9a-f]{40}", pin) and pin != "0" * 40, "policy-sha")
    claims = {
        "repository_id": REPO_ID, "repository_owner_id": OWNER, "actor_id": OWNER,
        "repository": REPO, "event_name": "push", "runner_environment": "github-hosted",
        "environment": "emlis-production", "ref": REF,
        "workflow_ref": REPO + "/.github/workflows/emlis-release.yml@" + REF,
        "job_workflow_ref": REPO + "/.github/workflows/emlis-publish.yml@" + pin,
        "job_workflow_sha": pin,
    }
    mapping = {"google.subject": "assertion.repository_id"}
    mapping.update({"attribute." + key: "string(assertion." + key + ")" for key in claims})
    condition = " && ".join(
        f"string(assertion.{key}) == '{value}'" for key, value in claims.items())
    require(len(condition) <= 4096, "policy-length")
    return mapping, condition


def gcloud(project, step, *args, optional=False):
    # Suppress CLI diagnostics that may contain a project ID or private IAM data.
    env = dict(os.environ, CLOUDSDK_CORE_LOG_HTTP="false", CLOUDSDK_CORE_DISABLE_FILE_LOGGING="true",
               CLOUDSDK_CORE_DISABLE_USAGE_REPORTING="true",
               CLOUDSDK_COMPONENT_MANAGER_DISABLE_UPDATE_CHECK="true")
    for attempt in range(4):
        resp = subprocess.run(
            ["gcloud", *args, "--project=" + project, "--format=json", "--quiet"],
            stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", env=env, timeout=300)
        if resp.returncode == 0:
            return json.loads(resp.stdout.strip() or "{}")
        message = resp.stderr.upper()
        absent = any(s in message for s in ("NOT_FOUND", "NOT FOUND", "DOES NOT EXIST"))
        if optional and absent:
            return None
        if attempt < 3 and (absent or any(s in message for s in (
                "UNAVAILABLE", "SERVICE_DISABLED", "HAS NOT BEEN USED", "ABORTED",
                "CONCURRENT", "PLEASE TRY AGAIN"))):
            time.sleep(5 * (1 + attempt))
            continue
        code = next((s for s in ("PERMISSION_DENIED", "NOT_FOUND", "INVALID_ARGUMENT",
                     "FAILED_PRECONDITION", "UNAUTHENTICATED", "ALREADY_EXISTS",
                     "UNRECOGNIZED ARGUMENTS", "RESOURCE_EXHAUSTED") if s in message), "CHECK")
        raise SystemExit("Emlis-STOP " + step + " " + code)


class Setup:
    def __init__(self, project, number, policy_sha, *, apply=False, bind=False):
        require(re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", project)
                and hashlib.sha256(project.encode()).hexdigest() not in EXCLUDED | {VALIDATION},
                "production-id")
        require(re.fullmatch(r"[1-9][0-9]{4,19}", number), "project-number")
        self.mapping, self.condition = identity(policy_sha)
        self.project, self.number = project, number
        self.apply, self.bind = apply, bind
        self.pool = f"projects/{number}/locations/global/workloadIdentityPools/{POOL}"
        self.subject = "principal://iam.googleapis.com/" + self.pool + "/subject/" + REPO_ID
        self.role = "projects/" + project + "/roles/"
        self.publisher = "serviceAccount:" + self.email(PUBLISH)
        self.deployer = "serviceAccount:" + self.email(DEPLOY)

    def email(self, account):
        return f"{account}@{self.project}.iam.gserviceaccount.com"

    def read(self, step, *args, **kwargs):
        return gcloud(self.project, step, *args, **kwargs)

    def change(self, step, *args):
        require(self.apply, "missing-" + step)
        self.read(step, *args)

    def ensure(self, step, describe, create):
        value = self.read(step, *describe, optional=True)
        if value is None:
            self.change(step + "-create", *create)
            value = self.read(step + "-check", *describe)
        return value

    def preflight(self):
        p = self.read("project", "projects", "describe", self.project)
        require(p.get("name") == MARK and p.get("lifecycleState") == "ACTIVE"
                and p.get("projectId") == self.project and str(p.get("projectNumber")) == self.number,
                "target-mismatch")
        bill = self.read("billing", "billing", "projects", "describe", self.project)
        require(bill.get("billingEnabled") is True and bill.get("projectId") == self.project,
                "billing-not-linked")
        def services():
            items = self.read("apis", "services", "list", "--enabled")
            return {item["config"]["name"] for item in items}
        enabled = services()
        require(not enabled.intersection({"firebase.googleapis.com", "firebasehosting.googleapis.com",
                                          "fcm.googleapis.com"}), "shared-firebase")
        if APIS - enabled:
            self.change("apis-enable", "services", "enable", *sorted(APIS - enabled))
            require(APIS <= services(), "api-check")
        # The only project-wide grant is operation polling. All writes are
        # bound to individual resources after initial administrator creation.
        project = self.read("project-iam", "projects", "get-iam-policy", self.project)
        runtime = {"serviceAccount:" + self.email(x) for x in RUN}
        for binding in project.get("bindings", []):
            members = set(binding["members"])
            require(not members.intersection(runtime | {self.publisher, self.subject}),
                    "unexpected-project-grant")
            if self.deployer in members:
                require(binding["role"] == self.role + "EmlisReleaseOperation"
                        and not binding.get("condition"), "unexpected-deployer-grant")
        for kind in sorted(set(RUN.values())):
            entries = self.read("inventory-" + kind, "run", kind, "list", REGION_FLAG)
            require(isinstance(entries, list), "inventory-response")
            names = {x.get("metadata", {}).get("name") or x.get("name", "").split("/")[-1]
                     for x in entries}
            expected = {name for name, resource in RUN.items() if resource == kind}
            require(names <= expected and (not self.bind or names == expected), "inventory-" + kind)

    def registry(self):
        info = self.ensure("registry", [*AR, "describe", REGISTRY, AR_FLAG],
                           [*AR, "create", REGISTRY, AR_FLAG, "--repository-format=docker",
                            "--description=" + MARK, "--immutable-tags"])
        require(info.get("name") == f"projects/{self.project}/locations/{REGION}/repositories/{REGISTRY}"
                and info.get("format") == "DOCKER" and info.get("description") == MARK
                and info.get("dockerConfig", {}).get("immutableTags") is True
                and info.get("mode", "STANDARD_REPOSITORY") == "STANDARD_REPOSITORY",
                "registry-mismatch")

    def accounts(self):
        for account in (*RUN, PUBLISH, DEPLOY):
            email = self.email(account)
            info = self.ensure(account, [*SA, "describe", email],
                               [*SA, "create", account, "--display-name=" + MARK + " " + account])
            require(info.get("email") == email and not info.get("disabled")
                    and info.get("displayName") == MARK + " " + account, account + "-mismatch")
            keys = self.read("keys", *SA, "keys", "list", "--iam-account=" + email,
                             "--managed-by=user")
            require(keys == [], account + "-user-key")
        if self.bind:
            for role, permissions in ROLES.items():
                info = self.ensure(role, ["iam", "roles", "describe", role],
                                   ["iam", "roles", "create", role, "--title=" + role,
                                    "--permissions=" + ",".join(permissions), "--stage=GA"])
                require(not info.get("deleted") and info.get("stage") == "GA"
                        and set(info["includedPermissions"]) == set(permissions), role + "-mismatch")

    def federation(self):
        loc = "--location=global"
        pool = self.ensure("pool", [*WIP, "describe", POOL, loc],
                           [*WIP, "create", POOL, loc, "--display-name=" + MARK])
        require(pool.get("name") == self.pool and pool.get("state") == "ACTIVE"
                and not pool.get("disabled") and pool.get("displayName") == MARK
                and pool.get("mode", "FEDERATION_ONLY") in ("MODE_UNSPECIFIED", "FEDERATION_ONLY"),
                "pool-mismatch")
        flags = (loc, "--workload-identity-pool=" + POOL)
        group = (*WIP, "providers")
        path = self.pool + "/providers/" + PROVIDER
        providers = self.read("providers", *group, "list", *flags)
        require(isinstance(providers, list) and all(x["name"] == path for x in providers),
                "pool-shared")
        if not providers:
            self.change("provider-create", *group, "create-oidc", PROVIDER, *flags,
                        "--issuer-uri=" + ISSUER, "--attribute-condition=" + self.condition,
                        "--attribute-mapping=" + ",".join(k + "=" + v for k, v in self.mapping.items()))
        info = self.read("provider", *group, "describe", PROVIDER, *flags)
        oidc = info.get("oidc", {})
        require(info.get("name") == path and info.get("state") == "ACTIVE" and not info.get("disabled")
                and oidc.get("issuerUri") == ISSUER and not oidc.get("allowedAudiences")
                and oidc.get("discoveryUri", ISSUER + "/.well-known/openid-configuration")
                in ("", ISSUER + "/.well-known/openid-configuration")
                and not oidc.get("jwksJson") and info.get("attributeMapping") == self.mapping
                and info.get("attributeCondition") == self.condition, "provider-mismatch")

    def grant(self, name, group, target, member, role, *flags):
        def present():
            policy = self.read("iam-" + name, *group, "get-iam-policy", target, *flags)
            found = False
            for binding in policy.get("bindings", []):
                members = set(binding["members"])
                if group == SA:
                    require(members <= {member} and binding["role"] == role, "unexpected-sa-iam")
                if group == AR:
                    require(not members.intersection({"allUsers", "allAuthenticatedUsers"}),
                            "public-registry")
                if member in members:
                    require(binding["role"] == role and not binding.get("condition"), "iam-conflict-" + name)
                    found = True
            return found
        if not present():
            extra = [] if group in (AR, ("run", "jobs")) else ["--condition=None"]
            self.change("grant-" + name, *group, "add-iam-policy-binding", target, *flags,
                        "--member=" + member, "--role=" + role, *extra)
            require(present(), "verify-" + name)

    def run(self):
        self.preflight()
        self.registry()
        self.accounts()
        self.federation()
        self.grant("publisher", AR, REGISTRY, self.publisher, "roles/artifactregistry.writer", AR_FLAG)
        self.grant("deployer", AR, REGISTRY, self.deployer, "roles/artifactregistry.reader", AR_FLAG)
        if self.bind:
            self.grant("poll", ("projects",), self.project, self.deployer,
                       self.role + "EmlisReleaseOperation")
            for account, kind in RUN.items():
                self.grant(account, ("run", kind), account, self.deployer,
                           self.role + RUN_ROLES[kind], REGION_FLAG)
                self.grant("act-" + account, SA, self.email(account), self.deployer,
                           "roles/iam.serviceAccountUser")
        for account in (PUBLISH, DEPLOY):
            self.grant("github-" + account, SA, self.email(account), self.subject,
                       "roles/iam.workloadIdentityUser")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--number", required=True)
    parser.add_argument("--policy-sha", required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--bind", action="store_true")
    args = parser.parse_args()
    Setup(**vars(args)).run()
    print("Emlis-PRODUCTION-BOUND" if args.bind else "Emlis-PRODUCTION-PREPARED")


if __name__ == "__main__":
    try:
        main()
    except subprocess.TimeoutExpired:
        raise SystemExit("Emlis-STOP timeout")
    except Exception:
        raise SystemExit("Emlis-STOP response")
