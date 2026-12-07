"""Isolated Free Emlis observation probe over the shipped submit and thread-read routes."""
import argparse
import asyncio
import json
import os
import sys
import time
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch
from urllib.parse import urlsplit

import httpx

AI = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(AI / 'services/ai_inference'), str(AI / 'tests')]

from fastapi import FastAPI, HTTPException
import api_emlis_thread
import api_emotion_submit
import emlis_ai_context_service
import emlis_thread_factory
import emlis_thread_store
import emotion_submit_service
import home_gateway.cache_invalidator as caches
from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS
from helpers.emlis_pair_db import PairDatabase

CASES = (
    dict(emotion='喜び', strength='medium', memo='製本教室で、糸で綴じたノートを開いてもページが外れなくてうれしかった。',
         action='そのノートを表紙まで開いて確かめた。', anchors=('製本', '糸', '綴', 'ノート', 'ページ', '表紙'),
         mock_follow='ノートを開いてもページが外れなかったことが、うれしかったのですね。'),
    dict(emotion='不安', strength='weak', memo='今夜の天体観測では、雲が厚くて望遠鏡で月を見られるか少し不安です。',
         action='窓から雲の様子を見た。', anchors=('天体', '観測', '雲', '望遠鏡', '月'),
         mock_follow='雲の様子を見ながら、今夜は望遠鏡で月を見られるか気にかけているのですね。'),
)

def fixture_index(material):
    hits = [i for i, case in enumerate(CASES) if sum(s in material for s in case['anchors']) >= 2]
    if len(hits) != 1:
        raise ValueError('provider material not uniquely bound to one synthetic source')
    return hits[0]

class ProviderTransport(httpx.AsyncBaseTransport):
    """Preserve the normal provider envelope. Record separate HTTP and batch evidence."""
    def __init__(self, endpoint, mode, model):
        self.endpoint, self.mode, self.model = endpoint, mode, model
        self.records = {}
        self.both_ready = asyncio.Event()
        self.base = time.monotonic()

    def elapsed(self):
        return round(time.monotonic() - self.base, 4)

    async def handle_async_request(self, request):
        wire = json.loads(await request.aread())
        last = wire['messages'][-1]['content']
        index = fixture_index(last)
        if index in self.records:
            raise RuntimeError('duplicate provider acquisition')
        record = self.records[index] = {'ready': self.elapsed()}
        if len(self.records) == 2:
            self.both_ready.set()
        if self.mode == 'paired':
            await asyncio.wait_for(self.both_ready.wait(), 25)
        record['sent'] = self.elapsed()
        if self.endpoint:
            async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=230) as client:
                response = await client.post(self.endpoint, content=request.content, headers={
                    'Authorization': request.headers['Authorization'], 'Content-Type': 'application/json'})
        else:
            await asyncio.sleep(0.025)
            response = httpx.Response(200, json={'model':self.model,'choices':[{'finish_reason':'stop',
                'message':{'role':'assistant','content':CASES[index]['mock_follow']}}]})
        record.update(returned=self.elapsed(), status=response.status_code,
                      batch_id=response.headers.get('x-emlis-batch-id'), size=response.headers.get('x-emlis-batch-size'),
                      row=response.headers.get('x-emlis-batch-row'))
        if response.status_code == 200:
            choice = response.json()['choices'][0]
            record['model_follow'] = choice['message']['content']
            record['finish_reason'] = choice.get('finish_reason')
        return response

def build_app():
    app = FastAPI()
    api_emotion_submit.register_emotion_submit_routes(app)
    api_emlis_thread.register_emlis_thread_routes(app)
    return app

def check(condition, reason):
    if not condition:
        raise RuntimeError(reason)

