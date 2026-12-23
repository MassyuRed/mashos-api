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
                await initial_worker._finish(owner, {'user_id':UID})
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
            self.assertEqual(await initial_worker._finish(owner, {'user_id':UID}), 'complete')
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
        for kind in ('refresh_ranking_board_v1','refresh_friend_feed_v1','refresh_global_summary_v1'):
            self.assertEqual(scope(kind),'multi')
        self.assertEqual(scope('refresh_account_status_v1',payload={'target_user_id':'00000000-0000-0000-0000-000000000001'}),'multi')
        self.assertEqual(scope('send_fcm_push_v1'),'other')
