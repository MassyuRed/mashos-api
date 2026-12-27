"""Keep a particular invitation, an estimate and an imagined outing separate."""
import asyncio

import analysis_cumulative_service as maps
import pytest
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_if_explicit_limits import evaluate
from test_analysis_if_routes import OWNER, EngineStatus, _everyday_options, if_route, response, source
from test_analysis_merge_scoped_commitments import choice_sql_source as choice_sql_source
from test_deep_insight_answer_history import _execute
from test_deep_insight_question_generation import ask, material, run, select_theme_angle, theme_run
from test_deep_insight_question_generation import source as record_source
from test_deep_insight_reply_changes import _save_deep_answers, sql_script

_RECORD = '友達から食事に誘われた。会費と終了時刻を確認してから断った。'
_ASK = '友達から食事に誘われ、会費と終了時刻を確認したあと、断ったのはなぜですか？'
_THEME = '人間関係'
_LEAD = '友達から食事に誘われたとき、'
_BODY = 'どのくらいの時間なら、無理なく一緒に過ごせそうですか？'
_OLD = '食事に行くなら、どれくらいの時間を無理なく一緒に過ごせそうですか？'
_HOURS = '1時間半なら一緒に過ごせそうです。'
_WISH = '友達から食事に誘われた。自分の予定も大切にしながら、友達と過ごしたい。'
_LIMIT = '一緒に過ごせるのは2時間まで。'


@pytest.mark.parametrize('reply, shown', [
    ('断った', '断った'), ('行くと返事をしました', '行くと返事をした'),
    ('参加しないと伝えた', '参加しないと伝えた'), ('参加することにした', '参加することにした'),
])
@pytest.mark.parametrize('join', ['た。', 'て、'])
def test_invitation_question_asks_about_the_reply_without_presuming_attendance(reply, shown, join):
    text = _RECORD.replace('断った', reply).replace('た。会費', join + '会費')
    result, calls = run(material(record_source(text)), ask(quote=reply), 'そうした理由は何ですか？')
    question = result.candidate
    assert question.text == _ASK.replace('断った', shown)
    assert calls[0][1]['reply_pair']['誘った人'] == '友達'
    start, end = question.receipt['start'], question.receipt['end']
    quote = text[start:end]
    assert quote == calls[-1][1]['citation'] == text.removesuffix('。').split('。')[-1]
    assert short._decision(text, question.text, start, end) == ('友達', '食事', shown)
    assert not short._decision(text, question.text.replace('友達', '先輩'), start, end)
    assert not short._decision(text, question.text, start + 1, end)
    skipped = material(record_source(text, emlis_skipped_question=question.text))
    assert not run(skipped, ask(quote=reply))[0].candidate


@pytest.mark.parametrize('suffix', [
    '母が断った', '断ったわけではない', '断ったと聞いた', '断った。訂正。まだ迷っている',
    '予定が入っていたので断った', '断ろうと思った', '別の誘いを断った',
])
def test_no_verified_invitation_from_a_fragment(suffix):
    text = _RECORD.replace('断った', suffix)
    result, calls = run(material(record_source(text)), ask(quote='断った'), 'そうした理由は何ですか？')
    assert 'reply_pair' not in calls[0][1]
    assert not result.candidate or result.candidate.text != _ASK


def test_an_invitation_decision_and_a_theme_limit_can_use_different_amounts_of_context():
    text = '先輩から飲み会に誘われた。開始時間と会費を確認してから参加することにした。'
    result, _ = run(material(record_source(text)), ask(quote=text[:-1]), 'そうした理由は何ですか？')
    assert result.candidate.text == '先輩から飲み会に誘われ、開始時間と会費を確認したあと、参加することにしたのはなぜですか？'
    issued, _ = theme_run(_THEME, _OLD, choose_theme=select_theme_angle('invitation', 'boundary'))
    assert issued.candidate.text == _LEAD + _BODY
    for prompt in (_LEAD + _OLD, issued.candidate.text):
        for answer, value in [
            (_HOURS, '1時間半'), ('２時間くらいなら無理なく参加できます。', '２時間くらい'),
            ('90分なら一緒にいられます。', '90分'),
            ('長くても90分。訂正、「長くても90分」ではなく「長くても60分」です。', '長くても60分'),
            ('120分だったら平気です。', '120分'), ('2時間なら一緒に過ごせる。', '2時間'),
            (_HOURS + '訂正、「1時間半」ではなく「1時間まで」です。', '1時間まで'),
        ]:
            assert short._theme(_THEME, prompt, answer)[2] == value
        for answer in ('2時間過ごしました。', '友人は2時間なら参加できます。', '2時間なら参加できません。',
                       '25時間なら参加できます。', '3〜2時間なら過ごせそうです。', '2時間なら行けるかもしれません。'):
            assert not short._theme(_THEME, prompt, answer)


