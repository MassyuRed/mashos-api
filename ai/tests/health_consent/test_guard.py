import asyncio
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'services' / 'ai_inference'))
import health_consent_guard as guard
import health_consent_middleware as middleware

UID = 'fe359b58-8a1a-4e1e-b788-e2e7e1c683f7'

class Response:
    status_code = 200
    def __init__(self, body): self.body = body
    def json(self): return self.body

class GuardTests(unittest.IsolatedAsyncioTestCase):
    async def test_grant_revocation_outage_and_strict_receipt(self):
        good = {'version': 'emlis-20261222-v1', 'revision': 1, 'granted': True}
        rpc = AsyncMock(side_effect=[Response(good), Response({**good, 'revision': 2, 'granted': False}),
                                     RuntimeError('unavailable'), Response({**good, 'revision': True})])
        with patch.object(guard, 'sb_post_rpc', rpc):
            token = guard.bind_owner(UID, "emlis-20261222-v1", 1)
            try:
                self.assertEqual(await guard.require_consent(), good)
                with self.assertRaises(guard.ConsentRequired): await guard.require_consent()
                with self.assertRaises(guard.ConsentUnavailable): await guard.require_consent()
                with self.assertRaises(guard.ConsentUnavailable): await guard.require_consent()
            finally:
                guard.reset_owner(token)
            with self.assertRaises(guard.ConsentUnavailable): await guard.require_consent()
        self.assertEqual(rpc.await_count, 4)
        self.assertTrue(all(call.args[1] == {'p_user_id': UID} for call in rpc.await_args_list))

    async def test_withdraw_regrant_rejects_old_revision(self):
        with patch.object(guard, 'sb_post_rpc', AsyncMock(return_value=Response({'version':'v1','revision':3,'granted':True}))):
            token = guard.bind_owner(UID, 'v1', 1)
            try:
                with self.assertRaises(guard.ConsentRequired):
                    await guard.require_consent()
            finally:
                guard.reset_owner(token)

    async def test_per_task_identity_isolation(self):
        other = 'c1b18e2e-428d-4c4d-9d9e-c458fcba338c'
        async def rpc(name, data, timeout):
            await asyncio.sleep(0)
            return Response({'version':'v1', 'revision':1, 'granted':data['p_user_id'] == UID})
        async def run(uid):
            token = guard.bind_owner(uid, "v1", 1)
            try:
                try: await guard.require_consent(); return True
                except guard.ConsentRequired: return False
            finally: guard.reset_owner(token)
        with patch.object(guard, 'sb_post_rpc', rpc):
            self.assertEqual(await asyncio.gather(run(UID), run(other)), [True, False])

    async def test_middleware_blocks_unagreed_and_keeps_deletion(self):
        called=[]
        async def app(scope, receive, send):
            called.append(scope['path'])
            await send({'type':'http.response.start','status':204,'headers':[]})
            await send({'type':'http.response.body','body':b''})
        gate = middleware.HealthConsentMiddleware(app)
        async def invoke(path):
            sent=[]
            async def send(message): sent.append(message)
            async def receive(): return {'type':'http.request', 'body':b''}
            await gate({'type':'http','method':'POST','path':path,
                        'headers':[(b'authorization',b'Bearer token')]}, receive, send)
            return sent[0]['status']
        with patch.object(middleware, 'resolve_user_id_verified_fresh', AsyncMock(return_value=UID)), \
             patch.object(middleware, 'require_consent', AsyncMock(side_effect=guard.ConsentRequired())):
            self.assertEqual(await invoke('/emotion/submit'), 403)
            self.assertEqual(await invoke('/account/delete'), 204)
        self.assertEqual(called, ['/account/delete'])

