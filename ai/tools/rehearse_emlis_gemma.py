"""Offline replacement drill for a dedicated, already drained work Pod only.

Does not provision, expose a listener outside loopback, or edit the old tree.
The operator must separately stop inbound work and supply the known work PID.
"""
import argparse
import fcntl
import hashlib
import http.client
import json
import os
from pathlib import Path
import secrets
import shlex
import signal
import subprocess as sp
import time

LLAMA = Path('tools/llama-b13843/llama-server')
WEIGHTS = '3eca3b8f6d7baf218a7dd6bba5fb59a56ee25fe2d567b6f5f589b4f697eca51d'
BINARY = 'b72f534e56a3512736b193f480249d56834dcfa3c229ca7ae0fa3c8459bd1b92'
KEYS = [Path(f'{part}.key') for part in ('llama', 'natural', 'analysis')]


def require(ok):
    if not ok:
        raise RuntimeError('rehearsal_precondition_failed')


def healthy(port):
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=3)
    try:
        conn.request('GET', '/health' if port == 18731 else '/healthz')
        res = conn.getresponse()
        return res.status == 200 and json.loads(res.read(1024))['status'] == 'ok'
    except Exception:
        return False
    finally:
        conn.close()


def boot(cmd, log, cwd=None, env=None):
    with open(log, 'ab') as out:
        return sp.Popen(cmd, cwd=cwd, env=env, stdin=sp.DEVNULL, stdout=out,
                        stderr=out, start_new_session=True)


def wait_ready(proc, port):
    for _ in range(120):
        if proc.poll() is not None:
            break
        if healthy(port):
            return
        time.sleep(1)
    raise RuntimeError('service_not_ready')


def matches(pid, old):
    proc = Path('/proc') / str(pid)
    try:
        line, = [v for v in (old / 'gpu_start.sh').read_text().splitlines() if v.startswith('exec python')]
        argv = shlex.split(line)[1:]
        return (proc.joinpath('cwd').resolve() == old and 'ai/tools/serve_emlis_natural_reply.py' in argv
                and '--qwen-9b' in argv and argv[argv.index('--bind') + 1] == '127.0.0.1'
                and argv[argv.index('--port') + 1] == '18289'
                and proc.joinpath('cmdline').read_bytes().decode().strip('\0').split('\0') == argv)
    except (FileNotFoundError, ProcessLookupError):
        return False


def checked(path, digest):
    with open(path, 'rb') as file:
        check = hashlib.sha256()
        for chunk in iter(lambda: file.read(4 << 20), b''):
            check.update(chunk)
    return check.hexdigest() == digest


def terminate(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=20)
        except sp.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=20)


def drill(old, pid, seconds):
    require(old.is_absolute() and old.is_dir() and old != Path.cwd())
    require(not (Path.cwd().stat().st_mode & 0o077))
    require(all(not k.exists() and not k.is_symlink() for k in [*KEYS, Path('finish')]))
    require(all((old / name).is_file() for name in (
        'gpu_start.sh', 'env/bin/python', '.COCOLON_ANALYSIS_MODEL_API_KEY', '.EMLIS_NATURAL_REPLY_API_KEY')))
    require(checked('gemma.gguf', WEIGHTS) and checked(LLAMA, BINARY))
    require(healthy(18289) and matches(pid, old) and not healthy(18731) and not healthy(18732))
    env = os.environ.copy()
    env['LD_LIBRARY_PATH'] = str(LLAMA.resolve().parent) + ':/usr/local/cuda/lib64'
    cmd = [str(LLAMA), '--model', 'gemma.gguf', '--alias', 'gemma-4-26B-A4B-it-Q4_0',
           '--host', '127.0.0.1', '--port', '18731', '--api-key-file', 'llama.key',
           '--no-webui', '--no-slots', '--log-disable', '--jinja', '--reasoning', 'off',
           '--no-context-shift', '--fit', 'off', '-c', '65536', '-np', '4', '-ngl', '99',
           '--flash-attn', 'on', '--cache-ram', '0', '-t', '6']
    procs = []
    def report(stage):
        print(stage, round(time.monotonic(), 2), flush=True)
    report('drain_complete')
    require(matches(pid, old))
    os.kill(pid, signal.SIGTERM)
    try:
        for _ in range(80):
            if not matches(pid, old):
                break
            time.sleep(.5)
        require(not matches(pid, old))
        for key in KEYS:
            with key.open('x') as file:
                file.write(secrets.token_hex(32) + '\n')
        procs.append(boot(cmd, 'backend.log', env=env))
        Path('gemma.pid').write_text(str(procs[-1].pid))
        wait_ready(procs[-1], 18731)
        procs.append(boot([str(old / 'env/bin/python'), '-IB', 'ai/tools/serve_emlis_gemma_candidate.py'],
                          'bridge.log'))
        wait_ready(procs[-1], 18732)
        report('candidate_ready')
        end = time.monotonic() + seconds
        failed = 0
        while time.monotonic() < end and not Path('finish').exists():
            if any(proc.poll() is not None for proc in procs):
                report('child_exit')
                break
            failed = 0 if healthy(18732) else failed + 1
            if failed >= 3:
                report('health_failure')
                break
            time.sleep(1)
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        report('rollback_start')
        for proc in reversed(procs):
            terminate(proc)
        for key in KEYS:
            key.unlink(missing_ok=True)
        if not matches(pid, old) and not healthy(18289):
            restored = boot(['bash', str(old / 'gpu_start.sh')], 'restored.log', cwd=old)
            Path('resetpid').write_text(str(restored.pid))
            wait_ready(restored, 18289)
            require(matches(restored.pid, old))
        require(healthy(18289))
        report('old_service_ready')


def interrupted(*_):
    raise SystemExit(1)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--drained-work-pod', required=True)
    parser.add_argument('--old-root', type=Path, required=True)
    parser.add_argument('--old-pid', type=int, required=True)
    parser.add_argument('--seconds', type=int, default=1200)
    args = parser.parse_args()
    require(bool(args.drained_work_pod) and args.drained_work_pod == os.environ.get('RUNPOD_POD_ID'))
    require(1 <= args.seconds <= 2400 and args.old_pid > 1)
    os.umask(0o077)
    signal.signal(signal.SIGTERM, interrupted)
    with open('.work.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        drill(args.old_root.resolve(), args.old_pid, args.seconds)
