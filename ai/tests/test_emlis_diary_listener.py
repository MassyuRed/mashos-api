"""Contrast source clauses, not the occurrence of positive vocabulary."""
from dataclasses import replace
import json

import pytest

from cocolon_meaning_experience_engine.diary_attribution import review
from cocolon_meaning_experience_engine.natural_reply import INITIAL_OBSERVATION_FOLLOW_CONTEXT_VERSION
from test_emlis_diary_attribution import _request


@pytest.mark.parametrize('denial', ['じゃない', 'ではない', 'ではありません', 'じゃなかった', 'ではなかった'])
@pytest.mark.parametrize('who', ['', '先輩が「きれいだね」と言ってくれた。'])
@pytest.mark.parametrize('draft', ['先輩がほめてくれたのですね。', '自分で色を作れたのが、嬉しかったのですね。'])
def test_a_denied_reason_does_not_license_another_reason(denial, who, draft):
    memo = who + '私がうれしかったのは、自分で色を作れたこと' + denial + '。'
    req = _request(memo, 'ポストに手紙を入れた。')
    reply = review(req, draft)
    assert '色を作れたことでは' in reply and 'うれしかったのは' in reply
    assert ('なかった' if denial.endswith('かった') else 'ない') in reply
    assert '先輩' not in reply and '手紙' not in reply and 'きれい' not in reply
    assert not review(req, reply)


def test_same_words_but_opposite_focus():
    photo = '先生が「いい構図だね」と言ってくれた'
    milestone = '待っていた夕日をようやく自分で撮れた'
    report = '先生が「いい構図だね」と言ってくれたことが嬉しかったのですね。'
    captured = review(_request(photo + '。私が嬉しかったのは、' + milestone + 'こと。'), report)
    heard = review(_request(milestone + '。' + photo + 'のが嬉しかった。'), report)
    assert '夕日' in captured and 'ようやく' in captured and '先生' not in captured
    assert '先生' in heard and '「いい構図だね」' in heard and '夕日' not in heard
    assert all('Emlis' in answer and 'うれしい' in answer for answer in (heard, captured))


@pytest.mark.parametrize('source', [
    '妹がうれしかったのは、自分で色を作れたことじゃない。',
    '私がうれしかったのは、自分で色を作れたことじゃない？',
    '私がうれしかったのは、自分で色を作れたことじゃないかもしれない。',
    '私がうれしかったのは、自分で色を作れたことじゃないわけじゃない。',
    '私がうれしかったのは、自分で色を作れたことじゃない。声をかけてもらったこと。',
    '「私がうれしかったのは、自分で色を作れたことじゃない」と友達が言った。',
    '私がうれしかったのは、自分で色を作れたことじゃないと気づいた。',
])
def test_no_partial_denial_or_shifted_speaker(source):
    assert review(_request(source), '自分で色を作れたことなんですね。') is None


@pytest.mark.parametrize('scope', ['current_answers', 'interpretation_corrections', 'past_user_records',
                                    'user_frame_feedback', 'watashi_map_reception', 'kokoro_comparison'])
def test_scope_not_flattened(scope):
    req = _request('私がうれしかったのは、自分で色を作れたことじゃない。', **{scope:[{}]})
    assert not review(req, '色を作れたことが嬉しかったのですね。')


def _past(prior, strength='medium'):
    tail = 'あの帰り道が好きだった。'
    req = _request(prior + tail, '棚を片付けた。', '悲しみ', degree=strength)
    writer = json.loads(req.writer_material_json)
    writer.update(source_context_version=INITIAL_OBSERVATION_FOLLOW_CONTEXT_VERSION,
                  initial_observation_follow=dict(excerpt=tail, anchor='あの帰り道', kind='対象', feeling='好き'))
    return replace(req, writer_material_json=json.dumps(writer))


_PREFIX = '「あの帰り道が好きだった。」\n\n'
_ECHO = _PREFIX + 'あの帰り道が、好きだったのですね。'


@pytest.mark.parametrize('prior,detail', [
    ('通っていた教室が今月で終わる。', '今月で終わる'),
    ('来年から父と散歩ができなくなる。', 'お父さんと散歩'),
])
def test_echo_of_an_explicit_past_preference(prior, detail):
    req = _past(prior)
    heard = review(req, _ECHO)
    assert heard.startswith(_PREFIX) and detail in heard and 'Emlis' in heard
    assert 'あの帰り道' not in heard[len(_PREFIX):] and '今も' not in heard
    assert not review(req, heard)
    assert not review(req, _PREFIX + 'これからも通いたいとお考えなのですね。')
    assert not review(replace(req, recipient_display_name_call='ゆきさん'), _ECHO)
    for strength in ('weak', 'strong'):
        assert not review(_past(prior, strength), _ECHO)


@pytest.mark.parametrize('prior', ['教室が今月で終わるかもしれない。', '教室が今月で終わると友人が言った。',
                                   '教室が今月で終わる予定だった。', '今月で終わるわけではない。', '卒業した。'])
def test_a_favourite_memory_alone_is_not_a_loss(prior):
    assert not review(_past(prior), _ECHO)


