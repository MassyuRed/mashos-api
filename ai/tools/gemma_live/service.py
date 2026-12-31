"""Gemma on one local A5000. No internet or volume credentials at runtime."""
import ctypes
import fcntl
import hashlib
import json
import logging
import os
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[3]
ENGINE = ROOT / 'tools/llama-b13843/llama-server'
WEIGHTS = ROOT / 'gemma.gguf'
MODEL_SHA = '3eca3b8f6d7baf218a7dd6bba5fb59a56ee25fe2d567b6f5f589b4f697eca51d'
SERVER_SHA = 'b72f534e56a3512736b193f480249d56834dcfa3c229ca7ae0fa3c8459bd1b92'
LIVE = 8000
STATE = ROOT / 'run'
STOP = threading.Event()


def digest(path):
    with path.open('rb') as fh:
        return hashlib.file_digest(fh, 'sha256').hexdigest()


def verify():
    if ROOT.stat().st_uid or ROOT.stat().st_mode & 0o077:
        raise RuntimeError('private_root_required')
    for path, expected in [(WEIGHTS, MODEL_SHA), (ENGINE, SERVER_SHA)]:
        if path.is_symlink() or not path.resolve().is_relative_to(ROOT) or digest(path) != expected:
            raise RuntimeError('asset_mismatch')
    entries = json.loads((ROOT / 'runtime-index.json').read_bytes())
    if not entries:
        raise RuntimeError('no_runtime')
    for name, expected in entries.items():
        path = ROOT / name
        if not path.resolve().is_relative_to(ROOT) or path.is_symlink() or digest(path) != expected:
            raise RuntimeError('runtime_mismatch')


def publish(state, count, pid=0):
    doc = dict(state=state, pid=os.getpid(), child=pid, recoveries=count, utc=int(time.time()))
    with tempfile.NamedTemporaryFile('w', dir=STATE, delete=False) as out:
        json.dump(doc, out)
    os.replace(out.name, STATE / 'backend.json')


def exec_engine(parent):
    # Kernel terminates the private engine if the supervising process is lost.
    if ctypes.CDLL(None).prctl(1, signal.SIGKILL, 0, 0, 0) != 0 or os.getppid() != parent:
        raise SystemExit(1)
    os.execv(str(ENGINE), [str(ENGINE), '--model', str(WEIGHTS), '--alias', 'gemma-4-26B-A4B-it-Q4_0',
        '--host', '127.0.0.1', '--port', '18731', '--api-key-file', str(STATE / 'backend.key'),
        '--no-webui', '--no-slots', '--log-disable', '--jinja', '--reasoning', 'off',
        '--no-context-shift', '--fit', 'off', '-c', '65536', '-np', '4', '-ngl', '99',
        '--flash-attn', 'on', '--cache-ram', '0', '-t', '6'])


def spawn():
    with socket.socket() as probe:
        if probe.connect_ex(('127.0.0.1', 18731)) == 0:
            raise RuntimeError('backend_port_busy')
    env = {k: v for k, v in os.environ.items() if k in (
        'CUDA_VISIBLE_DEVICES', 'NVIDIA_VISIBLE_DEVICES', 'PATH', 'LANG', 'TZ')}
    env['LD_LIBRARY_PATH'] = str(ENGINE.parent) + ':/usr/local/cuda/lib64:/usr/local/nvidia/lib64'
    return subprocess.Popen([sys.executable, '-IB', str(Path(__file__).resolve()), 'engine', str(os.getpid())],
        cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, start_new_session=True)


def stop(proc):
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=12)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def serve(natural, analysis):
    sys.path[:0] = [str(ROOT / 'vendor'), str(ROOT / 'ai/tools')]
    logging.disable(logging.CRITICAL)
    import serve_emlis_gemma_candidate as g
    import lmformatenforcer
    import interegular
    import pydantic
    held = threading.Event()
    recovered = 0
    key = secrets.token_hex(32)
    with tempfile.NamedTemporaryFile('w', dir=STATE, delete=False) as f:
        f.write(key + '\n')
    os.replace(f.name, STATE / 'backend.key')
    backend = g.Gemma(key)
    base = g.handler(backend, natural, analysis)

    class Application(base):
        def reply(self, status, body, headers=None):
            if (status == 200 and type(body) is dict and body.get('model') == g.wire.QWEN_9B_NATURAL_ALIAS
                    and 'candidate_format' not in body and 'choices' in body):
                body = dict(body, inference_backend=g.MODEL)
            return super().reply(status, body, headers)

        def do_GET(self):
            if self.path == '/healthz' and not held.is_set():
                return self.reply(503, {'status': 'loading'})
            return super().do_GET()

        def do_POST(self):
            if not held.is_set():
                import hmac
                auth = self.headers.get('Authorization', '').encode()
                if not any(hmac.compare_digest(auth, ('Bearer ' + k).encode()) for k in (natural, analysis)):
                    return self.reply(401, {'error': 'unauthorized'})
                if not held.wait(18):
                    return self.reply(503, {'error': 'generation_unavailable'})
            return super().do_POST()

    proc = None
    with g.PrivateServer(('127.0.0.1', LIVE), Application) as http:
        thread = threading.Thread(target=http.serve_forever, daemon=True)
        thread.start()
        try:
            failures = 0
            while not STOP.is_set() and thread.is_alive():
                publish('recovering' if recovered else 'loading', recovered)
                proc = spawn()
                since = time.monotonic()
                bad = 0
                while not STOP.is_set() and thread.is_alive() and proc.poll() is None:
                    if backend.ready():
                        held.set()
                        bad = 0
                        publish('ready', recovered, proc.pid)
                        if time.monotonic() - since > 60:
                            failures = 0
                    elif held.is_set():
                        bad += 1
                        if bad >= 4:
                            break
                    elif time.monotonic() - since > 105:
                        break
                    STOP.wait(2 if held.is_set() else 0.4)
                held.clear()
                stop(proc)
                if STOP.is_set():
                    break
                failures += 1
                recovered += 1
                publish('recovering', recovered)
                STOP.wait(min(45, 2 ** min(failures - 1, 6)))
        finally:
            held.clear()
            stop(proc)
            http.shutdown()
            publish('stopped', recovered)
            (STATE / 'backend.key').unlink(missing_ok=True)


def main():
    os.umask(0o077)
    signal.signal(signal.SIGTERM, lambda *_: STOP.set())
    signal.signal(signal.SIGINT, lambda *_: STOP.set())
    STATE.mkdir(mode=0o700, exist_ok=True)
    with (STATE / 'service.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        natural = os.environ.pop('EMLIS_NATURAL_REPLY_API_KEY')
        analysis = os.environ.pop('COCOLON_ANALYSIS_MODEL_API_KEY')
        publish('verifying', 0)
        verify()
        serve(natural, analysis)


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == 'engine':
        exec_engine(int(sys.argv[2]))
    elif sys.argv[1:] == ['supervise']:
        main()
    else:
        raise SystemExit(2)
