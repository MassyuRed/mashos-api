"""Exercise the operator route without external access or real credentials."""
import base64
from copy import deepcopy
from email.message import Message
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch
from unittest.mock import Mock

HERE = Path(__file__).resolve().parent
M = runpy.run_path(str(HERE / "api_access.py"))
T = runpy.run_path(str(HERE / "test_activate.py"))
CONFIG, IMAGES = T["CONFIG"], T["IMAGES"]
A, G = M["A"], M["G"]
API = A["endpoint"](CONFIG, "api")


class Access(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError))
        self.cloud = T["Cloud"]()
        self.api = self.cloud.docs["api"]
        self.api["urls"] = [M["origin"](CONFIG)]
        for action in ("enable-worker", "enable-api"):
            def step(ack=None):
                return A["transition"](self.cloud.query, CONFIG, IMAGES, action, ack, limit=8)
            ack = step()
            ack.update({k: True for k, v in ack.items() if v is False})
            ack["approved_at"] = T["S"]["now"]().isoformat(timespec="seconds")
            step(ack)
        self.logging = "enabled"
        self.enterContext(patch.dict(G, inspect=lambda q, cfg: (self.logging, [], (deepcopy(self.api),))))
        self.enterContext(patch("resource.setrlimit"))
        self.bill = Mock()
        self.enterContext(patch.dict(M["L"]["BILLING"], verify=self.bill))
        self.secret = "projects/" + CONFIG["number"] + "/secrets/emlis-api-emlis-stripe-webhook-secret/versions/1"
        self.secret_data = {"name": self.secret, "payload": {"data": base64.b64encode(b"whsec_fixture").decode()}}
        self.confirm = Mock()
        self.changes = []
        self.lost = False

    def query(self, url, body=None, method=None):
        if url == M["P"]["SM"] + self.secret + ":access":
            self.assertIsNone(body)
            self.assertIsNone(method)
            self.assertTrue(M["closed"](self.api))
            return self.secret_data
        if method != "PATCH":
            return self.cloud.query(url, body, method)
        self.assertEqual(url, API + "?updateMask=ingress,invokerIamDisabled")
        self.assertEqual(set(body), {"name", "etag", "ingress", "invokerIamDisabled"})
        self.assertEqual(body["name"], self.api["name"])
        self.assertEqual(body["etag"], self.api["etag"])
        self.changes.append(body["ingress"])
        self.api.update(body)
        self.api["etag"] += "x"
        self.api["generation"] = self.api["observedGeneration"] = str(int(self.api["generation"])+1)
        if self.lost:
            raise TimeoutError
        return {"done": True}

    def expose(self, check=lambda *_: None):
        M["expose"](self.query, CONFIG, IMAGES, 8, ["https://example.invalid"], self.confirm, check)

    def test_open_close_after_both_jobs_have_run(self):
        state = deepcopy(self.cloud.docs)
        self.expose()
        self.assertTrue(self.api["invokerIamDisabled"])
        self.assertEqual(self.api["template"], state["api"]["template"])
        for k in ("worker", "push", "daily"):
            self.assertEqual(self.cloud.docs[k], state[k])
        self.cloud.jobs = [{"state": "ENABLED"}]
        self.cloud.docs["daily"]["executionCount"] = 1
        self.logging = "disabled"
        self.api["terminalCondition"]["state"] = "CONDITION_FAILED"
        M["close"](self.query, CONFIG)
        M["close"](self.query, CONFIG)
        self.assertTrue(M["closed"](self.api))
        self.assertEqual(self.changes, [M["EXTERNAL"], M["INTERNAL"]])

    def test_handoff_then_emergency_close_and_quiesce(self):
        data = runpy.run_path(str(HERE / "test_schedules.py"))
        fixture = data["Fake"]
        scope = dict(ID=CONFIG["project"], NO=CONFIG["number"], REFS=CONFIG, IMAGES=IMAGES)
        with patch.dict(fixture.__init__.__globals__, scope):
            scheduler = fixture()
            scheduler.executions = self.cloud.executions
            for role, doc in self.cloud.docs.items():
                url = A["endpoint"](CONFIG, role)
                scheduler.resources[url] = doc
                scheduler.policies[url] = dict(self.query(url + ":getIamPolicy"), etag="before")
            self.expose()
            for role in ("push", "daily"):
                data["M"]["activate"](CONFIG, IMAGES, role, data["approval"](role),
                                      scheduler.query, lambda: data["NOW"])
                scheduler.history(role)
            self.cloud.jobs = list(scheduler.schedules.values())
            self.assertEqual(len(self.cloud.jobs), 2)
            M["close"](self.query, CONFIG)
            self.assertTrue(M["closed"](self.api))
            self.assertEqual(len(scheduler.schedules), 2)
            def step(action, approval=None):
                return A["transition"](self.cloud.query, CONFIG, IMAGES, action, approval, limit=8)
            self.assertRaisesRegex(SystemExit, "scheduler", step, "close-api")
            # Simulate the separate operator stopping both time triggers and
            # removing their grants. A normal close must never delete a job.
            self.cloud.jobs = []
            for action in ("close-api", "close-worker"):
                ack = step(action)
                ack.update({k: True for k, v in ack.items() if v is False})
                ack["approved_at"] = T["S"]["now"]().isoformat(timespec="seconds")
                step(action, ack)
            self.assertEqual(self.cloud.docs["worker"]["scaling"]["manualInstanceCount"], 0)
            self.assertEqual(self.api["template"]["scaling"]["minInstanceCount"], 0)

    def test_no_open_if_any_prerequisite_changed(self):
        for target, change in ((self.api, {"urls": []}), (self.api, {"iapEnabled": True}),
                               (self.api, {"invokerIamDisabled": True}),
                               (self.cloud.docs["worker"], {"scaling": {"manualInstanceCount": 0}}),
                               (self.cloud.docs["push"], {"executionCount": 1})):
            with patch.dict(target, change), self.assertRaises(SystemExit):
                self.expose()
        with patch.object(self, "logging", "disabled"), self.assertRaises(SystemExit):
            self.expose()
        self.confirm.assert_not_called()
        self.confirm.side_effect = lambda: self.cloud.docs["push"].update(etag="changed")
        self.assertRaisesRegex(SystemExit, "api-changed", self.expose)
        self.assertFalse(self.changes)

    def test_wrong_webhook_version_or_missing_key_prevents_opening(self):
        for change in (dict(name=self.secret + "0"), {"payload": {"data": "ZmFrZQ=="}}):
            with patch.dict(self.secret_data, change), self.assertRaisesRegex(SystemExit, "billing-"):
                self.expose()
        self.assertFalse(self.changes)
        self.bill.assert_not_called()

    def test_webhook_verification_failed_closes_same_revision(self):
        self.bill.side_effect = SystemExit("Emlis-STOP billing-response")
        self.assertRaisesRegex(SystemExit, "api-probe-closed", self.expose)
        self.bill.assert_called_once_with(M["origin"](CONFIG), "whsec_fixture")
        self.assertEqual(self.changes, [M["EXTERNAL"], M["INTERNAL"]])
        self.assertTrue(M["closed"](self.api))

    def test_failed_probe_immediately_recloses_same_version(self):
        self.assertRaisesRegex(SystemExit, "api-probe-closed", self.expose, Mock(side_effect=ValueError))
        self.assertTrue(M["closed"](self.api))
        self.assertEqual(len(self.changes), 2)

    def test_closed_diagnostics_are_bounded(self):
        with self.assertRaisesRegex(SystemExit, "api-probe-closed get-200-1-http-403$"):
            self.expose(Mock(side_effect=SystemExit("Emlis-STOP get-200-1-http-403")))
        self.assertTrue(M["closed"](self.api))
        for failure in (SystemExit("Emlis-STOP secret"), SystemExit("Emlis-STOP web-1-1-http-403-secret"),
                        ValueError("secret"), RuntimeError("secret")):
            self.assertNotIn("secret", M["probe_reason"]("routes", failure))

    def test_distinct_proxy_vary_fields_and_duplicate_credential_rejection(self):
        h = Message()
        h["Vary"] = "Accept-Encoding"
        h["Vary"] = "Origin"
        h["Access-Control-Allow-Origin"] = "https://example.invalid"
        h["Access-Control-Allow-Credentials"] = "true"
        M["check_origin"](h, "https://example.invalid", True)
        h["Access-Control-Allow-Credentials"] = "true"
        self.assertRaises(SystemExit, M["check_origin"], h, "https://example.invalid", True)

    def test_initial_propagation_delay_never_retries_private_routes(self):
        fetch = Mock(side_effect=[(404, {}, b"")] * 7 + [
            (200, {}, b'{"feature_flags":{}}'), (403, {}, b"")])
        with patch("time.sleep"), self.assertRaisesRegex(SystemExit, "get-401-1-http-403"):
            M["probe"](M["origin"](CONFIG), [], fetch)
        self.assertEqual(fetch.call_count, 9)
        self.assertTrue(all("/healthz" not in c.args[0] for c in fetch.call_args_list))

    def test_no_blind_mutation_after_conflict(self):
        def change(*args):
            self.api.update(etag="someone-else")
        self.assertRaisesRegex(SystemExit, "inspect-api-access", self.expose, change)
        self.assertEqual(len(self.changes), 1)

    def test_ambiguous_write_never_replayed(self):
        self.lost = True
        self.assertRaisesRegex(SystemExit, "inspect-api-access", self.expose)
        self.assertEqual(len(self.changes), 1)
        self.lost = False
        M["close"](self.query, CONFIG)
        self.assertTrue(M["closed"](self.api))

    def disconnect_after_open(self, *, operation=False, change=None):
        name = "projects/" + CONFIG["project"] + "/locations/asia-northeast1/operations/op-1"
        href = M["P"]["RUN"] + name
        receipt = {}
        lost = False

        def query(url, body=None, method=None):
            nonlocal lost
            if receipt and not lost and url == (href if operation else API):
                lost = True
                if change:
                    change(self.api, receipt)
                raise TimeoutError
            if url == href:
                return receipt
            response = self.query(url, body, method)
            if method == "PATCH" and body["ingress"] == M["EXTERNAL"]:
                receipt.update(name=name, done=True, response=deepcopy(self.api))
                return {"name": name} if operation else receipt
            return response

        with patch("time.sleep"):
            M["expose"](query, CONFIG, IMAGES, 8, ["https://web.invalid"], self.confirm,
                        Mock(side_effect=AssertionError("No probes after interrupted update")))

    def test_disconnect_after_confirmed_open_recloses_exact_version(self):
        self.assertRaisesRegex(SystemExit, "api-open-interrupted-closed", self.disconnect_after_open)
        self.assertEqual(self.changes, [M["EXTERNAL"], M["INTERNAL"]])
        self.assertTrue(M["closed"](self.api))
        self.bill.assert_not_called()

    def test_disconnect_during_wait_reads_same_operation_without_reopening(self):
        with self.assertRaisesRegex(SystemExit, "api-open-interrupted-closed"):
            self.disconnect_after_open(operation=True)
        self.assertEqual(self.changes, [M["EXTERNAL"], M["INTERNAL"]])
        self.assertTrue(M["closed"](self.api))

    def test_no_compensating_write_with_newer_etag_or_different_operation(self):
        original = deepcopy(self.api)
        for change in (lambda doc, op: doc.update(etag="other-change"),
                       lambda doc, op: op.update(name="projects/other/locations/x/operations/op-1"),
                       lambda doc, op: op.update(done=False),
                       lambda doc, op: op.update(error={"code": 409}),
                       lambda doc, op: op.pop("response"),
                       lambda doc, op: op["response"].update(uid="other-service"),
                       lambda doc, op: op["response"].update(latestReadyRevision="different")):
            self.api.clear()
            self.api.update(deepcopy(original))
            self.changes.clear()
            with self.assertRaisesRegex(SystemExit, "inspect-api-access"):
                self.disconnect_after_open(operation=True, change=change)
            self.assertEqual(self.changes, [M["EXTERNAL"]])
        self.bill.assert_not_called()

    def test_requested_closure_is_not_confirmed_while_reconciling(self):
        for drift in (dict(reconciling=True), dict(observedGeneration="0"), dict(generation=None)):
            with patch.dict(self.api, drift):
                self.assertFalse(M["closed"](self.api))
                self.assertRaisesRegex(SystemExit, "inspect-api-access", M["close"], self.query, CONFIG)
        self.assertEqual(self.changes, [])

    def test_site_preflight_or_final_read_failure_recloses(self):
        original = deepcopy(self.api)
        site = "https://example.invalid"

        def probe_failure(issue):
            def fetch(url, method, headers):
                self.assertIn(method, ("OPTIONS", "GET"))
                self.assertFalse({"authorization", "cookie"}.intersection(k.lower() for k in headers))
                allowed = headers["Origin"] == site
                if not allowed:
                    return (403, {} if issue != "foreign" else {"access-control-allow-origin":"*"}, b"")
                response = {"access-control-allow-origin": site,
                            "access-control-allow-credentials": "true", "vary": "Accept-Encoding, Origin"}
                if method == "GET":
                    if issue == "read":
                        response.pop("access-control-allow-origin")
                    return (200 if issue == "auth" else 401), response, b""
                verb = headers["Access-Control-Request-Method"]
                response["access-control-allow-methods"] = "GET,DELETE,POST" if issue == "edit" else verb
                keys = headers["Access-Control-Request-Headers"]
                response["access-control-allow-headers"] = keys.replace(issue, "removed")
                if issue == "vary":
                    response.pop("vary")
                return 200, response, b""
            return lambda base, origins: M["web_access"](base, origins, fetch)

        for fault in ("x-piece-image-policy", "x-watashi-map-renderer", "edit", "read",
                      "foreign", "auth", "vary", "idempotency-key"):
            with self.subTest(fault=fault):
                self.api.clear()
                self.api.update(deepcopy(original))
                self.changes.clear()
                self.assertRaisesRegex(SystemExit, "api-probe-closed", self.expose, probe_failure(fault))
                self.assertEqual(self.changes, [M["EXTERNAL"], M["INTERNAL"]])
                self.assertTrue(M["closed"](self.api))
        self.bill.assert_not_called()

    def test_probe_does_not_accept_wrong_status_redirect_or_old_host(self):
        for answer in [(200, {}, b'{"status":"no"}'), (302, {}, b'{}'),
                       (200, {"location":"other"}, b'{"status":"ok"}'),
                       (200, {}, b'{"feature_flags":{},"url":"a.onrender.com"}')]:
            fetch = Mock(return_value=answer)
            self.assertRaises(SystemExit, M["probe"], M["origin"](CONFIG), [], fetch)
            fetch.assert_called_once_with(M["origin"](CONFIG) + "/app/bootstrap", "GET", {})


if __name__ == "__main__":
    unittest.main()
