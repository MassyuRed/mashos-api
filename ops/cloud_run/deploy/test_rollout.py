import copy
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, call, patch
from urllib.error import HTTPError

R = runpy.run_path(str(Path(__file__).with_name("run.py")))
from rollout import current, switch, Stop, ready, ROLES, image_base

OLD, NEW = ("sha256:" + ch * 64 for ch in "ab")
PROJECT = "emlis-prod-" + "0" * 16


class FakeCloud:
    project = PROJECT
    def __init__(self, role):
        self.role = role
        self.written = []
        self.failed = False
        self.waited = False
        self.race = False
        self.broken = False
        self.checks = []
        unit = {"containers": [{"image": image_base(PROJECT, role) + "@" + OLD,
                                "env": [{"name": "TEST", "valueSource": {"secretKeyRef":
                                         {"secret": "test", "version": "1"}}}]}],
                "serviceAccount": f"emlis-{role}@{PROJECT}.iam.gserviceaccount.com"}
        tpl = unit
        if role in ("daily", "push"):
            unit["maxRetries"] = 0
            tpl = {"taskCount": 1, "template": unit}
        self.doc = {"name": "projects/"+PROJECT+"/locations/asia-northeast1/"+ROLES[role]+"/emlis-"+role,
                    "labels": {"emlis-role": role}, "uid": "unique", "etag": "original",
                    "terminalCondition": {"state": "CONDITION_SUCCEEDED"},
                    "generation": "1", "observedGeneration": "1", "template": tpl}
        if role in ("api", "worker"):
            self.doc.update(latestCreatedRevision="r1", latestReadyRevision="r1")
            self.doc["trafficStatuses" if role == "api" else "instanceSplitStatuses"] = [
                {"percent": 100, "revision": "r1"}]
        if role == "worker":
            self.doc["scaling"] = {"manualInstanceCount": 1}

    def read(self, role):
        assert role == self.role
        return copy.deepcopy(self.doc)

    def has_image(self, role, digest):
        self.checks.append((role, digest))

    def wait_shutdown(self):
        self.waited = True

    def write(self, role, body, mask):
        assert role == self.role and self.doc["etag"] == body["etag"]
        self.written.append(mask)
        if self.race:
            self.doc["etag"] = "other"
            raise OSError
        if self.broken and mask == "template.containers":
            raise OSError
        if mask == "scaling":
            self.doc["scaling"] = body["scaling"]
        elif mask == "template.containers":
            assert role == "api" or not self.doc["scaling"].get("manualInstanceCount", 0)
            self.doc["template"].update(body["template"])
        else:
            assert role in ("push", "daily") and "runExecutionToken" not in body
            self.doc.update(body)
        self.doc["etag"] = "changed" + str(len(self.written))

    def health(self, doc):
        if self.failed and current(self.project, self.role, doc) == NEW:
            raise Stop("bad health")


