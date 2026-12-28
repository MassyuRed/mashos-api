"""A feeling about praise does not supply a physical property of a device."""
from dataclasses import replace
import json

import httpx
import pytest

from cocolon_meaning_experience_engine.answered_observation_scope import _tool_weight_relation
from cocolon_meaning_experience_engine.natural_reply import (
    NaturalReply, QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource, _receive_answered_feelings_in_scope,
)
from test_emlis_premium_watashi_map import (
    _active_application_owner, _mapped_thread, _synthetic_consent as _synthetic_consent,
    choice_sql_source as choice_sql_source, run, sql_source as sql_source,
)


# Recorded natural 9B response to the fictional thread below.
REPLY = (
    '洋裁教室での練習、そして手回しミシンを買うという決断、その時の重さを感じておられましたね。\n'
    '前回まで布の端を縫うところまで試していた練習が、今回は「褒められたのに嬉しくなかった」という複雑な気持ちと結びついています。\n'
    'Emlis は、その「嬉しくなかった」理由が、ミシン自体の重さという物理的な感覚だったこと、そしてそれがあなたの心にも重く響いていたことを受け止めました。\n'
    '褒められたことと、その時の重さが重なって、喜びが薄れたように感じられたその瞬間を、Emlis も確かに感じ取っています。\n'
)
TARGET = '手回しミシン'
PRACTICE = '洋裁教室で手回しミシンを使う練習をしました。'
EARLIER = '前回は布の端を縫うところまで試しました。'
REASON = '替え針が店頭受取の対象だった'
ACTION = f'{REASON}ので、私は{TARGET}を買いました。'
REACTION = '褒められたときは、嬉しくなくて、重く感じたんですね。'


@pytest.mark.parametrize('name, wording', [
    ('手回しミシン', 'ミシン自体の重さ'),
    ('足踏み式ミシン', 'ミシン本体がとても重い'),
    ('電動工具', '本体の重量'),
    ('卓上織り機', '織り機を持つと、重かった'),
    ('家庭用編み機', '重たい編み機'),
    ('一眼レフ', 'カメラが重かった'),
    ('チェロ', '楽器の重さ'),
    ('ノートPC', 'パソコンを運ぶと重たかった'),
    ('小型カメラ', 'カメラそのものの重さ'),
])
def test_only_the_named_device_can_supply_its_short_form(name, wording):
    memo = PRACTICE.replace(TARGET, name)
    action = ACTION.replace(TARGET, name)
    def matches(text, choice):
        return _tool_weight_relation(dict(current=dict(memo=text, memo_action=choice))).search(wording)
    assert matches(memo, action)
    assert not matches('褒められたのに、嬉しくなかった。', action)
    assert not matches(memo, '')


