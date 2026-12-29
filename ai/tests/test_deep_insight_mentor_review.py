"""A decision to review a draft, a limit on future help and three ways of mentoring."""
import asyncio
from itertools import product

import analysis_cumulative_service as maps
import pytest
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_if_multiple_limits import options, scenario
from test_analysis_if_routes import OWNER, EngineStatus, if_route, response, source
from test_analysis_merge_scoped_commitments import (
    choice_sql_source as choice_sql_source,  # noqa: PLC0414
)
from test_deep_insight_question_generation import (
    ask,
    material,
    run,
    select_theme_angle,
    theme_run,
)
from test_deep_insight_question_generation import source as record_source
from test_deep_insight_reply_changes import _save_deep_answers, sql_script

_THEME = '仕事・学び'
_LEAD = '後輩から作業を手伝ってほしいと言われたとき、'
_DRAFT = '自分が引き受ける範囲としてどこまで無理なく手伝えそうですか？'
_QUESTION = _LEAD + 'どこまでなら無理なく手伝えそうですか？'
_CHECK = '提出期限とページ数を確認してから引き受けた'
_RECORD = '私は後輩から発表資料の確認を頼まれた。' + _CHECK + '。'
_ASK = '後輩から発表資料の確認を頼まれ、提出期限とページ数を確認したあと、引き受ける決め手になったのは何でしたか？'
_SCOPE = '発表資料の確認だけなら手伝えそうです。'


@pytest.mark.parametrize('checked', ['提出期限とページ数', '締め切りと資料の枚数', '提出日と原稿の分量'])
def test_name_the_decision_even_if_the_model_quotes_the_check(checked):
    record = _RECORD.replace('提出期限とページ数', checked)
    result, _ = run(material(record_source(record)), ask(quote=checked+'を確認してから'), 'そうした理由は何ですか？')
    assert result.candidate and result.candidate.text == _ASK.replace('提出期限とページ数', checked)


@pytest.mark.parametrize('answer, expected', [
    ('長くても30分なら手伝えそうです。', '長くても30分'),
    ('最大で三十分なら無理なく手伝えます。', '最大で三十分'),
    ('30分くらいなら時間が取れます。', '30分くらい'),
    ('原稿の誤字を確認するところまでなら手伝えます。', '原稿の誤字を確認するところまで'),
    ('長くても30分。訂正、「長くても30分」ではなく「長くても15分」です。', '長くても15分'),
    ('後輩なら30分だけ手伝えそうです。', None), ('長くても30分しか手伝えませんでした。', None),
    ('長くても1時間90分なら手伝えます。', None), ('最大で25時間なら手伝えます。', None),
    ('原稿の確認だけなら時間が取れます。', None), ('30分なら時間が取れた。', None),
    ('会議資料の確認だけなら手伝えそうです。', '会議資料の確認だけ'),
    ('研修資料の校正までなら対応できます。', '研修資料の校正まで'),
    ('30分までなら手伝えそうです。', '30分まで'),
    ('1時間60分なら手伝えそうです。', None), ('30〜15分なら手伝えそうです。', None),
    ('後輩は30分までなら手伝えそうです。', None), ('30分までなら手伝えません。', None),
    (_SCOPE, '発表資料の確認だけ'), ('原稿の校正までなら手伝えます。', '原稿の校正まで'),
    ('資料の作成だけ。訂正、「資料の作成だけ」ではなく「資料の確認だけ」です。', '資料の確認だけ'),
    ('後輩は資料の作成までなら手伝えます。', None), ('発表資料の確認だけなら手伝えません。', None),
    ('発表資料の確認だけ手伝いました。', None), ('資料を作る予定です。', None),
])
def test_does_not_detach_an_offer_from_the_question(answer, expected):
    for body in (_DRAFT, '引き受けるとしたら、どこまでにしますか？','自分が引き受ける範囲はどこまでにしますか？',
                 '引き受けるとしたら、どこまで無理なく手伝えそうですか？'):
        result, _ = theme_run(_THEME, body, choose_theme=select_theme_angle('mentor', 'boundary'))
        assert result.candidate.text == _QUESTION
        for question in (_LEAD+body, _QUESTION):
            value = short._theme(_THEME, question, answer)
            assert (value[2] if value else None) == expected


@pytest.mark.parametrize('doc,scope', [('発表資料', _SCOPE), ('研修資料', '研修資料の確認だけなら手伝えそうです。'),
                                      ('会議資料', '30分までなら手伝えそうです。')])
