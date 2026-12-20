"""A positive meal experience or decision does not explain a separate refusal."""

import pytest

from cocolon_meaning_experience_engine.observation_voice import receive_visit
from test_emlis_combined_answer_reception import _replay
from test_emlis_missed_outing import _set_context
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import insert_past
from test_emlis_q2_application import run


DRAFT = '夕食を一緒に食べられたのですね。会議を口実にするのは合理的です。'
FREE = '今日は姉と昼食を一緒に食べられてうれしかった。夕食の誘いは断って残念だった。'
PLUS = '今日は母と夕食を一緒に食べることにしてうれしかった。でも、母からの昼食の誘いは断って悲しかった。'
PREMIUM = '今日は友人からの夕食の誘いを断って残念だった。昼食は友人と一緒に食べられて嬉しかった。'
WHY = '夕食を断ったのは、夜に仕事があるからだ。'
ERRAND = '帰りに本屋に寄った。'
CASES = [
    ('free', FREE, '夕食を断ったのは、明日の朝が早いからだ。', '生活', 'strong', 'weak',
     [('明日は姉と昼食を一緒に食べるのが楽しみ。', 'medium')],
     ('お姉さんと昼食を一緒に食べられて、とてもうれしかった', '明日の朝が早いので、夕食のお誘いを断って少し残念だった')),
    ('plus', PLUS, '昼食を断ったのは、昼に会議があるからだ。', '人間関係', 'medium', 'strong',
     [('明日は母と昼食を一緒に食べるのが楽しみ。', 'strong'), ('明日は父と昼食を一緒に食べるのが楽しみ。', 'weak')],
     ('お母さんとの昼食をとても楽しみに', '昼に会議があるので、昼食のお誘いを断ってとても悲しかった',
      '夕食はお母さんと一緒に食べることにして、うれしかった')),
    ('premium', PREMIUM, ERRAND + WHY, '人間関係', 'strong', 'medium',
     [('明日は友人と夕食を一緒に食べるのが楽しみ。', 'medium'), ('明日は友人と朝食を一緒に食べるのが楽しみ。', 'strong')],
     ('ご友人との夕食を楽しみに', '夜に仕事があるので、夕食のお誘いを断って残念だった',
      '昼食はご友人と一緒に食べられて、とてもうれしかった')),
]


@pytest.mark.parametrize('tier,memo,action,category,joy,sad,past,expected', CASES)
def test_completed_and_declined_meal_retain_separate_meanings_after_storage(
        natural_questions, qdb, monkeypatch, tier, memo, action, category, joy, sad, past, expected):
    user, key, _, _ = natural_questions(tier=tier, memo=memo)
    _set_context(qdb, key, action, category, joy, sad, '2026-12-20T07:10:00Z')
    for i, (old_memo, degree) in enumerate(past):
        old = insert_past(qdb, user, old_memo)
        _set_context(qdb, old, '', category, degree, None, f'2026-12-19T14:5{i}:00Z')
    calls = []
    owner = _replay(monkeypatch, DRAFT, calls)
    dto = run(owner.start(user, key))
    assert dto['state'] == 'COMPLETED' and run(owner.get(user, key)) == dto
    assert len(calls) == 1 and len(calls[0]['records']) == (1 if tier == 'free' else len(past) + 1)
    text = dto['current_observation']['text']
    assert all(part in text for part in (*expected, 'Emlis'))
    assert ('楽しみ' in text) == (tier != 'free')
    assert not any(part in text for part in ('口実', '合理的', '朝食', 'お父さん', '本屋', '夕食を一緒に食べられた'))
    saved = run(owner.store.read(user, input_id=key))['original']
    assert (saved['memo'], saved['memo_action'], saved['category']) == (memo, action, [category])


def _current(memo=PREMIUM, action=WHY):
    return dict(memo=memo, memo_action=action, category=['人間関係'], created_at='2026-12-20T07:10:00Z',
                emotions=['喜び', '悲しみ'], emotion_details=[
                    dict(type='悲しみ', strength='weak'), dict(type='喜び', strength='strong')])


