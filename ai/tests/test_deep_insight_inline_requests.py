"""Bind a complete reply to its requester even when both appear in one sentence."""
import asyncio

import pytest

import analysis_cumulative_service as maps
from cocolon_meaning_experience_engine.cores.analysis import short_answers
from test_analysis_cumulative_model_source import sql_source as sql_source
from test_analysis_if_routes import OWNER
from test_analysis_merge_scoped_commitments import choice_sql_source as choice_sql_source
from test_deep_insight_answer_history import _execute
from test_deep_insight_question_generation import ask, material, run, source
from test_deep_insight_reply_changes import _save_deep_answers, sql_script

_YES = '私は顧客に頼まれた地図の翻訳を引き受けた'
_NO = '私は先生に頼まれた地図の翻訳を断った'
_TEXT = f'{_YES}。{_NO}。'
_REASON = '私は日程が合ったので、顧客から頼まれた地図の翻訳を引き受けた。'
_QUESTION = '先生から地図の翻訳を頼まれたとき、断ったのはなぜですか？'


@pytest.mark.parametrize('field', ['thought', 'action'])
@pytest.mark.parametrize('first,second,other,open_index,who,task', [
    (_YES, _NO, _REASON, 1, '先生', '地図の翻訳'),
    ('私は母に頼まれた買い出しを断った', '私は父に頼まれた買い出しを引き受けた',
     '私は母に頼まれた買い出しを断った。財布を忘れたからだ。', 1, '父', '買い出し'),
    ('加藤さんから頼まれた受付を私は引き受けた', '坂本さんから頼まれた受付を私は断った',
     '私は通院と重なったので、坂本さんから頼まれた受付を断った。', 0, '加藤さん', '受付'),
    ('先輩からの代筆の依頼は断った', '後輩からの代筆の依頼は引き受けた',
     '私が後輩からの代筆の依頼を引き受けたのは、原稿が短かったから。', 0, '先輩', '代筆'),
    ('私は叔母に頼まれた庭の草取りを引き受けた', '私は叔父に頼まれた庭の草取りを断った',
     '私は道具が足りないから叔父に頼まれた庭の草取りを断った。', 0, '叔母', '庭の草取り'),
    ('兄から駅までの送迎を頼まれて、私は断った', '妹から駅までの送迎を頼まれて、私は引き受けた',
     '帰り道に寄れるので、私は妹から頼まれた駅までの送迎を引き受けた。', 0, '兄', '駅までの送迎'),
])
def test_only_the_reply_without_an_explanation_is_eligible(field, first, second, other, open_index, who, task):
    text = f'{first}。{second}。'
    packet = material(source(text, action=other) if field == 'thought' else source(other, action=text))
    wanted, explained = (first, second) if open_index == 0 else (second, first)
    reply = '断った' if wanted.endswith('断った') else '引き受けた'
    plan = ask(source='r1.' + field, quote=wanted)
    result, calls = run(packet, plan)
    assert calls[0][1]['decision_candidate'] == plan
    assert result.candidate.text == f'{who}から{task}を頼まれたとき、{reply}のはなぜですか？'
    receipt = result.candidate.receipt
    assert receipt['field'] == field and text[receipt['start']:receipt['end']] == wanted
    assert short_answers._decision(text, result.candidate.text, receipt['start'], receipt['end']) == (who, task, reply)
    assert run(packet, dict(plan, quote=explained))[0].candidate is None
    opposite = 'action' if field == 'thought' else 'thought'
    assert run(packet, ask(source='r1.' + opposite, quote=other.split('。')[0]))[0].candidate is None
    assert run(packet, plan, reading={'判定': '不明'})[0].candidate is None


@pytest.mark.parametrize('altered', [
    _REASON.replace('私は', '兄が'), _REASON.replace('私は', '妹は'), _REASON.replace('地図', '文書'),
    _REASON.replace('顧客', '友人'), _REASON.replace('顧客', '先生'), _REASON.replace('引き受けた', '断った'),
    _REASON.replace('引き受けた', '引き受けたらしい'), _REASON.replace('日程が合った', '彼が断った'),
    _REASON.replace('日程が合った', '兄が足りない'), _REASON + '訂正、後から両方断った。',
    _REASON + '私は通院と重なったので、先生に頼まれた地図の翻訳を断った。',
])
def test_conflicting_unattributed_and_complete_explanations_do_not_reopen_either_reply(altered):
    for quote in (_YES, _NO):
        result, calls = run(material(source(_TEXT, action=altered)), ask(quote=quote))
        assert 'decision_candidate' not in calls[0][1] and result.candidate is None


@pytest.mark.parametrize('text', [
    _TEXT.replace('私は先生', '姉は先生'), _TEXT.replace('私は顧客', '先輩は顧客'),
    _TEXT.replace('私は先生', '私は母の代わりに先生'), _TEXT + '訂正、結局両方引き受けた。',
    _TEXT.replace('先生', '顧客'), _TEXT.replace('引き受けた', '断った'),
])
def test_mixed_speakers_repetitions_and_changes_do_not_use_a_generic_fallback(text):
    for quote in text.split('。')[:2]:
        result, calls = run(material(source(text, action=_REASON)), ask(quote=quote))
        assert 'decision_candidate' not in calls[0][1] and result.candidate is None


@pytest.mark.parametrize('key', ['emlis_open_question', 'emlis_skipped_question'])
@pytest.mark.parametrize('prior', [_QUESTION, f'「{_NO}」と書いていましたが、断る決め手になったのは何でしたか？'])
def test_already_asked_including_older_wording(key, prior):
    packet = material(source(_TEXT, action=_REASON, **{key: prior}))
    result, calls = run(packet, ask(quote=_NO))
    assert not result.candidate and 'decision_candidate' not in calls[0][1]


def test_selected_request_and_its_own_answer_are_read_back_together(choice_sql_source, monkeypatch):
    db = choice_sql_source
    sql_script(db, '20261121194000_deep_insight_question_by_id.sql')
    answer = '準備する時間がなかったからです。'
    saved, call, answers = _save_deep_answers(
        db, monkeypatch, quote=_NO, record_text=_TEXT, record_action=_REASON,
        record_target=_QUESTION, scene='favors', theme_body='引き受けるかどうか、何を一番重視して決めますか？',
        answers_by_lane=[('records', answer), ('theme', '自分の予定に無理がないかどうかです。')])
    for tier in ('plus', 'premium'):
        _execute(db, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['report_id'] == saved['report_id'] and view['map_subscription_tier'] == tier
        assert '先生から頼まれた地図の翻訳' in view['content_text'] and '顧客' not in view['content_text']
        edge, = view['meta']['edges']
        assert '準備する時間がなかった' in edge['explanation'] and '日程' not in edge['explanation']
        raw = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=edge['from_ref'])
        item, = maps._project_evidence(OWNER, raw)
        assert answers[item['id']] == (_QUESTION, answer)


def test_unrecognized_task_cannot_hide_the_second_speaker():
    row = source('私は弟に頼まれた荷造りを断った。姉は兄に頼まれた荷造りを引き受けた。',
                 action='私は通院と重なったので弟に頼まれた荷造りを断った。')
    for quote in row['thought'].strip('。').split('。'):
        result, calls = run(material(row), ask(quote=quote))
        assert 'decision_candidate' not in calls[0][1] and result.candidate is None
