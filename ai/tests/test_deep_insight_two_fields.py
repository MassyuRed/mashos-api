"""Explaining one reply in another field leaves a second request open for reflection."""
import asyncio
import json

import pytest

import analysis_cumulative_service as maps
import analysis_if_route_service as service
import analysis_if_route_store as store
from cocolon_meaning_experience_engine.cores.analysis import short_answers
from cocolon_meaning_experience_engine.deep_insight_question import generate_question, prepare_question_material
from test_analysis_cumulative_model_source import sql_source as sql_source
from test_analysis_if_routes import OWNER, packet, response
from test_analysis_if_service import request_body
from test_analysis_merge_scoped_commitments import choice_sql_source as choice_sql_source
from test_deep_insight_answer_history import _execute
from test_deep_insight_distinct_task_replies import _GROUPED, _INTERLEAVED
from test_deep_insight_question_generation import ask, material, run, source
from test_deep_insight_reply_changes import _save_deep_answers, sql_script
from test_deep_insight_three_requests import _SAME_JOB

_EXPLAINED = '先輩から頼まれた会場の設営を引き受けたのは、時間があったからです。'
_TWO_REASONS = '先輩から頼まれた会場の設営を引き受けたのは、日程が合ったし、時間もあったからです。'
_TRANSLATION = '私は顧客から文書の翻訳を頼まれた。文書の翻訳は引き受けた。先生から地図の翻訳を頼まれた。地図の翻訳は断った。'
_DURING = '先輩に会場の設営を頼まれたとき、私が引き受けたのは、日程が合ったし、時間もあったからです。'
_TARGET = '会場の設営は断った'
_QUESTION = '同僚から会場の設営を頼まれたとき、断ったのはなぜですか？'


@pytest.mark.parametrize('field', ['thought', 'action'])
@pytest.mark.parametrize('text,reason,clip,explained,who,task,reply', [
    (_SAME_JOB, _DURING, _TARGET, '私は会場の設営を引き受けた', '同僚', '会場の設営', '断った'),
    (_SAME_JOB, '同僚から会場の設営を頼まれた時に断った理由は先約があったからだ。',
     '私は会場の設営を引き受けた', _TARGET, '先輩', '会場の設営', '引き受けた'),
    (_INTERLEAVED, '同僚から撮影を依頼されたときに僕が引き受けたのは時間があったためです。',
     '編集は断った', '撮影は引き受けた', '先輩', '編集', '断った'),
    (_GROUPED, '友人に受付を頼まれた時、断ったのは、時間がなかったから。',
     '案内は引き受けた', '受付は断った', '先輩', '案内', '引き受けた'),
    (_TRANSLATION, '文書の翻訳を引き受けたのは日程が合ったし、時間もあったからです。',
     '地図の翻訳は断った', '文書の翻訳は引き受けた', '先生', '地図の翻訳', '断った'),
    (_TRANSLATION, '先生に頼まれた地図の翻訳を断った理由は、先約があったし準備する時間もなかったためです。',
     '文書の翻訳は引き受けた', '地図の翻訳は断った', '顧客', '文書の翻訳', '引き受けた'),
    (_SAME_JOB, _TWO_REASONS, _TARGET, '私は会場の設営を引き受けた', '同僚', '会場の設営', '断った'),
    (_SAME_JOB, '先輩から頼まれた会場の設営を引き受けたのは、時間があったためです。',
     _TARGET, '私は会場の設営を引き受けた', '同僚', '会場の設営', '断った'),
    (_SAME_JOB, _EXPLAINED, _TARGET, '私は会場の設営を引き受けた', '同僚', '会場の設営', '断った'),
    (_SAME_JOB, '同僚に頼まれた会場の設営を断った理由は先約があったからだ。',
     '私は会場の設営を引き受けた', _TARGET, '先輩', '会場の設営', '引き受けた'),
    (_INTERLEAVED, '撮影を引き受けたのは時間があったから。', '編集は断った', '撮影は引き受けた', '先輩', '編集', '断った'),
    (_GROUPED, '先輩から頼まれた案内を引き受けたのは、時間があったからです。', '受付は断った', '案内は引き受けた',
     '友人', '受付', '断った'),
])
def test_question_and_evidence_refer_only_to_unexplained_choice(field, text, reason, clip, explained, who, task, reply):
    row = source(text, action=reason) if field == 'thought' else source(reason, action=text)
    key = 'r1.' + field
    plan = ask(source=key, quote=clip)
    result, calls = run(material(row), plan)
    assert calls[0][1]['decision_candidate'] == plan
    assert result.candidate.text == f'{who}から{task}を頼まれたとき、{reply}のはなぜですか？'
    receipt = result.candidate.receipt
    assert receipt['field'] == field
    start, end = receipt['start'], receipt['end']
    assert text[start:end] == clip == calls[-1][1]['citation']
    assert short_answers._decision(text, result.candidate.text, start, end) == (who, task, reply)
    assert not run(material(row), ask(source=key, quote=explained))[0].candidate
    assert not run(material(row), plan, reading={'判定': '不明'})[0].candidate


