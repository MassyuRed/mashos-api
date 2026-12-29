"""A later clarification should change the right decision, never its neighbours."""
import pytest

import emlis_interpretation_updates as updates
from cocolon_meaning_experience_engine.interpretation_update import needs_explanation
from emlis_choice_reason import _reason
from emlis_watashi_map_context import _current_choice


FIRST = '当番を断ったのは、家族と過ごしたかったからです。'
SECOND = '係を引き受けたのは、新しいことを試したかったからです。'
ORIGINAL = dict(memo='別の仕事が入ったので、私は当番を断りました。', category=['仕事'])
HISTORY = [dict(input_id='one', original=ORIGINAL)]


def note(text):
    return dict(input_id='one', id='note', revision=2, explanation=text)


@pytest.mark.parametrize('unresolved', [
    'まだ分からない。', '今はまだ言葉にできません。', '違う。うまく説明できません。',
    'その解釈は違う、まだうまく言えないです。', 'うまく言葉にできないんです。',
    '今はよくわかりません。', 'まだ自分でも分からない。', 'まだはっきりとは分かりません。',
    '違います。\n今はうまく言えない。', '理由はまだわからないです。',
])
def test_not_yet_explained(unresolved):
    assert needs_explanation(unresolved)
    assert not needs_explanation(unresolved + FIRST)
    assert not needs_explanation('「' + unresolved + '」と先輩から言われた。')
    assert not _reason(_current_choice(ORIGINAL), unresolved + FIRST)
    # Previously admitted free-form text still must not revive a past motive.
    old = dict(note(FIRST), id='old')
    expected = dict(note(None), disputed=True)
    assert updates.select_explanations(ORIGINAL, HISTORY, [old, note(unresolved)]) == [expected]


@pytest.mark.parametrize('phrase', [
    '時間に余裕があるかはまだ分かりません。', '時間がなくてまだ言えない。', '母がうまく説明できない。',
    '今は言葉にできないほど嬉しいです。', '言えなかったのは、時間が足りなかったから。',
    'まだ言葉にできませんでした。でも今なら言えます。' + FIRST, 'うまく言えないけど、これは好き。',
])
def test_real_details_are_not_an_empty_objection(phrase):
    assert not needs_explanation(phrase)


@pytest.mark.parametrize('subject', ['当番の方は、', '当番のほうは', '当番の理由は、'])
@pytest.mark.parametrize('before,after', [
    (FIRST + SECOND, ''), (SECOND + FIRST, '正確には、係のほうは、人の役に立ちたかったからです。'),
    (FIRST, ''), (SECOND + FIRST + '訂正、当番の方は、仕事があったからです。', ''),
])
def test_a_short_replacement_names_the_decision_not_necessarily_the_last_one(subject, before, after):
    last = subject + '一人で休みたかったからです。'
    text = before + '訂正、' + last + after
    row = note(text)
    assert _reason(_current_choice(ORIGINAL), text) == ('当番を断った', '一人で休みたかった')
    chosen = updates.select_explanations(ORIGINAL, HISTORY, [row])
    assert chosen == [note(last)] and row['explanation'] == text
    assert updates.guards(chosen) == [['note', 2]]
    assert not updates.select_explanations(dict(ORIGINAL, category=['趣味']), HISTORY, [row])


@pytest.mark.parametrize('suffix', [
    '訂正、別の当番の方は、一人で休みたかったからです。',
    '訂正、その方は、家で休みたかったからです。', '訂正、一人で休みたかったからです。',
    '訂正、当番の方は、先輩が休みたかったからです。', '訂正、当番の方は、違いました。',
    '訂正、当番の方は、休みたかったからではありません。', '訂正、当番の方は、今は休みたかったからです。',
    '訂正、当番の方は、予定があったからかもしれません。', '当番の方は、予定があったからです。',
    '訂正、当番の方は、予定があったからです。やっぱり違います。', '訂正、当番の方は、予定があった。',
    '訂正、当番の方は、引き受けたかったからです。実際には断っていません。',
    '訂正、「当番の方は、予定があったからです。」と妹が言いました。',
])
def test_unclear_subject_or_later_retraction_keeps_both_reasons_out(suffix):
    text = FIRST + SECOND + suffix
    assert not _reason(_current_choice(ORIGINAL), text)
    assert not updates.select_explanations(ORIGINAL, HISTORY, [note(text)])


