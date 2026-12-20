"""Trusted workflow entry. No checkout or execution of caller-controlled scripts."""
import base64
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile
import time
from urllib import parse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from rollout import check, Stop, current, ready, switch, image_base, DIGEST, HOST, ROLES, LOCATION
transport = runpy.run_path(str(HERE.parent / 'tokyo_probe.py'))
auth = runpy.run_path(str(HERE.parent / 'access' / 'bootstrap.py'))
build = runpy.run_path(str(HERE.parent / 'release' / 'build.py'))
http, docker = transport["http"], transport["docker"]
SHA = r"[0-9a-f]{40}"
PLAN = "ops/cloud_run/request.json"
REGISTRY = "emlis-production"


def git(*args):
    return subprocess.run(["git", "--no-replace-objects", *args], check=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=150,
                          env={"PATH": os.environ["PATH"], "HOME": os.environ["HOME"],
                               "GIT_TERMINAL_PROMPT": "0"}).stdout.decode().strip()


def unique(pairs):
    check(len(dict(pairs)) == len(pairs), "duplicate fields")
    return dict(pairs)


def parse_request(raw):
    check(len(raw) <= 2048, "request size")
    plan = json.loads(raw, object_pairs_hook=unique)
    check(type(plan) is dict and type(plan.get("serial")) is int and plan["serial"] > 0, "request")
    action = plan.get("action")
    fields = {"serial", "action"}
    if action in ("rehearse", "publish"):
        fields.add("sources")
        sources = plan["sources"]
        check(type(sources) is dict and sources and set(sources) <= set(ROLES)
              and all(re.fullmatch(SHA, sha) for sha in sources.values()), "source pins")
    elif action == "replace":
        fields.update(("role", "before", "after"))
        check(plan["role"] in ROLES and plan["before"] != plan["after"]
              and all(re.fullmatch(DIGEST, plan[k]) for k in ("before", "after")), "single role")
    else:
        check(action in ("connect", "inspect"), "operation")
    check(set(plan) == fields, "unknown fields")
    return plan


def request():
    sha = os.environ["GITHUB_SHA"]
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_bytes())
    prev = event["before"]
    check(re.fullmatch(SHA, sha) and re.fullmatch(SHA, prev) and event["after"] == sha
          and not event.get("forced") and not event.get("deleted"), "event")
    # The command must still be at the tip of the dedicated branch.
    git("fetch", "--no-tags", "--depth=2", "origin", auth["REF"])
    check(git("rev-parse", "FETCH_HEAD") == sha and git("show", "-s", "--format=%P", sha) == prev,
          "stale or combined push")
    plan = parse_request(git("show", sha + ":" + PLAN))
    if plan["action"] != "rehearse":
        check(git("diff", "--name-only", prev, sha) == PLAN, "mixed changes")
        old = parse_request(git("show", prev + ":" + PLAN))
        check(plan["serial"] == old["serial"] + 1, "sequence")
    return plan


