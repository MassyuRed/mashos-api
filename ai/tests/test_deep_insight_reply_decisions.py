"""A decision after a reply is not a second reply or a completed action."""
from uuid import UUID

import pytest

from api_deep_insight import HistoryQuestion
from cocolon_meaning_experience_engine.deep_insight_theme import THEME_SCENES, _PREVIOUS_CONDITIONAL_BODIES
from test_deep_insight_question_generation import ask, material, run, select_theme_angle, source, theme_run


@pytest.mark.parametrize('theme,scene,angle,body', [
    ('人間関係', 'feedback', 'priority', '気になる点がいくつかあれば、何を基準に一つ選びますか？'),
    ('自分の価値観', 'change_mind', 'first_action', 'その意見のどんな点を、最初に確かめ直しますか？'),
    ('仕事・学び', 'routine', 'boundary', '最初はどこまで進めたら、ひと区切りにしますか？'),
    ('日々の過ごし方', 'messages', 'cue', 'どんなことを確かめてから返事をしますか？'),
    ('これからのこと', 'uncertainty', 'boundary', '今の段階で、どこまで済ませておきたいですか？'),
])
def test_theme_edit_is_checked_and_applies_only_to_the_exact_previous_form(theme, scene, angle, body):
    old = _PREVIOUS_CONDITIONAL_BODIES[theme, scene, angle]
    lead = THEME_SCENES[theme][scene] + '、'
    result, calls = theme_run(theme, old, choose_theme=select_theme_angle(scene, angle))
    assert calls[-1][1]['answer_kind'] == angle and calls[-1][1]['body'] == body
    assert result.candidate.text == lead + body
    item = HistoryQuestion(id=UUID(int=51), lane='theme', theme=theme, question_text=lead + old,
                           issued_on='2026-12-01', answered_at='2026-12-01T09:00:00+09:00',
                           answer_text='その場のことを思い出します。')
    assert item.model_dump()['question_text'] == result.candidate.text
    assert item.question_text == lead + old and item.model_dump()['answer_text'] == item.answer_text
    variant = item.model_copy(update={'question_text': 'その日、' + item.question_text})
    assert variant.model_dump()['question_text'] == variant.question_text


@pytest.mark.parametrize('record,clip,body', [
    ('行くと答えたけど、結局行かないことにした', '行かないことにした', '行かないと決めたのは、どんな理由からですか？'),
    ('参加すると伝えたが、最終的に参加しないことにしました', '最終的に参加しないことにしました',
     '参加しないと決めたのは、どんな理由からですか？'),
    ('最初は断ったが、引き受けると決めた', '引き受けると決めた', '引き受けると決めたのは、どんな理由からですか？'),
    ('一度断ってから、引き受けた', '引き受けた', '最終的に引き受ける決め手になったのは何でしたか？'),
    ('いったん引き受けてから、断った', '断った', '最終的に断る決め手になったのは何でしたか？'),
])
def test_final_decision_is_specific_and_keeps_the_original_turn(record, clip, body):
    rows = material(source(None, action=record + '。'))
    plan = ask(source='r1.action', quote=clip)
    result, calls = run(rows, plan, 'そうしたのはなぜですか？')
    assert result.candidate.text == f'「{record}」と書いていましたが、{body}'
    assert calls[1][1]['quote'] == calls[-1][1]['citation'] == record
    assert calls[-1][1]['body'] == body
    rejected, _ = run(rows, plan, 'そうしたのはなぜですか？', reading={'verdict': 'reject', 'reason': 'already_answered'})
    assert not rejected.candidate


@pytest.mark.parametrize('record,reason', [
    ('行くと答えたけど、結局行かないことにした', '仕事が入ったからです。帰りに食材を買った。'),
    ('最初は断ったが、引き受けると決めた', '予定が空いたから。午後は本を読んだ。'),
    ('いったん引き受けたが、断ることにした', '急用が入ったためだ。'),
    ('一度断ってから、引き受けた', '時間ができたためです。帰りに本を買った。'),
    ('その場で断った', '仕事が残っていたからだった。夜に作業を終えた。'),
])
def test_reason_is_not_lost_when_the_diary_continues_in_either_field(record, reason):
    explained = record + '。' + reason
    for row in (source(explained), source(record + '。', action=explained)):
        result, calls = run(material(row), ask(quote=record), 'そうしたのはなぜですか？')
        assert result.plan_rejection_reason == 'known_reason' and not result.candidate and len(calls) == 1


@pytest.mark.parametrize('tail', [
    '兄は翌朝も早かったから。', '開店は朝十時からです。', 'たぶん仕事が入ったからです。', '仕事が入ったからですと妹が言った。',
    '事情が変わったからです。あとで本を読んだ。でも、その説明は違っていた。',
    '事情が変わったからです。その説明を取り消しました。',
])
def test_decision_stays_open_without_a_bound_explanation(tail):
    record = '一度引き受けたけれど、結局断ることにした'
    result, _ = run(material(source(record + '。' + tail)), ask(quote='結局断ることにした'), 'そうしたのはなぜですか？')
    assert result.candidate.text == f'「{record}」と書いていましたが、断ると決めたのは、どんな理由からですか？'


@pytest.mark.parametrize('record,clip', [
    ('友人は行くと答えたけど、結局行かないことにした', '行かないことにした'),
    ('最初は引き受けたが、結局断ることにしたと聞いた', '結局断ることにした'),
    ('最初は引き受けたが、結局断ることにしたわけではない', '結局断ることにした'),
    ('先輩は一度断ってから、引き受けた', '引き受けた'),
])
def test_a_clipped_report_or_denial_does_not_establish_a_personal_choice(record, clip):
    result, _ = run(material(source(record + '。')), ask(quote=clip), 'そうしたのはなぜですか？')
    assert not result.candidate
