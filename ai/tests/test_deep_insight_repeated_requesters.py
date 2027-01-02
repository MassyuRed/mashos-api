"""A possessive must match the requester and task in the preceding sentence."""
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


_FIRST = '私は姉の犬の散歩を引き受けた'
_LAST = '私は弟の犬の散歩を断った'
_TEXT = f'姉に犬の散歩を頼まれた。{_FIRST}。弟にも犬の散歩を頼まれた。{_LAST}。'
_WHY = f'雨がやんだから、{_FIRST}。'
_QUESTION = '弟から犬の散歩を頼まれたとき、断ったのはなぜですか？'


_WATER = '祖母から花の水やりを頼まれた。私は祖母の花の水やりを断った。祖父からも花の水やりを頼まれた。私は祖父の花の水やりを引き受けた。'
_BUSY = '祖母の花の水やりは、部活と重なったので断った。'


@pytest.mark.parametrize('field', ['thought', 'action'])
@pytest.mark.parametrize('text,reason,selected,requester,task,act', [
    (_WATER, _BUSY, '私は祖父の花の水やりを引き受けた', '祖父', '花の水やり', '引き受けた'),
    (_WATER.replace('花の水やり', '皿洗い'), '私が祖父の皿洗いを引き受けたのは、時間があったから。',
     '私は祖母の皿洗いを断った', '祖母', '皿洗い', '断った'),
    (_TEXT, _WHY, _LAST, '弟', '犬の散歩', '断った'),
    ('石原さんから朗読会の受付を頼まれた。石原さんの依頼を引き受けた。藤田さんからも朗読会の受付を頼まれた。藤田さんの依頼は断った。',
     '藤田さんに頼まれた朗読会の受付は、旅行と重なったので断った。', '石原さんの依頼を引き受けた', '石原さん', '朗読会の受付', '引き受けた'),
    ('従妹から引っ越しの荷造りを手伝ってほしいと頼まれた。従妹の分は断った。叔母にも引っ越しの荷造りを手伝ってほしいと頼まれた。叔母の分は引き受けた。',
     '叔母の引っ越しの荷造りは、子どもの頃お世話になったお礼をしたくて引き受けた。', '従妹の分は断った', '従妹', '引っ越しの荷造りの手伝い', '断った'),
    (_TEXT, '私が弟の犬の散歩を断ったのは、先約があったから。', _FIRST, '姉', '犬の散歩', '引き受けた'),
    (_TEXT.replace('弟の犬', '弟から頼まれた犬'), _WHY, '私は弟から頼まれた犬の散歩を断った', '弟', '犬の散歩', '断った'),
    ('私は父から買い出しを頼まれた。私は父の買い出しを断った。母からも買い出しを頼まれた。私は母の買い出しを引き受けた。',
     '私は時間があったので、母に頼まれた買い出しを引き受けた。', '私は父の買い出しを断った', '父', '買い出し', '断った'),
    ('部長から校正を依頼された。僕は部長の校正を断った。課長から校正を依頼された。僕は課長の校正を引き受けた。',
     '僕は部長の校正を断った。通院と重なったからだ。', '僕は課長の校正を引き受けた', '課長', '校正', '引き受けた'),
])
def test_request_and_personal_reply_bound_across_sentences(field, text, reason, selected, requester, task, act):
    packet = material(source(text, action=reason) if field == 'thought' else source(reason, action=text))
    plan = ask(source='r1.' + field, quote=selected)
    result, calls = run(packet, plan)
    assert calls[0][1]['decision_candidate'] == plan
    assert result.candidate.text == f'{requester}から{task}を頼まれたとき、{act}のはなぜですか？'
    receipt = result.candidate.receipt
    assert receipt['field'] == field and text[receipt['start']:receipt['end']] == selected
    assert short_answers._decision(text, result.candidate.text, receipt['start'], receipt['end']) == (requester, task, act)
    for quote in text.strip('。').split('。')[1::2]:
        if quote != selected:
            assert run(packet, dict(plan, quote=quote))[0].candidate is None
    assert run(packet, dict(plan, quote=task + 'を' + act))[0].candidate is None
    assert run(packet, plan, reading={'判定': '不明'})[0].candidate is None


@pytest.mark.parametrize('quote', ['祖母の花の水やりは', '祖母の花の水やり', '部活と重なったので断った'])
def test_topic_is_not_a_second_decision_in_a_complete_explanation(quote):
    packet = material(source(_WATER, action=_BUSY))
    assert run(packet, ask(source='r1.action', quote=quote))[0].candidate is None


