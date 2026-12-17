"""Fail closed on stale, ambiguous, replaced, public or misrouted services."""
from copy import deepcopy
import json
from pathlib import Path
import runpy
import pytest

R = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'tokyo_rollback.py'))
Stop = R['T']['Stop']


class Fixture(R['Rollback']):
    def __init__(self):
        self.location = 'projects/test/locations/asia-northeast1'
        self.stamp, self.number, self.project = 't12345678900-2', '12345678900', 'test'
        self.images, self.conn = {'worker': 'sha256:' + 'a' * 64}, 'test:asia-northeast1:db'
        self.name = 'emlis-resident-primary-' + self.stamp
        self.path = self.location + '/services/' + self.name
        self.created, self.writes = {}, []
        self.old_id, self.new_id = self.name + '-00001-abc', self.name + '-00002-def'

    def service(self, role):
        self.created[role] = self.path
        self.obj = self.spec(role)
        self.obj.update(uid='original', terminalCondition={'state':'CONDITION_SUCCEEDED'})
        self.ready(self.old_id, self.old_id)
        return self.inspect_service(role)

    def ready(self, latest, target):
        rev = self.path + '/revisions/' + latest
        i = str(1 + len(self.writes))
        self.obj.update(latestCreatedRevision=rev, latestReadyRevision=rev, etag='e' + i,
                        generation=i, observedGeneration=i, trafficStatuses=[dict(revision=target, percent=100)])

    def request(self, kind, path, body=None, method=None):
        assert kind == 'deploy'
        if method is None:
            assert path == self.path and body is None
            return deepcopy(self.obj)
        assert method == 'PATCH' and body['etag'] == self.obj['etag'] and body['name'] == self.path
        assert path == self.path + '?updateMask=' + ('traffic' if self.writes else 'template,traffic')
        self.writes.append(deepcopy(body))
        route, = body['traffic']
        if 'template' in body:
            assert route == dict(type=R['LATEST'],percent=100)
            self.obj['template'] = body['template']
            env = self.obj['template']['containers'][0]['env']
            assert dict((e['name'], e['value']) for e in env)['REC_PROFILE'] == 'b'
        else:
            assert route['type'] == R['REVISION'] and route['percent'] == 100
        self.ready(self.new_id, route.get('revision', self.new_id))
        return {'done':True}


def test_route_returns_to_same_revision():
    trial = Fixture()
    assert [trial.switch(*pair) for pair in R['PLAN']] == [trial.old_id, trial.new_id] * 2
    assert len(trial.writes) == 3
    assert [x['traffic'][0]['revision'] for x in trial.writes[1:]] == [trial.old_id, trial.new_id]
    for body in trial.writes[1:]:
        assert set(body) == {'name','etag','traffic'}


@pytest.mark.parametrize('delta', [
    dict(uid='other'), dict(labels={}), dict(reconciling=True), dict(observedGeneration='0'),
    dict(invokerIamDisabled=True), dict(trafficStatuses=[dict(revision='other',percent=100)]),
    dict(trafficStatuses=[dict(revision='other',percent=50)]), dict(etag=''),
])
def test_drift_stops_before_change(delta):
    trial = Fixture()
    trial.switch('before','a')
    trial.obj.update(delta)
    with pytest.raises((Stop, KeyError)):
        trial.switch('update','b')
    assert not trial.writes


@pytest.mark.parametrize('fault', ['none','stale','public','ambiguous','wrong revision','replacement'])
def test_data_plane(monkeypatch, fault):
    posts, sleeps = [], []
    monkeypatch.setattr(R['time'], 'sleep', sleeps.append)
    monkeypatch.setattr(R['time'], 'monotonic', lambda: 100.0)
    def switch(step, profile):
        nonlocal actual
        actual = profile
        if fault == 'replacement' and step == 'rollback':
            return 'third'
        return profile
    actual = None
    def call(method, path, signed):
        if not signed:
            return (200 if fault == 'public' else 403), b''
        rev = actual
        if method == 'POST':
            posts.append(path)
            if fault == 'ambiguous':
                raise TimeoutError()
            if fault == 'wrong revision':
                rev = 'other'
        elif fault == 'stale' and not sleeps:
            rev = 'other'
        return 200, json.dumps(dict(step=path.split('/')[-1], profile=actual, revision=rev, ok=True))
    if fault in ('none','stale'):
        R['exercise'](switch, call, cloud=True)
        assert sleeps == ([3,62] if fault == 'stale' else [62])
        assert posts == ['/rollback/' + step for step, _ in R['PLAN']]
    else:
        with pytest.raises((Stop, TimeoutError)):
            R['exercise'](switch, call, cloud=True)
        assert len(posts) == len(set(posts)) and len(posts) < 3
