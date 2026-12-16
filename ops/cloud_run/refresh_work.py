"""Run ordinary record changes against an independent, polling refresh consumer."""
import copy
import json
import time
from psycopg.types.json import Jsonb
import refresh_store as store

CASES, PERIODS = store.CASES, store.PERIODS
LAST = dict(edit=6,delete=3,secret=3)
INTERIM = '発表の順番を確認した。'
NEW = '質問の時間を確保できて嬉しい。'
ACTION = '発表の最後に質問の時間を設けた。'
TARGET = '00000000-0000-4000-8000-000000000009'


def expected(case, version):
    rows = list(store.daily._inputs())
    target = rows[8]
    assert target['id']==TARGET
    if version>=2:
        target['memo_action'] = INTERIM
    if version>=3:
        if case=='delete':
            del rows[8]
        elif case=='secret':
            target['is_secret'] = True
        else:
            assert case=='edit'
            target['memo'] = NEW
            if version>=4:
                target['memo_action'] = ACTION
            if version>=5:
                target['category'] = ['学び']
            if version>=6:
                target['emotion_details'][0]['strength']='weak'
                target['emotion_details'][1]['strength']='strong'
    return rows


def confirm(db,case,version):
    rows,ids,charts,reports = store.read(db,case,version)
    records = expected(case,version)
    assert rows==records
    # Recalculate in this separate reader from the full expected fixture.
    assert store.analysis.canonical(reports)==store.analysis.canonical(store.analysis.build(records,ids))
    old = list(store.daily._inputs())[8]
    text = json.dumps((charts,reports),ensure_ascii=False)
    if version>=3:
        assert old['memo'] not in text and old['memo_action'] not in text
        if case=='edit':
            assert NEW in reports['daily']['row']['payload']['narrative']['structural_comment']
        else:
            assert TARGET not in text and INTERIM not in text
    if version>=4:
        assert INTERIM not in text
    for p,n,g in zip(PERIODS,(2,4,5),(2,3,6)):
        removed = int(version>=3 and case!='edit')
        assert reports[p]['snapshot']['payload']['summary']['emotions_public']==n-removed
        assert charts[p]['summary']['input_count']==g-removed
    return store.fingerprint((charts,reports))


def wait(db, sql, args=(), seconds=68):
    end = time.monotonic()+seconds
    while db.execute(sql,args).fetchone()!=(True,):
        assert time.monotonic()<end
        time.sleep(.15)


def hidden(db, case):
    for table in ('visible','results','downstream'):
        assert db.execute('select count(*) from refresh.'+table+' where scenario=%s',(case,)).fetchone()==(0,)


def change(db,case,version):
    # Neither the user write nor the controller schedules an analysis.
    with db.transaction():
        if case=='delete' and version==3:
            n = db.execute('delete from refresh.inputs where scenario=%s and id=%s',(case,TARGET))
        else:
            item = expected(case,version)[8]
            n = db.execute('update refresh.inputs set item=%s where scenario=%s and id=%s',
                           (Jsonb(item),case,TARGET))
        assert n.rowcount==1
        assert db.execute('select version,dirty,token from refresh.queue where scenario=%s',
                          (case,)).fetchone()==(version,True,None)
        hidden(db,case)


def prepare(db):
    for case in CASES:
        lease = store.claim(db,'prepare',case)
        assert lease[:2]==(case,1)
        data = store.compute(lease)
        assert store.publish(db,lease,data)=='saved'
        confirm(db,case,1)
        print('REFRESH_CASE_OK prepare',case,flush=True)


def primary(db):
    wait(db,"select started is not null from refresh.launch where phase='standby'")
    for case in CASES:
        original = confirm(db,case,1)
        with db.transaction(force_rollback=True):
            change(db,case,2)
        assert confirm(db,case,1)==original
        with db.transaction():
            change(db,case,2)
            # Acquire the in-flight job before a second change arrives.
            old = store.claim(db,'primary',case)
            assert old[:2]==(case,2)
        stale = store.compute(old)
        hidden(db,case)
        change(db,case,3)
        # From this commit the polling service alone must make progress.
        wait(db,'select not dirty and version=3 from refresh.queue where scenario=%s',(case,))
        before = confirm(db,case,3)
        assert before!=original and store.publish(db,old,stale)=='stale'
        assert confirm(db,case,3)==before
        db.execute("insert into refresh.rejected values(%s,2,3,%s)",(case,before))
        if case=='edit':
            for version in (4,5,6):
                change(db,case,version)
                wait(db,"select not dirty and version=%s from refresh.queue where scenario='edit'",(version,))
                confirm(db,case,version)
        print('REFRESH_CASE_OK primary',case,flush=True)