@pytest.mark.parametrize('text,reason', [
    (_WATER.replace('祖父の花の水やり', '祖父の分'), _BUSY),
    (_WATER.replace('私は祖父', '私は祖母'), _BUSY),
    (_WATER.replace('私は祖父', '兄は祖父'), _BUSY),
    (_WATER.replace('祖父の花', '祖父の庭'), _BUSY),
    (_WATER, _BUSY.replace('花の水やり', '野菜の水やり')),
    (_WATER.replace('花の水やり', '返事の取り消し'), _BUSY.replace('花の水やり', '返事の取り消し')),
    (_TEXT.replace('姉の犬', '母の犬'), _WHY), (_TEXT.replace('弟にも', '兄にも'), _WHY),
    (_TEXT.replace('私は弟', '妹は弟'), _WHY), (_TEXT.replace('私は弟', '僕は弟'), _WHY),
    (_TEXT.replace('私は姉', '弟は姉'), _WHY), (_TEXT.replace('弟の犬の散歩', '弟の猫の世話'), _WHY),
    (_TEXT.replace('引き受けた', '断った'), _WHY), (_TEXT.replace('弟', '姉'), _WHY),
    (_TEXT, _WHY.replace('私は', '母が')), (_TEXT, _WHY.replace('私は', '僕は')),
    (_TEXT, _WHY.replace('姉の犬', '兄の犬')), (_TEXT, _WHY.replace('姉の犬', '弟の犬')),
    (_TEXT, _WHY.replace('引き受けた', '断った')), (_TEXT, _WHY.replace('やんだ', 'やんだらしい')),
    (_TEXT, _WHY.replace('姉の', '')), (_TEXT, _WHY + '先約があったので、私は弟の犬の散歩を断った。'),
    (_TEXT, _WHY + '訂正、どちらもまだ返事をしていない。'), (_TEXT + 'その後、両方断った。', _WHY),
])
def test_missing_or_conflicting_requester_work_reply_or_justification(text, reason):
    packet = material(source(text, action=reason))
    for quote in text.split('。')[1:4:2]:
        result, calls = run(packet, ask(quote=quote))
        assert 'decision_candidate' not in calls[0][1] and result.candidate is None


@pytest.mark.parametrize('key', ['emlis_open_question', 'emlis_skipped_question'])
@pytest.mark.parametrize('prior', [_QUESTION, '弟の犬の散歩を断ったのはなぜですか？'])
def test_no_duplicate_from_possessive_or_request_form(key, prior):
    packet = material(source(_TEXT, action=_WHY, **{key: prior}))
    result, calls = run(packet, ask(quote=_LAST))
    assert 'decision_candidate' not in calls[0][1] and result.candidate is None


def test_map_and_route_anchor_keep_the_other_requester_out(choice_sql_source, monkeypatch):
    db = choice_sql_source
    sql_script(db, '20261121194000_deep_insight_question_by_id.sql')
    answer = '先約があったからです。'
    saved, call, answers = _save_deep_answers(
        db, monkeypatch, quote=_LAST, record_text=_TEXT, record_action=_WHY,
        record_target=_QUESTION, scene='favors', theme_body='引き受けるかどうか、何を一番重視して決めますか？',
        answers_by_lane=[('records', answer), ('theme', '自分の予定に無理がないかどうかです。')])
    for tier in ('plus', 'premium'):
        _execute(db, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['report_id'] == saved['report_id'] and view['map_subscription_tier'] == tier
        assert '弟から頼まれた犬の散歩' in view['content_text'] and '姉' not in view['content_text']
        edge, = view['meta']['edges']
        assert '先約があった' in edge['explanation'] and '雨' not in edge['explanation']
        node, = (n for n in view['meta']['nodes'] if n['node_ref'] == edge['to_ref'])
        assert node['title'] == '弟から頼まれた犬の散歩を断った'
        raw = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=edge['from_ref'])
        item, = maps._project_evidence(OWNER, raw)
        assert answers[item['id']] == (_QUESTION, answer)


def test_the_explanation_itself_is_not_an_unexplained_action():
    packet = material(source('私は母に頼まれた買い出しを断った。私は父に頼まれた買い出しを引き受けた。',
                             action='私は母に頼まれた買い出しを断った。財布を忘れたからだ。'))
    for quote in ('財布を忘れたからだ', '財布を忘れた'):
        result, calls = run(packet, ask(source='r1.action', quote=quote))
        assert result.candidate is None
        assert calls[0][1]['decision_candidate']['quote'] == '私は父に頼まれた買い出しを引き受けた'


def test_unresolved_possessive_does_not_allow_detached_reply_from_either_speaker():
    text = '古川さんに校正を頼まれた。古川さんの分は断った。田中さんにも校正を頼まれた。森さんの分は引き受けた。'
    packet = material(source(text, action='田中さんの校正は、通院と重なったので断った。'))
    for quote in ('古川さんの分は断った', '森さんの分は引き受けた'):
        result, calls = run(packet, ask(quote=quote))
        assert result.candidate is None and 'decision_candidate' not in calls[0][1]


