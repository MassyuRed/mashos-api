"""Different conditions, actual decisions and imagined replies have different sources."""
from copy import deepcopy

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.contact_reasons import _different_periods
from cocolon_meaning_experience_engine.cores.analysis.daily_alternatives import comparison
from cocolon_meaning_experience_engine.cores.analysis.source_adapter import commitment
from test_analysis_consultation_turns import _save
from test_analysis_if_contact_methods import propose
from test_analysis_if_routes import (
    _DECISIONS, EngineStatus, OWNER, _paired_if_request, if_route, packet, response,
)
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_deep_insight_consulted_reply_and_wait import (
    THEME_EDITING_FORMS, _save_deep_answers, ask, material, run, source, sql_script,
)


@pytest.mark.parametrize('reason,notes', [
    ('daily_reasons', ('時間の余裕があったので、晩ごはんを自分で作った。',
                       '時間の余裕がなかったので、コンビニでお惣菜を買った。')),
    ('daily_reasons', ('体力にまだ余裕があったので、川沿いを歩いた。',
                       '体力にもう余裕がなかったから、自宅で横になった。')),
    ('daily_reasons', ('気力が十分に残っていたので、近所を散歩した。',
                       '気力がほとんど残っていなかったので、部屋で休んだ。')),
    ('contact_reasons', ('父の休憩時間に合わせたかったので、私は午前中に父に電話をかけた。',
                         '父の休憩時間に合わせたかったので、私は午後に父に電話をかけた。')),
])
def test_both_written_reasons_and_actions_survive_projection(reason, notes):
    saved = _save([(note, '') for note in notes], reading=reason)
    for tier in ('plus', 'premium'):
        graph, text = map_projection_for_plan(saved, tier)
        assert [node['explanation'] for node in graph['nodes']] == list(notes)
        assert len(graph['edges']) == 1
        if reason == 'contact_reasons':
            assert '午前中' in text and '午後' in text and text.count('父の休憩時間に合わせたかった') == 1


def test_indeterminate_differences():
    assert not _different_periods('午後', '夕方') and not _different_periods('朝', '午前')
    assert not comparison(['気力が十分に残っていたので、近所を散歩した。',
                           '体力にもう余裕がなかったから、自宅で横になった。'])


@pytest.mark.parametrize('method,step,allowed', [
    ('父には電話を使わない。', '父に電話を使って連絡します。', False),
    ('兄にはメールを使いたくない。', '兄にメールを使って伝えます。', False),
    ('父には電話を使わない。', '兄に電話を使って連絡します。', True),
    ('父には電話を使わない。訂正、父には電話を使ってもいい。', '父に電話を使って連絡します。', True),
])
def test_do_not_propose_a_declined_channel(method, step, allowed):
    result = propose(step, (method,))
    assert result.status is (EngineStatus.GENERATED if allowed else EngineStatus.QUESTION_PENDING)


def test_new_and_saved_unknown_response():
    prepared = if_route.prepare_if_model_request(_paired_if_request(_DECISIONS, branch='n1'))
    proposed = packet(prepared)
    original = '上司が他の日程を承諾するか、それとも「別の日は難しい」と答えるかはわかりません。'
    proposal = proposed['scenarios'][0]['nodes']
    proposal[1]['text'] = '前回の休日出勤で考えたことを伝え、別の日に手伝えるか相談する。'
    proposal[-1]['text'] = original
    saved = if_route.admit_if_model_response(prepared, response(prepared, proposed)).artifact.to_storage()
    shown = saved['safe_projection']['scenarios'][0]['nodes']
    assert shown[-1]['visible_label'] == '上司が他の日程を承諾するかは分かりません。'
    assert '別の日は難しい' not in saved['content_text']
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    old = deepcopy(saved)
    old['safe_projection']['scenarios'][0]['nodes'][-1]['visible_label'] = original
    old['content_text'] = if_route._if_text(old['safe_projection'], legacy=True)
    old['integrity'] = commitment({key: value for key, value in old.items() if key != 'integrity'})
    assert if_route.from_storage(old, authenticated_owner_scope=OWNER).to_storage() == old


@pytest.mark.parametrize('clause', ['兄と話し合ってから断ったと聞いた', '兄と話し合ったあと母が断った',
                                    '姉に確認してから断ったわけではない'])
