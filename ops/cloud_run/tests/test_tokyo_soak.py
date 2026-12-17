"""Virtual clock for the runner only. No credentials, Google calls or real waits."""
from pathlib import Path
import json
import runpy
import pytest

S = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'tokyo_soak.py'))
Stop = S['T']['Stop']


def metrics(n, elapsed, busy):
    k = sum(S['SIZES'][:n + 1])
    return dict(wave=n, total=k, jobs=k, replies=k, effects=k*6, queued=k*4, processed=k,
                skipped=k, backlog=0, oldest_ms=0, max_ms=550, p95_ms=500,
                elapsed_ms=int(elapsed*1000), heartbeat_ms=3010, aggregate_pending=int(busy),
                aggregate_covered=k*4-int(busy), aggregate_done=k, aggregate_lag_ms=1000,
                aggregate_wait_ms=300900)


@pytest.mark.parametrize('key, value', [
    ('wave', 29), ('total', 100), ('jobs', 102), ('replies', 100), ('effects', 607), ('queued', 403),
    ('processed', 102), ('skipped', 100), ('backlog', 1), ('oldest_ms', 1900), ('max_ms', 90001),
    ('p95_ms', 700), ('heartbeat_ms', 30001), ('aggregate_pending', 1), ('aggregate_done', 500),
    ('aggregate_covered', 403), ('aggregate_wait_ms', 330001), ('aggregate_lag_ms', 30001),
    ('elapsed_ms', False), ('raw', 'private'), ('replies', 101.0), ('jobs', -1)
])
def test_drift(key, value):
    report = metrics(30, 3600, False)
    S['validate'](report, 30)
    report[key] = value
    with pytest.raises(Stop):
        S['validate'](report, 30)


@pytest.mark.parametrize('mode', ['normal','stuck','late','restart','short','public','lost','compressed'])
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
        if mode == 'late' and not busy:
            report['aggregate_done'] = 0
        if mode == 'restart' and n == 12:
            report['heartbeat_ms'] = 31000
        if mode == 'short':
            report['elapsed_ms'] = 130
        return 200, json.dumps(report)

    if mode in ('normal', 'compressed'):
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
