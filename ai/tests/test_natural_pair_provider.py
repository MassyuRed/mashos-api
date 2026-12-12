"""Exercise the ordinary HTTP wire with two independent callers and a fake model."""
import concurrent.futures
import importlib.util
import hashlib
import json
from pathlib import Path
import threading
import time
import unittest
from unittest.mock import patch
from urllib import error, request


spec = importlib.util.spec_from_file_location("natural_pair_test_provider",
    Path(__file__).parents[1] / "tools/serve_emlis_natural_reply.py")
provider = importlib.util.module_from_spec(spec)
spec.loader.exec_module(provider)


def writer(name):
    return dict(schema_version='source_grounded_active_meaning.v1', user_frame_feedback=[], records=[dict(
        scope='CURRENT_INPUT', metadata={'emotions': ['喜び']}, meaning_state='NOT_GENERATED',
        active_state='RESOLVED', active_fields=[dict(source_role='ORIGINAL_INPUT', field_path='memo', text=name)],
        source_duties=None, unknowns=[], conflicts=[], annotations=[], source_updates=[])])


def authored_text(messages):
    material = json.loads(messages[1]['content'])
    return material['records'][0]['active_fields'][0]['text'] if 'records' in material else 'separate'


class FakeGenerator:
    def __init__(self):
        self.pairs = []
        self.singles = []
        self.no_capacity = False
        self.single_delay = 0

    def __call__(self, messages, end, *, profile):
        text = authored_text(messages)
        self.singles.append(text)
        if self.single_delay:
            time.sleep(self.single_delay)
        if text == 'invalid':
            raise ValueError('synthetic_failure')
        return text, 'stop'

    def natural_pair(self, conversations, end):
        if self.no_capacity:
            raise provider._PairDoesNotFit()
        self.pairs.append([authored_text(m) for m in conversations])
        return [(authored_text(m), 'stop') for m in conversations]