def test_both_answers_reopen_with_their_own_evidence(choice_sql_source, monkeypatch, doc, scope):
    record, check, question = _RECORD, _CHECK, _ASK
    if doc != '発表資料':
        check = _CHECK.replace('ページ数', doc + 'の枚数')
        record = _RECORD.replace('発表資料', doc).replace(_CHECK, check)
        previous = _ASK.replace('発表資料', doc).replace('ページ数を確認し', '枚数を確かめ')
        question = f'後輩から{doc}の確認を頼まれ、提出期限と枚数を確かめたあと、引き受けたのはなぜですか？'
        result, _ = run(material(record_source(record)), ask(quote=check), 'そうした理由は何ですか？')
        assert result.candidate and result.candidate.text == question
        receipt = result.candidate.receipt
        assert short._decision(record, previous, receipt['start'], receipt['end']) == ('後輩', doc + 'の確認', '引き受けた')
    sql_script(choice_sql_source, '20261121194000_deep_insight_question_by_id.sql')
    saved, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=check, record_text=record, record_target=question,
        theme_name=_THEME, scene='mentor', theme_angle='boundary', theme_body=_DRAFT,
        answers_by_lane=[('records', '予定が空いていたからです。'), ('theme', scope)])
    current = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
    assert current['report_id'] == saved['report_id']
    reason, wish = current['meta']['overview']['primary_structures']
    assert doc + 'の確認を引き受けました' in reason['description'] and ('提出期限とページ数' if doc == '発表資料' else '提出期限と枚数を確かめた') in reason['description']
    assert '予定が空いていたこと' in reason['description']
    assert wish['scope'] == 'self_report' and scope.split('なら')[0] in wish['description']
    assert '引き受けました' not in wish['description']
    edge, = current['meta']['edges']
    for ref, expected in [(edge['from_ref'], question), (wish['node_refs'][0], _QUESTION)]:
        raw = call('analysis_cumulative_evidence', p_id=current['report_id'], p_node=ref)
        item, = maps._project_evidence(OWNER, raw)
        q, a = answers[item['id']]
        assert q == expected and item['deep_insight'] == {'question_text': q, 'answer_text': a}



@pytest.mark.parametrize('check,reply,reason', [
    ('必要な時間を聞いてから', '引き受けた', '15分なら時間が取れた'),
    ('どれくらいかかるかを確かめてから、', '引き受けた', '30分で終わりそうだった'),
    ('作業時間を聞いたあと、', '断った', '午前中は時間が取れなかった'),
])
def test_duration_check_is_not_the_decision(choice_sql_source, monkeypatch, check, reply, reason):
    record = '後輩から発表資料の確認を頼まれた。' + check + reply + '。'
    completed = check.rstrip('、').removesuffix('あと').replace('てから', 'た')
    question = f'後輩から発表資料の確認を頼まれ、{completed}あと、{reply}のはなぜですか？'
    sql_script(choice_sql_source, '20261121194000_deep_insight_question_by_id.sql')
    answer = '長くても30分なら手伝えそうです。'
    saved, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=check, record_text=record, record_target=question,
        theme_name=_THEME, scene='mentor', theme_angle='boundary', theme_body=_DRAFT,
        answers_by_lane=[('records', reason + 'からです。'), ('theme', answer)])
    shown = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
    assert shown['report_id'] == saved['report_id']
    past, possible = shown['meta']['overview']['primary_structures']
    polite = '引き受けました' if reply == '引き受けた' else '断りました'
    assert past['description'] == f'{completed}あと、発表資料の確認を{polite}。{reason}からです。'
    assert past['scope'] == 'in_this_record'
    assert possible['scope'] == 'self_report'
    assert possible['description'] == '無理なく手伝えそうなのは「長くても30分」です。'
    edge, = shown['meta']['edges']
    for ref, expected in [(edge['from_ref'], question), (possible['node_refs'][0], _QUESTION)]:
        raw = call('analysis_cumulative_evidence', p_id=shown['report_id'], p_node=ref)
        item, = maps._project_evidence(OWNER, raw)
        q, a = answers[item['id']]
        assert q == expected and item['deep_insight'] == {'question_text': q, 'answer_text': a}


