"""Exercise the deployed two-process protocol on distinct fixture inputs."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import unittest
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[4]), *sys.path]):
    from ops.cloud_run.live.measure import trial, test_read_isolation


@unittest.skipUnless(all(os.getenv(k) for k in ("EMLIS_TEST_API", "EMLIS_TEST_WORKER", "EMLIS_TEST_PG_BIN")),
                     "opt in with both release trees and local PG17")
class SplitVersions(unittest.TestCase):
    def test_current_api_and_worker(self):
        env = {k: os.environ[k] for k in ("EMLIS_TEST_API", "EMLIS_TEST_WORKER", "EMLIS_TEST_PG_BIN")}
        env["EMLIS_RACE_LOOPBACK"] = os.environ.get("EMLIS_RACE_LOOPBACK", "0")
        subprocess.run([sys.executable, "-IB", str(Path(__file__).resolve()), "--fixture-worker"],
                       env=env, check=True, timeout=150)

    def exercise(self):
        original = trial.run
        release = Path(os.environ["EMLIS_TEST_WORKER"]).resolve(strict=True)
        sent, eligible = set(), set()

        async def split_run(generate, **kwargs):
            async def reply(packet):
                label, = set(re.findall(r"第[0-9]{3}回", json.dumps(packet, ensure_ascii=False)))
                sent.add(label)
                if packet.get("emlis_batch_eligible") is True:
                    eligible.add(label)
                return await generate(packet)
            rows = await original(reply, worker_package=release, **kwargs)
            self.assertEqual(rows[0]["eligible"], len(eligible))
            return rows

        with patch.object(trial, "run", split_run):
            # Reuse all assertions, including second reads, wrong-owner 404s and response reordering.
            test_read_isolation.ReadIsolation("test_distinct_memos_and_out_of_order_replies").debug()
        self.assertEqual(len(sent), 100)
        self.assertTrue(eligible)
        self.assertRaisesRegex(RuntimeError, "candidate", trial.check_package, release)


if __name__ == "__main__" and sys.argv[1:] == ["--fixture-worker"]:
    SplitVersions("test_current_api_and_worker").exercise()
