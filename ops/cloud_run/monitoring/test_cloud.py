"""Offline tests for the Cloud Shell owner command. No external calls."""
import base64
import contextlib
import hashlib
import io
import json
import pathlib
import runpy
import types
import unittest
from unittest.mock import patch, MagicMock

path = pathlib.Path(__file__).with_name("cloud.py")
m = types.SimpleNamespace(**runpy.run_path(str(path)))
PID = "emlis-prod-" + "a" * 16
NUM = "12345678901"
HOST = "fakepod1-8888.proxy.runpod.net"
EMAIL = "owner@example.invalid"
URL = "https://" + HOST + "/cocolon-emlis/v1/chat/completions"


def mocked(func, **kwargs):
    return patch.dict(func.__globals__, kwargs)


class Fake(m.Monitoring):
    def __init__(self):
        super().__init__(PID, NUM, "dummy-token")
        self.rows = {k: [] for k in m.COLLECTIONS}
        self.writes = []
    def items(self, kind):
        return self.rows[kind].copy()
    def add(self, kind, body):
        self.writes.append(kind)
        obj = dict(body, name=self.path + kind + "/fake-check-id-1")
        self.rows[kind].append(obj)
        return obj


class Setup(unittest.TestCase):
    def setUp(self):
        self.c = Fake()
        self.checks, self.channels, self.policies = self.c.rows.values()
        self.row = {"projectId": PID, "projectNumber": NUM, "name": "Emlis Production",
                    "lifecycleState": "ACTIVE", "labels": {"emlis-managed": "production-v1"}}
        self.pin = hashlib.sha256((NUM + ":" + PID).encode()).hexdigest()

    def do(self):
        return m.configure(self.c, HOST, EMAIL, True)

    def test_default_is_read_only(self):
        self.assertFalse(m.configure(self.c, HOST, EMAIL))
        self.assertEqual(self.c.writes, [])

    def test_create_and_repeat(self):
        self.assertTrue(self.do())
        self.assertTrue(self.do())
        self.assertEqual(len(self.c.writes), 3)
        spec = self.checks[0]
        self.assertEqual(spec["selectedRegions"], ["ASIA_PACIFIC", "EUROPE", "USA_OREGON"])
        self.assertEqual(spec["period"], "60s")
        self.assertTrue(spec["httpCheck"]["validateSsl"])
        self.assertEqual(spec["httpCheck"]["acceptedResponseStatusCodes"], [{"statusValue": 200}])
        self.assertEqual(spec["contentMatchers"], [{"matcher":"MATCHES_REGEX","content":"^EMLIS_9B_READY_V1$"}])
        a = self.policies[0]
        self.assertEqual(a["alertStrategy"], {"notificationPrompts": ["OPENED", "CLOSED"]})
        self.assertEqual(len(a["notificationChannels"]), 1)
        condition = a["conditions"][0]["conditionThreshold"]
        self.assertEqual((condition["thresholdValue"], condition["duration"]), (1, "120s"))
        self.assertEqual(condition["aggregations"][0]["crossSeriesReducer"], "REDUCE_COUNT_FALSE")
        self.assertNotIn(HOST, json.dumps(a))
        self.assertNotIn(EMAIL, json.dumps(a))

    def test_channel_reuse(self):
        self.c.add(m.COLLECTIONS[1], dict(type="email", enabled=True, labels={"email_address": EMAIL}))
        self.c.writes.clear()
        self.do()
        self.assertEqual(self.c.writes, [m.COLLECTIONS[0], m.COLLECTIONS[2]])

    def test_unverified(self):
        self.channels.append(dict(type="email", enabled=True, verificationStatus="UNVERIFIED",
                                  labels={"email_address": EMAIL}))
        with self.assertRaises(m.Stop):
            self.do()
        self.assertFalse(self.c.writes)

    def test_budget(self):
        self.assertEqual(m.monthly(m.check_config(PID, HOST)), 133920)
        self.checks.extend([{"period":"60s"}] * 4)
        with self.assertRaises(m.Stop):
            self.do()
        self.assertFalse(self.c.writes)

    def test_wrong_recipient(self):
        self.do()
        with self.assertRaises(m.Stop):
            m.configure(self.c, HOST, "other@example.invalid", True)
        self.assertEqual(len(self.c.writes), 3)

    def test_wrong_host(self):
        self.do()
        with self.assertRaises(m.Stop):
            m.configure(self.c, "other-" + HOST, EMAIL, True)
        self.assertEqual(len(self.c.writes), 3)

    def test_unsafe_secret(self):
        for url in (URL, URL + "?a=b", URL.replace("https:", "http:"), URL.replace(HOST, "foo.invalid"),
                    URL.replace(HOST, "x@" + HOST), URL.replace(HOST, HOST + ".invalid")):
            def read(*a, **kw):
                return {"payload": {"data": base64.b64encode(url.encode()).decode()}}
            with mocked(m.resolve_host, read_url=read, HOST_SHA256=hashlib.sha256(HOST.encode()).hexdigest()):
                if url == URL:
                    self.assertEqual(m.resolve_host(PID, "fake"), HOST)
                else:
                    with self.assertRaises(m.Stop):
                        m.resolve_host(PID, "fake")

    def test_target(self):
        with mocked(m.match_project, TARGET=self.pin):
            self.assertTrue(m.match_project(self.row))
            for changed in ({"labels": {}}, {"name":"Emlis Validation"}, {"lifecycleState":"DELETE_REQUESTED"},
                            {"projectNumber":NUM+"4"}):
                self.assertFalse(m.match_project({**self.row, **changed}))

    def test_identity(self):
        for email in (EMAIL, "other@x.iam.gserviceaccount.com"):
            cli = MagicMock(side_effect=[json.dumps([dict(account=email, status="ACTIVE")]),
                json.dumps([self.row]), json.dumps(self.row), "dummy-token"])
            with mocked(m.identity, TARGET=self.pin, gcloud=cli):
                if email == EMAIL:
                    self.assertEqual(m.identity(), (PID, NUM, email, "dummy-token"))
                else:
                    with self.assertRaises(m.Stop):
                        m.identity()

    def test_project_header(self):
        with patch.object(m.urllib.request, "build_opener") as opener:
            opener.return_value.open.return_value.__enter__.return_value.read.return_value=b"{}"
            m.read_url(m.MON+"projects/"+PID+"/uptimeCheckConfigs", "create", token="fake", body={})
            req=opener.return_value.open.call_args.args[0]
            self.assertEqual(req.get_header("X-goog-user-project"),PID)
            self.assertEqual(req.get_method(),"POST")

    def test_safe_error(self):
        for reason, label in [("SERVICE_DISABLED","api-disabled"),("IAM_PERMISSION_DENIED","iam"),
                              ("BILLING_DISABLED","billing"),("USER_PROJECT_DENIED","quota-project"),
                              ("unknown","google-response")]:
            payload={"error":{"message":HOST+" "+EMAIL+" "+NUM,"details":[{"reason":reason}]}}
            self.assertEqual(m.diagnosis(json.dumps(payload)),label)
        self.assertEqual(m.diagnosis(EMAIL),"nonstandard-response")

    def test_readonly_diagnosis(self):
        reader = MagicMock(side_effect=[{"permissions":list(m.PERMISSIONS)[1:]},{"state":"ENABLED"}])
        with mocked(m.inspect_access, read_url=reader):
            self.assertEqual(m.inspect_access(PID, NUM, "fake"), "iam=missing-check monitoring=on")
            self.assertTrue(reader.call_args_list[0].args[0].endswith(":testIamPermissions"))
            self.assertNotIn("body",reader.call_args_list[1].kwargs)
        with mocked(m.inspect_access, read_url=MagicMock(side_effect=m.Stop("denied"))):
            self.assertEqual(m.inspect_access(PID, NUM, "fake"), "iam=unknown monitoring=unknown")

    def test_enable(self):
        off, on = {"state":"DISABLED"}, {"state":"ENABLED"}
        calls=MagicMock(side_effect=[off,on,m.Stop("monitoring-ready-http-403 reason=api-disabled"),on,{}])
        cli=MagicMock()
        with mocked(m.enable_monitoring, read_url=calls, TARGET=self.pin, time=MagicMock(), gcloud=cli):
            with contextlib.redirect_stdout(io.StringIO()):
                m.enable_monitoring(PID,NUM,EMAIL,"fake")
        cli.assert_called_once_with("services", "enable", "monitoring.googleapis.com",
                                     "--project="+PID, "--account="+EMAIL)
        self.assertEqual(calls.call_count,5)
        self.assertTrue(all("body" not in c.kwargs for c in calls.call_args_list))

    def test_already_on(self):
        reader=MagicMock(side_effect=[{"state":"ENABLED"},{}])
        cli=MagicMock()
        with mocked(m.enable_monitoring, read_url=reader, TARGET=self.pin, time=MagicMock(), gcloud=cli):
            m.enable_monitoring(PID,NUM,EMAIL,"fake")
            with self.assertRaises(m.Stop):
                m.enable_monitoring(PID,NUM+"5",EMAIL,"fake")
        cli.assert_not_called()
        self.assertEqual(reader.call_count,2)

    def test_activation_refused(self):
        cli=MagicMock(side_effect=m.Stop("gcloud"))
        with mocked(m.enable_monitoring, read_url=MagicMock(return_value={"state":"DISABLED"}), TARGET=self.pin,
                    time=MagicMock(), gcloud=cli), contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(m.Stop,"enable-monitoring"):
            m.enable_monitoring(PID,NUM,EMAIL,"fake")
        cli.assert_called_once()

    def test_enable_is_explicit(self):
        action=MagicMock()
        with mocked(m.main,identity=lambda:(PID,NUM,EMAIL,"fake"),resolve_host=lambda *a:HOST,
                    enable_monitoring=action,Monitoring=lambda *a:self.c,
                    check_measurements=lambda *a:(3,3)), contextlib.redirect_stdout(io.StringIO()):
            m.main(["--enable-and-apply"])
            m.main(["--apply"])
            m.main(["--verify"])
        action.assert_called_once_with(PID,NUM,EMAIL,"fake")
        self.assertEqual(len(self.c.writes),3)

    def test_default_get(self):
        self.do()
        self.checks[0]["httpCheck"].pop("requestMethod")
        self.checks[0]["monitoredResource"]["labels"].pop("project_id")
        self.do()
        self.checks[0]["httpCheck"]["requestMethod"]="POST"
        with self.assertRaises(m.Stop):self.do()

    def disabled(self, service="monitoring",consumer=NUM):
        detail={"reason":"SERVICE_DISABLED", "metadata":{"service":service+".googleapis.com",
                                                        "consumer":"projects/"+consumer}}
        return m.ApiDisabled("create-uptimeCheckConfigs", json.dumps({"error":{"details":[detail]}}))

    def test_propagation(self):
        error=self.disabled()
        self.assertNotIn(NUM,str(error))
        operation=MagicMock(side_effect=[error,error,None])
        clock=MagicMock()
        with mocked(m.main,identity=lambda:(PID,NUM,EMAIL,"fake"),run=operation,
                    time=clock,read_url=lambda *a,**kw:{"state":"ENABLED"}),contextlib.redirect_stdout(io.StringIO()):
            m.main(["--apply"])
        self.assertEqual(operation.call_count,3)
        self.assertEqual(clock.sleep.call_count,2)

    def test_propagation_limit(self):
        for issue, state, calls in [(self.disabled("logging"), "ENABLED",1),
                                    (self.disabled("monitoring",NUM+"1"), "ENABLED",1),
                                    (self.disabled(), "DISABLED",1),
                                    (self.disabled(), "ENABLED",7)]:
            operation=MagicMock(side_effect=issue)
            with mocked(m.main,identity=lambda:(PID,NUM,EMAIL,"fake"),run=operation,time=MagicMock(),
                        read_url=lambda *a,**k:{"state":state},inspect_access=lambda *a:"checked"),contextlib.redirect_stdout(io.StringIO()),self.assertRaises(m.Stop) as caught:
                m.main(["--apply"])
            self.assertEqual(operation.call_count,calls)
            self.assertNotIn(NUM,str(caught.exception))
            self.assertNotIn(EMAIL,str(caught.exception))

    def test_partial_registration(self):
        original = self.c.add
        def partial(kind, spec):
            if kind == m.COLLECTIONS[2] and len(self.c.writes)==2 and not self.failed:
                self.failed=True
                raise self.disabled()
            return original(kind,spec)
        self.failed=False
        self.c.add=partial
        with mocked(m.main, identity=lambda: (PID, NUM, EMAIL, "dummy-token"),
                    resolve_host=lambda *a: HOST, read_url=lambda *a,**k:{"state":"ENABLED"},
                    time=MagicMock(), Monitoring=lambda *a:self.c, check_measurements=lambda *a:(3,3)), contextlib.redirect_stdout(io.StringIO()):
            m.main(["--apply"])
        self.assertTrue(self.failed)
        self.assertEqual(list(m.COLLECTIONS),self.c.writes)

    def test_403_stops_without_retry(self):
        operation=MagicMock(side_effect=m.Stop("create-uptimeCheckConfigs-http-403 reason=iam"))
        with mocked(m.main,identity=lambda:(PID,NUM,EMAIL,"dummy-token"),run=operation,
                    inspect_access=lambda *args:"iam=missing-check monitoring=on"), self.assertRaises(m.Stop) as caught:
            m.main(["--apply"])
        self.assertEqual(operation.call_count,1)
        self.assertEqual(str(caught.exception),"create-uptimeCheckConfigs-http-403 reason=iam iam=missing-check monitoring=on")

    def test_restrict_network(self):
        with patch.object(m.urllib.request, "build_opener") as opener, self.assertRaises(m.Stop):
            m.read_url("https://" + HOST + m.PATH, "probe", token="secret")
        opener.assert_not_called()
        self.assertIsNone(m.NoRedirect().redirect_request())

    def test_disabled(self):
        self.do()
        self.checks[0]["disabled"] = True
        with self.assertRaises(m.Stop):
            self.do()

    def test_missing_data(self):
        self.do()
        self.policies[0]["conditions"][0]["conditionThreshold"]["evaluationMissingData"] = "EVALUATION_MISSING_DATA_ACTIVE"
        with self.assertRaises(m.Stop):
            self.do()

    def test_changed(self):
        ident = m.configure(self.c, HOST, EMAIL, True, check_only=True)
        self.assertEqual(len(self.c.writes), 1)
        self.checks.clear()
        with self.assertRaises(m.Stop):
            m.configure(self.c, HOST, EMAIL, True, expected_id=ident)
        self.assertEqual(len(self.c.writes), 1)

    def test_only_real_checkers(self):
        for result, expect in [((0, 0), "PENDING"), ((3, 1), "REVIEW"), ((3, 3), "HEALTHY")]:
            out = io.StringIO()
            with mocked(m.main, identity=lambda: (PID, NUM, EMAIL, "dummy-token"),
                        resolve_host=lambda *a: HOST, read_url=MagicMock(side_effect=AssertionError),
                        time=MagicMock(), Monitoring=lambda *a:self.c, check_measurements=lambda *a:result), contextlib.redirect_stdout(out):
                m.main(["--apply"])
            self.assertIn(expect, out.getvalue())
            self.assertEqual(len(self.checks), 1)
            self.assertEqual(len(self.channels), int(expect == "HEALTHY"))
            self.assertEqual(len(self.policies), int(expect == "HEALTHY"))
        self.assertEqual(len(self.c.writes), 3)

    def test_channel_only_resume(self):
        self.do()
        self.policies.clear()
        self.do()
        self.assertEqual(len(self.c.writes), 4)
        self.assertEqual(len(self.checks), 1)

    def test_related(self):
        self.do()
        self.policies[0]["displayName"] = "another policy"
        with self.assertRaises(m.Stop):
            self.do()
        self.assertEqual(len(self.c.writes), 3)

    def test_no_leak(self):
        out = io.StringIO()
        with mocked(m.main, identity=lambda: (PID, NUM, EMAIL, "dummy-token"),
                    resolve_host=lambda *a: HOST, read_url=lambda *a: True, Monitoring=lambda *a:self.c, check_measurements=lambda *a:(3,3)), \
             contextlib.redirect_stdout(out):
            m.main(["--apply"])
        self.assertIn("HEALTHY", out.getvalue())
        for secret in (PID, NUM, HOST, EMAIL, "fake-check-id-1", "dummy-token"):
            self.assertNotIn(secret, out.getvalue())

    def test_wrong_pod(self):
        def read(*a, **kw):
            return {"payload": {"data": base64.b64encode(URL.encode()).decode()}}
        with mocked(m.resolve_host,read_url=read), self.assertRaises(m.Stop):
            m.resolve_host(PID,"fake")

    def test_measured(self):
        rows = [{"metric":{"labels":{"check_id":"id", "checker_location": str(i)}},
                 "resource":{"labels":{"host":HOST}}, "points":[{"value":{"boolValue":i!=0}}]}
                for i in range(3)]
        with mocked(m.check_measurements, read_url=lambda *a, **k: {"timeSeries":rows}):
            self.assertEqual(m.check_measurements(self.c, "id", HOST), (3, 2))
            rows[0]["points"][0]["value"]["boolValue"] = True
            self.assertEqual(m.check_measurements(self.c, "id", HOST), (3, 3))
            rows.append(rows[0])
            with self.assertRaises(m.Stop):
                m.check_measurements(self.c,"id",HOST)


if __name__ == "__main__":
    unittest.main()