@pytest.mark.parametrize('other_events', ['', '展示に誘われたのに、悲しかった。片づけを頼まれたのに、寂しかった。'])
def test_plus_praise_answer_keeps_history_and_graph_but_not_a_devices_weight(choice_sql_source, monkeypatch, other_events):
    db, owner, current, earlier, later, _, insert, _, calls, _ = _mapped_thread(
        choice_sql_source, monkeypatch, PRACTICE + EARLIER, target=TARGET, positive=REASON,
        negative='替え針が店頭受取の対象ではなかった', prior_calm=True)
    assert 'code' not in db.query("update public.profiles set subscription_tier='plus' where id=$1", [owner])
    insert(current, '0 seconds', PRACTICE + '褒められたのに、嬉しくなかった。' + other_events, ACTION, '平穏')

    def complete(request):
        payload = json.loads(request.content)['messages'][-1]['content']
        assert EARLIER in payload and 'その時は重かった。' in payload
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': REPLY}}]})
    writer = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(complete))

    async def provider(request):
        calls.append(request)
        return await writer(request)

    provider.model = writer.model
    service = _active_application_owner(monkeypatch, provider, 'paid', initial_follow=True)
    opened = run(service.start(owner, current))
    question = opened['pending_question']
    assert '褒められた' in question['text'] and '嬉しくなかった' in question['text']
    params = dict(question_id=question['question_id'], expected_revision=opened['revision'],
                  idempotency_key='praise-answer', answer_text='その時は重かった。')
    result = run(service.answer(owner, opened['thread_id'], **params))
    assert result['state'] == 'COMPLETED' and result['issued_count'] == 1
    assert run(service.get(owner, current)) == result
    reply = result['current_observation']
    assert run(service.answer(owner, opened['thread_id'], **params))['current_observation'] == reply
    assert REACTION in reply['text'] and '布の端を縫うところまで' in reply['text']
    assert not any(word in reply['text'] for word in ('物理的', '重さ', '喜びが薄れた', 'ミシン自体'))
    saved = run(service.store.read(owner, input_id=current))
    last = next(row['payload'] for row in saved['events'] if row['id'] == reply['event_id'])
    assert last['kokoro_comparison']['source_id'] == later and not last.get('watashi_map_reception')
    assert 'code' not in db.query('update public.emotions set is_secret=true where id=$1', [later])
    assert run(service.get(owner, current))['current_observation']['text'] == last['text']
    request, = calls
    source = json.loads(request.material_json)
    assert any(r['input_id'] == earlier and EARLIER in r['original']['memo'] for r in source['past_user_records'])
    draft = NaturalReply(REPLY, writer.model, request.source_prefix_ref)
    for category in (['仕事'], ['生活', '趣味']):
        changed = json.loads(request.material_json)
        changed['current']['category'] = category
        updated = replace(request, material_json=json.dumps(changed))
        response = _receive_answered_feelings_in_scope(draft, updated, final_answer=True)
        assert REACTION in response.text and '布の端' not in response.text
    for authored in ('ミシンは重かった。', '手回しミシン本体の重さを測りました。', '本体の重量は3キロです。'):
        for history in (False, True):
            changed = json.loads(request.material_json)
            note = changed['past_user_records'][0]['original'] if history else changed['current']
            note['memo'] += authored
            updated = replace(request, material_json=json.dumps(changed))
            assert _receive_answered_feelings_in_scope(draft, updated, final_answer=True) is draft
    for phrase in ('「ミシンが重かったから」だったと教えてくださったのですね。',
                   '「重さ」が単なる物理的な重量ではなく、責任感、あるいは期待への重みなのですね。',
                   '周囲の期待を重く感じたのかもしれませんね。',
                   'その重さが身体への直接的な感覚だったのですね。'):
        restored = _receive_answered_feelings_in_scope(replace(draft, text=phrase), request, final_answer=True)
        assert REACTION in restored.text and phrase not in restored.text
    for line in ('「ミシンの重さ」という意味ではないのですね。', 'ミシンが重かったとは書かれていません。', 'ミシンの重さの話ではないのですね。',
                 'その重さが責任感のことだとは限らないのですね。',
                 '褒められたときは、その言葉を重く感じたんですね。'):
        kept = replace(draft, text=line)
        assert _receive_answered_feelings_in_scope(kept, request, final_answer=True) is kept
    for field, value in [('text', '本体の重さのことです。'), ('ai_question_context', '運んだときの重さはどうでしたか？')]:
        changed = json.loads(request.material_json)
        changed['current_answers'][0][field] = value
        updated = replace(request, material_json=json.dumps(changed))
        assert _receive_answered_feelings_in_scope(draft, updated, final_answer=True) is draft


def test_do_not_decide_what_a_person_found_heavy():
    from cocolon_meaning_experience_engine.answered_observation_scope import _new_weight_explanation
    reply = '相手の期待を重く感じたんですね。'
    assert _new_weight_explanation(reply, [dict(memo='発表で褒められました。')])
    assert not _new_weight_explanation(reply, [dict(memo='私には相手の期待が重かった。')])
    assert not _new_weight_explanation('重く感じたんですね。発表では緊張したんですね。', [])
