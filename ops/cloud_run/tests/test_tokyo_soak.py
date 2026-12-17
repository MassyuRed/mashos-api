"""Virtual clock for the runner only. No credentials, Google calls or real waits."""
import asyncio
from pathlib import Path
from unittest.mock import Mock
import json
import runpy
import pytest

S = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'tokyo_soak.py'))
Stop = S['T']['Stop']


@pytest.mark.parametrize('reason,expected', [
    (b'worker_gap', 'worker_gap'), (b'worker_replaced', 'worker_replaced'),
    (b'api_200', 'api_200'), (b'submit_29', 'submit_29'), (b'claim_51', 'claim_51'),
    (b'worker_gap\n', 'unknown'), (b'api_0', 'unknown'),
    (b'api_221 sensitive', 'unknown'), (b'\xff', 'unknown'), (b'private', 'unknown')
])
def test_bounded_diagnostics(reason, expected):
    for operation in ('GET', 'POST'):
        requests = []

        def call(method, path, authenticated):
            requests.append(method)
            if method == operation:
                return 412, reason
            return 200, b'{"ready":true}'

        with pytest.raises(Stop) as error:
            S['exercise'](call, cloud=False)
        assert str(error.value) == 'trial check 412 ' + expected
        assert requests.count(operation) == 1


