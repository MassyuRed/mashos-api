"""Distinguish the writer’s decision from another person’s earlier response."""
from uuid import UUID

import pytest

from api_deep_insight import HistoryQuestion
from cocolon_meaning_experience_engine.deep_insight_theme import (
    THEME_CLARIFIED_FORMS, THEME_DISPLAY_WORDING_CORRECTIONS, THEME_SCENES, _PREVIOUS_CONDITIONAL_BODIES,
)
from test_deep_insight_question_generation import ask, material, run, select_theme_angle, source, theme_run


@pytest.mark.parametrize('position', [
    ('人間関係', 'personal_topic', 'change'),
    ('人間関係', 'advice', 'change'),
    ('自分の価値観', 'anonymous', 'change'),
    ('仕事・学び', 'mentor', 'change'),
    ('仕事・学び', 'notes', 'change'),
    ('仕事・学び', 'stuck', 'change'),
    ('日々の過ごし方', 'free_morning', 'change'),
    ('日々の過ごし方', 'commute', 'change'),
    ('日々の過ごし方', 'shopping', 'change'),
    ('これからのこと', 'time_budget', 'change'),
])
def test_theme_keeps_the_answer_target_and_limits_history_edits_to_exact_prior_text(position):
    theme, scene, angle = position
    previous = _PREVIOUS_CONDITIONAL_BODIES[position]
    lead = THEME_SCENES[theme][scene] + '、'
    result, calls = theme_run(theme, previous, choose_theme=select_theme_angle(scene, angle))
    assert calls[-1][1]['answer_kind'] == angle and calls[-1][1]['body'] == THEME_CLARIFIED_FORMS[position]
    assert result.candidate.text == THEME_DISPLAY_WORDING_CORRECTIONS[theme, lead + previous]
    history = HistoryQuestion(id=UUID(int=45), lane='theme', theme=theme, question_text=lead + previous,
                              issued_on='2026-12-15', answered_at='2026-12-15T16:00:00+09:00',
                              answer_text='その日の状況によります。')
    assert history.model_dump()['question_text'] == result.candidate.text
    assert history.question_text == lead + previous and history.model_dump()['answer_text'] == history.answer_text
    edited = history.model_copy(update={'question_text': '例えば、' + lead + previous})
    assert edited.model_dump()['question_text'] == edited.question_text


SHIFT = '後輩が予定を確認したいと伝えた後で、私は休日出勤を引き受けた'


@pytest.mark.parametrize('clip', [SHIFT, '私は休日出勤を引き受けた', '休日出勤を引き受けた', '引き受けた'])
def test_ask_what_the_writer_considered_between_the_two_replies(clip):
    result, calls = run(material(source('上司に頼まれた。' + SHIFT + '。')), ask(quote=clip), 'そうしたのはなぜですか？')
    body = '後輩がそう伝えてから、ご自身が休日出勤を引き受けるまでに、どんなことを考えていましたか？'
    assert result.candidate.text == f'「{SHIFT}」と書いていましたが、{body}'
    assert calls[-1][1]['citation'] == SHIFT and calls[-1][1]['body'] == body
    assert '二人の返事を一続きに引用' in calls[0][0]


@pytest.mark.parametrize('choice,body', [
    ('新人が断った後で、私は当番を引き受けた', '新人が断ってから、ご自身が当番を引き受けるまでに、どんなことを考えていましたか？'),
    ('先輩が引き受けた後で、私は断った', '先輩が引き受けてから、ご自身が断るまでに、どんなことを考えていましたか？'),
    ('後輩が予定を確認したいと言った後で、私は返事を保留した', '後輩がそう言ってから、ご自身が返事を保留するまでに、どんなことを考えていましたか？'),
    ('同僚が当番を断ってから、自分が引き受けた', '同僚が当番を断ってから、ご自身が引き受けるまでに、どんなことを考えていましたか？'),
    ('後輩が断りづらそうに見えた', 'どんな様子から、そう感じましたか？'),
    ('相手が返事をためらっているように見えた', 'どんな様子から、そう感じましたか？'),
    ('私は後輩が返事をするまで待った', '後輩が返事をするまで待ったのは、どんな理由からですか？'),
    ('後輩に先に返事をしてもらった', '相手に先に返事をしてもらったのは、どんな理由からですか？'),
    ('新人に考える時間を残した', '考える時間を残したのは、どんな理由からですか？'),
    ('上司に予定を確認したいと伝えた', '予定を確認したいと伝えたのはどんな理由からですか？'),
    ('予定を確認してから返事をしたいと答えた', '予定を確認してから返事をしたいと答えたのはどんな理由からですか？'),
    ('返事を少し待ってほしいと伝えた', '返事を少し待ってほしいと伝えたのはどんな理由からですか？'),
    ('返事を急がなかった', '返事を急がなかったのは、どんな理由からですか？'),
    ('上司の前で断りにくかった', 'そのとき、どんな事情で断りにくいと感じましたか？'),
])
def test_ask_about_the_stated_action_or_impression(choice, body):
    rows = material(source('今日は忙しかった。', action=choice + '。'))
    result, calls = run(rows, ask(source='r1.action', quote=choice), 'そうしたのはなぜですか？')
    assert result.candidate.text == f'「{choice}」と書いていましたが、{body}'
    assert calls[-1][1]['citation'] == choice and calls[-1][1]['body'] == body


@pytest.mark.parametrize('text,quote', [
    (SHIFT, '後輩が予定を確認したいと伝えた'),
    (SHIFT + '。自分の担当だったからです', '私は休日出勤を引き受けた'),
    (SHIFT + 'わけではない', '私は休日出勤を引き受けた'),
    (SHIFT + 'と聞いた', SHIFT),
    (SHIFT + '。後輩が自分の希望を言えるようにしたかったから', SHIFT),
    ('後輩が断りづらそうに見えたと聞いた', '後輩が断りづらそうに見えた'),
    ('後輩が断りにくそうに見えたわけではない', '後輩が断りにくそうに見えた'),
    ('先輩には後輩が断りづらそうに見えた', '後輩が断りづらそうに見えた'),
    ('後輩が予定を確認したいと言った', '後輩が予定を確認したいと言った'),
    ('後輩が断ったので、私は休日出勤を引き受けた', '私は休日出勤を引き受けた'),
    ('新人が断った後で、私は当番を引き受けた', '新人が断った'),
    ('後輩が断った後で、上司が引き受けた', '後輩が断った後で、上司が引き受けた'),
    ('先輩が断った後で、後輩が引き受けた', '後輩が引き受けた'),
    ('後輩が予定を確認したいと伝えた', '後輩が予定を確認したいと伝えた'),
    ('後輩から予定を確認したいと言われた', '後輩から予定を確認したいと言われた'),
    ('後輩は断りづらいと言っていた', '後輩は断りづらいと言っていた'),
    ('上司に予定を確認したいと言われた', '上司に予定を確認したいと言われた'),
])
def test_do_not_ask_for_an_existing_reason_or_another_persons_motive(text, quote):
    result, _ = run(material(source(text + '。')), ask(quote=quote), 'そうしたのはなぜですか？')
    assert result.candidate is None


def test_independent_read_can_still_reject_a_well_formed_question():
    rejected, _ = run(material(source(SHIFT + '。')), ask(quote=SHIFT), 'そうしたのはなぜですか？',
                      reading={'verdict': 'reject', 'reason': 'already_answered'})
    assert rejected.candidate is None