# A single request sentence can refer to two separate favours. Retain
# only the writer's verbatim reply to the person whose reason is unknown.
_PAIR = '妹と伯父から別々に犬の散歩を頼まれた。妹の分は断って、伯父の分を引き受けた。'
_FIRST_REASON = '妹の頼みを断ったのは、ちょうど歯医者の予約があったから。'


@pytest.mark.parametrize('field', ['thought', 'action'])
@pytest.mark.parametrize('record,reason,wanted,who,task,act', [
    (_PAIR, _FIRST_REASON, '伯父の分を引き受けた', '伯父', '犬の散歩', '引き受けた'),
    (_PAIR, '伯父の分を引き受けたのは、時間があったから。', '妹の分は断って', '妹', '犬の散歩', '断った'),
    ('父と姉からそれぞれ原稿の校正を頼まれた。父の分は引き受けて、姉の分を断った。',
     '父の分は原稿を読んでみたかったので引き受けた。', '姉の分を断った', '姉', '原稿の校正', '断った'),
    ('同僚と部長から別々に買い出しを頼まれた。同僚の依頼を引き受けた。部長の依頼は断った。',
     '部長からの依頼を断ったのは電車に間に合わなくなるからだ。', '同僚の依頼を引き受けた', '同僚', '買い出し', '引き受けた'),
    (_WATER.replace('花の水やり', '庭の草むしり'), _BUSY.replace('花の水やり', '庭の草むしり'),
     '私は祖父の庭の草むしりを引き受けた', '祖父', '庭の草むしり', '引き受けた'),
])
def test_distributed_requests_bind_the_named_answer_in_either_field(field, record, reason, wanted, who, task, act):
    packet = material(source(record, action=reason) if field == 'thought' else source(reason, action=record))
    plan = ask(source='r1.' + field, quote=wanted)
    result, calls = run(packet, plan)
    assert calls[0][1]['decision_candidate'] == plan
    item = result.candidate
    assert item.text == f'{who}から{task}を頼まれたとき、{act}のはなぜですか？'
    start, end = item.receipt['start'], item.receipt['end']
    assert record[start:end] == wanted and short_answers._decision(record, item.text, start, end) == (who, task, act)
    assert run(packet, dict(plan, quote=act))[0].candidate is None
    assert run(packet, plan, reading={'判定': '不明'})[0].candidate is None


@pytest.mark.parametrize('record,reason', [
    (_PAIR.replace('妹と伯父', '妹と妹'), _FIRST_REASON),
    (_PAIR.replace('妹と伯父', '妹と母'), _FIRST_REASON),
    (_PAIR.replace('伯父の分', '母の分'), _FIRST_REASON),
    (_PAIR.replace('断って', '引き受けて'), _FIRST_REASON),
    ('兄が' + _PAIR, _FIRST_REASON),
    (_PAIR.replace('別々に', '一緒に'), _FIRST_REASON),
    (_PAIR + '訂正、二人とも断った。', _FIRST_REASON),
    (_PAIR, _FIRST_REASON.replace('断った', '引き受けた')),
    (_PAIR, _FIRST_REASON.replace('妹の', '姉の')),
    (_PAIR, _FIRST_REASON + '伯父の分は時間があったので引き受けた。'),
])
def test_detached_or_revised_replies_never_stand_in_for_identified_speakers(record, reason):
    packet = material(source(record, action=reason))
    for quote in ('妹の分は断って', '伯父の分を引き受けた', '妹の分は断って、伯父の分を引き受けた'):
        if quote in record:
            result, calls = run(packet, ask(quote=quote))
            assert 'decision_candidate' not in calls[0][1] and result.candidate is None


def test_later_explanation_and_shared_verb_cannot_be_asked_again():
    packet = material(source(_FIRST_REASON, action=_PAIR))
    plan = ask(source='r1.action', quote='伯父の分を引き受けた', ask='伯父の分を引き受けた理由')
    result, calls = run(packet, plan)
    assert result.candidate.text == '伯父から犬の散歩を頼まれたとき、引き受けたのはなぜですか？'
    assert not calls[1][1]['quote']
    for quote in ('妹の分は断って', '妹の分は断って、伯父の分を引き受けた'):
        assert run(packet, ask(source='r1.action', quote=quote))[0].candidate is None
    assert run(packet, ask(quote=_FIRST_REASON.rstrip('。')))[0].candidate is None
    for key in ('emlis_open_question', 'emlis_skipped_question'):
        packet = material(source(_FIRST_REASON, action=_PAIR, **{key: result.candidate.text}))
        assert run(packet, plan)[0].candidate is None
