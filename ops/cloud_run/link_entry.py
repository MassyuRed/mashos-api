"""Synthetic trial only. A single RAM database, four independent callers, no free-form SQL."""
import hashlib
import hmac
import http.server
import json
import os
from pathlib import Path
import re
import secrets
import sys
import threading
import time
from urllib import request, error, parse
from uuid import UUID

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ROLES = ('api','worker','push','daily')
ORDER = [(tier, role, action) for tier in ('free','plus','premium')
         for role,action in [('api','submit'),('worker','work'),('api','reread'),
                             ('push','push'),('daily','daily')]
         if tier == 'plus' or role in ('api','worker')]
MAX_BODY = 128 * 1024


def sha(s):
    return hashlib.sha256(s.encode()).hexdigest()


def code(action, sql, n, role, verbose):
    return sha(json.dumps([action, sql, n, role, verbose]))


def catalog():
    items = json.loads((HERE/'link_queries.json').read_text())
    result = {code(*item):item for item in items}
    assert len(result) == len(items)
    return result


class Trial:
    def __init__(self, db, hashes):
        self.db = db
        self.keys = catalog()
        self.hashes = hashes
        self.serial = secrets.token_hex(16)
        self.registered = set()
        self.index = self.calls = 0
        self.meta = None
        self.failed = False
        self.lock = threading.Lock()
        self.until = time.monotonic()+900

    def step(self, role, item):
        assert not self.failed and time.monotonic() < self.until
        if item == ['register']:
            assert self.index == 0 and role not in self.registered
            self.registered.add(role)
            return self.serial
        serial, op, *args = item
        assert serial == self.serial and role in self.registered
        if op == 'poll':
            if self.index == len(ORDER):
                return 'complete'
            tier, expected, action = ORDER[self.index]
            if len(self.registered) != len(ROLES) or role != expected:
                return None
            return [self.index, tier, action, self.meta]
        assert len(self.registered) == len(ROLES) and self.index < len(ORDER)
        tier, expected, action = ORDER[self.index]
        assert role == expected and args[0] == self.index
        if op == 'query':
            _, key, params = args
            who, sql, n, user, detail = self.keys[key]
            assert who == action and isinstance(params, list) and len(params)==n and self.calls < 200
            self.calls += 1
            return self.db.query(sql, params, user, error_message=detail)
        assert op == 'finish' and self.calls > 0
        _, meta = args
        if action == 'submit':
            assert set(meta) == {'user','receipt','viewer','muted','key','tier','notify'}
            assert meta['tier'] == tier and meta['notify'] is (tier == 'plus')
            assert all(UUID(meta[k]).version == 4 for k in ('user','receipt','viewer','muted','key'))
            self.meta = meta
        else:
            assert meta is None
        self.index += 1
        self.calls = 0
        if self.index == len(ORDER) or ORDER[self.index][0] != tier:
            self.meta = None
        return True


class Gate(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, value=None):
        data = json.dumps(value, separators=(',',':')).encode()
        self.send_response(status)
        self.send_header('Content-Type','application/json')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control','no-store')
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.reply(200 if self.path=='/healthz' else 404)

    def do_POST(self):
        trial = self.server.trial
        role = self.headers.get('X-Role')
        if (self.path != '/check' or role not in ROLES or
            not hmac.compare_digest(sha(self.headers.get('X-Proof','')), trial.hashes[role])):
            return self.reply(403)
        with trial.lock:
            try:
                length = int(self.headers['Content-Length'])
                assert 0 < length <= MAX_BODY and not self.headers.get('Transfer-Encoding')
                value = trial.step(role, json.loads(self.rfile.read(length)))
            except Exception:
                trial.failed = True
                return self.reply(409)
        self.reply(200, value)


def serve(hashes):
    from link_database import database
    assert set(hashes) == set(ROLES) and len(set(hashes.values())) == 4
    assert all(re.fullmatch('[a-f0-9]{64}', s) for s in hashes.values())
    with database() as db, http.server.ThreadingHTTPServer(('0.0.0.0',8080), Gate) as server:
        server.trial = Trial(db, hashes)
        server.serve_forever()


