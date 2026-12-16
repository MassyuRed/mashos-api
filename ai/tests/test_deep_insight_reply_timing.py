"""Ask about the time of a reply without assuming what happened afterwards."""
from uuid import UUID

import pytest

from api_deep_insight import HistoryQuestion
from cocolon_meaning_experience_engine.deep_insight_theme import (
    THEME_CLARIFIED_FORMS, THEME_SCENES, _PREVIOUS_CONDITIONAL_BODIES,
)
from test_deep_insight_question_generation import ask, material, run, select_theme_angle, source, theme_run


@pytest.mark.parametrize('position', [
    ('人間関係', 'contact_channel', 'boundary'),
    ('人間関係', 'new_people', 'boundary'),
    ('自分の価値観', 'custom', 'boundary'),
    ('自分の価値観', 'public_private', 'outcome'),
    ('仕事・学び', 'scope', 'boundary'),
    ('仕事・学び', 'collaboration', 'boundary'),
    ('日々の過ごし方', 'between_tasks', 'outcome'),
    ('日々の過ごし方', 'transition', 'boundary'),
    ('これからのこと', 'trial', 'outcome'),
    ('これからのこと', 'six_months', 'boundary'),
])
def test_theme_names_what_can_be_shared_or_changed_without_removing_the_original(position):
    theme, scene, angle = position
    lead = THEME_SCENES[theme][scene] + '、'
    old = _PREVIOUS_CONDITIONAL_BODIES[position]
    updated = THEME_CLARIFIED_FORMS[position]
    result, calls = theme_run(theme, old, choose_theme=select_theme_angle(scene, angle))
    assert calls[-1][1]['answer_kind'] == angle and calls[-1][1]['body'] == updated
    assert result.candidate.text == lead + updated
    saved = HistoryQuestion(id=UUID(int=23), lane='theme', theme=theme, question_text=lead + old,
                            issued_on='2026-12-14', answered_at='2026-12-14T11:00:00+09:00',
                            answer_text='自分にできる範囲を考えます。')
    assert saved.model_dump()['question_text'] == result.candidate.text
    assert saved.question_text == lead + old and saved.model_dump()['answer_text'] == saved.answer_text
    custom = saved.model_copy(update={'question_text': '今回は、' + saved.question_text})
    assert custom.model_dump()['question_text'] == custom.question_text


@pytest.mark.parametrize('text,clip,body', [
    ('すぐに引き受けた', 'すぐに引き受けた', 'すぐに引き受けたとき、何が決め手になりましたか？'),
    ('先輩から受付を頼まれて、すぐに引き受けた', 'すぐに引き受けた', 'すぐに引き受けたとき、何が決め手になりましたか？'),
    ('その場で断った', '断った', 'その場で断ったとき、何が決め手になりましたか？'),
    ('私はその日のうちに断りました', 'その日のうちに断りました', 'その日のうちに断ったとき、何が決め手になりましたか？'),
    ('しばらく考えてから断った', 'しばらく考えてから断った', '考えた末に、断る決め手になったのは何でしたか？'),
    ('予定を確認する前に引き受けた', '引き受けた', '予定を確かめる前に、何をもとに引き受けると決めましたか？'),
    ('その場では返事をしなかった', '返事をしなかった', 'その場では返事をしなかったのは、どんな事情からですか？'),
    ('すぐには返信しませんでした', 'すぐには返信しませんでした', 'すぐには返信をしなかったのは、どんな事情からですか？'),
    ('その日のうちには返信をしなかった', '返信をしなかった', 'その日のうちには返信をしなかったのは、どんな事情からですか？'),
    ('いったん返事を保留した', '返事を保留した', 'そのとき、どんな事情で返事を保留しましたか？'),
    ('返事を一日待ってもらった', '返事を一日待ってもらった', 'どんな事情で返事を一日待ってもらったのですか？'),
    ('返事は明日まで待ってもらった', '明日まで待ってもらった', 'どんな事情で返事を翌日まで待ってもらったのですか？'),
])
def test_exact_timing_is_restored_before_checking_the_question(text, clip, body):
    rows = material(source(None, action=text + '。'))
    result, calls = run(rows, ask(source='r1.action', quote=clip), 'そうしたのはなぜですか？')
    assert result.candidate.text == f'「{text}」と書いていましたが、{body}'
    assert calls[-1][1]['citation'] == text and calls[-1][1]['body'] == body
    assert 'いつどうしたかが分かる一文' in calls[0][0]
    assert result.candidate.receipt['field'] == 'action'


@pytest.mark.parametrize('text,clip', [
    ('すぐに引き受けたわけではない', 'すぐに引き受けた'),
    ('すぐに引き受けたわけではない', 'すぐに引き受けたわけではない'),
    ('その場で断ったのではありません', 'その場で断った'),
    ('返事を保留したわけじゃない', '返事を保留したわけじゃない'),
    ('その場で断ったと聞いた', 'その場で断った'),
    ('先輩はすぐに引き受けた', 'すぐに引き受けた'),
    ('同僚がその場で断った', '断った'),
    ('新人はすぐには返事をしなかった', '返事をしなかった'),
    ('後輩が返事を一日待ってもらった', '返事を一日待ってもらった'),
    ('その場で引き受けた。先約がなかったからです', 'その場で引き受けた'),
    ('返事を保留した。後輩が断りやすいようにしたかったから', '返事を保留した'),
    ('すぐに引き受けた。新人が断れるようにしたかったから', 'すぐに引き受けた'),
    ('その場では返事をしなかった。後輩が返事をしやすいようにしたかったから', '返事をしなかった'),
    ('返事を一日待ってもらった。自分の予定を確認したかったから', '返事を一日待ってもらった'),
    ('後輩が断りやすいように、返事を保留した', '返事を保留した'),
    ('すぐに引き受けた。すぐに引き受けた', '引き受けた'),
])
def test_the_citation_cannot_drop_a_denial_another_actor_or_a_reason(text, clip):
    result, calls = run(material(source(text + '。')), ask(quote=clip), 'そうしたのはなぜですか？')
    assert result.candidate is None and len(calls) == 1


def test_new_timing_question_still_requires_independent_reading():
    quote = 'その場で引き受けた'
    result, _ = run(material(source(quote + '。')), ask(quote=quote), 'そうしたのはなぜですか？',
                    reading={'verdict': 'reject', 'reason': 'already_answered'})
    assert result.candidate is None


@pytest.mark.parametrize('tail', [
    'わけじゃない', 'わけではないです', 'のではなかった', 'と先輩から聞いた', 'のかもしれない',
])
def test_even_a_reader_acceptance_cannot_confirm_a_clipped_premise(tail):
    quote = '返事を保留した'
    result, _ = run(material(source(quote + tail + '。')), ask(quote=quote))
    assert result.candidate is None and result.rejection_stage == 'reader'
