import os,sys,asyncio,json,contextlib
from pathlib import Path
import psycopg
if not __debug__ or os.getenv('REC_LOCAL')!='yes' or os.geteuid()==0:
    raise RuntimeError('disposable local trial only')
root=Path.cwd()/'trial'
here=root/'ops/cloud_run'
sys.path[:0]=list(map(str,(root,here,here/'tests',root/'ai/tests')))
from durable_entry import offline_transports
sys.addaudithook(offline_transports)
import resident_notice as n
import httpx,pytest
def connect():
    return psycopg.connect(hostaddr='127.0.0.1',port=int(os.environ['LOCAL_PORT']),dbname='emlis_disposable_notice',user='fixture',password=os.environ['LOCAL_KEY'],autocommit=True,prepare_threshold=None)
def run(phase):
    with connect() as c:
        assert c.info.server_version//10000==17
        assert c.execute("select inet_server_addr()=inet '127.0.0.1' and current_setting('listen_addresses')='127.0.0.1'").fetchone()==(True,)
        if phase!='bridge':
            n.run(c,phase,open_same=connect)
            print('PHASE_OK',phase,flush=True)
            return
        n.early.run(c,'verify')
        with connect() as second, pytest.MonkeyPatch.context() as patch:
            patch.syspath_prepend(str(n.WORKER))
            db=n.Db(second)
            db.prepare(first=False)
            client=n.Offline(db)
            client.bind(patch)
            before=client.cases['before']
            viewer=before['viewer']
            original=before['feed']
            def rows():
                return {r[0]:r[1:] for r in c.execute(
                    "select id,web_push_read_at,catch_up_input is not null,created_at from public.friend_emotion_feed where viewer_user_id=%s order by id",(viewer,))}
            assert list(rows())==[original] and rows()[original][:2]==(None,True)
            n._backlog(db)
            start=rows()
            assert len(start)==64 and all(x[0] is None for x in start.values())
            assert sum(x[1] for x in start.values())==43
            assert len({v[2] for k,v in start.items() if k!=original})==1
            assert all(v[2]>start[original][2] for k,v in start.items() if k!=original)
            response_stream=sys.stdout
            def respond(value):
                print(json.dumps(value),file=response_stream,flush=True)
            async def main():
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=client.app),base_url='https://app.invalid',trust_env=False) as http:
                    count=0
                    screens={}
                    first_read={}
                    first_body=None
                    print("PG17_DUAL_INITIAL total=64 pending=43 ordinary=21",file=sys.stderr,flush=True)
                    marked=set()
                    all_ids=set(start)
                    initial=True
                    for line in sys.stdin:
                        item=json.loads(line)
                        if item.get('finish'):
                            assert marked==all_ids==set(first_read) and count==8 and screens=={'A':[], 'B':[]}
                            assert first_read=={key:v[0] for key,v in rows().items()}
                            assert (await client.call(n.STATUS))['feed_unread'] is False
                            assert await client.call(n.PAGE+'0')==[]
                            assert all(x['is_read'] for x in await client.call())
                            assert c.execute('select count(*) from public.friend_feed_reads where user_id=%s',(viewer,)).fetchone()==(0,)
                            assert c.execute("select count(*) from recovery_model.emo_boundary").fetchone()==(12,)
                            print('SQL_OK confirmed=64 catch_up=43 ordinary=21 unread=0 cursor_count=0',file=sys.stderr,flush=True)
                            respond({'complete':True})
                            return
                        screen=item['screen']
                        assert screen in ('A','B')
                        path,method=item['path'],item['method']
                        assert path in {n.FEED,n.STATUS,n.READ}
                        post=path==n.READ
                        assert method==('POST' if post else 'GET')
                        h=item['headers']
                        assert h['authorization']=='Bearer before' and h['x-platform']=='web'
                        if post:
                            body=json.loads(item['body'])
                            assert set(body)=={'displayed_ids','last_seen_created_at'} and body['last_seen_created_at']=='displayed_ids_only'
                            displayed=screens[screen]
                            assert sorted(body['displayed_ids'])==sorted(displayed)
                            assert len(displayed)==[20,20,20,4][count//2]
                            assert screen=='ABBAABBA'[count]
                            previous_ack=(count%2==1)
                            if previous_ack:
                                assert body==first_body and set(displayed)<=marked
                                following=screens['B' if screen=='A' else 'A']
                                assert len(following)==[20,20,4,0][count//2] and marked.isdisjoint(following)
                            else:
                                assert screens['A']==screens['B']==displayed and marked.isdisjoint(displayed)
                                first_body=body
                        previous=rows()
                        wire=await http.request(method,path,content=item.get('body'),headers=h)
                        assert wire.status_code==200,(method,path,wire.status_code)
                        assert 'synthetic_private' not in wire.text
                        if not post:assert wire.headers['cache-control']=='private, no-store'
                        obj=wire.json()
                        assert obj['status']=='ok'
                        if path==n.FEED:
                            assert obj['supports_displayed_ids'] is True
                            assert len(obj['items'])==20
                            displayed=[r['id'] for r in obj['items'] if not r['is_read']]
                            screens[screen]=displayed
                            assert len(set(displayed))==len(displayed)==min(20,64-len(marked))
                            assert marked.isdisjoint(displayed)
                            if initial:
                                assert original in displayed
                                initial=False
                        if path==n.STATUS:assert obj['feed_unread']==(len(marked)<64)
                        if post:
                            assert obj['last_read_at'] is None
                            marked.update(displayed)
                            count+=1
                        newest=rows()
                        assert set(newest)==all_ids
                        assert {k for k,r in newest.items() if r[0] is not None}==marked
                        changed={k for k in start if newest[k]!=previous[k]}
                        assert changed==(set(displayed) if post and not previous_ack else set())
                        if post and previous_ack:
                            assert previous==newest
                            assert all(newest[key][0] is None for key in following)
                        for key in changed:
                            first_read[key]=newest[key][0]
                        assert all(stamp is not None and newest[key][0]==stamp for key,stamp in first_read.items())
                        assert c.execute('select count(*) from public.friend_feed_reads where user_id=%s',(viewer,)).fetchone()==(0,)
                        if post:
                            print(f"POST_OK step={count} screen={screen} stale={int(previous_ack)} submitted={len(displayed)} "
                                  f"db_changed={len(changed)} remaining={64-len(marked)} first_stamps_intact={len(first_read)} "
                                  f"pending={sum(v[1] and v[0] is None for v in newest.values())}",file=sys.stderr,flush=True)
                        respond({'code':wire.status_code,'response':wire.text})
                    raise RuntimeError('incomplete bridge')
            with contextlib.redirect_stdout(sys.stderr):
                asyncio.run(main())
with contextlib.redirect_stdout(sys.stderr if sys.argv[1]=='bridge' else sys.stdout):
    if sys.argv[1]=='bridge':
        # keep stdout as a dedicated stdio channel
        sys.stdout=sys.__stdout__
    run(sys.argv[1])