@pytest.mark.parametrize('decision, reason', [
    ('断った', '会費が予算を超えていた'), ('断った', '翌朝が早かった'),
    ('断った', '帰りの電車に間に合いそうになかった'), ('参加することにした', '久しぶりに会いたかった'),
    ('行くと返事した', '会費が予算内だった'),
])
def test_invitation_reasons_are_not_inferred_from_the_items_checked(decision, reason):
    text = _RECORD.replace('断った', decision)
    question = _ASK.replace('断った', decision)
    answer = reason + 'からです。'
    start, end = text.index('会費'), len(text) - 1
    material = dict(
        records=[dict(record=1), dict(record=2, decision_source=dict(field=1, start=start, end=end),
                                      deep_insight_question=question)],
        fields=[dict(record=1, field=1, source_role='ORIGINAL_INPUT', text=text),
                dict(record=2, field=2, source_role='USER_DEEP_INSIGHT_ANSWER', text=answer)])
    proof = {1: [('RECORDED', text)], 2: [('PERSON_WISH' if 'たかった' in answer else 'RECORDED', answer)]}
    axis, = short.structures(material, proof, set())
    assert axis['visible']['description'].endswith(answer)
    assert '参加しました' not in axis['visible']['description']
    assert ('判断' in axis['connection'][1]) == ('ことにした' in decision)
    assert not list(short.structures(material, {**proof, 1: [('RECORDED', text[:start])]}, set()))
    assert not short._record_reasons(question, '友達は' + answer)
    assert not short._record_reasons(question, '会費と終了時刻を確認しただけです。')


def test_reader_must_independently_approve_the_actual_reply():
    for verdict, reason in [('回答済み', ''), ('出題', '確認したから')]:
        result, _ = run(material(record_source(_RECORD)), ask(quote='断った'), 'そうした理由は何ですか？',
                        reading={'本人の判断': _RECORD.split('。')[1], '動機': reason, '判定': verdict})
        assert not result.candidate and result.rejection_stage == 'reader'


def test_a_previous_decision_prompt_does_not_transfer_a_reason_for_checking_the_cost():
    quote = _RECORD.split('。')[1]
    start, end = _RECORD.index(quote), len(_RECORD) - 1
    lead = f'「{quote}」と書いていましたが、'
    issued = lead + 'そのとき、何が決め手になりましたか？'
    assert short._decision(_RECORD, issued, start, end) == ('友達', '食事', '断った')
    assert not short._decision(_RECORD, lead + '会費を確かめたのはなぜですか？', start, end)
    rows = material(record_source(_RECORD, emlis_skipped_question=issued))
    assert not run(rows, ask(quote='断った'))[0].candidate


