"""Cutover tests use no credentials, no scheduler and no network."""
from copy import deepcopy
from datetime import datetime, timedelta
import io
import json
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest.mock import patch
from contextlib import redirect_stdout

M = runpy.run_path(str(Path(__file__).with_name("schedules.py")))
P = M["P"]
ID = "emlis-prod-" + "b" * 16
NO = "1234567890"
IMAGES = {role: "sha256:" + str(i) * 64 for i, role in enumerate(P["KINDS"], 1)}
REFS = {"project": ID, "number": NO, "secrets": {r: {
    k: {"secret": f"emlis-{r}-" + k.lower().replace("_", "-"), "version": "1"} for k in keys}
    for r, keys in P["IMPORT"]["ALLOWED"].items()}}
NOW = datetime.fromisoformat("2026-12-17T18:02:00+09:00")


def approval(role):
    source, _, period = M["JOBS"][role]
    last = NOW.replace(hour=0 if role == "daily" else 18, minute=0)
    return {"version": M["VERSION"], "role": role, "project": ID, "number": NO,
            "images": IMAGES.copy(), "render_service": source, "render_state": "suspended",
            "reconciled": True, "duplicate_handling_verified": True, "approved": True,
            "approved_at": NOW.isoformat(), "last_render_slot": last.isoformat(),
            "first_google_slot": (last + period).isoformat()}