@pytest.mark.parametrize('reason', [
    _DURING.replace('先輩に', '同僚に'),
    _DURING.replace('先輩に', ''),
    _DURING.replace('設営', '撤収'),
    _DURING.replace('引き受けた', '断った'),
    _DURING.replace('私が', '弟が'),
    _DURING.replace('頼まれたとき', '頼んだとき'),
    _DURING.replace('頼まれたとき', '頼まれそうなとき'),
    _DURING.replace('からです。', 'からだそうです。'),
    _DURING.replace('日程が合った', '時間がなかった'),
    _DURING.replace('時間もあった', '別の人が引き受けた'),
    _DURING + 'その後両方断った。',
    _DURING + '訂正、会場の準備のほうです。',

    '会場の設営を引き受けたのは、時間があったからです。',
    '後輩から頼まれた会場の設営を引き受けたのは、時間があったからです。',
    '同僚から頼まれた会場の設営を引き受けたのは、時間があったからです。',
    '先輩から頼まれた受付を引き受けたのは、時間があったからです。',
    '先輩から頼まれた会場の設営を引き受けたのは、時間があったからではない。',
    '先輩から頼まれた会場の設営を引き受けたのは、時間があったからだと聞いた。',
    '先輩から頼まれた会場の設営を引き受けたのは、同僚が断ったからです。',
    _TWO_REASONS.replace('先輩から頼まれた', ''),
    _TWO_REASONS.replace('先輩', '同僚'),
    _TWO_REASONS.replace('日程が合った', '時間がなかった'),
    _TWO_REASONS.replace('時間もあった', '同僚が断った'),
    _TWO_REASONS.replace('日程が合った', '先輩が断った'),
    _TWO_REASONS.replace('からです。', 'とは限らない。'),
    _TWO_REASONS.replace('からです。', 'ためだと父が言った。'),
    _TWO_REASONS + '訂正、どちらにもまだ返事をしていない。',
    _TWO_REASONS + '同僚に頼まれた会場の設営を断ったのは、先約があったためです。',
    _EXPLAINED + '訂正、返事はまだです。',
    _EXPLAINED + '同僚に頼まれた会場の設営を断ったのは、時間がなかったからです。',
])
def test_ambiguous_unrelated_or_retracted_sibling_never_opens_a_reply(reason):
    result, calls = run(material(source(_SAME_JOB, action=reason)), ask(quote=_TARGET))
    assert 'decision_candidate' not in calls[0][1] and result.candidate is None


@pytest.mark.parametrize('key', ['emlis_open_question', 'emlis_skipped_question'])
@pytest.mark.parametrize('lead', ['同僚から頼まれた会場の設営を', '同僚に頼まれた会場の設営を',
                                   '同僚に会場の設営を頼まれたとき、'])