@pytest.mark.parametrize("record, prompt, reason, time, description, value", [
    (_RECORD, _ASK, "先約があったからです。", _HOURS,
     "会費と終了時刻を確認したあと、食事の誘いを断りました。先約があったからです。", "1時間半"),
    ("友達から映画に誘われた。上映時間を調べてから断った。", "友達から映画に誘われ、上映時間を調べたあと、断ったのはなぜですか？",
     "終電に間に合わないと思ったからです。", "長くても90分くらいです。",
     "上映時間を調べたあと、映画の誘いを断りました。終電に間に合わないと思ったからです。", "長くても90分くらい"),
])
def test_invitation_reply_and_personal_estimate_have_separate_map_evidence(
        choice_sql_source, monkeypatch, record, prompt, reason, time, description, value):
    sql_script(choice_sql_source, '20261121194000_deep_insight_question_by_id.sql')
    saved, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote='断った', record_text=record, record_target=prompt,
        theme_name=_THEME, scene='invitation', theme_angle='boundary', theme_body=_OLD,
        answers_by_lane=[('records', reason), ('theme', time)])
    for tier in ('plus', 'premium'):
        _execute(choice_sql_source, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['report_id'] == saved['report_id'] and view['map_subscription_tier'] == tier
        past, estimate = view['meta']['overview']['primary_structures']
        assert past['scope'] == 'in_this_record'
        assert past['description'] == description
        assert estimate['scope'] == 'self_report'
        assert estimate['description'] == f'友達と食事に行くなら、無理なく一緒に過ごせそうなのは「{value}」です。'
        assert all(axis['description'] in view['content_text'] for axis in (past, estimate))
        nodes = {node['node_ref']: node for node in view['meta']['nodes']}
        edge, = view['meta']['edges']
        assert nodes[edge['to_ref']]['explanation'] == record
        ref, = estimate['node_refs']
        assert nodes[ref]['title'] + 'です。' == estimate['description']
        for node, expected in ((edge['from_ref'], prompt), (ref, _LEAD + _BODY)):
            raw = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=node)
            item, = maps._project_evidence(OWNER, raw)
            question, answer = answers[item['id']]
            assert question == expected and item['deep_insight'] == dict(question_text=question, answer_text=answer)
            assert nodes[node]['explanation'] == answer


@pytest.mark.parametrize('limit, action', [
    (_LIMIT, '友達と3時間一緒に過ごします。'), (_LIMIT, '２時間半だけ参加します。'),
    (_LIMIT, '１５０分、友達と食事をします。'), (_LIMIT, '3時間の食事会に参加します。'),
    (_LIMIT, '1時間半食事をします。その後、さらに1時間お茶をします。'),
    (_LIMIT, '3時間くらいなら一緒に過ごせると伝えます。'), (_LIMIT, '3時間のコースを予約します。'),
    (_LIMIT, '20:00 からスタートし、22:00 に必ず解散します。'), (_LIMIT, '22時をゴールとして提案します。'),
    (_LIMIT, '自分の予定表を確認し、2 つの時間を確保してから誘いを承諾します。'),
    ('参加時間は２時間以内です。', '三時間参加します。'),
    ('会える時間は3時間まで。訂正、2時間まで。', '3時間だけ会います。'),
])
def test_an_outing_limit_is_a_duration_not_an_end_time_or_a_number_of_slots(limit, action):
    result = evaluate(_WISH, limit, action)
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
    assert '2時間以内' in result.clarification_request['prompt_private']


@pytest.mark.parametrize('limit, action', [
    (_LIMIT, '友達は3時間参加します。'), (_LIMIT, '2時間だけ一緒に過ごします。'),
    (_LIMIT, '3時間の会議の後に、1時間だけ会います。'), (_LIMIT, '3時間の食事会に1時間だけ参加します。'),
    (_LIMIT, '3時間は参加できないと伝えます。'), (_LIMIT, '3時間の食事会は断ります。'),
    (_LIMIT, '家で一人で3時間過ごします。'), (_LIMIT, '長くても2時間なら一緒に過ごせると伝えます。'),
    (_LIMIT + '訂正、3時間まで。', '3時間参加します。'), ('友人が会えるのは2時間まで。', '3時間参加します。'),
])
def test_other_peoples_plans_and_declined_options_are_not_personal_promises(limit, action):
    assert evaluate(_WISH, limit, action).status is EngineStatus.GENERATED


def _meal_options():
    return _everyday_options(_WISH, _LIMIT, (
        ('帰る時間を先に伝える自分', '自分の予定を見て、いつまでなら一緒にいられるかを伝えます。', 'その日に空いている時間がある'),
        ('会う場所を相談する自分', '移動に時間を取られずに済む場所を友達と相談します。', '二人とも行きやすい場所がある'),
        ('会い方を変える自分', '食事の時間が取れなければ、短い時間でもお茶ができないか聞きます。', '短い時間でも都合が合う'),
    ))


