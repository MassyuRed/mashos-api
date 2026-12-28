"""Picking a book, declining one invitation and considering another are different claims."""
import asyncio
import json

import analysis_cumulative_service as maps
import analysis_if_route_service as service
import analysis_if_route_store as store
import pytest
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from test_analysis_cumulative_model_source import sql_source as sql_source  # noqa: PLC0414
from test_analysis_if_invitation_return import OWNER, EngineStatus, if_route, propose
from test_analysis_if_invited_again import _choices
from test_analysis_if_routes import response
from test_analysis_if_service import request_body
from test_analysis_merge_scoped_commitments import (
    choice_sql_source as choice_sql_source,  # noqa: PLC0414
)
from test_deep_insight_answer_history import _execute
from test_deep_insight_question_generation import (
    ask,
    material,
    run,
    select_theme_angle,
    source,
    theme_run,
)
from test_deep_insight_reply_changes import _save_deep_answers, sql_script

_THEME = '日々の過ごし方'
_DRAFT = '本を選ぶとき、どこを見ますか？'
_LEAD = '図書館で読む本を探すとき、'
_BODY = '気になる一冊のどこを見て、読むかどうかを決めますか？'
_RECORD = '友人から読書会に誘われた\n課題図書のページ数と開催日を確かめてから断った'
_ASK = '友人から読書会に誘われ、課題図書のページ数と開催日を確かめたあと、断ったのはなぜですか？'
_REASON = '課題図書を読む時間が取れませんでした。'
_WISH = '友人から土曜日の読書会に誘われた。課題図書を読み終える時間が取れるか確かめてから、返事をしたい。'
_LIMITS = ('明日までに返事をする。', '22時までに帰宅する。訂正、20時半までに帰宅する。')


def test_both_answers_and_the_next_invitation(choice_sql_source, sql_source, monkeypatch):
    db = choice_sql_source
    sql_script(db, '20261121194000_deep_insight_question_by_id.sql')
    cue = '目次と表紙です。訂正、「表紙」ではなく「最初の数ページ」です。'
    current, call, answers = _save_deep_answers(
        db, monkeypatch, quote='断った', record_text=_RECORD, record_target=_ASK,
        theme_name=_THEME, scene='library', theme_angle='cue', theme_body=_DRAFT,
        answers_by_lane=[('records', _REASON), ('theme', cue)])
    for tier in ('plus', 'premium'):
        _execute(db, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['report_id'] == current['report_id'] and view['map_subscription_tier'] == tier
        decision, preference = view['meta']['overview']['primary_structures']
        assert decision['description'] == '課題図書のページ数と開催日を確かめたあと、読書会の誘いを断りました。課題図書を読む時間が取れなかったからです。'
        assert preference['description'] == '読むかどうかを決める前に見るのは「目次と最初の数ページ」です。'
        assert decision['scope'] == 'in_this_record' and preference['scope'] == 'self_report'
        assert all(s['description'] in view['content_text'] for s in (decision, preference))
        edge, = view['meta']['edges']
        ref, = preference['node_refs']
        nodes = {n['node_ref']: n for n in view['meta']['nodes']}
        assert '表紙' not in nodes[ref]['title'] + view['content_text']
        assert nodes[edge['from_ref']]['title'] == '課題図書を読む時間が取れなかった'
        assert edge['explanation'] == decision['description']
        for node, pair in ((edge['from_ref'], (_ASK, _REASON)), (ref, (_LEAD + _BODY, cue))):
            raw = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=node)
            item, = maps._project_evidence(OWNER, raw)
            assert answers[item['id']] == pair
            assert item['deep_insight'] == {'question_text': pair[0], 'answer_text': pair[1]}

    sql_script(db, '20261201051517_analysis_if_history_offsets.sql')
    _, rpc = sql_source
    monkeypatch.setattr(store, '_rpc', rpc)
    monkeypatch.setattr(service, 'observed_mode', lambda: 'development')

    async def proposals(prepared):
        packet = json.loads(prepared.messages()[1]['content'])
        assert packet['reflection_answers'] == [{'anchors': [edge['to_ref']], 'text': _REASON}]
        assert '目次' not in prepared.messages_json
        wrong = _choices(prepared)
        wrong['scenarios'][0]['nodes'][1]['text'] = '今回も課題図書を読む時間が取れないので断ります。'
        rejected = if_route.admit_if_model_response(prepared, response(prepared, wrong))
        assert rejected.status is EngineStatus.QUESTION_PENDING and not rejected.artifact
        return response(prepared, _choices(prepared))

    body = dict(request_body({'projection': current['meta']}, count=3, key='read-event'),
                branch_point_id=edge['to_ref'], branch_intent_text=_WISH, constraint_texts=list(_LIMITS),
                constraints_confirmed=True)
    created = asyncio.run(service.create_scenario_set(OWNER, body, model_source=proposals))
    assert created['status'] == 'GENERATED'
    restored = asyncio.run(service.get_artifact(OWNER, 'scenario_set', created['id']))
    assert restored['content_text'] == created['content_text'] and '22時' not in restored['content_text']
    questions = set()
    for idx, scenario in enumerate(restored['projection']['scenarios']):
        action = scenario['nodes'][1]['visible_label']
        assert '土曜日の読書会' in action and '明日までに' in action and '20時半までに' in action
        assert '課題図書を読み終える時間' in action and action.count('？') == 1 and '目次' not in action
        assert action in restored['content_text']
        assert scenario['edges'][0]['visible_condition_labels'] == list(_LIMITS)
        questions.add(action.split('。')[-1])
        selected = asyncio.run(service.save_intent(OWNER, {
            'source_scenario_set_ref': created['scenario_set_ref'], 'selected_scenario_ref': scenario['scenario_ref'],
            'user_note': '考えてみます。', 'idempotency_key': f'book-choice-{idx}'}))
        reread = asyncio.run(service.get_artifact(OWNER, 'saved_intent', selected['id']))
        assert reread['projection'] == selected['projection']
    assert len(questions) == 3


