"""A real offline staging pass followed by metadata-only trial preflight."""
import json
from pathlib import Path
import runpy
import subprocess
import sys
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

HERE = Path(__file__).resolve().parent
M = runpy.run_path(str(HERE / "measure_tokyo.py"))
T = runpy.run_path(str(HERE / "test_stage.py"))
P = M["P"]
OFFLINE = M["G"]["FIRST"]["OFFLINE"]
CONFIG = OFFLINE["config"](T["P"], T["N"])
BASE = P["SM"] + "projects/" + T["N"] + "/secrets"
DB = "emlis-worker-supabase-service-role-key"
WORKER = "serviceAccount:emlis-worker@" + T["P"] + ".iam.gserviceaccount.com"


class Sealed(unittest.TestCase):
    def setUp(self):
        self.fixture = T["Stage"]()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.fixture.stage()
        self.fixture.assert_sealed()
        self.rows = self.fixture.manager.rows
        self.fixture.manager.writes.clear()
        self.listing = dict(secrets=[row["meta"] for row in self.rows.values()])
        self.policy = {"bindings": [{"role": "roles/owner", "members": ["user:owner@example.invalid"]}]}
        pins = json.loads((HERE / "private_images.json").read_bytes())
        self.docs = OFFLINE["plan"](T["P"], T["N"], pins)
        for doc in self.docs.values():
            doc.update(generation="1", observedGeneration="1", latestReadyRevision="r1",
                       latestCreatedRevision="r1", terminalCondition={"state": "CONDITION_SUCCEEDED"})
        self.enterContext(patch.dict(M["G"], inspect=lambda *_: ("enabled", [], ())))
        self.urls = []

    def query(self, url, body=None):
        self.urls.append(url)
        if url == P["CRM"] + "projects/" + T["N"] + ":getIamPolicy":
            self.assertEqual(body, {"options": {"requestedPolicyVersion": 3}})
            return self.policy
        self.assertIsNone(body)
        if url.startswith(M["location"](CONFIG) + "?"):
            return dict(jobs=[dict(name="emlis-push"), dict(name="emlis-daily")])
        if url.startswith(M["RUN"]):
            return self.docs[url.rsplit("emlis-", 1)[1]]
        if url.startswith(BASE + "?"):
            return self.listing
        self.assertTrue(url.startswith(BASE + "/"))
        path = url.removeprefix(BASE)
        key = path[1:].split(":")[0].split("/")[0]
        if path.endswith(":getIamPolicy?options.requestedPolicyVersion=3"):
            return self.rows[key]["policy"]
        self.assertIn(key, {r["secret"] for r in M["NAMES"].values()})
        if path == "/" + key + "/versions?pageSize=2":
            return {"versions": self.rows[key]["versions"]}
        self.assertEqual(path, "/" + key)
        return self.rows[key]["meta"]

    def check(self):
        with M["sealed_guard"]():
            M["closed"](self.query, CONFIG)

    def test_only_the_original_ai_references_are_available(self):
        self.check()
        self.assertEqual(sum(":getIamPolicy?" in url for url in self.urls), 85)
        self.assertEqual(sum("/versions?" in url for url in self.urls), 3)
        self.assertFalse(self.fixture.manager.writes)
        self.assertFalse(any(":access" in url for url in self.urls))
        stamp = "m" + "a" * 14
        image = M["I"]["HOST"] + "/" + T["P"] + "/emlis-measure-" + stamp + "/trial@sha256:" + "e"*64
        spec = M["job"](CONFIG, stamp, image, M["NAMES"])
        task = spec["template"]["template"]
        self.assertFalse(task.get("volumes"))
        unit, = task["containers"]
        self.assertEqual({e["name"]: e["valueSource"]["secretKeyRef"] for e in unit["env"]}, M["NAMES"])

    def test_unknown_incomplete_or_duplicate_setting_never_passes(self):
        rows = self.listing["secrets"]
        extra = {"name": "projects/" + T["N"] + "/secrets/emlis-worker-emlis-web-push-allowed-user-ids"}
        for update in (dict(nextPageToken="more"), dict(secrets=rows[:-1]),
                       dict(secrets=rows + [extra]), dict(secrets=rows + [rows[0]])):
            with patch.dict(self.listing, update):
                self.assertRaisesRegex(SystemExit, "other-settings", self.check)
        with patch.dict(self.rows[DB]["meta"], annotations={"emlis-import": "f" * 32}):
            self.assertRaisesRegex(SystemExit, "sealed-identity", self.check)
        receipt = self.fixture.private / ("sealed-" + DB)
        receipt.chmod(0o644)
        self.assertRaisesRegex(SystemExit, "sealed-file", self.check)
        receipt.unlink()
        self.assertRaisesRegex(SystemExit, "sealed-receipts", self.check)

    def test_drift_in_either_policy_layer_stops(self):
        grant = dict(role=P["IMPORT"]["ACCESSOR"], members=[WORKER])
        with patch.dict(self.policy, bindings=[grant]):
            self.assertRaisesRegex(SystemExit, "project-wide-runtime-role", self.check)
        for update in (dict(bindings=[grant]), dict(etag="changed")):
            with patch.dict(self.rows[DB]["policy"], update):
                self.assertRaisesRegex(SystemExit, "sealed-access", self.check)
        ai = next(iter(M["NAMES"].values()))["secret"]
        with patch.dict(self.rows[ai]["policy"], bindings=[]):
            self.assertRaisesRegex(SystemExit, "ai-policy", self.check)
        with patch.dict(self.rows[ai]["versions"][0], state="DISABLED"):
            self.assertRaisesRegex(SystemExit, "ai-version", self.check)

    def test_policy_read_failure_propagates(self):
        def denied(url, body=None):
            if DB + ":getIamPolicy" in url:
                raise HTTPError(url, 403, "denied", {}, None)
            return self.query(url, body)
        with self.assertRaises(HTTPError):
            M["closed"](denied, CONFIG)

    def test_preexisting_attachment_or_partial_connection_stops(self):
        env = self.docs["worker"]["template"]["containers"][0]["env"]
        env.append(dict(name="OTHER", valueSource={"secretKeyRef": dict(secret=DB, version="1")}))
        self.assertRaisesRegex(SystemExit, "worker-template", self.check)
        env.pop()
        for name in ("refs.json", "pending-import"):
            path = self.fixture.private / name
            path.touch()
            self.assertRaisesRegex(SystemExit, "link-incomplete", self.check)
            path.unlink()

    def test_pre_stage_installation_still_works(self):
        for path in self.fixture.private.glob("sealed-*"):
            path.unlink()
        self.listing["secrets"] = [self.rows[ref["secret"]]["meta"] for ref in M["NAMES"].values()]
        self.check()
        self.listing["secrets"].append(self.rows[DB]["meta"])
        self.assertRaisesRegex(SystemExit, "other-settings", self.check)

    def test_link_exclusion_and_kernel_release_on_lost_shell(self):
        with M["sealed_guard"]():
            self.assertRaisesRegex(SystemExit, "link-running", self.fixture.apply)
        # Kill the owner without a finally handler. The lock must not persist.
        code = """import os,runpy,sys
os.environ["HOME"]=sys.argv[2]
with runpy.run_path(sys.argv[1])["sealed_guard"]():
    print("held", flush=True)
    sys.stdin.readline()
"""
        with subprocess.Popen([sys.executable, "-IB", "-c", code, str(HERE / "measure_tokyo.py"),
                               str(self.fixture.root)], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
            try:
                self.assertEqual(child.stdout.readline(), b"held\n")
                self.assertRaisesRegex(SystemExit, "link-running", self.check)
            finally:
                child.kill()
        self.check()
