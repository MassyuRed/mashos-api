"""The worker may advertise a compatible shape. It must never mix the user material."""
import asyncio
from copy import deepcopy
import json
from unittest.mock import patch

import httpx
import pytest
import initial_worker as worker
from cocolon_meaning_experience_engine import natural_reply as wire
from test_emlis_natural_reply_application import _active_application_owner, natural_case, qdb
from test_emlis_q2_application import run


def test_counter_stays_in_its_poller_and_recovers_on_cancellation():
    async def exercise():
        first, second = worker._InitialLoad(), worker._InitialLoad()
        wait = asyncio.Event()
        async def block(_, assignment):
            assert wire._initial_load.get() is assignment
            await wait.wait()
        with patch.object(worker, "_finish", block):
            tasks = [asyncio.create_task(worker._counted_finish(None, group, group))
                     for group in (first, second, first)]
            await asyncio.sleep(0)
            assert wire._initial_load.get() is None
            assert (first.running, second.running) == (2, 1)
            tasks[0].cancel()
            with pytest.raises(asyncio.CancelledError):
                await tasks[0]
            assert (first.running, second.running) == (1, 1)
            wait.set()
            await asyncio.gather(*tasks[1:])
            assert (first.running, second.running) == (0, 0)
    asyncio.run(exercise())


@pytest.mark.parametrize("load_count", (0,1,2,8))
def test_send_only_hint_does_not_change_or_repeat_reply(monkeypatch, natural_case, load_count):
    user, entry, _, _ = natural_case
    packets = []
    def reply(request):
        packets.append(json.loads(request.content))
        return httpx.Response(200, json={"model":wire.QWEN_9B_NATURAL_ALIAS, "choices":[
            {"finish_reason":"stop", "message":{"role":"assistant",
                "content":"会議の資料を読み直して、終わって少し安心できたのですね。"}}]})
    provider = wire.SelfHostedNaturalReplySource(endpoint="https://model.invalid/v1/chat/completions",
        model=wire.QWEN_9B_NATURAL_ALIAS, api_key="synthetic", transport=httpx.MockTransport(reply))
    owner = _active_application_owner(monkeypatch,provider,"paid")
    owner.kokoro_comparison_source = None
    group = worker._InitialLoad()
    group.running = load_count
    context = wire._initial_load.set(group if load_count else None)
    try:
        dto = run(owner.start(user,entry))
        assert dto["state"] == "COMPLETED"
        for _ in range(2):
            assert run(owner.get(user,entry))["current_observation"] == dto["current_observation"]
    finally:
        wire._initial_load.reset(context)
    packet, = packets
    assert packet.get("emlis_batch_eligible") is (True if load_count>1 else None)
    messages = packet["messages"]
    assert wire._free_initial_source_only(messages)
    assert not wire._free_initial_source_only([dict(messages[0],content="different"),messages[1]])
    for change in (dict(scope="PAST_RECORD"),dict(source_updates=[{}]),
                   dict(metadata={"emotions":["自己理解"]}),dict(metadata={"emotions":["喜び"]})):
        data = json.loads(messages[1]["content"])
        data["records"][0].update(change)
        assert not wire._free_initial_source_only([messages[0],dict(messages[1],content=json.dumps(data))])
    data = json.loads(messages[1]["content"])
    data["records"].append(deepcopy(data["records"][0]))
    assert not wire._free_initial_source_only([messages[0],dict(messages[1],content=json.dumps(data))])