@pytest.mark.parametrize('note,action', [
    ('', WHY), ('', ERRAND + WHY), (WHY, ERRAND), (ERRAND, WHY), (ERRAND + WHY, ''),
    ('', WHY + ERRAND), ('', '図書館に寄りました。夕食のお誘いを断ったのは夜に仕事があるからです。'),
])
def test_only_an_explicit_reference_connects_the_reason_across_the_two_fields(note, action):
    record = _current(PREMIUM + note, action)
    text = receive_visit(record, DRAFT, [])
    assert text == receive_visit(_current(), DRAFT, [])
    assert '夜に仕事があるので、ご友人からの夕食のお誘いを断って少し残念だった' in text
    assert '昼食はご友人と一緒に食べられて、とてもうれしかった' in text
    assert receive_visit(record, text, []) is None


@pytest.mark.parametrize('change', [
    '夕食を断ったのは、友人の仕事があるからだ。', '明日は仕事がある。', '本屋に寄った。夜に仕事があるからだ。',
    '昼食を断ったのは、夜に仕事があるからだ。', '友人は' + WHY, '実は' + WHY, WHY + 'やっぱり夕食にも行った。',
    WHY + WHY, WHY.replace('あるからだ', 'あるからではない'), WHY + 'と友人から聞いた。', '「' + WHY + '」',
    '買い物の約束も断った。' + WHY, '夕食は断らなかった。' + WHY, ERRAND + ERRAND + WHY,
])
def test_ambiguous_or_competing_reason_is_not_assigned(change):
    assert receive_visit(_current(action=change), DRAFT, []) is None
    assert receive_visit(_current(PREMIUM + change, ''), DRAFT, []) is None


@pytest.mark.parametrize('memo', [
    PREMIUM.replace('昼食', '夕食'), PREMIUM.replace('昼食', '晩ご飯'),
    PREMIUM.replace('断って', '断ろうと思って'), PREMIUM.replace('友人からの', '父は友人からの'),
    PREMIUM.replace('友人と', '友人が'), PREMIUM.replace('残念だった', '残念ではなかった'),
    PREMIUM + 'と母が言った。', PREMIUM.replace('食べられて', '食べられそうで'),
])
def test_different_outcomes_or_speakers_are_not_treated_as_a_pair(memo):
    assert receive_visit(_current(memo), DRAFT, []) is None


def test_declined_meal_is_not_assigned_to_an_unnamed_person_or_a_different_day():
    earlier = dict(input_id='planned', original=dict(
        memo='明日は姉と夕食を一緒に食べるのが楽しみ。', memo_action='', category=['人間関係'],
        created_at='2026-12-19T14:59:00Z', emotions=['喜び'], emotion_details=[dict(type='喜び', strength='weak')]))
    record = _current(FREE)
    assert 'お姉さんからの' not in receive_visit(record, DRAFT, [earlier])
    assert '楽しみ' not in receive_visit(record, DRAFT, [earlier])
    named = _current(FREE.replace('夕食の誘い', '姉からの夕食の誘い'))
    linked = receive_visit(named, DRAFT, [earlier])
    assert 'お姉さんとの夕食を少し楽しみ' in linked
    for row in ([earlier, earlier], [dict(earlier, answers=[{}])], [dict(earlier, user_frame_feedback=[{}])],
                [dict(earlier, original=dict(earlier['original'], created_at='2026-12-19T15:01:00Z'))]):
        assert '楽しみ' not in receive_visit(named, DRAFT, row)
    graph = dict(source_id='planned', previous={'喜び': 'weak'}, current={'喜び': 'strong', '悲しみ': 'weak'}, same_day=False)
    assert receive_visit(named, linked, [earlier], comparison=graph) == linked.replace('前の記録', '前日の記録')
    assert receive_visit(named, linked, [earlier], comparison=dict(graph, same_day=True)) is None


def test_explicit_strength_and_the_decision_remain_on_their_own_event():
    memo = '昨日は兄と一緒に朝食を食べると決めて少し嬉しかったけれど、父からの昼食の誘いは断ってとても寂しかった。'
    text = receive_visit(_current(memo, ''), DRAFT, [])
    assert '昨日はお兄さんと朝食を一緒に食べると決めて、少しうれしかった' in text
    assert 'お父さんからの昼食のお誘いを断ってとても寂しかった' in text
    assert '食べられた' not in text
