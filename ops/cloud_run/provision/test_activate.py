"""Simulated Cloud Run resources. No live credentials or network required."""
from copy import deepcopy
import io
from unittest.mock import Mock, patch
from urllib.error import HTTPError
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
        self.executions = {}
        self.trigger = False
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
        if "/executions?" in url:
            assert body is None and method is None and "fields=" in url and "template" not in url
            role = role.split("/")[0]
            rows = self.executions[role]
            if "pageToken=" in url:
                assert url.endswith("pageToken=opaque%2B%2F")
                return {"executions": rows[1:]}
            return {"executions": rows[:1], "nextPageToken": "opaque+/"} if len(rows)>1 else {"executions": rows}
        doc = self.docs[role]
        if ":getIamPolicy" in url:
            if self.trigger and role == "daily":
                return {"bindings": [{"role":"roles/run.invoker","members":["trigger"]}]}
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

    def test_location_name_and_multiple_pages_are_checked(self):
        base = S["SCHED"] + ID + "/locations?pageSize=100"
        tokyo = "projects/" + CONFIG["number"] + "/locations/" + P["REGION"]
        query = Mock(side_effect=[{"locations": [{"name": tokyo}], "nextPageToken": "opaque+/?"},
                                  {"locations": [{"name": "projects/" + ID + "/locations/us-central1",
                                                  "locationId": "us-central1"}]}])
        self.assertEqual(S["regions_for"](query, ID, CONFIG["number"]), {P["REGION"], "us-central1"})
        self.assertEqual([c.args[0] for c in query.call_args_list],
                         [base, base + "&pageToken=opaque%2B%2F%3F"])

    def test_location_drift_or_partial_view_is_rejected(self):
        tokyo = {"locationId": P["REGION"]}
        for extra in ({}, {"name": "projects/other/locations/us-central1"}, tokyo,
                      {"name": "projects/" + ID + "/locations/europe-west1", "locationId": "us-central1"},
                      {"locationId": "../jobs"}):
            self.assertRaisesRegex(SystemExit, "scheduler-locations", S["regions_for"],
                                   lambda url: {"locations": [tokyo, extra]}, ID)
        for bad in ({"unreachable":["other"]}, {"nextPageToken":"repeated"}):
            self.assertRaisesRegex(SystemExit, "scheduler-locations", S["regions_for"],
                                   lambda url: {"locations": [tokyo], **bad}, ID)

    def test_remote_reads_recover_without_replaying_writes(self):
        opener = Mock()
        with patch.dict(P["IMPORT"], admin_token=lambda *_: "dummy"), \
                patch("urllib.request.build_opener", return_value=opener), patch("time.sleep"):
            read = A["connect"](CONFIG)
            url = "https://cloudscheduler.googleapis.com/v1/projects/fake/locations"
            opener.open.side_effect = [HTTPError(url, 503, "temporary", {}, None), TimeoutError(),
                                       io.BytesIO(b'{"locations":[]}')]
            self.assertEqual(read(url), {"locations":[]})
            self.assertEqual(opener.open.call_count, 3)
            for suffix, body, method in ((":pause", None, "POST"), (":setIamPolicy", {}, None),
                                         ("", {}, "PATCH"), (":run", {}, "POST")):
                opener.open.reset_mock()
                opener.open.side_effect = TimeoutError
                self.assertRaises(TimeoutError, read, url+suffix, body, method)
                opener.open.assert_called_once()
            opener.open.reset_mock()
            opener.open.side_effect = HTTPError(url, 403, "denied", {}, None)
            self.assertRaises(HTTPError, read, url)
            opener.open.assert_called_once()

    def test_rejected_rollout_state_has_safe_role(self):
        actual = {"generation": "1", "observedGeneration": "1",
                  "terminalCondition": {"state": "CONDITION_SUCCEEDED"},
                  "latestReadyRevision": "v1", "latestCreatedRevision": "v2"}
        self.assertRaisesRegex(SystemExit, "Emlis-STOP worker-revision", A["verify"],
                               "worker", {}, actual, False)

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

    def history(self, role):
        doc = self.cloud.docs[role]
        rows = []
        for i in (1, 2):
            rows.append(dict(name=doc["name"] + f"/executions/emlis-{role}-run{i}",
                             createTime=f"2026-12-17T00:0{i}:00Z",
                             completionTime=f"2026-12-17T00:0{i}:03.123456Z",
                             taskCount=1, succeededCount=1,
                             conditions=[{"type":"Completed","state":"CONDITION_SUCCEEDED"}]))
        self.cloud.executions[role] = rows
        ref = {key: rows[-1][key] for key in ("name", "createTime", "completionTime")}
        ref.update(name=ref["name"].replace(ID, CONFIG["number"]), completionStatus="EXECUTION_SUCCEEDED")
        doc.update(executionCount=len(rows), latestCreatedExecution=ref)
        return doc, ref, rows

    def test_close_only_after_successful_history(self):
        for action in ("enable-worker", "enable-api"):
            self.step(action, self.signed(action))
        jobs = [self.history(role)[0] for role in ("push", "daily")]
        ref = jobs[0]["latestCreatedExecution"]
        ref["name"] = ref["name"].split("/")[-1]
        before = deepcopy(jobs)
        for action in ("close-api", "close-worker"):
            self.step(action, self.signed(action))
        self.assertEqual(jobs, before)
        with self.assertRaisesRegex(SystemExit, "daily-disabled"):
            self.step("enable-worker")
        self.cloud = Cloud()
        self.step("enable-worker", self.signed("enable-worker"))
        self.history("push")
        with self.assertRaisesRegex(SystemExit, "push-disabled"):
            self.step("enable-api")

    def test_close_rejects_unsettled_history_and_other_drift(self):
        self.step("enable-worker", self.signed("enable-worker"))
        doc, ref, rows = self.history("daily")
        from unittest.mock import patch
        for obj, edits in (
                (ref, [{"completionStatus":status} for status in ("EXECUTION_RUNNING", "EXECUTION_PENDING",
                       "EXECUTION_FAILED", "EXECUTION_CANCELLED", "COMPLETION_STATUS_UNSPECIFIED", "", "unknown")]
                       + [{"name":ref["name"].replace("daily", "push")}, {"name":"other"},
                          {"completionTime":""}, {"createTime":""}, {"deleteTime":"deleted"}]),
                (doc, [{"executionCount":x} for x in (True, -1, 0, 1, 3)] +
                      [{"latestCreatedExecution":None}, {"reconciling":True}]),
                (rows[0], [{k:1} for k in ("runningCount","failedCount","cancelledCount","retriedCount")] +
                 [{"name":rows[1]["name"]}, {"name":rows[0]["name"].replace(ID,"other")},
                  {"conditions":[]}, {"conditions":[{"type":"Completed","state":"CONDITION_PENDING"}]},
                  {"completionTime":""}, {"reconciling":True}, {"deleteTime":"deleted"}, {"succeededCount":0}]),
                (doc["template"]["template"], [{"maxRetries":3}])):
            for edit in edits:
                with self.subTest(edit=edit), patch.dict(obj, edit):
                    with self.assertRaises((SystemExit, A["R"]["Stop"])):
                        self.step("close-worker")
        self.cloud.jobs = [{"state": "PAUSED"}]
        with self.assertRaisesRegex(SystemExit,"scheduler"):
            self.step("close-worker")
        self.cloud.jobs = []
        self.cloud.trigger = True
        with self.assertRaisesRegex(SystemExit,"daily-iam"):
            self.step("close-worker")
        self.assertEqual(len(self.cloud.patches), 1)

    def test_new_execution_invalidates_approval_even_if_job_etag_is_unchanged(self):
        self.step("enable-worker", self.signed("enable-worker"))
        _, ref, rows = self.history("push")
        approval = self.signed("close-worker")
        rows[-1]["name"] += "x"
        ref["name"] += "x"
        with self.assertRaisesRegex(SystemExit,"cutover-approval"):
            self.step("close-worker", approval)
        self.assertEqual(len(self.cloud.patches), 1)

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