class NaturalPairProviderTest(unittest.TestCase):
    def setUp(self):
        self.generate = FakeGenerator()

    def start(self, window, queue_seconds=210, map_phase_wait_seconds=0, compact_free_four=False, compact_free_max_rows=0, plus_initial_pair=False, ordinary_free_four=False, plus_initial_four=False, ordinary_free_eight=False, plus_initial_eight=False):
        handler = provider.make_handler(self.generate, api_key='analysis-secret', model_name='analysis',
            deadline=float('inf'), max_requests=0, natural_pair_window_ms=window, natural_queue_seconds=queue_seconds,
            map_phase_wait_seconds=map_phase_wait_seconds, compact_free_four=compact_free_four,
            compact_free_max_rows=compact_free_max_rows, plus_initial_pair=plus_initial_pair,
            ordinary_free_four=ordinary_free_four, plus_initial_four=plus_initial_four,
            ordinary_free_eight=ordinary_free_eight, plus_initial_eight=plus_initial_eight,
            natural_reply={'api_key': 'natural-secret', 'model_name': provider.QWEN_9B_NATURAL_ALIAS})
        server = provider._ServingHTTPServer(('127.0.0.1', 0), handler)
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .01}, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)
        self.url = f'http://127.0.0.1:{server.server_port}/v1/chat/completions'

    def post(self, name, *, batch_eligible=True, deadline_seconds=None, plus_initial=False, system="synthetic"):
        material = writer(name) if isinstance(name, str) else name
        packet = dict(model=provider.QWEN_9B_NATURAL_ALIAS,
            messages=[dict(role='system', content=system), dict(role='user', content=json.dumps(material))],
            max_tokens=2048, temperature=0, stream=False, chat_template_kwargs=dict(enable_thinking=False))
        if batch_eligible:
            packet['emlis_batch_eligible'] = True
        if plus_initial:
            packet['emlis_plus_initial_pair'] = True
        if deadline_seconds is not None:
            packet['deadline_seconds'] = deadline_seconds
        req = request.Request(self.url, data=json.dumps(packet).encode(), headers={
            'Authorization': 'Bearer natural-secret', 'Content-Type': 'application/json'})
        try:
            with request.urlopen(req, timeout=5) as response:
                return response.status, response.headers, json.load(response)
        except error.HTTPError as exc:
            with exc:
                return exc.code, exc.headers, json.load(exc)

    def parallel(self, first='input-1', second='input-2', *, second_batch_eligible=True):
        barrier = threading.Barrier(2, timeout=4)
        def send(item):
            name, batch_eligible = item
            barrier.wait()
            return self.post(name, batch_eligible=batch_eligible)
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            return list(pool.map(send, [(first, True), (second, second_batch_eligible)]))

    def test_two_distinct_http_callers_share_only_the_forward(self):
        self.start(500)
        results = self.parallel()
        self.assertEqual(self.generate.singles, [])
        self.assertEqual(len(self.generate.pairs), 1)
        for name, (status, headers, body) in zip(('input-1', 'input-2'), results):
            self.assertEqual(status, 200)
            self.assertEqual(body['choices'][0]['message']['content'], name)
            self.assertEqual(headers['X-Emlis-Batch-Size'], '2')
            self.assertEqual(self.generate.pairs[0][int(headers['X-Emlis-Batch-Row'])], name)
        self.assertRegex(results[0][1]['X-Emlis-Batch-Id'], r'^[0-9a-f]{32}$')
        self.assertEqual(results[0][1]['X-Emlis-Batch-Id'], results[1][1]['X-Emlis-Batch-Id'])

    def test_four_addressed_plus_inputs_preserve_individual_history_and_stage(self):
        self.check_plus_inputs(4, eight=False)

    def test_eight_addressed_plus_inputs_preserve_individual_history_and_stage(self):
        self.check_plus_inputs(8, eight=True)

    def test_eight_plus_falls_back_to_a_smaller_batch_after_its_window(self):
        self.check_plus_inputs(4, eight=True)

    def test_addressed_plus_one_past_batches_with_other_initial_stages(self):
        self.check_plus_inputs(8, eight=True, one_past=True)

    def check_plus_inputs(self, count, eight, one_past=False):
        from cocolon_meaning_experience_engine import natural_reply as reply
        inputs = []
        for i in range(count):
            material = writer(str(i))
            material['source_context_version'] = reply.SOURCE_CONTEXT_VERSION
            if i % 4 == 1:
                material['response_purpose'] = {'stage': 'PRE_QUESTION'}
            if i % 4 == 2:
                material.update(source_context_version=reply.SCOPED_INITIAL_HISTORY_FOLLOW_CONTEXT_VERSION,
                                history_followup={})
                previous = writer(f'past-{i}')['records'][0]
                previous['scope'] = 'PAST_RECORD'
                material['records'].append(previous)
            if one_past and i % 4 == 3:
                previous = writer(f'own-past-{i}')['records'][0]
                previous['scope'] = 'PAST_RECORD'
                material['records'].append(previous)
            prompt = reply.NaturalReplyInput('ref', '{}', meaning_profile=reply.ACTIVE_MEANING_PROFILE,
                writer_material_json=json.dumps(material), recipient_voice_version=reply.RECIPIENT_VOICE_VERSION,
                recipient_display_name_call='楓さん')
            system = reply.build_natural_reply_messages(prompt)[0]['content']
            self.assertNotIn('楓', system)
            if one_past and i % 4 == 3:
                def eligible(records, **extra):
                    value = dict(material, records=records, **extra)
                    return provider._plus_initial_pair_input([{'content': system}, {'content': json.dumps(value)}])
                rows = material['records']
                self.assertTrue(eligible(rows))
                for invalid in (rows[:1], rows[::-1], rows + [previous]):
                    self.assertFalse(eligible(invalid))
                self.assertFalse(eligible(rows, response_purpose={'stage': 'REFINED'}))
                self.assertFalse(eligible(rows, history_followup={}))
                answer = dict(previous, active_fields=[dict(previous['active_fields'][0], source_role='SUPPLEMENTAL_ANSWER')])
                self.assertFalse(eligible([rows[0], answer]))
            inputs.append((system, material))

        def echo(conversations, end):
            results = []
            for system, row in conversations:
                material = json.loads(row['content'])
                key = authored_text([system, row])
                self.assertEqual((system['content'], material), inputs[int(key)])
                results.append((key, 'stop'))
            return results

        def send(args):
            return self.post(args[1], batch_eligible=False, plus_initial=True, system=args[0])
        self.generate.natural_pair = echo
        self.start(600, plus_initial_pair=True, plus_initial_four=True, plus_initial_eight=eight)
        with concurrent.futures.ThreadPoolExecutor(count) as pool:
            results = list(pool.map(send, inputs))
        self.assertEqual([r[2]['choices'][0]['message']['content'] for r in results], list(map(str, range(count))))
        self.assertEqual({r[1]['X-Emlis-Batch-Size'] for r in results}, {str(count)})
        self.assertEqual(len({r[1]['X-Emlis-Batch-Id'] for r in results}), 1)
        self.assertEqual({r[1]['X-Emlis-Batch-Row'] for r in results}, set(map(str, range(count))))

    def test_wide_plus_memory_and_started_oom_fallback_preserve_order_and_deadline(self):
        with self.assertRaisesRegex(ValueError, 'plus_initial_eight_requires_four'):
            self.start(500, plus_initial_pair=True, plus_initial_eight=True)
        for count, started, sizes in [(5, False, [5, 3, 2]), (8, False, [8, 4, 4]), (8, True, [8, 4, 4])]:
            calls = []
            def generate(rows, end):
                calls.append((len(rows), end))
                if started and len(rows) > 4:
                    raise provider._PairDoesNotFit(started=True)
                if len(rows) > 2:
                    provider._wide_plus_options(len(rows), 2048, 4 << 30, 32768)
                return [(str(row), 'stop') for row in rows]
            self.generate.natural_pair = generate
            gate = provider._NaturalPairGate(self.generate, threading.Lock(), .1, 210, float('inf'),
                                             max_rows=8, lane='plus', short=False)
            futures = [concurrent.futures.Future() for _ in range(count)]
            with patch.object(provider.time, 'monotonic', side_effect=range(100, 200)):
                gate._run([(i, t, 310) for i, t in enumerate(futures)], 23)
            self.assertEqual([size for size, _ in calls], sizes)
            if started:
                self.assertEqual({end for _, end in calls}, {124})
            self.assertEqual([t.result()[0][0] for t in futures], [str(i) for i in range(count)])

    def test_plus_pair_preserves_each_observation_and_its_own_history(self):
        current, history = writer('cello'), writer('garden')
        history_record = writer('seedlings')['records'][0]
        history_record['scope'] = 'PAST_RECORD'
        history['records'].append(history_record)
        history.update(source_context_version='scoped_initial_history.v4', history_followup={'past': 'seedlings'})
        current['source_context_version'] = 'bound_field_and_answer_context.v1'
        signatures = {
            hashlib.sha256(system.encode()).hexdigest(): (material['source_context_version'], None)
            for system, material in [('current writer', current), ('history writer', history)]}
        def generate(conversations, end):
            return [('/'.join(r['active_fields'][0]['text'] for r in json.loads(m[1]['content'])['records']), 'stop')
                    for m in conversations]
        self.generate.natural_pair = generate
        self.start(500, map_phase_wait_seconds=65, plus_initial_pair=True)
        with patch.object(provider, '_PLUS_INITIAL_WRITERS', signatures):
            barrier = threading.Barrier(2, timeout=2)
            def send(args):
                system, material = args
                barrier.wait()
                return self.post(material, batch_eligible=False, plus_initial=True, system=system)
            with concurrent.futures.ThreadPoolExecutor(2) as pool:
                results = list(pool.map(send, [('current writer', current), ('history writer', history)]))
            self.assertEqual([r[2]['choices'][0]['message']['content'] for r in results], ['cello', 'garden/seedlings'])
            self.assertEqual({r[1]['X-Emlis-Batch-Size'] for r in results}, {'2'})
            self.assertEqual(len({r[1]['X-Emlis-Batch-Id'] for r in results}), 1)
            self.assertEqual({r[1]['X-Emlis-Batch-Row'] for r in results}, {'0', '1'})
            for invalid in ({**current, 'response_purpose': {'stage': 'REFINED'}},
                            {**current, 'user_frame_feedback': ['corrected']},
                            {**current, 'records': history['records']}):
                self.assertFalse(provider._plus_initial_pair_input(
                    [{'content': 'current writer'}, {'content': json.dumps(invalid)}]))
            self.assertFalse(provider._plus_initial_pair_input(
                [{'content': 'deep question'}, {'content': json.dumps(current)}]))
            history_record['active_fields'][0]['source_role'] = 'SUPPLEMENTAL_ANSWER'
            self.assertFalse(provider._plus_initial_pair_input(
                [{'content': 'history writer'}, {'content': json.dumps(history)}]))

    def test_wider_forward_is_scoped_and_keeps_four_http_owners_distinct(self):
        self.start(500, compact_free_four=True)
        names = ['paper', 'drums', 'telescope', 'garden']

        def send_four():
            barrier = threading.Barrier(4, timeout=4)
            def send(name):
                barrier.wait()
                return self.post(name)
            with concurrent.futures.ThreadPoolExecutor(4) as pool:
                return list(pool.map(send, names))

        # An ordinary (different prompt) batch remains a pair.
        self.assertEqual({r[1]['X-Emlis-Batch-Size'] for r in send_four()}, {'2'})
        self.generate.pairs.clear()
        with patch.object(provider, '_COMPACT_FREE_WRITER_SHA256', hashlib.sha256(b'synthetic').hexdigest()):
            results = send_four()
        self.assertEqual(len(self.generate.pairs), 1)
        self.assertEqual(len({r[1]['X-Emlis-Batch-Id'] for r in results}), 1)
        for name, (status, headers, body) in zip(names, results):
            self.assertEqual(status, 200)
            self.assertEqual(headers['X-Emlis-Batch-Size'], '4')
            self.assertEqual(self.generate.pairs[0][int(headers['X-Emlis-Batch-Row'])], name)
            self.assertEqual(body['choices'][0]['message']['content'], name)

    def test_eight_compact_http_owners_and_only_pairs_for_standard_prompts(self):
        self.start(500, compact_free_max_rows=8)
        names = [f'owner-{i}' for i in range(8)]
        def send_group():
            barrier = threading.Barrier(8, timeout=4)
            def send(name):
                barrier.wait()
                return self.post(name)
            with concurrent.futures.ThreadPoolExecutor(8) as pool:
                return list(pool.map(send, names))

        self.assertEqual({r[1]['X-Emlis-Batch-Size'] for r in send_group()}, {'2'})
        self.generate.pairs.clear()
        with patch.object(provider, '_COMPACT_FREE_WRITER_SHA256', hashlib.sha256(b'synthetic').hexdigest()):
            responses = send_group()
        self.assertEqual(len(self.generate.pairs), 1)
        self.assertEqual(len({r[1]['X-Emlis-Batch-Id'] for r in responses}), 1)
        for name, (status, headers, body) in zip(names, responses):
            self.assertEqual(status, 200)
            self.assertEqual(headers['X-Emlis-Batch-Size'], '8')
            self.assertEqual(self.generate.pairs[0][int(headers['X-Emlis-Batch-Row'])], name)
            self.assertEqual(body['choices'][0]['message']['content'], name)

    def test_chunked_width_is_scoped_to_independent_ordinary_and_compact_owners(self):
        self.start(500, compact_free_max_rows=12, ordinary_free_four=True)
        def digest(system):
            return hashlib.sha256(system.encode()).hexdigest()
        with patch.object(provider, '_COMPACT_FREE_WRITER_SHA256', digest('short')), \
             patch.object(provider, '_ORDINARY_FREE_WRITER_SHA256', digest('ordinary')):
            for system, size, expected in [('short', 12, 12), ('ordinary', 4, 4), ('other', 4, 2)]:
                with self.subTest(system=system):
                    names = [f'{system}-{i}' for i in range(size)]
                    barrier = threading.Barrier(size, timeout=4)
                    def send(name):
                        barrier.wait()
                        return self.post(name, system=system)
                    with concurrent.futures.ThreadPoolExecutor(size) as pool:
                        responses = list(pool.map(send, names))
                    self.assertEqual({r[0] for r in responses}, {200})
                    self.assertEqual({r[1]['X-Emlis-Batch-Size'] for r in responses}, {str(expected)})
                    self.assertEqual([r[2]['choices'][0]['message']['content'] for r in responses], names)

    def test_sixteen_short_requests_keep_their_own_row_and_prompt(self):
        self.start(500, compact_free_max_rows=16, ordinary_free_four=True)
        with patch.object(provider, '_COMPACT_FREE_WRITER_SHA256', hashlib.sha256(b'short').hexdigest()):
            names = [f'free-{idx}' for idx in range(16)]
            barrier = threading.Barrier(len(names), timeout=4)
            def send(name):
                barrier.wait()
                return self.post(name, system='short')
            with concurrent.futures.ThreadPoolExecutor(len(names)) as pool:
                rows = list(pool.map(send, names))
            self.assertEqual({row[0] for row in rows}, {200})
            self.assertEqual({row[1]['X-Emlis-Batch-Size'] for row in rows}, {'16'})
            self.assertEqual({int(row[1]['X-Emlis-Batch-Row']) for row in rows}, set(range(16)))
            self.assertEqual([row[2]['choices'][0]['message']['content'] for row in rows], names)

    def test_eight_ordinary_requests_keep_their_own_row_and_prompt(self):
        self.start(500, compact_free_max_rows=20, ordinary_free_four=True, ordinary_free_eight=True)
        with patch.object(provider, '_ORDINARY_FREE_WRITER_SHA256', hashlib.sha256(b'ordinary').hexdigest()):
            names = [f'free-{idx}' for idx in range(8)]
            barrier = threading.Barrier(len(names), timeout=4)
            def send(name):
                barrier.wait()
                return self.post(name, system='ordinary')
            with concurrent.futures.ThreadPoolExecutor(len(names)) as pool:
                rows = list(pool.map(send, names))
            self.assertEqual({row[0] for row in rows}, {200})
            self.assertEqual({row[1]['X-Emlis-Batch-Size'] for row in rows}, {'8'})
            self.assertEqual({int(row[1]['X-Emlis-Batch-Row']) for row in rows}, set(range(8)))
            self.assertEqual([row[2]['choices'][0]['message']['content'] for row in rows], names)


    def test_ordinary_eight_chunk_limits_and_fallback(self):
        minimum = 9 * (1 << 30) // 2
        system = provider._ORDINARY_FREE_WRITER_SHA256
        for count in range(5, 9):
            width = 1536
            tokens, options = provider._wide_free_options(count, width, system, minimum)
            self.assertLessEqual(count * (width + tokens), 14080)
            self.assertLessEqual(count * options['prefill_chunk_size'], 4096)
            self.assertGreaterEqual(tokens, 224)
            for size, available in [(1537, minimum), (0, minimum), (width, minimum - 1)]:
                with self.assertRaises(provider._PairDoesNotFit) as rejected:
                    provider._wide_free_options(count, size, system, available)
                self.assertEqual(rejected.exception.fallback_rows, 4)
        with self.assertRaises(provider._PairDoesNotFit):
            provider._wide_free_options(9, 1280, system, minimum)
        with self.assertRaisesRegex(ValueError, 'ordinary_free_eight_requires_four'):
            self.start(500, ordinary_free_eight=True)

    def test_ordinary_eight_splits_under_pressure_without_renewing_decode_time(self):
        calls = []
        def generate(rows, end):
            calls.append((len(rows), end))
            if len(rows) > 4:
                raise provider._PairDoesNotFit(started=True)
            return [(str(row), 'stop') for row in rows]
        self.generate.natural_pair = generate
        gate = provider._NaturalPairGate(self.generate, threading.Lock(), .1, 210, float('inf'),
                                         max_rows=8, lane='ordinary_free')
        tickets = [concurrent.futures.Future() for _ in range(8)]
        with patch.object(provider.time, 'monotonic', side_effect=range(100, 200)):
            gate._run([(i, t, 310) for i, t in enumerate(tickets)], 23)
        self.assertEqual(calls, [(8, 124), (4, 124), (4, 124)])
        self.assertEqual([t.result()[0][0] for t in tickets], [str(i) for i in range(8)])

    def test_twenty_short_requests_keep_their_own_row_and_prompt(self):
        self.start(500, compact_free_max_rows=20, ordinary_free_four=True)
        with patch.object(provider, '_COMPACT_FREE_WRITER_SHA256', hashlib.sha256(b'short').hexdigest()):
            names = [f'free-{idx}' for idx in range(20)]
            barrier = threading.Barrier(len(names), timeout=4)
            def send(name):
                barrier.wait()
                return self.post(name, system='short')
            with concurrent.futures.ThreadPoolExecutor(len(names)) as pool:
                rows = list(pool.map(send, names))
            self.assertEqual({row[0] for row in rows}, {200})
            self.assertEqual({row[1]['X-Emlis-Batch-Size'] for row in rows}, {'20'})
            self.assertEqual({int(row[1]['X-Emlis-Batch-Row']) for row in rows}, set(range(20)))
            self.assertEqual([row[2]['choices'][0]['message']['content'] for row in rows], names)

    def test_larger_short_free_prefill_bounds_and_oom(self):
        compact = provider._COMPACT_FREE_WRITER_SHA256
        minimum = 17 * (1024 ** 3) // 4
        for count in range(13, 17):
            for width in (588, 618, 640):
                budget, options = provider._wide_free_options(count, width, compact, minimum)
                self.assertLessEqual(count * (budget + width), 11264)
                self.assertGreaterEqual(budget, 64)
                self.assertLessEqual(count * options['prefill_chunk_size'], 4096)
        for count, width, system, free in [(17, 588, compact, minimum), (16, 641, compact, minimum),
                (16, 588, compact, minimum - 1), (16, 588, provider._ORDINARY_FREE_WRITER_SHA256, minimum)]:
            with self.assertRaises(provider._PairDoesNotFit):
                provider._wide_free_options(count, width, system, free)
        calls = []
        def generate(rows, end):
            calls.append((len(rows), end))
            if len(rows) > 8:
                raise provider._PairDoesNotFit(started=True)
            return [(str(row), 'stop') for row in rows]
        self.generate.natural_pair = generate
        gate = provider._NaturalPairGate(self.generate, threading.Lock(), .1, 210, float('inf'), max_rows=16)
        futures = [concurrent.futures.Future() for _ in range(16)]
        with patch.object(provider.time, 'monotonic', side_effect=range(100, 200)):
            gate._run([(i, t, 310) for i, t in enumerate(futures)], 23)
        self.assertEqual(calls, [(16, 124), (8, 124), (8, 124)])
        self.assertEqual([t.result()[0][0] for t in futures], [str(i) for i in range(16)])

    def test_plus_one_past_has_exact_version_roles_and_order(self):
        system = 'plus plain one history'
        signature = hashlib.sha256(system.encode()).hexdigest()
        material = writer('today')
        material.update(source_context_version='bound_field_and_answer_context.v1')
        prior = writer('last week')['records'][0]
        prior['scope'] = 'PAST_RECORD'
        both = material['records'] + [prior]
        def eligible(rows, **extra):
            value = dict(material, records=rows, **extra)
            return provider._plus_initial_pair_input([{'content': system}, {'content': json.dumps(value)}])
        with patch.object(provider, '_PLUS_ONE_PAST_WRITER', signature), patch.dict(
                provider._PLUS_INITIAL_WRITERS, {signature: ('bound_field_and_answer_context.v1', None)}):
            self.assertTrue(eligible(both))
            for rows in (both[:1], both[::-1], both + [prior]):
                self.assertFalse(eligible(rows))
            self.assertFalse(eligible(both, history_followup={}))
            self.assertFalse(eligible(both, response_purpose={'stage':'REFINED'}))
            prior['active_fields'][0]['source_role'] = 'SUPPLEMENTAL_ANSWER'
            self.assertFalse(eligible(both))

    def test_twenty_short_free_limits_and_fallback_preserve_deadline_and_order(self):
        compact = provider._COMPACT_FREE_WRITER_SHA256
        minimum = 9 * (1024 ** 3) // 2
        for count in range(17, 21):
            for width in (584, 640):
                budget, options = provider._wide_free_options(count, width, compact, minimum)
                self.assertLessEqual(count * (width + budget), 14080)
                self.assertGreaterEqual(budget, 64)
                self.assertLessEqual(count * options['prefill_chunk_size'], 4096)
        for count, width, writer, free in [(21, 580, compact, minimum), (20, 641, compact, minimum),
                (20, 588, compact, minimum - 1), (20, 588, provider._ORDINARY_FREE_WRITER_SHA256, minimum)]:
            with self.assertRaises(provider._PairDoesNotFit):
                provider._wide_free_options(count, width, writer, free)
        calls = []
        def generate(rows, end):
            calls.append((len(rows), end))
            provider._wide_free_options(len(rows), 588, compact, minimum - 1)
            return [(str(row), 'stop') for row in rows]
        self.generate.natural_pair = generate
        gate = provider._NaturalPairGate(self.generate, threading.Lock(), .1, 210, float('inf'), max_rows=20)
        futures = [concurrent.futures.Future() for _ in range(20)]
        with patch.object(provider.time, 'monotonic', side_effect=range(100, 200)):
            gate._run([(i, t, 310) for i, t in enumerate(futures)], 23)
        self.assertEqual([size for size, _ in calls], [20, 12, 8])
        self.assertEqual([t.result()[0][0] for t in futures], [str(i) for i in range(20)])

    def test_native_chunking_preserves_prefill_and_total_cache_envelopes(self):
        compact, ordinary = provider._COMPACT_FREE_WRITER_SHA256, provider._ORDINARY_FREE_WRITER_SHA256
        gib = 1024**3
        for count,width,writer in [(4,1322,ordinary),(3,1322,ordinary),(12,588,compact),(10,588,compact)]:
            output,options = provider._wide_free_options(count,width,writer,4*gib)
            self.assertLessEqual(count * min(width, options.get('prefill_chunk_size',width)),4096)
            self.assertLessEqual(count * (width+output),8192)
            self.assertGreaterEqual(output,64)
        self.assertEqual(provider._wide_free_options(12,588,compact,4*gib), (94, {'prefill_chunk_size': 320}))
        for count,width,writer,headroom,fallback in [(12,588,compact,3*gib,8),(12,640,compact,4*gib,8),
                         (4,1700,ordinary,4*gib,2),(4,1322,ordinary,3*gib,2),(4,1322,'changed prompt',4*gib,2)]:
            with self.assertRaises(provider._PairDoesNotFit) as error:
                provider._wide_free_options(count,width,writer,headroom)
            self.assertEqual(error.exception.fallback_rows,fallback)

    def test_twelve_row_oom_falls_back_to_eight_and_four_at_original_deadline(self):
        calls = []
        def generate(rows, end):
            calls.append((len(rows), end))
            if len(rows) > 8:
                raise provider._PairDoesNotFit(started=True)
            return [(str(row), 'stop') for row in rows]
        self.generate.natural_pair = generate
        gate = provider._NaturalPairGate(self.generate, threading.Lock(), .1, 210, float('inf'), max_rows=12)
        tickets = [concurrent.futures.Future() for _ in range(12)]
        with patch.object(provider.time, 'monotonic', side_effect=range(100,200)):
            gate._run([(i,t,310) for i,t in enumerate(tickets)],23)
        self.assertEqual(calls, [(12,124),(8,124),(4,124)])
        self.assertEqual([t.result()[0][0] for t in tickets],[str(i) for i in range(12)])

    def test_eight_oom_or_prefill_rejection_preserves_each_owner_and_time_limit(self):
        for started, sizes in [(True, [8, 4, 2, 2, 4, 2, 2]), (False, [8, 6, 2])]:
            with self.subTest(started=started):
                calls = []
                def generate(rows, end):
                    calls.append((len(rows), end))
                    if started and len(rows) > 2:
                        raise provider._PairDoesNotFit(started=True)
                    if len(rows) == 8:
                        raise provider._PairDoesNotFit(fallback_rows=7)
                    return [(str(row), 'stop') for row in rows]
                self.generate.natural_pair = generate
                gate = provider._NaturalPairGate(self.generate, threading.Lock(), .1, 210, float('inf'), max_rows=8)
                tickets = [concurrent.futures.Future() for _ in range(8)]
                with patch.object(provider.time, 'monotonic', side_effect=range(100, 200)):
                    gate._run([(i, future, 310) for i, future in enumerate(tickets)], 23)
                self.assertEqual([size for size, _ in calls], sizes)
                if started:
                    self.assertEqual({end for _, end in calls}, {124})
                self.assertEqual([ticket.result()[0][0] for ticket in tickets], [str(i) for i in range(8)])

    def test_wide_oom_splits_into_pairs_under_original_decode_deadline(self):
        calls = []
        def generate(rows, end):
            calls.append((len(rows), end))
            if len(rows) > 2:
                raise provider._PairDoesNotFit(started=True)
            return [(str(row), 'stop') for row in rows]
        self.generate.natural_pair = generate
        gate = provider._NaturalPairGate(self.generate, threading.Lock(), .1, 210, float('inf'), max_rows=4)
        tickets = [concurrent.futures.Future() for _ in range(4)]
        with patch.object(provider.time, 'monotonic', side_effect=[100, 100, 101, 101, 105, 105]):
            gate._run([(i, future, 310) for i, future in enumerate(tickets)], 23)
        self.assertEqual(calls, [(4, 123), (2, 123), (2, 123)])
        self.assertEqual([t.result()[0][0] for t in tickets], ['0', '1', '2', '3'])
        self.assertEqual({t.result()[1]['X-Emlis-Batch-Size'] for t in tickets}, {'2'})

    def test_only_token_capped_wide_row_retries_with_original_deadline(self):
        calls = []
        def generate(rows, end):
            calls.append((len(rows), end))
            return [('ok-0', 'stop'), ('partial', 'batch_output_limit'), ('ok-2', 'stop'), ('ok-3', 'stop')]
        self.generate.natural_pair = generate
        gate = provider._NaturalPairGate(self.generate, threading.Lock(), .1, 210, float('inf'), max_rows=4)
        tickets = [concurrent.futures.Future() for _ in range(4)]
        with patch.object(provider.time, 'monotonic', return_value=100):
            gate._run([(i, future, 310) for i, future in enumerate(tickets)], 23)
        self.assertEqual(calls, [(4, 123)])
        self.assertEqual(tickets[1].result(), (None, 123))
        for index in (0, 2, 3):
            result, headers = tickets[index].result()
            self.assertEqual(result, (f'ok-{index}', 'stop'))
            self.assertEqual(int(headers['X-Emlis-Batch-Row']), index)
        with patch.object(provider.time, 'monotonic', return_value=120), patch.object(gate, 'generate') as single:
            single.return_value = ('full', 'stop')
            self.assertEqual(gate._single('capped', 23, 310, tickets[1].result()[1]), (('full', 'stop'), {}))
            single.assert_called_once_with('capped', 123, profile='natural')

    def test_wide_prefill_and_decode_budget(self):
        for count, width in [(3, 1024), (4, 1024), (4, 120)]:
            output = provider._compact_free_decode_budget(count, width, 2 * 1024 ** 3)
            self.assertLessEqual(count * (width + output), 8192)
            self.assertLessEqual(count * width, 4096)
        for count, width, free in [(3, 2000, 3 * 1024 ** 3), (4, 400, 1000), (9, 400, 3 * 1024 ** 3)]:
            with self.assertRaises(provider._PairDoesNotFit):
                provider._compact_free_decode_budget(count, width, free)

    def test_eight_prefill_and_decode_bounds_change_with_physical_headroom(self):
        gib = 1024 ** 3
        for count, width, headroom in [(8, 588, 7*gib//2), (8, 600, 4*gib),
                                       (7, 585, 3*gib), (6, 588, 3*gib), (5, 800, 3*gib)]:
            budget = provider._compact_free_decode_budget(count, width, headroom)
            self.assertLessEqual(count * (width + budget), 8192)
            self.assertLessEqual(count * width, 4800 if headroom >= 7*gib//2 else 4096)
            self.assertGreater(budget, 0)
        for count, width, headroom, fits in [(8, 601, 4*gib, 7), (8, 588, 3*gib, 6),
                                             (6, 588, 3*gib-1, 4), (4, 588, 2*gib-1, 2)]:
            with self.assertRaises(provider._PairDoesNotFit) as failure:
                provider._compact_free_decode_budget(count, width, headroom)
            self.assertEqual(failure.exception.fallback_rows, fits)

    def test_eight_rows_keep_each_eos_and_owner_through_peer_timeout(self):
        class Tokenizer:
            def decode(self, tokens, **kwargs):
                return ''.join(map(str, tokens))
        rows = [[9, 0, 0], [1, 9, 0], [2, 2, 9], [3, 3, 3], [4, 9, 0],
                [5, 8, 0], [6, 6, 8], [7, 7, 7]]
        results = provider._natural_pair_results(rows, {8, 9}, True, Tokenizer(), expected_count=8)
        self.assertEqual(results, [('', 'stop'), ('1', 'stop'), ('22', 'length'), ('333', 'length'),
                                   ('4', 'stop'), ('5', 'stop'), ('66', 'length'), ('777', 'length')])

    def test_four_row_end_tokens_are_independent(self):
        class Tokenizer:
            def decode(self, tokens, **kwargs):
                return ''.join(str(t) for t in tokens)
        rows = [[1, 9, 0], [2, 2, 9], [3, 9, 0], [4, 4, 4]]
        self.assertEqual(provider._natural_pair_results(rows, {9}, False, Tokenizer(), expected_count=4),
                         [('1', 'stop'), ('22', 'stop'), ('3', 'stop'), ('444', 'length')])

    def test_off_by_default_and_lone_request_use_original_generator(self):
        self.start(0)
        for status, headers, _ in self.parallel():
            self.assertEqual(status, 200)
            self.assertNotIn('X-Emlis-Batch-Id', headers)
        self.assertCountEqual(self.generate.singles, ['input-1', 'input-2'])
        self.start(2)
        self.assertEqual(self.post('single')[0], 200)
        self.assertEqual(self.generate.singles[-1], 'single')
        self.assertFalse(self.generate.pairs)

    def test_pair_memory_fallback_does_not_fail_a_valid_peer(self):
        self.start(500)
        self.generate.no_capacity = True
        bad, good = self.parallel('invalid', 'valid')
        self.assertEqual(bad[0], 503)
        self.assertEqual(good[0], 200)
        self.assertEqual(good[2]['choices'][0]['message']['content'], 'valid')
        self.assertNotIn('X-Emlis-Batch-Id', good[1])

    def test_completed_row_retains_its_eos_when_its_peer_times_out(self):
        class Tokenizer:
            def decode(self, tokens, **kwargs):
                return ''.join(str(t) for t in tokens)
        self.assertEqual(provider._natural_pair_results([[3, 9, 0], [6, 7, 8]], {9}, True, Tokenizer()),
                         [('3', 'stop'), ('678', 'length')])

    def test_fallback_cannot_start_second_forward_after_its_admission_expires(self):
        self.start(500, queue_seconds=0.25)
        self.generate.no_capacity = True
        self.generate.single_delay = 0.5
        responses = self.parallel()
        self.assertCountEqual([r[0] for r in responses], [200, 429])
        self.assertEqual(len(self.generate.singles), 1)
        for status, headers, body in responses:
            self.assertNotIn('X-Emlis-Batch-Id', headers)
            if status == 429:
                self.assertEqual(body, {'error': 'busy'})

    def test_oom_after_pair_starts_preserves_original_decode_deadline(self):
        def oom(*_):
            raise provider._PairDoesNotFit(started=True)
        self.generate.natural_pair = oom
        gate = provider._NaturalPairGate(self.generate, threading.Lock(), .1, 210, float('inf'))
        tickets = [concurrent.futures.Future() for _ in range(2)]
        with patch.object(provider.time, 'monotonic', return_value=100):
            gate._run([([], ticket, 310) for ticket in tickets], 23)
        self.assertEqual([ticket.result() for ticket in tickets], [(None, 123), (None, 123)])
        with patch.object(provider.time, 'monotonic', return_value=124):
            with self.assertRaisesRegex(ValueError, 'deadline'):
                gate._single([], 23, 310, 123)
        self.assertEqual(self.generate.singles, [])

    def test_other_natural_requests_do_not_join_observation_pair(self):
        self.start(50)
        deep_insight = {'task': 'question_plan', 'source': 'テーマ'}
        self.parallel('initial', deep_insight)
        self.assertCountEqual(self.generate.singles, ['initial', 'separate'])
        self.assertFalse(self.generate.pairs)
        self.parallel('free', 'plus', second_batch_eligible=False)
        self.assertCountEqual(self.generate.singles, ['initial', 'separate', 'free', 'plus'])
        self.assertFalse(self.generate.pairs)
        material = writer('current')
        for variant in ({**material, 'response_purpose': {'stage': 'REFINED'}},
                        {**material, 'records': material['records'] * 2}):
            self.assertFalse(provider._initial_observation_pair_input([{}, {'content': json.dumps(variant)}]))

    def test_queued_request_cannot_run_after_its_total_deadline(self):
        self.start(50, map_phase_wait_seconds=12)
        self.generate.single_delay = .25
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            occupied = pool.submit(self.post, 'current', batch_eligible=False)
            until = time.monotonic() + 1
            while not self.generate.singles and time.monotonic() < until:
                time.sleep(.005)
            self.assertEqual(self.generate.singles, ['current'])
            status, _, data = self.post('expired', batch_eligible=False, deadline_seconds=.05)
            self.assertEqual((status, data), (429, {'error': 'busy'}))
            self.assertEqual(occupied.result()[0], 200)
        self.assertEqual(self.generate.singles, ['current'])
        self.assertEqual(self.post('bad-limit', batch_eligible=False, deadline_seconds=True)[0], 400)

    def test_priority_keeps_old_foreground_and_schedules_one_aged_map(self):
        queue = provider._GenerationQueue()

        def ticket(arrived, *, short=False, map_phase=False):
            with patch.object(provider.time, 'monotonic', return_value=arrived):
                return provider._GenerationTicket(short=short, map_phase=map_phase)

        plus = ticket(0)
        first_map = ticket(0, map_phase=True)
        second_map = ticket(0, map_phase=True)
        free = ticket(.1, short=True)
        piece = ticket(.2, short=True)
        queue.waiting = [plus, first_map, second_map, free, piece]
        with patch.object(provider.time, 'monotonic', return_value=1):
            self.assertIs(queue._next(), free)
            queue.waiting.remove(free)
            self.assertIs(queue._next(), piece)
            queue.waiting.remove(piece)
            self.assertIs(queue._next(), plus)
        # A continuous stream of fresh short work cannot keep passing this Plus.
        new_free = ticket(21, short=True)
        queue.waiting.append(new_free)
        with patch.object(provider.time, 'monotonic', return_value=22):
            self.assertIs(queue._next(), plus)
        with patch.object(provider.time, 'monotonic', return_value=41):
            self.assertIs(queue._next(), first_map)
            queue.waiting.remove(first_map)
            queue.serving_map = True
            queue.release()
            self.assertIs(queue._next(), plus)
            queue.waiting.remove(plus)
            self.assertIs(queue._next(), new_free)
            queue.waiting.remove(new_free)
            self.assertIs(queue._next(), second_map)

    def test_plus_reserves_only_needed_turns_and_keeps_an_intervening_short_turn(self):
        queue = provider._GenerationQueue(foreground_deadlines=True)
        def ticket(lane, arrived):
            with patch.object(provider.time, 'monotonic', return_value=arrived):
                return provider._GenerationTicket(short=lane in {'free', 'piece'}, map_phase=lane == 'map', lane=lane)
        free = ticket('free', 0)
        pieces = [ticket('piece', 0.1), ticket('piece', 0.2)]
        plus = [ticket('plus', t) for t in (0.2, 0.4, 0.6, 0.8)]
        queue.waiting = [free, *pieces, *plus]
        with patch.object(provider.time, 'monotonic', return_value=16):
            self.assertIs(queue._next(), free) # The next short forward still fits.
        for row, now in zip(plus[:2], (19, 27)):
            with patch.object(provider.time, 'monotonic', return_value=now):
                self.assertIs(queue._next(), row)
                queue.waiting.remove(row)
                queue.serving_lane = 'plus'
                queue.release()
        with patch.object(provider.time, 'monotonic', return_value=36):
            self.assertIs(queue._next(), free)
            queue.waiting.remove(free)
            queue.serving_lane = 'ordinary'
            queue.release()
        with patch.object(provider.time, 'monotonic', return_value=43):
            self.assertIs(queue._next(), plus[2])
            queue.waiting.remove(plus[2])
        with patch.object(provider.time, 'monotonic', return_value=50):
            self.assertIs(queue._next(), plus[3])
            queue.waiting.append(ticket('map', 0))
            self.assertTrue(queue._next().map_phase)

    def test_heavy_initial_wave_alternates_ready_compact_and_piece_without_sustained_bypass(self):
        queue = provider._GenerationQueue(foreground_deadlines=True)
        with patch.object(provider.time, 'monotonic', return_value=0):
            regular = provider._GenerationTicket(short=True, map_phase=False)
            compact = [provider._GenerationTicket(short=True, map_phase=False, lane='compact', cohort=[None]*8)
                       for _ in range(4)]
            pieces = [provider._GenerationTicket(short=True, map_phase=False, lane='piece', cohort=[None]*2)
                      for _ in range(4)]
            incomplete = provider._GenerationTicket(short=True, map_phase=False, lane='compact', cohort=[None])
            queue.waiting = [regular, incomplete, *compact, *pieces]
            self.assertIs(queue._next(), compact[0])
        with patch.object(provider.time, 'monotonic', return_value=4):
            queue.serving_lane = 'compact'
            queue.release()
            self.assertIs(queue._next(), pieces[0])
        with patch.object(provider.time, 'monotonic', return_value=8):
            queue.serving_lane = 'piece'
            queue.release()
            self.assertIs(queue._next(), compact[0])
        with patch.object(provider.time, 'monotonic', return_value=22):
            # A fresh Piece just completed. The aged regular now wins FIFO,
            # even with a full backlog of new compact observations.
            queue.serving_lane = 'piece'
            queue.release()
            self.assertIs(queue._next(), regular)

    def test_single_waiting_plus_keeps_short_fifo_until_headroom_is_needed(self):
        queue = provider._GenerationQueue(foreground_deadlines=True)
        with patch.object(provider.time, 'monotonic', return_value=0):
            free = provider._GenerationTicket(short=True, map_phase=False)
            plus = provider._GenerationTicket(short=False, map_phase=False, lane='plus')
            queue.waiting = [free, plus]
        with patch.object(provider.time, 'monotonic', return_value=35):
            self.assertIs(queue._next(), free)
        with patch.object(provider.time, 'monotonic', return_value=46):
            self.assertIs(queue._next(), plus)

    def test_map_waiter_has_a_turn_and_expired_waiter_is_removed(self):
        queue = provider._GenerationQueue()
        order = []

        def forward(label, *, for_map=False):
            self.assertTrue(queue.acquire(timeout=1, map_phase=for_map))
            order.append(label)
            queue.release()

        def wait_for_queue(count):
            until = time.monotonic() + .5
            while time.monotonic() < until:
                with queue.condition:
                    if len(queue.waiting) >= count:
                        return
                time.sleep(.005)
            self.fail("test request did not reach queue")

        self.assertTrue(queue.acquire(blocking=False))
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            first = pool.submit(forward, 'natural')
            wait_for_queue(1)
            second = pool.submit(forward, 'map', for_map=True)
            wait_for_queue(2)
            self.assertFalse(queue.acquire(timeout=.01))
            with patch.object(provider, '_MAP_PHASE_PRIORITY_AGE_SECONDS', 0):
                queue.release()
                second.result()
            first.result()
        self.assertEqual(order, ['map', 'natural'])
        self.assertTrue(queue.acquire(blocking=False))
        queue.release()


if __name__ == '__main__':
    unittest.main()

def test_piece_pair_rows_keep_independent_parser_state_through_peer_eos():
    prefixes = [object(), object()]
    seen = []
    def choices(prefix, batch, sent, blocked, invalid):
        seen.append((prefixes.index(prefix), batch))
        return [5, 9] if prefix is prefixes[0] else [6, 9]
    allow = provider._piece_pair_prefix(prefixes, 2, {9}, {0})
    with patch.object(provider, 'semantic_free_text_tokens', side_effect=choices):
        assert allow(0, [10, 11]) == [5, 9]
        assert allow(1, [12, 13]) == [6, 9]
        assert allow(0, [10, 11, 9]) == [9]
        assert allow(0, [10, 11, 9, 0]) == [9]
        assert allow(1, [12, 13, 6]) == [6, 9]
        try:
            allow(1, [12, 13, 6, 5])
        except provider._PairDoesNotFit as exc:
            assert exc.started
        else:
            raise AssertionError('tokens admitted for another row must not pass')
    assert seen == [(0, 0), (1, 0), (1, 0)]


def test_timed_initial_pair_requires_the_unchanged_pre_question_envelope():
    from cocolon_meaning_experience_engine import natural_reply as reply

    data = writer('会場の案内を頼まれたとき、少し怖かったです。')
    data.update(source_context_version=reply.SOURCE_CONTEXT_VERSION, response_purpose={'stage': 'PRE_QUESTION'})
    record = data['records'][0]
    record['metadata']['emotions'] = ['不安']
    record['active_fields'].append(dict(source_role='ORIGINAL_INPUT', field_path='memo_action', text='入口の数を先に数えました。'))
    req = reply.NaturalReplyInput('ref', '{}', meaning_profile=reply.ACTIVE_MEANING_PROFILE,
        writer_material_json=json.dumps(data), recipient_voice_version=reply.RECIPIENT_VOICE_VERSION)
    messages = reply.build_natural_reply_messages(req)
    assert messages[0]['content'] == reply._TIMED_ACTION_BEFORE_QUESTION
    assert provider._plus_initial_pair_input(messages)
    for additional in ({'response_purpose': {'stage': 'FINAL'}}, {'records': [record, record]},
                       {'user_frame_feedback': ['changed']}):
        assert not provider._plus_initial_pair_input([messages[0], {'content': json.dumps({**data, **additional})}])
