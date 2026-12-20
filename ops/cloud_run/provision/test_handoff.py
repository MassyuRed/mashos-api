"""Exercise the owner terminal and typed decision boundaries using simulated resources."""
import base64
from contextlib import redirect_stdout
from datetime import timedelta
from hashlib import sha256
import io
import json
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
H = runpy.run_path(str(HERE / "handoff.py"))
X = runpy.run_path(str(HERE / "api_access.py"))
T = runpy.run_path(str(HERE / "test_activate.py"))
REFS, IMAGES = T["CONFIG"], T["IMAGES"]
WEB = "https://example.invalid"


class Handoff(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(Path, "home", return_value=self.root))
        self.enterContext(patch.object(sys.stdin, "isatty", return_value=True))
        self.output = self.enterContext(redirect_stdout(io.StringIO()))
        self.enterContext(patch.object(sys.stdout, "isatty", return_value=True))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError))
        self.cloud = T["Cloud"]()
        self.open = Mock()
        self.enterContext(patch.dict(X, main=self.open))
        self.enterContext(patch.dict(X["A"], connect=lambda cfg: self.cloud.query))
        self.enterContext(patch.dict(X["G"], target=lambda: REFS))
        private = self.root / ".emlis-production"
        private.mkdir(mode=0o700)
        bridge = X["L"]["BRIDGE"]
        origin = X["origin"](REFS)
        overrides = {bridge["CORS"]: WEB, bridge["API"]: origin,
                     bridge["AUDIENCE"]: origin + "/subscription/webhooks/google"}
        data = [REFS["project"], REFS["number"], "endpoint", overrides]
        write = bridge["CONFIG"]["write_private"]
        write(private / "refs.json", json.dumps(REFS).encode())
        write(private / "destinations.sha256", sha256(json.dumps(data, sort_keys=True).encode()).hexdigest().encode())

    def session(self, *answers, web=WEB):
        with patch("builtins.input", side_effect=answers):
            H["run"](X, IMAGES, web)

    def test_private_start_and_rollback_in_one_terminal(self):
        self.session("1", "enable-worker", "2", "enable-api", "4", "close-api", "5", "close-worker", "")
        self.assertEqual(len(self.cloud.patches), 4)
        self.assertEqual(self.output.getvalue().count("Emlis-PRIVATE-STEP"), 4)
        self.assertIn("稼働記録", self.output.getvalue())
        self.assertNotIn("secretKeyRef", self.output.getvalue())
        self.assertNotIn("取扱条件", self.output.getvalue())
        self.assertEqual(self.cloud.docs["worker"]["scaling"]["manualInstanceCount"], 0)
        self.assertEqual(self.cloud.docs["api"]["template"]["scaling"]["minInstanceCount"], 0)
        self.open.assert_not_called()

    def test_registered_origin_reuses_only_the_pinned_web_destination(self):
        name = f'projects/{REFS["number"]}/secrets/emlis-api-mymodel-cors-origins/versions/1'
        def lookup(url, *args, **kwargs):
            if url.startswith(X["P"]["SM"]):
                self.assertEqual(url, X["P"]["SM"] + name + ":access")
                self.assertFalse(args or kwargs)
                return reply
            return self.cloud.query(url, *args, **kwargs)

        reply = dict(name=name, payload=dict(data=base64.b64encode(WEB.encode()).decode()))
        with patch.dict(X["A"], connect=lambda _: lookup):
            with patch.dict(reply, name=name + "0"), self.assertRaisesRegex(SystemExit, "origin-version"):
                self.session("1", "enable-worker", web="registered")
            other = "https://other.invalid"
            with patch.dict(reply, payload=dict(data=base64.b64encode(other.encode()).decode())), \
                    self.assertRaisesRegex(SystemExit, "destination-mismatch"):
                self.session("1", "enable-worker", web="registered")
            self.assertFalse(self.cloud.patches)
            self.assertNotIn(other, self.output.getvalue())
            self.session("1", "enable-worker", "2", "enable-api", "3", web="registered")
        self.assertEqual(len(self.cloud.patches), 2)
        self.open.assert_called_once_with(["open", "--initial-concurrency", "8",
                                           "--cors-origins", WEB, "--google-audience", "endpoint"])

    def test_stop_then_resume_before_opening(self):
        self.session("1", "enable-worker", "")
        self.assertEqual(len(self.cloud.patches), 1)
        env = self.cloud.docs["worker"]["template"]["containers"][0]["env"]
        self.assertIn(dict(name="EMLIS_INITIAL_CONCURRENCY", value="8"), env)
        self.open.assert_not_called()
        self.session("2", "enable-api", "")
        self.assertEqual(len(self.cloud.patches), 2)
        self.open.assert_not_called()
        self.session("3")
        self.open.assert_called_once_with(["open", "--initial-concurrency", "8",
                                          "--cors-origins", WEB, "--google-audience", "endpoint"])

    def test_wrong_order_wrong_origin_and_blank_confirmation_make_no_change(self):
        self.session("")
        for replies in (("yes",), ("1", ""), ("1", "enable-api"), ("2", "enable-api"), ("1", "yes")):
            with self.subTest(replies=replies), self.assertRaises(SystemExit):
                self.session(*replies)
        with self.assertRaisesRegex(SystemExit, "destination-mismatch"):
            self.session("1", "enable-worker", web=WEB + ".other.invalid")
        self.assertFalse(self.cloud.patches)
        self.open.assert_not_called()

    def test_stale_answer_and_overlapping_terminal_blocked(self):
        clock = X["A"]["S"]
        now = clock["now"]()
        with patch.dict(clock, now=Mock(side_effect=[now, now + timedelta(minutes=16)])):
            self.assertRaisesRegex(SystemExit, "approval-expired", self.session, "1", "enable-worker")
        def simultaneous():
            with self.assertRaisesRegex(SystemExit, "handoff-running"):
                self.session("1", "enable-worker")
            return ""
        with patch("builtins.input", side_effect=simultaneous):
            H["run"](X, IMAGES, WEB)
        self.assertFalse(self.cloud.patches)

    def test_new_acknowledgement_cannot_be_accepted_implicitly(self):
        admin = X["A"]
        original = admin["approval"]
        with patch.dict(admin["transition"].__globals__,
                        approval=lambda *args: dict(original(*args), additional_check=False)):
            self.assertRaisesRegex(SystemExit, "handoff-review", self.session, "1", "enable-worker")
        self.assertFalse(self.cloud.patches)


if __name__ == "__main__":
    unittest.main()
