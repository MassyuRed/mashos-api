"""Run fixed test nodes only. No test data, exception bodies, paths or IDs in output."""
import os
import re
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
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors='replace')
            cases = ET.parse(report).findall('.//testcase') if report.is_file() else []
            if result.returncode or len(cases) != count or any(
                    any(c.tag in ('skipped','failure','error') for c in case) for case in cases):
                print('FLOW_STOP', name, len(cases), flush=True)
                # Never print exception text, test data or an environment value.
                raw = result.stdout + (report.read_text() if report.is_file() else '')
                here = set()
                for file, line in re.findall(r'(?:^|[/ "])([a-zA-Z_0-9]+[.]py)(?::|", line )([0-9]+)', raw, re.M):
                    if file in {'test_tokyo_diary_flow.py','test_initial_reply_stop.py','test_post_save.py',
                                 'test_recovery_model.py','test_emlis_q2_application.py','test_cron_candidate.py',
                                 'test_emlis_q3_application.py','test_tokyo_schedule_flow.py',
                                 'test_schedule_once.py','test_initial_job_runtime.py','test_paid_initial.py',
                                 'test_atomic_save.py','stage.py','source_tools.py','subprocess.py',
                                 'pathlib.py','emlis_thread_service.py','astor_patterns.py'}:
                        here.add(file+'_'+line)
                here.update(re.findall(r'\b(?:ModuleNotFoundError|ImportError|OperationalError|ValueError|OSError|'
                                      r'JSONDecodeError|FileNotFoundError|PermissionError|AssertionError|TimeoutError|'
                                      r'CalledProcessError|TypeError|IndexError|KeyError|AttributeError|RuntimeError)\b',raw))
                for module in re.findall(r"No module named ['\"]([a-zA-Z_0-9.]+)",raw):
                    if len(module)<70:
                        here.add('dependency_'+module)
                for marker in sorted(here)[:30]:
                    print("FLOW_TRACE", marker, flush=True)
                return 1
            print('FLOW_CHECKED', name, count, flush=True)
    return 0


if __name__ == '__main__':
    try:
        sys.exit(run())
    except Exception:
        sys.exit('FLOW_STOP runtime')