@pytest.mark.parametrize('prefix', ['後輩から', '私は後輩から'])
@pytest.mark.parametrize('join', ['頼まれた。', '頼まれて、'])
def test_only_a_complete_elapsed_time_check_can_recover_the_reply(prefix, join):
    check = '何分かかるか聞いてから'
    record = prefix + '発表資料の確認を' + join + check + '、引き受けた。'
    result, calls = run(material(record_source(record)), ask(quote=check), 'そうした理由は何ですか？')
    question = '後輩から発表資料の確認を頼まれ、何分かかるか聞いたあと、引き受けたのはなぜですか？'
    assert result.candidate and result.candidate.text == question
    start, end = (result.candidate.receipt[k] for k in ('start', 'end'))
    assert calls[-1][1]['citation'] == record[start:end] == record.rstrip('。').split('。')[-1]
    assert short._decision(record, question, start, end) == ('後輩', '発表資料の確認', '引き受けた')
    for replacement in ('弟が引き受けた', '引き受けたわけではない', '引き受ける予定だ', '引き受けたと聞いた',
                        '15分で終わりそうだったから引き受けた'):
        altered = record.replace('引き受けた', replacement)
        assert not short._decision(altered, question, start, end)
        assert not run(material(record_source(altered)), ask(quote=check), 'そうした理由は何ですか？')[0].candidate


@pytest.mark.parametrize('task', ['資料の確認', '引っ越しの手伝い', '受付', '読書会の司会'])
def test_time_check_preserves_the_actual_person_and_task(task):
    checks = ('必要な時間を聞いてから', '所要時間を聞いたあと', '何分かかるかを確認してから', 'どのくらいかかるか尋ねてから')
    for who, check, verb, join in product(
            ('同僚', '後輩', '友人', '母'), checks, ('引き受けた', '断った'), ('頼まれた。', '頼まれて、')):
        text = f'{who}から{task}を{join}{check}、{verb}。'
        result, _ = run(material(record_source(text)), ask(quote=check), 'そうした理由は何ですか？')
        assert result.candidate, text
        q = result.candidate.text
        start, end = (result.candidate.receipt[k] for k in ('start', 'end'))
        assert q.startswith(f'{who}から{task}を頼まれ、') and q.endswith(f'あと、{verb}のはなぜですか？')
        assert short._decision(text, q, start, end) == (who, task, verb)


def test_household_help_remains_distinct_from_a_work_question(choice_sql_source, monkeypatch):
    sql_script(choice_sql_source, '20261121194000_deep_insight_question_by_id.sql')
    saved, _, _ = _save_deep_answers(
        choice_sql_source, monkeypatch, quote='必要な時間を聞いてから',
        record_text='友人から引っ越しの手伝いを頼まれた。必要な時間を聞いてから、断った。',
        record_target='友人から引っ越しの手伝いを頼まれ、必要な時間を聞いたあと、断ったのはなぜですか？',
        theme_name=_THEME, scene='mentor', theme_angle='boundary', theme_body=_DRAFT,
        answers_by_lane=[('records', '午前中は時間が取れなかったからです。'), ('theme', '30分くらいなら時間が取れます。')])
    shown = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
    assert shown['report_id'] == saved['report_id']
    past, possible = shown['meta']['overview']['primary_structures']
    assert past['title'] == '友人から頼まれた引っ越しの手伝い'
    assert past['description'] == '必要な時間を聞いたあと、引っ越しの手伝いを断りました。午前中は時間が取れなかったからです。'
    assert possible['title'] == '後輩から手伝いを頼まれたとき'
    assert possible['description'] == '無理なく手伝えそうなのは「30分くらい」です。'


@pytest.mark.parametrize('answer', [
    '後輩は15分なら時間が取れたからです。', '15分で終わったと聞いたからです。',
    '15分なら時間が取れたからです。訂正、まだわからないです。', '15分くらいなら時間が取れそうです。',
    '1時間60分なら時間が取れたからです。',
])
def test_estimate_must_be_an_explanation_for_the_recorded_reply(answer):
    assert not short._record_reasons(_ASK, answer)
    assert not short._record_reasons(_QUESTION, '15分なら時間が取れたからです。')


_WISH = '後輩から発表資料の確認を頼まれた。自分の予定も大切にしながら、先輩としてどう返事をするか考えたい。'
_LIMITS = ('手伝えるのは30分まで。','資料の作成は引き受けない。')


@pytest.mark.parametrize('conflict', [None, '60分だけ資料を確認します。', '資料を一時間確認します。',
    '私が資料の作成を引き受けます。', '後輩の代わりに資料を作成します。', '資料を代わりに作ります。',
    '20分資料を読み、さらに15分確認します。', '４５分以内で確認します。','資料を作って渡します。','資料を作成して渡します。',
    '最初の20分で資料を確認します。その後さらに20分で一緒に見直します。'])
