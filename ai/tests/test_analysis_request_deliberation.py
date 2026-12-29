"""A possible reply, the deciding reason and what was actually said belong to one occasion."""
import asyncio
import json
from unittest.mock import AsyncMock
from uuid import UUID

import httpx
import pytest

from analysis_cumulative_service import ensure_map, map_projection_for_plan, map_response_for_renderer
from analysis_model_source import SEMANTIC_OCCURRENCE_V24_9B_MODEL, SelfHostedSemanticAnalysisModelSource
from analysis_plan_source_choices import restore_view
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import _map_owner_consent as _map_owner_consent, choice_sql_source as choice_sql_source
from test_analysis_ordinary_structures import DINNER_INVITATIONS, SUPPORT_SETTINGS, _choices_for_view, _recorded_pairs
from test_analysis_v24_direct_capacity_recovery import bind_reply


REPLIES = (
    ('上司から発表会の受付を頼まれた。最初は断ろうかと思ったけれど、時間に余裕があったので', '引き受けた。'),
    ('上司から発表会の受付を頼まれた。引き受けようかと考えたが、先約があったから', '断った。'),
)


@pytest.mark.parametrize('combine', [False, True])
@pytest.mark.parametrize('entries', [REPLIES, REPLIES[::-1]])
def test_weighing_a_reply_does_not_hide_or_reverse_the_decision(entries, combine):
    notes = tuple(t + '、' + a for t, a in entries) if combine else entries
    assert not _recorded_pairs(entries, 'support_context')
    projection = _choices_for_view('request_deliberation', notes)
    _, short = map_projection_for_plan(projection, 'free')
    plus, first = map_projection_for_plan(projection, 'plus')
    premium, detail = map_projection_for_plan(projection, 'premium')
    assert len(plus['edges']) == 1 and plus['edges'] == premium['edges']
    assert short.split('\n', 1)[1].startswith('上司から発表会の受付を頼まれたとき、')
    assert short == first.split('別のときには、')[0] and entries[1][0].split('、')[-1][:-2] not in short
    assert '別のときには、' in detail and plus['edges'][0]['explanation'] == first.split('\n', 1)[1]
    assert all(not node['context'] for node in plus['nodes'])
    assert '引き受けたのは、時間に余裕があったからです。' in detail
    assert '断ったのは、先約があったからです。' in detail
    for choice, reply, reason in [('断ろう', '引き受けた', '時間に余裕があった'), ('引き受けよう', '断った', '先約があった')]:
        assert f'「{choice}か」' in first and f'「{choice}か」' in detail
        node, = [n for n in premium['nodes'] if n['title'] == reply]
        assert node['context'] == ['選んだ理由', reason]
        assert reason in node['explanation'] and choice in node['explanation']
    projection['nodes'][0]['explanation'] = projection['nodes'][1]['explanation']
    assert map_projection_for_plan(projection, 'premium') == map_projection_for_plan(projection, 'plus')


def test_earlier_saved_opening_still_requires_both_matching_records():
    saved = _choices_for_view('request_deliberation', REPLIES)
    axis, = saved['overview']['primary_structures']
    edge, = saved['edges']
    axis['criterion'] = edge['explanation'] = (
        'どちらも、上司から発表会の受付を頼まれた場面です。「断ろうか」と考えましたが、時間に余裕があったので、引き受けました。')
    axis['description'] = axis['criterion'] + '一方、「引き受けようか」と考えましたが、先約があったから、断りました。'
    original = json.dumps(saved)
    plus, body = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert body.endswith(axis['description']) and '断ったのは、先約があったからです。' in detail
    assert premium['edges'] == plus['edges'] and premium['nodes'][1]['context'] == ['選んだ理由', '先約があった']
    assert json.dumps(saved) == original
    axis['description'] = axis['description'].replace('断りました。', '引き受けました。')
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


def test_a_reservation_and_prediction_remain_the_writers_own_thoughts():
    reservation = '自分が先輩にそう伝えるのは難しいと感じた'
    prediction = '私が先に引き受けると後輩が断りづらくなるかもしれないと思った'
    notes = (
        (f'先輩から備品の点検を頼まれた。予定を確認したいと伝えようかと思ったけど、{reservation}から', 'その場で引き受けた。'),
        (f'先輩から備品の点検を頼まれた。引き受けようかと考えたけど、{prediction}ので', '予定を確認してから返事をしたいと伝えた。'),
    )
    view = _choices_for_view('request_deliberation', notes)
    for plan in ('plus', 'premium'):
        graph, text = map_projection_for_plan(view, plan)
        assert reservation in text and prediction in text
        assert [n['title'] for n in graph['nodes']] == ['その場で引き受けた', '予定を確認してから返事をしたいと伝えた']
        assert '予定を確認しました' not in text and '後輩が断りづらくなった' not in text
        if plan == 'premium':
            assert [n['context'] for n in graph['nodes']] == [['選んだ理由', reservation], ['選んだ理由', prediction]]


@pytest.mark.parametrize('extra', [SUPPORT_SETTINGS, SUPPORT_SETTINGS + DINNER_INVITATIONS])
def test_the_new_comparison_keeps_two_or_three_independent_subjects(extra):
    view = _choices_for_view('request_deliberation', REPLIES + extra)
    for plan in ('plus', 'premium'):
        graph, text = map_projection_for_plan(view, plan)
        assert len(graph['overview']['primary_structures']) == len(graph['edges']) == 1 + len(extra) // 2
        assert '発表会の受付' in text and '同僚に相談' in text
        assert ('夕食に誘われた' in text) == (len(extra) == 4)