async def run(db, transport, mode, report, created_times=None):
    tokens = {f'fixture-{i}': user for i,user in enumerate(db.users)}
    async def authenticate(token):
        if token not in tokens:
            raise HTTPException(401)
        return tokens[token]

    async def authenticate_header(header):
        return await authenticate((header or '').removeprefix('Bearer '))

    def auth(i):
        return {'Authorization': f'Bearer fixture-{i}'}

    def client():
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=build_app()), base_url='http://local.test')

    real_factory = emlis_thread_factory.application_thread_service
    def service():
        # Create a fresh service/store for every read, preserving all application gates.
        obj = real_factory()
        obj.natural_reply_source._transport = transport
        return obj

    env = dict(COCOLON_EMLIS_THREAD_MODE='active', COCOLON_EMLIS_THREAD_RELEASE_APPROVED='true',
               EMLIS_AI_RESPONSE_PROFILE='natural_reply.v1', COCOLON_EMLIS_CONTEXT_UPDATE='paid',
               COCOLON_EMLIS_INITIAL_OBSERVATION_FOLLOW='true', EMLIS_OBSERVATION_MODEL=transport.model,
               EMLIS_OBSERVATION_MODEL_ENDPOINT='https://fixture.invalid/v1/chat/completions',
               EMLIS_OBSERVATION_MODEL_API_KEY=os.environ.get('EMLIS_PAIR_API_KEY', 'local-fixture'))
    starts = {}
    async def submit(i):
        case = CASES[i]
        starts[i] = time.monotonic()
        payload = {'emotions':[{'type':case['emotion'],'strength':case['strength']}], 'memo':case['memo'],
                   'memoAction':case['action'],'category':['趣味'],'notify_friends':False}
        if created_times is not None:
            payload['created_at'] = created_times[i]
        async with client() as api:
            result = await api.post('/emotion/submit', headers=auth(i), json=payload)
        check(result.status_code == 200, 'submit HTTP '+str(result.status_code))
        data = result.json()
        check((data.get('input_feedback') or {}).get('emlis_ai',{}).get('rejection_reasons') == ['thread_reply_pending'],
              'missing pending marker')
        report['cases'][i].update(input_id=data['id'], created_at=data['created_at'], submit_s=round(time.monotonic()-starts[i],3))
        return data['id']

    async def read(api, reader, original):
        return await api.get('/emlis/threads/by-input/'+original, headers=auth(reader))

    async def wait_read(i, original):
        deadline = starts[i] + 275
        async with client() as api:
            while time.monotonic() < deadline:
                response = await read(api,i,original)
                check(response.status_code==200, 'own read HTTP '+str(response.status_code))
                dto = response.json()
                if dto.get('state') in ('COMPLETED','RESPONSE_FAILED'):
                    break
                await asyncio.sleep(0.25)
            else:
                raise RuntimeError('observation timed out')
        observation = dto.get('current_observation') or {}
        report['cases'][i].update(state=dto.get('state'), thread_id=dto.get('thread_id'),
            event_id=observation.get('event_id'), saved_text=observation.get('text'), failure_code=dto.get('failure_code'),
            visible_s=round(time.monotonic()-starts[i],3))
        check(dto.get('state') == 'COMPLETED' and bool(observation.get('text')),'observation not saved')
        check(dto['issued_count'] == 0 and dto.get('pending_question') is None,'unexpected Free question')
        check(dto['original']['id'] == original and (dto['original']['memo'],dto['original']['memo_action']) ==
              (CASES[i]['memo'],CASES[i]['action']), 'stored input mismatch')
        for count in range(2):
            async with client() as fresh:
                again = await read(fresh,i,original)
                wrong = await read(fresh,1-i,original)
            check(again.status_code==200 and all(again.json()[f]==dto[f] for f in
                ('original','state','thread_id','revision','current_observation','timeline')), 'fresh read changed')
            check(wrong.status_code==404,'cross-owner read was not rejected')
            report['cases'][i].update(fresh_reads=count+1,cross_owner_http=wrong.status_code)

    async def journey(i):
        try:
            await wait_read(i, await submit(i))
        except Exception as exc:
            report['cases'][i]['error'] = str(exc) if isinstance(exc,RuntimeError) else type(exc).__name__

    with ExitStack() as scope:
        scope.enter_context(patch.dict(os.environ,env))
        for module,name,value in (
            (api_emotion_submit,'_resolve_user_id_from_token',authenticate),
            (api_emlis_thread,'_require_user_id',authenticate_header),
            (api_emotion_submit,'_ensure_supabase_config',lambda: None),
            (api_emotion_submit,'_sb_post_shared',db.post_emotions),
            (emlis_thread_store,'sb_post_rpc',db.rpc),
            (emotion_submit_service,'_start_post_submit_background_tasks',lambda **_: None),
            (caches,'invalidate_startup_snapshot',AsyncMock()),
            (caches,'invalidate_prefix',AsyncMock()),
            (emotion_submit_service,'invalidate_prefix',AsyncMock()),
            (emotion_submit_service,'get_subscription_tier_for_user',AsyncMock(return_value=emotion_submit_service.SubscriptionTier.FREE)),
            (emlis_ai_context_service,'_resolve_display_name_for_user',AsyncMock(return_value=None)),
            (emlis_thread_factory,'application_thread_service',service)):
            scope.enter_context(patch.object(module,name,value))
        if mode == 'serial':
            for i in range(2):
                await journey(i)
        else:
            await asyncio.gather(journey(0),journey(1))
    counts=db.counts()
    report['saved_counts']=counts
    records = transport.records
    if len(records) == 2 and all('sent' in r and 'returned' in r for r in records.values()):
        report['provider_overlap_s'] = round(max(0, min(r['returned'] for r in records.values())
                                                  - max(r['sent'] for r in records.values())),4)
    failures = [f"{i}: {case['error']}" for i,case in enumerate(report['cases']) if 'error' in case]
    check(not failures, '; '.join(failures))
    check(len(counts)==2 and all(r['inputs']==r['threads']==r['observations']==1 for r in counts),'DB counts')
    check(len({c['input_id'] for c in report['cases']}) == len({c['thread_id'] for c in report['cases']})
          == len({c['event_id'] for c in report['cases']}) == 2, 'distinct identities')
    check(len(records)==2 and all(r['status']==200 and r['finish_reason']=='stop' for r in records.values()), 'provider call count or completion')
    for i,case in enumerate(CASES):
        saved=report['cases'][i]['saved_text']
        raw=records[i]['model_follow']
        check(any(s in saved for s in case['anchors']), 'saved observation omits fixture scene')
        check(not any(s in raw or s in saved for s in CASES[1-i]['anchors']), 'foreign scene in output')
    if mode=='paired':
        check(report['provider_overlap_s']>0, 'provider requests did not overlap')
        if transport.endpoint:
            check(records[0]['batch_id'] and records[0]['batch_id']==records[1]['batch_id']
                  and all(r['size']=='2' for r in records.values()) and {r['row'] for r in records.values()}=={'0','1'},
                  'shared GPU forward not proven by provider headers')

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--endpoint',help='Isolated loopback or HTTPS observation provider')
    parser.add_argument('--fixture',action='store_true',help='Use controlled responses for harness verification only')
    parser.add_argument('--created-times-file', type=Path, help='Two ISO timestamps, in fixture order (JSON array)')
    parser.add_argument('--mode',choices=['serial','paired'],required=True)
    parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args()
    if bool(args.endpoint)==bool(args.fixture):
        parser.error('choose one of --endpoint or --fixture')
    if args.endpoint:
        url=urlsplit(args.endpoint)
        if not (url.scheme=='https' or (url.scheme=='http' and url.hostname in {'localhost','127.0.0.1','::1'})) or url.username or url.password or url.query or url.fragment or not url.path.endswith('/chat/completions'):
            parser.error('expected a private chat completions endpoint')
    created_times = None
    if args.created_times_file:
        try:
            created_times = json.loads(args.created_times_file.read_text())
            if not isinstance(created_times,list) or len(created_times)!=2 or not all(isinstance(v,str) and
                    datetime.fromisoformat(v.replace('Z','+00:00')).utcoffset() is not None for v in created_times):
                raise ValueError
        except (OSError, ValueError):
            parser.error('--created-times-file must contain two timezone-aware ISO datetimes')
    transport=ProviderTransport(args.endpoint,args.mode,os.getenv('EMLIS_PAIR_MODEL',QWEN_9B_NATURAL_ALIAS))
    report={'mode':args.mode,'source':'fixture' if args.fixture else 'external_provider',
            'cases':[{'input':{k:v for k,v in c.items() if k in ('emotion','strength','memo','action')}} for c in CASES]}
    try:
        with PairDatabase() as db:
            asyncio.run(run(db,transport,args.mode,report,created_times))
        report['passed']=True
    except Exception as exc:
        report.update(passed=False,error=str(exc) if isinstance(exc,RuntimeError) else type(exc).__name__)
        raise
    finally:
        report['provider_records']=transport.records
        args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')

if __name__ == '__main__':
    main()
