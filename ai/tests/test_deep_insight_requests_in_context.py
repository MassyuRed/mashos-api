"""What matters when deciding is independent of why this reply was given."""
import asyncio
import json

import pytest

import analysis_cumulative_service as maps
import analysis_if_route_service as service
import analysis_if_route_store as store
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from test_analysis_cumulative_model_source import sql_source as sql_source  # noqa: PLC0414
from test_analysis_if_routes import OWNER, packet, response
from test_analysis_if_service import request_body
from test_analysis_merge_scoped_commitments import choice_sql_source as choice_sql_source  # noqa: PLC0414
from test_deep_insight_answer_history import _execute
from test_deep_insight_question_generation import ask, material, run, source
from test_deep_insight_reply_changes import _save_deep_answers, sql_script


_RECORD = '同僚から休日出勤を頼まれた。予定を確認してから断った。'
_QUESTION = '同僚から休日出勤を頼まれ、予定を確認したあと、断ったのはなぜですか？'
_PAST = '子どもと過ごす時間を大切にしたかったからです。'
_THEME = '人から頼み事を受けたとき、引き受けるかどうかの決め手は何ですか？'
_ANSWER = '自分の予定に無理がないかどうかです。'


def test_saved_grounds_for_two_kinds_of_questions_do_not_exchange_meanings(choice_sql_source, sql_source, monkeypatch):
    db = choice_sql_source
    sql_script(db, '20261121194000_deep_insight_question_by_id.sql')
    saved, call, answers = _save_deep_answers(
        db, monkeypatch, quote='断った', record_text=_RECORD, record_target=_QUESTION,
        scene='favors', theme_body='引き受けるかどうか、何を一番重視して決めますか？',
        answers_by_lane=[('records', _PAST), ('theme', _ANSWER)])
    for tier in ('plus', 'premium'):
        _execute(db, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['report_id'] == saved['report_id'] and view['map_subscription_tier'] == tier
        past, general = view['meta']['overview']['primary_structures']
        assert past['scope'] == 'in_this_record' and general['scope'] == 'self_report'
        assert past['description'] == '予定を確認したあと、休日出勤を断りました。' + _PAST
        assert general['description'] == '引き受けるかどうかの決め手は「自分の予定に無理がないかどうか」です。'
        assert all(s['description'] in view['content_text'] for s in (past, general))
        edge, = view['meta']['edges']
        assert edge['explanation'] == past['description']
        ref, = general['node_refs']
        nodes = {node['node_ref']: node for node in view['meta']['nodes']}
        assert nodes[edge['to_ref']]['explanation'] == _RECORD
        for node, pair in ((edge['from_ref'], (_QUESTION, _PAST)), (ref, (_THEME, _ANSWER))):
            raw = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=node)
            item, = maps._project_evidence(OWNER, raw)
            assert answers[item['id']] == pair
            assert item['deep_insight'] == dict(question_text=pair[0], answer_text=pair[1])

    # Following the decision (not the reason node) must still retrieve
    # that answer for IF. The separate theme answer is not its reason.
    sql_script(db, '20261201051517_analysis_if_history_offsets.sql')
    monkeypatch.setattr(store, '_rpc', sql_source[1])
    monkeypatch.setattr(service, 'observed_mode', lambda: 'development')
    selected = edge['to_ref']
    limit = '働けるのは3時間まで。'

    async def choices(prepared):
        data = json.loads(prepared.messages()[1]['content'])
        assert data['reflection_answers'] == [dict(anchors=[selected], text=_PAST)]
        assert _ANSWER not in prepared.messages_json and _QUESTION not in prepared.messages_json
        proposal = packet(prepared)
        for row, (title, step, unknown) in zip(proposal['scenarios'], (
            ('空いている時間を伝える自分', '予定を確認し、午後なら3時間働けると伝えます。', '午後に人手が必要'),
            ('担当する仕事を相談する自分', '3時間でどの作業を担当できるか、上司に相談します。', '担当できる作業がある'),
            ('別の日の準備を申し出る自分', '今回は出勤を断り、平日にできる準備があるか聞きます。', '平日に準備ができる'),
        ), strict=True):
            row.update(label=title, frictions=[], unmodelled_factors=[unknown + 'かどうか'])
            row['nodes'][1]['text'] = step
            row['nodes'][2]['text'] = unknown + 'かは分かりません。'
        return response(prepared, proposal)

    wish = '上司から休日出勤を頼まれた。自分の予定も大切にしながら、無理のない範囲で協力したい。'
    body = dict(request_body(dict(projection=view['meta']), count=3), branch_point_id=selected,
                branch_intent_text=wish, constraint_texts=[limit], constraints_confirmed=True)
    item = asyncio.run(service.create_scenario_set(OWNER, body, model_source=choices))
    assert item['status'] == 'GENERATED'
    reread = asyncio.run(service.get_artifact(OWNER, 'scenario_set', item['id']))
    assert reread['projection'] == item['projection']
    assert len(item['projection']['scenarios']) == 3
    for card in item['projection']['scenarios']:
        assert card['required_conditions'] == card['edges'][0]['visible_condition_labels'] == [limit]
        assert '子ども' not in card['nodes'][1]['visible_label']


