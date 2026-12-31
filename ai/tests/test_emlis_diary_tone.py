"""Independently mutable details, degree, authors and time; no external calls."""
from dataclasses import replace
import json

import pytest

from cocolon_meaning_experience_engine.diary_alignment import separate_follow
from cocolon_meaning_experience_engine.diary_attribution import review
from cocolon_meaning_experience_engine.natural_reply import INITIAL_OBSERVATION_FOLLOW_CONTEXT_VERSION
from test_emlis_diary_attribution import _request


def focused(first, detail, level='medium', *, simple=False):
    word = '寂しかった' if simple else '好き'
    quote = word + '。' if simple else detail + 'が好きだった。'
    req = _request(first + '。' + quote, '戸締まりをした。', '悲しみ', degree=level)
    writer = json.loads(req.writer_material_json)
    writer.update(source_context_version=INITIAL_OBSERVATION_FOLLOW_CONTEXT_VERSION,
                  initial_observation_follow=dict(excerpt=quote, anchor=None if simple else detail.removeprefix('私は'),
                                                  kind='気持ち' if simple else '対象', feeling=word))
    return replace(req, writer_material_json=json.dumps(writer)), '「' + quote + '」\n\n'


@pytest.mark.parametrize('level', ['weak', 'medium', 'strong'])
@pytest.mark.parametrize('modifier', ['少し', 'ちょっと', 'とても', 'すごく', 'とっても', '本当に', 'かなり'])
@pytest.mark.parametrize('mood,word', [('悲しみ','寂しかった'), ('喜び','うれしかった'), ('不安','不安')])
def test_do_not_assign_the_size_of_a_feeling(level, modifier, mood, word):
    entry = _request(word + '。', mood=mood, degree=level)
    sentence = word + 'ですね。'
    assert review(entry, modifier + sentence) == sentence
    assert not review(_request(modifier + word + '。', mood=mood, degree=level), modifier + sentence)
    for actor in ('Emlisも', '先生が', '妹は', '私には'):
        assert not review(entry, actor + modifier + sentence)
    assert not review(entry, '「' + modifier + sentence + '」と聞きました。')


@pytest.mark.parametrize('prior,detail,echo,preserved', [
    ('通っていた映画館が来月で閉館するかも', 'ロビーで待つ時間', 'ロビーで待っていた時間', 'かもしれない'),
    ('春から母と朝食ができなくなるわけではない', '台所で話す時間', '台所で話していた時間', 'わけではない'),
    ('明日から父と夕方の散歩ができなくなるわけじゃない', '橋の上で黙っている時間', '橋の上で黙っていたあの時間', 'わけではない'),
    ('友人は「朝の読書が好きだった」と言った', '私は帰りの寄り道', '帰りの寄り道', 'ご友人'),
])
@pytest.mark.parametrize('level', ['weak','medium','strong'])
def test_the_other_sentence_is_not_lost_or_strengthened(prior, detail, echo, preserved, level):
    req, prefix = focused(prior, detail, level)
    reply = prefix + echo + 'は、とても好きだったのですね。'
    fixed = review(req, reply)
    assert fixed.startswith(prefix) and preserved in fixed
    assert 'とても' not in fixed and echo not in fixed[len(prefix):] and '今も' not in fixed
    assert not review(req, fixed)
    assert not review(replace(req, eius_reread=True), reply)
    assert not review(replace(req, recipient_display_name_call='みなさん'), reply)


def test_do_not_treat_a_diffuse_or_memo_gap_as_an_action_only_gap():
    req, prefix = focused('図書館が今月で閉まるかもしれない', '本を開く時間')
    guessed = prefix + '本を開く時間が、好きだったのですね。'
    writer = json.loads(req.writer_material_json)
    entry = writer['records'][0]
    for i, field in enumerate(entry['active_fields'], 1):
        field['field'] = i
    action, = [f['field'] for f in entry['active_fields'] if f['field_path'] == 'memo_action']
    for fields in ([], [3-action], [action, 3-action], [action]):
        entry['unknowns'] = [dict(reason='NOT_ESTABLISHED_FROM_SOURCE', parts=[dict(field=i, span=[0,2]) for i in fields])]
        result = review(replace(req, writer_material_json=json.dumps(writer)), guessed)
        assert bool(result) == (fields == [action])
        if result:
            assert '戸締まり' not in result and 'かもしれない' in result