def test_outing_text_graph_and_saved_choice_share_the_duration():
    prepared, packet = _meal_options()
    assert '長さの上限' in prepared.messages()[0]['content']
    outcome = if_route.admit_if_model_response(prepared, response(prepared, packet))
    assert outcome.status is EngineStatus.GENERATED
    stored = outcome.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    assert _LIMIT in stored['content_text']
    rows = stored['safe_projection']['scenarios']
    assert len(rows) == 3
    for row in rows:
        assert row['required_conditions'] == row['edges'][0]['visible_condition_labels'] == [_LIMIT]
        assert row['nodes'][1]['visible_label'] in stored['content_text']
    ref = rows[2]['scenario_ref']
    chosen = if_route.save_route_intent(
        outcome.artifact, authenticated_owner_scope=OWNER, selected_scenario_ref=ref,
        selection_source=source('selected', ref), saved_at='2026-12-27T08:00:00+00:00').to_storage()
    assert if_route.from_storage(chosen, authenticated_owner_scope=OWNER).to_storage() == chosen


@pytest.mark.parametrize('field', ['label', 'unknown', 'frictions', 'unmodelled_factors'])
def test_unstated_clock_time_cannot_leak_into_outing_details(field):
    prepared, packet = _meal_options()
    row = packet['scenarios'][0]
    if field == 'label':
        row[field] = '22時に帰る自分'
    elif field == 'unknown':
        row['nodes'][2]['text'] = '２２：００までに解散できるかは分かりません。'
    else:
        row[field] = ['22:00に帰るための準備']
    outcome = if_route.admit_if_model_response(prepared, response(prepared, packet))
    assert outcome.status is EngineStatus.QUESTION_PENDING and outcome.artifact is None


def test_each_way_of_meeting_keeps_the_one_limit_on_its_own_choice():
    prepared, packet = _meal_options()
    perspectives = [
        ('予定を確認して、一緒に過ごせる時間の長さを先に伝えます。誰かと約束するときは、自分の予定も大切にして、先に都合を伝えます。',
         '自分の予定を確認する作業','予定の合間に取れる時間'),
        ('移動に時間を取られないよう、会いやすい場所を相談します。会う場所を決めるときには、どちらか一人に移動の負担が偏らないようにします。',
         '会える場所を相談する作業','二人が行きやすい場所の有無'),
        ('食事の代わりに少しお茶をしないかと提案します。ゆっくり過ごせないときも、短い時間で会える方法を探します。',
         'お茶を提案する作業','短い時間でも予定が合うか'),
    ]
    for row, (step, friction, uncertainty) in zip(packet['scenarios'], perspectives, strict=True):
        row['nodes'][1]['text'] = step
        row['nodes'][2]['text'] = uncertainty + 'は分かりません。'
        row['unmodelled_factors'] = [uncertainty]
        row['frictions'] = [friction]
        for edge in row['edges']:
            edge['condition_refs'] = []
    result = if_route.admit_if_model_response(prepared, response(prepared, packet))
    assert result.status is EngineStatus.GENERATED
    saved = result.artifact.to_storage()
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    text = saved['content_text']
    assert '作業\n' not in text and text.count('まだ分かりません。') == 3
    for scenario in saved['safe_projection']['scenarios']:
        assert [e['visible_condition_labels'] for e in scenario['edges']] == [[_LIMIT], []]
        assert scenario['nodes'][1]['visible_label'] in text
        assert text.count(scenario['nodes'][2]['visible_label']) == 1


@pytest.mark.parametrize("limit", ["一緒に過ごせるのは90分まで。", "一緒に過ごせるのは長くても90分です。",
                                    "会える時間は最大で１時間半です。", "参加時間は2時間まで。訂正、90分まで。",
                                    "会えるのは2時間まで。訂正、長くても90分です。", "会えるのは2時間まで。訂正、90分が限度です。"])
def test_only_shared_movie_time_counts_against_the_personal_limit(limit):
    wish = _WISH.replace('食事', '映画')
    for option in ("友達と2時間の映画を観ることにします。", "友達と2時間の映画を見ると伝えます。",
                   "友達と2時間の映画を観ます。", "2時間の映画を見に行きます。", "90分の映画を観ます。その後さらに1時間お茶をします。"):
        result = evaluate(wish, limit, option)
        assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
    for option in ("友達と90分の映画を観ます。", "友達は2時間の映画を観ます。", "2時間の映画は断ります。", "一人でゆっくり2時間の映画を観ます。"):
        assert evaluate(wish, limit, option).status is EngineStatus.GENERATED
