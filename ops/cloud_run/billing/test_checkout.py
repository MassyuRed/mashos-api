"""No Google session, live settings, network, payment or subprocess in these tests."""
import base64
from contextlib import redirect_stdout
from copy import deepcopy
from email.message import Message
import io
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
B = runpy.run_path(str(HERE / "checkout.py"))
CONFIG = {"project": "emlis-prod-" + "a" * 16, "number": "1234567890"}
PREFIX = B["PREFIX"]


class TestBilling(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.api = B["runtime"](HERE.parent)
        cls.a, cls.p = cls.api["A"], cls.api["P"]

    def setUp(self):
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError))
        self.enterContext(patch("subprocess.run", side_effect=AssertionError))
        self.output = self.enterContext(redirect_stdout(io.StringIO()))
        self.url = self.a["endpoint"](CONFIG, "api")
        self.rows = {
            PREFIX + "MODE": "live", PREFIX + "ENABLED": "true", PREFIX + "ACCOUNT_DELETE_GUARD": "true",
            PREFIX + "WEB_ORIGIN": B["SITE"], "MYMODEL_CORS_ORIGINS": B["SITE"] + ",https://test.invalid",
            PREFIX + "PLUS_PRICE_ID": "price_fixturePlus", PREFIX + "PREMIUM_PRICE_ID": "price_fixturePremium",
            PREFIX + "PORTAL_CONFIGURATION_ID": "bpc_fixturePortal",
        }
        self.paths = {}
        refs = {}
        for key in self.p["IMPORT"]["ALLOWED"]["api"]:
            name = self.p["IMPORT"]["secret_id"]("api", key)
            refs[key] = {"secret": name, "version": "1"}
            if key in self.rows:
                path = f'projects/{CONFIG["number"]}/secrets/{name}/versions/1'
                self.paths[self.p["SM"] + path + ":access"] = (key, path)
        doc = self.p["resource"](CONFIG["project"], "api", "sha256:" + "2"*64, refs)
        self.doc = self.a["mode"]("api", doc, True)
        self.doc.update(name=self.url.removeprefix(self.p["RUN"]), uid="api", etag="v1",
                        ingress=self.api["EXTERNAL"], invokerIamDisabled=True, urls=[self.api["origin"](CONFIG)],
                        terminalCondition={"state": "CONDITION_SUCCEEDED"}, generation="1",
                        observedGeneration="1", latestCreatedRevision="rev1", latestReadyRevision="rev1",
                        trafficStatuses=[{"revision": "rev1", "percent": 100}])
        self.doc["template"]["containers"][0]["env"].append({"name": B["ACCESS"], "value": "true"})
        self.writes, self.reads, self.fetches = [], [], []
        self.enterContext(patch.dict(self.api, anonymous=self.fetch))
        self.logging = "enabled"
        self.enterContext(patch.dict(self.api["G"], inspect=lambda *_, billing: (self.logging, [], (deepcopy(self.doc),))))
        self.problem = None

    def test_billing_inspection_and_existing_uptime_monitor(self):
        check = self.api["G"]["check_alerts"]
        metric = ('metric.type="monitoring.googleapis.com/uptime_check/check_passed" '
                  'AND metric.label.check_id="emlis-9b-readiness-v1-test" AND resource.type="uptime_url"')
        condition = {"conditionThreshold": {"filter": metric}}
        policy = {"displayName": "Emlis 9B availability v1", "conditions": [condition]}
        inventory = {"alertPolicies": [policy], "totalSize": 1}
        check({})
        check(inventory, billing=True)
        with self.assertRaisesRegex(SystemExit, "review-alerts"):
            check(inventory)
        for other in (dict(inventory, nextPageToken="more"), dict(inventory, totalSize=2),
                      {"alertPolicies": [policy, policy]},
                      {"alertPolicies": [dict(policy, displayName="other")]},
                      {"alertPolicies": [dict(policy, conditions=[condition, condition])]},
                      {"alertPolicies": [dict(policy, conditions=[{"conditionMatchedLog": {}}])]}):
            with self.assertRaisesRegex(SystemExit, "review-alerts"):
                check(other, billing=True)
        for extra in ({"denominatorFilter": "log"}, {"filter": metric + " OR something"},
                      {"filter": metric.replace("monitoring.", "logging.")}):
            with patch.dict(condition["conditionThreshold"], extra), self.assertRaisesRegex(SystemExit, "review-alerts"):
                check(inventory, billing=True)

    def entry(self, key):
        return next(item for item in self.doc["template"]["containers"][0]["env"] if item["name"] == key)

    def fetch(self, url, method, headers):
        base = self.api["origin"](CONFIG)
        self.assertTrue(url.startswith(base + "/"))
        self.assertNotIn("Authorization", headers)
        self.assertNotIn("Cookie", headers)
        self.fetches.append((url, method))
        result = Message()
        if url == base + "/app/bootstrap":
            self.assertEqual((method, headers), ("GET", {}))
            flags = {} if self.problem == "old-api" else {"public_access_enabled": B["access"](self.doc)}
            if flags:
                flags.update(web_registration_enabled=True, web_plus_early_supported=True,
                             web_plus_sales_enabled=B["flags"](self.doc) != "closed"
                             and (B["access"](self.doc) or B["early"](self.doc)))
                flags.update(getattr(self, "override", {}))
                if self.writes and self.problem == "sales-stale":
                    flags["web_plus_sales_enabled"] = False
            return 200, result, json.dumps({"feature_flags": flags}).encode()
        if headers["Origin"] != B["SITE"]:
            return 403, result, b""
        result["Access-Control-Allow-Origin"] = headers["Origin"]
        result["Access-Control-Allow-Credentials"] = "true"
        result["Vary"] = "Origin"
        if url == base + "/subscription/web/status":
            self.assertEqual(method, "GET")
            return 401, result, b""
        self.assertEqual((url, method), (base + "/subscription/web/checkout", "OPTIONS"))
        result["Access-Control-Allow-Headers"] = headers["Access-Control-Request-Headers"]
        result["Access-Control-Allow-Methods"] = "POST"
        return 200, result, b""

    def query(self, url, body=None, method=None):
        if url in self.paths:
            self.assertIsNone(body)
            self.assertIsNone(method)
            key, path = self.paths[url]
            self.reads.append(key)
            value = self.rows[key].encode()
            return {"name": path, "payload": {"data": base64.b64encode(value).decode()}}
        if url == self.url and body is None and method is None:
            return deepcopy(self.doc)
        self.assertEqual((url, method), (self.url + "?updateMask=template.containers", "PATCH"))
        self.assertEqual(set(body), {"name", "etag", "template"})
        self.assertEqual(set(body["template"]), {"containers"})
        self.assertEqual((body["name"], body["etag"]), (self.doc["name"], self.doc["etag"]))
        self.writes.append(deepcopy(body))
        self.doc["template"].update(body["template"])
        if self.problem == "timeout":
            raise TimeoutError
        if self.problem == "drift":
            self.entry("MYMODEL_CORS_ORIGINS")["valueSource"]["secretKeyRef"]["version"] = "9"
        if self.problem == "error":
            return {"done": True, "error": {"message": "private server error"}}
        version = str(int(self.doc["generation"]) + 1)
        self.doc.update(generation=version, observedGeneration=version, etag="v" + version,
                        latestCreatedRevision="rev" + version, latestReadyRevision="rev" + version,
                        trafficStatuses=[{"revision": "rev" + version, "percent": 100}])
        return {"done": True}

    def execute(self, action, approve=lambda *_: None):
        return B["run"](self.api, self.query, CONFIG, action, approve=approve)

    def test_app_opening_is_independent_and_never_opens_checkout(self):
        env = self.doc["template"]["containers"][0]["env"]
        env.remove(self.entry(B["ACCESS"]))
        before = deepcopy(self.doc["template"])
        with self.assertRaisesRegex(B["Stop"], "open-app-first"):
            self.execute("start-plus")
        self.reads.clear()
        self.execute("open-app")
        self.assertTrue(B["access"](self.doc))
        self.assertEqual(B["flags"](self.doc), "closed")
        self.assertFalse(self.reads)
        self.execute("close-app")
        self.assertFalse(B["access"](self.doc))
        self.assertEqual(B["flags"](self.doc), "closed")
        self.doc["template"]["containers"][0]["env"].remove(self.entry(B["ACCESS"]))
        self.assertEqual(self.doc["template"], before)
        self.assertEqual(len(self.writes), 2)

    def test_start_early_plus_requires_closed_app_and_checkout(self):
        with self.assertRaisesRegex(B["Stop"], "early-access-required"):
            self.execute("start-early-plus")
        self.entry(B["ACCESS"])["value"] = "false"
        self.entry(B["SWITCHES"][0])["value"] = "true"
        with self.assertRaisesRegex(B["Stop"], "wrong-starting-state"):
            self.execute("start-early-plus")
        self.assertFalse(self.writes)

    def test_start_early_plus_and_stop_change_only_billing(self):
        self.entry(B["ACCESS"])["value"] = "false"
        original = deepcopy(self.doc["template"])
        expected = deepcopy(original)
        env = expected["containers"][0]["env"]
        next(item for item in env if item["name"] == B["SWITCHES"][0])["value"] = "true"
        env.append({"name": B["EARLY"], "value": "true"})
        with patch.dict(B["confirm"].__globals__, getpass=lambda _: self.rows[PREFIX + "PLUS_PRICE_ID"]), \
                patch("builtins.input", return_value="OPEN EARLY PLUS ONLY"):
            self.execute("start-early-plus", B["confirm"])
        self.assertEqual(self.doc["template"], expected)
        self.assertIn("Emlis-VERIFIED early-plus", self.output.getvalue())
        self.assertNotIn(self.rows[PREFIX + "PLUS_PRICE_ID"], self.output.getvalue())
        self.execute("inspect")
        self.assertNotIn("=CHECK", self.output.getvalue())
        with self.assertRaisesRegex(B["Stop"], "early-access-required"):
            self.execute("start-early-plus")
        with self.assertRaisesRegex(B["Stop"], "open-app-first"):
            self.execute("add-premium")
        self.execute("stop")
        self.assertEqual(self.doc["template"], original)
        self.assertEqual(len(self.writes), 2)

    def test_early_bootstrap_is_mandatory_and_checked_again(self):
        self.entry(B["ACCESS"])["value"] = "false"
        for key, bad in (("web_registration_enabled", False), ("public_access_enabled", True),
                         ("web_plus_early_supported", None), ("web_plus_sales_enabled", True)):
            with self.subTest(key=key), self.assertRaisesRegex(B["Stop"], "review-settings"):
                self.override = {key: bad}
                self.execute("start-early-plus")
        self.override = {}
        with self.assertRaisesRegex(B["Stop"], "concurrent-update"):
            self.execute("start-early-plus", lambda *_: self.override.update(web_registration_enabled=False))
        self.assertFalse(self.writes)
        self.override = {}
        self.problem = "sales-stale"
        with self.assertRaisesRegex(B["Stop"], "inspect-before-retry"):
            self.execute("start-early-plus")
        self.assertEqual(len(self.writes), 1)
        self.assertNotIn("Emlis-VERIFIED", self.output.getvalue())
        self.execute("stop")
        self.assertFalse(B["early"](self.doc))

    def test_early_approval_is_specific_to_the_action_and_price(self):
        self.entry(B["ACCESS"])["value"] = "false"
        for phrase, price, reason in (("OPEN PLUS ONLY", "price_fixturePlus", "cancelled"),
                                      ("OPEN EARLY PLUS ONLY", "price_other", "approved-price-mismatch")):
            with patch.dict(B["confirm"].__globals__, getpass=lambda _: price), \
                    patch("builtins.input", return_value=phrase), self.assertRaisesRegex(B["Stop"], reason):
                self.execute("start-early-plus", B["confirm"])
        self.assertFalse(self.writes)

    def test_early_checkout_retains_live_checks_and_requires_valid_switches(self):
        self.doc["template"]["containers"][0]["env"].remove(self.entry(B["ACCESS"]))
        for key, bad in ((PREFIX + "MODE", "test"), ("MYMODEL_CORS_ORIGINS", "*"),
                         (PREFIX + "WEB_ORIGIN", "https://other.invalid")):
            with patch.dict(self.rows, {key: bad}), self.assertRaisesRegex(B["Stop"], "review-settings"):
                self.execute("start-early-plus")
        self.logging = "disabled"
        with self.assertRaisesRegex(B["Stop"], "review-settings"):
            self.execute("start-early-plus")
        self.logging = "enabled"
        self.doc["template"]["containers"][0]["env"].append({"name": B["EARLY"], "value": "unknown"})
        with self.assertRaisesRegex(B["Stop"], "early-setting"):
            self.execute("start-early-plus")
        self.assertFalse(self.writes)

    def test_app_closure_never_silently_toggles_billing(self):
        self.execute("start-plus")
        self.execute("close-app")
        self.assertEqual(B["flags"](self.doc), "plus")
        self.assertFalse(B["access"](self.doc))
        with self.assertRaisesRegex(B["Stop"], "open-app-first"):
            self.execute("add-premium")
        with self.assertRaisesRegex(B["Stop"], "stop-checkout-before-reopening"):
            self.execute("open-app")
        self.execute("stop")
        self.assertFalse(B["access"](self.doc))

    def test_old_api_cannot_open_app_or_checkout(self):
        self.problem = "old-api"
        with self.assertRaisesRegex(B["Stop"], "review-settings"):
            self.execute("start-plus")
        self.entry(B["ACCESS"])["value"] = "false"
        with self.assertRaisesRegex(B["Stop"], "review-access"):
            self.execute("open-app")
        self.assertFalse(self.writes)

    def test_app_can_open_with_nonproduction_billing_and_no_stripe_access(self):
        self.rows = {}
        self.entry(B["ACCESS"])["value"] = "false"
        self.execute("open-app")
        self.assertTrue(B["access"](self.doc))
        self.assertEqual(B["flags"](self.doc), "closed")
        self.assertFalse(self.reads)

    def test_default_is_offline_and_changes_cannot_be_piped(self):
        B["main"]([])
        with patch("sys.stdin.isatty", return_value=False), self.assertRaisesRegex(B["Stop"], "private-terminal"):
            B["main"](["--start-plus"])
        self.assertFalse(self.writes or self.reads or self.fetches)

    def test_inspect_does_not_read_credentials_or_make_a_purchase(self):
        self.execute("inspect")
        self.assertFalse(self.writes)
        self.assertEqual(set(self.reads), set(self.rows))
        self.assertEqual(len(self.fetches), 5)
        report = self.output.getvalue()
        self.assertIn("closed", report)
        self.assertIn("official_return=OK", report)
        for item in [CONFIG["project"], *self.rows.values(), "test.invalid"]:
            self.assertNotIn(item, report)

    def test_two_separate_approvals_and_emergency_stop_preserve_all_other_settings(self):
        original = deepcopy(self.doc["template"])
        with self.assertRaisesRegex(B["Stop"], "wrong-starting-state"):
            self.execute("add-premium")
        for action, state in (("start-plus", "plus"), ("add-premium", "both"), ("stop", "closed")):
            self.execute(action)
            self.assertEqual(B["flags"](self.doc), state)
            expected = deepcopy(original)
            expected.update(B["changed"]({"name": "n", "etag": "e", "template": original}, state)["template"])
            self.assertEqual(self.doc["template"], expected)
        self.assertEqual(self.doc["template"], original)
        self.execute("stop")
        self.assertEqual(len(self.writes), 3)

    def test_later_image_updates_and_reverting_images_do_not_change_sale_state(self):
        self.execute("start-plus")
        release = self.a["R"]
        for digit in ("3", "2"):
            image = release["image_base"](CONFIG["project"], "api") + "@sha256:" + digit*64
            body, mask = release["patch"]("api", self.doc, image)
            self.assertEqual(mask, "template.containers")
            self.assertEqual(B["flags"](body), "plus")
            self.doc["template"].update(body["template"])
        self.execute("stop")

    def test_stop_does_not_depend_on_billing_or_web_health(self):
        self.execute("start-plus")
        self.reads.clear()
        self.fetches.clear()
        self.rows.clear()
        self.logging = "disabled"
        self.execute("stop")
        self.assertFalse(self.reads or self.fetches)
        self.assertEqual(B["flags"](self.doc), "closed")

    def test_price_mismatch_or_cancelled_approval_cannot_open(self):
        for user_input, price, reason in (("OPEN PLUS ONLY", "price_other", "approved-price"),
                                          ("yes", "price_fixturePlus", "cancelled")):
            with patch.dict(B["confirm"].__globals__, getpass=lambda _: price), patch("builtins.input", return_value=user_input):
                with self.assertRaisesRegex(B["Stop"], reason):
                    self.execute("start-plus", B["confirm"])
        self.assertFalse(self.writes)

    def test_separate_confirmation_is_required_for_premium(self):
        self.execute("start-plus")
        with patch.dict(B["confirm"].__globals__, getpass=lambda prompt: self.rows[PREFIX + prompt.split()[0] + "_PRICE_ID"]), \
                patch("builtins.input", return_value="OPEN PLUS ONLY"), self.assertRaisesRegex(B["Stop"], "cancelled"):
            self.execute("add-premium", B["confirm"])
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(B["flags"](self.doc), "plus")

    def test_each_mismatch_blocks_start_and_never_prints_values(self):
        for key, value in ((PREFIX + "MODE", "test"), (PREFIX + "ENABLED", "false"),
                           (PREFIX + "ACCOUNT_DELETE_GUARD", "false"), (PREFIX + "PLUS_PRICE_ID", "other"),
                           (PREFIX + "PREMIUM_PRICE_ID", self.rows[PREFIX + "PLUS_PRICE_ID"]),
                           (PREFIX + "PORTAL_CONFIGURATION_ID", "invalid"), (PREFIX + "WEB_ORIGIN", "https://test.invalid"),
                           ("MYMODEL_CORS_ORIGINS", "https://test.invalid"), ("MYMODEL_CORS_ORIGINS", "*")):
            with self.subTest(key=key), patch.dict(self.rows, {key: value}), self.assertRaisesRegex(B["Stop"], "review-settings"):
                self.execute("start-plus")
        self.assertFalse(self.writes)
        self.assertNotIn("test.invalid", self.output.getvalue())

    def test_reject_unknown_binding_without_reading_it(self):
        key = PREFIX + "WEB_ORIGIN"
        self.entry(key)["valueSource"]["secretKeyRef"]["secret"] = self.p["IMPORT"]["secret_id"]("api", PREFIX + "SECRET_KEY")
        with self.assertRaisesRegex(B["Stop"], "pinned-reference"):
            self.execute("start-plus")
        self.assertFalse(self.reads or self.writes)

    def test_reject_duplicate_or_unpinned_setting(self):
        self.entry(PREFIX + "WEB_ORIGIN")["valueSource"]["secretKeyRef"]["version"] = "latest"
        with self.assertRaisesRegex(B["Stop"], "pinned-reference"):
            self.execute("start-plus")
        self.doc["template"]["containers"][0]["env"].append(self.entry(B["SWITCHES"][0]))
        with self.assertRaisesRegex(B["Stop"], "duplicate-settings"):
            self.execute("stop")
        self.assertFalse(self.writes)

    def test_concurrent_change_or_expired_approval_cannot_open(self):
        with self.assertRaisesRegex(B["Stop"], "concurrent-update"):
            self.execute("start-plus", lambda *_: self.doc.update(etag="new"))
        with patch("time.monotonic", side_effect=[0, 301]), self.assertRaisesRegex(B["Stop"], "approval-expired"):
            self.execute("start-plus")
        self.assertFalse(self.writes)

    def test_failed_unknown_or_drifted_write_is_never_replayed(self):
        for problem in ("timeout", "drift", "error"):
            with self.subTest(problem=problem):
                baseline = deepcopy(self.doc)
                self.problem = problem
                with self.assertRaisesRegex(B["Stop"], "inspect-before-retry"):
                    self.execute("start-plus")
                self.assertEqual(len(self.writes), 1)
                self.writes.clear()
                self.doc = baseline

    def test_wrong_api_or_traffic_split_cannot_open(self):
        with patch.dict(self.doc, uid=""), self.assertRaises(SystemExit):
            self.execute("start-plus")
        with patch.dict(self.doc, trafficStatuses=[{"revision": "rev1", "percent": 80}]), self.assertRaises(self.a["R"]["Stop"]):
            self.execute("start-plus")
        self.assertFalse(self.writes or self.reads)

    def test_web_preflight_or_request_log_failure_blocks_open(self):
        self.logging = "disabled"
        with self.assertRaisesRegex(B["Stop"], "review-settings"):
            self.execute("start-plus")
        with patch.dict(self.api, anonymous=lambda *_: (500, {}, b"")), self.assertRaisesRegex(B["Stop"], "bootstrap"):
            self.execute("start-plus")
        self.assertFalse(self.writes)


if __name__ == "__main__":
    unittest.main()