def standby(db):
    end = time.monotonic()+153
    processed = []
    while True:
        assert time.monotonic()<end
        lease = store.claim(db,'standby')
        if lease is None:
            if db.execute("select done is not null from refresh.launch where phase='primary'").fetchone()==(True,):
                break
            time.sleep(.15)
            continue
        case,version = lease[:2]
        data = store.compute(lease)
        # Exercise an interrupted publication, then re-use the same worker claim.
        with db.transaction(force_rollback=True):
            assert store.publish(db,lease,data)=='saved'
        hidden(db,case)
        with db.transaction():
            assert store.publish(db,lease,data)=='saved'
            assert store.publish(db,lease,data)=='duplicate'
            changed = copy.deepcopy(data)
            changed[0]['daily']['summary']['input_count'] += 1
            assert store.publish(db,lease,changed)=='conflict'
        processed.append((case,version))
    for case in CASES:
        assert [v for c,v in processed if c==case]==list(range(3,LAST[case]+1))
        print('REFRESH_CASE_OK standby',case,flush=True)


def no_public_input(db,case):
    # A second, rollback-only edge case starts from the committed final state.
    # Never leave an old analysis or successor behind if the last input goes.
    assert case in ('delete','secret')
    with db.transaction(force_rollback=True):
        if case=='delete':
            n = db.execute("""delete from refresh.inputs where scenario=%s
                and item->>'user_id'=%s and item->'is_secret'='false'::jsonb""",(case,store.daily.OWNER))
        else:
            n = db.execute("""update refresh.inputs set item=jsonb_set(item,'{is_secret}','true'::jsonb)
                where scenario=%s and item->>'user_id'=%s and item->'is_secret'='false'::jsonb""",
                (case,store.daily.OWNER))
        assert n.rowcount>0
        hidden(db,case)
        lease = store.claim(db,'verify',case)
        assert lease[1]==3+n.rowcount
        data = store.compute(lease)
        assert store.publish(db,lease,data)=='saved'
        _,_,charts,reports = store.read(db,case,lease[1])
        for p in PERIODS:
            assert charts[p]['summary']['input_count']==0
            assert reports[p]==dict(snapshot=None,row=None,task=None)
        assert db.execute('select count(*) from refresh.downstream where scenario=%s',(case,)).fetchone()==(0,)


def verify(db):
    assert store.claim(db,'verify') is None
    assert db.execute('select count(*) from refresh.results').fetchone()==(9,)
    assert db.execute('select count(*) from refresh.downstream').fetchone()==(9,)
    for case in CASES:
        digest = confirm(db,case,LAST[case])
        saved = db.execute("""select version,worker,digest,versions from refresh.saves
            where scenario=%s order by version""",(case,)).fetchall()
        assert [(x[0],x[1]) for x in saved]==[(1,'prepare')]+[(v,'standby') for v in range(3,LAST[case]+1)]
        assert db.execute("select old_version,latest,existing_digest from refresh.rejected where scenario=%s",
                          (case,)).fetchone()==(2,3,saved[1][2])
        assert digest==saved[-1][2]
        for p in PERIODS:
            revisions = [x[3][p] for x in saved]
            # Text-only changes affect analysis identity. Only affected graph
            # inputs (including individual strengths) change the graph version.
            assert len(set(x[1] for x in revisions))==len(revisions)
            assert len(set(x[0] for x in revisions[:-1]))==1
            assert revisions[-1][0]!=revisions[0][0]
        if case!='edit':
            no_public_input(db,case)
        with db.transaction(force_rollback=True):
            assert db.execute("delete from refresh.inputs where scenario=%s and item->>'user_id'=%s",
                              (case,store.daily.OTHER)).rowcount==1
            assert store.claim(db,'verify',case) is None
            assert store.fingerprint(store.read(db,case,LAST[case])[2:])==digest
        assert confirm(db,case,LAST[case])==digest
        print('REFRESH_CASE_OK verify',case,flush=True)
        print('REFRESH_SAVED_OK',case,'periods=3 stale_rejected=1 current=3 downstream=3',flush=True)
