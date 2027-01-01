"""A prior question about a detail is not knowledge of what a listener thought."""
from dataclasses import replace
import json

import pytest

from cocolon_meaning_experience_engine.personal_detail import guidance, receive
from cocolon_meaning_experience_engine.observation_focus import focus_messages
from emlis_thread_service import _shared_reaction_before_feeling
from test_emlis_diary_alignment import request_for


_MEMO = 'あれだけ悩んで決めた最後のひと言、帰り道に友達が何度も言ってた。思い出すと笑っちゃう。'
_EVENT = '友達に書いたばかりの小話を読んでもらった。'
_BEFORE = 'あのオチで本当にいいのかな。'
_WRITING = '小話を二通り書いてみた。'


def pair(memo=_MEMO, event=_EVENT, previous=_BEFORE, action=_WRITING):
    current = request_for(memo, event)
    prior = request_for(previous, action)
    writer = json.loads(current.writer_material_json)
    records = writer['records']
    record, = json.loads(prior.writer_material_json)['records']
    records.append(dict(record, scope='PAST_RECORD'))
    source = json.loads(current.material_json)
    source['past_user_records'] = [dict(input_id='previous', original=json.loads(prior.material_json)['current'])]
    return source, replace(current, material_json=json.dumps(source), writer_material_json=json.dumps(writer),
                           eius_record_ids=('previous',))


def test_only_a_reading_instruction_changes_neither_record_nor_identity():
    source, request = pair()
    guided = guidance(source, request)
    assert guided and '相手' in guided and '迷い' in guided
    assert not any(w in guided for w in ('オチ', '小話', '友達', 'ひと言'))
    messages = [dict(role='system', content='old'), dict(role='user', content=request.writer_material_json)]
    new = focus_messages(messages, request)
    assert new[0]['content'] == 'old\n' + guided
    assert new[1]['content'] == request.writer_material_json
    assert json.loads(request.material_json) == source


@pytest.mark.parametrize('change', [
    dict(previous='オチを決めた。'), dict(action='友達と散歩した。'),
    dict(memo='姉が迷って残したところを友達が見ていた。'), dict(memo='迷って決めたいことがある。'),
    dict(memo='迷って選んだら友達に見せる。'), dict(memo='兄は悩んで決めたのだそうだ。'),
    dict(previous='友達が「迷っている」と言った。'), dict(memo='冗談で迷って決めたと言った。'),
])
def test_unrelated_earlier_material_and_other_peoples_decisions(change):
    source, request = pair(**change)
    assert not guidance(source, request)


@pytest.mark.parametrize('data', ['current_answers', 'interpretation_corrections', 'user_frame_feedback',
                                  'watashi_map_reception', 'kokoro_comparison'])
def test_do_not_override_another_reader(data):
    source, request = pair()
    assert not guidance(dict(source, **{data: [{}]}), request)
    assert not guidance(source, replace(request, eius_context_json='{}'))
    assert not guidance(source, replace(request, eius_reread=True))
    assert not guidance(source, replace(request, eius_record_ids=('other',)))


@pytest.mark.parametrize('field', ['memo', 'memo_action', 'category', 'is_secret', 'emotion_details'])
def test_a_stale_or_private_prior_entry_does_not_qualify(field):
    source, request = pair()
    source['past_user_records'][0]['original'][field] = True if field == 'is_secret' else '別のこと'
    assert not guidance(source, request)


def test_use_only_an_exact_unique_prior_clause_and_remove_unwritten_inference():
    source, request = pair()
    draft = ('さっきは「あのオチで本当にいいのかな」と悩んで決めたひと言を、友達が何度も言ってくれたのですね。'
             'その気持ちが伝わったのですね。')
    assert receive(draft, source, request) == '以前は「あのオチで本当にいいのかな」と悩んで決めたひと言を、友達が何度も言ってくれたのですね。'
    assert not receive(draft.replace('本当に', '絶対に'), source, request)
    source, request = pair(previous=_BEFORE * 2)
    assert not receive(draft, source, request)


@pytest.mark.parametrize('word', ['お気に入り', '好き', '大切に使う'])
def test_stated_preference_is_not_an_invented_one(word):
    memo = '使いやすいのがうれしい。' + word + '。'
    req = request_for(memo, '初めて家で使った。')
    assert not receive('使いやすいのがうれしいですね。お気に入りなのですね。', json.loads(req.material_json), req)


