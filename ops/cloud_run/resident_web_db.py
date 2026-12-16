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
                headers={'Authorization':'Bearer before'}
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=client.app),base_url='https://app.invalid',trust_env=False) as http:
                    count=0
                    displayed=[]
                    marked=set()
                    all_ids=set(start)
                    initial=True
                    for line in sys.stdin:
                        item=json.loads(line)
                        if item.get('finish'):
                            assert marked==all_ids and count==4 and displayed==[]
                            assert (await client.call(n.STATUS))['feed_unread'] is False
                            assert await client.call(n.PAGE+'0')==[]
                            assert all(x['is_read'] for x in await client.call())
                            assert c.execute('select count(*) from public.friend_feed_reads where user_id=%s',(viewer,)).fetchone()==(0,)
                            assert c.execute("select count(*) from recovery_model.emo_boundary").fetchone()==(12,)
                            print('SQL_OK confirmed=64 catch_up=43 ordinary=21 unread=0 cursor_count=0',file=sys.stderr,flush=True)
                            respond({'complete':True})
                            return
                        path,method=item['path'],item['method']
                        assert path in {n.FEED,n.STATUS,n.READ}
                        post=path==n.READ
                        assert method==('POST' if post else 'GET')
                        h=item['headers']
                        assert h['authorization']=='Bearer before' and h['x-platform']=='web'
                        if post:
                            body=json.loads(item['body'])
                            assert set(body)=={'displayed_ids','last_seen_created_at'} and body['last_seen_created_at']=='displayed_ids_only'
                            assert sorted(body['displayed_ids'])==sorted(displayed)
                            assert marked.isdisjoint(displayed) and len(displayed)==[20,20,20,4][count]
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
                        assert {k for k in start if newest[k]!=previous[k]}==(set(displayed) if post else set())
                        assert c.execute('select count(*) from public.friend_feed_reads where user_id=%s',(viewer,)).fetchone()==(0,)
                        if post:
                            print('POST_OK',count,len(displayed),'remaining',64-len(marked),'catchup_remaining',sum(v[1] and v[0] is None for v in newest.values()),file=sys.stderr,flush=True)
                        respond({'code':wire.status_code,'response':wire.text})
                    raise RuntimeError('incomplete bridge')
            with contextlib.redirect_stdout(sys.stderr):
                asyncio.run(main())
with contextlib.redirect_stdout(sys.stderr if sys.argv[1]=='bridge' else sys.stdout):
    if sys.argv[1]=='bridge':
        # keep stdout as a dedicated stdio channel
        sys.stdout=sys.__stdout__
    run(sys.argv[1])