def test_one_record_or_a_repeated_copy_is_not_a_second_pattern():
    assert not _recorded_pairs(REPLIES[:1], 'request_deliberation')
    assert not _recorded_pairs(REPLIES[:1] * 2, 'request_deliberation')


@pytest.mark.parametrize('note', [
    ('上司から発表会の受付を頼まれた。引き受けようかと思ったが、後輩が上司にそう言うのは違うと感じたので', '断った。'),
    ('上司から発表会の受付を頼まれた。先輩が断ろうかと思ったけど、先約があったから', '断った。'),
    ('上司から発表会の受付を頼まれた。断ろうかと考えたが、妹が忙しかったので', '断った。'),
    ('上司から発表会の受付を頼まれた。断ろうかと考えたが、先約があった。', '断った。'),
    ('上司から発表会の受付を頼まれた。断ろうかと考えたが、先約があったから', '当番を断った。'),
    ('上司から発表会の受付を頼まれた。断ろうかと考えたが、先約があったから', '同僚が断った。'),
    ('上司から発表会の受付を頼まれた。断ろうかと考えたが、先約があったから', '断ることにした。'),
    ('上司から発表会の受付を頼まれた。断ろうかと考えたが、先約があったから', '断ったと聞いた。'),
    ('上司から発表会の受付を頼まれた。断ろうかと考えたが、先約があったから', '断った。訂正します。'),
    ('上司から会場の清掃を頼まれた。断ろうかと考えたが、先約があったから', '断った。'),
])
def test_an_option_is_not_a_completed_reply_or_its_reason(note):
    assert not _recorded_pairs((REPLIES[0], note), 'request_deliberation')


@pytest.mark.parametrize('separate', [False, True])
def test_deliberation_saved_and_reread_under_both_plans(choice_sql_source, monkeypatch, separate):
    db = choice_sql_source
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    monkeypatch.setenv('COCOLON_ANALYSIS_PREMIUM_RELATION_ROLLOUT', 'grounded.v1')
    monkeypatch.setattr('fcm_push_queue.enqueue_single_user_push_notification', AsyncMock())
    assert 'code' not in db.query('insert into auth.users values ($1)', [OWNER])
    assert 'code' not in db.query("insert into public.profiles values ($1, 'plus')", [OWNER])
    for i, (thought, action) in enumerate(REPLIES, 1):
        if separate:
            thought = thought.replace('たけれど、', 'た。でも、').replace('考えたが、', '考えた。けれど、')
        result = db.query('''insert into public.emotions values ($1,$2,
            (now() at time zone 'UTC') - $3::integer * interval '1 day',$4,$5,$6,$7,$8)''',
            [str(UUID(int=1440 + i)), OWNER, 3 - i, thought, action, ['仕事'], ['平穏'],
             json.dumps([dict(type='平穏', strength='medium')], ensure_ascii=False)])
        assert 'code' not in result, result

    seen = []

    def provider(request):
        body = json.loads(request.content)
        _, phase, authored = bind_reply(body['messages'])
        seen.append(phase)
        if phase == 'PLAN':
            view, choices, _ = restore_view(json.loads(body['messages'][1]['content']))
            aliases = {(field, quote): cue for (field, cue), quote in choices.items()}
            by_record = {}
            for field in view['fields']:
                number, text = field['field'], field['text']
                parts = core._semantic_qualification_spans(text) if separate else (text,)
                units = by_record.setdefault(field['record'], [])
                units.append(dict(evidence=[dict(field=number, quote=aliases.get((number, part), part))
                                            for part in parts]))
            authored['nodes'] = [dict(node_id=f'n{i}', units=units) for i, units in enumerate(by_record.values(), 1)]
        if phase == 'RELATIONS':
            assert '最初に考えた返事と実際にした返事' in body['messages'][0]['content']
            authored.setdefault('primary_structures', [])
        return httpx.Response(200, json=dict(model=body['model'], usage=dict(completion_tokens=100),
            choices=[dict(finish_reason='stop', message=dict(role='assistant', content=json.dumps(authored)))]))

    source = SelfHostedSemanticAnalysisModelSource(endpoint='https://test.invalid/chat/completions',
        model=SEMANTIC_OCCURRENCE_V24_9B_MODEL, api_key='test', transport=httpx.MockTransport(provider),
        semantic_prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE)

    async def check():
        first = map_response_for_renderer(await ensure_map(OWNER, model_source=source, paid_only=True), 'semantic.v3')
        assert first['report_id'] and first['map_context']['mapped_count'] == 2
        assert len(first['meta']['edges']) == 1 and all(not n['context'] for n in first['meta']['nodes'])
        for plan in ('premium', 'plus'):
            assert 'code' not in db.query('update public.profiles set subscription_tier=$1 where id=$2', [plan, OWNER])
            saved = map_response_for_renderer(await ensure_map(OWNER, ensure=False, paid_only=True), 'semantic.v3')
            assert saved['report_id'] == first['report_id']
            if plan == 'premium':
                assert [(n['context'], n['title']) for n in saved['meta']['nodes']] == [
                    (['選んだ理由', '時間に余裕があった'], '引き受けた'), (['選んだ理由', '先約があった'], '断った')]
                assert '「断ろうか」' in saved['content_text'] and '「引き受けようか」' in saved['content_text']
            else:
                assert saved['meta'] == first['meta'] and saved['content_text'] == first['content_text']
    asyncio.run(check())
    assert seen == ['PLAN', 'NODES', 'RELATIONS']
