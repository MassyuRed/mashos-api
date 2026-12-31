"""Build a Gemma profile from the pinned Emlis bridge installation, without reading secrets."""
from pathlib import Path
import hashlib
import os
import sys

BASE = Path('/opt/emlis-9b-start')
HERE = Path(__file__).resolve().parent
GEMMA = Path('/opt/emlis-gemma')
FILES = {'boot.py':'cbe2a9194e7853a891e3552aa36e5c54502018e8dbf042515a8c8c801150d266',
         'guard.py':'e39d384f92982c369939e69d8790751388360e73499207ee7b2c5af98f6f25eb',
         'status.py':'06815e9be957f541330e178a28ab34d45b5c47934b0b284ab83bc906a7e5cde1'}
RUNTIME = '37007a7677c1b90bc19b65710ed99e91fb3af4aef1ea2654d9b27d0be6038331'
HOOK = '1dfcb421fac7fbda640c6d792e4cb82d9022769f1d2c295bf304f2fc50cb1089'
EXTENSION = "GEMMA = Path('/opt/emlis-gemma')\nMODEL = GEMMA/'ai/tools/gemma_live/service.py'\nFLAGS = ['supervise']\nENGINE = GEMMA/'tools/llama-b13843/llama-server'\nFINGERPRINTS.update({MODEL:'442e6fe395a2a6b0b14ac124370e408b15738f8ffc317f0a848dadb2a7dbe867',\n    GEMMA/'release.json':'9138147e4121799dcc102c36594f4d55f207e8af3588f1dc295cb85163a69b35',\n    GEMMA/'runtime-index.json':'37007a7677c1b90bc19b65710ed99e91fb3af4aef1ea2654d9b27d0be6038331'})\n\n\ndef engine_check(owner):\n    import http.client\n    state = json.loads((GEMMA/'run/backend.json').read_bytes())\n    require(state['pid'] == int(owner[0]) and state['state']=='ready'\n            and -4 <= time.time()-state['utc'] <= 35, 'model_not_ready')\n    child = state['child']\n    require(c.argv(child)[:3] == [str(ENGINE),'--model',str(GEMMA/'gemma.gguf')]\n            and c.listener(child,18731,loopback=True), 'wrong_engine')\n    conn = http.client.HTTPConnection('127.0.0.1',8000,timeout=3)\n    try:\n        conn.connect()\n        a.require_accepted(conn.sock,owner)\n        conn.request('GET','/healthz')\n        r=conn.getresponse()\n        require(r.status==200 and r.getheader('X-Emlis-Backend')=='gemma-4-26B-A4B-it-Q4_0'\n                and json.loads(r.read(512))=={'status':'ok'},'wrong_backend')\n    finally:\n        conn.close()\n\n"


def check(ok, stage):
    if not ok:
        raise RuntimeError(stage)


def verify(p, value):
    check(p.is_file() and not p.is_symlink() and p.stat().st_uid == 0
          and hashlib.sha256(p.read_bytes()).hexdigest() == value, p.name)


def replace(source, a, b):
    check(source.count(a)==1, 'profile_changed')
    return source.replace(a,b)


def build():
    verify(Path('/post_start.sh'),HOOK)
    for name,wanted in FILES.items():
        verify(BASE/name,wanted)
    verify(GEMMA/'runtime-index.json',RUNTIME)
    verify(GEMMA/'ai/tools/gemma_live/service.py','442e6fe395a2a6b0b14ac124370e408b15738f8ffc317f0a848dadb2a7dbe867')
    verify(GEMMA/'release.json','9138147e4121799dcc102c36594f4d55f207e8af3588f1dc295cb85163a69b35')
    check(not (BASE/'maintenance').exists(), 'paused')
    boot = (BASE/'boot.py').read_text()
    boot = replace(boot, 'def launch(keys):', EXTENSION+'def launch(keys):')
    boot = replace(boot, '    a.verify_native(owner,keys)', '    engine_check(owner)\n    a.verify_native(owner,keys)')
    boot = replace(boot, 'Reattach the existing local 9B release', 'Reattach the verified local Gemma release')
    boot = replace(boot, 'require(VENV.is_file() and CACHE.is_dir()', 'require(VENV.is_file()')
    guard = (BASE/'guard.py').read_text()
    guard = replace(guard,'PERIOD = 45','PERIOD = 15')
    guard = replace(guard,'BACKOFF = (45, 90, 180, 360, 600)','BACKOFF = (15, 30, 60, 180, 600)')
    guard = replace(guard, "                if model and b.routes_ready(keys, False):",
                    """                if model and b.routes_ready(keys, False):
                    state = json.loads((b.GEMMA/'run/backend.json').read_bytes())
                    # A fast inner restart may fall between two polls.
                    current = (state['pid'], state['child'])
                    if getattr(self,'generation',current) != current:
                        self.pending = True
                    self.generation = current""")
    result = {'boot.py':boot, 'guard.py':guard, 'gemma_status.py':(HERE/'gemma_status.py').read_text()}
    for name,body in result.items():
        compile(body, str(BASE/name), 'exec')
    return result


def write(name, body):
    import tempfile
    with tempfile.NamedTemporaryFile('w', dir=BASE, delete=False) as f:
        f.write(body)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, BASE/name)


if __name__ == '__main__':
    os.umask(0o077)
    files = build()
    if sys.argv[1:] == ['offline-install']:
        # Only on a recovered, disconnected machine, before its first boot.
        import socket
        for port in (8000,18731):
            with socket.socket() as sock:
                check(sock.connect_ex(('127.0.0.1',port)) != 0,'in_use')
        check(not any(str(BASE/'guard.py').encode() in p.read_bytes().split(b'\0')
                      for p in Path('/proc').glob('[0-9]*/cmdline')), 'guard_running')
        for name,body in files.items():
            write(name,body)
    else:
        check(sys.argv[1:] == [], 'invalid_mode')
        print('PROFILE_CHECKED')
