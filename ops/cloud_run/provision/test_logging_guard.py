"""In-memory Cloud Logging tests. No Cloud Shell, credentials or live logs."""
from contextlib import redirect_stdout
from copy import deepcopy
import io
from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import patch

G = runpy.run_path(str(Path(__file__).with_name("logging_guard.py")))
PROJECT = "emlis-prod-" + "a" * 16
CONFIG = {"project": PROJECT, "number": "987654321"}
ROOT = G["LOG"] + PROJECT
API = G["ADMIN"]["endpoint"](CONFIG, "api")


class Guard(unittest.TestCase):
    def setUp(self):
        self.changes = []
        self.enterContext(patch("time.sleep"))
        self.project = {"name": "projects/987654321", "projectId": PROJECT, "state": "ACTIVE"}
        self.api = {"name": API.removeprefix(G["P"]["RUN"]), "uid": "abc", "etag": "one",
                    "labels": {"emlis": "production", "emlis-role": "api"},
                    "ingress": "INGRESS_TRAFFIC_INTERNAL_ONLY"}
        self.sinks = {"sinks": [{"name": k, "destination":
                       f"logging.googleapis.com/projects/{PROJECT}/locations/global/buckets/{k}"}
                                for k in ("_Default", "_Required")]}
        self.default = self.sinks["sinks"][0]
        self.metrics, self.policies = {}, {}
        self.out = self.enterContext(redirect_stdout(io.StringIO()))
        self.answer = self.enterContext(patch("builtins.input", return_value="yes"))
        self.enterContext(patch("sys.stdin.isatty", return_value=True))

    def query(self, url, body=None, method=None):
        if method:
            self.changes.append((url, body, method))
            if method == "POST":
                self.assertEqual(url, ROOT + "/exclusions")
                self.assertNotIn("exclusions", self.default)
                self.default["exclusions"] = [deepcopy(body)]
            else:
                self.assertEqual(method, "PATCH")
                self.assertEqual(url, ROOT + "/exclusions/" + G["NAME"] + "?updateMask=disabled")
                self.assertEqual(set(body), {"name", "disabled"})
                self.default["exclusions"][0].update(body)
            self.default["updateTime"] = "new"
            return deepcopy(self.default["exclusions"][0])
        self.assertIsNone(body)
        route = url.split("?")[0]
        response = {
            G["P"]["CRM"] + "projects/987654321": self.project, API: self.api,
            ROOT + "/sinks": self.sinks, ROOT + "/metrics": self.metrics,
            G["MON"] + PROJECT + "/alertPolicies": self.policies,
            ROOT + "/locations/global/buckets/_Required": {"lifecycleState": "ACTIVE", "retentionDays": 400},
            ROOT + "/locations/global/buckets/_Default": {"lifecycleState": "ACTIVE", "retentionDays": 30},
        }
        return deepcopy(response[route])

    def step(self, action):
        return G["run"](self.query, CONFIG, action)

    def test_offline(self):
        with patch.object(sys, "argv", ["logging_guard.py"]), patch("subprocess.run") as runner:
            G["main"]()
            runner.assert_not_called()
        self.assertIn("OFFLINE", self.out.getvalue())

    def test_wrong_project_never_connects(self):
        with patch.dict(G["FIRST"]["PROJECT"], discover=lambda: ("test", PROJECT, "987654321")):
            with self.assertRaisesRegex(SystemExit, "target"):
                G["target"]()

    def test_inspect_and_restore_without_rule_are_read_only(self):
        for action in ("inspect", "restore"):
            self.assertEqual(self.step(action), "absent")
        self.answer.assert_not_called()
        self.assertEqual(self.changes, [])
        self.assertNotIn(PROJECT, self.out.getvalue())
        self.assertIn("_Default global 30 days", self.out.getvalue())

    def test_create_only_request_log_then_disable_and_reenable(self):
        expected = (f'logName="projects/{PROJECT}/logs/run.googleapis.com%2Frequests" AND '
                    'resource.type="cloud_run_revision" AND resource.labels.location="asia-northeast1" '
                    'AND resource.labels.service_name="emlis-api"')
        for operation, wanted in [("apply", "enabled"), ("inspect", "enabled"), ("apply", "enabled"),
                                  ("restore", "disabled"), ("restore", "disabled"), ("apply", "enabled")]:
            self.assertEqual(self.step(operation), wanted)
        self.assertEqual([change[2] for change in self.changes], ["POST", "PATCH", "PATCH"])
        self.assertEqual(self.changes[0][1]["filter"], expected)
        self.assertEqual(self.answer.call_count, 3)
        self.assertNotIn(PROJECT, self.out.getvalue())

    def test_cancel_and_recheck_before_change(self):
        self.answer.return_value = "no"
        with self.assertRaisesRegex(SystemExit, "cancelled"):
            self.step("apply")

        def drift(*_):
            self.api["etag"] = "two"
            return "yes"

        self.answer.side_effect = drift
        with self.assertRaisesRegex(SystemExit, "concurrent-change"):
            self.step("apply")
        self.assertFalse(self.changes)

    def test_must_review_alternate_routes_and_monitoring(self):
        for obj, override, reason in (
            (self.project, {"parent": "organizations/1"}, "project-or-parent"),
            (self.sinks, {"nextPageToken": "x"}, "review-other-sinks"),
            (self.sinks, {"sinks": self.sinks["sinks"] + [{"name": "external"}]}, "review-other-sinks"),
            (self.default, {"destination": "logging.googleapis.com/projects/elsewhere"}, "sink-destination"),
            (self.default, {"disabled": True}, "sink-destination"),
            (self.default, {"exclusions": [{"name": "unknown"}]}, "review-exclusions"),
            (self.metrics, {"metrics": [{"name": "ip"}]}, "review-log-metrics"),
            (self.policies, {"alertPolicies": [{"name": "errors"}]}, "review-alerts"),
            (self.policies, {"nextPageToken": "x"}, "review-alerts"),
            (self.api, {"ingress": "INGRESS_TRAFFIC_ALL"}, "private-only"),
            (self.api, {"invokerIamDisabled": True}, "private-only"),
            (self.api, {"name": "another"}, "api-identity"),
        ):
            with self.subTest(reason=reason), patch.dict(obj, override), self.assertRaisesRegex(SystemExit, reason):
                self.step("apply")
        self.assertFalse(self.changes)

    def test_never_modifies_unexpected_filter(self):
        self.default["exclusions"] = [dict(G["exclusion"](PROJECT), filter="another")]
        for action in ("apply", "restore"):
            with self.assertRaisesRegex(SystemExit, "exclusion-drift"):
                self.step(action)
        self.assertFalse(self.changes)

    def test_timeout_after_commit_inspect_and_resume(self):
        def timeout(*args):
            result = self.query(*args)
            if len(args) == 3:
                raise TimeoutError()
            return result

        with self.assertRaises(TimeoutError):
            G["run"](timeout, CONFIG, "apply")
        self.assertEqual(self.step("inspect"), "enabled")
        self.assertEqual(self.step("apply"), "enabled")
        self.assertEqual(len(self.changes), 1)

    def test_delayed_readback_no_duplicate_and_origin(self):
        self.api["urls"] = ["https://emlis-api-987654321.asia-northeast1.run.app"]
        stale = deepcopy(self.sinks)
        attempts = []
        def late(*args):
            res = self.query(*args)
            if self.changes and args[0] == ROOT + "/sinks" and not attempts:
                attempts.append(True)
                return stale
            return res
        self.assertEqual(G["run"](late, CONFIG, "apply"), "enabled")
        self.assertEqual(len(self.changes),1)
        self.assertIn("Emlis-TOKYO-URL listed", self.out.getvalue())
        self.assertNotIn(CONFIG["number"],self.out.getvalue())

    def test_no_success_on_stale_readback(self):
        def stale(*args):
            result = self.query(*args)
            if len(args) == 3:
                del self.default["exclusions"]
            return result

        with self.assertRaisesRegex(SystemExit, "inspect-before-retry"):
            G["run"](stale, CONFIG, "apply")
        self.assertEqual(len(self.changes), 1)


if __name__ == "__main__":
    unittest.main()