def assertion(audience):
    url = os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"]
    p = parse.urlsplit(url)
    check(p.scheme == "https" and p.hostname.endswith(".actions.githubusercontent.com"), "issuer")
    url += ("&" if p.query else "?") + parse.urlencode({"audience": audience})
    jwt = http(url, os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"])["value"]
    claims = json.loads(base64.urlsafe_b64decode(jwt.split(".")[1] + "==="))
    pin = git("rev-parse", "HEAD")
    _, condition = auth["identity"](pin)
    # The same allowlist is independently enforced by Google STS.
    pairs = re.findall(r"string\(assertion\.(\w+)\) == '([^']+)'", condition)
    check(len(pairs) == 11, "policy fields")
    for key, value in pairs:
        check(str(claims.get(key)) == value, "identity " + key)
    check(claims["aud"] == audience and claims["iss"] == auth["ISSUER"]
          and claims["job_workflow_sha"] == pin and claims["workflow_sha"] == claims["sha"]
          and claims["sha"] == os.environ["GITHUB_SHA"]
          and str(claims["run_id"]) == os.environ["GITHUB_RUN_ID"]
          and str(claims["run_attempt"]) == "1", "identity")
    return jwt


class Cloud:
    def __init__(self, target):
        check(re.fullmatch(r"[1-9][0-9]{4,19}:emlis-prod-[0-9a-f]{16}", target), "missing production target")
        self.number, self.project = target.split(":")
        check(sha256(self.project.encode()).hexdigest() != auth["VALIDATION"], "trial")
        self.provider = ("//iam.googleapis.com/projects/" + self.number +
                         "/locations/global/workloadIdentityPools/emlis-production/providers/github")
        self.location = f"projects/{self.project}/locations/{LOCATION}"
        self.registry = transport["AR"] + self.location + "/repositories/" + REGISTRY
        self.cache = {}

    def token(self, identity):
        check(identity in ("publisher", "deployer"), "account")
        if self.cache.get(identity, (0,))[0] < time.monotonic():
            scope = transport["SCOPE"]
            jwt = assertion("https:" + self.provider)
            sts = http("https://sts.googleapis.com/v1/token", body={
                "audience": self.provider, "grantType": "urn:ietf:params:oauth:grant-type:token-exchange",
                "subjectTokenType": "urn:ietf:params:oauth:token-type:jwt", "subjectToken": jwt,
                "requestedTokenType": "urn:ietf:params:oauth:token-type:access_token", "scope": scope})
            account = f"emlis-{identity}@{self.project}.iam.gserviceaccount.com"
            key = http("https://iamcredentials.googleapis.com/v1/projects/-/serviceAccounts/" +
                       account + ":generateAccessToken", sts["access_token"],
                       {"scope": [scope], "lifetime": "600s"})["accessToken"]
            self.cache[identity] = (time.monotonic() + 350, key)
        return self.cache[identity][1]

    def check_access(self):
        for identity in ("publisher", "deployer"):
            r = http(self.registry, self.token(identity))
            check(r["format"] == "DOCKER" and r["description"] == auth["MARK"]
                  and r["dockerConfig"]["immutableTags"] is True, "registry identity")
        print("PRODUCTION_IDENTITY_OK", flush=True)

    def has_image(self, role, digest):
        check(role in ROLES and re.fullmatch(DIGEST, digest), "image")
        path = "/packages/emlis-" + role + "/versions/" + digest
        item = http(self.registry + path, self.token("deployer"))
        check(item["name"].endswith("/repositories/" + REGISTRY + path), "image not found")

    def publish(self, images):
        result = {}
        with tempfile.TemporaryDirectory() as config:
            docker("login", "--username", "oauth2accesstoken", "--password-stdin", "https://" + HOST,
                   data=self.token("publisher").encode(), config=config)
            for role, iid in images.items():
                tag = image_base(self.project, role) + ":r" + os.environ["GITHUB_RUN_ID"]
                docker("tag", iid, tag, config=config)
                out = docker("push", tag, config=config)
                digest = re.search(r"digest: (sha256:[0-9a-f]{64})", out)[1]
                self.has_image(role, digest)
                result[role] = digest
        print("PUBLISHED", json.dumps(result, sort_keys=True), flush=True)

    def endpoint(self, role):
        return transport["RUN"] + self.location + "/" + ROLES[role] + "/emlis-" + role

    def read(self, role):
        doc = http(self.endpoint(role), self.token("deployer"))
        check(doc["name"].split("/")[1] in (self.number, self.project), "project mismatch")
        return doc

    def write(self, role, data, mask):
        url = self.endpoint(role) + ("?updateMask=" + mask if mask else "")
        op = http(url, self.token("deployer"), data, "PATCH")
        check(re.fullmatch(r"projects/(" + self.project + "|" + self.number + ")/locations/" +
                           LOCATION + r"/operations/[A-Za-z0-9_-]+", op["name"]), "operation scope")
        for _ in range(100):
            if op.get("done"):
                check("error" not in op, "operation failed")
                return
            time.sleep(3)
            op = http(transport["RUN"] + op["name"], self.token("deployer"))
        raise Stop("operation pending")

    @staticmethod
    def wait_shutdown():
        time.sleep(15)

    def health(self, doc):
        if doc.get("ingress") == "INGRESS_TRAFFIC_INTERNAL_ONLY":
            probe = doc["template"]["containers"][0].get("startupProbe", {})
            check(not doc.get("invokerIamDisabled") and
                  probe.get("httpGet", {}).get("path") == "/healthz", "private startup probe missing")
            print("PRIVATE_REVISION_READY_EXTERNAL_API_NOT_TESTED", flush=True)
            return
        # Never send a cloud token to an application endpoint.
        origin = f"https://emlis-api-{self.number}.{LOCATION}.run.app"
        check(origin in [doc.get("uri"), *doc.get("urls", [])], "canonical endpoint")
        # Cloud Run reserves some public paths ending in z. Keep /healthz inside the container.
        bootstrap = http(origin + "/app/bootstrap")
        check(isinstance(bootstrap, dict) and isinstance(bootstrap.get("feature_flags"), dict), "bootstrap")
        try:
            http(origin + "/emotion/piece/history")
        except transport["error"].HTTPError as e:
            check(e.code == 401, "authentication")
        else:
            raise Stop("history not protected")


def build_images(plan):
    images = {}
    for role, source in plan["sources"].items():
        git("fetch", "--no-tags", "--depth=1", "origin", source)
        check(git("rev-parse", "FETCH_HEAD") == source, "source")
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "image"
            build["build"](role, source, directory)
            iid = docker("build", "--quiet", str(directory)).splitlines()[-1]
            check(re.fullmatch(DIGEST, iid), "local image")
            docker("run", "--rm", "--network=none", "--cap-drop=ALL", "--read-only",
                   "--tmpfs", "/tmp", "--entrypoint", "python", iid, "-B", "verify.py")
            images[role] = iid
            print("OFFLINE_OK", role, source, flush=True)
    return images


def main():
    plan = request()
    assertion("https://github.com/MassyuRed/mashos-api/emlis-policy-check")
    action = plan["action"]
    print("POLICY_IDENTITY_OK", action, plan["serial"], flush=True)
    if action == "rehearse":
        build_images(plan)
        print("REHEARSAL_OK_NO_GOOGLE_ACCESS")
        return
    cloud = Cloud(os.environ.pop("TARGET", ""))
    cloud.check_access()
    if action == "publish":
        images = build_images(plan)
        check(request() == plan, "request superseded")
        cloud.publish(images)
    elif action == "inspect":
        for role in ROLES:
            doc = cloud.read(role)
            digest = current(cloud.project, role, doc)
            print("OBSERVED", role, digest, flush=True)
            ready(role, doc)
            if role == "api":
                cloud.health(doc)
    elif action == "replace":
        check(request() == plan, "request superseded")
        role = plan["role"]
        print("REPLACING", role, plan["before"], plan["after"], flush=True)
        print("VERIFIED", role, switch(cloud, role, plan["before"], plan["after"]), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Stop as e:
        sys.exit("Emlis-STOP " + str(e))
    except BaseException as e:
        # Do not expose cloud errors: they can contain identifiers and settings.
        sys.exit("Emlis-STOP " + type(e).__name__ + " " + str(getattr(e, "code", ""))[:3])
