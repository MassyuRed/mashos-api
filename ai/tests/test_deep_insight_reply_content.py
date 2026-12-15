"""Keep the question on the content of an answer and the order of the person's choices."""
from uuid import UUID

import pytest

from api_deep_insight import HistoryQuestion
from cocolon_meaning_experience_engine.deep_insight_theme import (
    THEME_CLARIFIED_FORMS, THEME_SCENES, _PREVIOUS_CONDITIONAL_BODIES,
)
from test_deep_insight_question_generation import ask, material, run, select_theme_angle, source, theme_run


@pytest.mark.parametrize('position', [
    ('自分の価値観', 'spare_time', 'boundary'),
    ('自分の価値観', 'privacy', 'outcome'),
    ('自分の価値観', 'repair', 'outcome'),
    ('仕事・学び', 'sources', 'priority'),
    ('仕事・学び', 'sources', 'cue'),
    ('日々の過ごし方', 'screen', 'outcome'),
    ('日々の過ごし方', 'transition', 'priority'),
    ('これからのこと', 'time_budget', 'cue'),
    ('これからのこと', 'milestone', 'cue'),
    ('これからのこと', 'postpone', 'outcome'),
    ('これからのこと', 'support', 'outcome'),
    ('これからのこと', 'leave_space', 'outcome'),
])
def test_prior_body_gets_the_same_reviewed_theme_as_a_new_draft(position):
    theme, scene, angle = position
    old = _PREVIOUS_CONDITIONAL_BODIES[position]
    body = THEME_CLARIFIED_FORMS[position]
    result, calls = theme_run(theme, old, choose_theme=select_theme_angle(scene, angle))
    assert calls[-1][1]['answer_kind'] == angle and calls[-1][1]['body'] == body
    lead = THEME_SCENES[theme][scene] + '、'
    assert result.candidate.text == lead + body
    previous = HistoryQuestion(id=UUID(int=43), lane='theme', theme=theme, question_text=lead + old,
                               issued_on='2026-12-10', answered_at='2026-12-10T18:00:00+09:00',
                               answer_text='その日の予定を考えます。')
    assert previous.model_dump()['question_text'] == result.candidate.text
    assert previous.question_text == lead + old and previous.model_dump()['answer_text'] == previous.answer_text
    modified = previous.model_copy(update={'question_text': '昨日、' + lead + old})
    assert modified.model_dump()['question_text'] == modified.question_text


@pytest.mark.parametrize('record,target', [
    ('夕食に行くと答えた', '行くと答えたのはどんな理由からですか？'),
    ('食事には行かないと伝えました', '行かないと伝えたのはどんな理由からですか？'),
    ('荷物を取りに行くと伝えた', '取りに行くと伝えたのはどんな理由からですか？'),
    ('道具を持って行くと伝えた', '持って行くと伝えたのはどんな理由からですか？'),
    ('旅行には参加しないと答えた', '参加しないと答えたのはどんな理由からですか？'),
    ('受付を引き受けると返事をした', '引き受けると返事をしたのはどんな理由からですか？'),
    ('後輩には手伝わないと伝えた', '手伝わないと伝えたのはどんな理由からですか？'),
    ('上司に予定を確認してから返事をすると伝えた', '返事の前に予定を確かめると伝えたのは、どんな理由からですか？'),
    ('先に予定を確認した', '予定を先に確かめたのは、どんな理由からですか？'),
    ('予定を確認してから返事をした', '返事の前に予定を確かめたのは、どんな理由からですか？'),
    ('予定を確認してから断った', '予定を確認したあと、断る決め手になったのは何でしたか？'),
    ('手伝いの依頼への返事を保留にした', '返事を保留にしたのは、どんな理由からですか？'),
    ('返事を考え直した', '返事を考え直すきっかけは何でしたか？'),
    ('誘いを断ろうとした', '断ろうとしたのは、どんな理由からですか？'),
    ('頼みを断りきれなかった', 'そのとき、どんな事情で断りきれなかったのですか？'),
    ('友人の手伝いができなかった', 'そのとき、どんな事情で手伝いができなかったのですか？'),
    ('行くのをやめた', '行くのをやめたのは、どんな理由からですか？'),
])
def test_ask_about_the_concrete_response_without_turning_a_plan_into_an_action(record, target):
    rows = material(source('少し迷った。', action=record + '。'))
    result, calls = run(rows, ask(source='r1.action', quote=record), 'そうしたのはなぜですか？')
    assert result.candidate.text == f'「{record}」と書いていましたが、{target}'
    assert calls[-1][1]['citation'] == record and calls[-1][1]['body'] == target


@pytest.mark.parametrize('record,clip,action', [
    ('いったん断ったけれど、あとで引き受けた', '引き受けた', '引き受ける'),
    ('行くと返事をしたけど、あとから断った', '断った', '断る'),
    ('参加するつもりだったけど、後から断った', '断った', '断る'),
])
def test_short_reply_restores_a_unique_complete_sentence_before_independent_review(record, clip, action):
    rows = material(source('日曜日のこと。' + record + '。'))
    result, calls = run(rows, ask(quote=clip), 'そうしたのはなぜですか？')
    assert result.candidate.text == f'「{record}」と書いていましたが、最終的に{action}決め手になったのは何でしたか？'
    assert calls[1][1]['quote'] == record and calls[-1][1]['citation'] == record
    rejected, _ = run(rows, ask(quote=clip), 'そうしたのはなぜですか？',
                      reading={'verdict': 'reject', 'reason': 'already_answered'})
    assert rejected.candidate is None


@pytest.mark.parametrize('record,clip', [
    ('行くと答えたが、断った。先日も断った。', '断った'),
    ('一度断ったけど、引き受けたと聞いた。', '引き受けた'),
    ('一度断ったけど、引き受けたわけではない。', '引き受けた'),
    ('一度断ったけど、叔父が引き受けた。', '引き受けた'),
    ('断った。', '断った'),
    ('私は家族が手伝うと答えた。', '私は家族が手伝うと答えた'),
    ('昨日の会議で同僚が参加すると答えた。', '参加すると答えた'),
    ('友人に参加すると言われた。', '友人に参加すると言われた'),
    ('後輩が先に予定を確認すると答えた。', '後輩が先に予定を確認すると答えた'),
    ('行くと返事をしたけど、断った。仕事が入ったから。', '断った'),
    ('上司に行くと伝えた。予定が空いたからです。', '上司に行くと伝えた'),
    ('参加すると伝えた。相手が困っていたから。', '参加すると伝えた'),
])
def test_do_not_reask_known_reasons_or_infer_the_speaker_of_a_partial_reply(record, clip):
    result, calls = run(material(source(record)), ask(quote=clip), 'そうしたのはなぜですか？')
    assert not result.candidate and len(calls) == 1