def metrics(n, elapsed, busy):
    k = sum(S['SIZES'][:n + 1])
    return dict(wave=n, total=k, jobs=k, replies=k, effects=k*6, queued=k*4, processed=k,
                skipped=k, backlog=0, oldest_ms=0, max_ms=550, p95_ms=500,
                elapsed_ms=int(elapsed*1000), heartbeat_ms=3010, aggregate_pending=int(busy),
                aggregate_covered=k*4-int(busy), aggregate_done=k, aggregate_lag_ms=1000,
                aggregate_wait_ms=300900, rotations=int(elapsed//900), reconnects=0)


@pytest.mark.parametrize('key, value', [
    ('wave', 29), ('total', 100), ('jobs', 102), ('replies', 100), ('effects', 607), ('queued', 403),
    ('processed', 102), ('skipped', 100), ('backlog', 1), ('oldest_ms', 1900), ('max_ms', 90001),
    ('p95_ms', 700), ('heartbeat_ms', 30001), ('aggregate_pending', 1), ('aggregate_done', 500),
    ('aggregate_covered', 403), ('aggregate_wait_ms', 330001), ('aggregate_lag_ms', 30001),
    ('elapsed_ms', False), ('raw', 'private'), ('replies', 101.0), ('jobs', -1),
    ('reconnects', 4), ('rotations', 6)
])
def test_drift(key, value):
    report = metrics(30, 3600, False)
    S['validate'](report, 30)
    report[key] = value
    with pytest.raises(Stop):
        S['validate'](report, 30)


@pytest.mark.parametrize('mode', ['normal','stuck','late','restart','short','public','lost','compressed',
                                  'stale_session','renewed','lost_counter'])
def test_schedule(monkeypatch, mode):
    class Clock:
        now = 0

        def sleep(self, seconds):
            assert seconds >= 0
            self.now += seconds

        def monotonic(self):
            return self.now

    clock = Clock()
    monkeypatch.setitem(S['exercise'].__globals__, 'time', clock)
    cloud = mode != 'compressed'
    sent, checked = [], set()

    def call(method, path, authenticated):
        if path == '/soak/ready':
            return (200, b'{"ready":true}') if authenticated or mode == 'public' else (403, b'')
        n = int(path.split('/')[-1])
        assert authenticated
        if method == 'POST':
            assert n == len(sent)
            sent.append(clock.now)
            if mode == 'lost':
                raise TimeoutError
            clock.sleep(0.5)
            return 200, json.dumps(dict(wave=n, total=sum(S['SIZES'][:n + 1])))
        assert method == 'GET'
        if n not in checked:
            checked.add(n)
            return 409, b''
        busy = clock.now - sent[-1] < (300 if cloud else 4) or mode == 'stuck'
        report = metrics(n, clock.now, busy)
        if mode == 'stale_session':
            report['rotations'] = 0
        if mode == 'lost_counter' and n == 20:
            report['rotations'] = 0
        if mode == 'renewed' and report['rotations']:
            report['rotations'] -= 1
            report['reconnects'] = 1
        if mode == 'late' and not busy:
            report['aggregate_done'] = 0
        if mode == 'restart' and n == 12:
            report['heartbeat_ms'] = 31000
        if mode == 'short':
            report['elapsed_ms'] = 130
        return 200, json.dumps(report)

    if mode in ('normal', 'compressed', 'renewed'):
        final = S['exercise'](call, cloud=cloud)
        assert final['aggregate_covered'] == (404 if cloud else 44)
        assert len(sent) == (31 if cloud else 4)
        assert final['aggregate_pending'] == 0
        if cloud:
            assert sent == [0] + [i * 120 + 0.5 for i in range(1, 31)]
            assert 3900 <= clock.now <= 3950
    else:
        with pytest.raises((Stop, TimeoutError)):
            S['exercise'](call, cloud=cloud)
        if mode in ('lost','public'):
            assert len(sent) == int(mode == 'lost')


def claims_report(n, t, busy):
    m = metrics(n, t, busy)
    recovered = 7 * min(m['total'], 4)
    return dict(m, claims=7*m['total'], cuts=recovered+7, recovered=recovered, resume_ms=440)


@pytest.mark.parametrize('key, value', [
    ('claims', 76), ('cuts', 34), ('recovered', 27), ('resume_ms', 0),
    ('resume_ms', 30001), ('resume_ms', 439), ('cuts', None), ('backlog', 1)
])
def test_claim_accounting(key, value):
    report = claims_report(3, 310, False)
    prev = claims_report(2, 8, True)
    S['validate'](report, 3, prev, claims=True)
    with pytest.raises(Stop):
        S['validate'](report, 3)
    if value is None:
        del report[key]
    else:
        report[key] = value
    with pytest.raises(Stop):
        S['validate'](report, 3, prev, claims=True)


@pytest.mark.parametrize('late_change', [False, True])
def test_claim_trial_waits_for_actual_drain_and_checks_again(monkeypatch, late_change):
    clock = Mock(now=0)
    clock.monotonic.side_effect = lambda: clock.now
    clock.sleep.side_effect = lambda seconds: setattr(clock, 'now', clock.now + seconds)
    monkeypatch.setitem(S['exercise'].__globals__, 'time', clock)
    posted, anonymous, drained = [], [], []

    def call(method, path, authenticated):
        if path == '/soak/ready':
            if not authenticated:
                anonymous.append(clock.now)
                return 403, b''
            return 200, b'{"ready":true}'
        n = int(path.split('/')[-1])
        assert authenticated
        if method == 'POST':
            posted.append(n)
            return 200, json.dumps(dict(wave=n, total=sum(S['SIZES'][:n+1])))
        report = claims_report(n, clock.now, clock.now < 300)
        if not report['aggregate_pending']:
            drained.append(clock.now)
            if late_change and len(drained) > 1:
                report['resume_ms'] += 1
        return 200, json.dumps(report)

    if late_change:
        with pytest.raises(Stop, match='late claim change'):
            S['exercise'](call, cloud=True, claims=True)
    else:
        final = S['exercise'](call, cloud=True, claims=True)
        assert anonymous == [0, 312] and final['claims'] == 77
        assert final['aggregate_covered'] == 44
    assert posted == [0, 1, 2, 3] and drained == [300, 312]


def test_service_boundaries():
    trial = object.__new__(S['Soak'])
    trial.stamp = 't1234567890-2'
    trial.images = {'worker': 'sha256:' + '0'*64}
    trial.number, trial.project, trial.conn = '11111111111', 'test', 'test:asia-northeast1:fixture'
    for name in ('primary','standby'):
        data = trial.spec(name)
        assert data.get('invokerIamDisabled', False) is False
        assert data['defaultUriDisabled'] == (name == 'standby')
        assert data['ingress'] == ('INGRESS_TRAFFIC_INTERNAL_ONLY' if name == 'standby' else 'INGRESS_TRAFFIC_ALL')
        assert data['scaling'] == dict(scalingMode='MANUAL',manualInstanceCount=1)
        c, = data['template']['containers']
        assert next(e['value'] for e in c['env'] if e['name']=='REC_PHASE') == name
        assert c['resources']['cpuIdle'] is False


@pytest.fixture
def worker(monkeypatch):
    path = Path(__file__).resolve().parents[1]
    monkeypatch.syspath_prepend(str(path))
    return runpy.run_path(str(path / "soak_worker.py"))


@pytest.mark.parametrize("state", ["alive","disconnect","shutdown","error","busy","wrong"])
def test_probe_only_replaces_broken_idle_connection(worker, state):
    pg = worker["psycopg"]
    db = Mock(autocommit=True, broken=state=="disconnect")
    db.execute.return_value.fetchone.return_value = (9 if state=="wrong" else 1,)
    db.execute.side_effect = {"disconnect": pg.OperationalError, "shutdown": pg.errors.AdminShutdown,
                              "error": pg.OperationalError, "busy": pg.errors.QueryCanceled}.get(state)
    if state in ("error", "busy", "wrong"):
        with pytest.raises(AssertionError if state=="wrong" else pg.OperationalError):
            worker["session_alive"](db)
    else:
        assert worker["session_alive"](db) is (state == "alive")
    db.execute.assert_called_once_with("select 1")


@pytest.mark.parametrize("disconnects", [0,1,3,4])
def test_retains_identity_and_deadline_without_replaying_unknown_work(worker, monkeypatch, disconnects):
    seen = []

    async def pretend(connect, stamp, local, deadline, process, reason):
        seen.append((deadline, process, reason))
        if len(seen) <= disconnects:
            return "disconnected"
        if len(seen) == disconnects + 1:
            return "rotate"
        raise ConnectionResetError("uncertain claim")

    async def wait(delay):
        assert delay == 0.2

    run = worker["run"]
    monkeypatch.setitem(run.__globals__, "poll_session", pretend)
    monkeypatch.setattr(asyncio, "sleep", wait)
    with pytest.raises(AssertionError if disconnects > 3 else ConnectionResetError):
        asyncio.run(run(None, "synthetic", True))
    assert len({x[:2] for x in seen}) == 1
    assert [x[2] for x in seen] == [None] + ["disconnected"]*min(disconnects,3) + (
        [] if disconnects > 3 else ["rotate"])


@pytest.mark.parametrize("kind", ["emlis_initial_take", "emlis_effect_take", "emlis_effect_begin"])
@pytest.mark.parametrize("error", ["disconnect","shutdown","reported","timeout","invalid"])
def test_handle_transport_errors_only_while_polling(worker, kind, error):
    pg = worker['psycopg']
    connection = Mock(autocommit=True)
    connection.info.server_version = 170012
    transport = worker['Transport'](connection)
    transport.adapter = Mock()
    query = transport.adapter.query
    query.side_effect = {"disconnect":pg.OperationalError, "shutdown":pg.errors.AdminShutdown,
                         "timeout":pg.errors.QueryCanceled}.get(error)
    query.return_value = {"code": "08006" if error == "reported" else "22023"}
    if kind.endswith("_take") and error in ("disconnect", "shutdown", "reported"):
        expected = worker['TakeInterrupted']
    elif query.side_effect:
        expected = query.side_effect
    else:
        expected = AssertionError
    with pytest.raises(expected):
        transport.invoke(kind,dict.fromkeys(worker['FUNCTIONS'][kind]))
    query.assert_called_once()