class Tests(unittest.TestCase):
    def test_four_independent_upgrades_and_rollbacks(self):
        for role in ROLES:
            c = FakeCloud(role)
            before = copy.deepcopy(c.doc["template"])
            self.assertEqual(switch(c, role, OLD, NEW), NEW)
            self.assertEqual(c.checks, [(role, OLD), (role, NEW)])
            self.assertEqual(current(PROJECT, role, c.doc), NEW)
            if role == "worker":
                self.assertTrue(c.waited)
                self.assertEqual(c.written, ["scaling", "template.containers", "scaling"])
            else:
                self.assertEqual(len(c.written), 1)
            switch(c, role, NEW, OLD)
            self.assertEqual(c.doc["template"], before)

    def test_failed_health_restores_only_that_api(self):
        c = FakeCloud("api")
        c.failed = True
        with self.assertRaisesRegex(Stop, "restored"):
            switch(c, "api", OLD, NEW)
        self.assertEqual(current(PROJECT, "api", c.doc), OLD)

    def test_worker_failure_restores_count(self):
        c = FakeCloud("worker")
        c.broken = True
        with self.assertRaisesRegex(Stop, "restored"):
            switch(c, "worker", OLD, NEW)
        self.assertEqual(c.doc["scaling"]["manualInstanceCount"], 1)
        self.assertEqual(current(PROJECT, "worker", c.doc), OLD)

    def test_do_not_race_or_replay(self):
        c = FakeCloud("api")
        c.race = True
        with self.assertRaisesRegex(Stop, "ambiguous"):
            switch(c, "api", OLD, NEW)
        self.assertEqual(len(c.written), 1)

    def test_stale_digest_fails(self):
        c = FakeCloud("api")
        with self.assertRaisesRegex(Stop, "stale"):
            switch(c, "api", NEW, OLD)
        self.assertFalse(c.written)

    def test_stopped_worker_stays_stopped(self):
        c = FakeCloud("worker")
        c.doc["scaling"] = {}
        switch(c, "worker", OLD, NEW)
        self.assertEqual(c.written, ["template.containers"])

    def test_no_writes_when_properties_are_wrong(self):
        for change in [
            {"reconciling": True}, {"labels": {}}, {"etag": ""},
            {"observedGeneration": "0"}, {"latestReadyRevision": "r2"},
            {"trafficStatuses": [{"percent": 50}]}, {"traffic": [{"percent": 20}]},
        ]:
            c = FakeCloud("api")
            c.doc.update(change)
            with self.assertRaises(Stop):
                switch(c, "api", OLD, NEW)
            self.assertFalse(c.written)

    def test_schedule_has_no_implicit_dispatch(self):
        c = FakeCloud("daily")
        c.doc["template"]["template"]["maxRetries"] = 1
        with self.assertRaises(Stop):
            switch(c, "daily", OLD, NEW)
        self.assertFalse(c.written)

    def test_manifest(self):
        load = R["parse_request"]
        base = dict(action="replace", role="push", serial=1, before=OLD, after=NEW)
        self.assertEqual(load(json.dumps(base)), base)
        for change in (dict(action="delete"),dict(role="today"),dict(command="echo"),
                       dict(serial=True),dict(before="latest"),dict(after=OLD)):
            with self.assertRaises(Stop):
                load(json.dumps({**base, **change}))
        with self.assertRaises(Stop):
            load('{"action":"inspect","action":"connect","serial":1}')

    def test_only_closed_api_can_skip_external_probe(self):
        cloud = R["Cloud"]("123456:emlis-prod-" + "1"*16)
        doc = FakeCloud("api").doc
        doc["ingress"] = "INGRESS_TRAFFIC_INTERNAL_ONLY"
        with self.assertRaises(Stop):
            cloud.health(doc)
        doc["template"]["containers"][0]["startupProbe"] = {"httpGet": {"path": "/healthz"}}
        cloud.health(doc)
        doc["invokerIamDisabled"] = True
        with self.assertRaises(Stop):
            cloud.health(doc)

    def test_public_api_checks_bootstrap_and_protected_history_without_credentials(self):
        cloud = R["Cloud"]("123456:" + PROJECT)
        origin = "https://emlis-api-123456.asia-northeast1.run.app"
        doc = dict(FakeCloud("api").doc, ingress="INGRESS_TRAFFIC_ALL", uri=origin)
        history = origin + "/emotion/piece/history"
        flags = {"feature_flags": {"piece": False}}
        for status in (401, 403, 200):
            with self.subTest(status=status):
                reply = {} if status == 200 else HTTPError(history, status, "fixture", {}, None)
                fetch = Mock(side_effect=[flags, reply])
                with patch.dict(cloud.health.__globals__, http=fetch):
                    if status == 401:
                        cloud.health(doc)
                    else:
                        with self.assertRaises(Stop):
                            cloud.health(doc)
                self.assertEqual(fetch.call_args_list, [call(origin + "/app/bootstrap"), call(history)])

    def test_public_api_rejects_non_bootstrap_reply_before_history(self):
        cloud = R["Cloud"]("123456:" + PROJECT)
        origin = "https://emlis-api-123456.asia-northeast1.run.app"
        doc = dict(FakeCloud("api").doc, ingress="INGRESS_TRAFFIC_ALL", uri=origin)
        for response in ({"status": "ok"}, None, [], {"feature_flags": []}, {"feature_flags": None}):
            with self.subTest(response=response):
                fetch = Mock(return_value=response)
                with patch.dict(cloud.health.__globals__, http=fetch), self.assertRaises(Stop):
                    cloud.health(doc)
                fetch.assert_called_once_with(origin + "/app/bootstrap")

    def test_no_validation_or_unrelated_target(self):
        for value in ("", "123456:emlis-validation", "123456:emlis-production", "5678:else"):
            with self.assertRaises(Stop):
                R["Cloud"](value)
