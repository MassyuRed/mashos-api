"""Compare all 35 synthetic reads with the same values used by the local Web/PDF build."""
import hashlib
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
PROBE = runpy.run_path(str(HERE/'delivery_probe.py'))
PATH, QUERIES, ORIGIN = (PROBE[k] for k in ('PATH','QUERIES','ORIGIN'))
STATES = ('before','edit','delete','secret','empty')


def check(call):
    expected = json.loads((HERE/'delivery_oracle.json').read_text())
    auth = {'Origin':ORIGIN, 'X-Platform':'web', 'Authorization':'Bearer fixture-access',
            'X-Emlis-Scenario':'before'}
    pre = {'Origin':ORIGIN, 'Access-Control-Request-Method':'GET',
           'Access-Control-Request-Headers':'authorization,x-platform,x-emlis-scenario'}
    code, headers, _ = call('OPTIONS', PATH, pre)
    assert code==200 and headers['access-control-allow-origin']==ORIGIN
    for name in pre['Access-Control-Request-Headers'].split(','):
        assert name in headers['access-control-allow-headers'].lower()
    for method, supplied in (('OPTIONS',pre),('GET',auth)):
        code, headers, _ = call(method, PATH, {**supplied,'Origin':'https://foreign.invalid'})
        assert code==403 and 'access-control-allow-origin' not in headers
    assert call('GET',PATH,{'Origin':ORIGIN,'X-Emlis-Scenario':'before'})[0]==401
    assert call('GET',PATH,{**auth,'Authorization':'Bearer other'})[0]==401
    assert call('GET',PATH,{**auth,'X-Emlis-Scenario':'unknown'})[0]==400
    assert call('POST',PATH,auth)[0]==405
    revisions = {}
    for state in STATES:
        values = []
        for q in QUERIES:
            code, headers, body = call('GET',PATH+'?'+q,{**auth,'X-Emlis-Scenario':state})
            assert code == 200 and headers['access-control-allow-origin']==ORIGIN
            assert 'origin' in headers['vary'].lower()
            assert {'private','no-store'} <= set(headers['cache-control'].lower().replace(' ','').split(','))
            values.append(json.loads(body))
        wire = json.dumps(values,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(',',':'))
        assert hashlib.sha256(wire.encode()).hexdigest()==expected[state]
        revisions[state] = []
        totals = (2,3,6) if state in ('before','edit') else (0,0,0) if state=='empty' else (1,2,5)
        for pos,period in enumerate(PROBE['PERIODS']):
            view, pdf = values[pos], values[pos+4]
            assert view['summary']['input_count']==pdf['summary']['input_count']==totals[pos]
            assert sum(len(row['records']) for row in pdf['items'])==totals[pos]
            assert view['revision']==pdf['revision']==values[3]['periods'][period]['revision']
            revisions[state].append(view['revision'])
        if state!='before':
            assert all(a!=b for a,b in zip(revisions['before'],revisions[state]))
        print('DELIVERY_READ_OK',state,flush=True)
    assert revisions['delete']==revisions['secret']
    print('DELIVERY_HTTP_OK reads=35 cases=5',flush=True)