def test_distinct_ways_to_help_do_not_turn_review_into_writing(conflict):
    prepared = if_route.prepare_if_model_request(scenario(_WISH,_LIMITS))
    assert '後輩自身が考える余地' in prepared.messages()[0]['content']
    steps = (
        ('自分の時間を守る自分','自分の予定を調べて、30分以内で資料を確認できる時間を後輩に伝えます。次も先に自分の予定を確かめます。',''),
        ('後輩と一緒に考える自分','後輩が気になる箇所を聞き、30分以内で一緒にその部分を確認します。次も後輩が考えたことを先に聞きます。',''),
        ('相談の仕方を変える自分','資料のうち確認したい箇所を先に共有してほしいと後輩に伝えます。次も確認の時間を30分以内に収めるために、相談の前に要点を聞きます。',''),
    )
    if conflict:
        steps = ((steps[0][0], conflict + '次も先に自分の予定を確かめます。', ''), *steps[1:])
    data = options(prepared,steps)
    out = if_route.admit_if_model_response(prepared, response(prepared,data))
    if conflict:
        assert out.status is EngineStatus.QUESTION_PENDING and not out.artifact
        return
    assert out.status is EngineStatus.GENERATED, out.reason_codes
    saved = out.artifact.to_storage()
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    for row in saved['safe_projection']['scenarios']:
        assert row['nodes'][-2]['visible_label'] in saved['content_text']
        assert row['edges'][0]['visible_condition_labels'] == list(_LIMITS)
    ref = row['scenario_ref']
    choice = if_route.save_route_intent(out.artifact,authenticated_owner_scope=OWNER,
        selected_scenario_ref=ref,selection_source=source('selected',ref),
        saved_at='2026-12-26T11:09:00+00:00').to_storage()
    assert if_route.from_storage(choice,authenticated_owner_scope=OWNER).to_storage() == choice


@pytest.mark.parametrize('wish,limits', [
    (_WISH.replace('後輩','先輩'),_LIMITS), (_WISH.replace('確認','作成'),_LIMITS),
    (_WISH,(_LIMITS[0], '資料の作成も引き受ける。')),(_WISH,(_LIMITS[0],)),
])
def test_another_person_or_scope_does_not_choose_a_mentoring_prompt(wish,limits):
    prepared = if_route.prepare_if_model_request(scenario(wish,limits))
    assert '後輩自身が考える余地' not in prepared.messages()[0]['content']



def test_a_quoted_lead_in_still_requires_a_unique_completed_reply():
    quote = '提出期限とページ数を確認してから'
    for sentence in ('後輩が引き受けた', '引き受けるつもりだ', '断ったわけではない', '引き受けたと聞いた'):
        record = _RECORD.replace('引き受けた', sentence)
        result, _ = run(material(record_source(record)), ask(quote=quote), 'そうした理由は何ですか？')
        assert not result.candidate or result.candidate.text != _ASK
    result, calls = run(material(record_source(_RECORD)), ask(quote=quote), 'そうした理由は何ですか？')
    start, end = (result.candidate.receipt[k] for k in ('start', 'end'))
    assert _RECORD[start:end] == calls[-1][1]['citation'] == _CHECK