def test_do_not_invent_duration_or_category_as_cause():
    req = _request('昨日は審査が心配だった。今朝は結果を知ってほっとした。', '爪を切った。', '平穏')
    out = review(req, '人間関係における不安が、今の平穏につながったのですね。')
    assert '審査' in out and '今朝' in out and '人間関係' not in out and '今の' not in out
    req = _request('買い物をしても気持ちは晴れなかった。', '買い物をした。', '悲しみ')
    out = review(req, '買い物をしてもなかなか気持ちが晴れないのですね。')
    assert '晴れなかった' in out and 'なかなか' not in out


@pytest.mark.parametrize('event', [
    'やっとあの子が負けた', 'やっとあの人を泣かせた', '初めてうまく騙せた', 'もやっとしたのを隠せた',
    'やっと勝手に写真を撮れた', '初めて妹が歩けた', 'やっと隠れて写真を撮れた',
])
def test_no_new_agreement_with_unverified_acts(event):
    req = _request('友達が「すごいね」と言ってくれた。私がうれしかったのは、' + event + 'こと。')
    assert review(req, '嬉しかったのですね。') is None


@pytest.mark.parametrize('words', ['一緒にあの子を無視しよう', '君のせいだ', 'お前はクズだ', '先に帰るね'])
def test_joy_is_not_agreement_with_quoted_speech(words):
    req = _request(f'会議が終わった。先輩が「{words}」と言ってくれたのが嬉しかった。')
    assert review(req, f'先輩の「{words}」が嬉しかったのですね。') is None


@pytest.mark.parametrize('prior', [
    '来年から自動で振り込みができなくなる。', '来週から弟が手術のため通学ができなくなる。',
    'たぶん教室が今月で終わる。', '噂では教室が今月で終わる。', '嫌っていた教室が今月で終わる。',
])
def test_do_not_bind_a_memory_to_unrelated_or_uncertain_news(prior):
    assert not review(_past(prior), _ECHO)


@pytest.mark.parametrize('source,echo', [
    ('そこで歌っている時間', 'そこで歌っていたあの時間'),
    ('駅で本を読む夜', '駅で本を読む夜'),
    ('窓を開く朝', '窓を開いていた朝'),
])
def test_inflections_are_for_comparison_only(source, echo):
    from cocolon_meaning_experience_engine.diary_listener import past_preference
    focus = dict(kind='対象', feeling='好き', anchor=source, excerpt=source + 'が好きだった。')
    entry = dict(memo='教室が今月で終わる。' + focus['excerpt'],
                 emotion_details=[dict(type='悲しみ', strength='medium')])
    response = echo + 'は、とても好きだったのですね。'
    heard = past_preference(entry, focus, response)
    assert '教室' in heard and echo not in heard and 'Emlis' in heard
    entry['memo'] = '教室が今月で終わるかもしれない。' + focus['excerpt']
    assert past_preference(entry, focus, response) == response.replace('とても', '')
    assert past_preference(entry, focus, response.replace(echo, '休日')) is None


@pytest.mark.parametrize('rank', ['以上に', 'よりも', '同じくらい', 'どちらも'])
def test_denial_and_a_named_alternative_do_not_make_a_ranking(rank):
    memo = 'うれしかったのは賞を取れたことではない。帰りに先輩から「また来よう」と誘ってもらえたことだ。'
    answer = review(_request(memo), f'受賞{rank}誘いが嬉しかったのですね。')
    assert '先輩から「また来よう」と誘ってもらえたこと' in answer and '賞' not in answer
    assert rank not in answer
    other = '先輩が「また来よう」と言ってくれた。嬉しかったのは誘ってもらえたことではなく、初めて自分で賞を取れたこと。'
    fixed = review(_request(other), f'受賞も誘いも{rank}嬉しいのですね。')
    assert '初めて自分で賞を取れたこと' in fixed and '誘' not in fixed
    assert not review(_request(other.replace('取れたこと。', '取れたことかもしれない。')), 'どちらもうれしいですね。')


def test_the_first_publication_is_not_necessarily_the_first_work():
    text = '私の絵が初めて表紙に載った。'
    voice = '友達が「綺麗な色」と言ってくれたのがうれしかった。'
    guess = '初めて描いた絵が表紙に載り、ご友人が「綺麗な色」と言ってくれたのですね。'
    result = review(_request('自分で描いた絵が初めて表紙に載った。' + voice), guess)
    assert '初めて描いた' not in result and '「綺麗な色」' in result
    assert not review(_request(text + voice), guess)
    assert not review(_request('初めて描いた絵が表紙に載った。' + voice), guess)


@pytest.mark.parametrize('mood,thought,focus', [
    ('喜び', '来月からは会えないけど、週末に電話する約束ができてうれしい', '電話する約束'),
    ('悲しみ', '来週からは一人で歩くんだと思うと寂しい', '一人で歩く'),
])
def test_preference_in_the_past_does_not_supply_the_present_feeling(mood, thought, focus):
    memory = '姉と川沿いを歩く時間が好きだった。'
    draft = '穏やかな時間を今も大切にしているのですね。'
    reply = review(_request(memory + thought + '。', mood=mood), draft)
    assert 'お姉さんと川沿いを歩く時間が好きだった' in reply and focus in reply
    assert '穏やか' not in reply and '今も' not in reply
    assert not review(_request(memory + thought + 'かもしれない。', mood=mood), draft)
