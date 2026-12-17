"""Provisioning exercises only synthetic settings, responses and operators."""
from copy import deepcopy
import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
P = runpy.run_path(str(HERE / "create.py"))
ID = "emlis-prod-" + "a" * 16
NUM = "1234567890"
IMAGES = {r: "sha256:" + str(i) * 64 for i, r in enumerate(P["KINDS"], 1)}
TEST = {
    "project": ID, "number": NUM, "secrets": {
        r: {k: {"secret": f"emlis-{r}-" + k.lower().replace("_", "-"), "version": "1"}
            for k in keys} for r, keys in P["IMPORT"]["ALLOWED"].items()
    }
}


class Cloud:
    def __init__(self):
        self.calls = []
        self.existing = {}
        self.jobs = []
        self.account_mismatch = False
        self.bad_acl = False
        self.public = False
        self.reject = ""

    def query(self, url, body=None, optional=False):
        self.calls.append((url, body))
        path = urlsplit(url).path
        suffix = path.split("/")[-1]
        if url.startswith(P["CRM"]) and not url.endswith(":getIamPolicy"):
            return {"name": "projects/" + NUM, "projectId": ID, "displayName": "Emlis Production",
                    "state": "ACTIVE", "labels": {"emlis-managed": "production-v1"}}
        if url.startswith("https://cloudscheduler."):
            return {"jobs": self.jobs}
        if url.startswith(P["SM"]):
            name = path.removeprefix("/v1/")
            role = name.split("/secrets/emlis-")[1].split("-")[0]
            if "/versions/" in name:
                return {"name": name, "state": "ENABLED"}
            if ":getIamPolicy" in name:
                sa = f"serviceAccount:emlis-{role}@{ID}.iam.gserviceaccount.com"
                return {"bindings": [{"role": "roles/secretmanager.secretAccessor",
                                      "members": ["allUsers" if self.bad_acl else sa]}]}
            return {"name": name, "labels": {"emlis": "production", "role": role},
                    "replication": P["IMPORT"]["REPLICA"]}
        if url.endswith(":getIamPolicy"):
            return {"bindings": [{"members": ["allUsers"]}]} if self.public else {}
        if url.startswith("https://iam."):
            return {"email": suffix, "displayName": "Emlis Production " + suffix.split("@")[0],
                    "disabled": self.account_mismatch}
        if url.startswith(P["AR"]):
            return {"name": path.removeprefix("/v1/")}
        assert url.startswith(P["RUN"])
        if body is None:
            return self.existing.get(url) if optional else self.existing[url]
        query = parse_qs(urlsplit(url).query)
        name = query[suffix[:-1] + "Id"][0]
        if self.reject == name:
            return {"done": True, "error": {"code": 7}}
        if "validateOnly" not in query:
            target = url.split("?")[0] + "/" + name
            assert target not in self.existing
            self.existing[target] = dict(deepcopy(body), generation="1", observedGeneration="1",
                                         terminalCondition={"state": "CONDITION_SUCCEEDED"},
                                         latestReadyRevision="a", latestCreatedRevision="a")
        return {"done": True}