class OutboundTests(unittest.IsolatedAsyncioTestCase):
    async def test_revocation_before_deep_insight_send_suppresses_http(self):
        import api_deep_insight as deep
        good = Response({'version':'v1','revision':1,'granted':True})
        revoked = Response({'version':'v1','revision':2,'granted':False})
        rpc = AsyncMock(side_effect=[good, revoked])
        network = AsyncMock()
        network.stream = unittest.mock.MagicMock()
        network.__aenter__.return_value = network
        settings={'endpoint':'https://model.example/v1/chat/completions', 'model':'test', 'api_key':'test'}
        with patch.object(guard,'sb_post_rpc',rpc), \
             patch.object(deep,'natural_reply_provider_settings',return_value=settings), \
             patch.object(deep.httpx,'AsyncClient',return_value=network):
            token=guard.bind_owner(UID, "v1", 1)
            try:
                await guard.require_consent()
                with self.assertRaises(guard.ConsentRequired):
                    await deep._generate_candidate('system', {'text':'sample'})
            finally:
                guard.reset_owner(token)
        network.stream.assert_not_called()

class TutorialTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_tutorial_metadata_is_allowed_before_consent(self):
        import httpx
        from fastapi import FastAPI
        import api_account_lifecycle as lifecycle
        app=FastAPI()
        lifecycle.register_account_lifecycle_routes(app)
        update=AsyncMock(return_value={})
        consent=AsyncMock(side_effect=guard.ConsentRequired())
        with patch.object(lifecycle, '_require_user_id', AsyncMock(return_value=UID)), \
             patch.object(lifecycle, '_update_or_create_profile_me', update), \
             patch.object(guard, 'require_consent', consent), \
             patch.object(lifecycle, '_fetch_profile_me', AsyncMock(return_value={})), \
             patch.object(lifecycle, '_fetch_auth_user', AsyncMock(return_value={'id': UID, 'user_metadata': {'display_name': 'registered'}})), \
             patch.object(lifecycle, '_is_display_name_available', AsyncMock(return_value=True)):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='https://test') as client:
                headers={'Authorization':'Bearer token'}
                ok=await client.patch('/account/profile/me',headers=headers,json={'tutorial_intro_seen':True})
                self.assertEqual(ok.status_code,200)
                ok=await client.patch('/account/profile/me',headers=headers,json={'tutorial_intro_seen':True,'tutorial_completed':True,'tutorial_skipped':False,'tutorial_completed_at':'2026-12-23T01:00:00.000Z'})
                self.assertEqual(ok.status_code,200)
                skipped=await client.patch('/account/profile/me',headers=headers,json={'tutorial_completed':False,'tutorial_skipped':True,'tutorial_completed_at':None})
                self.assertEqual(skipped.status_code,200)
                for body in ({'display_name':'private'}, {'tutorial_completed_at':'not a timestamp'}, {'tutorial_intro_seen':True,'push_token':'private'}):
                    response=await client.patch('/account/profile/me',headers=headers,json=body)
                    self.assertEqual(response.status_code,403)
        self.assertEqual(update.await_count,3)
        self.assertEqual(consent.await_count,3)

