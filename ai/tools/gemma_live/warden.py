"""Work-GPU boot hook. Keys are local-only test values, never production credentials."""
import fcntl
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[3]


def main():
    os.umask(0o077)
    if os.environ.get('RUNPOD_POD_ID') != 'ztq38dbrqfleho':
        raise SystemExit(2)
    with (ROOT / 'warden.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        env = {k: v for k, v in os.environ.items() if k in ('PATH', 'LANG', 'CUDA_VISIBLE_DEVICES')}
        for key, name in [('EMLIS_NATURAL_REPLY_API_KEY', 'natural'), ('COCOLON_ANALYSIS_MODEL_API_KEY', 'analysis')]:
            env[key] = Path('/workspace/emlis-gemma-live', name+'.key').read_text().strip()
        delay = 1
        while True:
            then = time.monotonic()
            subprocess.run([sys.executable, '-IB', str(Path(__file__).with_name('service.py')), 'supervise'],
                           cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, start_new_session=True)
            time.sleep(delay)
            delay = 1 if time.monotonic() - then > 30 else min(60, delay * 2)


if __name__ == '__main__':
    main()
