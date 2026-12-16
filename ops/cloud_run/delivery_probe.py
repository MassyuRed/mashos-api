"""Synthetic chart reads across a real HTTP boundary. No client can change the fixture."""
from datetime import timezone
from pathlib import Path
import json
import os

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ORIGIN = 'https://127.0.0.1:3180'
PATH = '/analysis/kokoro-weather'
DATES = ('31', '26', '01')
PERIODS = ('today', 'week', 'month')
QUERIES = ['period='+k for k in PERIODS] + ['revisions_only=true'] + [
    'period=month&include_records=true&start_date=2026-10-'+d+'&end_date=2026-10-31' for d in DATES]


def install(db, stamp):
    import refresh_work as work
    work.store.install(db, stamp)
    db.execute("""create table refresh.display (only_row boolean primary key check(only_row),
               scenario text references refresh.queue not null);
               insert into refresh.display values(true,'edit');""")


def chart_app(reader, stamp, *, snapshot=None):
    """Expose only the read route. Stub token, plan, test clock and PostgREST transport."""
    import refresh_work as work
    from fastapi import FastAPI, HTTPException
    from starlette.middleware.gzip import GZipMiddleware
    from app import _CandidateCORS, _candidate_origins
    import api_analysis_reads as routes
    import kokoro_weather_service as weather
    source = ROOT/'stages/api/ai/services/ai_inference'
    assert Path(weather.__file__).resolve().parent == Path(routes.__file__).resolve().parent == source
    assert reader.execute("show default_transaction_read_only").fetchone() == ('on',)
    assert reader.execute('select stamp=%s and db_start=pg_postmaster_start_time() from refresh.trial',
                          (stamp,)).fetchone() == (True,)
    owner = work.store.daily.OWNER

    async def user(token):
        if token != 'Bearer fixture-access':
            raise HTTPException(401)
        return owner

    async def tier(uid):
        assert uid == owner
        return 'free'

    async def fetch(uid, start, end, now):
        assert uid == owner
        if snapshot is None:
            source = "select item from refresh.inputs join refresh.display using(scenario) where "
            params = ()
        else:
            source = "select item from refresh.frozen where phase=%s and "
            params = (snapshot.get(),)
        rows = reader.execute(source + """
              item->>'user_id'=%s and item->>'is_secret'='false'
               and (item->>'created_at')::timestamptz >= %s
               and (item->>'created_at')::timestamptz < %s
               and (item->>'created_at')::timestamptz <= %s
             order by (item->>'created_at')::timestamptz,id""", params + (uid, start, end, now))
        return [{k: r[k] for k in ('id','user_id','created_at','emotions','emotion_details','is_secret')}
                for r, in rows]

    routes._require_user_id, routes._resolve_viewer_tier = user, tier
    routes._now_utc = lambda: work.store.graph.AS_OF.astimezone(timezone.utc)
    weather._fetch_live_weather_rows = fetch
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
    routes.register_analysis_read_routes(app)
    app.router.routes[:] = [r for r in app.router.routes if r.path == PATH]
    assert len(app.routes) == 1 and app.routes[0].methods == {'GET'}
    os.environ['MYMODEL_CORS_ORIGINS'] = ORIGIN
    assert _candidate_origins() == [ORIGIN]
    app.add_middleware(_CandidateCORS, allow_origins=_candidate_origins(),
                       allow_credentials=True, allow_methods=['*'], allow_headers=['*'])
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    return app


def exercise(db, client, gate):
    import refresh_work as work
    expected = json.loads((HERE/'delivery_oracle.json').read_text())
    headers = {'Origin': ORIGIN, **gate}
    auth = {'Authorization': 'Bearer fixture-access', 'X-Platform': 'web', **headers}
    pre = {'Access-Control-Request-Method': 'GET',
           'Access-Control-Request-Headers': 'authorization,x-platform', **headers}
    good = client.options(PATH, headers=pre)
    assert good.status_code == 200 and good.headers['access-control-allow-origin'] == ORIGIN
    assert all(h in good.headers['access-control-allow-headers'].lower() for h in ('authorization','x-platform'))
    for method, supplied in (('OPTIONS', pre), ('GET', auth)):
        denied = client.request(method, PATH, headers={**supplied, 'Origin': 'https://foreign.invalid'})
        assert denied.status_code == 403 and 'access-control-allow-origin' not in denied.headers
    assert client.get(PATH, headers=headers).status_code == 401
    assert client.get(PATH, headers={**auth, 'Authorization':'Bearer other'}).status_code == 401
    assert client.post(PATH, headers=auth).status_code == 405
    if gate:
        assert client.get(PATH, headers={'Origin':ORIGIN}).status_code in (401,403)

    def check(state):
        values = []
        for query in QUERIES:
            response = client.get(PATH+'?'+query, headers=auth)
            assert response.status_code == 200
            assert response.headers['access-control-allow-origin'] == ORIGIN
            assert 'origin' in response.headers['vary'].lower()
            assert set(response.headers['cache-control'].replace(' ', '').split(',')) == {'private', 'no-store'}
            values.append(response.json())
        assert work.store.fingerprint(values) == expected[state]
        totals = [2,3,6] if state in ('before','edit') else [0,0,0] if state=='empty' else [1,2,5]
        for i,key in enumerate(PERIODS):
            screen, pdf = values[i], values[4+i]
            assert screen['revision'] == pdf['revision'] == values[3]['periods'][key]['revision']
            assert screen['summary']['input_count'] == pdf['summary']['input_count'] == totals[i]
            assert sum(len(row['records']) for row in pdf['items']) == totals[i]
        return values

    for case in work.CASES:
        assert db.execute("update refresh.display set scenario=%s", (case,)).rowcount == 1
        assert work.store.inputs(db,case) == work.expected(case,1)
        before = check('before')
        for version in range(2, work.LAST[case]+1):
            work.change(db,case,version)
        after = check(case)
        assert all(after[i]['revision'] != before[i]['revision'] for i in range(3))
        print('DELIVERY_OK', case, flush=True)
    db.execute("""update refresh.inputs set item=jsonb_set(item,'{is_secret}','true')
                  where scenario='secret' and item->>'user_id'=%s""",(work.store.daily.OWNER,))
    check('empty')
    print('DELIVERY_VERIFIED', flush=True)