def test_skipped_or_pending_question_uses_the_requester_not_the_particle(key, lead):
    old = lead + '断ったのはどうしてですか？'
    result, calls = run(material(source(_SAME_JOB, action=_EXPLAINED, **{key: old})), ask(quote=_TARGET))
    assert not result.candidate and 'decision_candidate' not in calls[0][1]
    another = old.replace('同僚', '先輩').replace('断った', '引き受けた')
    assert run(material(source(_SAME_JOB, action=_EXPLAINED, **{key: another})), ask(quote=_TARGET))[0].candidate


@pytest.mark.parametrize('target', ['地図の翻訳を断った理由', '地図の翻訳を引き受けた理由', '文書の翻訳を断った理由',
                                    '地図の翻訳は断った理由', '地図の翻訳は引き受けた理由', '文書の翻訳は断った理由'])
def test_only_a_verbatim_task_and_matching_reply_can_replace_the_generic_focus(target):
    text = material(source(_TRANSLATION, action='顧客から頼まれた文書の翻訳を引き受けたのは、日程が合ったし、時間もあったからです。'))
    plan = ask(quote='地図の翻訳は断った')
    same = target in ('地図の翻訳を断った理由', '地図の翻訳は断った理由')
    result, calls = run(text, {**plan, 'ask': target}, 'どういう理由からですか？')
    assert calls[0][1]['decision_candidate'] == plan
    assert calls[1][1]['quote'] == ('' if same else plan['quote'])
    if same:
        assert result.candidate.text == '先生から地図の翻訳を頼まれたとき、断ったのはなぜですか？'
        assert calls[-1][1]['citation'] == plan['quote']
        assert not run(text, {**plan, 'ask': target}, reading={'verdict': 'reject'})[0].candidate


@pytest.mark.parametrize('fenced', [0, 1, 2])
def test_two_field_request_still_rejects_non_json_at_each_step(fenced):
    original = material(source(_SAME_JOB, action=_EXPLAINED))
    prepared, sources = prepare_question_material(original, lane='records', theme=None)
    plan = ask(quote=_TARGET)
    steps = [plan, {'question': 'どういう理由からですか？'},
             {'verdict': 'accept', 'focus': 'REASON', 'condition': '', 'premise_supported': True,
              'new_information': True}]
    calls = []

    async def generate(system, payload):
        index = len(calls)
        calls.append((system, payload))
        output = json.dumps(steps[index], ensure_ascii=False)
        return f'```json\n{output}\n```' if index == fenced else output

    result = asyncio.run(generate_question(prepared, sources, material=original, generate=generate))
    assert result.candidate is None and result.rejection_stage == ('plan', 'writer', 'reader')[fenced]
    assert len(calls) == fenced + 1
    assert all('コードブロック' in system for system, _ in calls)
    if fenced >= 1:
        # The writer contributes just the reason clause. All original
        # evidence and the complete rendered question go to the reader.
        assert calls[1][1]['quote'] == '' and 'sources' not in calls[1][1]
    if fenced == 2:
        assert calls[2][1]['question'] == _QUESTION and calls[2][1]['material'] == prepared


