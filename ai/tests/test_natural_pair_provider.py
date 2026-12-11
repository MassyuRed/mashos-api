"""Exercise the ordinary HTTP wire with two independent callers and a fake model."""
import concurrent.futures
import importlib.util
import json
from pathlib import Path
import threading
import time
import unittest
from unittest.mock import patch
from http.server import ThreadingHTTPServer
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

    def start(self, window, queue_seconds=210, map_phase_wait_seconds=0):
        handler = provider.make_handler(self.generate, api_key='analysis-secret', model_name='analysis',
            deadline=float('inf'), max_requests=0, natural_pair_window_ms=window, natural_queue_seconds=queue_seconds,
            map_phase_wait_seconds=map_phase_wait_seconds,
            natural_reply={'api_key': 'natural-secret', 'model_name': provider.QWEN_9B_NATURAL_ALIAS})
        server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .01}, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)
        self.url = f'http://127.0.0.1:{server.server_port}/v1/chat/completions'

    def post(self, name, *, batch_eligible=True, deadline_seconds=None):
        material = writer(name) if isinstance(name, str) else name
        packet = dict(model=provider.QWEN_9B_NATURAL_ALIAS,
            messages=[dict(role='system', content='synthetic'), dict(role='user', content=json.dumps(material))],
            max_tokens=2048, temperature=0, stream=False, chat_template_kwargs=dict(enable_thinking=False))
        if batch_eligible:
            packet['emlis_batch_eligible'] = True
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
