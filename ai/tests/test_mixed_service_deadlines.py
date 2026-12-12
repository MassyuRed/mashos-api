from pathlib import Path
import importlib.util

p = Path(__file__).resolve().parents[1] / 'tools' / 'serve_emlis_natural_reply.py'
spec = importlib.util.spec_from_file_location('mixed_service_provider', p)
provider = importlib.util.module_from_spec(spec)
spec.loader.exec_module(provider)


def ticket(lane, arrived=0.0, count=4):
    row = provider._GenerationTicket(short=lane != 'plus', map_phase=lane == 'map',
                                     lane=lane, cohort=[None] * count)
    row.arrived = arrived
    return row


def test_mixed_burst_keeps_an_early_turn_for_all_three_products(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(provider.time, 'monotonic', lambda: clock[0])
    q = provider._GenerationQueue(foreground_deadlines=True, mixed_service_deadlines=True)
    q.waiting = ([ticket('compact', count=12) for _ in range(4)] + [ticket('ordinary_free') for _ in range(2)]
                 + [ticket('piece') for _ in range(2)] + [ticket('plus', count=2) for _ in range(4)])
    cost = {'compact': 4.25, 'ordinary_free': 5.77, 'piece': 4.85, 'plus': 6.42}
    observed = []
    while q.waiting:
        row = q._next()
        q.waiting.remove(row)
        q.serving_lane = row.lane
        q.held = True
        clock[0] += cost[row.lane]
        q.release()
        observed.append((row.lane, clock[0]))
    assert [lane for lane, when in observed if when <= 20] == ['compact', 'piece', 'ordinary_free', 'compact']
    assert max(when for lane, when in observed if lane == 'plus') <= 60
    assert all([entry[0] for entry in observed[i:i+3]] != ['plus'] * 3 for i in range(len(observed)-2))


def test_individual_plus_deadlines_and_oldest_regular_turn(monkeypatch):
    q = provider._GenerationQueue(foreground_deadlines=True, mixed_service_deadlines=True)
    old = ticket('ordinary_free', 0)
    current = ticket('plus', 25)
    late = ticket('plus', 36)
    q.waiting = [old, current, late, ticket('compact', 42, 12)]
    monkeypatch.setattr(provider.time, 'monotonic', lambda: 44)
    assert q._next() is old
    monkeypatch.setattr(provider.time, 'monotonic', lambda: 77)
    assert q._next() is current
    q.consecutive_plus = 2
    assert q._next() is old


def test_aged_map_precedes_every_foreground_deadline(monkeypatch):
    q = provider._GenerationQueue(foreground_deadlines=True, mixed_service_deadlines=True)
    background = ticket('map', 0, 1)
    q.waiting = [ticket('plus', 0), ticket('piece', 0), background]
    monkeypatch.setattr(provider.time, 'monotonic', lambda: 58)
    assert q._next() is background


def test_first_piece_turn_uses_a_full_quartet_without_waiting_or_skipping_an_aged_owner(monkeypatch):
    clock = [4.5]
    monkeypatch.setattr(provider.time, 'monotonic', lambda: clock[0])
    q = provider._GenerationQueue(foreground_deadlines=True, mixed_service_deadlines=True,
                                  prefer_ready_piece_four=True)
    compact = ticket('compact', 0, 12)
    pair = ticket('piece', 0.1, 2)
    group = ticket('piece', 0.3, 3)
    quartet = ticket('piece', 0.5, 4)
    q.last_compact_finished = 4.49
    q.waiting = [compact, pair, group, quartet]
    assert q._next() is quartet
    q.prefer_ready_piece_four = False
    assert q._next() is pair
    q.prefer_ready_piece_four = True
    q.waiting.remove(quartet)
    assert q._next() is pair
    q.waiting.append(quartet)
    clock[0] = 8.11
    assert q._next() is pair
    clock[0] = 4.9
    q.last_piece_finished = 4.75
    assert q._next() is compact


class CudaMemory:
    def __init__(self, free, reserved_idle, after):
        self.free = free
        self.reserved_idle = reserved_idle
        self.after = after
        self.flushes = 0

    def mem_get_info(self, _):
        return self.free, 24 << 30

    def memory_allocated(self, _):
        return 19 << 30

    def memory_reserved(self, device):
        return self.memory_allocated(device) + self.reserved_idle

    def empty_cache(self):
        self.flushes += 1
        self.free = self.after


def test_only_eligible_wide_cohorts_reclaim_and_require_real_headroom():
    from functools import partial
    import pytest
    gib = 1 << 30
    compact = provider._COMPACT_FREE_WRITER_SHA256
    ordinary = provider._ORDINARY_FREE_WRITER_SHA256
    cases = [
        (4, partial(provider._wide_free_options, 4, 588, compact), 2 * gib),
        (8, partial(provider._wide_free_options, 8, 585, compact), 7 * gib // 2),
        (12, partial(provider._wide_free_options, 12, 588, compact), 15 * gib // 4),
        (4, partial(provider._wide_free_options, 4, 1322, ordinary), 7 * gib // 2),
        (4, partial(provider._wide_piece_options, 4, 1661, context_tokens=8192), 7 * gib // 2),
    ]
    for rows, check, target in cases:
        marker = provider._wide_reclaim_used.set(False)
        try:
            cuda = CudaMemory(target - 1, 4096, target)
            assert provider._wide_batch_options(cuda, 0, check, rows=rows, reclaim=True) == check(target)
            assert cuda.flushes == 1
            cuda.free = target - 1
            with pytest.raises(provider._PairDoesNotFit):
                provider._wide_batch_options(cuda, 0, check, rows=rows, reclaim=True)
            assert cuda.flushes == 1
        finally:
            provider._wide_reclaim_used.reset(marker)
    check = cases[2][1]
    target = cases[2][2]
    for free, idle, after, enabled, flushes in [
        (target-10, 9, target, True, 0), (target-10, 50, target-1, True, 1),
        (target-10, 50, target, False, 0),
    ]:
        marker = provider._wide_reclaim_used.set(False)
        try:
            cuda = CudaMemory(free, idle, after)
            with pytest.raises(provider._PairDoesNotFit):
                provider._wide_batch_options(cuda, 0, check, rows=12, reclaim=enabled)
            assert cuda.flushes == flushes
        finally:
            provider._wide_reclaim_used.reset(marker)
    cuda = CudaMemory(4*gib, gib, 5*gib)
    assert provider._wide_batch_options(cuda, 0, check, rows=12, reclaim=True) == check(4*gib)
    illegal = partial(provider._wide_free_options, 12, 800, compact)
    with pytest.raises(provider._PairDoesNotFit):
        provider._wide_batch_options(cuda, 0, illegal, rows=12, reclaim=True)
    assert cuda.flushes == 0


def test_heavy_burst_protects_second_compact_only_when_both_cannot_finish():
    q = provider._GenerationQueue(foreground_deadlines=True, mixed_service_deadlines=True,
                                  prefer_ready_piece_four=True)
    compact = ticket('compact', 0.1, 12)
    second = ticket('compact', 0.3, 12)
    ordinary = ticket('ordinary_free', 0.2, 4)
    plus = [ticket('plus', 0.2 + 0.05 * i, 2) for i in range(4)]
    foreground = [compact, second, ordinary, *plus]
    def choice(rows, now=11.28, quartet=11.25, last_compact=4.9):
        return provider._mixed_deadline_turn(rows, now, 0, last_compact, quartet, float('-inf'),
            prefer_ready_piece_four=True, completed_quartet=quartet)
    assert choice(foreground) is compact
    assert choice([compact, ordinary, *plus]) is ordinary
    assert choice(foreground, now=8, quartet=7.9) is ordinary
    assert choice(foreground, quartet=float('-inf')) is ordinary
    assert choice(foreground, quartet=11.01, last_compact=11.22) is ordinary
    assert choice(foreground, now=21) is plus[0]


def test_piece_quartet_progress_requires_all_four_complete(monkeypatch):
    from concurrent.futures import Future
    from types import SimpleNamespace
    monkeypatch.setattr(provider.time, 'monotonic', lambda: 10.0)
    queue = provider._GenerationQueue(foreground_deadlines=True)
    for finishes in [('stop', 'stop'), ('stop', 'stop', 'length', 'stop'), ('stop',) * 4]:
        fake = SimpleNamespace(piece_pair=lambda messages, end: [('x', finish) for finish in finishes])
        gate = provider._NaturalPairGate(fake, queue, 0.1, 65, 180, profile='piece', max_rows=4)
        group = [([{}], Future(), 100) for _ in finishes]
        gate._run(group, 30)
        assert all(request.done() for _, request, _ in group)
        assert queue.completed_piece_quartet == (10 if finishes == ('stop',) * 4 else float('-inf'))


def test_overdue_piece_passes_aged_compact_only_after_a_regular_turn_and_with_plus_slack():
    compact = ticket('compact', 0.0, 12)
    piece = ticket('piece', 0.3, 2)
    plus = ticket('plus', 0.5, 2)
    later = ticket('piece', 0.6, 4)
    def choice(now, last_compact, last_piece, include_plus=True, bounded=True):
        rows = [compact, piece, later] + ([plus] if include_plus else [])
        return provider._mixed_deadline_turn(rows, now, 0, last_compact, last_piece, float('-inf'),
            prefer_ready_piece_four=True, completed_quartet=10.6, bound_piece_wait=bounded)
    assert choice(43.2, 39.4, 34.1) is piece
    assert choice(43.2, 39.4, 34.1, bounded=False) is compact
    assert choice(43.2, 20, 34.1) is compact
    assert choice(43.2, 42, 36) is compact
    assert choice(52, 39.4, 34.1) is plus
    assert choice(52, 39.4, 34.1, include_plus=False) is piece
    assert choice(18, 15, 10, bounded=True) is choice(18, 15, 10, bounded=False)


def test_one_turn_is_reserved_even_when_another_batch_fills_between_wakeups(monkeypatch):
    # A wakes first and defers to B. A second Piece then arrives, so a new
    # election would make B defer to A, leaving a free GPU with no notifier.
    q = provider._GenerationQueue(foreground_deadlines=True, mixed_service_deadlines=True)
    other = ticket('compact', 0, 12)
    piece = [None]
    q.waiting.append(other)
    def check_turn(ready, _timeout):
        assert not ready()
        assert q.reserved is other
        piece.append(None)
        assert not ready()
        return False
    monkeypatch.setattr(q.condition, 'wait_for', check_turn)
    monkeypatch.setattr(q, '_next', lambda: other if len(piece) == 1 else q.waiting[-1])
    assert not q.acquire(lane='piece', cohort=piece, timeout=0.1)
    assert q.reserved is other and q.waiting == [other]


def test_plus_prefill_and_fallback_keep_the_same_total_budget():
    import pytest
    assert provider._wide_plus_options(4, 2048, 4 << 30, 32768) == (512, {'prefill_chunk_size': 1024})
    for count, width, gib in [(4, 2049, 4), (4, 1600, 3), (9, 1024, 6)]:
        with pytest.raises(provider._PairDoesNotFit) as rejected:
            provider._wide_plus_options(count, width, gib << 30, 32768)
        assert rejected.value.fallback_rows == 2


def test_plus_eight_checks_real_headroom_and_each_token_limit():
    import pytest
    for count in range(5, 9):
        for width in (1024, 2048):
            tokens, options = provider._wide_plus_options(count, width, 5 << 30, 32768)
            assert tokens >= 256 and count * (tokens + width) <= 18432
            assert count * options['prefill_chunk_size'] <= 4096
        for width, free, context in [(2049, 6 << 30, 32768), (1024, 4 << 30, 32768),
                                     (2048, (5 << 30) - 1, 32768), (2048, 6 << 30, 2303)]:
            with pytest.raises(provider._PairDoesNotFit) as rejected:
                provider._wide_plus_options(count, width, free, context)
            assert rejected.value.fallback_rows == 4
    assert provider._wide_plus_options(8, 2048, 5 << 30, 2304) == (256, {'prefill_chunk_size': 512})


def test_plus_eight_reserves_four_pairs_without_preempting_the_first_piece():
    compact = ticket('compact', 0, 20)
    piece = ticket('piece')
    plus = ticket('plus', 0, 8)
    def select(now):
        return provider._mixed_deadline_turn([compact, piece, plus], now, 0, 6.2, float('-inf'),
                                            float('-inf'), prefer_ready_piece_four=True, bound_piece_wait=True)
    assert select(6.3) is piece
    assert select(21.9) is piece
    assert select(22) is plus


def test_first_ordinary_turn_after_two_short_groups_with_plus_reserve():
    short, ordinary = ticket('compact', .1, 16), ticket('ordinary_free', .3)
    plus = [ticket('plus', .4, 4), ticket('plus', .5, 4)]
    def choice(now, last_ordinary=float('-inf')):
        return provider._mixed_deadline_turn([short, ordinary, *plus], now, 0, now - .01, 12.9, last_ordinary,
            prefer_ready_piece_four=True, completed_quartet=12.89, bound_piece_wait=True)
    assert choice(13.4) is short
    assert choice(18.9) is ordinary
    assert choice(18.9, last_ordinary=13) is short
    assert choice(20.9) is plus[0]


def test_first_two_fast_turns_protect_second_short_and_then_wide_ordinary():
    ordinary = ticket('ordinary_free', 0, 8)
    first, second = ticket('compact', 0, 20), ticket('compact', 0, 16)
    plus = [ticket('plus', 0, 4) for _ in range(2)]
    def select(now, short, quartet, waiting):
        return provider._mixed_deadline_turn([ordinary, *waiting, *plus], now, 0, short, quartet,
            float('-inf'), prefer_ready_piece_four=True, completed_quartet=quartet)
    for short, quartet in ((6, 11), (11, 5)):
        assert select(11, short, quartet, [first, second]) is first
        assert select(11, short, quartet, [second]) is ordinary
        assert select(16.8, short, quartet, [first, second]) is ordinary
        assert select(18.2, short, quartet, [first, second]) is plus[0]


def test_plus_rendezvous_does_not_hold_the_gpu(monkeypatch):
    queue = provider._GenerationQueue(foreground_deadlines=True, mixed_service_deadlines=True)
    emitted = []
    def generate(messages, end, profile):
        assert queue.held
        return ('ok', 'stop')
    generate.natural_pair = None
    gate = provider._NaturalPairGate(generate, queue, 0.5, 60, float('inf'), lane='plus', short=False)
    def check_wait(predicate, timeout):
        assert not queue.held and not queue.waiting and 0 < timeout <= 0.5
        assert queue.acquire(blocking=False, short=True, lane='compact')
        emitted.append('compact')
        queue.release()
        return False
    monkeypatch.setattr(gate.condition, 'wait_for', check_wait)
    assert gate.submit([], 23)[0] == ('ok', 'stop')
    assert emitted == ['compact'] and not queue.held


def test_plus_collection_yields_to_free_but_not_a_new_map(monkeypatch):
    import pytest
    clock = [0.0]
    monkeypatch.setattr(provider.time, 'monotonic', lambda: clock[0])
    queue = provider._GenerationQueue(foreground_deadlines=True, mixed_service_deadlines=True)
    background = ticket('map', 0, 1)
    def collect():
        assert queue.collecting_plus == 1
        assert not queue.acquire(blocking=False, map_phase=True)
        assert queue.acquire(blocking=False, lane='compact', short=True)
        queue.release()
        queue.waiting.append(background)
        assert queue._next() is None
        clock[0] = 58
        assert queue._next() is background
        queue.waiting.remove(background)
        raise ValueError('aborted')
    with pytest.raises(ValueError, match='aborted'):
        queue.acquire_after_collection(collect, 70)
    assert queue.collecting_plus == 0
    assert queue.acquire(blocking=False, map_phase=True)
    queue.release()


def test_quiet_collection_closes_early_but_a_burst_can_keep_growing(monkeypatch):
    queue = provider._GenerationQueue(foreground_deadlines=True, mixed_service_deadlines=True)
    clock = [20.]
    monkeypatch.setattr(provider.time, 'monotonic', lambda: clock[0])
    def model(*args):
        raise AssertionError('collection only')
    model.natural_pair = None
    gate = provider._NaturalPairGate(model, queue, .5, 60, float('inf'), max_rows=20, lane='compact')
    group = [object()]
    calls = []
    def wait(test, timeout):
        assert 0 < timeout <= .080 and not test()
        calls.append(timeout)
        if len(calls) <= 3:
            clock[0] += .04
            group.append(object())
            return test()
        clock[0] += timeout
        return False
    monkeypatch.setattr(gate.condition, 'wait_for', wait)
    gate._collect(group, 20.5)
    assert len(group) == 4 and len(calls) == 4 and clock[0] < 20.21
    gate._collect(group, 20.22)
    assert abs(clock[0] - 20.22) < .0001
    gate._collect(group, 20.22)
    assert len(calls) == 5


def test_piece_burst_leaves_boundary_for_short_free():
    q = provider._GenerationQueue(foreground_deadlines=True, mixed_service_deadlines=True)
    assert not q.keep_piece_quartets()
    q.serving_lane = 'compact'
    assert q.keep_piece_quartets()
    q.serving_lane = 'ordinary_free'
    q.waiting = [ticket('compact', count=20), ticket('plus', count=8)]
    assert q.keep_piece_quartets()
    q.waiting.pop(0)
    assert not q.keep_piece_quartets()


def test_second_piece_quartet_after_free_preserves_both_compact_turns_and_plus_slack(monkeypatch):
    clock = [0.95]
    monkeypatch.setattr(provider.time, 'monotonic', lambda: clock[0])
    for ordinary_end in (20.26, 22.94):
        q = provider._GenerationQueue(foreground_deadlines=True, mixed_service_deadlines=True,
                                      prefer_ready_piece_four=True)
        first, second, third, fourth = [ticket('compact', i * .24, n)
                                        for i, n in enumerate((20, 20, 20, 16))]
        ordinary = ticket('ordinary_free', .04, 8)
        plus = ticket('plus', .15, 8)
        a, b = ticket('piece', .11), ticket('piece', .56)
        q.waiting = [first, ordinary, a, plus, second, third, b, fourth]
        clock[0] = .95
        for expected, end in [(first, 6.1), (a, 10.2), (second, 16.1),
                              (ordinary, ordinary_end), (b, ordinary_end + 4.9),
                              (plus, ordinary_end + 14.5), (third, ordinary_end + 20.6),
                              (fourth, ordinary_end + 26.0)]:
            row = q._next()
            assert row is expected
            q.waiting.remove(row)
            q.held, q.serving_lane = True, row.lane
            clock[0] = end
            if row.lane == 'piece':
                q.note_completed_piece_quartet()
            q.release()
        assert not q.waiting


def test_second_quartet_requires_current_success_regular_progress_and_real_plus_slack():
    compact = ticket('compact', .48, 20)
    tail = ticket('piece', .56, 4)
    plus = ticket('plus', .15, 8)

    def pick(now, *, duration=4.1, ordinary=19.9, short=compact, piece=tail, active=True, peers=()):
        return provider._mixed_deadline_turn(
            [short, piece, plus, *peers], now, 0, ordinary, 10.2, ordinary,
            prefer_ready_piece_four=True, completed_quartet=10.19,
            bound_piece_wait=active, last_quartet_seconds=duration)

    assert pick(20.26) is tail
    assert pick(20.26, active=False) is compact
    assert pick(20.26, ordinary=0) is compact
    assert pick(20.26, duration=float('inf')) is compact
    assert pick(20.26, piece=ticket('piece', .56, 2)) is compact
    recent = ticket('compact', 11, 20)
    assert pick(20.26, short=recent) is recent
    assert pick(22.94) is tail
    assert pick(22.94, duration=5.8) is plus
    assert pick(23.16) is plus
    assert pick(20.26, peers=[ticket('plus', 1, 2)]) is plus


def test_unsuccessful_piece_pass_clears_recent_duration(monkeypatch):
    clock = [10.2]
    monkeypatch.setattr(provider.time, 'monotonic', lambda: clock[0])
    q = provider._GenerationQueue(foreground_deadlines=True, mixed_service_deadlines=True,
                                  prefer_ready_piece_four=True)
    q.last_compact_finished = 6.1
    q.held, q.serving_lane = True, 'piece'
    q.note_completed_piece_quartet()
    q.release()
    assert abs(q.last_quartet_seconds - 4.1) < .001
    clock[0] = 12.0
    q.held, q.serving_lane = True, 'piece'
    q.release()
    assert q.last_quartet_seconds == float('inf')


def test_one_generation_thread_isolates_each_owner_and_carries_reclaim_on_split():
    from concurrent.futures import ThreadPoolExecutor
    from contextvars import ContextVar
    import threading
    import pytest

    owner = ContextVar('owner', default=None)
    threads = set()

    def generate(value, *, profile='natural'):
        threads.add(threading.get_ident())
        assert owner.get() == value
        owner.set('inside this call only')
        if profile == 'split':
            provider._wide_reclaim_used.set(True)
            raise provider._PairDoesNotFit()
        return value, provider._wide_reclaim_used.get()

    generate.natural_pair = generate
    generate.piece_pair = generate
    marker = provider._wide_reclaim_used.set(False)
    start = owner.set('first')
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            run = provider._on_generation_thread(generate, executor)
            assert run('first') == ('first', False)
            with pytest.raises(provider._PairDoesNotFit):
                run.natural_pair('first', profile='split')
            assert run.piece_pair('first') == ('first', True)
            provider._wide_reclaim_used.set(False)
            owner.set('second')
            assert run('second') == ('second', False)
            assert owner.get() == 'second'
            assert len(threads) == 1 and threading.get_ident() not in threads
    finally:
        provider._wide_reclaim_used.reset(marker)
        owner.reset(start)


def test_mixed_ordinary_prefixes_protect_second_quartet_only_after_compact_turns():
    ordinary, tail, short = ticket('ordinary_free', .04, 8), ticket('piece', .56), ticket('compact', .48, 20)
    plus = ticket('plus', .15, 8)
    def select(now, *, peer='other', last_short=15.5, duration=3.8, plus_rows=(plus,)):
        ordinary.cohort = [([{'content': prefix}], None, None) for prefix in ['public', peer] * 4]
        return provider._mixed_deadline_turn([short, ordinary, tail, *plus_rows], now, 0,
            last_short, 9.7, float('-inf'), prefer_ready_piece_four=True, completed_quartet=9.69,
            bound_piece_wait=True, last_quartet_seconds=duration)
    assert select(15.55) is tail
    assert select(15.55, peer='public') is ordinary
    assert select(15.55, duration=float('inf')) is ordinary
    assert select(15.55, last_short=6.1) is ordinary
    assert select(12.5, last_short=12.49) is ordinary
    assert select(15.55, plus_rows=(plus, ticket('plus', .7, 4))) is plus


def test_idle_addressed_history_keeps_busy_overlap_window(monkeypatch):
    q = provider._GenerationQueue(foreground_deadlines=True, mixed_service_deadlines=True)
    def generate(*args, **kwargs):
        return 'ok', 'stop'
    generate.natural_pair = None
    gate = provider._NaturalPairGate(generate, q, .5, 60, float('inf'), lane='plus', short=False)
    timings = []
    monkeypatch.setattr(gate.condition, 'wait_for', lambda pred, limit: timings.append(limit))
    monkeypatch.setattr(provider, '_PLUS_ONE_PAST_ADDRESSED_WRITER', provider.hashlib.sha256(b'one').hexdigest())
    for held, system in [(False, 'one'), (True, 'one'), (False, 'default')]:
        q.held = held
        gate._collect([([{'content': system}], None, None)], float('inf'))
    assert timings == [.010, .080, .025]


def test_mixed_public_free_turn_requires_cache_both_known_writers_and_plus_reserve(monkeypatch):
    ordinary, plus = ticket('ordinary_free', .04, 8), ticket('plus', .15, 8)
    for name, text in [('_ORDINARY_FREE_WRITER_SHA256', b'plain'), ('_ORDINARY_ADDRESSED_SHA256', b'named')]:
        monkeypatch.setattr(provider, name, provider.hashlib.sha256(text).hexdigest())

    def select(now, second='named', cached=True):
        ordinary.cohort = [([{'content': system}], None, None) for system in ['plain', second] * 4]
        return provider._mixed_deadline_turn([ordinary, plus], now, 0, 15.4, 19.9, float('-inf'),
                                             ordinary_system_cache=cached)

    assert select(20.1) is ordinary
    assert select(20.1, cached=False) is plus
    assert select(20.1, 'unknown') is plus
    assert select(20.1, 'plain') is plus
    assert select(20.66) is plus


def test_public_plus_requires_long_rows_and_matched_shapes_or_one_template(monkeypatch):
    from types import SimpleNamespace
    key = lambda text: provider.hashlib.sha256(text.encode()).hexdigest()
    monkeypatch.setattr(provider, '_PLUS_PUBLIC_LONG', (key('history'), key('other')))
    monkeypatch.setattr(provider, '_PLUS_PUBLIC_SHORT', key('short'))

    def can_share(labels, lengths):
        return provider._plus_prefill_worthwhile(
            [[{'content': text}] for text in labels.split()],
            [{'input_ids': SimpleNamespace(shape=(1, n))} for n in lengths], max(lengths))

    assert can_share('history history history', [1700, 1701, 1600])
    assert can_share('short other history short other history', [411, 1400, 1701, 411, 1400, 1701])
    assert not can_share('history short history short', [1401, 400, 1402, 400])
    assert not can_share('history history other other', [990, 990, 630, 630])
    assert not can_share('history history unknown unknown', [1550, 1550, 1650, 1650])
    assert not can_share('short short short', [1400, 1400, 1400])
    assert not can_share('history history', [1400, 1400])


def test_interleaved_free_plus_keeps_ordinary_free_cohort(monkeypatch):
    q = provider._GenerationQueue(foreground_deadlines=True, mixed_service_deadlines=True)
    clock = [20.]
    monkeypatch.setattr(provider.time, 'monotonic', lambda: clock[0])

    def generate(*args, **kwargs):
        raise AssertionError('collection only')

    generate.natural_pair = None
    gate = provider._NaturalPairGate(generate, q, .5, 60, float('inf'), lane='ordinary_free', max_rows=8)
    group = [object()]

    def wait(received, timeout):
        # Alternating Free and Plus at 11 ms intervals puts the next
        # Free row 22 ms away. Closing at 16 ms splits 5 rows into 1 + 4.
        if len(group) < 5 and timeout >= .022:
            clock[0] += .022
            group.append(object())
            return received()
        clock[0] += timeout
        return False

    monkeypatch.setattr(gate.condition, 'wait_for', wait)
    gate._collect(group, 20.5)
    assert len(group) == 5
    assert clock[0] < 20.18