@pytest.mark.parametrize('minutes,condition', [
    ('15', '手伝えるのは15分まで。'), ('25', '手伝えるのは25分まで。'), ('30', '手伝えるのは30分まで。'),
    ('30', '手伝えるのは長くても30分です。'), ('30', '長くても30分なら手伝えそうです。'),
    ('25', '手伝えるのは一時間まで。訂正、最大で二十五分です。'),
])
def test_three_choices_explore_time_guidance_and_preparation(minutes, condition):
    limits = (condition, _LIMITS[1])
    prepared = if_route.prepare_if_model_request(scenario(_WISH,limits))
    steps = (
        ('空き時間を伝える自分','自分の空き時間を後輩に伝えます。その範囲内で確認の時間を合わせます。','空き時間'),
        ('気になる点を聞く自分','後輩が気にしている箇所を聞き、そこだけ一緒に確かめます。作成の負担はかけません。','どんな手助け'),
        ('段取りを提案する自分','相談したい箇所を事前に共有してもらうよう提案し、効率的に確認を進めます。全体的な作成は行いません。','続けたいこと'),
    )
    if minutes == '25':
        steps = (steps[0],
            (steps[1][0], '後輩が気にしている箇所を聞き、そこだけ一緒に確かめます。25分以内の範囲で進めます。', steps[1][2]),
            (steps[2][0], '相談したい箇所を事前に共有してもらうよう提案します。その上で25分以内の確認を約束します。', steps[2][2]))
    out = if_route.admit_if_model_response(prepared, response(prepared,options(prepared, steps)))
    assert out.status is EngineStatus.GENERATED, out.reason_codes
    saved = out.artifact.to_storage()
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    for row, step in zip(saved['safe_projection']['scenarios'],steps,strict=True):
        action = row['nodes'][-2]['visible_label']
        assert row['edges'][0]['visible_condition_labels'] == list(limits)
        assert action in saved['content_text'] and f'{minutes}分' in action and action.endswith('？')
        assert step[2] in saved['content_text']
        unknown = row['nodes'][-1]['visible_label']
        assert row['unmodelled_factors'] == [unknown] and saved['content_text'].count(unknown) == 1
    ref = row['scenario_ref']
    choice = if_route.save_route_intent(out.artifact,authenticated_owner_scope=OWNER,
        selected_scenario_ref=ref,selection_source=source('selected',ref),
        saved_at='2026-12-26T11:09:00+00:00').to_storage()
    assert if_route.from_storage(choice,authenticated_owner_scope=OWNER).to_storage() == choice
    for conflict in ('45分だけ資料を確認します。', '後輩の代わりに資料を作成します。'):
        changed = ((steps[0][0], conflict + '次も先に自分の予定を確かめます。', ''), *steps[1:])
        rejected = if_route.admit_if_model_response(prepared, response(prepared,options(prepared, changed)))
        assert rejected.status is EngineStatus.QUESTION_PENDING and not rejected.artifact
        assert f'{minutes}分以内' in rejected.clarification_request['prompt_private']


@pytest.mark.parametrize('step', ['1時間の会議の前に、15分だけ資料を確認します。','15分か20分で資料を確認します。',
    '後輩が資料を作成します。私は確認だけします。','資料を作るところは本人に任せます。'])
def test_only_the_writers_own_review_time_counts(step):
    from cocolon_meaning_experience_engine.cores.analysis.if_choice_commitments import review_conflict
    assert not review_conflict(step, 30)


@pytest.mark.parametrize('duration,minutes', [('二十五分', '25分'), ('１５分', '15分')])
def test_timed_review_hypotheses_keep_the_duration_but_not_the_models_judgment(duration, minutes):
    limits = (f'手伝えるのは一時間まで。訂正、最大で{duration}です。', _LIMITS[1])
    prepared = if_route.prepare_if_model_request(scenario(_WISH, limits))
    steps = (
        ('空き時間を優先する自分', f'自分の空き時間を後輩に伝えます。{duration}以内の確認範囲を明確に伝えます。', '空き時間を伝える自分'),
        ('核心を問う自分', f'後輩が気にしている箇所を聞いて、そこだけ一緒に確かめると申し出ます。{duration}以内の範囲を提案します。', '気になる点を聞く自分'),
        ('段取りを整える自分', f'相談したい箇所を事前に共有してもらえないか提案します。{duration}以内の確認時間を確保します。', '段取りを提案する自分'),
    )
    data = options(prepared, reversed(steps))
    data['scenarios'][1]['nodes'][2]['text'] = '後輩がどの部分に不安を感じているかは分かりません。後輩の懸念点を聞く。'
    raw = response(prepared, data)
    result = if_route.admit_if_model_response(prepared, raw)
    assert result.status is EngineStatus.GENERATED, result.reason_codes
    saved = result.artifact.to_storage()
    assert saved['model_receipt']['raw'] == raw.raw
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    assert all(word not in saved['content_text'] for word in ('不安', '懸念点', '核心を問う', '確認範囲'))
    for row, (_, _, title) in zip(saved['safe_projection']['scenarios'], reversed(steps), strict=True):
        assert row['visible_label'] == title
        assert row['edges'][0]['visible_condition_labels'] == list(limits)
        step = row['nodes'][-2]['visible_label']
        assert minutes in step and step in saved['content_text']
        assert saved['content_text'].count(row['nodes'][-1]['visible_label']) == 1
    # The headings alone are insufficient. A conflicting proposal must
    # still be caught before publication, including when written in kanji.
    data['scenarios'][1]['nodes'][1]['text'] = steps[1][1].replace(duration, '四十五分')
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.QUESTION_PENDING and not result.artifact