class Fake:
    def __init__(self):
        self.resources, self.policies, self.schedules, self.identities = {}, {}, {}, {}
        self.executions = {}
        self.writes = []
        self.ambiguous = False
        self.foreign = False
        self.wide = False
        for role, spec in P["plan"](deepcopy(REFS), IMAGES).items():
            name = f'projects/{ID}/locations/asia-northeast1/{P["KINDS"][role]}/emlis-{role}'
            doc = dict(spec, name=name, generation="1", observedGeneration="1",
                       terminalCondition={"state": "CONDITION_SUCCEEDED"})
            if role in ("worker", "api"):
                doc.update(latestReadyRevision="r1", latestCreatedRevision="r1")
                doc["trafficStatuses" if role == "api" else "instanceSplitStatuses"] = [
                    {"percent": 100, "revision": "r1"}]
                container, = spec["template"]["containers"]
                for item in container["env"]:
                    if item["name"] == "COCOLON_EMLIS_THREAD_MODE":
                        item["value"] = "active"
                    if item["name"] == "COCOLON_EMLIS_THREAD_RELEASE_APPROVED":
                        item["value"] = "true"
                if role == "api":
                    container["resources"]["cpuIdle"] = False
                    doc["template"]["scaling"]["minInstanceCount"] = 1
            if role == "worker":
                doc["scaling"]["manualInstanceCount"] = 1
            url = P["RUN"] + name
            self.resources[url] = doc
            kind = {"api": "Service", "worker": "Worker"}.get(role, "Job")
            self.policies[url] = {"etag": "original", "bindings": [{"role": f"projects/{ID}/roles/EmlisRelease{kind}",
                "members": [f"serviceAccount:emlis-deployer@{ID}.iam.gserviceaccount.com"]}]}

    def role(self, role):
        return next(item for key, item in self.resources.items() if key.endswith("emlis-" + role))

    def history(self, role):
        doc = self.role(role)
        due = M["stamp"](approval(role)["last_render_slot"])
        period = M["JOBS"][role][2]
        rows = [dict(name=doc["name"] + f"/executions/emlis-{role}-run{i}",
                     createTime=(slot+timedelta(seconds=1)).isoformat(),
                     completionTime=(slot+timedelta(seconds=4)).isoformat(),
                     taskCount=1, succeededCount=1,
                     conditions=[{"type": "Completed", "state": "CONDITION_SUCCEEDED"}])
                for i, slot in enumerate((due-period, due))]
        ref = {k: rows[-1][k] for k in ("name", "createTime", "completionTime")}
        ref["completionStatus"] = "EXECUTION_SUCCEEDED"
        doc.update(executionCount=2, latestCreatedExecution=ref)
        self.executions[role] = rows
        if role in self.schedules:
            self.schedules[role].update(lastAttemptTime=due.isoformat(), status={},
                                        userUpdateTime=(due-period-timedelta(minutes=2)).isoformat())
        return doc, ref, rows

    def query(self, url, data=None, optional=False):
        assert not url.endswith(":run")
        assert "projects/" + ID + "/" in url or url.startswith(P["CRM"] + "projects/" + NO + ":")
        if url.startswith(M["SCHED"]):
            if "?pageSize=100" in url:
                return {"locations": [{"locationId": "asia-northeast1"}, {"locationId": "us-east1"}]}
            if "?pageSize=2" in url:
                if "us-east1" in url:
                    return {"jobs": [{"name": "unrelated"}] if self.foreign else []}
                return {"jobs": list(self.schedules.values())}
            if data:
                self.writes.append(url)
                role = data["name"].split("-")[-1]
                assert role not in self.schedules
                self.schedules[role] = dict(data, state="ENABLED", userUpdateTime=NOW.isoformat(),
                                            scheduleTime=approval(role)["first_google_slot"])
                if self.ambiguous:
                    raise TimeoutError
                return self.schedules[role]
            key = url.split("-")[-1]
            return self.schedules.get(key) if optional else self.schedules[key]
        if url.startswith(P["CRM"]):
            agent = f"serviceAccount:service-{NO}@gcp-sa-cloudscheduler.iam.gserviceaccount.com"
            b = [{"role": M["AGENT"], "members": [agent]}]
            if self.wide:
                b.append({"role": M["INVOKER"], "members": ["serviceAccount:" + M["account"](ID, "push")]})
            return {"bindings": b}
        if url.startswith(M["IAM"]):
            if optional:
                return self.identities.get(url)
            if "/keys?" in url or url.endswith(":getIamPolicy"):
                return {}
            if data is None:
                return self.identities[url]
            self.writes.append(url)
            email = data["accountId"] + "@" + ID + ".iam.gserviceaccount.com"
            self.identities[url + "/" + email] = dict(data["serviceAccount"], projectId=ID, email=email)
            return self.identities[url + "/" + email]
        if ":getIamPolicy" in url:
            return self.policies[url.split(":getIamPolicy")[0]]
        if url.endswith(":setIamPolicy"):
            self.writes.append(url)
            dest = url.split(":setIamPolicy")[0]
            assert data["policy"]["etag"] == self.policies[dest]["etag"]
            self.policies[dest] = data["policy"]
            return data["policy"]
        if "/executions?" in url:
            assert data is None and "fields=" in url and "template" not in url
            role = url.split("/executions?")[0].rsplit("/emlis-", 1)[1]
            return {"executions": self.executions[role]}
        return self.resources[url]


