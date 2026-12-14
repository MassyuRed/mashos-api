"""Keep the author's concern and joy separate from other people and actions."""
import pytest

from cocolon_meaning_experience_engine.observation_voice import receive_joy, separate_concern
from test_emlis_combined_answer_reception import _replay
from test_emlis_concern_and_decision_follow import _concern, _input
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_q2_application import run


@pytest.mark.parametrize('tier,memo,action,label,strength,draft,expected,excluded', [
    ('free', '友人は演奏会を楽しみにしている。僕は途中で指が動かなくなるのが不安。', '楽譜をかばんに入れた。',
     '不安', 'strong', '楽譜をかばんに入れたのは、準備が整った証拠ですね。ご友人の不安も伝わってきます。',
     ('ご友人は演奏会を楽しみにしていて', 'ご自身は途中で指が動かなくなるのがとても不安'), ('準備', '証拠')),
    ('plus', '母は旅行を楽しみにしています。私は電車に間に合うか心配です。', '',
     '不安', 'medium', 'お母さんが電車に間に合うか心配なのですね。旅行が楽しみですね。',
     ('お母さんは旅行を楽しみにしていて', 'ご自身は電車に間に合うか心配'), ('お母さんが電車', '中程度')),
    ('premium', '一人で手袋を仕上げられて嬉しかった。', '帰りに切手を買った。',
     '喜び', 'strong', '手袋を仕上げた達成感から、自分へのご褒美に切手を買ったのですね。',
     ('一人で手袋を仕上げられたこと', 'とてもうれしかった'), ('達成感', 'ご褒美', '切手')),
])
def test_unwritten_inferences_do_not_reach_saved_observation(
        natural_questions, qdb, monkeypatch, tier, memo, action, label, strength, draft, expected, excluded):
    user, parent = _input(natural_questions, qdb, tier, memo, action, ['生活'], label, strength)
    calls = []
    owner = _replay(monkeypatch, draft, calls)
    dto = run(owner.start(user, parent))
    assert dto['state'] == 'COMPLETED'
    text = dto['current_observation']['text']
    assert all(part in text for part in expected)
    assert not any(part in text for part in excluded)
    assert run(owner.get(user, parent)) == dto and len(calls) == 1


def test_expectation_does_not_fill_in_the_missing_subject_of_a_concern():
    draft = 'お兄さんが船に酔わないか心配なのですね。'
    memo = '兄は船に乗るのを楽しみにしている。私は船に酔わないか心配。'
    current = _concern(memo, '')
    fixed = separate_concern(current, draft)
    assert 'お兄さんは船に乗るのを楽しみにしていて' in fixed
    assert 'ご自身は船に酔わないか、とても心配' in fixed
    assert separate_concern(current, 'お兄さんは乗船を楽しみにしていて、ご自身は船酔いがとても心配ですね。') is None
    explicit = _concern(memo.replace('私は船', '私は兄が船'), '')
    assert separate_concern(explicit, 'お兄さんは乗船を楽しみにしていて、ご自身は' + draft) is None
    assert separate_concern(_concern('姉は「私は船に酔わないか心配」と言った。', ''), draft) is None


def test_joy_keeps_the_authored_activity_and_preserves_a_faithful_draft():
    event = '一人で小さな本棚を組み立てられ'
    current = dict(memo=event + 'て嬉しかった。', memo_action='帰りに牛乳を買った。', emotions=['喜び'],
                   emotion_details=[dict(type='喜び', strength='strong')])
    for ending in ('て、とても嬉しかったのですね。', 'たことがとてもうれしかったのですね。'):
        assert receive_joy(current, event + ending, ()) is None
    draft = event + 'たことがとてもうれしくて、ご褒美に牛乳を買ったのですね。'
    assert '牛乳' not in receive_joy(current, draft, ())
    for memo in ('「' + current['memo'] + '」と友達が言った。', '妹が本棚を組み立てられて嬉しかった。'):
        assert receive_joy(dict(current, memo=memo), draft, ()) is None
    explicit = dict(current, memo_action='嬉しかったのでご褒美に牛乳を買った。')
    assert receive_joy(explicit, draft, ()) is None


@pytest.mark.parametrize('draft', [
    '妹さんは旅行を楽しみにしながら船酔いを心配しているのですね。',
    '妹さんは旅行が楽しみですね。「不安」と言った妹さんを思い出しますね。',
    'ご自身は船酔いを心配しつつも旅行を楽しみにしているのですね。',
])
def test_another_predicate_or_a_quoted_word_does_not_switch_speakers(draft):
    current = _concern('妹は旅行が楽しみ。私は船酔いが不安。', '')
    fixed = separate_concern(current, draft)
    assert '妹さんは旅行が楽しみで、ご自身は船酔いがとても不安' in fixed
    assert separate_concern(current, '妹さんは旅行が楽しみでご自身は船酔いがとても不安なのですね。') is None
