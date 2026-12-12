"""Wide Piece keeps schema, source, completion, and fallback per request."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from hashlib import sha256
import http.client
import json
import threading
import time

import pytest

from test_natural_pair_provider import provider


SYSTEM = "synthetic frozen Piece writer"


def piece_packet(owner, *, slots=1, deadline=None):
    block = {f"memo_{i}": dict(source_id=owner, source_role="ORIGINAL_INPUT",
             field_path="memo", literal=f"{owner} wrote field {i}") for i in range(slots)}
    material = {"core": "piece", "task": "PIECE_MODEL_BODY",
                "control": {"realization_profile": "piece.cmee_realization.v3",
                    "source_stage": "normal_observation", "format_type": "short_essay",
                    "requested_format": None, "content_selection": {}, "field_slots": block},
                "sources": [{"role": "ORIGINAL_INPUT", "source_id": owner, "parent_record_id": None}]}
    packet = dict(model=provider.QWEN_9B_NATURAL_ALIAS, stream=False, max_tokens=2048, temperature=0,
                 candidate_format=provider.PIECE_CANDIDATE_FORMAT,
                 chat_template_kwargs={"enable_thinking": False},
                 messages=[dict(role="system", content=SYSTEM),
                           dict(role="user", content=json.dumps(material))])
    if deadline is not None:
        packet["deadline_seconds"] = deadline
    return packet


def unplanned_packet(owner, *, slots=1, memo_only=False):
    packet = piece_packet(owner, slots=slots)
    messages = packet["messages"]
    material = json.loads(messages[1]["content"])
    control = material["control"]
    del control["content_selection"]
    control.update(model_body_only=True, source_selections_are_not_written_propositions=True,
                   authorship="USER_OWNED_COCOLON_SHAPED", language="ja", block_partition=[])
    if memo_only:
        control["original_memo_only"] = True
        messages[0]["content"] = "alternate memo only"
    memo = ""
    for slot in control["field_slots"].values():
        if memo:
            memo += "\n"
        start = len(memo)
        memo += slot["literal"]
        span = dict(source_id=owner, field_path="memo", scalar_start=start, scalar_end=len(memo))
        control["block_partition"].append(span)
        slot.update(span)
    material["sources"][0].update(original=dict(id=owner, memo=memo), text_fields=dict(memo=memo))
    messages[1]["content"] = json.dumps(material)
    return packet


def source_body(messages):
    control = json.loads(messages[1]["content"])["control"]
    return json.dumps({"field_blocks": {key: value["literal"]
                                        for key, value in control["field_slots"].items()}})


class FakePiece:
    def __init__(self, exhaust=None):
        self.exhaust = exhaust
        self.batches = []
        self.single = []

    def __call__(self, messages, end, *, profile):
        assert profile == "piece" and time.monotonic() < end
        answer = source_body(messages)
        self.single.append(answer)
        return answer, "stop"

    def piece_pair(self, messages, end):
        rows = [source_body(row) for row in messages]
        self.batches.append(rows)
        return [(row, "batch_output_limit" if len(rows) > 2 and self.exhaust
                  and self.exhaust in row else "stop") for row in rows]


def send(port, packet):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=4)
    try:
        conn.request("POST", "/v1/chat/completions", json.dumps(packet), {
            "Authorization": "Bearer natural-test", "Content-Type": "application/json"})
        res = conn.getresponse()
        return res.status, dict(res.getheaders()), json.loads(res.read())
    finally:
        conn.close()


def parallel(port, packets):
    start = threading.Barrier(len(packets), timeout=2)

    def submit(packet):
        start.wait()
        return send(port, packet)

    with ThreadPoolExecutor(max_workers=len(packets)) as executor:
        return list(executor.map(submit, packets))


def assert_bodies(packets, responses):
    for packet, (status, _, reply) in zip(packets, responses, strict=True):
        assert status == 200
        assert reply["candidate_format"] == provider.PIECE_CANDIDATE_FORMAT
        choice, = reply["choices"]
        assert choice["finish_reason"] == "stop"
        assert choice["message"]["content"] == source_body(packet["messages"])


@pytest.mark.parametrize(("wide", "expected"), [(False, [2, 2]), (True, [4])])
@pytest.mark.parametrize("unplanned", [False, True])
def test_piece_quartet_http_uses_distinct_source_slot_schemas(monkeypatch, wide, expected, unplanned):
    monkeypatch.setattr(provider, "_PIECE_MEMO_ONLY_SHA256", sha256(b"alternate memo only").hexdigest())
    monkeypatch.setattr(provider, "_PIECE_WIDE_WRITER_SHA256", sha256(SYSTEM.encode()).hexdigest())
    gen = FakePiece()
    options = dict(api_key="analysis-test", model_name="analysis", deadline=float("inf"),
                   max_requests=0, piece_pair_window_ms=150, piece_four=wide,
                   natural_reply={"model_name": provider.QWEN_9B_NATURAL_ALIAS, "api_key": "natural-test"})
    handler = provider.make_handler(gen, **options)
    server = provider._ServingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        if unplanned:
            packets = [unplanned_packet(f"owner-{i}", slots=count, memo_only=i >= 2)
                       for i, count in enumerate((1, 2, 2, 1))]
        else:
            packets = [piece_packet(f"owner-{i}", slots=1 + i % 3) for i in range(4)]
        responses = parallel(server.server_port, packets)
        assert_bodies(packets, responses)
        assert [len(batch) for batch in gen.batches] == expected
        for _, headers, _ in responses:
            assert int(headers["X-Emlis-Batch-Size"]) == expected[0]
        explicit = piece_packet("owner-explicit-deadline", deadline=2)
        assert_bodies([explicit], [send(server.server_port, explicit)])
        assert gen.single == [source_body(explicit["messages"])]
    finally:
        server.shutdown()
        thread.join(2)
        server.server_close()


def test_unplanned_quartet_requires_exact_saved_spans(monkeypatch):
    monkeypatch.setattr(provider, "_PIECE_WIDE_WRITER_SHA256", sha256(SYSTEM.encode()).hexdigest())
    messages = unplanned_packet("owner", slots=2)["messages"]
    material = json.loads(messages[1]["content"])
    assert provider._wide_piece_source_id(messages, material) == "owner"
    for path, value in (
            (("control", "content_selection"), None),
            (("control", "model_body_only"), False),
            (("control", "source_selections_are_not_written_propositions"), False),
            (("control", "authoring_constraints"), {}),
            (("control", "block_partition"), []),
            (("control", "block_partition", 0, "source_id"), "other"),
            (("control", "block_partition", 0, "scalar_start"), False),
            (("control", "block_partition", 1, "scalar_end"), 999),
            (("control", "field_slots", "memo_0", "scalar_start"), False),
            (("control", "field_slots", "memo_1", "literal"), "other"),
            (("sources", 0, "original", "id"), "other"),
            (("sources", 0, "text_fields", "memo"), "other")):
        changed = deepcopy(material)
        target = changed
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value
        assert provider._wide_piece_source_id(messages, changed) is None, path
    source = material["sources"][0]
    source["original"]["memo"] = source["text_fields"]["memo"] = source["original"]["memo"].replace("\n", "文")
    assert provider._wide_piece_source_id(messages, material) is None


def test_source_stage_and_prefill_admission(monkeypatch):
    monkeypatch.setattr(provider, "_PIECE_WIDE_WRITER_SHA256", sha256(SYSTEM.encode()).hexdigest())
    messages = piece_packet("owner-1", slots=2)["messages"]
    material = json.loads(messages[1]["content"])
    assert provider._wide_piece_source_id(messages, material) == "owner-1"
    for name, override in (("source_stage", "pre_question_observation"), ("layout_fit_max_characters", 30),
                           ("authoring_constraints", {}), ("original_memo_only", True)):
        changed = deepcopy(material)
        changed["control"][name] = override
        assert not provider._wide_piece_source_id(messages, changed)
    changed = deepcopy(material)
    changed["control"]["field_slots"]["memo_1"]["source_id"] = "owner-2"
    assert not provider._wide_piece_source_id(messages, changed)

    gib = 1024 ** 3
    budget, options = provider._wide_piece_options(4, 2304, 4 * gib, 8192)
    assert 4 * (2304 + budget) == 10240 and 4 * options["prefill_chunk_size"] == 4096
    for shape in [(5, 1800, 4 * gib, 8192), (4, 2305, 4 * gib, 8192),
                  (4, 1800, 3 * gib, 8192), (4, 1800, 4 * gib, 1900)]:
        with pytest.raises(provider._PairDoesNotFit) as blocked:
            provider._wide_piece_options(*shape)
        assert blocked.value.fallback_rows == 2 and not blocked.value.started


def test_three_memo_slots_keep_source_identity_and_existing_memo_only_limit(monkeypatch):
    monkeypatch.setattr(provider, "_PIECE_WIDE_WRITER_SHA256", sha256(SYSTEM.encode()).hexdigest())
    messages = piece_packet("owner-3", slots=3)["messages"]
    material = json.loads(messages[1]["content"])
    assert provider._wide_piece_source_id(messages, material) == "owner-3"
    for field, bad in (("source_id", "other"), ("source_role", "SUPPLEMENTAL_ANSWER"),
                       ("field_path", "memo_action"), ("literal", ""), ("literal", "文" * 129)):
        changed = deepcopy(material)
        changed["control"]["field_slots"]["memo_2"][field] = bad
        assert provider._wide_piece_source_id(messages, changed) is None
    changed = deepcopy(material)
    slots = changed["control"]["field_slots"]
    slots["memo_3"] = slots.pop("memo_2")
    assert provider._wide_piece_source_id(messages, changed) is None
    messages[0]["content"] = "alternate memo only"
    monkeypatch.setattr(provider, "_PIECE_MEMO_ONLY_SHA256", sha256(messages[0]["content"].encode()).hexdigest())
    material["control"]["original_memo_only"] = True
    assert provider._wide_piece_source_id(messages, material) is None
    del material["control"]["field_slots"]["memo_2"]
    assert provider._wide_piece_source_id(messages, material) == "owner-3"


def test_three_slot_quartet_preserves_decode_budget_and_pair_fallback(monkeypatch):
    monkeypatch.setattr(provider, "_PIECE_WIDE_WRITER_SHA256", sha256(SYSTEM.encode()).hexdigest())
    rows = [piece_packet(f"owner-{i}", slots=slots)["messages"] for i, slots in enumerate((1, 2, 3, 1))]
    free = 7 * 1024 ** 3 // 2
    for width, expected in ((2371, 189), (2432, 128)):
        budget, options = provider._wide_piece_check(rows, width, 8192)(free)
        assert budget == expected and len(rows) * (width + budget) == 10240
        assert len(rows) * options["prefill_chunk_size"] == 4096
    for group, width, context, memory in (
            (rows, 2433, 8192, free), (rows[:3], 2433, 8192, free),
            (rows, 2371, 2498, free), (rows, 2371, 8192, free - 1),
            (rows[:2] + rows[3:], 2371, 8192, free), (rows[:3] + rows[:1], 2371, 8192, free)):
        with pytest.raises(provider._PairDoesNotFit) as blocked:
            provider._wide_piece_check(group, width, context)(memory)
        assert blocked.value.fallback_rows == 2 and not blocked.value.started


def test_quartet_parser_padding_and_timeout_do_not_change_peer_completion():
    visible = [[0, 20], [21, 22], [0, 23], [24, 25]]
    seen = []

    def choices(index, batch, sent):
        assert batch == 0 and sent[:2] == visible[index]
        seen.append(index)
        return [index + 1, 9]

    prefixes = [lambda b, s, i=i: choices(i, b, s) for i in range(4)]
    allow = provider._piece_pair_prefix(prefixes, 2, {9}, {0}, make_indices=tuple)
    for i, prompt in enumerate(visible):
        assert allow(i, prompt) == [i + 1, 9]
    assert allow(0, visible[0] + [9]) == [9]
    assert allow(1, visible[1] + [2]) == [2, 9]
    assert allow(2, visible[2] + [3]) == [3, 9]
    assert allow(3, visible[3] + [4]) == [4, 9]
    assert allow(0, visible[0] + [9, 0]) == [9]
    assert allow(2, visible[2] + [3, 9]) == [9]
    with pytest.raises(provider._PairDoesNotFit) as wrong_row_token:
        allow(1, visible[1] + [2, 4])
    assert wrong_row_token.value.started
    assert seen == [0, 1, 2, 3, 1, 2, 3]

    class Decoder:
        def decode(self, tokens, **options):
            return "".join(str(token) for token in tokens)

    rows = [[1, 9, 0], [2, 2, 2], [3, 9, 0], [4, 4, 9]]
    assert provider._natural_pair_results(rows, {9}, True, Decoder(), expected_count=4) == [
        ("1", "stop"), ("222", "length"), ("3", "stop"), ("44", "length")]


def test_quartet_output_budget_retries_only_that_piece():
    gen = FakePiece(exhaust="owner-2")
    gate = provider._NaturalPairGate(gen, threading.Lock(), .2, 1.5, float("inf"),
                                    profile="piece", max_rows=4)
    packets = [piece_packet(f"owner-{i}") for i in range(4)]
    barrier = threading.Barrier(4, timeout=2)

    def submit(packet):
        barrier.wait()
        return gate.submit(packet["messages"], 1)

    with ThreadPoolExecutor(max_workers=4) as pool:
        outputs = list(pool.map(submit, packets))
    assert [len(batch) for batch in gen.batches] == [4]
    assert gen.single == [source_body(packets[2]["messages"])]
    for i, ((visible, finish), headers) in enumerate(outputs):
        assert (visible, finish) == (source_body(packets[i]["messages"]), "stop")
        assert headers == {} if i == 2 else headers["X-Emlis-Batch-Size"] == "4"


def test_piece_indices_are_row_local_and_refreshed_on_changed_tokens():
    options = list(range(5000))
    calls, builds = [], []
    def parser(batch, sent):
        calls.append(tuple(sent))
        return [1, 2, 3] if sent[-1] == 9 else options
    def convert(tokens):
        builds.append(tuple(tokens))
        return builds[-1]
    allow = provider._piece_pair_prefix([parser, parser], 1, {5500}, {0, 4}, make_indices=convert)
    first = allow(0, [42])
    assert first == tuple(x for x in options if x not in (0, 4))
    assert allow(1, [43]) == first and len(builds) == 2
    assert allow(0, [42, 8]) is first
    assert allow(0, [42, 8, 9]) == [1, 2, 3]
    assert allow(0, [42, 8, 9, 1]) is first and len(builds) == 2
    options[-1] = 5100
    assert allow(0, [42, 8, 9, 1, 2])[-1] == 5100 and len(builds) == 3
    assert len(calls) == 6
    with pytest.raises(provider._PairDoesNotFit):
        allow(0, [42, 8, 9, 1, 2, 4999])
    with pytest.raises(provider._PairDoesNotFit):
        allow(1, [43, 4])
    assert first[-1] == 4999


def test_eight_pieces_keep_each_schema_and_split_on_low_memory(monkeypatch):
    monkeypatch.setattr(provider, "_PIECE_WIDE_WRITER_SHA256", sha256(SYSTEM.encode()).hexdigest())
    packets = [piece_packet(f"person-{i}", slots=1+i%3) for i in range(8)]
    rows = [packet["messages"] for packet in packets]
    minimum = 11 * (1 << 29)
    for count in range(5, 9):
        budget, opts = provider._wide_piece_check(rows[:count], 2432, 8192)(minimum)
        assert count * (2432 + budget) <= 20480 and budget >= 128
        assert count * opts["prefill_chunk_size"] <= 4096
    for width, context, free in [(2433, 8192, minimum), (2371, 2498, minimum), (2371, 8192, minimum-1)]:
        with pytest.raises(provider._PairDoesNotFit) as exc:
            provider._wide_piece_check(rows, width, context)(free)
        assert exc.value.fallback_rows == 4
    with pytest.raises(provider._PairDoesNotFit):
        provider._wide_piece_check(rows[:7]+rows[:1], 2000, 8192)
    gen = FakePiece()
    handler = provider.make_handler(gen, api_key="analysis-test", model_name="analysis", deadline=float("inf"),
        max_requests=0, piece_pair_window_ms=450, piece_four=True, piece_eight=True,
        natural_reply={"model_name": provider.QWEN_9B_NATURAL_ALIAS, "api_key": "natural-test"})
    with provider._ServingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            replies = parallel(server.server_port, packets)
            assert_bodies(packets, replies)
            assert all(reply[1]['X-Emlis-Batch-Size'] == '8' for reply in replies)
            paired = gen.piece_pair
            def limited(messages, end):
                if len(messages) > 4:
                    provider._wide_piece_check(messages, 2371, 8192)(minimum-1)
                return paired(messages, end)
            gen.piece_pair = limited
            # The gate holds a bound method, replace it before the next handler is created.
            second = provider.make_handler(gen, api_key="analysis-test", model_name="analysis", deadline=float("inf"),
                max_requests=0, piece_pair_window_ms=450, piece_four=True, piece_eight=True,
                natural_reply={"model_name": provider.QWEN_9B_NATURAL_ALIAS, "api_key": "natural-test"})
            server.RequestHandlerClass = second
            assert_bodies(packets, parallel(server.server_port, packets))
            assert [len(batch) for batch in gen.batches] == [8, 4, 4]
        finally:
            server.shutdown()
            thread.join(2)


def test_piece_checks_the_same_copy_as_its_own_enforcer():
    from types import SimpleNamespace
    calls = []
    def prefix(owner):
        def get_allowed_tokens(history):
            calls.append((owner, history))
            return SimpleNamespace(allowed_tokens=[owner, 9, 0])
        return SimpleNamespace(token_enforcer=SimpleNamespace(get_allowed_tokens=get_allowed_tokens))
    allow = provider._piece_pair_prefix([prefix(1), prefix(2)], 2, {9}, {0},
                                        make_indices=tuple, token_lists=True)
    def ids(*values):
        return SimpleNamespace(tolist=lambda: list(values))
    assert allow(0, ids(7, 8)) == [1, 9]
    assert allow(1, ids(3, 4)) == [2, 9]
    assert allow(1, ids(3, 4, 2)) == [2, 9]
    assert allow(0, ids(7, 8, 9)) == [9]
    with pytest.raises(provider._PairDoesNotFit):
        allow(1, ids(3, 4, 2, 1))
    assert calls == [(1, [7, 8]), (2, [3, 4]), (2, [3, 4, 2])]


class OpeningTokenizer:
    def encode(self, text, *, add_special_tokens):
        assert not add_special_tokens and text == '{"field_blocks":{"memo_0":"'
        return [10, 11, 12]

    def decode(self, tokens, **kwargs):
        assert tokens == [10, 11, 12]
        return provider._PIECE_JSON_OPENING


def test_only_the_exact_original_memo_can_seed_its_json_opening(monkeypatch):
    monkeypatch.setattr(provider, "_PIECE_WIDE_WRITER_SHA256", sha256(SYSTEM.encode()).hexdigest())
    monkeypatch.setattr(provider, "_PIECE_MEMO_ONLY_SHA256", sha256(b"alternate memo only").hexdigest())
    rows = [unplanned_packet(f"user-{i}", slots=1 + i % 3, memo_only=i == 0)["messages"]
            for i in range(8)]

    def seed(messages, width=1600, budget=2048, eos=(9,), invalid=()):
        return provider._piece_opening_tokens(messages, OpeningTokenizer(), width, budget, eos, invalid)

    for n in (1, 2, 4, 8):
        assert seed(rows[:n]) == [10, 11, 12]
    assert not seed([rows[0], rows[0]])
    assert not seed(rows, width=2431)
    assert not seed(rows[:2], width=2560)
    assert not seed(rows, width=511)  # do not cross the unchunked prefill bound
    assert not seed(rows, budget=129)
    assert not seed(rows, eos=(11,))
    assert not seed(rows, invalid=(12,))
    assert not seed([piece_packet('unbound')["messages"]])
    for change in (lambda m: m['control'].update(active_source_update=True),
                   lambda m: m['control'].update(interpretation_correction={}),
                   lambda m: m['sources'][0].update(role='SUPPLEMENTAL_ANSWER'),
                   lambda m: m['sources'][0]['original'].update(memo='changed'),
                   lambda m: m['control']['field_slots']['memo_0'].update(literal='changed'),
                   lambda m: m['control']['field_slots']['memo_0'].update(field_path='memo_action')):
        other = deepcopy(rows[-1])
        data = json.loads(other[1]['content'])
        data['control']['content_selection'] = {}
        change(data)
        other[1]['content'] = json.dumps(data)
        assert not seed(rows[:-1] + [other])
    rows[-1][0]['content'] += ' changed'
    assert not seed(rows)


@pytest.mark.parametrize('size', [1, 2, 4, 8])
def test_piece_opening_preserves_private_prompts_masks_budgets_and_parser_positions(size):
    from types import SimpleNamespace

    class Matrix(list):
        def tolist(self):
            return deepcopy(list(self))
        @property
        def shape(self):
            return len(self), len(self[0])
        def new_tensor(self, values):
            return Matrix(values)
        def expand(self, rows, width):
            assert width == self.shape[1]
            return Matrix(self * rows)
        def new_ones(self, shape):
            return Matrix([[1] * shape[1] for _ in range(shape[0])])

    def cat(parts, dim):
        assert dim == 1
        return Matrix([a + b for a, b in zip(*parts, strict=True)])

    torch = SimpleNamespace(cat=cat)
    ids = Matrix([[0 if i % 2 else 1, 30 + i] for i in range(size)])
    masks = Matrix([[int(bool(a)), 1] for a, _ in ids])
    batch = dict(input_ids=ids, attention_mask=masks)
    original = deepcopy(batch)
    calls = []

    def enforcer(i, reject):
        def get_allowed_tokens(history):
            calls.append((i, history))
            token = [10, 11, 12, 50 + i, 9][len(history) - 2]
            return SimpleNamespace(allowed_tokens=[99 if reject and token == 11 else token])
        return SimpleNamespace(token_enforcer=SimpleNamespace(get_allowed_tokens=get_allowed_tokens))

    def make(reject=False):
        return provider._piece_pair_prefix([enforcer(i, reject and i == size - 1) for i in range(size)],
                                          2, {9}, set(), make_indices=tuple, token_lists=True)

    opening = [10, 11, 12]
    prefixed, remaining, allow = provider._prefill_piece_opening(batch, opening, 256, make(), make, torch)
    assert remaining == 253 and batch == original
    assert calls == [(i, ids[i] + opening[:n]) for i in range(size) for n in range(3)]
    for i, history in enumerate(prefixed['input_ids']):
        assert history == ids[i] + opening
        assert prefixed['attention_mask'][i] == masks[i] + [1, 1, 1]
        assert allow(i, history) == [50 + i]
        with pytest.raises(provider._PairDoesNotFit):
            allow(i, history + [51 + i])
        assert allow(i, history + [50 + i]) == [9]
    # A refusal on the final row discards every advanced parser.
    bad = make(reject=True)
    untouched, budget, restarted = provider._prefill_piece_opening(batch, opening, 256, bad, make, torch)
    assert untouched is batch and budget == 256 and restarted is not bad
    assert all(restarted(i, ids[i]) == [10] for i in range(size))