class InitializationTests(unittest.IsolatedAsyncioTestCase):
    async def test_signup_only_first_verified_name_and_safe_push_fields(self):
        import httpx
        from fastapi import FastAPI
        import api_account_lifecycle as lifecycle
        app=FastAPI(); lifecycle.register_account_lifecycle_routes(app)
        update=AsyncMock(return_value={})
        fetch=AsyncMock(return_value={})
        auth=AsyncMock(return_value={'id':UID,'user_metadata':{'display_name':'registered'}})
        with patch.object(lifecycle,'_require_user_id',AsyncMock(return_value=UID)), \
             patch.object(lifecycle,'_fetch_profile_me',fetch), \
             patch.object(lifecycle,'_fetch_auth_user',auth), \
             patch.object(lifecycle,'_update_or_create_profile_me',update), \
             patch.object(guard,'require_consent',AsyncMock(side_effect=guard.ConsentRequired())):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='https://test') as client:
                headers={'Authorization':'Bearer token'}
                good=await client.patch('/account/profile/me',headers=headers,json={'display_name':'registered','push_platform':'ios'})
                self.assertEqual(good.status_code,200)
                self.assertTrue(update.await_args.kwargs['restrict_initial_name'])
                platform=await client.patch('/account/profile/me',headers=headers,json={'push_platform':'android'})
                self.assertEqual(platform.status_code,200)
                clear=await client.patch('/account/profile/me',headers=headers,json={'push_token':None,'push_platform':'ios','push_token_updated_at':'2026-12-23T01:00:00.000Z'})
                self.assertEqual(clear.status_code,200)
                for body in ({'display_name':'unverified'}, {'push_token':'secret'}, {'push_platform':'private note'}, {'display_name':'registered','push_enabled':True}):
                    result=await client.patch('/account/profile/me',headers=headers,json=body)
                    self.assertEqual(result.status_code,403)
                auth.return_value={'id':UID,'user_metadata':{'displayName':'legacy'}}
                legacy=await client.patch('/account/profile/me',headers=headers,json={'display_name':'legacy','push_platform':'ios'})
                self.assertEqual(legacy.status_code,200)
                auth.return_value={'id':UID,'user_metadata':{}}
                fallback=await client.patch('/account/profile/me',headers=headers,json={'display_name':'ユーザー'})
                self.assertEqual(fallback.status_code,200)
                auth.return_value={'id':UID,'user_metadata':{'display_name':'registered'}}
                fetch.return_value={'display_name':'existing'}
                result=await client.patch('/account/profile/me',headers=headers,json={'display_name':'registered'})
                self.assertEqual(result.status_code,403)
        self.assertEqual(update.await_count,5)

    async def test_initial_name_compare_and_set_prevents_concurrent_overwrite(self):
        from fastapi import HTTPException
        import api_account_lifecycle as lifecycle
        class Response:
            status_code=200
            text=''
            def json(self): return []
        rpc=AsyncMock(return_value=Response())
        with patch.object(lifecycle,'_fetch_profile_me',AsyncMock(return_value={'display_name':None})), \
             patch.object(lifecycle,'sb_patch',rpc):
            with self.assertRaises(HTTPException) as error:
                await lifecycle._update_or_create_profile_me(UID,authorization='Bearer token',display_name='registered',restrict_initial_name=True)
            self.assertEqual(error.exception.status_code,409)
        self.assertEqual(rpc.await_args.kwargs['params']['or'],'(display_name.is.null,display_name.eq.)')

class SaveReceiptTests(unittest.IsolatedAsyncioTestCase):
    async def test_save_binds_current_consent_revision(self):
        import emlis_cloud_transport as transport
        async def save(name, body, timeout):
            self.assertEqual(name, 'emlis_cloud_save_consented')
            self.assertEqual(body['p_consent_version'], 'v1')
            self.assertEqual(body['p_consent_revision'], 1)
            return Response({'inserted': {'user_id': UID, 'id': body['p_input_id'],
                                           'created_at': '2026-12-23T00:00:00Z'},
                             'first_request': True, 'queued': True})
        rpc = AsyncMock(side_effect=save)
        with patch.object(guard, 'sb_post_rpc', AsyncMock(return_value=Response({'version':'v1','revision':1,'granted':True}))), \
             patch('supabase_client.sb_post_rpc', rpc):
            token = guard.bind_owner(UID, 'v1', 1)
            try:
                row, queued = await transport.save_with_initial({'user_id':UID}, {'notify':False})
                self.assertEqual(row['user_id'], UID)
                self.assertTrue(queued)
            finally:
                guard.reset_owner(token)
        self.assertEqual(rpc.await_count, 1)

    async def test_save_rejects_revoked_and_regranted_old_request(self):
        import emlis_cloud_transport as transport
        from fastapi import HTTPException
        rpc = AsyncMock()
        with patch.object(guard, 'sb_post_rpc', AsyncMock(return_value=Response({'version':'v1','revision':3,'granted':True}))), \
             patch('supabase_client.sb_post_rpc', rpc):
            token = guard.bind_owner(UID, 'v1', 1)
            try:
                with self.assertRaises(HTTPException) as error:
                    await transport.save_with_initial({'user_id':UID}, {'notify':False})
                self.assertEqual(error.exception.status_code, 403)
            finally:
                guard.reset_owner(token)
        rpc.assert_not_awaited()
