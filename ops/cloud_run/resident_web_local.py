"""Run the local Chromium/ASGI/PG17 receipt check with pinned app code.

Supply the sealed resident trial.tar, a local Web checkout with its JS
dependencies installed, and web_notice_recovery.patch as positional arguments.
The browser receives only a synthetic user and an offline transport.
"""
import hashlib
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tarfile
import tempfile

import psycopg
from psycopg import sql

HERE = Path(__file__).resolve().parent
TRIAL = '262399ef83ddeef7bcf95bfe90194a22536a4c1d2b25796aab6d917440207779'
PATCH = '78e76e30c6da9f070f27892cb4cc3ca8020348a0f60e79435d6666f2e8af1fef'
BEFORE = {
    'client.ts': 'da99d66cb3335cba91557bc4431f381275e6eb6c',
    'records-api.ts': '9d6f4397285b1792524309c6a143db6585de38c8',
    'progress.tsx': '6a33cf8f1419ff5cc70da554654719eed2da9cdd',
    'emotion-log-labels.tsx': '009b7b3827e7b87e25d63c7b5afc9fa289585a44',
    'piece-stream.tsx': 'e085df95d470e63f29ce94c56f67e13104418e07',
    'piece-unread.ts': 'f6668702049d6cfb798a54103908f7290ed686e8',
    'emotion-log.tsx': 'c1ea1fde8410068a7b98192ab0914bf7f077ead1',
}
AFTER = 'c1c3a197d168b9b92356c62e5db12ef7a73acbd9'


def revision(data):
    return hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()


def main():
    if not __debug__ or os.geteuid()==0 or len(sys.argv)!=4 or 'K_SERVICE' in os.environ:
        raise RuntimeError('local rehearsal only')
    archive,web,patch = (Path(k).resolve() for k in sys.argv[1:])
    pg = Path(os.environ['EMLIS_STANDALONE_PG_BIN']).resolve()
    browser = Path(os.environ['EMLIS_CHROMIUM']).resolve()
    with tempfile.TemporaryDirectory() as name:
        root=Path(name)
        env=dict(PATH=os.environ['PATH'],HOME=os.environ['HOME'],PYTHON_DOTENV_DISABLED='1')
        def run(*args,**kwargs):
            subprocess.run(args,env=env,cwd=root,check=True,**kwargs)
        with archive.open('rb') as f:
            assert hashlib.file_digest(f,'sha256').hexdigest()==TRIAL
            f.seek(0)
            with tarfile.open(fileobj=f,mode='r:') as sealed:
                sealed.extractall(root/'trial',filter='data')
        app=root/'app/app'
        app.mkdir(parents=True)
        for source,expected in BEFORE.items():
            data=(web/'app/app'/source).read_bytes()
            assert revision(data)==expected
            (app/source).write_bytes(data)
        changes=patch.read_bytes()
        assert hashlib.sha256(changes).hexdigest()==PATCH
        run('git','apply','--no-index','--whitespace=error','-',input=changes)
        assert revision((app/'emotion-log.tsx').read_bytes())==AFTER
        (root/'node_modules').symlink_to(web/'node_modules')
        (root/'ui.cjs').write_bytes((HERE/'resident_web_client.cjs').read_bytes())
        pw=secrets.token_hex(28)
        key=root/'key'
        key.write_text(pw+'\n')
        db=root/'pg'
        run(pg/'initdb','-D',db,'-U','fixture_admin','--no-locale','--encoding=UTF8',
            '--auth-host=scram-sha-256','--auth-local=reject','--pwfile='+str(key),stdout=subprocess.DEVNULL)
        key.unlink()
        with socket.socket() as probe:
            probe.bind(('127.0.0.1',0))
            port=probe.getsockname()[1]
        try:
            run(pg/'pg_ctl','start','-D',db,'-l',root/'log','-w','-o',
                f"-k '' -h 127.0.0.1 -p {port} -c jit=off -c log_min_error_statement=panic")
            with psycopg.connect(hostaddr='127.0.0.1',port=port,dbname='postgres',user='fixture_admin',
                                 password=pw,autocommit=True) as c:
                assert c.execute("""select inet_server_addr()=inet '127.0.0.1' and
                    current_setting('listen_addresses')='127.0.0.1'""").fetchone()==(True,)
                c.execute(sql.SQL("create role fixture login createdb createrole nosuperuser nobypassrls password {}")
                          .format(sql.Literal(pw)))
                c.execute('create database emlis_disposable_notice owner fixture')
            bridge=HERE/'resident_web_db.py'
            env.update(LOCAL_PORT=str(port),LOCAL_KEY=pw,REC_LOCAL='yes',REC_STAMP='t12345678900-2')
            for phase in ('prepare','primary','standby'):
                env['REC_PHASE']=phase
                run(sys.executable,'-B',bridge,phase,timeout=100)
            env.update(REC_PHASE='verify',FIXTURE_PY=sys.executable,FIXTURE_DB=str(bridge),
                       EMLIS_CHROMIUM=str(browser))
            run('node',root/'ui.cjs',timeout=95)
        finally:
            env.pop('LOCAL_KEY',None)
            if (db/'postmaster.pid').exists():
                run(pg/'pg_ctl','-D',db,'stop','-m','fast','-w')
    print('LOCAL_PG_REMOVED',flush=True)


if __name__=='__main__':
    main()