@pytest.mark.parametrize('pronoun', ['私', '僕', '自分'])
def test_do_not_isolate_a_bare_feeling_from_the_discovery(pronoun):
    assert _shared_reaction_before_feeling(f'同じところで笑うのは{pronoun}だけじゃなかった。ちょっと嬉しい。')
    assert not _shared_reaction_before_feeling('ちょっと嬉しい。')


@pytest.mark.parametrize('feeling', ['わくわく', 'ウキウキ'])
def test_thought_and_observation_do_not_prove_that_a_change_worked(feeling):
    memo = f'そこを開けた！しかももう一度そっと。見てる私のほうが{feeling}した。'
    event = '姪が絵本の花屋の戸を開けた。'
    work = '絵本の花屋の戸に印をつけた。'
    prior = 'この戸は開けられるかなあ。'
    draft = '絵本の工夫が実を結びましたね。'
    assert receive(draft, *pair(memo, event, prior, work)) == (
        f'以前、「この戸は開けられるかなあ」と書いていましたね。'
        f'「しかももう一度そっと」のところを読んで、Emlisまで{feeling}しました。')
    assert not receive(draft, *pair(memo, event, prior, '絵本に印をつけた。'))
    assert not receive(draft, *pair(memo, event, prior + prior, work))
    assert not receive(draft, *pair(memo.replace('私', '姪'), event, prior, work))
    assert not receive(draft, *pair(memo.replace('そっと', 'なら'), event, prior, work))


def test_do_not_turn_a_prior_record_into_something_that_just_happened():
    memo = '私も混ざっていいんだな。次の水曜が楽しみ。'
    event = 'みんなが合唱団に誘ってくれた。'
    prior = '家なら歌える。人がいると少し緊張する。'
    work = '合唱団の課題曲を練習した。'
    draft = '先ほどは緊張していたけれど、合唱団の誘いに「私も混ざっていいんだな」と思えたんですね。'
    assert receive(draft, *pair(memo, event, prior, work)) == (
        '以前は「人がいると少し緊張する」と書いていましたね。'
        '今回のお誘いに「私も混ざっていいんだな」と感じて、次の水曜が楽しみなんですね。')
    assert not receive(draft, *pair(memo, 'さっき' + event, prior, work))
    assert not receive(draft, *pair(memo, event, prior, '家で歌った。'))
    assert not receive(draft, *pair(memo, event + '断った。', prior, work))


@pytest.mark.parametrize('who', ['姉', '兄ちゃん', '友達'])
def test_comparison_is_not_exclusive_even_when_the_other_person_speaks(who):
    memo = f'私のほうがよく覚えてると思ってた。写真一枚で{who}にもわかるんだね。ちょっとうれしい。'
    event = f'{who}が写真を見て「昔の家だ」って。'
    draft = '自分だけが覚えていると思ったのに、とても嬉しいのですね。'
    result = receive(draft, *pair(memo, event))
    assert result and '私のほうがよく' in result and 'だけ' not in result and 'ちょっと' in result
    assert not receive(draft, *pair(memo.replace('ほうが', 'ほうだけが'), event))
    assert not receive(draft, *pair(memo, event.replace('昔の家だ', '訂正した')))


def test_bare_recollection_supplies_no_time_and_needs_distinct_details():
    draft = '曲を編集していたんですね。さっきまで音程や速さの調整をしていましたね。'
    assert receive(draft, *pair(action='曲の音程と速さの調整をした。')) is None
    draft = draft.replace('速さ', '速度')
    assert '以前、音程' in receive(draft, *pair(action='曲の音程と速度を直した。'))
    assert not receive(draft, *pair(action='さっき曲の音程と速度を直した。'))


def test_sample_preference_does_not_establish_another_item_as_a_favourite():
    draft = '自分の食器を使える喜びが伝わります。お気に入りなのですね。'
    args = ('食器を使えるのがうれしい。', '初めて使った。')
    assert receive(draft, *pair(*args, '見本の方が好きだけど。')) == '自分の食器を使える喜びが伝わります。'
    assert not receive(draft, *pair(*args, '自分の食器が好きだ。'))
