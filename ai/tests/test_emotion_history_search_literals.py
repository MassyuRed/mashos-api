"""History search keeps each typed term inside one PostgREST logic value."""
import json
import re

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import api_emotion_history_search as history


@pytest.fixture
def search(monkeypatch):
    requests = []

    async def identify(token):
        assert token == 'test-token'
        return 'test-owner'

    async def tier(owner):
        assert owner == 'test-owner'
        return 'free'

    async def read(*, params):
        assert ('user_id', 'eq.test-owner') in params
        assert not any(key == 'is_secret' for key, _ in params)
        requests.append(params)
        return httpx.Response(200, json=[])

    monkeypatch.setattr(history, '_resolve_user_id_from_token', identify)
    monkeypatch.setattr(history, '_resolve_history_tier_str_async', tier)
    monkeypatch.setattr(history, '_sb_get_emotions', read)
    app = FastAPI()
    history.register_emotion_history_search_routes(app)
    with TestClient(app, headers={'Authorization': 'Bearer test-token'}) as client:
        yield client, requests


@pytest.mark.parametrize('term', [
    '100%', 'a_b', '*', 'a,b', '(夏)', 'a"b', "it's", 'a\\b', 'a\\', '{}', 'null', '.*', '🗓️',
    '「誘われた」', 'x,foo)"\\(y', '(?i).*', '(*,_)',
])
def test_each_punctuation_term_is_one_literal_per_field(search, term):
    client, requests = search
    res = client.post('/emotion/history/search', json={'query': term, 'secret_filter': 'all'})
    assert res.status_code == 200
    assert res.json()['meta']['applied']['keywords'] == [term]
    expr = dict(requests[0])['and']
    # Quoted PostgREST values allow backslash-escaped quotes and backslashes.
    value = r'("(?:[^"\\]|\\["\\])*")'
    match = re.fullmatch(
        rf'\(or\(memo\.imatch\.{value},memo_action\.imatch\.{value},emotions\.cs\.{value},'
        rf'emotion_details\.cs\.{value},category\.cs\.{value}\)\)', expr,
    )
    assert match, expr
    memo, action, emotions, details, categories = map(json.loads, match.groups())
    assert memo == action == '(?q)' + term
    assert emotions == categories == '{' + json.dumps(term, ensure_ascii=False) + '}'
    assert json.loads(details) == [{'type': term}]


@pytest.mark.parametrize('term', [
    '2026/02/30', '2026/2/29', '0000/1', '2026-13', '2026/00', '2026/1/0', '2026/1/32', '\0',
])
@pytest.mark.parametrize('method', ['get', 'post'])
def test_impossible_dates_and_nul_do_not_broaden_or_crash_search(search, term, method):
    client, requests = search
    url = '/emotion/history/search'
    result = (client.get(url, params={'query': term}) if method == 'get'
              else client.post(url, json={'query': term}))
    assert result.status_code == 422
    assert not requests


@pytest.mark.parametrize('term,lower,upper', [
    ('0001/1', '0001-01-01T00:00:00Z', '0001-01-31T15:00:00Z'),
    ('9999/12', '9999-11-30T15:00:00Z', '9999-12-31T15:00:00Z'),
    ('2024/2/29 2024-2', '2024-02-28T15:00:00Z', '2024-02-29T15:00:00Z'),
])
def test_jst_month_and_day_intersection_and_existing_filters(search, term, lower, upper):
    client, requests = search
    res = client.post('/emotion/history/search', json={
        'query': f'{term} 青い札　趣味 強', 'order': 'asc', 'offset': 50, 'limit': 50,
    })
    assert res.status_code == 200
    assert [v for k, v in requests[0] if k == 'created_at'] == ['gte.' + lower, 'lt.' + upper]
    params = dict(requests[0])
    assert params['order'] == 'created_at.asc,id.asc'
    assert params['offset'] == '50' and params['limit'] == '51'
    assert 'memo.ilike.*青い札*' in params['and']
    assert 'category.cs.{趣味}' in params['and']
    assert 'emotion_details.cs.[{"strength":"strong"}]' in params['and']


def test_disjoint_date_search_returns_no_records(search):
    client, requests = search
    res = client.post('/emotion/history/search', json={'query': '2026/1 2026/2/1'})
    assert res.status_code == 200
    assert not res.json()['items'] and res.json()['meta']['next_offset'] is None
    assert not requests
