"""A date suggested by the sender is not an appointment or a question by Emlis."""
from dataclasses import replace
import json

import httpx
import pytest

from cocolon_meaning_experience_engine.diary_tone import received_offer
from cocolon_meaning_experience_engine.natural_reply import (
    GEMMA_4_NATURAL_BACKEND, NaturalReply, NaturalReplyError, QWEN_9B_NATURAL_ALIAS,
    SelfHostedNaturalReplySource, validate_reply)
from test_emlis_diary_own_time import _focused_req
from test_emlis_natural_reply_application import (
    _active_application_owner, natural_case as natural_case, qdb as qdb, run)


NOTE = '昨日は避けられたかもって書いたけど、さっき見直したら私が送ったのは夜中の一時。早とちりしてた。ほっとした。'
EVENT = '昨日送った食事の誘いに奈緒から返事が来た。「行きたい！ 来週はどう？」だって。'
DRAFT = 'ようやく、ほっとできましたね。'


def review(req, draft):
    return received_offer(req, json.loads(req.writer_material_json), follow=draft)


@pytest.mark.parametrize('memo,action,parts', [
    (NOTE, EVENT, ('夜中の一時', '行きたい', '来週')),
    ('ほっとした。', '友人から「参加したい。日曜の午後はどうかな？」と返信が届いた。', ('参加したい', '日曜の午後')),
    ('ほっとした。', '絵里さんから返事がきた。「ぜひ会いたい！明日はどう？」', ('ぜひ会いたい', '明日')),
    ('ほっとした。', '田中さんから私宛てに「行ける！来月ならどう？」と返事が来た。', ('行ける', '来月なら')),
])
def test_only_the_incoming_words_supply_the_proposed_time(memo, action, parts):
    req = _focused_req(memo, action)
    heard = review(req, DRAFT)
    assert heard and not heard.startswith('「') and all(word in heard for word in parts)
    assert heard.count('ほっと') == 1 and '提案' in heard
    assert not any(x in heard for x in ('ようやく', '？', '避け', 'からこそ', '約束', '決ま'))
    assert not review(req, heard)
    assert review(req, 'ほっとしたのですね。') == heard
    reply = NaturalReply(heard, QWEN_9B_NATURAL_ALIAS, req.source_prefix_ref)
    assert validate_reply(reply, req, check_pre_question=True).text == heard
    assert validate_reply(replace(reply, model=GEMMA_4_NATURAL_BACKEND), req).text == heard
    previous = '「ほっとした。」\n\n' + DRAFT
    assert validate_reply(replace(reply, text=previous), req).text == previous
    for changed in (heard + 'よかったです。', heard.replace('提案', '約束'), heard.replace('ほっと', '安心')):
        with pytest.raises(NaturalReplyError):
            validate_reply(replace(reply, text=changed), req)


@pytest.mark.parametrize('memo,action', [
    (NOTE, EVENT.replace('奈緒から', '奈緒に')),
    (NOTE, EVENT.replace('奈緒から', '妹に奈緒から')),
    (NOTE, EVENT.replace('奈緒から', '奈緒から妹宛てに')),
    (NOTE, EVENT.replace('奈緒から', '私から')),
    (NOTE, EVENT.replace('奈緒から', '自分から')),
    (NOTE, EVENT.replace('だって。', 'と私が送った。')),
    (NOTE, EVENT.replace('行きたい', '行きたくない')),
    (NOTE, EVENT.replace('来週', '中止')),
    (NOTE, EVENT.replace('来週はどう', '来週は無理')),
    (NOTE, EVENT.replace('だって。', 'と書こうと思う。')),
    (NOTE, EVENT.replace('来た。', '来なかった。')),
    (NOTE, EVENT + 'やっぱり行けないそうだ。'),
    (NOTE.replace('私が', '妹が'), EVENT),
    (NOTE.replace('私が', '友達が'), EVENT),
    (NOTE.replace('送ったのは', '送ろうとしたのは'), EVENT),
    (NOTE.replace('早とちりしてた', '無関係な話だった'), EVENT),
])
def test_does_not_change_a_sender_or_interpret_an_unbound_proposal(memo, action):
    assert not review(_focused_req(memo, action), DRAFT)


def test_excludes_other_context_and_keeps_an_independent_response():
    req = _focused_req(NOTE, EVENT)
    assert not review(replace(req, eius_reread=True), DRAFT)
    assert not review(replace(req, recipient_display_name_call='さくらさん'), DRAFT)
    assert not review(req, '送った時刻を確かめたんですね。')
    assert not review(req, DRAFT + 'どうでしょうか。')
    assert not review(_focused_req(NOTE, EVENT, '悲しみ'), DRAFT)
    assert not review(replace(req, material_json=_focused_req(NOTE, '別の出来事。').material_json), DRAFT)


@pytest.mark.parametrize('draft', ['ようやく、ほっとできましたね。', 'ほっとしたのですね。'])
def test_free_keeps_proposal_separate_from_a_decision_through_save_and_reread(natural_case, monkeypatch, qdb, draft):
    user, rid, _, _ = natural_case
    qdb.query("update public.emotions set memo=$2,memo_action=$3,category=array['人間関係'] where id=$1",
              [rid, NOTE, EVENT])
    sent = []

    def infer(request):
        sent.append(json.loads(request.content)['messages'][-1]['content'])
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': draft}}]})

    provider = SelfHostedNaturalReplySource(endpoint='https://test.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic', transport=httpx.MockTransport(infer))
    owner = _active_application_owner(monkeypatch, provider, 'paid', initial_follow=True)
    owner.natural_questions_enabled = False
    dto = run(owner.start(user, rid))
    assert dto['state'] == 'COMPLETED' and dto['pending_question'] is None
    heard = dto['current_observation']['text']
    assert '夜中の一時' in heard and '来週' in heard and '提案' in heard
    assert heard.count('ほっと') == 1 and 'ようやく' not in heard and '？' not in heard and '「' not in heard
    assert run(owner.get(user, rid))['current_observation'] == dto['current_observation']
    assert len(sent) == 1
