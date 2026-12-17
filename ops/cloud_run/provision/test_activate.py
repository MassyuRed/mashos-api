"""Simulated Cloud Run resources. No live credentials or network required."""
from copy import deepcopy
from datetime import timedelta
import json
from pathlib import Path
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

HERE = Path(__file__).resolve().parent
A = runpy.run_path(str(HERE / "activate.py"))
T = runpy.run_path(str(HERE / "test_create.py"))
CONFIG, IMAGES, ID = T["TEST"], T["IMAGES"], T["ID"]
S, P = A["S"], A["P"]


class Cloud(T["Cloud"]):
    def __init__(self):
        super().__init__()
        self.docs = P["plan"](CONFIG, IMAGES)
        self.patches = []
        self.untrusted = False
        self.fail = False
        for role, doc in self.docs.items():
            doc.update(name=A["endpoint"](CONFIG, role).removeprefix(P["RUN"]), uid=role, etag="a",
                       terminalCondition={"state": "CONDITION_SUCCEEDED"}, generation="1",
                       observedGeneration="1", latestCreatedRevision="r1", latestReadyRevision="r1")
            if role in ("api", "worker"):
                doc["trafficStatuses" if role == "api" else "instanceSplitStatuses"] = [
                    {"revision": "r1", "percent": 100}]

    def query(self, url, body=None, method=None):
        if url.endswith("/locations?pageSize=100"):
            return {"locations": [{"locationId": P["REGION"]}, {"locationId": "us-central1"}]}
        if not url.startswith(P["RUN"]):
            return super().query(url, body)
        role = url.rsplit("/emlis-", 1)[1].split("?")[0].split(":")[0]
        doc = self.docs[role]
        if ":getIamPolicy" in url:
            who = "allUsers" if self.untrusted else f"serviceAccount:emlis-deployer@{ID}.iam.gserviceaccount.com"
            return {"bindings": [{"role": f'projects/{ID}/roles/EmlisRelease{A["ROLES"][role]}',
                                  "members": [who]}]}
        if method is None:
            return deepcopy(doc)
        assert method == "PATCH" and body["etag"] == doc["etag"] and doc["name"] == body["name"]
        self.patches.append((url, body))
        if self.fail:
            return {"done": True, "error": {"code": 9}}
        if role == "worker":
            assert url.endswith("?updateMask=template.containers,scaling")
            doc["scaling"] = body["scaling"]
        else:
            assert url.endswith("?updateMask=template.containers,template.scaling")
        doc["template"].update(body["template"])
        doc["etag"] += "b"
        doc["generation"] = doc["observedGeneration"] = str(int(doc["generation"]) + 1)
        return {"done": True}


class Activation(unittest.TestCase):
    def setUp(self):
        self.cloud = Cloud()

    def step(self, action, ack=None):
        return A["transition"](self.cloud.query, CONFIG, IMAGES, action, ack)

    def signed(self, action):
        ack = self.step(action)
        ack.update({k: True for k, v in ack.items() if v is False})
        ack["approved_at"] = S["now"]().isoformat(timespec="seconds")
        return ack

    def test_offline(self):
        with TemporaryDirectory() as root:
            refs, images = Path(root) / "refs", Path(root) / "images"
            refs.write_text(json.dumps(CONFIG))
            images.write_text(json.dumps(IMAGES))
            result = subprocess.check_output([sys.executable, "-IB", HERE / "activate.py",
                                              refs, images, "enable-worker"])
            self.assertIn(b"OFFLINE", result)

    def test_step_order_and_rollback(self):
        with self.assertRaises(SystemExit):
            self.step("enable-api")
        with self.assertRaises(SystemExit):
            self.step("close-worker")
        for action in A["BEFORE"]:
            ack = self.signed(action)
            self.step(action, ack)
            with self.assertRaises(SystemExit):
                self.step(action, ack)
            api = self.cloud.docs["api"]
            self.assertEqual(api["ingress"], "INGRESS_TRAFFIC_INTERNAL_ONLY")
            self.assertFalse(api["invokerIamDisabled"])
            self.assertEqual(api["scaling"]["maxInstanceCount"], 1)
            self.assertEqual(api["template"]["scaling"]["minInstanceCount"], int(action == "enable-api"))
            container = api["template"]["containers"][0]
            self.assertEqual(container["resources"]["cpuIdle"], action != "enable-api")
            self.assertEqual([i["value"] for i in container["env"] if i["name"].endswith("_CHECKOUT_ENABLED")],
                             ["false", "false"])
            self.assertEqual(self.cloud.docs["worker"]["scaling"]["manualInstanceCount"],
                             int(action != "close-worker"))
        self.assertEqual(len(self.cloud.patches), 4)
        self.assertTrue(all(set(body) <= {"template", "name", "etag", "scaling"}
                            for _, body in self.cloud.patches))

    def test_approval(self):
        action = "enable-worker"
        ack = self.signed(action)
        for k, value in ack.items():
            with self.subTest(field=k), self.assertRaises(SystemExit):
                self.step(action, {**ack, k: 1 if value is True else "wrong"})
        for delta in (-20, 1):
            with self.assertRaises(SystemExit):
                self.step(action, dict(ack, approved_at=(S["now"]() + timedelta(minutes=delta)
                                                         ).isoformat(timespec="seconds")))
        self.cloud.docs["daily"]["etag"] = "changed"
        with self.assertRaises(SystemExit):
            self.step(action, ack)
        self.assertFalse(self.cloud.patches)

    def test_project_acl_and_scheduler(self):
        for key, value in (("public", True), ("untrusted", True), ("jobs", [{}])):
            self.cloud = Cloud()
            setattr(self.cloud, key, value)
            with self.subTest(key=key), self.assertRaises(SystemExit):
                self.step("enable-worker")
            self.assertFalse(self.cloud.patches)

    def test_disallow_drift(self):
        for key in ("image", "ingress", "worker", "state", "name", "purchase"):
            self.cloud = Cloud()
            docs = self.cloud.docs
            if key == "image":
                docs["push"]["template"]["template"]["containers"][0]["image"] += "-other"
            elif key == "ingress":
                docs["api"]["ingress"] = "INGRESS_TRAFFIC_ALL"
            elif key == "worker":
                docs["worker"]["scaling"]["manualInstanceCount"] = 1
            elif key == "name":
                docs["worker"]["name"] = "projects/other"
            elif key == "purchase":
                next(i for i in docs["api"]["template"]["containers"][0]["env"]
                     if i["name"] == "EMLIS_STRIPE_CHECKOUT_ENABLED")["value"] = "true"
            else:
                docs["worker"]["reconciling"] = True
            with self.subTest(key=key), self.assertRaises((SystemExit, A["R"]["Stop"])):
                self.step("enable-worker")
            self.assertFalse(self.cloud.patches)

    def test_ambiguous_write_never_repeated(self):
        self.cloud.fail = True
        with self.assertRaises(SystemExit):
            self.step("enable-worker", self.signed("enable-worker"))
        self.assertEqual(len(self.cloud.patches), 1)