def test_do_not_treat_a_report_as_an_answer(clause):
    result, calls = run(material(source('私は先輩から発表会の司会を頼まれた。' + clause + '。')),
                        ask(quote='断った'), 'そうしたのはなぜですか？')
    assert 'decision_candidate' not in calls[0][1] and not result.candidate


@pytest.mark.parametrize('step', ['兄と話し合った', '姉に確認した'])
def test_decision_and_theme_limit_reach_the_map_separately(choice_sql_source, monkeypatch, step):
    sql_script(choice_sql_source, '20261121194000_deep_insight_question_by_id.sql')
    note = '私は先輩から発表会の司会を頼まれた。' + step[:-1] + 'てから断った。'
    body = THEME_EDITING_FORMS['仕事・学び', 'mentor', 'boundary']
    assert body == 'どこまでなら無理なく手伝えそうですか？'
    saved, _, _ = _save_deep_answers(
        choice_sql_source, monkeypatch, quote='断った', record_text=note,
        record_target='先輩から発表会の司会を頼まれ、' + step + 'あと、断る決め手になったのは何でしたか？',
        theme_name='仕事・学び', scene='mentor', theme_angle='boundary', theme_body=body,
        answers_by_lane=[('records', '練習時間が取れなかったからです。'), ('theme', '資料の作成までです。')])
    decision, estimate = saved['meta']['overview']['primary_structures']
    assert '練習時間が取れなかった' in decision['description'] and step in decision['description']
    assert '資料の作成まで' in estimate['description'] and estimate['scope'] == 'self_report'
    assert '資料の作成' not in decision['description']


@pytest.mark.parametrize('notes', [
    ('気持ちを落ち着けたかったので、近所を散歩した。', '運動不足を解消したかったので、近所を散歩した。'),
    ('電車が止まっていたので、バスで帰った。', '交通費を節約したかったので、バスで帰った。'),
    ('疲れが残っていたので、自宅で横になった。', '頭が痛かったので、自宅で横になった。'),
])
def test_shared_action_keeps_the_place_and_both_reasons(notes):
    saved = _save([(note, '') for note in notes], reading='shared_action')
    for tier in ('plus', 'premium'):
        graph, text = map_projection_for_plan(saved, tier)
        assert [n['explanation'] for n in graph['nodes']] == list(notes)
        assert all(note.split('ので')[0] in text for note in notes)
        if tier == 'premium' and 'バス' in notes[0]:
            assert 'そのときの事情' in text and '目的' in text


@pytest.mark.parametrize('other', [
    '太郎が疲れていたので、近所を散歩した。', '運動不足を解消したかったので、公園を散歩した。',
    'きっと運動不足を解消したかったので、近所を散歩した。', '気分転換したかったので、近所を散歩した。',
    '運動不足を解消したかったので、近所を散歩するつもりだった。',
])
def test_no_comparison_from_another_actor_or_a_changed_place(other):
    from test_analysis_ordinary_structures import _recorded_pairs
    assert not _recorded_pairs([('気分転換をしたかったので、近所を散歩した。', ''), (other, '')], 'shared_action')


@pytest.mark.parametrize('step,blocked', [
    ('父に電話で日程を聞きます。', True), ('電話で父に都合を聞きます。', True),
    ('祖父に電話で都合を聞きます。', False), ('兄に電話で日程を聞きます。', False),
    ('父にメールで都合を聞きます。', False),
])
def test_asking_by_phone_is_a_phone_call(step, blocked):
    result = propose(step, ('父には電話をかけたくない。',))
    assert result.status is (EngineStatus.QUESTION_PENDING if blocked else EngineStatus.GENERATED)