@pytest.mark.parametrize('quote', ['予定を確認してから', '断った', '予定を確認してから断った'])
def test_identify_the_reply_after_the_check_and_read_earlier_questions(quote):
    result, _ = run(material(source(_RECORD)), ask(quote=quote), 'そうしたのはなぜですか？')
    q = result.candidate
    assert q.text == _QUESTION
    for prompt in (_QUESTION, _QUESTION.replace('断ったのはなぜですか？', '断る決め手になったのは何でしたか？'),
                   '「予定を確認してから断った」と書いていましたが、予定を確認したあと、断る決め手になったのは何でしたか？'):
        assert short._decision(_RECORD, prompt, q.receipt['start'], q.receipt['end']) == ('同僚', '休日出勤', '断った')
    assert not short._decision(_RECORD, _QUESTION.replace('同僚', '店長'), q.receipt['start'], q.receipt['end'])


@pytest.mark.parametrize('answer', [
    '家族との約束を守れるかどうかです。', _ANSWER, '自分の担当かどうかです。', '子どもと過ごす時間を確保できるかどうか。'])
def test_decision_criteria_do_not_prove_a_past_reason(answer):
    assert short._theme('人間関係', _THEME, answer)[2] == answer.rstrip('。').removesuffix('です')
    assert not short._record_reasons(_QUESTION, answer)
    assert not short._theme('人間関係', _THEME, _PAST)
    assert not short._theme('人間関係', _THEME, '友人は' + answer)
    assert not short._record_reasons(_QUESTION, '友人が' + _PAST)


@pytest.mark.parametrize('reply, reason', [
    ('引き受けた', '生活費を稼ぎたかった'), ('断った', '自分の時間を守りたかった'),
])
def test_short_reply_after_the_only_request_still_requires_independent_review(reply, reason):
    original = material(source(f'同僚から休日出勤を頼まれた。{reply}。'))
    draft = reply + 'のは、どんな理由からですか？'
    result, calls = run(original, ask(quote=reply), draft)
    assert calls[-1][1]['citation'] == reply and '二文目' in calls[-1][1]['出力形式']['本人の判断']
    assert result.candidate.text == f'同僚から休日出勤を頼まれたとき、{reply}のはなぜですか？'
    assert short._record_reasons(result.candidate.text, reason + 'からです。') == (reason,)
    for other, motivation, decision in [
        (reply, '', '不明'), (reply, reason, '出題'), ('保留した', '', '出題'),
    ]:
        review = {'本人の判断': other, '動機': motivation, '判定': decision}
        rejected, _ = run(original, ask(quote=reply), draft, reading=review)
        assert not rejected.candidate and rejected.rejection_stage == 'reader'
