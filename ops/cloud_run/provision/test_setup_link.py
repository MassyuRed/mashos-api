"""Verify the isolated owner bundle using local files and no credentials."""
from contextlib import redirect_stdout
import hashlib
from urllib.error import HTTPError
import io
from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import patch, Mock

HERE = Path(__file__).resolve().parent
M = runpy.run_path(str(HERE / "setup_link.py"))
REV = "a" * 40
BASE = "https://raw.githubusercontent.com/MassyuRed/mashos-api/" + REV + "/ops/cloud_run/"
PROJECT = "fixture-play"
ARGS = [REV, "--apply", "https://emlis-api-1234567890.asia-northeast1.run.app", "https://emlis.app", "endpoint", PROJECT]


class Wrapper(unittest.TestCase):
    def setUp(self):
        self.files = []
        self.damaged = ""
        def download(cmd, check=False):
            self.assertTrue(check)
            self.assertEqual(cmd[:3], ["curl", "-q", "-fsS"])
            self.assertEqual(cmd[cmd.index("--proto") + 1], "=https")
            self.assertTrue(cmd[-1].startswith(BASE))
            path = cmd[-1][len(BASE):]
            out = Path(cmd[-2])
            self.assertNotIn(path, self.files)
            self.files.append(path)
            content = (HERE.parent / path).read_bytes()
            out.write_bytes(content + (b"\n" if path == self.damaged else b""))
            self.folder = out.parents[1]
        self.enterContext(patch("subprocess.run", side_effect=download))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError))
        self.output = self.enterContext(redirect_stdout(io.StringIO()))

    def test_closed(self):
        M["main"]([])
        for argv in ([REV], ["main", "--verify"], ARGS[:-1], ARGS + ["--other"],
                     ARGS[:-2] + ["origin", PROJECT], ["abc", "--apply"]):
            self.assertRaises(SystemExit, M["main"], argv)
        with patch.object(sys.stdin, "isatty", return_value=False):
            self.assertRaisesRegex(SystemExit, "private-terminal", M["main"], ARGS)
        self.assertFalse(self.files)

    def test_handoff_status_reads_only_route_slot_and_job_metadata(self):
        t = runpy.run_path(str(HERE / "timers.py"))
        l = runpy.run_path(str(HERE / "link_private.py"))
        p, s = l["PLAY"], t["S"]
        cfg = dict(project="emlis-prod-" + "a" * 16, number="1234567890")
        pin = hashlib.sha256(PROJECT.encode()).hexdigest()
        self.enterContext(patch.dict(l["LOGGING"], target=lambda: cfg))
        self.enterContext(patch.dict(l["FIRST"]["PROJECT"], inventory=lambda: [
            dict(projectId=PROJECT, lifecycleState="ACTIVE")]))
        self.enterContext(patch.dict(p, PROJECT_HASH=pin))
        self.enterContext(patch.dict(p["subscription"].__globals__, PROJECT_HASH=pin))
        root = "projects/" + PROJECT + "/"
        row = dict(name=root + "subscriptions/one", topic=root + "topics/play", state="ACTIVE",
                   pushConfig=dict(oidcToken=dict(serviceAccountEmail="test@" + PROJECT + ".iam.gserviceaccount.com")))
        job = dict(s["definition"](cfg["project"], "daily"), state="ENABLED",
                   scheduleTime="2026-12-20T15:00:02.001Z", status={"code": -1, "message": "private"})
        api = t["A"]["endpoint"](cfg, "daily")
        routes = {p["PUBSUB"] + root + "subscriptions?pageSize=2": {"subscriptions":[row]},
                  t["scheduler"](cfg["project"], "daily"): job,
                  api: dict(name=api.removeprefix(t["P"]["RUN"]), uid="1",
                            labels={"emlis":"production","emlis-role":"daily"}),
                  api + t["ACL"]: dict(etag="1", bindings=[
                      dict(role=f"projects/{cfg['project']}/roles/EmlisReleaseJob",
                           members=[f"serviceAccount:emlis-deployer@{cfg['project']}.iam.gserviceaccount.com"]),
                      dict(role=s["INVOKER"], members=["serviceAccount:" + s["account"](cfg["project"], "daily")])])}
        get = Mock(side_effect=routes.__getitem__)
        self.enterContext(patch.dict(l["ADMIN"], connect=lambda _: get))
        row.update(p["routed"](row, p["tokyo"](cfg)))
        M["handoff_status"](l, t, "2026-12-21")
        self.assertEqual(self.output.getvalue(), "Emlis-CHECK play=tokyo daily=scheduled "
                         "next=2026-12-21T00:00:02.001000+09:00 code=-1 attempted=0 grant=1 runs=0 latest=0\n")
        self.assertEqual([c.args for c in get.call_args_list], [(url,) for url in routes])
        row.update(p["routed"](row, p["RENDER"]))
        M["handoff_status"](l, t, "2026-12-22")
        self.assertIn("play=render daily=different", self.output.getvalue())
        row["pushConfig"]["oidcToken"]["audience"] = "other"
        M["handoff_status"](l, t, "2026-12-21")
        self.assertIn("play=unknown daily=scheduled", self.output.getvalue())
        job["state"] = "PAUSED"
        M["handoff_status"](l, t, "2026-12-21")
        self.assertIn("daily=unknown review", self.output.getvalue())
        for private in (PROJECT, cfg["project"], cfg["number"], "private"):
            self.assertNotIn(private, self.output.getvalue())

    def test_isolated_bundle(self):
        M["main"]([REV, "--verify"])
        self.assertEqual(self.files, list(M["FILES"]))
        self.assertEqual(self.output.getvalue(), "Emlis-LINK-VERIFIED\n")
        self.assertFalse(self.folder.exists())

    def test_play_bundle_separate_from_import(self):
        self.assertRaisesRegex(SystemExit, "play-options", M["main"], [REV, "--play", "any", "other"])
        self.assertFalse(self.files)
        with patch.object(sys.stdin, "isatty", return_value=False):
            self.assertRaisesRegex(SystemExit, "play-terminal", M["main"], [REV, "--play", "any", "inspect"])
        self.assertEqual(self.files, list(M["FILES"]))
        self.assertFalse(self.folder.exists())

    def test_unknown_play_project_before_any_login(self):
        with patch.object(sys.stdin, "isatty", return_value=True), patch.object(sys.stdout, "isatty", return_value=True):
            self.assertRaisesRegex(SystemExit, "play-project", M["main"], ARGS)
        self.assertFalse(self.folder.exists())

    def test_no_external_open_shortcut_or_unattended_handoff(self):
        for flags in (["--access", "open"], ["--access", "close", "yes"],
                      ["--handoff"], ["--handoff", ARGS[3], "enable-worker"]):
            self.assertRaisesRegex(SystemExit, "handoff-options", M["main"], [REV] + flags)
        with patch.object(sys.stdin, "isatty", return_value=False):
            self.assertRaisesRegex(SystemExit, "private-terminal", M["main"], [REV, "--handoff", ARGS[3]])
        self.assertFalse(self.files)

    def test_handoff_in_isolated_verified_bundle(self):
        real = runpy.run_path
        operator = Mock()
        def load(path):
            result = real(path)
            if Path(path).name == "handoff.py":
                result["run"] = operator
            return result
        with patch.object(sys.stdin, "isatty", return_value=True), patch.object(sys.stdout, "isatty", return_value=True), \
                patch("runpy.run_path", side_effect=load):
            M["main"]([REV, "--handoff", ARGS[3]])
        self.assertEqual(self.files, list(M["FILES"]))
        operator.assert_called_once()
        access, images, sites = operator.call_args.args
        self.assertEqual(sites, ARGS[3])
        self.assertTrue(callable(access["main"]))
        self.assertEqual(set(images), {"worker", "api", "daily", "push"})
        self.assertFalse(self.folder.exists())

    def test_release_policy_is_pinned_and_requires_an_interactive_owner(self):
        for args in ([], ["apply", REV], ["replace"], [REV]):
            self.assertRaisesRegex(SystemExit, "policy-options", M["main"], [REV, "--release-policy", *args])
        with patch.object(sys.stdin, "isatty", return_value=False):
            self.assertRaisesRegex(SystemExit, "private-terminal", M["main"], [REV, "--release-policy", "apply"])
        self.assertFalse(self.files)
        real, operator = runpy.run_path, Mock()
        def load(path):
            result = real(path)
            if Path(path).name == "repin.py":
                result["run"] = operator
            return result
        with patch.object(sys.stdin, "isatty", return_value=True), patch.object(sys.stdout, "isatty", return_value=True), \
                patch("runpy.run_path", side_effect=load):
            M["main"]([REV, "--release-policy", "inspect"])
        self.assertIn("access/repin.py", self.files)
        operator.assert_called_once()
        link, action = operator.call_args.args
        self.assertTrue(callable(link["LOGGING"]["target"]))
        self.assertEqual(action, "inspect")
        self.assertFalse(self.folder.exists())

    def test_timers_in_isolated_verified_bundle(self):
        args = [REV, "--timers", "inspect"]
        with patch.object(sys.stdin, "isatty", return_value=False):
            self.assertRaisesRegex(SystemExit, "private-terminal", M["main"], args)
        self.assertFalse(self.files)
        real, operator = runpy.run_path, Mock()
        def load(path):
            result = real(path)
            if Path(path).name == "timers.py":
                result["run"] = operator
            return result
        with patch.object(sys.stdin, "isatty", return_value=True), patch.object(sys.stdout, "isatty", return_value=True), \
                patch("runpy.run_path", side_effect=load):
            M["main"](args)
        self.assertEqual(self.files, list(M["FILES"]))
        operator.assert_called_once()
        images, options = operator.call_args.args
        self.assertEqual(options, ["inspect"])
        self.assertEqual(set(images), {"worker", "api", "daily", "push"})
        self.assertFalse(self.folder.exists())

    def test_mismatch_before_loading_or_login(self):
        self.damaged = "provision/private_images.json"
        with patch("runpy.run_path", side_effect=AssertionError):
            self.assertRaisesRegex(SystemExit, "link-source", M["main"], [REV, "--verify"])
        self.assertFalse(self.folder.exists())

    def test_safe_stage_diagnostics(self):
        for kind, hint in ((HTTPError("https://pubsub.googleapis.com/v1/private", 403,
                                     "private-secret", {}, None), "play-HTTP-403"),
                           (KeyError("sensitive"), "field"), (RuntimeError("hidden"), "runtime")):
            try:
                exec(compile("raise problem", "provision/activate.py", "exec"), {"problem": kind})
            except Exception as exc:
                self.assertEqual(M["explain"](exc), "Emlis-STOP activate-1-" + hint)

    def test_stage_is_not_full_link_and_requires_terminal(self):
        args = [REV, "--stage", *ARGS[2:]]
        with patch.object(sys.stdin, "isatty", return_value=False):
            self.assertRaisesRegex(SystemExit, "private-terminal", M["main"], args)
        self.assertFalse(self.files)
        callback = Mock()
        def prepare(root, rev):
            link, images, target = M["prepare"](root, rev)
            link["PLAY"]["PROJECT_HASH"] = hashlib.sha256(PROJECT.encode()).hexdigest()
            link["run"] = callback
            return link, images, target
        with patch.object(sys.stdin, "isatty", return_value=True), patch.object(sys.stdout, "isatty", return_value=True), \
                patch.dict(M["main"].__globals__, prepare=prepare):
            M["main"](args)
        self.assertEqual(self.files, list(M["FILES"]))
        self.assertEqual(callback.call_count, 1)
        self.assertEqual(callback.call_args.kwargs,
                         dict(play_project=PROJECT, owner_login=True, stage=True))
        self.assertFalse(self.folder.exists())

    def test_apply_has_no_key_entry_or_activation_mode(self):
        callback = Mock()
        def prepare(root, rev):
            link, images, target = M["prepare"](root, rev)
            link["PLAY"]["PROJECT_HASH"] = hashlib.sha256(PROJECT.encode()).hexdigest()
            link["run"] = callback
            return link, images, target
        with patch.object(sys.stdin, "isatty", return_value=True), patch.object(sys.stdout, "isatty", return_value=True), \
                patch.dict(M["main"].__globals__, prepare=prepare):
            M["main"](ARGS)
        images, target, cors, mode, api = callback.call_args.args
        self.assertEqual(set(images), {"api", "daily", "push", "worker"})
        self.assertEqual(len(target), 64)
        self.assertEqual((cors, mode, api), (ARGS[3], ARGS[4], ARGS[2]))
        callback.assert_called_once_with(images, target, cors, mode, api, play_project=PROJECT, owner_login=True)
        self.assertFalse(self.folder.exists())


if __name__ == "__main__":
    unittest.main()