@pytest.mark.parametrize('line', ['名札が外されていた', '入口の掲示が取り外されていた', '壁の写真がはがされていた'])
def test_invalid_exact_echo_recovers_only_from_an_explicit_observation(line):
    req, prefix = focused(line, '', simple=True)
    writer = json.loads(req.writer_material_json)
    reply = prefix + '寂しかったという言葉が、胸に深く残りました。'
    out = separate_follow(req, writer, reply)
    assert out.startswith(prefix + line) and out.count('寂しかった') == 1
    assert '深く' not in out and 'Emlis' in out
    assert not separate_follow(req, writer, reply + 'きっと転職ですね。')
    assert not separate_follow(replace(req, eius_reread=True), writer, reply)


@pytest.mark.parametrize('line', ['名札が外されていたかもしれない', '名札が外されていたと聞いた', 'もし名札が外されていた', '母の名札が外されていた', '訂正、名札が外されていた'])
def test_absent_witness_or_uncertainty_cannot_be_resolved_by_the_model(line):
    req, prefix = focused(line, '', simple=True)
    assert not separate_follow(req, json.loads(req.writer_material_json), prefix + '寂しかったという言葉が、胸に深く残りました。')


def test_no_intensity_from_explicitly_celebrating():
    req = _request('看板に私が書いた文字を使ってもらえた。うれしくて、自分へのお祝いに桃を買った。')
    reply = review(req, '桃を買うほどうれしかったのですね。')
    assert 'ご自身へのお祝い' in reply and '桃' in reply and 'ほど' not in reply
    assert not review(req, reply)


@pytest.mark.parametrize('draft', ['とてもうれしい知らせだったんですね。', 'とてもうれしいのではないんですね。',
                                   'もう少しうれしかったらよかったんですね。', 'とてもうれしいと言えるのですね。'])
def test_modifiers_of_other_nouns_and_denials_stay(draft):
    assert not review(_request('一通目はうれしかった。'), draft)


def test_decision_and_feeling_scope():
    req, prefix = focused('駅まで歩けなくなると決まったわけじゃない', '裏通りを歩く時間')
    actual = review(req, prefix + '裏通りを歩く時間が、とても好きでした。')
    assert '決まったわけではない' in actual and 'とても' not in actual
    entry = _request('とてもうれしいわけじゃない。でも、結果が届いてほっとした。', mood='平穏')
    result = review(entry, '結果が届いて、穏やかな時間になったのですね。')
    assert 'とてもうれしいわけではない' in result and '届いてほっとした' in result
    assert not review(entry, result)


def test_other_person_nominalized_preference_retains_grammar():
    req, prefix = focused('母は「旅先の写真を見るのが好きだった」と言った', '私は旅の手紙')
    out = review(req, prefix + '旅の手紙が、とても好きでした。')
    assert 'お母さんは、旅先の写真を見るのが好きだったと話して' in out
    assert 'とても' not in out


@pytest.mark.parametrize('degree,phrase', [
    ('本当に', 'うれしいことですね。'),
    ('とても', '嬉しいことだと思います。'),
    ('とても', '嬉しいものだったことが伝わってきます。'),
    ('とても', '嬉しい出来事だったのですね。'),
])
def test_nominalized_predicates_retain_the_feeling_without_invented_degree(degree, phrase):
    req = _request('手紙が届いてうれしかった。')
    assert review(req, 'それは、' + degree + phrase) == 'それは、' + phrase
    assert not review(req, '母は、' + degree + phrase)
    assert not review(_request('手紙が届いてとてもうれしかった。'), 'それは、' + degree + phrase)