@pytest.mark.parametrize('reason,limit,expected', [
    ('先約があったことでした。', '資料の作成までなら大丈夫です。', '資料の作成まで'),
    ('先約があったからでした。', '準備だけならできます。', '準備だけ'),
    ('先約があったためでした。', '30分までなら手伝えます。', '30分まで'),
    ('先約があったためでした。', '資料の確認だけなら引き受けられます。', '資料の確認だけ'),
    ('先約があったためでした。', '資料の作成までは手伝えます。', '資料の作成まで'),
    ('練習時間が取れなかったからです。訂正、「練習時間が取れなかった」ではなく「先約があった」です。',
     '資料の作成まで。訂正、「資料の作成まで」ではなく「資料の確認だけ」です。', '資料の確認だけ'),
])
def test_polite_past_reason_and_conditional_help_limit(choice_sql_source, monkeypatch, reason, limit, expected):
    sql_script(choice_sql_source, '20261121194000_deep_insight_question_by_id.sql')
    saved, _, _ = _save_deep_answers(
        choice_sql_source, monkeypatch, quote='断った',
        record_text='私は先輩から写真展の会場設営を頼まれた。弟に確認してから断った。',
        record_target='先輩から写真展の会場設営を頼まれ、弟に確認したあと、断る決め手になったのは何でしたか？',
        theme_name='仕事・学び', scene='mentor', theme_angle='boundary',
        theme_body=THEME_EDITING_FORMS['仕事・学び', 'mentor', 'boundary'],
        answers_by_lane=[('records', reason), ('theme', limit)])
    decision, estimate = saved['meta']['overview']['primary_structures']
    assert '先約があった' in decision['description'] and '弟に確認した' in decision['description']
    assert expected in estimate['description'] and estimate['scope'] == 'self_report'
    assert expected not in decision['description'] and '先約' not in estimate['description']
    if '訂正' in limit:
        assert '資料の作成' not in estimate['description'] and '練習時間' not in decision['description']


def test_the_listening_wish_keeps_its_speaker_and_conditions():
    from test_analysis_if_multiple_limits import scenario, if_route
    limits = ('妹の話を遮らない。', '妹に求められるまで助言をしない。')
    for intent, applies in (
        ('料理の手順に困っている妹の話を聞きたい。', True),
        ('仕事の進め方で悩んでいる妹の話を聞きたい。', True),
        ('料理の手順に困っている兄の話を聞きたい。', False),
        ('料理の手順に困っている妹に話を聞いてほしい。', False),
    ):
        prompt = if_route.prepare_if_model_request(scenario(intent, limits)).messages()[0]['content']
        assert (if_route._IF_CURRENT_LISTENER in prompt) is applies
    notice = scenario('展示会の日程を父と兄に知らせたい。', ('父には電話をかけたくない。', '兄にはメールを送らない。'))
    assert if_route._IF_CONTACT_ROLES in if_route.prepare_if_model_request(notice).messages()[0]['content']


@pytest.mark.parametrize('first,change', [
    ('練習時間が取れなかったからです。', '訂正、「練習時間が取れなかった」ではなく「先約があった」です。'),
    ('資料の作成まで。', '訂正、「資料の作成まで」ではなく「資料の確認だけ」です。'),
])
def test_restated_answer_requires_both_values_and_exactly_one_active_correction(first, change):
    from cocolon_meaning_experience_engine.cores.analysis.short_answers import _covered_answer

    def covered(text, proof=change, mode='PERSON_JUDGMENT'):
        return _covered_answer(text, [(mode, proof)], ('RECORDED', 'PERSON_JUDGMENT'))

    assert covered(first + change)
    assert covered(first + change, change.removesuffix('。'))
    assert not covered(first + change, first)
    assert not covered(first + change, change.split('ではなく')[1])
    assert not covered(first + change, mode='OTHER')
    assert not covered('本人は' + first + change)
    assert not covered('準備まで。' + change)
    assert not covered(first + change + change)
    assert not covered(first + change + 'やはり取り消します。')
    assert not covered(first + change, change.replace('訂正、', ''))


def test_exact_pair_of_contact_limits_only():
    from test_analysis_if_multiple_limits import scenario
    goal = '演奏会の日時を父と姉に知らせたい。'
    pair = ('父には LINE を使わない。', '姉には電話をかけない。')
    for limits, applies in ((pair, True), (pair[::-1], True),
                            ((pair[0], '兄には電話をかけない。'), False),
                            ((pair[0], '父には電話をかけない。'), False),
                            ((pair[0], '姉にはメールを使わない。'), False)):
        prompt = if_route.prepare_if_model_request(scenario(goal, limits)).messages()[0]['content']
        assert (if_route._IF_SEPARATE_METHODS in prompt) is applies