class Schedules(unittest.TestCase):
    def setUp(self):
        self.cloud = Fake()

    def activate(self, role, **overrides):
        return M["activate"](REFS, IMAGES, role, {**approval(role), **overrides}, self.cloud.query, lambda: NOW)

    def test_offline_cli(self):
        with tempfile.TemporaryDirectory() as d:
            args = ["schedules.py"]
            for key, data in (("refs", REFS), ("images", IMAGES), ("ack", approval("push"))):
                item = Path(d) / key
                item.write_text(json.dumps(data))
                args.append(str(item))
            out = io.StringIO()
            with patch.object(sys, "argv", args), patch.dict(M["main"].__globals__, {"now": lambda: NOW}), \
                    patch.dict(P, {"connect": lambda _: self.fail("network")}), redirect_stdout(out):
                M["main"]()
            self.assertIn("offline only", out.getvalue())

    def test_independent_invokers_and_cadence(self):
        for role, cron in (("push", "*/5 * * * *"), ("daily", "0 0 * * *")):
            self.activate(role)
            job = self.cloud.schedules[role]
            self.assertEqual((job["timeZone"], job["schedule"]), ("Asia/Tokyo", cron))
            self.assertEqual(job["retryConfig"], {"retryCount": 0, "maxRetryDuration": "0s"})
            target = job["httpTarget"]
            url = P["RUN"] + f"projects/{ID}/locations/asia-northeast1/jobs/emlis-{role}"
            self.assertEqual((target["httpMethod"], target["uri"]), ("POST", url + ":run"))
            member = "serviceAccount:" + target["oauthToken"]["serviceAccountEmail"]
            self.assertEqual(self.cloud.policies[url]["bindings"][1],
                             {"role": "roles/run.invoker", "members": [member]})
            self.assertEqual(len(self.cloud.policies[url]["bindings"]), 2)
        self.assertEqual(len(self.cloud.identities), 2)
        self.assertEqual(len(self.cloud.writes), 6)

    def test_reversed_order_and_duplicate_rejected(self):
        self.activate("daily")
        self.activate("push")
        for role in ("daily", "push"):
            with self.assertRaises(SystemExit):
                self.activate(role)
        self.assertEqual(len(self.cloud.writes), 6)

    def test_stale_unconfirmed_and_mismatched_acknowledgements(self):
        for values in ({"version": "v0"}, {"number": "1"}, {"approved": 1}, {"render_state": "running"},
                       {"reconciled": False}, {"duplicate_handling_verified": False}, {"approved": False},
                       {"images": dict(IMAGES, api="bad")}, {"arbitrary": True},
                       {"last_render_slot": "2026-12-17T17:55:00+09:00"},
                       {"first_google_slot": "2026-12-17T18:10:00+09:00"},
                       {"approved_at": "2026-12-17T18:03:00+09:00"}):
            with self.assertRaises(SystemExit):
                self.activate("push", **values)
        with self.assertRaises(SystemExit):
            self.activate("daily", approved_at="2026-12-17T17:00:00+09:00")
        self.assertFalse(self.cloud.writes)

    def test_overlap_refused_at_final_check(self):
        moments = iter([NOW, NOW, NOW + timedelta(minutes=3)])
        with self.assertRaises(SystemExit):
            M["activate"](REFS, IMAGES, "push", approval("push"), self.cloud.query, lambda: next(moments))
        self.assertFalse(self.cloud.schedules)

    def test_no_manual_retry_after_lost_response(self):
        self.cloud.ambiguous = True
        self.assertEqual(self.activate("push"), M["stamp"](approval("push")["first_google_slot"]))
        with self.assertRaises(SystemExit):
            self.activate("push")
        self.assertEqual(len(self.cloud.writes), 3)

    def test_transient_create_and_read_failures_only_retry_the_read(self):
        original = self.cloud.query
        tries = []
        def lose(url, *args, **kwargs):
            result = original(url, *args, **kwargs)
            if url.startswith(M["SCHED"]):
                if url.endswith("/jobs"):
                    raise SystemExit("Emlis-STOP HTTP-504")
                if url.endswith("/jobs/emlis-push"):
                    tries.append(url)
                    if len(tries) == 1:
                        raise SystemExit("Emlis-STOP HTTP-503")
            return result
        self.cloud.query = lose
        with patch("time.sleep"):
            self.activate("push")
        self.assertEqual(len(self.cloud.writes), 3)
        self.assertEqual(len(tries), 2)

    def test_unknown_create_is_not_replayed_or_treated_as_success(self):
        for failure in ("missing", "changed", "started", "collision"):
            with self.subTest(failure=failure):
                self.cloud = Fake()
                original = self.cloud.query
                def fail(url, *args, **kwargs):
                    result = original(url, *args, **kwargs)
                    if url.startswith(M["SCHED"]) and url.endswith("/jobs"):
                        if failure == "missing":
                            self.cloud.schedules.clear()
                        elif failure == "changed":
                            result.update(timeZone="UTC")
                        elif failure == "collision":
                            raise SystemExit("Emlis-STOP HTTP-409")
                        else:
                            result.update(lastAttemptTime=NOW.isoformat())
                        raise TimeoutError
                    return result
                self.cloud.query = fail
                with patch("time.sleep"), self.assertRaises(SystemExit):
                    self.activate("push")
                self.assertEqual(len(self.cloud.writes), 3)

    def test_scheduler_dispatch_failure_or_missing_execution_after_sibling_start(self):
        self.activate("push")
        sibling = self.cloud.schedules["push"]
        before = list(self.cloud.writes)
        with patch.dict(sibling, lastAttemptTime="2026-12-16T15:00:00Z", status={}):
            with self.assertRaisesRegex(SystemExit, "push-dispatch"):
                self.activate("daily")
        self.cloud.history("push")
        for edit in ({"status": {"code": 7}}, {"status": {"code": False}},
                     {"lastAttemptTime": None}, {"lastAttemptTime": "2026-12-17T09:00:02Z"},
                     {"lastAttemptTime": "2026-12-17T08:55:00Z"}):
            with self.subTest(edit=edit), patch.dict(sibling, edit):
                with self.assertRaisesRegex(SystemExit, "push-dispatch"):
                    self.activate("daily")
                self.assertEqual(self.cloud.writes, before)

    def test_first_sibling_attempt_not_yet_due_requires_fresh_evidence(self):
        self.activate("push")
        sibling = self.cloud.schedules["push"]
        before = list(self.cloud.writes)
        later = NOW + timedelta(minutes=11)
        ack = dict(approval("daily"), approved_at=later.isoformat())
        for edit, reason in (
                ({}, "push-schedule-time"),
                ({"scheduleTime": "2026-12-17T09:14:00Z"}, "push-schedule-time"),
                ({"scheduleTime": "2026-12-17T09:20:00Z"}, "push-schedule-time"),
                ({"scheduleTime": "2026-12-17T09:15:00Z"}, "push-first-dispatch"),
                ({"scheduleTime": "2026-12-17T09:15:00Z",
                  "userUpdateTime": "2026-12-17T09:14:00Z"}, "push-first-dispatch")):
            with self.subTest(edit=edit), patch.dict(sibling, edit), self.assertRaisesRegex(SystemExit, reason):
                M["activate"](REFS, IMAGES, "daily", ack, self.cloud.query, lambda: later)
            self.assertEqual(self.cloud.writes, before)
        for key in ("userUpdateTime", "scheduleTime"):
            for value in (None, "2026-12-17T18:02:00", "unknown", 0):
                with patch.dict(sibling, {key: value}), self.assertRaisesRegex(SystemExit, "schedule-time-" + key):
                    self.activate("daily")
            with patch.dict(sibling), self.assertRaisesRegex(SystemExit, "schedule-time-" + key):
                sibling.pop(key)
                self.activate("daily")
        self.assertEqual(self.cloud.writes, before)
        sibling.update(userUpdateTime="2026-12-17T09:01:30.001234Z", scheduleTime="2026-12-17T09:05:00Z")
        self.activate("daily")

    def test_sibling_timeline_must_reach_latest_slot_without_gaps_or_duplicates(self):
        self.activate("push")
        doc, ref, rows = self.cloud.history("push")
        sibling = self.cloud.schedules["push"]
        before = list(self.cloud.writes)
        for start, end in (("08:50:01", "08:50:04"), ("09:00:01", "09:00:02"),
                           ("08:58:00", "08:58:02"), ("09:00:21", "09:00:22"),
                           ("08:55:01", "09:02:30")):
            with self.subTest(start=start), patch.dict(rows[0], createTime=f"2026-12-17T{start}Z",
                                                       completionTime=f"2026-12-17T{end}Z"), \
                    self.assertRaisesRegex(SystemExit, "push-slot-history"):
                self.activate("daily")
        later = NOW + timedelta(minutes=5)
        with patch.dict(sibling, scheduleTime="2026-12-17T09:10:00Z"), \
                self.assertRaisesRegex(SystemExit, "push-last-slot"):
            M["activate"](REFS, IMAGES, "daily", dict(approval("daily"), approved_at=later.isoformat()),
                          self.cloud.query, lambda: later)
        self.assertEqual(self.cloud.writes, before)
        rows.reverse()
        self.activate("daily")

    def test_sibling_boundary_passed_during_grant_prevents_new_schedule(self):
        self.activate("push")
        moments = iter((NOW, NOW, NOW + timedelta(minutes=3)))
        with self.assertRaisesRegex(SystemExit, "push-schedule-time"):
            M["activate"](REFS, IMAGES, "daily", approval("daily"), self.cloud.query, lambda: next(moments))
        self.assertEqual(list(self.cloud.schedules), ["push"])
        self.assertEqual(len(self.cloud.writes), 5)

    def test_daily_sibling_uses_tokyo_midnight_not_utc(self):
        self.activate("daily")
        _, _, rows = self.cloud.history("daily")
        sibling = self.cloud.schedules["daily"]
        before = list(self.cloud.writes)
        with patch.dict(sibling, scheduleTime="2026-12-18T00:00:00Z"), \
                self.assertRaisesRegex(SystemExit, "daily-schedule-time"):
            self.activate("push")
        with patch.dict(rows[0], createTime="2026-12-15T16:00:00Z", completionTime="2026-12-15T16:00:01Z"), \
                self.assertRaisesRegex(SystemExit, "daily-slot-history"):
            self.activate("push")
        self.assertEqual(self.cloud.writes, before)
        sibling.update(scheduleTime="2026-12-17T15:00:00Z", lastAttemptTime="2026-12-16T15:00:00Z")
        self.activate("push")

    def test_scheduler_defaults_and_paused_inspection(self):
        self.activate("push")
        doc, _, _ = self.cloud.history("push")
        sibling = self.cloud.schedules["push"]
        sibling.update(state="PAUSED", status={"code": 0})
        target = sibling["httpTarget"]
        target["headers"] = {"Content-type": "application/json", "User-Agent": "Google-Cloud-Scheduler"}
        target["oauthToken"].pop("scope")
        M["check_schedule"](ID, "push", sibling, state="PAUSED")
        M["check_attempt"]("push", sibling, doc)
        self.assertRaises(SystemExit, M["check_schedule"], ID, "push", sibling)
        sibling["state"] = "ENABLED"
        self.activate("daily")

    def test_service_account_visibility_and_policy_reads_do_not_repeat_writes(self):
        original = self.cloud.query
        returns = []
        def delayed(url, data=None, optional=False):
            result = original(url, data, optional)
            if optional and url.startswith(M["IAM"]) and result and not returns:
                returns.append("identity")
                return None
            if url.startswith(P["RUN"]) and ":getIamPolicy" in url and len(result["bindings"]) == 2 \
                    and returns == ["identity"]:
                returns.append("grant")
                return dict(result, bindings=result["bindings"][:1])
            return result
        self.cloud.query = delayed
        with patch("time.sleep"):
            self.activate("push")
        self.assertEqual(returns, ["identity", "grant"])
        self.assertEqual(len(self.cloud.writes), 3)

    def test_schedule_sender_policy_or_config_change_prevents_next_write(self):
        self.activate("push")
        self.cloud.history("push")
        account = next(iter(self.cloud.identities.values()))
        target = self.cloud.schedules["push"]["httpTarget"]
        before = list(self.cloud.writes)
        for at, edit in ((account, {"disabled": True}), (account, {"displayName": "different"}),
                         (target, {"headers": {"Content-Type": "text/plain"}}),
                         (target["oauthToken"], {"scope": "nonstandard"}),
                         (self.cloud.policies[P["RUN"] + self.cloud.role("api")["name"]], {"bindings": []}),
                         (self.cloud.policies[P["RUN"] + self.cloud.role("worker")["name"]], {"bindings": []})):
            with self.subTest(edit=edit), patch.dict(at, edit), self.assertRaises(SystemExit):
                self.activate("daily")
            self.assertEqual(before, self.cloud.writes)
        original = self.cloud.query
        for suffix, value in (("/keys?keyTypes=USER_MANAGED", {"keys": [{}]}),
                              (":getIamPolicy", {"bindings": [{}]})):
            def changed(url, *args, **kwargs):
                return value if url.startswith(M["IAM"]) and url.endswith(suffix) else original(url, *args, **kwargs)
            self.cloud.query = changed
            with self.assertRaisesRegex(SystemExit, "trigger-credential"):
                self.activate("daily")
            self.assertEqual(before, self.cloud.writes)

    def test_fails_before_writes_for_unsafe_production_state(self):
        for mutate in (lambda f: f.role("push").update(executionCount=1),
                       lambda f: f.role("daily")["template"]["template"].update(maxRetries=1),
                       lambda f: f.role("api")["template"].update(serviceAccount="unknown"),
                       lambda f: f.role("worker")["template"]["containers"][0]["env"][-1].update(value="false"),
                       lambda f: f.role("worker")["scaling"].update(manualInstanceCount=0),
                       lambda f: setattr(f, "foreign", True), lambda f: setattr(f, "wide", True)):
            self.cloud = Fake()
            mutate(self.cloud)
            with self.assertRaises(SystemExit):
                self.activate("push")
            self.assertFalse(self.cloud.writes)

    def test_revoked_during_handoff_never_schedules(self):
        original = self.cloud.query
        def revoke(url, *args, **kwargs):
            if "/locations?pageSize=100" in url and self.cloud.writes:
                for policy in self.cloud.policies.values():
                    policy["bindings"] = policy["bindings"][:1]
            return original(url, *args, **kwargs)
        self.cloud.query = revoke
        with self.assertRaisesRegex(SystemExit, "existing-schedule-permissions"):
            self.activate("push")
        self.assertFalse(self.cloud.schedules)

    def test_incomplete_first_schedule_cannot_be_ignored(self):
        for fault in ("grant", "identity", "version", "retry", "parallel"):
            with self.subTest(fault=fault):
                self.cloud = Fake()
                self.activate("push")
                doc = self.cloud.role("push")
                url = P["RUN"] + doc["name"]
                unit = doc["template"]["template"]
                if fault == "grant":
                    self.cloud.policies[url]["bindings"].pop()
                elif fault == "identity":
                    self.cloud.policies[url]["bindings"][-1]["members"].append("serviceAccount:unrelated")
                elif fault == "version":
                    first = next(x for x in unit["containers"][0]["env"] if "valueSource" in x)
                    first["valueSource"]["secretKeyRef"]["version"] = "latest"
                elif fault == "retry":
                    unit["maxRetries"] = 1
                else:
                    doc["template"]["taskCount"] = 2
                self.cloud.history("push")
                before = list(self.cloud.writes)
                with self.assertRaises(SystemExit):
                    self.activate("daily")
                self.assertEqual(before, self.cloud.writes)

    def test_unchanged_sibling_can_have_finished(self):
        self.activate("daily")
        self.cloud.history("daily")
        self.activate("push")
        self.assertEqual(len(self.cloud.schedules),2)

    def test_unsettled_or_incomplete_sibling_blocks_new_trigger(self):
        self.activate("push")
        doc, ref, rows = self.cloud.history("push")
        before = list(self.cloud.writes)
        for target, edit in ((doc, {"executionCount": 3}), (doc, {"latestCreatedExecution": {"name": "prior"}}),
                             (ref, {"completionStatus": "EXECUTION_FAILED"}),
                             (ref, {"completionStatus": "EXECUTION_RUNNING"}),
                             (ref, {"name": ref["name"].replace("push", "daily")}),
                             (rows[0], {"failedCount": 1}), (rows[0], {"runningCount": 1}),
                             (rows[0], {"cancelledCount": 1}), (rows[0], {"retriedCount": 1}),
                             (rows[1], {"completionTime": "2026-12-17T09:00:09Z"})):
            with self.subTest(edit=edit), patch.dict(target, edit):
                with self.assertRaisesRegex(SystemExit, "push-execution"):
                    self.activate("daily")
                self.assertEqual(self.cloud.writes, before)
                self.assertNotIn("daily", self.cloud.schedules)

    def test_revision_and_runtime_must_be_active_before_writes(self):
        for role, split, statuses in (("api", "traffic", "trafficStatuses"),
                                      ("worker", "instanceSplits", "instanceSplitStatuses")):
            for change in ({"latestCreatedRevision": "r2"}, {"latestReadyRevision": None},
                           {split: [{"type": "PINNED", "percent": 100}]},
                           {statuses: [{"revision": "r0", "percent": 100}]},
                           {statuses: [{"revision": "r1", "percent": 99}]}, {statuses: []}):
                with self.subTest(role=role, change=change), patch.dict(self.cloud.role(role), change):
                    with self.assertRaisesRegex(SystemExit, role + "-revision"):
                        self.activate("daily")
                    self.assertFalse(self.cloud.writes)
        api = self.cloud.role("api")
        for target, change in ((api["template"]["scaling"], {"minInstanceCount": 0}),
                               (api["template"]["scaling"], {"maxInstanceCount": 2}),
                               (api["scaling"], {"scalingMode": "MANUAL"}),
                               (api["template"]["containers"][0]["resources"], {"cpuIdle": True})):
            with self.subTest(change=change), patch.dict(target, change):
                with self.assertRaisesRegex(SystemExit, "api-not-ready"):
                    self.activate("push")
                self.assertFalse(self.cloud.writes)

    def test_setting_or_capacity_drift_before_cutover(self):
        for key in ("api", "worker", "daily"):
            with self.subTest(key=key):
                self.cloud = Fake()
                unit = self.cloud.role(key)["template"]
                if key == "daily":
                    unit = unit["template"]
                first = next(x for x in unit["containers"][0]["env"] if "valueSource" in x)
                first["valueSource"]["secretKeyRef"]["version"] = "2"
                with self.assertRaises(SystemExit):
                    self.activate("push")
                self.assertFalse(self.cloud.writes)
        for value in ("8", "20", "0", "9", "one"):
            self.cloud = Fake()
            env = self.cloud.role("worker")["template"]["containers"][0]["env"]
            env.append({"name": "EMLIS_INITIAL_CONCURRENCY", "value": value})
            if value == "8":
                self.activate("push")
            else:
                with self.assertRaises(SystemExit):
                    self.activate("push")
                self.assertFalse(self.cloud.writes)

    def test_tokyo_dispatch_seconds_within_cron_minute_only(self):
        moment = datetime.fromisoformat("2026-12-20T11:08:00+09:00")
        push = {"scheduleTime": "2026-12-20T02:10:02.002938Z",
                "lastAttemptTime": "2026-12-20T02:05:00.839464Z"}
        timeline = [(moment.replace(minute=5, second=1), moment.replace(minute=5, second=20), True)]
        M["check_sibling_slots"]("push", push, timeline, moment)
        for t in ("02:09:59.999999", "02:11:00", "02:15:00"):
            with patch.dict(push, scheduleTime="2026-12-20T" + t + "Z"), self.assertRaisesRegex(
                    SystemExit, "push-schedule-time"):
                M["check_sibling_slots"]("push", push, timeline, moment)
        for role in ("daily", "push"):
            slot = M["stamp"](approval(role)["first_google_slot"])
            job = dict(M["definition"](ID, role), state="ENABLED")
            for delta in (0, 2.002938, 59.999999):
                job["scheduleTime"] = (slot + timedelta(seconds=delta)).isoformat()
                M["check_schedule"](ID, role, job, slot)
            for delta in (-.000001, 60, 300):
                job["scheduleTime"] = (slot + timedelta(seconds=delta)).isoformat()
                with self.assertRaisesRegex(SystemExit, "inspect-first-dispatch"):
                    M["check_schedule"](ID, role, job, slot)

    def test_detects_incorrect_first_time_or_target(self):
        self.activate("push")
        for mutate in (lambda j: j.update(scheduleTime=NOW.isoformat()),
                       lambda j: j["retryConfig"].update(retryCount=1),
                       lambda j: j["httpTarget"].update(uri="https://example.org/"),
                       lambda j: j.update(lastAttemptTime=NOW.isoformat())):
            job = deepcopy(self.cloud.schedules["push"])
            mutate(job)
            with self.assertRaises(SystemExit):
                M["check_schedule"](ID, "push", job, M["stamp"](approval("push")["first_google_slot"]))


if __name__ == "__main__":
    unittest.main()
