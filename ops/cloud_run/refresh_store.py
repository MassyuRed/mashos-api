"""Isolated hand-off. One version binds the input set, graph, result and next request."""
import hashlib
import json
from pathlib import Path
import uuid
from psycopg.types.json import Jsonb

import durable_daily as daily
import refresh_analysis as analysis
import refresh_graph as graph

PERIODS = ('daily','weekly','monthly')
CASES = ('edit','delete','secret')


def fingerprint(payload):
    wire = json.dumps(payload, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',',':'))
    return hashlib.sha256(wire.encode()).hexdigest()


def install(db, stamp):
    with db.transaction():
        db.execute("create temp table refresh_init(i int) on commit drop")
        db.execute(Path(__file__).with_suffix('.sql').read_text())
        db.execute("insert into refresh.trial values (%s,pg_postmaster_start_time())", (stamp,))
        with db.cursor() as cur:
            for case in CASES:
                cur.execute("insert into refresh.queue(scenario,owner_id) values(%s,%s)", (case,daily.OWNER))
                cur.executemany("insert into refresh.inputs values(%s,%s,%s)",
                                [(case,x['id'],Jsonb(x)) for x in daily._inputs()])
        db.execute("""create trigger on_write after insert or delete or update on refresh.inputs
            for each row execute function refresh.invalidate()""")


def inputs(db, case):
    return [r for r, in db.execute("select item from refresh.inputs where scenario=%s order by id", (case,))]


def claim(db, worker, case=None):
    # A new input invalidates the token, even while an older worker is alive.
    with db.transaction():
        row = db.execute("""select scenario,version from refresh.queue q where dirty
            and (%s::text is null or scenario=%s) and (token is null or not exists(
                select from pg_stat_activity where datname=current_database() and pid=q.backend))
            order by scenario for update of q skip locked limit 1""",(case,case)).fetchone()
        if not row:
            return None
        case,version = row
        token = str(uuid.uuid4())
        ids = {p:str(uuid.uuid4()) for p in PERIODS}
        assert db.execute("""update refresh.queue set worker=%s,backend=pg_backend_pid(),token=%s,ids=%s
            where scenario=%s and version=%s""",(worker,token,Jsonb(ids),case,version)).rowcount==1
        return case,version,token,worker,ids,inputs(db,case)


def compute(lease):
    rows = lease[-1]
    return graph.build(rows), analysis.build(rows,lease[-2])


def publish(db, lease, data):
    case,version,token,worker,ids,rows = lease
    charts,reports = data
    with db.transaction():
        current = db.execute("""select version,token::text,worker,ids,backend=pg_backend_pid(),dirty
            from refresh.queue where scenario=%s for update""",(case,)).fetchone()
        if current[:5] != (version,token,worker,ids,True):
            return 'stale'
        assert rows==inputs(db,case)
        digest = fingerprint(data)
        if not current[5]:
            known = db.execute("""select digest from refresh.saves where scenario=%s and version=%s
                and token=%s""", (case,version,token)).fetchone()
            return 'duplicate' if known==(digest,) else 'conflict'
        validate(rows,ids,charts,reports)
        for period in PERIODS:
            part = reports[period]
            snap,result,task = part['snapshot'],part['row'],part['task']
            db.execute("insert into refresh.results values(%s,%s,%s,%s,%s,%s)",
                (case,period,version,Jsonb(charts[period]),Jsonb(snap) if snap else None,Jsonb(result) if result else None))
            if task is not None:
                db.execute("insert into refresh.downstream values(%s,%s,%s,%s)",
                           (case,period,version,Jsonb(task)))
        versions = {p:[charts[p]['revision'],reports[p]['row']['source_hash'] if reports[p]['row'] else None]
                    for p in PERIODS}
        db.execute("insert into refresh.saves values(%s,%s,%s,%s,%s,%s)",
                   (case,version,worker,token,digest,Jsonb(versions)))
        assert db.execute("""update refresh.queue set dirty=false where scenario=%s and token=%s and version=%s
            and backend=pg_backend_pid() and dirty""",(case,token,version)).rowcount==1
        return 'saved'


def read(db,case,version):
    with db.transaction():
        state = db.execute("""select q.version,q.dirty,q.ids,s.digest,q.xmin::text,s.xmin::text
            from refresh.queue q join refresh.saves s using(scenario,version)
            where q.scenario=%s for share of q""",(case,)).fetchone()
        assert state and state[:2]==(version,False) and state[4]==state[5]
        charts,reports = {},{}
        for period,v,chart,snap,row,task in db.execute("""select period,version,graph,snapshot,analysis,task
                from refresh.visible where scenario=%s""",(case,)):
            assert v==version and period not in reports
            charts[period]=chart
            reports[period]={'snapshot':snap,'row':row,'task':task}
        assert fingerprint((charts,reports))==state[3]
        for table in ('results','downstream'):
            words = db.execute('select version,xmin::text from refresh.'+table+' where scenario=%s',(case,)).fetchall()
            assert len(words)==(3 if table=='results' else sum(x['task'] is not None for x in reports.values()))
            assert all((v,x)==(version,state[4]) for v,x in words)
        rows = inputs(db,case)
    validate(rows,state[2],charts,reports)
    return rows,state[2],charts,reports


def validate(rows, ids, charts, reports):
    assert graph.check(rows,charts) and set(reports)==set(PERIODS)
    for p in PERIODS:
        item = reports[p]
        count,events,totals = analysis._expect(rows,p)
        if not count:
            assert item==dict(snapshot=None,row=None,task=None)
            continue
        snap,row,task = item['snapshot'],item['row'],item['task']
        sha = snap['source_hash']
        assert snap['id']==ids[p]==row['snapshot_id'] and snap['snapshot_type']=='public'
        assert row['target_user_id']==daily.OWNER==snap['user_id']==task['user_id']
        assert row['scope']==p and task['payload']['scope']==analysis.KINDS[p]==snap['scope']
        assert row['analysis_stage']=='standard' and task['job_type']=='analyze_emotion_structure_deep_v1'
        assert row['source_hash']==sha==task['payload']['source_hash']==row['payload']['source_hash']
        assert task['payload']['distribution_origin'] is True
        assert task['payload']['distribution_key']=='2026-11-01'
        assert row['payload']['entry_count']==events
        assert snap['payload']['summary']['emotions_public']==count
        assert snap['payload']['views']['metrics']['totals']==totals
        assert row['payload']['source_alignment']['row_count']==count
        assert row['payload']['narrative']['structural_comment'].strip()
    encoded = json.dumps([charts,reports],ensure_ascii=False)
    for x in daily._inputs():
        if x['is_secret'] or x['user_id']!=daily.OWNER or '自己理解' in x['emotions']:
            assert x['memo'] not in encoded and x['memo_action'] not in encoded
