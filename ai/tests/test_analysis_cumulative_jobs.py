"""Existing input/worker/cron callers must not write the withdrawn period map."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import os
import unittest
from unittest.mock import AsyncMock, patch
from uuid import UUID

import analysis_cumulative_service as cumulative
import astor_self_structure_report as refresher
import api_emotion_submit as submit
import api_cron_distribution as cron
import astor_worker as worker
import astor_job_queue as queue
import fcm_push_queue as push_queue
import health_consent_guard as consent

OWNER = '00000000-0000-0000-0000-000000000001'


def _owner_consent(test):
    import httpx

    async def receipt(name, args, **kwargs):
        test.assertEqual((name, args), ('emlis_server_health_consent', {'p_user_id': OWNER}))
        return httpx.Response(200, json=dict(version='test-only', revision=1, granted=True))

    test.enterContext(patch.object(consent, 'sb_post_rpc', receipt))
    test.addCleanup(consent.reset_owner, consent.bind_owner(OWNER, 'test-only', 1))


def response(visible=True, tier='plus'):
    return dict(status='ok', has_visible_content=visible, refreshed=visible,
        report_id='00000000-0000-0000-0000-000000000101' if visible else None,
        generated_at='2026-11-01T00:00:00Z', content_text='PRIVATE_SYNTHETIC_MAP',
        meta={'private_test_marker':'PRIVATE_SYNTHETIC_MAP'}, history_saved=visible, map_subscription_tier=tier)


class CumulativeJobTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, COCOLON_ANALYSIS_OBSERVED_MODE='development'))

    async def test_existing_latest_refresher_uses_cumulative_and_never_logs_body(self):
        engine = AsyncMock(return_value=response())
        with patch.object(cumulative, 'ensure_map', engine), \
                patch.object(refresher, 'build_myprofile_monthly_report', side_effect=AssertionError('legacy builder')):
            result = await refresher.refresh_myprofile_latest_report(user_id=OWNER)
        self.assertEqual(result['period'], 'all')
        self.assertNotIn('PRIVATE_SYNTHETIC_MAP', str(result))
        engine.assert_awaited_once_with(OWNER, force=False, paid_only=True)

    async def test_input_queue_failure_fallback_uses_same_cumulative_owner(self):
        engine = AsyncMock(return_value=response())
        with patch.object(cumulative, 'ensure_map', engine), patch.object(submit, 'MYPROFILE_LATEST_AUTO_REFRESH_ENABLED', True), \
                patch.object(submit, '_fetch_myprofile_latest_generated_at', side_effect=AssertionError('legacy throttle')):
            await submit._auto_refresh_myprofile_latest_report(OWNER)
        engine.assert_awaited_once_with(OWNER, paid_only=True)

    async def test_monthly_cron_captures_for_paid_without_old_table_notifications(self):
        engine = AsyncMock(return_value=dict(response(), refreshed=False))
        with patch.object(cumulative, 'capture_saved_monthly_map', engine), \
                patch.object(cron, '_select_monthly_report_mode', side_effect=AssertionError('old paid gate')), \
                patch.object(cron, '_enqueue_report_distribution_candidate', side_effect=AssertionError('wrong table notification')):
            results, errors = await cron._run_myprofile_monthly_for_users(user_ids=[OWNER],
                now_utc=datetime.now(timezone.utc), force=True, dry_run=False, period='28d', include_secret=True)
        self.assertEqual(errors, [])
        self.assertEqual(results[0]['status'], 'exists')
        self.assertNotIn('PRIVATE_SYNTHETIC_MAP', str(results))
        engine.assert_awaited_once_with(OWNER, ensure=True)

    async def test_monthly_cron_skips_free_even_in_dry_run(self):
        engine = AsyncMock(return_value=response(False, tier='free'))
        with patch.object(cumulative, 'capture_saved_monthly_map', engine):
            results, errors = await cron._run_myprofile_monthly_for_users(user_ids=[OWNER],
                now_utc=datetime.now(timezone.utc), force=True, dry_run=True, period='28d', include_secret=True)
        self.assertEqual(errors, [])
        self.assertEqual(results, [{'user_id': OWNER, 'status': 'skipped', 'dry_run': True}])

    async def test_monthly_dry_run_never_generates_or_captures(self):
        engine = AsyncMock(return_value=response(False))
        with patch.object(cumulative, 'capture_saved_monthly_map', engine):
            results, errors = await cron._run_myprofile_monthly_for_users(user_ids=[OWNER],
                now_utc=datetime.now(timezone.utc), force=True, dry_run=True, period='28d', include_secret=True)
        engine.assert_awaited_once_with(OWNER, ensure=False)
        self.assertTrue(results[0]['dry_run'])

    async def test_monthly_without_a_saved_map_never_builds_or_reads_sources(self):
        latest = {'items': [], 'subscription_tier': 'plus'}
        with patch.object(cumulative, 'read_maps', AsyncMock(return_value=latest)) as read, \
                patch.object(cumulative, '_rpc', AsyncMock(return_value=0)) as capture, \
                patch.object(cumulative, 'build_cumulative_map', side_effect=AssertionError('unexpected generation')):
            result = await cumulative.capture_saved_monthly_map(OWNER)
        self.assertFalse(result['history_saved'])
        self.assertFalse(result['has_visible_content'])
        self.assertEqual(read.await_count, 2)
        self.assertTrue(all(call.kwargs['history'] and call.kwargs['month'] for call in read.await_args_list))
        capture.assert_awaited_once_with('analysis_cumulative_capture_saved_month', {'p_user_id': OWNER})

    async def test_monthly_captures_the_same_saved_map_even_if_legacy_category(self):
        existing = dict(id=response()['report_id'], title='わたしマップ', generated_at='2026-11-01T00:00:00+00:00',
            period_start='2026-10-01T00:00:00+00:00', period_end='2026-11-01T00:00:00+00:00',
            content_text='保存済みの本文', content_json={
                'map_context': {},
                'watashiMap': {'wire_kind': 'watashi.map.v2', 'nodes': [{'visible_label': '以前の形式'}]},
            })
        month = datetime.now(timezone(timedelta(hours=9))).date().replace(day=1).isoformat()
        captured = dict(existing, snapshot_month=month, captured_at='2026-11-01T00:00:00+00:00')
        empty = {'items': [], 'subscription_tier': 'plus'}
        read = AsyncMock(side_effect=[empty, dict(empty, items=[captured])])
        rpc = AsyncMock(return_value=1)
        with patch.object(cumulative, 'read_maps', read), patch.object(cumulative, '_rpc', rpc), \
                patch.object(cumulative, 'build_cumulative_map', side_effect=AssertionError('unexpected generation')):
            result = await cumulative.capture_saved_monthly_map(OWNER)
        self.assertTrue(result['history_saved'])
        self.assertFalse(result['refreshed'])
        self.assertEqual(result['report_id'], existing['id'])
        self.assertEqual(result['content_text'], existing['content_text'])
        rpc.assert_awaited_once_with('analysis_cumulative_capture_saved_month', {'p_user_id': OWNER})

    async def test_daily_rollover_captures_month_before_active_user_fanout(self):
        import app as application

        class MonthBoundary(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 11, 30, 15, tzinfo=timezone.utc)

        capture = AsyncMock(return_value=201)

        async def active_users():
            capture.assert_awaited_once_with('analysis_cumulative_capture_saved_month', {})
            return []

        with patch.object(application, 'datetime', MonthBoundary), \
                patch.object(application, '_fetch_active_user_ids', active_users), \
                patch.object(cumulative, '_rpc', capture):
            result = await application._run_rollover_once()
        self.assertEqual(result['self_structure_monthly'], {'due': True, 'status': 'ok', 'captured': 201})
        self.assertEqual(result['active_users'], 0)

    async def test_queued_old_standard_and_deep_do_not_restart_old_chain(self):
        for handler in (worker._handle_analyze_self_structure_standard_v1, worker._handle_analyze_self_structure_deep_v1):
            with self.subTest(handler=handler.__name__), \
                    patch.object(worker, 'refresh_myprofile_latest_report', AsyncMock(return_value={'status':'ok'})) as refresh, \
                    patch.object(worker, '_fetch_latest_internal_snapshot_row', side_effect=AssertionError('old source')):
                result = await handler(user_id=OWNER, payload={'scope':'global'})
                self.assertEqual(result['scope'], 'cumulative')
                refresh.assert_awaited_once()

    async def test_shared_monthly_refresher_exposes_saved_identity_not_a_backfill(self):
        with patch.object(cumulative, 'capture_saved_monthly_map', AsyncMock(return_value=response())) as engine, \
                patch.object(refresher, 'build_myprofile_monthly_report', side_effect=AssertionError('legacy builder')):
            result = await refresher.refresh_myprofile_monthly_report(user_id=OWNER, period_override='28d')
        self.assertEqual(result['source_profile'], 'cumulative.v1')
        self.assertTrue(result['history_saved'])
        engine.assert_awaited_once_with(OWNER)


class QueueLifecycleTests(unittest.IsolatedAsyncioTestCase):
    """Exercise coalescing and completion through the existing HTTP boundary."""

    def setUp(self):
        _owner_consent(self)
        self.row = dict(job_key='myprofile_latest_refresh:' + OWNER,
            job_type='myprofile_latest_refresh_v1', user_id=OWNER,
            health_consent_version='test-only', health_consent_revision=1,
            payload={}, status='queued', priority=50, attempts=0,
            max_attempts=8, updated_at='2026-11-08T00:00:00Z')
        self.enterContext(patch.object(queue, 'ensure_supabase_config'))
        self.enterContext(patch.object(queue, 'sb_patch', self._patch))
        self.enterContext(patch.object(queue, 'sb_post', self._post))
        class Clock(datetime):
            ticks = 0

            @classmethod
            def now(cls, tz=None):
                cls.ticks += 1
                return datetime(2026, 11, 8, tzinfo=timezone.utc) + timedelta(microseconds=100000 * cls.ticks)
        self.enterContext(patch.object(queue, 'datetime', Clock))

    async def _patch(self, path, *, json, params, **kwargs):
        import httpx
        def matches(key, condition):
            actual = self.row.get(key)
            if condition.startswith('eq.'):
                expected = condition[3:]
                if key == 'updated_at':
                    return queue._parse_iso_z(actual) == queue._parse_iso_z(expected)
                return str(actual) == expected
            if condition.startswith('neq.'):
                return str(actual) != condition[4:]
            if condition.startswith('in.('):
                return str(actual) in [x.strip('"') for x in condition[4:-1].split(',')]
            raise AssertionError('unexpected queue filter: ' + condition)
        matched = all(matches(key, value) for key, value in params.items())
        if matched:
            self.row.update(deepcopy(json))
        return httpx.Response(200, json=[deepcopy(self.row)] if matched else [])

    async def _post(self, *args, **kwargs):
        raise AssertionError('an existing job must be updated, not inserted')

    async def _enqueue(self):
        await queue.enqueue_job(job_key=self.row['job_key'], job_type=self.row['job_type'],
            user_id=OWNER, payload={'requested_at': 'new-input'}, debounce_seconds=20)

    async def test_new_generation_after_done_or_failed_has_a_fresh_retry_budget(self):
        for status in ('done', 'failed'):
            with self.subTest(status=status):
                self.row.update(status=status, attempts=8)
                await self._enqueue()
                self.assertEqual(self.row['status'], 'queued')
                self.assertEqual(self.row['attempts'], 0)
                claimed = await queue.claim_job(job_key=self.row['job_key'], worker_id='synthetic-worker',
                    attempts=self.row['attempts'])
                self.assertEqual(claimed.attempts, 1)

    async def test_coalesced_queued_and_running_jobs_keep_the_current_retry_budget(self):
        self.row['attempts'] = 3
        await self._enqueue()
        self.assertEqual(self.row['attempts'], 3)
        claimed = await queue.claim_job(job_key=self.row['job_key'], worker_id='synthetic-worker', attempts=3)
        await self._enqueue()
        self.assertEqual(self.row['status'], 'running')
        self.assertEqual(self.row['attempts'], 4)
        await queue.requeue(job_key=claimed.job_key, worker_id=claimed.worker_id,
            error='synthetic-temporary-failure', delay_seconds=10)
        self.assertEqual(self.row['attempts'], 4)
        self.assertGreater(queue._parse_iso_z(self.row['run_after']), queue._parse_iso_z(self.row['updated_at']))

    async def test_input_in_the_claim_second_cannot_be_marked_done_as_unchanged(self):
        claimed = await queue.claim_job(job_key=self.row['job_key'], worker_id='synthetic-worker', attempts=0)
        await self._enqueue()
        self.assertEqual(self.row['payload'], {'requested_at': 'new-input'})
        done = await queue.mark_done_if_unchanged(job_key=claimed.job_key,
            worker_id=claimed.worker_id, expected_updated_at=claimed.updated_at)
        self.assertFalse(done)
        self.assertEqual(self.row['status'], 'running')
        self.assertEqual(self.row['attempts'], 1)

    async def _read_material_job(self, path, *, params, **kwargs):
        import httpx
        self.assertEqual(params['user_id'], f'eq.{OWNER}')
        self.assertEqual(params['job_type'], 'eq.myprofile_latest_refresh_v1')
        fields = ('status', 'updated_at', 'payload', 'last_error', 'health_consent_version', 'health_consent_revision')
        self.assertEqual(params['select'], ','.join(fields))
        return httpx.Response(200, json=[{field: self.row.get(field) for field in fields}]
            if self.row else [])

    async def _enqueue_material_change(self, trigger):
        await queue.enqueue_job(job_key='myprofile_latest_refresh:' + OWNER,
            job_type='myprofile_latest_refresh_v1', user_id=OWNER,
            payload={'trigger': trigger, 'force': False, 'requested_at': 'new-material'},
            debounce_seconds=20, priority=50)

    async def test_material_change_preserves_queued_manual_force_and_retry_budget(self):
        self.row.update(payload={'trigger': 'manual', 'force': True, 'requested_at': 'manual-requested'},
            attempts=2, run_after='2026-11-08T00:00:05Z')
        before = deepcopy(self.row)
        with patch.object(queue, 'sb_get', self._read_material_job):
            for trigger in ('emlis_answer', 'emotion_history_delete', 'emotion_submit'):
                await self._enqueue_material_change(trigger)
                self.assertEqual(self.row, before)

    async def test_simultaneous_map_view_cannot_replace_newer_queued_or_running_update(self):
        for status in ('queued', 'running'):
            with self.subTest(status=status):
                self.row.update(status=status, payload={'trigger':'manual','force':True}, attempts=4,
                                last_error='analysis_model_rate_limited' if status == 'queued' else None,
                                run_after='2026-11-08T00:03:00Z')
                before = deepcopy(self.row)
                with patch.object(queue, 'sb_get', self._read_material_job):
                    await self._enqueue_material_change('map_view')
                self.assertEqual(self.row, before)

    async def test_recovered_paid_map_view_requeues_once_with_a_fresh_budget(self):
        self.row.update(status='failed', attempts=8, last_error=cumulative.NO_ACCEPTED_MAP_STRUCTURE,
                        finished_at='2026-11-07T23:59:30Z')
        with patch.object(queue, 'sb_get', self._read_material_job):
            await self._enqueue_material_change('map_view')
            self.assertEqual((self.row['status'], self.row['attempts'], self.row['last_error']),
                             ('queued', 0, None))
            self.assertFalse(self.row['payload']['force'])
            before = deepcopy(self.row)
            await self._enqueue_material_change('map_view')
            self.assertEqual(self.row, before)

    async def test_saved_input_preserves_pending_provider_cooldown(self):
        self.row.update(payload={'trigger': 'map_view', 'force': False, 'requested_at': 'existing-request'},
            attempts=2, run_after='2026-11-08T00:03:00Z', last_error='analysis_model_rate_limited')
        before = deepcopy(self.row)
        with patch.object(queue, 'sb_get', self._read_material_job):
            await self._enqueue_material_change('emotion_submit')
        self.assertEqual(self.row, before)

    async def test_manual_retry_joins_pending_provider_cooldown(self):
        self.row.update(payload={'trigger': 'map_view', 'force': False, 'requested_at': 'existing-request'},
            attempts=2, run_after='2026-11-08T00:03:00Z', last_error='analysis_model_rate_limited')
        before = deepcopy(self.row)
        with patch.object(queue, 'sb_get', self._read_material_job):
            await queue.enqueue_job(job_key=self.row['job_key'], job_type=self.row['job_type'], user_id=OWNER,
                payload={'trigger': 'manual', 'force': True}, debounce_seconds=20, priority=50)
        self.assertEqual(self.row, before)

    async def test_manual_retry_cannot_preempt_cooldown_concurrently_scheduled_by_the_worker(self):
        self.row.update(status='running', attempts=2)
        deferred = dict(self.row, status='queued', last_error='analysis_model_rate_limited',
                        updated_at='2026-11-08T00:00:01Z', run_after='2026-11-08T00:03:01Z')

        async def settle_before_patch(path, *, json, params, **kwargs):
            self.row = deepcopy(deferred)
            return await self._patch(path, json=json, params=params, **kwargs)

        with (patch.object(queue, 'sb_get', self._read_material_job),
              patch.object(queue, 'sb_patch', settle_before_patch)):
            await queue.enqueue_job(job_key=self.row['job_key'], job_type=self.row['job_type'], user_id=OWNER,
                payload={'trigger': 'manual', 'force': True}, debounce_seconds=20, priority=50)
        self.assertEqual(self.row, deferred)

    async def test_manual_retry_still_forces_an_ordinary_queued_job(self):
        self.row.update(payload={'trigger': 'map_view', 'force': False}, run_after='2026-11-08T00:00:05Z')
        force = {'trigger': 'manual', 'force': True}
        with patch.object(queue, 'sb_get', self._read_material_job):
            await queue.enqueue_job(job_key=self.row['job_key'], job_type=self.row['job_type'], user_id=OWNER,
                payload=force, debounce_seconds=20, priority=50)
        self.assertEqual(self.row['payload'], force)
        self.assertEqual(self.row['status'], 'queued')
        self.assertEqual(self.row['attempts'], 0)

    async def test_saved_input_extends_an_ordinary_queued_job_debounce(self):
        self.row.update(payload={'trigger': 'emotion_submit', 'force': False, 'requested_at': 'first-input'},
            attempts=1, run_after='2026-11-08T00:00:05Z')
        original_deadline = queue._parse_iso_z(self.row['run_after'])
        with patch.object(queue, 'sb_get', self._read_material_job):
            await self._enqueue_material_change('emotion_submit')
        deadline = queue._parse_iso_z(self.row['run_after'])
        self.assertGreater(deadline, original_deadline)
        self.assertEqual((deadline - queue._parse_iso_z(self.row['updated_at'])).total_seconds(), 20)
        self.assertEqual(self.row['payload']['requested_at'], 'new-material')
        self.assertEqual((self.row['status'], self.row['attempts']), ('queued', 1))

    async def test_material_change_dirties_running_manual_without_replacing_its_request(self):
        self.row.update(payload={'trigger': 'manual', 'force': True, 'requested_at': 'manual-requested'}, attempts=2)
        claim = await queue.claim_job(job_key=self.row['job_key'], worker_id='synthetic-worker', attempts=2)
        before = deepcopy(self.row)
        with patch.object(queue, 'sb_get', self._read_material_job):
            await self._enqueue_material_change('emlis_answer')
        self.assertGreater(queue._parse_iso_z(self.row['updated_at']), queue._parse_iso_z(before['updated_at']))
        self.assertEqual(self.row, dict(before, updated_at=self.row['updated_at'], last_error='map_updated_while_running'))
        self.assertFalse(await queue.mark_done_if_unchanged(job_key=claim.job_key,
            worker_id=claim.worker_id, expected_updated_at=claim.updated_at))

    async def test_material_change_rechecks_a_terminal_row_concurrently_replaced_by_manual(self):
        self.row.update(status='done', attempts=4)
        manual = dict(self.row, status='queued', updated_at='2026-11-08T00:00:05Z',
            payload={'trigger': 'manual', 'force': True, 'requested_at': 'newer-manual'})

        async def replace_then_patch(path, *, json, params, **kwargs):
            self.row = deepcopy(manual)
            return await self._patch(path, json=json, params=params, **kwargs)

        with (patch.object(queue, 'sb_get', self._read_material_job),
                patch.object(queue, 'sb_patch', replace_then_patch)):
            await self._enqueue_material_change('emlis_answer')
        self.assertEqual(self.row, manual)

    async def test_material_change_insert_collision_does_not_merge_into_new_manual(self):
        manual = dict(self.row, payload={'trigger': 'manual', 'force': True})
        self.row = None

        async def insert_manual_first(path, *, json, params, prefer, **kwargs):
            import httpx
            self.assertEqual(prefer, 'resolution=ignore-duplicates,return=representation')
            self.assertEqual(params, {'on_conflict': 'job_key'})
            self.row = deepcopy(manual)
            return httpx.Response(201, json=[])

        with (patch.object(queue, 'sb_get', self._read_material_job),
                patch.object(queue, 'sb_post', insert_manual_first)):
            await self._enqueue_material_change('emotion_history_delete')
        self.assertEqual(self.row, manual)

    async def test_material_change_replaces_only_a_terminal_attempt(self):
        self.row.update(status='failed', attempts=8, worker_id='old-worker', started_at='old-start',
            finished_at='old-finish', last_error='old-failure', payload={'trigger': 'manual', 'force': True})
        with patch.object(queue, 'sb_get', self._read_material_job):
            await self._enqueue_material_change('emlis_answer')
        self.assertEqual(self.row['status'], 'queued')
        self.assertEqual(self.row['attempts'], 0)
        self.assertEqual(self.row['payload'], {'trigger': 'emlis_answer', 'force': False, 'requested_at': 'new-material'})
        self.assertTrue(all(self.row[key] is None for key in ('worker_id', 'started_at', 'finished_at', 'last_error')))


class CompletionPushReservationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.rows = {}
        self.enterContext(patch.object(push_queue, 'ensure_supabase_config'))
        self.enterContext(patch.object(push_queue, 'sb_post', self._insert))
        self.normal_enqueue = self.enterContext(patch.object(push_queue, 'enqueue_job', AsyncMock()))

    async def _insert(self, path, *, params, json, prefer, **kwargs):
        import httpx
        self.assertEqual(path, '/rest/v1/' + queue.JOBS_TABLE)
        self.assertEqual(params, {'on_conflict': 'job_key'})
        self.assertEqual(prefer, 'resolution=ignore-duplicates,return=representation')
        key = json['job_key']
        if key in self.rows:
            return httpx.Response(201, json=[])
        self.rows[key] = deepcopy(json)
        return httpx.Response(201, json=[deepcopy(json)])

    async def _reserve(self, **changes):
        options = dict(user_id=OWNER, title='Emlis', body='わたしマップが更新されました',
            data={'type': 'watashi_map_updated', 'report_id': 'synthetic-map'},
            event_type='watashi_map_updated', job_key_prefix='synthetic-map',
            only_if_absent=True)
        options.update(changes)
        return await push_queue.enqueue_single_user_push_notification(**options)

    async def test_new_completion_is_reserved_once_without_device_tokens(self):
        self.assertEqual(await self._reserve(), 1)
        self.assertEqual(await self._reserve(), 0)
        self.assertEqual(len(self.rows), 1)
        payload = next(iter(self.rows.values()))['payload']
        self.assertEqual(payload['recipient_user_ids'], [OWNER])
        self.assertNotIn('tokens', payload)
        self.normal_enqueue.assert_not_awaited()

    async def test_duplicate_completion_preserves_queued_running_and_terminal_jobs(self):
        await self._reserve()
        key = next(iter(self.rows))
        for status in ('queued', 'running', 'done', 'failed'):
            with self.subTest(status=status):
                self.rows[key].update(status=status, attempts=5, last_error='prior-generation')
                before = deepcopy(self.rows[key])
                self.assertEqual(await self._reserve(), 0)
                self.assertEqual(self.rows[key], before)

    async def test_concurrent_completion_reservations_insert_only_one_job(self):
        import asyncio
        self.assertEqual(sorted(await asyncio.gather(self._reserve(), self._reserve())), [0, 1])
        self.assertEqual(len(self.rows), 1)

    async def test_normal_notifications_keep_existing_enqueue_behavior(self):
        self.assertEqual(await self._reserve(only_if_absent=False), 1)
        self.normal_enqueue.assert_awaited_once()
        self.assertEqual(self.rows, {})

    async def test_insert_failure_is_not_reported_as_a_reservation(self):
        import httpx
        with patch.object(push_queue, 'sb_post', AsyncMock(return_value=httpx.Response(503, json={}))):
            with self.assertRaisesRegex(RuntimeError, 'push_once_insert_failed:503'):
                await self._reserve()


class CumulativeCompletionNotificationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from test_analysis_cumulative import source_snapshot
        self.snapshot = source_snapshot(1)
        self.artifact, self.coverage = cumulative.build_cumulative_map(OWNER, self.snapshot)
        self.rid = str(UUID(self.artifact.artifact_id[9:]))
        self.row = dict(id=self.rid, source_profile='cumulative.v1', report_mode='standard',
            title='わたしマップ', period_start=self.snapshot['period_start'],
            period_end=self.snapshot['period_end'], generated_at=self.snapshot['period_end'],
            snapshot_month=None, captured_at=None,
            content_text=self.artifact.safe_text_projection(authenticated_owner_scope=OWNER)['text'],
            content_json=dict(report_mode='standard',
                watashiMap=self.artifact.safe_projection(authenticated_owner_scope=OWNER),
                map_context=self.coverage))
        self.enterContext(patch.object(cumulative, 'observed_mode', return_value='development'))
        self.enterContext(patch.object(cumulative, 'build_cumulative_map', return_value=(self.artifact, self.coverage)))
        self.reserve = self.enterContext(patch.object(push_queue, 'enqueue_single_user_push_notification', AsyncMock(return_value=1)))

    async def _new_map(self, *, rows=None, rpc=None):
        rows = rows if rows is not None else [{'items': []}, {'items': [self.row]}]
        rpc = rpc if rpc is not None else [self.snapshot, self.rid]
        with patch.object(cumulative, 'read_maps', AsyncMock(side_effect=rows)), \
                patch.object(cumulative, '_rpc', AsyncMock(side_effect=rpc)):
            return await cumulative._ensure_map(OWNER)

    async def test_new_saved_map_reserves_fixed_private_owner_notification(self):
        result = await self._new_map()
        self.assertTrue(result['refreshed'])
        self.reserve.assert_awaited_once()
        options = self.reserve.await_args.kwargs
        self.assertEqual(options['user_id'], OWNER)
        self.assertEqual(options['title'], 'Emlis')
        self.assertEqual(options['body'], 'わたしマップが更新されました')
        self.assertEqual(options['event_type'], 'watashi_map_updated')
        self.assertEqual(options['priority'], 60)
        self.assertTrue(options['only_if_absent'])
        self.assertEqual(options['data'], dict(type='watashi_map_updated', target='watashi_map', screen='Analysis',
            user_id=OWNER, report_id=self.rid,
            version_key=self.row['content_json']['watashiMap']['projection_of']))
        self.assertNotIn(self.row['content_text'], str(options))
        self.assertNotIn(self.snapshot['members'][0]['original']['memo'], str(options))

    async def test_read_and_reused_current_do_not_reserve_another_completion(self):
        result = await self._new_map(rows=[{'items': [self.row]}, {'items': [self.row]}])
        self.assertFalse(result['refreshed'])
        with patch.object(cumulative, 'read_maps', AsyncMock(return_value={'items': [self.row]})):
            result = await cumulative._ensure_map(OWNER, ensure=False)
        self.assertFalse(result['refreshed'])
        self.reserve.assert_not_awaited()

    async def test_commit_failure_and_guard_rejection_never_notify_success(self):
        from fastapi import HTTPException
        for rpc, rows in (([self.snapshot, HTTPException(503, 'synthetic_commit_failure')], [{'items': []}]),
                          ([self.snapshot, self.rid], [{'items': []}, {'items': []}])):
            with self.subTest(rpc=rpc):
                with self.assertRaises(HTTPException):
                    await self._new_map(rpc=rpc, rows=rows)
                self.reserve.assert_not_awaited()

    async def test_concurrent_commit_reuse_does_not_claim_the_other_artifact_is_new(self):
        from uuid import UUID
        other = deepcopy(self.row)
        other['id'] = str(UUID(int=999))
        await self._new_map(rpc=[self.snapshot, other['id']], rows=[{'items': []}, {'items': [other]}])
        self.reserve.assert_not_awaited()

    async def test_no_artifact_does_not_emit_a_completion(self):
        coverage = dict(self.coverage, mapped_count=0, unparsed_count=1)
        with patch.object(cumulative, 'build_cumulative_map', return_value=(None, coverage)):
            result = await self._new_map(rows=[{'items': []}], rpc=[self.snapshot])
        self.assertFalse(result['has_visible_content'])
        self.reserve.assert_not_awaited()

    async def test_push_reservation_outage_keeps_the_successfully_saved_map(self):
        self.reserve.side_effect = RuntimeError('PRIVATE_FAILURE_BODY')
        with self.assertLogs('analysis_cumulative_service', level='WARNING') as logs:
            result = await self._new_map()
        self.assertTrue(result['refreshed'])
        self.assertEqual(result['report_id'], self.rid)
        self.assertNotIn('PRIVATE_FAILURE_BODY', str(logs.output))


class CompletionPushDeliveryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        import httpx
        from uuid import UUID
        _owner_consent(self)
        self.preference = self.enterContext(patch.object(worker, 'sb_post_rpc',
            AsyncMock(return_value=httpx.Response(200, json=True))))
        self.rid = str(UUID(int=101))
        self.payload = dict(recipient_mode='user_ids', recipient_user_ids=[OWNER], actor_user_id=OWNER,
            title='Emlis', body='わたしマップが更新されました', event_type='watashi_map_updated',
            data=dict(type='watashi_map_updated', target='watashi_map', user_id=OWNER,
                report_id=self.rid, version_key='artifact:' + UUID(self.rid).hex + '@1'))
        self.read = self.enterContext(patch.object(cumulative, 'read_maps', AsyncMock(
            return_value={'items': [{'id': self.rid}], 'subscription_tier': 'plus'})))
        self.tokens = self.enterContext(patch.object(worker, '_fetch_push_tokens_for_users', AsyncMock(return_value={OWNER: 'synthetic-device-token'})))
        self.sender = self.enterContext(patch.object(worker, '_send_fcm_push', AsyncMock(return_value={'status': 'sent'})))

    async def test_current_owned_map_sends_using_the_existing_worker_and_metadata_only(self):
        result = await worker._handle_send_fcm_push_v1(user_id=OWNER, payload=self.payload)
        self.assertEqual(result['status'], 'sent')
        self.read.assert_awaited_once_with(OWNER, limit=1, metadata_only=True)
        self.tokens.assert_awaited_once_with([OWNER])
        self.preference.assert_awaited_once_with('emlis_push_allowed',
            {'p_owner': OWNER, 'p_kind': 'watashi_map_updated'}, timeout=5.0)
        self.sender.assert_awaited_once_with(tokens=['synthetic-device-token'], title='Emlis',
            body='わたしマップが更新されました', data=self.payload['data'])

    async def test_foreign_or_malformed_completion_never_reads_or_sends(self):
        from uuid import UUID
        other = str(UUID(int=2))
        cases = [dict(recipient_user_ids=[other]), dict(actor_user_id=other),
            dict(recipient_mode='tokens'), dict(event_type='generic'), dict(title='wrong'),
            dict(data=dict(self.payload['data'], user_id=other)),
            dict(data=dict(self.payload['data'], version_key='wrong')),
            dict(data=dict(self.payload['data'], target='wrong')),
            dict(data=dict(self.payload['data'], report_id='not-a-map'))]
        for change in cases:
            with self.subTest(change=change):
                result = await worker._handle_send_fcm_push_v1(user_id=OWNER, payload=dict(self.payload, **change))
                self.assertEqual(result['status'], 'skipped_invalid_map_notification')
        self.read.assert_not_awaited()
        self.tokens.assert_not_awaited()
        self.sender.assert_not_awaited()

    async def test_downgraded_owner_does_not_receive_pending_completion(self):
        self.read.return_value = {'items': [{'id': self.rid}], 'subscription_tier': 'free'}
        result = await worker._handle_send_fcm_push_v1(user_id=OWNER, payload=self.payload)
        self.assertEqual(result['status'], 'skipped_map_notification_plan')
        self.tokens.assert_not_awaited()
        self.sender.assert_not_awaited()

    async def test_deleted_changed_or_superseded_source_does_not_notify(self):
        from uuid import UUID
        for items in ([], [{'id': str(UUID(int=999))}]):
            with self.subTest(items=items):
                self.read.return_value = {'items': items, 'subscription_tier': 'plus'}
                result = await worker._handle_send_fcm_push_v1(user_id=OWNER, payload=self.payload)
                self.assertEqual(result['status'], 'skipped_stale_map_notification')
        self.tokens.assert_not_awaited()
        self.sender.assert_not_awaited()

    async def test_guard_read_failure_is_retryable_without_sending(self):
        from fastapi import HTTPException
        self.read.side_effect = HTTPException(503, 'synthetic_guard_unavailable')
        with self.assertRaises(HTTPException):
            await worker._handle_send_fcm_push_v1(user_id=OWNER, payload=self.payload)
        self.tokens.assert_not_awaited()
        self.sender.assert_not_awaited()

    async def test_current_push_preference_off_is_respected_at_send_time(self):
        import httpx
        # The RPC returns no rows for disabled or shared devices. The isolated
        # database test exercises both predicates against its original SQL.
        rpc = AsyncMock(return_value=httpx.Response(200, json=[]))
        with patch.object(worker, '_fetch_push_tokens_for_users', submit._fetch_push_tokens_for_users), \
                patch.object(submit, 'sb_post_rpc', rpc):
            result = await worker._handle_send_fcm_push_v1(user_id=OWNER, payload=self.payload)
        rpc.assert_awaited_once_with("emotion_notification_unique_tokens", {"p_recipient_ids": [OWNER]}, timeout=5.0)
        self.assertEqual(result['status'], 'skipped_no_token')
        self.sender.assert_not_awaited()