@pytest.mark.parametrize('explained', [_EXPLAINED, _TWO_REASONS, _DURING])
def test_only_the_selected_answer_reaches_the_map_and_routes(choice_sql_source, sql_source, monkeypatch, explained):
    db = choice_sql_source
    sql_script(db, '20261121194000_deep_insight_question_by_id.sql')
    answer = '準備する時間がなかったからです。'
    theme = '自分の予定に無理がないかどうかです。'
    saved, call, answers = _save_deep_answers(
        db, monkeypatch, quote=_TARGET, record_text=_SAME_JOB, record_action=explained,
        record_target=_QUESTION, scene='favors', theme_body='引き受けるかどうか、何を一番重視して決めますか？',
        answers_by_lane=[('records', answer), ('theme', theme)])
    for tier in ('plus', 'premium'):
        _execute(db, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['report_id'] == saved['report_id'] and view['map_subscription_tier'] == tier
        past, general = view['meta']['overview']['primary_structures']
        assert past['scope'] == 'in_this_record' and general['scope'] == 'self_report'
        assert '同僚から頼まれた会場の設営を断りました。' in past['description']
        assert '準備する時間がなかった' in past['description'] and '先輩' not in past['description']
        assert '自分の予定に無理がないかどうか' in general['description']
        assert all(item['description'] in view['content_text'] for item in (past, general))
        edge, = view['meta']['edges']
        assert edge['explanation'] == past['description']
        raw = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=edge['from_ref'])
        item, = maps._project_evidence(OWNER, raw)
        assert answers[item['id']] == (_QUESTION, answer)
        assert item['deep_insight'] == dict(question_text=_QUESTION, answer_text=answer)

    sql_script(db, '20261201051517_analysis_if_history_offsets.sql')
    monkeypatch.setattr(store, '_rpc', sql_source[1])
    monkeypatch.setattr(service, 'observed_mode', lambda: 'development')
    selected = edge['to_ref']
    limit = '会場で作業できるのは一時間まで。'

    async def proposals(prepared):
        data = json.loads(prepared.messages()[1]['content'])
        assert data['reflection_answers'] == [dict(anchors=[selected], text=answer)]
        assert theme not in prepared.messages_json and explained not in prepared.messages_json
        assert '日程が合った' not in prepared.messages_json
        proposal = packet(prepared)
        for row, (title, step, unknown) in zip(proposal['scenarios'], (
            ('内容を相談する自分', '一時間以内でどこを担当できるか同僚と相談します。', '担当できる内容'),
            ('先に予定を伝える自分', '一時間だけ会場に行けると同僚に伝えます。', '同僚の予定'),
            ('別の方法を探す自分', '自宅でもできる準備があるか同僚に聞きます。', '自宅で準備できること'),
        ), strict=True):
            row.update(label=title, frictions=[], unmodelled_factors=[unknown])
            row['nodes'][1]['text'] = step
            row['nodes'][2]['text'] = unknown + 'は分かりません。'
        return response(prepared, proposal)

    body = dict(request_body(dict(projection=saved['meta']), count=3), branch_point_id=selected,
                branch_intent_text='同僚に会場の設営を頼まれたら、無理のない範囲で手伝いたい。',
                constraint_texts=[limit], constraints_confirmed=True)
    created = asyncio.run(service.create_scenario_set(OWNER, body, model_source=proposals))
    assert created['status'] == 'GENERATED'
    scenarios = created['projection']['scenarios']
    assert len(scenarios) == 3
    for card in scenarios:
        assert card['required_conditions'] == card['edges'][0]['visible_condition_labels'] == [limit]
        assert card['nodes'][1]['origin'] == 'SIMULATED_EXTENSION'
    choice = asyncio.run(service.save_intent(OWNER, dict(source_scenario_set_ref=created['scenario_set_ref'],
        selected_scenario_ref=scenarios[1]['scenario_ref'], user_note='次に頼まれたら考えます。',
        idempotency_key='reply-second-person')))
    restored = asyncio.run(service.get_artifact(OWNER, 'saved_intent', choice['id']))
    assert restored['projection'] == choice['projection']
    assert '実行した記録ではありません' in restored['content_text']


@pytest.mark.parametrize('field', ['thought', 'action', 'missing'])
def test_a_correction_after_the_excerpt_cannot_be_ignored(field):
    # A long record can be excerpted at the last complete sentence, or
    # the field can be left out if no boundary fits in the model input.
    end = 'あ' * 540 + '。訂正、同僚への返事はまだです。'
    text = _SAME_JOB + end if field == 'thought' else _SAME_JOB
    reason = {'thought': _EXPLAINED, 'action': _EXPLAINED + end, 'missing': end}[field]
    row = source(text, action=reason)
    result, calls = run(material(row), ask(quote=_TARGET))
    assert 'decision_candidate' not in calls[0][1] and result.candidate is None
