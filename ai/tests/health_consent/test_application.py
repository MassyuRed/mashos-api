import sys
import os
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'services' / 'ai_inference'))
import httpx
import app as application
import api_account_lifecycle as lifecycle
import health_consent_guard as guard
import health_consent_middleware as middleware

UID='fe359b58-8a1a-4e1e-b788-e2e7e1c683f7'
class StartupTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_composition_allows_tutorial_and_blocks_records(self):
        with patch.dict(os.environ, {"MYMODEL_CORS_ORIGINS":"https://emlis.app"}):
            app=application.create_application()
        update=AsyncMock(return_value={'tutorial_intro_seen':True})
        with patch.object(middleware,'resolve_user_id_verified_fresh',AsyncMock(return_value=UID)), \
             patch.object(middleware,'require_consent',AsyncMock(side_effect=guard.ConsentRequired())), \
             patch.object(guard,'require_consent',AsyncMock(side_effect=guard.ConsentRequired())), \
             patch.object(lifecycle,'_require_user_id',AsyncMock(return_value=UID)), \
             patch.object(lifecycle,'_fetch_profile_me',AsyncMock(return_value={})), \
             patch.object(lifecycle,'_update_or_create_profile_me',update):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='https://test') as client:
                headers={'Authorization':'Bearer test'}
                get=await client.get('/account/profile/me',headers=headers)
                self.assertEqual(get.status_code,200)
                tutorial=await client.patch('/account/profile/me',headers=headers,json={'tutorial_intro_seen':True})
                self.assertEqual(tutorial.status_code,200)
                profile=await client.patch('/account/profile/me',headers=headers,json={'display_name':'private'})
                self.assertEqual(profile.status_code,403)
                data=await client.post('/emotion/submit',headers=headers,json={})
                self.assertEqual(data.status_code,403)
                preflight=await client.options('/emotion/submit',headers={'Origin':'https://emlis.app','Access-Control-Request-Method':'POST','Access-Control-Request-Headers':'authorization'})
                self.assertNotEqual(preflight.status_code,403)
        self.assertEqual(update.await_count,1)

    async def test_consented_submission_reaches_existing_handler_with_verified_owner(self):
        from types import SimpleNamespace
        import api_emotion_submit as submit
        app=application.create_application()
        sent=AsyncMock(return_value=SimpleNamespace(result=SimpleNamespace(data={
            'inserted': {'id':'00000000-0000-0000-0000-000000000010'},
            'created_at':'2026-12-23T01:00:00Z'})))
        with patch.object(middleware,'resolve_user_id_verified_fresh',AsyncMock(return_value=UID)), \
             patch.object(middleware,'require_consent',AsyncMock(return_value={'version':'v1','revision':1,'granted':True})), \
             patch.object(submit,'_resolve_user_id_from_token',AsyncMock(return_value=UID)), \
             patch.object(submit,'execute_home_command',sent):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='https://test') as client:
                result=await client.post('/emotion/submit',headers={'Authorization':'Bearer test'},json={'emotions':[{'type':'平穏','strength':'weak'}],'memo':'fictional'})
                self.assertEqual(result.status_code,200)
        self.assertEqual(sent.await_args.kwargs['user_id'],UID)

    async def test_public_profile_retains_existing_visibility_rules(self):
        from types import SimpleNamespace
        import api_public_profile as profile
        app=application.create_application()
        class Result:
            status_code=200
            text=''
            def __init__(self, data): self.data=data
            def json(self): return self.data
        class Client:
            def __init__(self, **kwargs): pass
            async def __aenter__(self): return self
            async def __aexit__(self, *args): pass
            async def get(self, url, **kwargs):
                if url.endswith('/profiles'):
                    return Result([{'id':UID,'display_name':'Sample','friend_code':'ABC','myprofile_code':'DEF'}])
                return Result([{'is_private_account':True,'is_friend_code_public':True}])
        with patch.object(profile,'_ensure_supabase_config'), \
             patch.object(profile,'_sb_headers',return_value={}), \
             patch.object(profile,'SUPABASE_URL','https://db.test'), \
             patch.object(profile,'httpx',SimpleNamespace(AsyncClient=Client)):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='https://test') as client:
                for path in ('/public/profile/by-share-code','/public/profile/by-friend-code'):
                    result=await client.get(path,params={'code':'ABC'})
                    self.assertEqual(result.status_code,200)
                    self.assertIsNone(result.json()['display_name'])
                    self.assertIsNone(result.json()['connect_code'])

    async def test_unconsented_logout_can_remove_only_own_push_subscription(self):
        import api_web_push as push
        app=application.create_application()
        rpc=AsyncMock(return_value={'removed':True})
        with patch.object(push,'_fetch_auth_user',AsyncMock(return_value={'id':UID})), \
             patch.object(push,'endpoint_origin',return_value='https://push.test'), \
             patch.object(push,'web_push_rpc',rpc):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='https://test') as client:
                result=await client.request('DELETE','/account/web-push/subscriptions',headers={'Authorization':'Bearer test'},json={'endpoint':'https://push.test/fake','user_id':'another-person'})
                self.assertEqual(result.status_code,200)
        self.assertEqual(rpc.await_args.args[1],{'p_owner':UID,'p_endpoint':'https://push.test/fake'})
