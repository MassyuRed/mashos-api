"""First credential attachment with synthetic control-plane responses only."""
from copy import deepcopy
import json
from pathlib import Path
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

HERE = Path(__file__).resolve().parent
T = runpy.run_path(str(HERE / "test_activate.py"))
M = runpy.run_path(str(HERE / "attach.py"))
CONFIG, IMAGES = T["CONFIG"], T["IMAGES"]
P, R = M["P"], M["R"]


class Cloud(T["Cloud"]):
    def __init__(self):
        super().__init__()
        initial, self.real = M["plans"](CONFIG, IMAGES)
        for r, spec in initial.items():
            self.docs[r].update(spec)
        self.checked = []
        self.reject_validate = self.reject_patch = self.missing = None
        self.disabled_secret = False

    def query(self, url, body=None, method=None):
        assert ":access" not in url and ":run" not in url and ":setIamPolicy" not in url
        if url.startswith(P["SM"]) and "/versions/" in url and self.disabled_secret:
            return {"name": url.removeprefix(P["SM"]), "state": "DISABLED"}
        if method is None:
            assert body is None or url.endswith(":getIamPolicy")
            if self.missing and url.endswith("/emlis-" + self.missing):
                return None
            return super().query(url, body)
        role = url.split("?")[0].rsplit("/emlis-", 1)[1]
        doc = self.docs[role]
        assert method == "PATCH" and doc["etag"] == body["etag"] and body["name"] == doc["name"]
        assert "scaling" not in body and "ingress" not in body
        assert not {"startExecutionToken", "runExecutionToken"} & set(body)
        if role in {"push", "daily"}:
            assert "updateMask" not in url and doc["labels"] == body["labels"]
        else:
            mask = "template.containers,template.volumes"
            assert url.split("updateMask=")[1].split("&")[0] == mask
        if "validateOnly=true" in url:
            self.checked.append(role)
            return {"done": True, "error": {"code": 9} if role == self.reject_validate else None}
        self.patches.append(role)
        if role == self.reject_patch:
            return {"done": True, "error": {"code": 9}}
        doc["template"].update(deepcopy(body["template"]))
        doc["etag"] += "b"
        doc["generation"] = doc["observedGeneration"] = "2"
        return {"done": True}


class Attach(unittest.TestCase):
    def setUp(self):
        self.cloud = Cloud()

    def run_attach(self, apply=True):
        return M["attach"](self.cloud.query, CONFIG, IMAGES, apply)

    def test_offline_cli(self):
        with TemporaryDirectory() as td:
            refs, images = Path(td) / "refs", Path(td) / "images"
            refs.write_text(json.dumps(CONFIG))
            images.write_text(json.dumps(IMAGES))
            result = subprocess.check_output([sys.executable, "-IB", HERE / "attach.py", refs, images])
            self.assertIn(b"OFFLINE", result)
            self.assertNotIn(b"SUPABASE", result)

    def test_inspect_only_then_attach_once(self):
        roles = list(P["KINDS"])
        self.assertEqual(self.run_attach(False), roles)
        self.assertFalse(self.cloud.patches or self.cloud.checked)
        self.assertEqual(self.run_attach(), roles)
        self.assertEqual(self.cloud.checked, roles)
        self.assertEqual(self.cloud.patches, roles)
        for role, doc in self.cloud.docs.items():
            P["check_state"](role, self.cloud.real[role], doc)
            self.assertNotIn(".invalid", json.dumps(doc))
            env = R["container"](role, doc)["env"]
            flags = {item["name"]: item.get("value") for item in env}
            self.assertIsNone(flags["SUPABASE_SERVICE_ROLE_KEY"])
            if role == "api":
                self.assertTrue(P["CLOSED"].items() <= flags.items())
                self.assertEqual(len(R["unit"](role, doc)["volumes"]), 3)
            if role == "worker":
                self.assertEqual(doc["scaling"]["manualInstanceCount"], 0)
            if role in ("push", "worker"):
                self.assertEqual(len(R["unit"](role, doc)["volumes"]), 1)
        self.assertEqual(self.run_attach(), [])
        self.assertEqual(self.cloud.patches, roles)

    def test_import_and_identity_required(self):
        for field, value in (("disabled_secret", True), ("bad_acl", True), ("account_mismatch", True),
                             ("untrusted", True), ("public", True), ("jobs", [{}])):
            self.cloud = Cloud()
            setattr(self.cloud, field, value)
            with self.subTest(check=field), self.assertRaises(SystemExit):
                self.run_attach()
            self.assertFalse(self.cloud.checked or self.cloud.patches)

    def test_unexpected_resources_rejected(self):
        for check in ("missing", "worker", "API", "job", "token", "etag", "partial", "placeholder"):
            self.cloud = Cloud()
            docs = self.cloud.docs
            if check == "missing":
                self.cloud.missing = "daily"
            elif check == "worker":
                docs["worker"]["scaling"]["manualInstanceCount"] = 1
            elif check == "API":
                docs["api"]["ingress"] = "INGRESS_TRAFFIC_ALL"
            elif check == "job":
                docs["daily"]["executionCount"] = 1
            elif check == "token":
                docs["push"]["runExecutionToken"] = "unexpected"
            elif check == "etag":
                del docs["api"]["etag"]
            elif check == "partial":
                R["container"]("worker", docs["worker"])["env"].append(
                    R["container"]("worker", self.cloud.real["worker"])["env"][0])
            else:
                R["container"]("api", docs["api"])["env"][-1]["value"] = "other"
            with self.subTest(check=check), self.assertRaises(SystemExit):
                self.run_attach()
            self.assertFalse(self.cloud.checked or self.cloud.patches)

    def test_validation_before_any_write_and_manual_resume(self):
        self.cloud.reject_validate = "api"
        with self.assertRaises(SystemExit):
            self.run_attach()
        self.assertFalse(self.cloud.patches)
        self.cloud.reject_validate = None
        self.cloud.reject_patch = "worker"
        with self.assertRaises(SystemExit):
            self.run_attach()
        self.assertEqual(self.cloud.patches, ["push", "daily", "worker"])
        self.cloud.reject_patch = None
        self.assertEqual(self.run_attach(), ["worker", "api"])
        self.assertEqual(self.cloud.patches, ["push", "daily", "worker", "worker", "api"])