class WorkerLimit(unittest.TestCase):
    def step(self, action, limit, **options):
        return A["transition"](self.cloud.query, CONFIG, IMAGES, action, limit=limit, **options)

    def approved(self, action, limit):
        ack = self.step(action, limit)
        self.assertEqual(ack["initial_concurrency"], limit)
        ack.update({k: True for k, v in ack.items() if v is False})
        ack["approved_at"] = S["now"]().isoformat(timespec="seconds")
        return ack

    def test_handoff_and_close(self):
        for limit in (1,4,8):
            self.cloud = Cloud()
            def settings(role):
                return A["R"]["container"](role,self.cloud.docs[role])["env"]
            original = deepcopy(settings("worker"))
            for action in ("enable-worker","enable-api","close-api","close-worker"):
                self.step(action, limit, ack=self.approved(action, limit))
                for role in ("api","push","daily"):
                    self.assertFalse(any(v["name"] == A["LIMIT"] for v in settings(role)))
                self.assertEqual([v for v in settings("worker") if v["name"] == A["LIMIT"]],
                    [{"name": A["LIMIT"], "value":str(limit)}] if action != "close-worker" and limit > 1 else [])
            self.assertEqual(settings("worker"),original)

    def test_input_before_access(self):
        self.cloud=Cloud()
        for value in (0,21,-1,"4",True,4.0):
            with self.assertRaisesRegex(SystemExit,"initial-concurrency"):
                A["transition"](None, CONFIG, IMAGES, "enable-worker",limit=value)
        ack=self.approved("enable-worker",4)
        with self.assertRaisesRegex(SystemExit,"cutover-approval"):
            self.step("enable-worker",8,ack=ack)
        self.assertEqual(self.cloud.patches,[])

    def test_bridge_cap_on_activation_only(self):
        for action in ("enable-worker","enable-api"):
            for limit in range(9,21):
                self.assertRaisesRegex(SystemExit,"initial-concurrency-bridge",A["transition"],
                                       None,CONFIG,IMAGES,action,limit=limit)
        self.cloud=Cloud()
        # Simulate a previous worker by constructing its exact legacy state.
        self.step("enable-worker",8,ack=self.approved("enable-worker",8))
        env=A["R"]["container"]("worker",self.cloud.docs["worker"])["env"]
        next(v for v in env if v["name"]==A["LIMIT"])["value"]="20"
        self.step("close-worker",20,ack=self.approved("close-worker",20))
        self.assertEqual(self.cloud.docs["worker"]["scaling"]["manualInstanceCount"],0)

    def test_drift_blocks_next_operation(self):
        self.cloud=Cloud()
        self.step("enable-worker",4,ack=self.approved("enable-worker",4))
        with self.assertRaisesRegex(SystemExit,"worker-template"):
            self.step("enable-api",1)
        env=A["R"]["container"]("worker",self.cloud.docs["worker"])["env"]
        env.append({"name":A["LIMIT"],"value":"4"})
        with self.assertRaisesRegex(SystemExit,"worker-template"):
            self.step("enable-api",4)
        self.assertEqual(len(self.cloud.patches),1)

    def test_routine_release_preserves_limit(self):
        self.cloud=Cloud()
        self.step("enable-worker",8,ack=self.approved("enable-worker",8))
        worker=self.cloud.docs["worker"]
        container=A["R"]["container"]
        body,mask=A["R"]["patch"]("worker",worker,image="placeholder")
        self.assertEqual(mask,"template.containers")
        self.assertEqual(container("worker",body)["env"],container("worker",worker)["env"])
