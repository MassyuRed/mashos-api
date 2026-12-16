"""Local-only supplement to the sealed PG17 rehearsal.

Kill a process inside the actual mock send, or drop ONLY its ownership
connection and let it wake with its still-live application connection. Use
only the fixed rehearsal archive, a fresh loopback PG17, and fake recipients.
"""
import asyncio
import hashlib
import os
from pathlib import Path
import secrets
import select
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
from unittest.mock import patch

import psycopg
from psycopg import sql

PIN = '02cace09fd86b29eefc0ab9e08656eab9102fe4647e81e5284808ecad6d9f00f'
DB = 'emlis_disposable_notice'


class StaleRejected(BaseException):
    """The old process continued, but its late request was rejected."""


def interrupt(conn, case, target):
    slot, channel = target
    boundary = 'emlis_begin_native' if channel == case.APP else 'emlis_begin_web'

    class Paused(case._Bridge):
        async def perform(self, job, actor):
            self.channel = job.job_type
            return await super().perform(job, actor)

        def focus(self):
            return (self.actor == 'primary' and self.scenario == slot
                    and self.channel == channel)

        def suspend(self):
            assert self.db.conn.info.transaction_status.name == 'IDLE'
            os.kill(os.getpid(), signal.SIGSTOP)

        async def rpc(self, name, body, **kwargs):
            if self.focus() and slot == 'ready' and name == boundary:
                self.suspend()
                # Only reached in the lost-session case. Try the original
                # dispatch permission with the original version and actor.
                reply = await self._invoke(name, body, **kwargs)
                assert not reply.json() and not self.requests
                raise StaleRejected
            return await super().rpc(name, body, **kwargs)

        async def transport(self, request):
            if self.focus() and slot in ('before', 'after'):
                # Record exactly where the fake provider is awaiting a reply.
                # No other transport is used, including on the old worker.
                send = asyncio.create_task(case.trial._Bridge.transport(self, request))
                await asyncio.sleep(0)
                assert self.arrived == {channel} and not send.done()
                self.inflight = jobs(self.db, 'running')
                self.suspend()
                send.cancel()
                with case.pytest.raises(asyncio.CancelledError):
                    await send
                assert len(self.requests) == 1
                row, = [job for scenario,job in self.inflight
                        if scenario == slot and job.job_type == channel]
                import astor_job_queue as queue
                assert not await queue.mark_done_if_unchanged(
                    job_key=row.job_key, worker_id='primary',
                    expected_updated_at=row.updated_at, claim=row)
                raise StaleRejected
            return await super().transport(request)

    jobs = case._jobs
    def ordered(*args):
        result = jobs(*args)
        if args[1] == 'queued':
            # Leave all the other interrupted jobs available for the exact
            # same recovery and evidence checks as in the sealed rehearsal.
            result.sort(key=lambda it: (it[0], it[1].job_type) == target)
            assert (result[-1][0],result[-1][1].job_type) == target
        return result

    with patch.object(case,'_Bridge',Paused), patch.object(case,'_jobs',ordered):
        case.run(conn,'primary')
    raise AssertionError('interruption point not reached')


def child(connect, phase, target, pipe):
    import failover_entry as engine
    import failover_notice as case
    from durable_entry import offline_transports
    signal.alarm(90)
    sys.addaudithook(offline_transports)
    with connect(DB) as app:
        if phase == 'primary':
            owner = connect('postgres', tag='offline-owner')
            assert engine.claim(owner) and app.info.backend_pid != owner.info.backend_pid
            os.write(pipe, str(owner.info.backend_pid).encode())
            try:
                interrupt(app, case, target)
            except StaleRejected:
                assert app.execute('select current_database()').fetchone() == (DB,)
            finally:
                owner.close()
        elif phase == 'standby':
            with connect('postgres', tag='offline-waiter') as owner:
                assert not engine.claim(owner)
                os.write(pipe,b'waiting')
                engine.wait_for(lambda:engine.claim(owner),60)
                case.run(app,'standby')
        else:
            assert phase in ('prepare','verify')
            case.run(app,phase)