@pytest.mark.parametrize('separator', ['。', '\n', '。\n', '\r\n　'])
@pytest.mark.parametrize('event,check', [
    ('読書会', '課題図書のページ数と開催日'), ('映画', '上映時間'), ('夕食', 'メニューと営業時間'),
])
def test_two_lines_do_not_change_the_cited_reply(separator, event, check):
    def revised(text):
        return text.replace('読書会', event).replace('課題図書のページ数と開催日', check).replace('\n', separator)

    original = revised(_RECORD)
    result, calls = run(material(source(original)), ask(quote='断った'), 'そうしたのはなぜですか？')
    candidate = result.candidate
    assert candidate.text == revised(_ASK)
    start, end = candidate.receipt['start'], candidate.receipt['end']
    assert original[start:end] == calls[-1][1]['citation'] == check + 'を確かめてから断った'
    assert short._decision(original, candidate.text, start, end) == ('友人', event, '断った')
    assert not short._decision(original, candidate.text, start - 1, end)
    assert not short._decision(original, candidate.text.replace('友人', '家族'), start, end)


@pytest.mark.parametrize('reply', ['兄が断った', '断ったわけではない', '断ったと聞いた', '先に予定があったので断った',
                                   '姉に話した。\n断った', '断った\n訂正、参加することにした'])
def test_other_speakers_and_reasons_do_not_become_a_personal_decision(reply):
    original = _RECORD.replace('断った', reply)
    result, _ = run(material(source(original)), ask(quote='断った'), 'そうしたのはなぜですか？')
    assert not result.candidate or result.candidate.text != _ASK