@pytest.mark.parametrize('other', [
    SECOND, '当番を引き受けたのは、予定が空いていたからです。', '当番を断らなかった理由は、時間があったからです。',
    '引っ越しの準備をしたかったので、私は司会を断りました。',
])
def test_a_single_explicit_explanation_about_another_choice_is_not_context(other):
    assert not updates.select_explanations(ORIGINAL, HISTORY, [note(other)])
    assert updates.select_explanations(ORIGINAL, HISTORY, [note(FIRST)]) == [note(FIRST)]
    for entry in ('当番を断った。', '私は当番を断りました。'):
        original = dict(memo_action=entry, category=['仕事'])
        history = [dict(input_id='one', original=original)]
        assert not updates.select_explanations(original, history, [note(other)])
        assert updates.select_explanations(original, history, [note(FIRST)]) == [note(FIRST)]


@pytest.mark.parametrize('reason', [
    '楽譜を見ながら弾きたかった', '歩きながら聴きたかった', '休憩しながら勉強したかった',
    '音楽を聴きながら走りたかった', '椅子に座りながら練習したかった',
])
def test_an_activity_and_its_purpose_do_not_introduce_a_new_speaker(reason):
    choice = _current_choice(ORIGINAL)
    for subject in ('', '母が', '友達が', '真理が', '先輩は'):
        sentence = f'当番を断った理由は、{subject}{reason}からです。'
        expected = None if subject else ('当番を断った', reason)
        assert _reason(choice, sentence) == expected
        assert _reason(choice, FIRST + SECOND + f'訂正、当番の方は、{subject}{reason}からです。') == expected


@pytest.mark.parametrize('prior,current,match', [
    ('先輩から司会を頼まれて引き受けた。後輩から司会を頼まれて断った。',
     '後輩から司会を頼まれて引き受けた。先輩から司会を頼まれて断った。', False),
    ('先輩から司会を頼まれた。私は断った。後輩から司会を頼まれた。私は引き受けた。',
     '先輩から司会を頼まれた。私は引き受けた。後輩から司会を頼まれた。私は断った。', False),
    ('同僚から資料の確認を頼まれて断った。', '同僚から資料の確認を頼まれて引き受けた。', False),
    ('同僚から片付けを頼まれたけど断った。', '同僚から片付けを頼まれたので引き受けた。', False),
    ('友だちから子どもの送り迎えを頼まれた。断った。', '友達から子どもの送り迎えを頼まれた。引き受けた。', False),
    ('先輩から受付を頼まれ、私は引き受けた。', '先輩から受付を頼まれ、私は引き受けなかった。', False),
    ('先輩から受付を頼まれ、引き受けました。', '先輩から受付を頼まれた。', False),
    ('先輩から受付を頼まれて断った。', '先輩から受付を頼まれて断るか迷っている。', False),
    ('同僚に受付を頼んだ。', '同僚に受付を頼んでいない。', False),
    ('同僚に受付を依頼した。', '同僚に受付を依頼していません。', False),
    ('同僚に受付を頼んだ。', '同僚に受付を頼んだ。実際はお願いしていない。', False),
    ('同僚に受付を頼んだ。', '同僚に受付を頼んだ。まだ返事は来ていない。', True),
    ('先輩から司会を頼まれて引き受けた。後輩から司会を頼まれて断った。',
     '後輩から司会を頼まれて断りました。先輩から司会を頼まれて引き受けました。', True),
    ('先輩に受付を頼まれ、私は引き受けた。', '先輩から受付を依頼されて引き受けました。', True),
    ('同僚に資料の確認を頼まれた。私は断った。', '同僚から資料の確認を頼まれて断りました。', True),
    ('後輩に司会を頼まれて引き受けた。', '後輩から司会を頼まれて引き受けた。少し緊張した。', True),
])
def test_replies_stay_with_the_requester(prior, current, match):
    row = note('一人で休みたかったからです。')
    objection = dict(row, disputed=True, explanation=None)
    for earlier, later in [(prior, current), (current, prior)]:
        past = [dict(input_id='one', original=dict(memo=earlier, category=['仕事']))]
        now = dict(memo_action=later, category=['仕事'])
        assert updates.select_explanations(now, past, [row]) == ([row] if match else [])
        assert updates.select_explanations(now, past, [row, objection]) == [objection]
