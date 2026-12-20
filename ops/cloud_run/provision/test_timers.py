"""No credentials. Simulate scheduler control, interrupted writes, and the full private rollback."""
from contextlib import redirect_stdout
from copy import deepcopy
from datetime import timedelta
import io
import json
from pathlib import Path
import runpy
import unittest
from urllib.error import HTTPError, URLError
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
M = runpy.run_path(str(HERE / "timers.py"))
T = runpy.run_path(str(HERE / "test_activate.py"))
U = runpy.run_path(str(HERE / "test_schedules.py"))
A, S, X = M["A"], M["S"], M["X"]
CFG, IMAGES, PROJECT = T["CONFIG"], T["IMAGES"], T["ID"]
NOW = U["NOW"]


class Timers(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError))
        self.enterContext(patch("time.sleep"))
        self.out = self.enterContext(redirect_stdout(io.StringIO()))
        self.cloud = T["Cloud"]()
        self.run_step("enable-worker")
        self.run_step("enable-api")
        self.enterContext(patch.dict(U["Fake"].__init__.__globals__, ID=PROJECT, NO=CFG["number"],
                                     REFS=CFG, IMAGES=IMAGES))
        self.other = U["Fake"]()
        self.other.executions = self.cloud.executions
        for role, doc in self.cloud.docs.items():
            url = A["endpoint"](CFG, role)
            self.other.resources[url] = doc
            self.other.policies[url] = dict(self.cloud.query(url + ":getIamPolicy"), etag="v1")
        self.confirm = Mock()
        self.changes = []
        self.lost, self.failure = set(), set()

    def run_step(self, action):
        q = self.query if hasattr(self, "other") else self.cloud.query
        ack = A["transition"](q, CFG, IMAGES, action, limit=8)
        ack.update({k: True for k, v in ack.items() if v is False})
        ack["approved_at"] = S["now"]().isoformat(timespec="seconds")
        return A["transition"](q, CFG, IMAGES, action, ack, limit=8)

    def seed(self, *roles):
        for role in roles:
            S["activate"](CFG, IMAGES, role, U["approval"](role), self.other.query, lambda: NOW)
            self.other.history(role)

    def query(self, url, body=None, method=None):
        self.assertFalse(url.endswith((":run", ":resume")) or method == "DELETE")
        if url.endswith(":pause"):
            self.assertEqual(method, "POST")
            self.assertIsNone(body)
            role = url.split("-")[-1].split(":")[0]
            self.assertEqual(url, M["scheduler"](PROJECT, role) + ":pause")
            job = self.other.schedules[role]
            self.assertEqual(job["state"], "ENABLED")
            action = "pause-" + role
            self.changes.append(action)
            if action not in self.failure:
                job["state"] = "PAUSED"
            if action in self.lost or action in self.failure:
                raise TimeoutError
            return deepcopy(job)
        if url.endswith(":setIamPolicy"):
            endpoint = url.split(":setIamPolicy")[0]
            stored = self.other.policies[endpoint]
            self.assertEqual(body["updateMask"], "bindings,etag")
            self.assertEqual(body["policy"]["etag"], stored["etag"])
            self.assertEqual(body["policy"]["bindings"], [stored["bindings"][0]])
            action = "revoke-" + endpoint.split("-")[-1]
            self.changes.append(action)
            if action not in self.failure:
                self.other.policies[endpoint] = dict(body["policy"], etag="v2")
            if action in self.lost or action in self.failure:
                raise TimeoutError
            return {}
        if url.endswith("/jobs?pageSize=3"):
            return {"jobs": deepcopy(list(self.other.schedules.values())) if "/asia-northeast1/" in url else []}
        if url.startswith(S["SCHED"]) and "/jobs/" in url:
            return deepcopy(self.other.query(url))
        if url.endswith(M["ACL"]):
            return deepcopy(self.other.policies[url.split(":getIamPolicy")[0]])
        return self.cloud.query(url, body, method)

    def pause(self):
        M["pause"](self.query, CFG, self.confirm)

    def test_first_handoff_two_executions_per_job_pause_then_private_rollback(self):
        self.seed("push", "daily")
        before = deepcopy(self.cloud.executions)
        with self.assertRaisesRegex(SystemExit, "scheduler"):
            self.run_step("close-api")
        self.pause()
        self.pause()
        self.confirm.assert_called_once()
        self.assertEqual(self.changes, ["pause-push", "pause-daily", "revoke-push", "revoke-daily"])
        self.assertEqual([v["state"] for v in self.other.schedules.values()], ["PAUSED"] * 2)
        self.run_step("close-api")
        self.run_step("close-worker")
        self.assertEqual(self.cloud.docs["worker"]["scaling"]["manualInstanceCount"], 0)
        self.assertEqual(self.cloud.executions, before)
        with self.assertRaisesRegex(SystemExit, "scheduler"):
            self.run_step("enable-worker")
        self.assertNotIn(PROJECT, self.out.getvalue())

    def test_lost_successes_are_reconciled_without_replaying_a_write(self):
        self.seed("push", "daily")
        self.lost.update(["pause-push", "pause-daily", "revoke-push", "revoke-daily"])
        self.pause()
        self.assertEqual(len(self.changes), 4)
        self.assertEqual(set(self.changes), self.lost)

    def test_interrupted_pause_or_revocation_recovers_only_remaining_steps(self):
        self.seed("push", "daily")
        for fault in ("pause-daily", "revoke-daily"):
            self.failure = {fault}
            with self.assertRaisesRegex(SystemExit, "timer-inspect"):
                self.pause()
            self.assertEqual(self.changes.count(fault), 1)
            with self.assertRaises(SystemExit):
                self.run_step("close-api")
        self.failure.clear()
        self.pause()
        self.assertEqual(self.changes.count("pause-push"), 1)
        self.assertEqual(self.changes.count("revoke-push"), 1)
        self.run_step("close-api")

    def test_partial_setup_grant_without_schedule_can_be_revoked(self):
        S["grant"](self.other.query, PROJECT, "push")
        self.pause()
        self.assertEqual(self.changes, ["revoke-push"])
        self.assertFalse(self.other.schedules)

    def test_ambiguous_execution_does_not_stop_the_clocks_from_being_paused(self):
        self.seed("push")
        rows = self.cloud.executions["push"]
        rows[0]["runningCount"] = 1
        self.pause()
        self.assertIn("review", self.out.getvalue())
        with self.assertRaisesRegex(SystemExit, "push-execution"):
            self.run_step("close-api")
        rows[0].pop("runningCount")
        self.other.schedules["push"]["status"] = {"code": 7}
        with self.assertRaisesRegex(SystemExit, "push-dispatch"):
            self.run_step("close-api")

    def test_unrelated_job_public_api_or_changed_authority_blocks_every_write(self):
        self.seed("daily")
        job = self.other.schedules["daily"]
        api = self.cloud.docs["api"]
        policy = self.other.policies[A["endpoint"](CFG, "daily")]
        for obj, change in ((api, {"ingress": "INGRESS_TRAFFIC_ALL"}),
                            (job, {"name": job["name"] + "-other"}),
                            (job, {"schedule": "* * * * *"}),
                            (policy, {"bindings": policy["bindings"] + [{"members": ["unrelated"]}]})):
            with patch.dict(obj, change), self.assertRaises(SystemExit):
                self.pause()
        self.confirm.assert_not_called()
        self.confirm.side_effect = lambda: policy.update(etag="different")
        with self.assertRaisesRegex(SystemExit, "timer-changed"):
            self.pause()
        self.assertFalse(self.changes)

    def test_only_explicit_confirmation_can_write(self):
        self.seed("daily")
        with patch("builtins.input", return_value="yes"), self.assertRaisesRegex(SystemExit, "cancelled"):
            M["pause"](self.query, CFG, M["approve_pause"])
        self.assertFalse(self.changes)

    def test_new_approval_matches_the_existing_window_and_gap_protocol(self):
        for role in ("push", "daily"):
            expected = U["approval"](role)
            self.assertEqual(M["proposal"](CFG, IMAGES, role, expected["last_render_slot"], None, NOW), expected)
        snap = dict(checked_at=NOW.isoformat(), pending_bundles=2, prior_delivery=0,
                    invalid_bundles=0, tokyo_slots=0, tokyo_permits=0, rls_filtered=False)
        last = NOW.replace(hour=17, minute=45).isoformat()
        ack = M["proposal"](CFG, IMAGES, "push", last, json.dumps(snap), NOW)
        self.assertEqual(ack["pause_review"]["missed_slots"], 3)
        self.assertEqual(ack["pause_review"]["carry_bundles"], 2)
        for wrong in (None, dict(snap, prior_delivery=1), dict(snap, invalid_bundles=True),
                      dict(snap, checked_at=(NOW-timedelta(minutes=5)).isoformat())):
            with self.assertRaises(SystemExit):
                M["proposal"](CFG, IMAGES, "push", last, json.dumps(wrong) if wrong else None, NOW)
        with self.assertRaises(SystemExit):
            M["proposal"](CFG, IMAGES, "daily", (NOW-timedelta(days=1)).replace(hour=0, minute=0).isoformat(), None, NOW)

    def test_gap_requires_unfiltered_source_before_confirmation_or_cloud_access(self):
        last = NOW.replace(hour=17, minute=45).isoformat()
        old = dict(checked_at=NOW.isoformat(), pending_bundles=0, prior_delivery=0,
                   invalid_bundles=0, tokyo_slots=0, tokyo_permits=0)
        decide, connect = Mock(), Mock(side_effect=AssertionError)
        with patch.dict(S, now=lambda: NOW), patch.dict(A, connect=connect):
            for data in (old, dict(old, rls_filtered=True), dict(old, rls_filtered=0),
                         dict(old, rls_filtered="false"), dict(old, rls_filtered=None),
                         {"rls_filtered": False}):
                with self.subTest(data=data), self.assertRaises(SystemExit):
                    M["start"](CFG, IMAGES, "push", last, json.dumps(data), decide=decide)
        decide.assert_not_called()
        connect.assert_not_called()

    def test_first_slot_cannot_move_during_consent(self):
        last = U["approval"]("push")["last_render_slot"]
        with patch.dict(S, now=Mock(side_effect=[NOW, NOW+timedelta(minutes=4)])), \
                patch.dict(A, connect=Mock(side_effect=AssertionError)):
            with self.assertRaisesRegex(SystemExit, "stale-or-overlapping"):
                M["start"](CFG, IMAGES, "push", last, None, decide=Mock())

    def test_pause_retries_only_the_read(self):
        write = Mock(side_effect=TimeoutError)
        read = Mock(side_effect=[TimeoutError, False, True])
        M["once"](write, read)
        write.assert_called_once()
        self.assertEqual(read.call_count, 3)

    def test_daily_cannot_use_stale_confirmation(self):
        last = U["approval"]("daily")["last_render_slot"]
        with patch.dict(S, now=Mock(side_effect=[NOW, NOW+timedelta(minutes=16)])), \
                patch.dict(A, connect=lambda _: self.remote_query):
            self.assertRaisesRegex(SystemExit, "timer-expired", M["start"],
                                   CFG, IMAGES, "daily", last, None, decide=Mock())

    def remote_query(self, url, body=None):
        try:
            return self.other.query(url, body)
        except KeyError:
            if body is None and (url.startswith(S["IAM"]) or url.startswith(S["SCHED"])):
                raise HTTPError(url, 404, "", {}, None)
            raise

    def test_start_rechecks_public_api_and_privacy_before_grant(self):
        api = self.cloud.docs["api"]
        inspect = Mock()
        decide = Mock()
        activation = S["activate"]
        last = U["approval"]("push")["last_render_slot"]
        def start():
            M["start"](CFG, IMAGES, "push", last, None, decide=decide)
        with patch.dict(S, now=lambda: NOW, activate=lambda *a: activation(*a, clock=lambda: NOW)), \
                patch.dict(A, connect=lambda _: self.remote_query), patch.dict(X["G"], inspect=inspect):
            inspect.return_value = ("enabled", [], (api,))
            self.assertRaisesRegex(SystemExit, "timer-api", start)
            api.update(ingress=X["EXTERNAL"], invokerIamDisabled=True)
            inspect.return_value = ("disabled", [], (api,))
            self.assertRaisesRegex(SystemExit, "timer-api", start)
            inspect.return_value = ("enabled", [], (dict(api, etag="changed"),))
            self.assertRaisesRegex(SystemExit, "timer-api-changed", start)
            self.assertFalse(self.other.writes)
            inspect.return_value = ("enabled", [], (api,))
            start()
            self.assertEqual(set(self.other.schedules), {"push"})
            self.assertIn("Emlis-SCHEDULE-READY push", self.out.getvalue())

    def test_existing_daily_checked_readonly_even_after_uncertain_reply(self):
        self.seed("push")
        ack = U["approval"]("daily")
        S["activate"](CFG, IMAGES, "daily", ack, self.other.query, lambda: NOW)
        writes = list(self.other.writes)
        def query(url, body=None):
            if url.startswith(S["IAM"]):
                return self.other.query(url, body)
            return self.query(url, body)
        with patch.dict(S, now=lambda: NOW), patch.dict(A, connect=lambda _: query):
            def check():
                M["start"](CFG, IMAGES, "daily", ack["last_render_slot"], None, decide=self.confirm)
            check()
            self.assertIn("Emlis-SCHEDULE-READY daily " + ack["first_google_slot"] + " existing", self.out.getvalue())
            for change in ({"state": "PAUSED"}, {"scheduleTime": NOW.isoformat()}, {"lastAttemptTime": NOW.isoformat()}):
                with patch.dict(self.other.schedules["daily"], change), self.assertRaises(SystemExit):
                    check()
            with patch.dict(self.cloud.docs["daily"], executionCount=1), self.assertRaises(SystemExit):
                check()
            policy = self.other.policies[A["endpoint"](CFG,"daily")]
            with patch.dict(policy, bindings=policy["bindings"][:1]), self.assertRaisesRegex(SystemExit, "daily-grant"):
                check()
        self.confirm.assert_not_called()
        self.assertEqual(self.other.writes, writes)

    def test_daily_missing_is_only_404_and_activates_once(self):
        self.seed("push")
        api = self.cloud.docs["api"]
        api.update(ingress=X["EXTERNAL"], invokerIamDisabled=True)
        ack = U["approval"]("daily")
        activation = S["activate"]
        with patch.dict(S, now=lambda: NOW, activate=lambda *a: activation(*a, clock=lambda: NOW)), \
                patch.dict(A, connect=lambda _: self.remote_query), patch.dict(X["G"], inspect=lambda *_: ("enabled", [], (api,))):
            M["start"](CFG, IMAGES, "daily", ack["last_render_slot"], None, decide=self.confirm)
        self.confirm.assert_called_once_with("daily")
        self.assertEqual(set(self.other.schedules), {"push","daily"})
        self.assertIn("Emlis-SCHEDULE-READY daily", self.out.getvalue())

    def test_only_optional_get_can_be_absent(self):
        for failure in (URLError("offline"), HTTPError("test", 403, "", {}, None), HTTPError("test", 404, "", {}, None)):
            remote = Mock(side_effect=failure)
            with patch.dict(A, connect=lambda _: remote):
                query = M["connect_timer"](CFG)
                with self.assertRaises((SystemExit, URLError)):
                    query("test", {"op":"write"}, optional=True)
                remote.assert_called_once()
                if getattr(failure, "code", None) == 404:
                    self.assertIsNone(query("test", optional=True))
                else:
                    with self.assertRaises((SystemExit, URLError)):
                        query("test", optional=True)

    def test_inspection_and_invalid_arguments_do_not_write(self):
        self.seed("daily", "push")
        with patch("sys.stdin.isatty", return_value=True), patch("sys.stdout.isatty", return_value=True), \
                patch.dict(X["G"], target=lambda: CFG), patch.dict(A, connect=lambda _: self.query):
            for args in ([], ["run"], ["pause", "yes"], ["daily", "a", "b", "c"]):
                self.assertRaisesRegex(SystemExit, "timer-options", M["run"], IMAGES, args)
            M["run"](IMAGES, ["inspect"])
        self.assertEqual(self.out.getvalue().count("runs=2 matched"), 2)
        self.assertFalse(self.changes)


if __name__ == "__main__":
    unittest.main()
