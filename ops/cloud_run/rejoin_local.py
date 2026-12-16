"""Offline-only supplemental replay checks with an ephemeral loopback PG17.

Use the tar created by rejoin_bundle.py. The extra checks replace only
the replay stage in an extracted copy and are never part of the Tokyo image.
"""
import hashlib
import os
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile

import psycopg
from psycopg import sql


PIN = '6a6a5e9333beb03a30a6a61c697e260d7cc141f687a7f5ca7fbddc769f0389be'


def extract(archive, root):
    with archive.open('rb') as f:
        if hashlib.file_digest(f, 'sha256').hexdigest() != PIN:
            raise ValueError('expected a sealed rejoin tar')
        f.seek(0)
        with tarfile.open(fileobj=f, mode='r:') as source:
            source.extractall(root, filter='data')
    here = root / 'ops/cloud_run'
    script = here / 'rejoin_entry.py'
    code = script.read_text()
    for before, after in (
        ("'host':'pg','user':'fixture','password':'only-local-rehearsal'",
         "'host':'127.0.0.1','port':int(env['FIXTURE_PORT']),'user':'fixture','password':env['LOCAL_KEY']"),
        ("port.bind(('0.0.0.0',8080))", "port.bind(('127.0.0.1',0))"),
        ("        rejoin_replay.run(source, receiver, case)",
         "        import rejoin_overlap\n        rejoin_overlap.run(source, receiver, case)"),
    ):
        if code.count(before) != 1:
            raise RuntimeError('entrypoint changed')
        code = code.replace(before, after)
    script.write_text(code)
    (here / 'rejoin_overlap.py').write_bytes(Path(__file__).with_name('rejoin_overlap.py').read_bytes())
    return script


def verify(script, port, password):
    children = []
    env = dict(PATH=os.environ['PATH'], HOME=os.environ['HOME'], PORT='8080',
               FIXTURE_PORT=str(port), LOCAL_KEY=password, REC_LOCAL='yes', REC_STAMP='t12345678900-2')

    def start(phase):
        proc = subprocess.Popen([sys.executable, '-B', script], cwd=script.parent,
                                env=dict(env, REC_PHASE=phase), start_new_session=True)
        children.append(proc)
        return proc

    try:
        assert start('prepare').wait(timeout=180) == 0
        primary, standby = start('primary'), start('standby')
        assert start('verify').wait(timeout=227) == 0
        assert primary.poll() is None and standby.poll() is None
        with psycopg.connect(hostaddr='127.0.0.1', port=port, dbname='emlis_disposable_control',
                             user='fixture', password=password, autocommit=True) as db:
            assert db.execute('select verified is not null from rejoin.trial').fetchall() == [(True,)]
            assert db.execute('select count(*) from rejoin.results').fetchone() == (8,)
    finally:
        for child in reversed(children):
            if child.poll() is None:
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                child.wait()


def main():
    if (not __debug__ or os.geteuid() == 0 or len(sys.argv) != 2 or
            any(key in os.environ for key in ('K_SERVICE', 'CLOUD_RUN_JOB', 'REC_PROJECT', 'GITHUB_ACTIONS'))):
        raise RuntimeError('local rehearsal only')
    pg = Path(os.environ['EMLIS_STANDALONE_PG_BIN']).resolve(strict=True)
    with tempfile.TemporaryDirectory() as name:
        root = Path(name)
        script = extract(Path(sys.argv[1]), root / 'trial')
        data, key = root / 'cluster', root / 'key'
        pw = secrets.token_hex(28)
        key.write_text(pw + '\n')

        def run(*args, **kwargs):
            subprocess.run(args, cwd=root, env=dict(PATH=os.environ['PATH'], HOME=os.environ['HOME']),
                           check=True, **kwargs)

        run(pg / 'initdb', '-D', data, '-U', 'fixture_admin', '--no-locale', '--encoding=UTF8',
            '--auth-host=scram-sha-256', '--auth-local=reject', '--pwfile=' + str(key), stdout=subprocess.DEVNULL)
        key.unlink()
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            port = probe.getsockname()[1]
        try:
            run(pg / 'pg_ctl', 'start', '-D', data, '-l', root / 'pg.log', '-w', '-o',
                f"-k '' -h 127.0.0.1 -p {port} -c jit=off -c log_min_error_statement=panic")
            with psycopg.connect(hostaddr='127.0.0.1', port=port, dbname='postgres', user='fixture_admin',
                                 password=pw, autocommit=True) as db:
                assert db.info.server_version // 10000 == 17
                assert db.execute("select current_setting('data_directory')").fetchone() == (str(data),)
                db.execute(sql.SQL("create role fixture login createdb createrole nosuperuser nobypassrls password {}")
                           .format(sql.Literal(pw)))
            verify(script, port, pw)
        finally:
            if (data / 'postmaster.pid').exists():
                run(pg / 'pg_ctl', '-D', data, 'stop', '-m', 'fast', '-w')
    print('REJOIN_LOCAL_OK PG_REMOVED', flush=True)


if __name__ == '__main__':
    main()
