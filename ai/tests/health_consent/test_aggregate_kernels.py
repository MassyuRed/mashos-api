"""Offline aggregate routing checks; fixtures only, no real requests."""
import unittest
from unittest.mock import AsyncMock, patch
import astor_emotion_log_feed_kernel as feed
import astor_global_summary_kernel as summary
import astor_account_status_kernel as account
import health_consent_guard as consent

UID = '00000000-0000-4000-8000-000000000001'
OTHER = '00000000-0000-4000-8000-000000000002'

class Response:
    def __init__(self, data=None, status=200): self.data,self.status_code=data,status
    def json(self): return self.data

class AggregateRouting(unittest.IsolatedAsyncioTestCase):
    async def test_friend_kernel_uses_consented_rpc_and_preserves_shape(self):
        row={'id':'1','viewer_user_id':UID,'owner_user_id':OTHER,'owner_name':'fixture','items':[], 'created_at':'2026-12-23T00:00:00Z'}
        with patch.object(feed, '_query_rows', AsyncMock(return_value=[row])) as rpc:
            result=await feed._fetch_friend_feed_rows(UID,limit=20)
        rpc.assert_awaited_once_with('emlis_consent_emotion_feed', {'p_viewer_user_id':UID,'p_limit':20})
        self.assertEqual(result[0]['owner_user_id'],OTHER)

    async def test_global_never_falls_back_or_synthesizes_zero_on_failure(self):
        with patch.object(summary, '_refresh_legacy_global_summary_row', AsyncMock(return_value=None)), \
             patch.object(summary, '_fetch_legacy_global_summary_row', AsyncMock()) as legacy:
            with self.assertRaises(RuntimeError):
                await summary.generate_global_summary_payload('2026-12-23', prefer_refresh=False, fallback_to_table=True, allow_empty=True)
            legacy.assert_not_awaited()

    async def test_global_refresh_calls_consented_rpc(self):
        with patch.object(summary, 'ensure_supabase_config'), \
             patch.object(summary, 'sb_post_rpc', AsyncMock(return_value=Response({'activity_date':'2026-12-23'}))) as rpc:
            await summary._refresh_legacy_global_summary_row('2026-12-23', timezone_name='UTC')
        rpc.assert_awaited_once_with('emlis_consent_daily_activity', {'p_activity_date':'2026-12-23','p_tz':'UTC'}, timeout=8.0)

    async def test_account_rechecks_before_separate_piece_count(self):
        with patch.object(account, '_rpc_account_status_row', AsyncMock(return_value={'user_id':UID})), \
             patch.object(consent, 'require_consent', AsyncMock(side_effect=consent.ConsentRequired)), \
             patch.object(account, 'count_piece_generated_total_for_owner', AsyncMock()) as piece:
            with self.assertRaises(consent.ConsentRequired): await account.generate_account_status_summary(UID)
            piece.assert_not_awaited()

if __name__ == '__main__': unittest.main()
