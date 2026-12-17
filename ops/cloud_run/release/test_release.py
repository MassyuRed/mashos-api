"""Standard-library tests. The four release contexts are also verified in Docker."""
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
BUILD = runpy.run_path(str(HERE / "build.py"))
LIVE = runpy.run_path(str(HERE / "launch.py"))
DB = {"SUPABASE_URL": "https://isolated.example.org", "SUPABASE_SERVICE_ROLE_KEY": "dummy"}
API = {**DB, "COCOLON_IAP_PUBLIC_API_BASE_URL": "https://api.example.org",
       "MYMODEL_CORS_ORIGINS": "https://app.example.org,https://example.org",
       "PORT": "8080", "COCOLON_EMLIS_THREAD_MODE": "active",
       "COCOLON_EMLIS_THREAD_RELEASE_APPROVED": "true"}


class Release(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.output = self.root / "context"
        self.sha = "c" * 40
        self.entries = {BUILD["APP"] + "/app.py": b"", "requirements.txt": b"fastapi\n",
                        BUILD["APP"] + "/astor_worker.py": b""}
        self.seen = []

        def files(repo, commit, requirements, expected):
            self.seen.append((commit, requirements, expected))
            return self.entries.items()

        guard = patch.dict(BUILD["SOURCE"], {"git": lambda *args: b"commit\n", "blobs": files})
        guard.start()
        self.addCleanup(guard.stop)

    def materialize(self, role):
        return BUILD["build"](role, self.sha, self.output, repo=self.root)

    def test_all_roles_and_pins(self):
        for role, (_, pin, argv) in BUILD["TARGETS"].items():
            with self.subTest(role=role):
                self.output = self.root / role
                result = self.materialize(role)
                data = (self.output / "manifest.json").read_bytes()
                self.assertEqual(result["manifest_sha256"], sha256(data).hexdigest())
                record = json.loads(data)
                req = "ai/services/ai_inference/requirements.txt" if role == "api" else "requirements.txt"
                self.assertEqual(self.seen[-1], (self.sha, req, pin))
                self.assertEqual(record["commit"], self.sha)
                self.assertEqual(record["source_argv"], argv)
                self.assertEqual(record["candidate_patches"], {})
                self.assertNotIn("sandbox_entry.py", record["sha256"])
                self.assertNotIn("initial_submission.py", record["sha256"])
                for name, digest in record["sha256"].items():
                    self.assertEqual(sha256((self.output / name).read_bytes()).hexdigest(), digest)
                docker = (self.output / "Dockerfile").read_text()
                self.assertIn("USER 65532:65532", docker)
                self.assertIn("RUN --network=none python -B verify.py", docker)
                self.assertIn("ENTRYPOINT " + json.dumps(["python", "-B", "launch.py", role]), docker)
                self.assertEqual((self.output / "schedule.py").exists(), role in {"push", "daily"})
                check = subprocess.run([sys.executable, "-B", "launch.py", role], cwd=self.output,
                                       env={}, capture_output=True)
                self.assertEqual(check.returncode, 78)

    def test_source_must_be_commit(self):
        for sha in ["HEAD", "f" * 39, "0" * 40 + "\n", "--help", "0" * 64]:
            self.sha = sha
            with self.assertRaises(ValueError):
                self.materialize("api")
        self.sha = "a" * 40
        with patch.dict(BUILD["SOURCE"], {"git": lambda *a: b"tree\n"}):
            with self.assertRaises(ValueError):
                self.materialize("api")
        self.assertEqual(self.seen, [])

    def test_existing_dir_not_overwritten(self):
        self.output.mkdir()
        (self.output / ".env").write_text("leave alone")
        with self.assertRaises(FileExistsError):
            self.materialize("api")
        self.assertEqual((self.output / ".env").read_text(), "leave alone")

    def test_credential_not_packaged(self):
        self.entries["sensitive.py"] = b"-----BEGIN " + b"PRIVATE KEY-----"
        with self.assertRaises(ValueError):
            self.materialize("api")
        self.assertFalse(self.output.exists())

    def test_unconfigured_supabase_all_roles(self):
        for role in BUILD["TARGETS"]:
            self.assertTrue(LIVE["configured"](role, API))
            self.assertFalse(LIVE["configured"](role, {**API, "SUPABASE_SERVICE_ROLE_KEY": ""}))
            self.assertFalse(LIVE["configured"](role, {**API, "SUPABASE_URL": "http://localhost"}))

    def test_no_legacy_fallback_or_open_origin(self):
        check = LIVE["configured"]
        for key, invalid in {"PORT": ["0", "99999", ""],
                             "COCOLON_EMLIS_THREAD_MODE": ["", "legacy", "development"],
                             "COCOLON_EMLIS_THREAD_RELEASE_APPROVED": ["", "false"],
                             "MYMODEL_CORS_ORIGINS": ["*", "", "https://example.org,*", "https://test.example.org/"],
                             "COCOLON_IAP_PUBLIC_API_BASE_URL": ["", "https://old.onrender.com",
                                 "http://api.example.org", "https://local@host.example.org",
                                 "https://api.example.org:65536", "https://api.example.org/?x"]}.items():
            for value in invalid:
                self.assertFalse(check("api", {**API, key: value}))
        self.assertTrue(check("api", {**API, "COCOLON_EMLIS_THREAD_MODE": "read_only",
                                     "COCOLON_EMLIS_THREAD_RELEASE_APPROVED": "false"}))

    def test_wrong_role_or_extra_arguments_rejected(self):
        self.materialize("push")
        for args, expected in [(["daily"], 78), (["push", "--dry-run"], 64), ([], 64)]:
            proc = subprocess.run([sys.executable, "-B", "launch.py", *args], cwd=self.output,
                                  env=DB, capture_output=True)
            self.assertEqual(proc.returncode, expected)

    def run_cron(self, role, code):
        self.entries[BUILD["APP"] + "/app.py"] = (
            "import os\nos.write(1,b'private-output')\nos.write(2,b'private-error')\n" + code).encode()
        self.materialize(role)
        adapter = (self.output / "schedule.py").read_text()
        self.assertNotIn("load_fixture", adapter)
        proc = subprocess.run([sys.executable, "-B", "launch.py", role], cwd=self.output,
                              env=DB, capture_output=True)
        self.assertEqual(proc.stderr, b"")
        self.assertNotIn(b"private", proc.stdout)
        return proc.returncode, json.loads(proc.stdout)

    def test_push_counts_and_limit(self):
        status, result = self.run_cron("push", """
def ReportDistributionPushBatchRequest(**kwargs): return kwargs
async def run_report_distribution_push_once(*, body):
    assert body == {'limit':300, 'dry_run':False}
    return dict(status='ok', processed=1, sent=1, skipped=0, errors=0, bundles=1, recipient='private')
def _model_to_jsonable(x): return x
""")
        self.assertEqual(status, 0)
        self.assertEqual(result, {"role": "push", "outcome": "complete", "processed": 1,
                                  "sent": 1, "skipped": 0, "errors": 0})

    def test_daily_partial_failure_suppresses_details(self):
        status, result = self.run_cron("daily", """
async def _run_rollover_once():
    return dict(status='ok', active_users=2, errors=['private'], enqueued=dict(daily=1, weekly=0, monthly=0),
        rollover=dict(daily_scope='2026-12-13', weekly_scope=None, monthly_scope=None,
                      self_structure_monthly_due=False),
        self_structure_monthly=dict(due=False, status='not_due'))
""")
        self.assertEqual(status, 1)
        self.assertEqual(result["enqueue_errors"], 1)
        self.assertEqual(result["outcome"], "partial_review")

    def test_unknown_outcome_never_retries(self):
        status, result = self.run_cron("daily", """
async def _run_rollover_once():
    with open('attempts', 'a') as fh: fh.write('1')
    raise ValueError('private')
""")
        self.assertEqual((self.output / "attempts").read_text(), "1")
        self.assertEqual(status, 2)
        self.assertEqual(result, {"role": "daily", "outcome": "unknown_review"})


if __name__ == "__main__":
    unittest.main()
