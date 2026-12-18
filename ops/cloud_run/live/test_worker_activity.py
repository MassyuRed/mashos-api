"""Private PostgreSQL 17 only. Use two real RPCs with an empty synthetic queue."""
from copy import deepcopy
from pathlib import Path
import subprocess
import time
from uuid import uuid4

import pytest

from ops.cloud_run.live.release_db import sql
from ops.cloud_run.live.test_release_db import old, sessions  # noqa: F401
from ops.cloud_run.live.worker_activity import report

QUERY = Path(__file__).with_name('worker_activity.sql').read_text()


@pytest.fixture
def preload(monkeypatch):
    start = subprocess.Popen

    def launch(argv, *args, **kwargs):
        if isinstance(argv, list) and Path(argv[0]).name == 'postgres':
            assert str(argv[2]).startswith('/tmp/emlis-pg-')
            argv = [*argv, '-c', 'shared_preload_libraries=pg_stat_statements']
        return start(argv, *args, **kwargs)

    monkeypatch.setattr(subprocess, 'Popen', launch)


def read(admin):
    with admin.transaction():
        admin.execute("set transaction read only")
        row = admin.execute(QUERY)
        return dict(zip([c.name for c in row.description], row.fetchone(), strict=True))


def poll(worker, name):
    # An empty poll is a completed call. Use a PostgREST-shaped CTE.
    assert name in ('emlis_cloud_take', 'emlis_cloud_take_effect')
    row = worker.execute(f'''WITH pgrst_source AS (
        SELECT "public"."{name}"("p_request_id" := %s, "p_worker_id" := %s,
                                   "p_recover" := false) AS value)
        SELECT value FROM pgrst_source''', (uuid4(), uuid4()))
    assert row.fetchone() == (None,)


def test_real_counters_independent_and_reset(preload, old):
    admin, worker, _, _ = old
    admin.execute("create schema if not exists extensions")
    admin.execute("create extension pg_stat_statements with schema extensions")
    admin.execute(sql("stage"))
    closed = read(admin)
    assert closed["visible"] and not closed["enabled"]
    assert all(s["shapes"] == 0 for s in closed["polls"].values())
    admin.execute(sql("resume"))
    for name in ('emlis_cloud_take', 'emlis_cloud_take_effect'):
        poll(worker, name)
        poll(admin, name)  # Must not count administrative checks.
    before = read(admin)
    assert before['enabled'] and all(s['calls'] == 1 for s in before['polls'].values())
    for _ in range(3):
        poll(worker, 'emlis_cloud_take')
    time.sleep(5.05)
    assert report([before, read(admin)]) == "Emlis-WORKER unconfirmed initial=3 effects=0"
    for _ in range(2):
        poll(worker, 'emlis_cloud_take_effect')
    current = read(admin)
    assert report([before, current]) == "Emlis-WORKER observed initial=3 effects=2"
    admin.execute("select extensions.pg_stat_statements_reset()")
    assert report([before, read(admin)]) == "Emlis-WORKER unconfirmed"
    admin.execute(sql("pause"))
    assert not read(admin)['enabled']


def test_incomplete_or_ambiguous_samples():
    counters = {'shapes': 1, 'generation': 'a' * 64, 'calls': 10}
    base = {'enabled': True, 'visible': True, 'server_us': 9, 'reset_us': 8, 'sampled_ms': 1000,
            'polls': {'initial': dict(counters), 'effects': dict(counters)}}
    b = deepcopy(base)
    b['sampled_ms'] = 11000
    for item in b['polls'].values():
        item['calls'] += 3
    assert report([base,b]) == 'Emlis-WORKER observed initial=3 effects=3'
    for key, value in [('server_us', 10), ('reset_us', 11), ('visible',False), ('enabled',False),
                       ('polls',{}), ('sampled_ms',5900), ('sampled_ms',92000)]:
        assert report([base,{**b,key:value}]) == 'Emlis-WORKER unconfirmed'
    for fields in ({'shapes': 2}, {'shapes': True}, {'calls': 9}, {'calls': False},
                   {'generation': 'b'*64}, {'generation': 'sensitive input'}):
        diff = deepcopy(b)
        diff['polls']['initial'].update(fields)
        assert report([base,diff]) == 'Emlis-WORKER unconfirmed'
    assert report([b,base]) == report([]) == report([{},{}]) == 'Emlis-WORKER unconfirmed'


def test_local_report_rejects_ambiguous_or_oversized_input():
    import sys
    script = str(Path(__file__).with_name('worker_activity.py'))
    for raw in (b'not valid', b'{"polls":1,"polls":2}', b'[' * 8192 + b']' * 8192, b'[]'):
        proc = subprocess.run([sys.executable, '-IB', script], input=raw, capture_output=True, timeout=5)
        assert proc.returncode == 1
        assert proc.stdout == b'Emlis-WORKER unconfirmed\n'
        assert not proc.stderr
