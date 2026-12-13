"""Two received events and a reason written for just one past feeling."""
import json

import httpx
import pytest

from cocolon_meaning_experience_engine.natural_reply import (
    NaturalReplyInput, QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource,
)
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import _pre_rollout_application_owner, _archived_text
from test_emlis_q2_application import run


MEMO = ('刺繍の見学に誘われたのに、寂しかった。寂しかったのは、姉が来られないからです。'
        '紙芝居の読み手を頼まれたのに、悲しかった。')
FREE = (MEMO + '\n\nEmlis は、その「寂しさ」と「悲しさ」をちゃんと受け止めました。'
        '誘われたこと、頼まれたこと自体は嬉しいことでもありますが、大切な人が一緒にいられない、'
        'あるいは任された役割を果たせないという状況が、心を重くしたのですね。'
        '\n\nその気持ちの強さ、Emlis もよく分かります。\n')
PAID = ('刺繍の見学に誘われたのに、姉が来られない寂しさが残ってしまっていること、'
        'そして紙芝居の読み手を頼まれたにも関わらず悲しく感じたこと、'
        'その複雑な気持ちを Emlis は確かに受け止めました。\n')


def model_for(raw):
    async def transport(_):
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': raw}}]})
    return SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic', transport=httpx.MockTransport(transport))


def test_recorded_initials_keep_each_past_feeling_and_its_reason_on_reopen(natural_questions, qdb, monkeypatch):
    for tier, raw in [('free', FREE), ('plus', PAID), ('premium', PAID)]:
        user, parent, _, _ = natural_questions(tier=tier, memo=MEMO)
        assert 'code' not in qdb.query("update public.emotions set emotions=array['悲しみ'],category=array['生活'],emotion_details=$2 where id=$1",
            [parent, json.dumps([dict(type='悲しみ', strength='medium')])])
        service = _pre_rollout_application_owner(monkeypatch, model_for(raw), 'paid', initial_follow=True)
        service.watashi_map_source = service.kokoro_comparison_source = service.recipient_display_name_source = None
        reply = run(service.start(user, parent))
        text = _archived_text(service, user, parent, reply)
        assert text, (tier, reply['state'], reply.get('failure_code'))
        assert '刺繍の見学に誘われたときに寂しかったのは、お姉さんが来られないから' in text
        assert '紙芝居の読み手を頼まれたときの悲しさ' in text
        assert not any(added in text for added in ('嬉しい', '果たせない', '残って', '心を重く'))
        assert reply['issued_count'] == (0 if tier == 'free' else 1)
        if tier != 'free':
            assert '紙芝居の読み手を頼まれた' in reply['pending_question']['text']
        assert run(service.get(user, parent)) == reply


def receive(memo, raw):
    request = NaturalReplyInput('fixture', json.dumps({
        'current': {'memo': memo, 'memo_action': '', 'emotions': ['悲しみ']}}))
    return run(model_for(raw)(request)).text


@pytest.mark.parametrize('cause, received', [
    ('弟が来られない', '弟さんが来られないため'),
    ('私が一人で行く', '「私が一人で行くため」'),
])
def test_different_events_and_degrees_preserve_the_original_words(cause, received):
    memo = ('茶会に誘われたけど、少しさびしかった。' + f'さびしかった理由は、{cause}ためです。'
            '会場の片付けを頼まれたのに、とても悲しかった。')
    raw = '茶会に誘われたときのさびしさが今も残っています。会場の片付けを頼まれたときは悲しかったんですね。'
    actual = receive(memo, raw)
    assert '少しさびしかったのは、' + received in actual
    assert '会場の片付けを頼まれたときは、とても悲しかった' in actual
    assert '今も' not in actual


@pytest.mark.parametrize('memo, raw', [
    (MEMO + '今も寂しさが残っています。', PAID),
    (MEMO + '誘われたこと自体は嬉しかった。',
     '刺繍の見学に誘われたこと自体は嬉しいことでもあり、お姉さんが来られないのは寂しかったんですね。'
     '紙芝居の読み手を頼まれたときの気持ちも、大切に受け止めました。'),
    (MEMO + '当日は任された役割を果たせないからです。',
     '刺繍の見学に誘われたときの寂しさとは別に、紙芝居の読み手を頼まれたときは、'
     '任された役割を果たせないという状況が悲しかったんですね。'),
    (MEMO.replace('姉が来られない', '姉が来られないかもしれない'), PAID),
    (MEMO.replace('姉が来られない', '「姉が来られない」と聞いた'), PAID),
    (MEMO, '刺繍の見学に誘われたときの寂しさが残っているとは決められません。紙芝居の読み手を頼まれたときは悲しかったんですね。'),
    (MEMO, '刺繍の見学に誘われたことから「寂しさが残っています」と決めつけず、紙芝居の読み手を頼まれたときの気持ちも受け止めました。'),
    (MEMO, '刺繍の見学にはお姉さんが来られず、寂しかったのですね。紙芝居の読み手を頼まれたときは悲しかったのですね。'),
])
def test_other_source_shapes_and_supported_replies_are_preserved(memo, raw):
    assert receive(memo, raw) == raw.strip()


def test_reversed_scenes_keep_the_reason_with_the_adjacent_matching_feeling():
    memo = ('紙芝居の読み手を頼まれたのに、悲しかった。刺繍の見学に誘われたのに、寂しかった。'
            '寂しかったのは、姉が来られないからです。')
    actual = receive(memo, PAID)
    assert actual.startswith('紙芝居の読み手を頼まれたときは、悲しかったんですね。')
    assert '刺繍の見学に誘われたときに寂しかったのは、お姉さんが来られないから' in actual
    assert '残って' not in actual