class Provision(unittest.TestCase):
    def setUp(self):
        self.cloud = Cloud()
        self.spec = P["plan"](TEST, IMAGES)

    def run_once(self):
        with redirect_stdout(io.StringIO()):
            return P["provision"](TEST, self.spec, self.cloud.query)

    def test_cli_offline(self):
        with TemporaryDirectory() as tmp:
            refs, images = Path(tmp) / "refs", Path(tmp) / "images"
            refs.write_text(json.dumps(TEST))
            images.write_text(json.dumps(IMAGES))
            proc = subprocess.run([sys.executable, "-B", HERE / "create.py", refs, images],
                                  env={}, capture_output=True)
            self.assertEqual(proc.returncode, 0)
            self.assertEqual(proc.stdout.strip(), b"Emlis-PRIVATE-PLAN offline only")
            self.assertFalse(proc.stderr)

    def test_project_and_digest_guards(self):
        for config, images in ((dict(TEST, project="unrelated"), IMAGES), (TEST, dict(IMAGES, api="latest")),
                               (TEST, dict(IMAGES, api=IMAGES["worker"])), (TEST, dict(IMAGES, extra="bad"))):
            with self.assertRaises(SystemExit):
                P["plan"](config, images)

    def test_no_literals_aliases_foreign_secrets_or_other_versions(self):
        for value in ["literal", {"secret": "x", "version": "1"},
                      {"secret": "emlis-worker-supabase-url", "version": "1"},
                      {"secret": "emlis-api-supabase-url", "version": "latest"},
                      {"secret": "emlis-api-supabase-url", "version": "2"},
                      {"secret": "emlis-api-supabase-url", "version": "1", "value": "bad"}]:
            config = deepcopy(TEST)
            config["secrets"]["api"]["SUPABASE_URL"] = value
            with self.assertRaises(SystemExit):
                P["plan"](config, IMAGES)

    def test_private_api_and_three_independent_mounts(self):
        api = self.spec["api"]
        self.assertEqual(api["ingress"], "INGRESS_TRAFFIC_INTERNAL_ONLY")
        self.assertFalse(api["invokerIamDisabled"])
        self.assertEqual(api["scaling"]["maxInstanceCount"], 1)
        task = api["template"]
        self.assertEqual(task["scaling"], {"minInstanceCount": 0, "maxInstanceCount": 1})
        self.assertEqual(len(task["volumes"]), 3)
        container, = task["containers"]
        self.assertTrue(container["resources"]["cpuIdle"])
        mounts = {mount["name"]: mount["mountPath"] for mount in container["volumeMounts"]}
        rendered = {entry["name"]: entry["value"] for entry in container["env"] if "value" in entry}
        for key, (mount, filename) in P["MOUNTS"].items():
            self.assertEqual(rendered.pop(key), mounts[mount] + "/" + filename)
        self.assertEqual(rendered, P["CLOSED"])
        self.assertEqual(rendered["EMLIS_STRIPE_PREMIUM_CHECKOUT_ENABLED"], "false")
        self.assertEqual(rendered["EMLIS_STRIPE_CHECKOUT_ENABLED"], "false")
        self.assertEqual(rendered["COCOLON_EMLIS_THREAD_MODE"], "read_only")
        self.assertNotIn("onrender.com", json.dumps(api))

    def test_worker_starts_paused_with_own_references_and_no_write_permission(self):
        task = self.spec["worker"]
        self.assertEqual(task["scaling"], {"manualInstanceCount": 0})
        env = {v["name"]: v for v in task["template"]["containers"][0]["env"]}
        for key in P["IMPORT"]["WORKER_FROM_API"]:
            self.assertEqual(env[key]["valueSource"]["secretKeyRef"], TEST["secrets"]["worker"][key])
        for key, value in P["WORKER_CLOSED"].items():
            self.assertEqual(env[key]["value"], value)
        self.assertNotIn("EMLIS_STRIPE_CHECKOUT_ENABLED", env)

    def test_create_once_no_invoke_no_access_to_secret_payload(self):
        self.assertEqual(self.run_once(), 4)
        self.assertEqual(self.run_once(), 0)
        self.assertEqual(len(self.cloud.existing), 4)
        posts = []
        for url, body in self.cloud.calls:
            self.assertNotIn(":run", url)
            self.assertNotIn(":access", url)
            self.assertNotIn(":setIamPolicy", url)
            if body is not None and not url.endswith(":getIamPolicy"):
                self.assertTrue(url.startswith(P["RUN"]))
                posts.append(url)
        self.assertEqual(len(posts), 8)
        self.assertTrue(all("validateOnly=true" in url for url in posts[:4]))
        self.assertEqual(self.spec["worker"]["scaling"], {"manualInstanceCount": 0})
        for role in ("push", "daily"):
            job = self.spec[role]
            self.assertFalse(set(job) & {"startExecutionToken", "runExecutionToken"})
            self.assertEqual(job["template"]["template"]["maxRetries"], 0)

    def test_volatile_validation_has_no_get_but_real_write_must_be_polled(self):
        path = f"projects/{ID}/locations/asia-northeast1/operations/"
        checked = []
        def query(url, body=None, optional=False):
            if "/operations/" in url:
                self.assertEqual(url, P["RUN"] + path + "real")
                checked.append(url)
                return {"done": True}
            result = self.cloud.query(url, body, optional)
            if body is not None and url.startswith(P["RUN"]):
                return {"name": path + ("temporary" if "validateOnly" in url else "real")}
            return result
        from unittest.mock import patch
        with patch("time.sleep"), redirect_stdout(io.StringIO()):
            self.assertEqual(P["provision"](TEST, self.spec, query), 4)
        self.assertEqual(len(checked), 4)
        for bad in ({}, {"name": "wrong"}, {"name": path+"temporary", "error":{"code":9}}):
            with self.assertRaises(SystemExit):
                P["validated"](bad, ID, NUM)

    def test_no_creates_when_preflight_fails(self):
        for key, value in (("jobs", ["existing"]), ("public", True), ("bad_acl", True),
                           ("account_mismatch", True), ("reject", "emlis-api")):
            with self.subTest(key=key):
                self.cloud = Cloud()
                setattr(self.cloud, key, value)
                with self.assertRaises(SystemExit):
                    self.run_once()
                self.assertFalse(self.cloud.existing)

    def test_no_reconfigure_when_state_changed(self):
        self.run_once()
        prior = deepcopy(self.cloud.existing)
        for role, change in (("api", {"invokerIamDisabled": True}), ("api", {"ingress": "INGRESS_TRAFFIC_ALL"}),
                             ("worker", {"scaling": {"manualInstanceCount": 1}}), ("push", {"executionCount": 1}),
                             ("daily", {"labels": {"emlis-role": "push"}})):
            self.cloud.existing = deepcopy(prior)
            self.cloud.calls.clear()
            url = next(url for url in prior if url.endswith("emlis-" + role))
            self.cloud.existing[url].update(change)
            with self.assertRaises(SystemExit):
                self.run_once()
            self.assertTrue(all(body is None or not url.startswith(P["RUN"]) for url, body in self.cloud.calls))

    def test_unknown_operation_never_follows_another_project(self):
        with self.assertRaises(SystemExit):
            P["wait"](self.cloud.query, {"name": "projects/other/locations/asia-northeast1/operations/4"}, ID, NUM)
        self.assertEqual(self.cloud.calls, [])


if __name__ == "__main__":
    unittest.main()
