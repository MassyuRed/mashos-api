"""No credentials, network, subscription writes or delivery to real users."""
import base64
from contextlib import redirect_stdout
from copy import deepcopy
from hashlib import sha256
import io
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
M = runpy.run_path(str(HERE / "play_notifications.py"))
L = runpy.run_path(str(HERE / "link_private.py"))
T = runpy.run_path(str(HERE / "test_activate.py"))
PROJECT = "test-play-123"
CFG = T["CONFIG"]
OLD, TOKYO = M["RENDER"] + M["PATH"], M["tokyo"](CFG) + M["PATH"]
ROOT = "projects/" + PROJECT + "/"
EMAIL = "notifier@" + PROJECT + ".iam.gserviceaccount.com"


class Play(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError))
        self.enterContext(patch("time.sleep"))
        self.enterContext(patch.dict(M["subscription"].__globals__, PROJECT_HASH=sha256(PROJECT.encode()).hexdigest()))
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.api = T["Cloud"]().docs["api"]
        self.api.update(ingress="INGRESS_TRAFFIC_ALL", invokerIamDisabled=True, uri=M["tokyo"](CFG))
        self.enterContext(patch.dict(L["LOGGING"], inspect=lambda *_: ("enabled", [], (deepcopy(self.api),))))
        self.row = dict(name=ROOT + "subscriptions/one", topic=ROOT + "topics/play", state="ACTIVE",
                        pushConfig=dict(pushEndpoint=OLD, oidcToken=dict(audience=OLD, serviceAccountEmail=EMAIL),
                                        attributes={"x-goog-version":"v1"}, pubsubWrapper={}))
        self.page = {"subscriptions": [self.row]}
        self.values = {M["SENDER"]: EMAIL, M["AUDIENCE"]: TOKYO}
        self.confirm, self.probe = Mock(), Mock()
        self.writes = []
        self.lost = None

    def query(self, url, body=None):
        if body is not None:
            self.assertEqual(url, M["PUBSUB"] + self.row["name"] + ":modifyPushConfig")
            self.assertEqual(set(body), {"pushConfig"})
            self.writes.append(deepcopy(body))
            if self.lost == "before":
                raise TimeoutError
            self.row.update(deepcopy(body))
            if self.lost == "after":
                raise TimeoutError
            return {}
        if url == M["PUBSUB"] + ROOT + "subscriptions?pageSize=2":
            return deepcopy(self.page)
        if url == L["ADMIN"]["endpoint"](CFG, "api"):
            return deepcopy(self.api)
        for k, value in self.values.items():
            name = "projects/" + CFG["number"] + "/secrets/" + L["BRIDGE"]["CONFIG"]["secret_id"]("api", k) + "/versions/1"
            if url == T["P"]["SM"] + name + ":access":
                return {"name": name, "payload": {"data": base64.b64encode(value.encode()).decode()}}
        raise AssertionError(url)

    def change(self, action="tokyo"):
        return M["change"](L, self.query, PROJECT, CFG, action, self.folder, self.confirm, self.probe)

    def test_registered_inspect_and_confirmed_change_do_not_print_identifiers(self):
        (self.folder / ".emlis-production").mkdir(mode=0o700)
        output = self.enterContext(redirect_stdout(io.StringIO()))
        self.enterContext(patch("sys.stdin.isatty", return_value=True))
        self.enterContext(patch("sys.stdout.isatty", return_value=True))
        self.enterContext(patch.object(Path, "home", return_value=self.folder))
        self.enterContext(patch.dict(L["LOGGING"], target=lambda: CFG))
        self.enterContext(patch.dict(L["ADMIN"], connect=lambda _: self.query))
        change = M["change"]
        self.enterContext(patch.dict(M["run"].__globals__, change=lambda *a: change(*a, probe=self.probe)))
        with patch("builtins.input", side_effect=["", "yes"]) as answer:
            M["run"](L, "registered", "inspect")
            self.assertEqual(output.getvalue(), "Emlis-PLAY-ROUTE render\n")
            answer.assert_not_called()
            with self.assertRaisesRegex(SystemExit, "cancelled"):
                M["run"](L, "registered", "tokyo")
            self.assertFalse(self.probe.called or self.writes)
            M["run"](L, "registered", "tokyo")
            self.assertEqual(answer.call_count, 2)
        self.assertEqual(len(self.writes), 1)
        self.probe.assert_called_once_with(M["tokyo"](CFG))
        push = self.row["pushConfig"]
        self.assertEqual(push["pushEndpoint"], TOKYO)
        self.assertEqual(push["oidcToken"]["audience"], TOKYO)
        self.assertIn("Emlis-PLAY-ROUTE tokyo", output.getvalue())
        for value in (CFG["number"], PROJECT, EMAIL, OLD, TOKYO, self.row["name"]):
            self.assertNotIn(value, output.getvalue())

    def test_registered_wrong_sender_version_or_project_never_changes_the_route(self):
        def attempt(action, query):
            M["change"](L, query, "registered", CFG, action, self.folder, self.confirm, self.probe)
        ref, = [x["valueSource"]["secretKeyRef"] for x in self.api["template"]["containers"][0]["env"]
                if x["name"] == M["SENDER"]]
        for action in ("inspect", "tokyo"):
            with patch.dict(ref, version="2"), self.assertRaisesRegex(SystemExit, "reference"):
                attempt(action, self.query)
            with patch.dict(self.values, {M["SENDER"]: "other@" + PROJECT + ".iam.gserviceaccount.com"}), \
                    self.assertRaisesRegex(SystemExit, "binding"):
                attempt(action, self.query)
            for email, reason in ((EMAIL + "/extra", "sender"), (EMAIL.replace(PROJECT, "other"), "project")):
                query = Mock(side_effect=self.query)
                with patch.dict(self.values, {M["SENDER"]: email}), self.assertRaisesRegex(SystemExit, reason):
                    attempt(action, query)
                self.assertFalse(any(c.args[0].startswith(M["PUBSUB"]) for c in query.call_args_list))
        self.assertFalse(self.confirm.called or self.probe.called or self.writes)

    def test_single_subscription_and_rollback_after_tokyo_failure(self):
        original = deepcopy(self.row)
        self.assertEqual(self.change("inspect"), "render")
        self.assertFalse(self.confirm.called or self.probe.called or self.writes)
        self.assertEqual(self.change(), "tokyo")
        self.assertEqual(self.row, M["routed"](original, M["tokyo"](CFG)))
        self.assertEqual(self.change(), "tokyo")
        self.assertEqual(len(self.writes), 1)
        self.assertNotIn(EMAIL, (self.folder / "play.sha256").read_text())
        self.api.clear()
        self.assertEqual(self.change("render"), "render")
        self.assertEqual(self.row, original)
        self.assertEqual(len(self.writes), 2)

    def test_drift_before_or_during_confirmation(self):
        for key, value in ((M["SENDER"], "other"), (M["AUDIENCE"], OLD)):
            with patch.dict(self.values, {key: value}), self.assertRaisesRegex(SystemExit, "binding"):
                self.change()
        with patch.dict(self.api, invokerIamDisabled=False), self.assertRaisesRegex(SystemExit, "api"):
            self.change()
        self.confirm.side_effect = lambda *_: self.row.update(topic=ROOT+"topics/other")
        with self.assertRaisesRegex(SystemExit, "changed"):
            self.change()
        self.assertFalse(self.writes)

    def test_fail_closed(self):
        push = self.row["pushConfig"]
        for obj, bad in [(self.page, {"nextPageToken": "more"}), (self.row, {"detached": True}),
                         (self.row, {"name": ROOT + "subscriptions/one/../two"}),
                         (push, {"noWrapper": {}}), (push, {"pushEndpoint": TOKYO}),
                         (push["oidcToken"], {"serviceAccountEmail":"other@example.invalid"})]:
            with patch.dict(obj, bad), self.assertRaises(SystemExit):
                self.change()
        with self.assertRaisesRegex(SystemExit, "project"):
            M["subscription"](self.query, "unrelated")
        self.probe.side_effect = SystemExit()
        with self.assertRaises(SystemExit):
            self.change()
        self.assertFalse(self.writes)

    def test_single_write_if_receipt_lost(self):
        self.lost = "after"
        self.assertEqual(self.change(), "tokyo")
        self.assertEqual(len(self.writes), 1)
        self.row["name"] += "-different"
        with self.assertRaisesRegex(SystemExit, "receipt"):
            self.change("render")
        self.assertEqual(len(self.writes), 1)

    def test_no_retry_if_change_uncertain(self):
        self.lost = "before"
        with self.assertRaisesRegex(SystemExit, "play-inspect"):
            self.change()
        self.assertEqual(len(self.writes), 1)


if __name__ == "__main__":
    unittest.main()
