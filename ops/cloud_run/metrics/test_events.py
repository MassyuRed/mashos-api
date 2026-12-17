import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[3]


class Redaction(unittest.TestCase):
    def test_only_role_event_status_time_and_severity(self):
        for role in ("api", "worker"):
            script = """
import os, logging, sys
import emlis_cloud_events as events
events.install(sys.argv[1])
events.install(sys.argv[1])
print("PRIVATE-BODY", flush=True)
os.write(2,b"PRIVATE-STDERR")
try:
    raise ValueError("PRIVATE-VALUE")
except Exception:
    logging.exception("PRIVATE-EXCEPTION %s", "PRIVATE-USER")
events.metric("PRIVATE-MESSAGE")
events.metric("submit", status="PRIVATE-HEADER")
events.request_metric("/emotion/submit",200,224.7)
events.request_metric("/emlis/threads/by-input/PRIVATE-URL",500,910)
events.request_metric("/other/PRIVATE-PATH",200,17)
events.pulse()
events.pulse()
"""
            res = subprocess.run([sys.executable, "-B", "-c", script, role],
                                 cwd=ROOT / "ai/services/ai_inference", env={}, capture_output=True)
            self.assertEqual(res.returncode, 0)
            self.assertNotIn(b"PRIVATE", res.stdout)
            self.assertEqual(res.stderr, b"")
            rows = [json.loads(x) for x in res.stdout.splitlines()]
            self.assertEqual([r["event"] for r in rows], ["boot","error","submit","thread","poll"])
            self.assertTrue(all(r["role"] == role and set(r) == {"role","event","ms","status","severity"} for r in rows))
            self.assertEqual((rows[2]["ms"], rows[3]["severity"]), (225,"ERROR"))