def check(connect):
    from failover_notice import APP, WEB
    children = set()

    def spawn(phase, target=None):
        r, w = os.pipe()
        pid = os.fork()
        if not pid:
            os.close(r)
            try:
                child(connect,phase,target,w)
            except BaseException as exc:
                from failover_entry import trace
                trace(exc)
                os._exit(91)
            os._exit(0)
        children.add(pid)
        os.close(w)
        try:
            message = b''
            if target:
                assert select.select([r],[],[],20)[0]
                message = os.read(r,32)
                assert message
            return pid, message
        finally:
            os.close(r)

    def end(pid, stopped=False, killed=False):
        until = time.monotonic()+90
        while True:
            out, code = os.waitpid(pid,os.WUNTRACED | os.WNOHANG)
            if out == pid:
                if not os.WIFSTOPPED(code):
                    children.remove(pid)
                if stopped:
                    assert os.WIFSTOPPED(code) and os.WSTOPSIG(code)==signal.SIGSTOP
                elif killed:
                    assert os.WIFSIGNALED(code) and os.WTERMSIG(code)==signal.SIGKILL
                else:
                    assert os.WIFEXITED(code) and os.WEXITSTATUS(code)==0
                return
            assert time.monotonic() < until
            time.sleep(.04)

    try:
        with connect('postgres') as c:
            assert c.info.server_version//10000 == 17
            c.execute('create database '+DB)
        end(spawn('prepare')[0])
        with connect('postgres') as c:
            c.execute('alter database '+DB+' rename to fixture_base')
        for mode in ('kill','disconnect'):
            for slot in ('ready','before','after'):
                for channel in (APP, WEB):
                    target = (slot,channel)
                    with connect('postgres') as c:
                        c.execute('create database '+DB+' template fixture_base')
                    active, backend = spawn('primary',target)
                    standby, blocked = spawn('standby',target)
                    assert blocked == b'waiting'
                    end(active,stopped=True)
                    if mode == 'kill':
                        os.kill(active,signal.SIGKILL)
                        end(active,killed=True)
                        end(standby)
                    else:
                        # Only this fixture's ownership session can be closed.
                        # The original worker and its own app session survive.
                        with connect('postgres') as c:
                            assert c.execute("""select pg_terminate_backend(pid,5000)
                                from pg_stat_activity where backend_type='client backend'
                                  and pid=%s and datname='postgres' and usename=current_user
                                  and client_addr='127.0.0.1' and application_name='offline-owner'""",
                                (int(backend),)).fetchall() == [(True,)]
                        end(standby)
                        os.kill(active,signal.SIGCONT)
                        end(active)
                    end(spawn('verify')[0])
                    print('NOTICE_HANDOFF_OK',mode,slot,channel,flush=True)
                    with connect('postgres') as c:
                        c.execute('drop database '+DB)
    finally:
        for pid in children:
            os.kill(pid,signal.SIGKILL)
            os.waitpid(pid,0)


def main():
    if (not __debug__ or os.geteuid()==0 or len(sys.argv)!=2
            or any(k in os.environ for k in ('K_SERVICE','CLOUD_RUN_JOB','GITHUB_ACTIONS'))):
        raise RuntimeError('local foreground test only')
    binary = Path(os.environ['EMLIS_STANDALONE_PG_BIN']).resolve()
    archive = Path(sys.argv[1]).resolve()
    os.environ.clear()
    os.environ.update(PATH='/usr/local/bin:/usr/bin:/bin',HOME='/tmp',TMPDIR='/tmp',
                      PYTHONDONTWRITEBYTECODE='1',PYTHON_DOTENV_DISABLED='1')
    assert subprocess.check_output([binary/'postgres','--version']).startswith(b'postgres (PostgreSQL) 17.')
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        trial = root/'trial'
        with archive.open('rb') as stream:
            assert hashlib.file_digest(stream,'sha256').hexdigest() == PIN
            stream.seek(0)
            with tarfile.open(fileobj=stream,mode='r:') as bundle:
                bundle.extractall(trial,filter='data')
        here = trial/'ops/cloud_run'
        sys.path[:0] = list(map(str,(trial,here,here/'tests',trial/'ai/tests')))
        data, key, pw = root/'pg',root/'pw',secrets.token_hex(28)
        key.write_text(pw+'\n')
        with socket.socket() as probe:
            probe.bind(('127.0.0.1',0))
            port = probe.getsockname()[1]

        def run(*args):
            subprocess.run(args,check=True,stdout=subprocess.DEVNULL)

        def connect(name, tag='offline-trial', user='fixture'):
            return psycopg.connect(host='127.0.0.1',port=port,dbname=name,user=user,password=pw,
                                   autocommit=True,prepare_threshold=None,connect_timeout=5,
                                   application_name=tag)

        run(binary/'initdb','-D',data,'-U','admin','--no-locale','--encoding=UTF8',
            '--auth-host=scram-sha-256','--auth-local=reject','--pwfile='+str(key))
        key.unlink()
        try:
            run(binary/'pg_ctl','start','-D',data,'-l',root/'log','-w','-o',
                f"-k '' -h 127.0.0.1 -p {port} -c jit=off -c log_min_error_statement=panic")
            with connect('postgres', user='admin') as c:
                c.execute(sql.SQL("create role fixture login createdb createrole nosuperuser nobypassrls password {}")
                          .format(sql.Literal(pw)))
            check(connect)
        finally:
            if (data/'postmaster.pid').exists():
                run(binary/'pg_ctl','-D',data,'stop','-m','fast','-w')


if __name__ == '__main__':
    main()
