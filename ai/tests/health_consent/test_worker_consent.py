import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'services' / 'ai_inference'))
import initial_worker
import health_consent_guard as guard

UID='fe359b58-8a1a-4e1e-b788-e2e7e1c683f7'
class R:
    status_code=200
    def __init__(self, grant): self.grant=grant
    def json(self): return {'version':'v1','revision':1,'granted':self.grant}
class Owner:
    run_initial_job = AsyncMock(return_value={'state':'COMPLETED','current_observation':True})

class WorkerTests(unittest.IsolatedAsyncioTestCase):
    async def test_denied_never_reads_or_generates(self):
        owner=Owner(); owner.run_initial_job.reset_mock()
        with patch.object(guard,'sb_post_rpc',AsyncMock(return_value=R(False))):
            with self.assertRaises(guard.ConsentRequired):
                await initial_worker._finish(owner, {'user_id':UID,'consent_version':'v1','consent_revision':1})
        owner.run_initial_job.assert_not_awaited()
        with self.assertRaises(guard.ConsentUnavailable): await guard.require_consent()

    async def test_matching_owner_is_bound_and_reset(self):
        owner=Owner()
        async def run_initial_job(**kw):
            await guard.require_consent()
            return {'state':'COMPLETED','current_observation':True}
        owner.run_initial_job=AsyncMock(side_effect=run_initial_job)
        rpc=AsyncMock(return_value=R(True))
        with patch.object(guard,'sb_post_rpc',rpc):
            self.assertEqual(await initial_worker._finish(owner, {'user_id':UID,'consent_version':'v1','consent_revision':1}), 'complete')
            self.assertEqual(rpc.await_count,2)
            with self.assertRaises(guard.ConsentUnavailable): await guard.require_consent()

class JobScopeTests(unittest.TestCase):
    def test_personal_and_multi_user_jobs_are_not_confused(self):
        import astor_worker
        from types import SimpleNamespace
        def scope(kind, uid=UID, payload=None):
            return astor_worker._consent_job_scope(SimpleNamespace(job_type=kind,user_id=uid,payload=payload or {}))
        for kind in ('snapshot_generate_v1','analyze_emotion_structure_standard_v1','analyze_emotion_structure_deep_v1','myprofile_latest_refresh_v1'):
            self.assertEqual(scope(kind),'personal')
        for kind in ('refresh_friend_feed_v1','refresh_global_summary_v1','refresh_account_status_v1','inspect_account_status_v1'):
            self.assertEqual(scope(kind),'multi')
        self.assertEqual(scope('refresh_account_status_v1',payload={'target_user_id':'00000000-0000-0000-0000-000000000001'}),'multi')
        self.assertEqual(scope('send_fcm_push_v1'),'other')

class RevisionTests(unittest.IsolatedAsyncioTestCase):
    async def test_withdraw_regrant_invalidates_original_generation(self):
        class Response:
            status_code=200
            def json(self): return {'version':'v1','revision':3,'granted':True}
        token=guard.bind_owner(UID,version='v1',revision=1)
        try:
            with patch.object(guard,'sb_post_rpc',AsyncMock(return_value=Response())):
                with self.assertRaises(guard.ConsentRequired): await guard.require_consent()
        finally: guard.reset_owner(token)
        with self.assertRaises(guard.ConsentRequired): guard.bind_owner(UID,version=None,revision=None)