@pytest.mark.parametrize('draft', [
    _DRAFT, _BODY, '読むかどうか決める前に、本のどこを見ますか？', '読む本を決めるために、何を確認しますか？',
])
def test_theme_and_older_wording_accept_the_same_personal_cues(draft):
    result, _ = theme_run(_THEME, draft, choose_theme=select_theme_angle('library', 'cue'))
    assert result.candidate.text == _LEAD + _BODY
    for answer, expected in (
        ('目次とまえがきを見ます。', '目次とまえがき'), ('書き出しを読んでみます。', '書き出し'),
        ('本のあらすじを確認します。', '本のあらすじ'),
        ('あらすじ。訂正、「あらすじ」ではなく「最初の一文」です。', '最初の一文'),
        ('本の表紙と目次。訂正、「目次」ではなく「あとがき」です。', '本の表紙とあとがき'),
    ):
        assert short._theme(_THEME, _LEAD + draft, answer)[2] == expected
        assert not short._theme(_THEME, _LEAD + '何から探し始めますか？', answer)
    for answer in ('友人が目次を見ます。', '目次を読みました。', '目次と目次', '目次は見ない。',
                   '目次。訂正、「表紙」ではなく「まえがき」です。', '目次。訂正、「目次」ではなく「開催日」です。'):
        assert not short._theme(_THEME, _LEAD + draft, answer)


@pytest.mark.parametrize('past,reason', [
    (_REASON, '課題図書を読む時間が取れなかった'),
    ('課題図書を読み切る時間が足りませんでした。', '課題図書を読み切る時間が足りなかった'),
    ('指定された本を読む時間がありました。', '指定された本を読む時間があった'),
    (_REASON + '訂正、「課題図書を読む時間が取れませんでした」ではなく「課題図書を読み切れなかった」です。',
     '課題図書を読み切れなかった'),
])
def test_past_answers_do_not_decide_a_new_reply(past, reason):
    assert short._record_reasons(_ASK, past) == (reason,)
    assert not short._record_reasons(_ASK.replace('読書会', '夕食'), past)
    assert not short._record_reasons(_ASK, '友人は' + past)
    for wrong in ('課題図書を読む時間が足りません。', '課題図書を読み切る時間が取れます。', '本を読み終えたので参加します。'):
        assert if_route.invitation_conflict([{'text': past}], _WISH, _LIMITS, wrong, ())
    for open_choice in ('本を読む時間が取れるか調べます。', '課題図書を読み切る時間がないなら別の日を提案します。'):
        assert not if_route.invitation_conflict([{'text': past}], _WISH, _LIMITS, open_choice, ())


def test_correction_must_name_the_current_answer():
    assert not short._record_reasons(_ASK, _REASON + '訂正、「本を読み終えていなかった」ではなく「本を読み切れなかった」です。')
    assert short._theme('日々の過ごし方', 'いつもの店で食べたことのない料理を見つけたとき、'
                        'その料理を注文するか決める前に、何を知っておきたいですか？', '量。訂正、「量」ではなく「辛さ」です。')[2] == '辛さ'


@pytest.mark.parametrize('task', ['課題図書を読む', '指定された本を読み切る', 'その本を読んでおく'])
def test_reading_time_is_only_part_of_a_new_wish_when_explicit(task):
    wish = _WISH.replace('課題図書を読み終える', task).replace('か確かめて', 'かを確認して')
    result = propose((_LIMITS[0], '21時までに帰宅したい。'), wish=wish)
    assert result.status is EngineStatus.GENERATED
    for scenario in result.artifact.to_storage()['safe_projection']['scenarios']:
        action = scenario['nodes'][1]['visible_label']
        assert '21時までに帰りたいという希望' in action and task + '時間' in action
    other = propose(_LIMITS, wish=wish.replace('読書会', '映画')).artifact.to_storage()
    assert task not in other['content_text']


def test_saved_generic_route_does_not_take_the_new_wording(monkeypatch):
    with monkeypatch.context() as old:
        old.setattr(if_route, '_INVITATION_READINGS', (if_route._INVITED_AGAIN,))
        previous = propose(_LIMITS, wish=_WISH).artifact.to_storage()
    assert '課題図書' not in previous['content_text']
    assert if_route.from_storage(previous, authenticated_owner_scope=OWNER).to_storage() == previous
