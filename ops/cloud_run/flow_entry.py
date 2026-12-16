"""Run fixed test nodes only. No test data, exception bodies, paths or IDs in output."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent
GROUPS = [('tokyo_diary_flow', 3), ('paid_initial', 12), ('initial_job_runtime', 3),
          ('tokyo_schedule_flow', 2), ('schedule_once', 6)]


def run():
    if not __debug__ or len(sys.argv) != 1 or os.geteuid() == 0:
        return 64
    with tempfile.TemporaryDirectory() as scratch:
        env = dict(PATH='/usr/local/bin:/usr/bin:/bin', HOME=scratch, TMPDIR=scratch,
                   Q2_PGLITE_MODULE='/db/pglite', EMLIS_CRON_CONTEXTS=str(ROOT/'stages'),
                   PYTHONDONTWRITEBYTECODE='1', PYTHON_DOTENV_DISABLED='1',
                   PYTEST_DISABLE_PLUGIN_AUTOLOAD='1')
        for name, count in GROUPS:
            report = Path(scratch) / (name+'.xml')
            args = [sys.executable, '-B', '-m', 'pytest', '-q', '-p', 'no:cacheprovider',
                    '--junitxml='+str(report), 'ops/cloud_run/tests/test_'+name+'.py']
            result = subprocess.run(args, cwd=ROOT, env=env, timeout=210, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            cases = ET.parse(report).findall('.//testcase') if report.is_file() else []
            if result.returncode or len(cases) != count or any(
                    any(c.tag in ('skipped','failure','error') for c in case) for case in cases):
                print('FLOW_STOP', name, len(cases), flush=True)
                return 1
            print('FLOW_CHECKED', name, count, flush=True)
    return 0


if __name__ == '__main__':
    try:
        sys.exit(run())
    except Exception:
        sys.exit('FLOW_STOP runtime')
