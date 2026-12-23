"""Retired ranking must not enqueue, execute or remain in home dispatch."""
import asyncio
import importlib.util
import os
import unittest
from unittest.mock import AsyncMock, patch

import astor_job_queue as queue
import astor_job_types as types
import astor_worker as worker
from home_gateway.command_types import HomeCommand
from home_gateway.dispatch_planner import build_dispatch_plan


class RetiredRankingTests(unittest.TestCase):
    def test_no_ranking_modules_or_worker_handlers(self):
        for module in ('astor_ranking_enqueue','astor_ranking_kernel','astor_ranking_boards','api_ranking'):
            self.assertIsNone(importlib.util.find_spec(module),module)
        self.assertFalse(hasattr(worker,'_handle_refresh_ranking_board_v1'))
        self.assertFalse(hasattr(worker,'_handle_inspect_ranking_board_v1'))
        self.assertNotIn('refresh_ranking_board_v1',types.REQUIRED_JOB_TYPES)
        self.assertNotIn('inspect_ranking_board_v1',types.REQUIRED_JOB_TYPES)

    def test_old_worker_environment_cannot_reenable_ranking(self):
        with patch.dict(os.environ,{'ASTOR_WORKER_PROFILE':'ranking'},clear=True):
            self.assertEqual(worker._resolve_worker_job_types(),['retired_ranking_disabled'])
        with patch.dict(os.environ,{'ASTOR_WORKER_JOB_TYPES':'refresh_ranking_board_v1,inspect_ranking_board_v1','ASTOR_WORKER_INCLUDE_REQUIRED_JOB_TYPES':'false'},clear=True):
            self.assertEqual(worker._resolve_worker_job_types(),['retired_ranking_disabled'])

    def test_old_producer_does_not_write_and_home_plan_omits_ranking(self):
        writes=AsyncMock()
        with patch.object(queue,'ensure_supabase_config'), patch.object(queue,'sb_post',writes), patch.object(queue,'sb_patch',writes):
            asyncio.run(queue.enqueue_job(job_key='old',job_type='refresh_ranking_board_v1',user_id='owner',payload={}))
        writes.assert_not_awaited()
        for name in ('emotion.submit','emotion.reflection.publish'):
            actions=build_dispatch_plan(HomeCommand(name=name)).actions
            self.assertFalse(any('ranking' in a.family or 'ranking' in a.action for a in actions))
            self.assertTrue(any(a.action=='emlis_ai.reply' for a in actions))

if __name__=='__main__': unittest.main()