class QueueTests(unittest.IsolatedAsyncioTestCase):
    class Reply:
        status_code=200
        text=''
        def __init__(self, rows): self.rows=rows
        def json(self): return self.rows

    async def test_old_running_generation_is_not_overwritten_after_regrant(self):
        import astor_job_queue as q
        token=guard.bind_owner(UID,version='v1',revision=3)
        patches=AsyncMock(return_value=self.Reply([]))
        inserts=AsyncMock(return_value=self.Reply([]))
        with patch.object(q,'ensure_supabase_config'), patch.object(q,'sb_patch',patches), \
             patch.object(q,'sb_post',inserts), patch.object(guard,'sb_post_rpc',AsyncMock(return_value=self.Reply({'version':'v1','revision':3,'granted':True}))):
            try:
                with self.assertRaisesRegex(RuntimeError,'consent_generation_conflict'):
                    await q.enqueue_job(job_key='a',job_type='snapshot_generate_v1',user_id=UID,payload={})
            finally: guard.reset_owner(token)
        for call in patches.await_args_list[:2]:
            self.assertEqual(call.kwargs['params']['health_consent_revision'],'eq.3')
        self.assertEqual(inserts.await_args.kwargs['prefer'],'resolution=ignore-duplicates,return=representation')

    async def test_map_pending_conflicting_receipt_fails_closed(self):
        import astor_job_queue as q
        token=guard.bind_owner(UID,version='v1',revision=3)
        prior=self.Reply([{'status':'queued','updated_at':'2026-12-23T00:00:00Z','payload':{},'last_error':None,'health_consent_version':'v1','health_consent_revision':1}])
        with patch.object(q,'ensure_supabase_config'), patch.object(q,'sb_get',AsyncMock(return_value=prior)), \
             patch.object(guard,'sb_post_rpc',AsyncMock(return_value=self.Reply({'version':'v1','revision':3,'granted':True}))):
            try:
                with self.assertRaisesRegex(RuntimeError,'consent_generation_conflict'):
                    await q.enqueue_job(job_key='a',job_type='myprofile_latest_refresh_v1',user_id=UID,payload={'trigger':'map_view'})
            finally: guard.reset_owner(token)

    async def test_denial_settles_exact_nonmap_claim(self):
        import astor_job_queue as q
        job=q.AstorJob(job_key='a',job_type='snapshot_generate_v1',user_id=UID,payload={},status='running',priority=0,run_after=None,attempts=1,max_attempts=8,worker_id='worker',updated_at='time',started_at='start')
        write=AsyncMock(return_value=self.Reply([{'job_key':'a'}]))
        with patch.object(q,'sb_patch',write): await q.mark_consent_denied(job,worker_id='worker')
        params=write.await_args.kwargs['params']
        self.assertEqual((params['user_id'],params['updated_at'],params['attempts']),('eq.'+UID,'eq.time','eq.1'))

class ClaimReceiptTests(unittest.IsolatedAsyncioTestCase):
    async def test_initial_claim_requires_revision_and_passes_it_to_guard(self):
        import emlis_thread_config, emlis_cloud_transport
        from cocolon_meaning_experience_engine.natural_reply import PROFILE
        from types import SimpleNamespace
        uid='00000000-0000-0000-0000-000000000011'
        values={'user_id':UID,'input_id':uid,'lease_token':uid,'expected_attempt_id':None,
                'consent_version':'v1','consent_revision':1}
        owner=SimpleNamespace(enforce_application_policy=True,paid_question_policy=True,response_profile=PROFILE,
                              natural_reply_source=lambda *x: None,store=object())
        with patch.object(emlis_thread_config,'application_mode',return_value='active'), \
             patch.object(emlis_cloud_transport,'take',AsyncMock(side_effect=[values,{k:v for k,v in values.items() if k!='consent_revision'}])):
            self.assertEqual(await initial_worker._claim(owner),values)
            self.assertEqual(await initial_worker._claim(owner),'invalid')

class OutboundRevisionTests(unittest.IsolatedAsyncioTestCase):
    async def test_old_worker_receipt_cannot_send_after_regrant(self):
        import api_deep_insight as deep
        class Reply:
            status_code=200
            def json(self): return {'version':'v1','revision':3,'granted':True}
        network=AsyncMock(); network.stream=unittest.mock.MagicMock()
        network.__aenter__.return_value=network
        token=guard.bind_owner(UID,'v1',1)
        try:
            with patch.object(guard,'sb_post_rpc',AsyncMock(return_value=Reply())), \
                 patch.object(deep,'natural_reply_provider_settings',return_value={'endpoint':'https://model.example/v1/chat/completions','model':'test','api_key':'test'}), \
                 patch.object(deep.httpx,'AsyncClient',return_value=network):
                with self.assertRaises(guard.ConsentRequired):
                    await deep._generate_candidate('system',{'text':'fiction'})
        finally: guard.reset_owner(token)
        network.stream.assert_not_called()

