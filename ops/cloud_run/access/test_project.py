"""Offline tests only. No Cloud Shell, Google credentials or live APIs."""
import contextlib
import io
import json
from pathlib import Path
import runpy
import subprocess
import unittest
from unittest.mock import patch

module = runpy.run_path(str(Path(__file__).with_name("project.py")))
boot, install = module["boot"], module["install"]
SOURCE, TARGET = "source-project", "emlis-prod-" + "3" * 16
BILL, NUMBER, PIN = "AAAAAA-123456-ABCDEF", "1234567890", "a" * 40


class InstallerTest(unittest.TestCase):
    def setUp(self):
        self.records = {
            SOURCE: {"name": "Emlis Validation", "projectId": SOURCE,
                     "projectNumber": "7368123439", "lifecycleState": "ACTIVE"},
            "another": {"projectId": "another", "name": "Unrelated", "lifecycleState": "ACTIVE"},
        }
        self.bills = {SOURCE: BILL}
        self.services = []
        self.competing = False
        self.calls = []
        self.writes = []
        self.output = io.StringIO()
        self.enterContext(contextlib.redirect_stdout(self.output))
        self.enterContext(patch.object(boot, "VALIDATION", module["digest"](SOURCE)))
        self.enterContext(patch("subprocess.run", side_effect=self.command))
        self.enterContext(patch("time.sleep"))
        self.enterContext(patch("secrets.token_hex", return_value="3" * 16))
        self.terminal = self.enterContext(patch("sys.stdin.isatty", return_value=True))
        self.answer = self.enterContext(patch("builtins.input", return_value="yes"))
        self.setup = self.enterContext(patch.object(boot, "Setup"))

    def command(self, argv, **options):
        self.assertEqual(argv[0], "gcloud")
        self.assertIs(options["stdin"], subprocess.DEVNULL)
        self.assertTrue(options["capture_output"])
        self.assertNotIn("--set-as-default", argv)
        self.calls.append(argv)
        args = [s for s in argv[1:] if not s.startswith("--")]
        if args == ["projects", "list"]:
            data = list(self.records.values())
        elif args == ["services", "list"]:
            self.assertIn("--project=" + TARGET, argv)
            self.assertIn("--enabled", argv)
            data = self.services
        else:
            pid = args[-1]
            self.assertIn("--project=" + pid, argv)
            if args == ["billing", "projects", "describe", pid]:
                data = {"projectId": pid}
                if self.bills.get(pid):
                    data.update(billingAccountName="billingAccounts/" + self.bills[pid],
                                billingEnabled=True)
            elif args == ["projects", "describe", TARGET]:
                data = self.records[TARGET]
            elif args == ["projects", "create", TARGET]:
                self.assertNotIn(TARGET, self.records)
                self.assertIn("--name=Emlis Production", argv)
                self.writes.append("create")
                labels = next(s[9:] for s in argv if s.startswith("--labels="))
                self.records[pid] = dict(name=boot.MARK, projectId=pid, projectNumber=NUMBER,
                                         lifecycleState="ACTIVE",
                                         labels=dict(part.split("=") for part in labels.split(",")))
                if self.competing:
                    self.records["another"]["name"] = boot.MARK
                data = {}
            elif args == ["billing", "projects", "link", TARGET]:
                self.assertNotIn(TARGET, self.bills)
                self.assertIn("--billing-account=" + BILL, argv)
                self.writes.append("link")
                self.bills[pid] = BILL
                data = {}
            else:
                self.fail("unexpected action")
        return subprocess.CompletedProcess(argv, 0, json.dumps(data), "")

    def test_create_then_repeat(self):
        for iteration in range(2):
            self.output.seek(0)
            self.output.truncate(0)
            install(PIN)
            self.assertEqual(self.writes, ["create", "link"])
            self.setup.assert_called_with(TARGET, NUMBER, PIN, apply=True, bind=False)
            self.assertEqual(self.setup.return_value.run.call_count, iteration + 1)
            lines = self.output.getvalue().splitlines()
            self.assertEqual(lines[-1], f"Emlis-PRODUCTION-READY {NUMBER}:{TARGET}")
            for private in (TARGET, SOURCE, NUMBER, BILL, "7368123439"):
                self.assertNotIn(private, "".join(lines[:-1]))
        self.assertEqual(self.answer.call_count, 2)

    def test_interrupted_before_link(self):
        original = boot.gcloud

        def interrupt(project, step, *args):
            if step == "link":
                raise SystemExit("Emlis-STOP interrupted")
            return original(project, step, *args)

        with patch.object(boot, "gcloud", side_effect=interrupt), self.assertRaises(SystemExit):
            install(PIN)
        self.assertEqual(self.writes, ["create"])
        self.assertNotIn(TARGET, self.output.getvalue())
        self.assertNotIn("READY", self.output.getvalue())
        self.answer.return_value = "はい"
        install(PIN)
        self.assertEqual(self.writes, ["create", "link"])

    def test_interrupted_after_link(self):
        self.setup.return_value.run.side_effect = SystemExit("Emlis-STOP setup")
        with self.assertRaises(SystemExit):
            install(PIN)
        self.assertNotIn("READY", self.output.getvalue())
        self.setup.return_value.run.side_effect = None
        install(PIN)
        self.assertEqual(self.writes, ["create", "link"])

    def test_changed_or_existing_billing_is_never_overwritten(self):
        install(PIN)
        self.bills[TARGET] = "ABCDEF-123456-123456"
        with self.assertRaisesRegex(SystemExit, "different-billing"):
            install(PIN)
        self.assertEqual(self.writes, ["create", "link"])
        self.assertEqual(self.setup.call_count, 1)

    def test_never_reenable_previous_deployment_billing(self):
        install(PIN)
        self.services = [{"config": {"name": "run.googleapis.com"}}]
        del self.bills[TARGET]
        with self.assertRaisesRegex(SystemExit, "prior-use"):
            install(PIN)
        self.assertEqual(self.writes, ["create", "link"])
        self.assertEqual(self.setup.call_count, 1)

    def test_concurrent_creation_stops_before_link(self):
        self.competing = True
        with self.assertRaisesRegex(SystemExit, "multiple"):
            install(PIN)
        self.assertEqual(self.writes, ["create"])
        self.setup.assert_not_called()

    def test_decline_and_unattended(self):
        self.answer.return_value = "no"
        with self.assertRaisesRegex(SystemExit, "cancelled"):
            install(PIN)
        self.terminal.return_value = False
        with self.assertRaisesRegex(SystemExit, "interactive-shell-required"):
            install(PIN)
        self.assertFalse(self.writes)
        self.setup.assert_not_called()

    def test_validation_or_account_missing(self):
        self.bills.clear()
        with self.assertRaisesRegex(SystemExit, "validation-billing"):
            install(PIN)
        del self.records[SOURCE]
        with self.assertRaisesRegex(SystemExit, "validation"):
            install(PIN)
        self.assertFalse(self.writes)
        self.answer.assert_not_called()

    def test_foreign_project_or_duplicate(self):
        self.records["another"]["name"] = boot.MARK
        with self.assertRaisesRegex(SystemExit, "unmanaged"):
            install(PIN)
        self.records[TARGET] = dict(self.records["another"], projectId=TARGET)
        with self.assertRaisesRegex(SystemExit, "multiple"):
            install(PIN)
        del self.records["another"]
        self.records[TARGET]["labels"] = {"emlis-managed": "production-v1", "emlis-origin": "wrong"}
        with self.assertRaisesRegex(SystemExit, "unmanaged"):
            install(PIN)
        self.assertFalse(self.writes)
        self.answer.assert_not_called()

    def test_inventory_change_during_confirmation(self):
        def drift(_):
            self.bills[SOURCE] = "ABCDEF-123456-123456"
            return "yes"
        self.answer.side_effect = drift
        with self.assertRaisesRegex(SystemExit, "selection-changed"):
            install(PIN)
        self.assertFalse(self.writes)

    def test_resume_never_creates_another_project(self):
        with self.assertRaisesRegex(SystemExit, "resume-not-visible"):
            install(PIN, resume_only=True)
        self.assertFalse(self.writes)
        self.answer.assert_not_called()

    def test_resume_delayed_search(self):
        original = install.__globals__["discover"]
        with patch.dict(install.__globals__, {"discover": lambda: (SOURCE, None, None)}):
            with self.assertRaisesRegex(SystemExit, "project-visibility"):
                install(PIN)
        self.assertEqual(self.writes, ["create"])
        from unittest.mock import Mock
        query = Mock(side_effect=[(SOURCE, None, None), original(), original(), original()])
        with patch.dict(install.__globals__, {"discover": query}):
            install(PIN, resume_only=True)
        self.assertEqual(self.writes, ["create", "link"])
        self.setup.return_value.run.assert_called_once()

    def test_invalid_policy(self):
        with self.assertRaisesRegex(SystemExit, "policy-sha"):
            install("0" * 40)
        self.assertFalse(self.calls)


if __name__ == "__main__":
    unittest.main()