class Direct(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Client:
    def __init__(self, role, url, proof, local):
        self.role = role
        self.http = request.build_opener(request.ProxyHandler({}), Direct())
        self.url = url + '/check'
        self.headers = {'Content-Type':'application/json', 'X-Role':role, 'X-Proof':proof}
        if local:
            assert url in ('http://db:8080','http://127.0.0.1:8080')
        else:
            assert re.fullmatch(r'https://emlis-probe-api-t[0-9]{4,20}-2-[0-9]{5,20}\.asia-northeast1\.run\.app', url)
            metadata = ('http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/'
                        'default/identity?' + parse.urlencode({'audience':url}))
            req = request.Request(metadata, headers={'Metadata-Flavor':'Google'})
            with self.http.open(req,timeout=15) as res:
                token = res.read().decode().strip()
            assert token.count('.') == 2
            self.headers['Authorization'] = 'Bearer '+token
        # Registration is single-use. A changed DB instance cannot take over mid-trial.
        self.serial = self.send(['register'])
        assert re.fullmatch('[a-f0-9]{32}', self.serial)

    def send(self, body):
        req = request.Request(self.url, json.dumps(body).encode(), self.headers)
        with self.http.open(req, timeout=30) as response:
            assert response.status == 200
            return json.load(response)

    def query(self, sql, params=(), role=None, *, error_message=False):
        key = code(self.action,sql,len(params),role,error_message)
        return self.send([self.serial, 'query', self.index, key, params])

    def run(self):
        limit = time.monotonic()+350
        finished = []
        while time.monotonic()<limit:
            event = self.send([self.serial,'poll'])
            if event == 'complete':
                assert finished == [i for i,(_,role,_) in enumerate(ORDER) if role==self.role]
                return
            if event is None:
                time.sleep(0.7)
                continue
            self.index, tier, self.action, meta = event
            assert ORDER[self.index] == (tier,self.role,self.action)
            if self.role in ('api','worker'):
                from link_diary import submit, work, reread
                result = {'submit':submit,'work':work,'reread':reread}[self.action](
                    self, tier if self.action=='submit' else meta)
            else:
                from link_schedule import push, daily
                result = {'push':push,'daily':daily}[self.action](self,meta)
            assert self.send([self.serial,'finish',self.index,result]) is True
            finished.append(self.index)
        raise TimeoutError()


def main():
    assert __debug__ and len(sys.argv)==1 and os.geteuid()!=0
    sys.path[:0] = list(map(str,(ROOT,HERE,HERE/'tests',ROOT/'ai/tests')))
    role = os.environ['LINK_ROLE']
    local = os.environ.get('LINK_LOCAL') == 'yes'
    assert not local or not any(k in os.environ for k in ('K_SERVICE','CLOUD_RUN_JOB'))
    proof = os.environ.get('LINK_PROOF','')
    hashes = os.environ.get('LINK_HASHES','{}')
    endpoint = os.environ.get('LINK_URL','')
    module = os.environ.get('Q2_PGLITE_MODULE','/db/pglite') if local else '/db/pglite'
    os.environ.clear()
    os.environ.update(PATH='/usr/local/bin:/usr/bin:/bin',HOME='/tmp',TMPDIR='/tmp',
                      Q2_PGLITE_MODULE=module, EMLIS_CRON_CONTEXTS=str(ROOT/'stages'),
                      PYTHONDONTWRITEBYTECODE='1', PYTHON_DOTENV_DISABLED='1',
                      PYTEST_DISABLE_PLUGIN_AUTOLOAD='1')
    if role == 'db':
        return serve(json.loads(hashes))
    assert role in ROLES and re.fullmatch('[a-f0-9]{64}',proof)
    Client(role,endpoint,proof,local).run()
    print('LINK_OK',role,flush=True)


if __name__ == '__main__':
    try:
        main()
    except BaseException as exc:
        tb = exc.__traceback__
        while tb is not None:
            where = Path(tb.tb_frame.f_code.co_filename).name
            if re.fullmatch(r'(?:link_[a-z_]+|test_[a-z_]+)\.py',where):
                print('LINK_TRACE',where,tb.tb_lineno,flush=True)
            tb = tb.tb_next
        sys.exit('LINK_STOP '+type(exc).__name__)