class EffectRevisionTests(unittest.IsolatedAsyncioTestCase):
    async def test_effect_rechecks_original_revision_before_downstream_work(self):
        import emlis_cloud_transport as transport
        class Stop:
            def is_set(self): return False
        class Reply:
            status_code=200
            def json(self): return {'version':'v1','revision':3,'granted':True}
        task={'owner_id':UID,'consent_version':'v1','consent_revision':1,'material':{'user_id':UID}}
        run=AsyncMock()
        with patch.object(transport,'take',AsyncMock(return_value=task)), \
             patch.object(transport,'_process_effect_task',run), \
             patch.object(guard,'sb_post_rpc',AsyncMock(return_value=Reply())):
            with self.assertRaises(guard.ConsentRequired): await transport.process_effect(object(),Stop())
        run.assert_not_awaited()

    async def test_effect_passes_original_token_and_receipt_without_cross_owner(self):
        import emlis_cloud_transport as transport
        class Stop:
            def is_set(self): return False
        class Reply:
            status_code=200
            def json(self): return {'version':'v1','revision':2,'granted':True}
        token='00000000-0000-0000-0000-000000000044'
        task={'owner_id':UID,'consent_version':'v1','consent_revision':2,'material':{'user_id':UID},
              'p_kind':'map','p_input_id':'00000000-0000-0000-0000-000000000055','p_token':token}
        run=AsyncMock(return_value='queued')
        with patch.object(transport,'take',AsyncMock(return_value=task)), \
             patch.object(transport,'_process_effect_task',run), \
             patch.object(guard,'sb_post_rpc',AsyncMock(return_value=Reply())):
            self.assertEqual(await transport.process_effect(object(),Stop()),'queued')
        self.assertEqual(run.await_args.args[1]['p_token'],token)
        self.assertEqual(run.await_args.args[1]['consent_revision'],2)
        task['material']['user_id']='00000000-0000-0000-0000-000000000099'
        run.reset_mock()
        with patch.object(transport,'take',AsyncMock(return_value=task)), \
             patch.object(transport,'_process_effect_task',run):
            with self.assertRaisesRegex(ValueError,'effect owner mismatch'):
                await transport.process_effect(object(),Stop())
        run.assert_not_awaited()

class RetiredRankingTests(unittest.IsolatedAsyncioTestCase):
    async def test_old_effect_is_settled_without_creating_ranking(self):
        import emlis_cloud_transport as t
        store=type('Store',(),{})(); store._rpc=AsyncMock(return_value=True)
        task={'material':{'user_id':UID},'p_kind':'ranking','p_input_id':'input','p_token':'token'}
        self.assertEqual(await t._process_effect_task(store,task),'skipped')
        self.assertEqual(store._rpc.await_args.args,('emlis_cloud_skip_aggregate',{'p_input_id':'input','p_token':'token','p_kind':'ranking'}))

    def test_old_worker_profiles_cannot_schedule_ranking(self):
        import os, astor_worker as worker, astor_job_types as types
        with patch.dict(os.environ,{'ASTOR_WORKER_PROFILE':'ranking'},clear=True):
            self.assertEqual(worker._resolve_worker_job_types(),['retired_ranking_disabled'])
        with patch.dict(os.environ,{'ASTOR_WORKER_JOB_TYPES':'refresh_ranking_board_v1,inspect_ranking_board_v1','ASTOR_WORKER_INCLUDE_REQUIRED_JOB_TYPES':'false'},clear=True):
            self.assertEqual(worker._resolve_worker_job_types(),['retired_ranking_disabled'])
        self.assertNotIn('refresh_ranking_board_v1',types.REQUIRED_JOB_TYPES)
        self.assertNotIn('inspect_ranking_board_v1',types.REQUIRED_JOB_TYPES)
        self.assertFalse(hasattr(worker,'_handle_refresh_ranking_board_v1'))

    async def test_legacy_ranking_producer_never_writes_a_job(self):
        import astor_job_queue as q
        writes=AsyncMock()
        with patch.object(q,'ensure_supabase_config'), patch.object(q,'sb_patch',writes), patch.object(q,'sb_post',writes):
            self.assertIsNone(await q.enqueue_job(job_key='old',job_type='refresh_ranking_board_v1',user_id=UID,payload={}))
        writes.assert_not_awaited()

    def test_home_plan_does_not_create_ranking_actions(self):
        from home_gateway.command_types import HomeCommand
        from home_gateway.dispatch_planner import build_dispatch_plan
        for command in ('emotion.submit','emotion.reflection.publish'):
            plan=build_dispatch_plan(HomeCommand(name=command))
            self.assertFalse(any('ranking' in action.family or 'ranking' in action.action for action in plan.actions))
            self.assertTrue(any(action.action=='emlis_ai.reply' for action in plan.actions))
