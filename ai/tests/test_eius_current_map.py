"""Saved synthetic map and real rendering, with a private context RPC stand-in."""
from copy import deepcopy
from uuid import uuid4

import httpx
import pytest

import analysis_map_correction_service as correction
import emlis_interpretation_updates as updates
import emlis_current_map_explanations as projection
from emlis_watashi_map_context import _written_choice
from test_emlis_premium_watashi_map import (
    _mapped_thread, _synthetic_consent as _synthetic_consent, choice_sql_source as choice_sql_source,
    maps, run, sql_source as sql_source,
)


@pytest.mark.parametrize('phrase, valid', [
    ('私が係を断ったのは、練習する時間を守りたかったからです。', True),
    ('係を断ったのは無理をしたくなかったから。', True),
    ('係を引き受けたのは、練習する時間を守りたかったからです。', False),
    ('先輩が係を断ったのは、練習する時間を守りたかったからです。', False),
    ('受付を断ったのは、練習する時間を守りたかったからです。', False),
    ('係を断ったのは、練習する時間を守りたかったからではありません。', False),
    ('係を断ったのは、同僚が休みたかったからです。', False),
    ('係を断ったのは、先輩が「辞めたい」と言ったからです。', False),
    ('係を断ったのは、練習がしたかったからです。訂正します。', False),
    ('係を断ったのは、練習と予定が重なったからです。', True),
    ('係を断ったのは、時間がなかったから。', True),
    ('係を断ったのは、時間がなかったからではないです。', False),
    ('係を断ったのは、同僚が時間がなかったからです。', False),
    ('係を断ったのは、時間がなかったからだと思います。', False),
    ('違います。', False),
])
def test_explanation_needs_the_same_completed_action(phrase, valid):
    choice = _written_choice({'memo': '時間がないので、私は係を断りました。'}, 'memo')
    assert bool(projection._reason(choice, phrase)) == valid


@pytest.mark.parametrize('tier', ['plus', 'premium'])
def test_current_map_only(choice_sql_source, monkeypatch, tier):
    db, owner, current, first, second, report, *_ = _mapped_thread(
        choice_sql_source, monkeypatch, '手織りの練習をしました。', target='織り機',
        positive='専用のシャトルが店頭受取の対象だった', negative='専用のシャトルが店頭受取の対象ではなかった')
    if tier == 'plus':
        assert 'code' not in db.query("update public.profiles set subscription_tier='plus' where id=$1", [owner])
    base = run(maps.ensure_map(owner, ensure=False, paid_only=True, include_branches=True))
    original = deepcopy(base)
    assert base['map_subscription_tier'] == tier
    calls = []
    rows = [dict(id=str(uuid4()), input_id=first, revision=1, disputed=False,
                 explanation='織り機を買ったのは、家でも練習したかったからです。')]

    async def rpc(name, body, **_):
        assert name == 'emlis_interpretation_update' and body['p_action'] == 'context'
        assert body['p_user_id'] == owner and set(body['p_body']['inputs']) == {first, second}
        calls.append('context')
        return httpx.Response(200, json=dict(items=rows))

    async def visible(uid, ids):
        assert uid == owner and ids == [first]
        records = db.query('select * from public.emotions where user_id=$1 and id=$2 and not is_secret',
                           [owner, first])['rows']
        return {r['id']: r for r in records}

    monkeypatch.setattr(projection, '_visible_records', visible)
    monkeypatch.setattr(updates, 'sb_post_rpc', rpc)
    def render():
        result = run(projection.explain_current_map(owner, base))
        return maps.map_response_for_renderer(result, 'semantic.v3', 'v1')

    output = render()
    assert calls == ['context'] * 2
    graph = output['meta']
    description = graph['overview']['primary_structures'][0]['description']
    assert '家でも練習したかった' in description and description in output['content_text']
    assert description == (
        '織り機を買ったときは、専用のシャトルが店頭受け取りの対象でした。'
        '家でも練習したかったのも、買うと決めた理由の一つです。'
        '一方、織り機を買わなかったときは、専用のシャトルが店頭受け取りの対象外でした。')
    assert graph['overview']['summary'] == output['content_text']
    assert '家でも練習したかった' in graph['nodes'][0]['explanation']
    assert graph['nodes'][1] == original['meta']['nodes'][1]
    assert base == original and '家でも練習したかった' in graph['edges'][0]['explanation']
    assert graph['edges'][0]['label'] == original['meta']['edges'][0]['label']
    assert all(key not in str(output) for key in (first, second, rows[0]['id']))
    assert '家でも' not in str(run(maps.ensure_map(owner, ensure=False)))
    # Recompute exactly what was shown before accepting a map correction.
    submitted = []
    original_rpc = correction.observed._rpc
    async def capture(action, args, *rest, **kw):
        if action == 'analysis_map_correction_submit':
            submitted.append(args)
            return {}
        return await original_rpc(action, args, *rest, **kw)
    monkeypatch.setattr(correction.observed, '_rpc', capture)
    monkeypatch.setattr(correction, '_row', lambda uid, value: value)
    command = dict(artifact_ref=graph['projection_of'], kind='structure', ref='s1', field='description',
                   target_text=description, explanation='そこは少し違います。', idempotency_key=str(uuid4()))
    run(correction._submit_visible_target(owner, command))
    assert submitted[0]['p_target_text'] == description and '家でも' not in submitted[0]['p_saved_field']
    for overrides in [dict(reason=maps.PREVIOUS_MAP_RETAINED), dict(snapshot_month='2026-11-01'),
                      dict(map_subscription_tier='free'), dict(map_continuation_unconfirmed=True),
                      dict(_map_plan_projected=False), dict(refresh_status='failed')]:
        candidate = dict(base, **overrides)
        assert run(projection.explain_current_map(owner, candidate)) is candidate
    assert len(calls) == 4
    assert run(projection.explain_current_map(current, base)) is base
    rows[0].update(revision=2, explanation='織り機を買ったのは、家族にも教えたかったから。')
    changed = render()
    assert '家族にも教えたかった' in changed['content_text'] and '家でも' not in str(changed)
    rows[0].update(revision=3, explanation='織り機を買ったのは、前の織り機が壊れたからです。')
    circumstances = render()
    assert '前の織り機が壊れたことも、そのときの理由の一つでした。' in circumstances['content_text']
    assert 'という思い' not in circumstances['content_text']
    assert '前の織り機が壊れた' in circumstances['meta']['nodes'][0]['explanation']
    assert '前の織り機が壊れた' in circumstances['meta']['edges'][0]['explanation']
    assert circumstances['meta']['nodes'][1] == original['meta']['nodes'][1]
    motives = ('織り機を買った理由は二つです。一つ目は、布を織りたかったからです。'
               '二つ目は、家でも練習したかったからです。')
    rows[0].update(revision=4, explanation=motives)
    both = render()
    for text in (both['content_text'], both['meta']['nodes'][0]['explanation'], both['meta']['edges'][0]['explanation']):
        assert '布を織りたかった' in text and '家でも練習したかった' in text
        assert '布を織れた' not in text and '練習できた' not in text
    assert both['meta']['nodes'][1] == original['meta']['nodes'][1]
    rows[0].update(revision=5, explanation=motives + '一つ目を取り消します。')
    assert render()['meta'] == output['meta']
    rows[0].update(revision=6, explanation=motives + '両方取り消します。')
    assert render()['meta'] == original['meta']
    triple = motives.replace('二つです', '三つです') + '三つ目は、家族に教えたかったからです。'
    rows[0].update(revision=7, explanation=triple + '二つ目を取り下げます。')
    revised = render()
    for text in (revised['content_text'], revised['meta']['nodes'][0]['explanation'], revised['meta']['edges'][0]['explanation']):
        assert '布を織りたかったのと、家族に教えたかったからです。' in text
        assert '家でも' not in text
    assert revised['meta']['nodes'][1] == original['meta']['nodes'][1]
    rows[0].update(revision=8, explanation=motives + '訂正、二つ目は、家族に教えたかったからです。')
    assert render()['meta'] == revised['meta']
    rows[0].update(revision=9, explanation=triple)
    complete = render()
    assert all(part in complete['content_text'] for part in ('布を織りたかった', '家でも練習したかった', '家族に教えたかった'))
    rows[0].update(revision=10, explanation=triple + '三つとも撤回します。')
    assert render()['meta'] == original['meta']
    amended = motives + '二つ目の理由を「家族に教えたかったから」に訂正します。'
    rows[0].update(revision=11, explanation=amended)
    assert render()['meta'] == revised['meta']
    rows[0].update(revision=12, explanation=amended + '今の訂正を取り消します。')
    assert render()['meta'] == both['meta']
    restored = triple + '二つ目の理由を取り下げます。二つ目の理由の撤回を取り消します。'
    rows[0].update(revision=13, explanation=restored)
    assert render()['meta'] == complete['meta']
    four = triple.replace('三つです', '四つです') + '四つ目は、友人に贈りたかったからです。'
    rows[0].update(revision=14, explanation=four)
    fourth = render()
    for where in (fourth['content_text'], fourth['meta']['nodes'][0]['explanation'], fourth['meta']['edges'][0]['explanation']):
        assert '友人に贈りたかった' in where and '家でも練習したかった' in where
    rows[0].update(revision=15, explanation=four + '四つ目だけ撤回します。')
    assert render()['meta'] == complete['meta']
    rows[0].update(revision=16, explanation='織り機を買ったのは、家でも練習したかったからです。これは撤回します。')
    assert render()['meta'] == original['meta']
    # The person learning to weave is not the person who wanted
    # to see it. Even a matched reason cannot change the saved map.
    scene = '娘が布を織る姿を見たかった'
    rows[0].update(revision=17, explanation='織り機を買ったのは、娘が織り機を見たかったからです。')
    assert render()['meta'] == original['meta']
    rows[0].update(revision=18, explanation=f'織り機を買ったのは、{scene}からです。')
    current_view = render()
    for text in (current_view['content_text'], current_view['meta']['nodes'][0]['explanation'],
                 current_view['meta']['edges'][0]['explanation']):
        assert scene in text and '見ることができた' not in text
    assert current_view['meta']['nodes'][1] == original['meta']['nodes'][1]
    assert base == original and scene not in str(run(maps.ensure_map(owner, ensure=False)))
    rows.append(dict(input_id=first, disputed=True, explanation=None))
    assert render()['meta'] == original['meta']
    rows.pop()
    assert render()['meta'] == current_view['meta']
    db.query('update public.emotions set is_secret=true where id=$1', [first])
    assert render()['meta'] == original['meta']
    db.query("update public.emotions set is_secret=false,memo_action='変更しました。' where id=$1", [first])
    assert render()['meta'] == original['meta']
    rows.clear()
    assert render()['meta'] == original['meta']


@pytest.mark.parametrize('tier', ['plus', 'premium'])
@pytest.mark.parametrize('note', [
    '織り機を買ったのは、家でも練習したかったからです。',
    '織り機を買ったのは、布を織りたかったし、家でも練習したかったからです。「布を織りたかった」だけ撤回します。',
    '織り機を買ったのは、布を織りたかったし、家でも練習したかったからです。'
    '「布を織りたかった」を「贈りたかった」に訂正します。「贈りたかった」だけ撤回します。',
    '織り機を買ったのは、布を織りたかったからです。「布を織りたかった」を「家でも練習したかった」に訂正します。',
    '織り機を買った理由は四つです。一つ目は、布を織りたかったからです。二つ目は、家でも練習したかったからです。'
    '三つ目は、家族に教えたかったからです。四つ目は、友人に贈りたかったからです。'
    '三つ目だけ撤回します。四つ目を取り消します。一つ目を撤回します。',
    pytest.param('織り機を買った理由は三つです。一つ目は、布を織りたかったからです。'
                 '二つ目は、家でも練習したかったからです。三つ目は、友人に贈りたかったからです。'
                 '一つ目と三つ目だけ撤回します。', id='withdraw-two-together'),
    pytest.param('織り機を買ったのは、布を織りたかったし、家でも練習したかったし、友人に贈りたかったからです。'
                 '「布を織りたかった」と「友人に贈りたかった」だけ撤回します。', id='withdraw-two-quotes'),
    pytest.param('織り機を買った理由は三つです。一つ目は、布を織りたかったからです。'
                 '二つ目は、家でも練習したかったからです。三つ目は、友人に贈りたかったからです。'
                 '三つ目と「布を織りたかったからです」を撤回します。', id='withdraw-ordinal-and-quote'),
    '織り機を買った理由は二つです。一つ目は、布を織りたかったからです。二つ目は、家でも練習したかったからです。一つ目だけ取り消します。',
    '母が織り機を買ったのは、布を織りたかったからです。私が織り機を買ったのは、家でも練習したかったからです。',
    pytest.param('姉が織り機を買ったのは、布を織りたかったからです。'
                 '私が織り機を買った理由は二つです。一つ目は、布を織りたかったからです。'
                 '二つ目は、家でも練習したかったからです。「布を織りたかったからです」だけ撤回します。',
                 id='quoted-causal-ending'),
    '織り機を買ったのは、贈りたかったからです。ミシンを買ったのは、服を作りたかったからです。'
    '訂正、織り機を買ったのは、布を織りたかったからです。正確には、織り機を買ったのは、家でも練習したかったからです。',
    '織り機を買ったのは、贈りたかったからです。ミシンを買ったのは、服を作りたかったからです。'
    '訂正、織り機の方は、家でも練習したかったからです。',
    '贈りたかったので、私は織り機を買いました。服を作りたかったので、ミシンを買いました。'
    '訂正、家でも練習したかったので、私は織り機を買いました。',
    '家でも練習したくて、織り機を買いました。',
    '織り機を買いました。理由は、家でも練習したかったからです。',
    '織り機を買いました。家でも練習したかったからです。',
    '織り機を買ったのは、贈りたかったから。いや、家でも練習したかったから。',
    '織り機を買ったのは、飾りたかったわけじゃなくて、家でも練習したかったからです。',
    '違います。織り機を買ったのは、時間があったからじゃないです。家でも練習したかったからです。',
])
def test_one_database_from_reply_to_map_pause_edit_and_deletion(choice_sql_source, monkeypatch, tier, note):
    from test_eius_observation import bind_eius, install_eius
    from test_emlis_natural_reply_application import _synthetic_provider_consent
    from emlis_thread_service import EmlisThreadService, Q3_PROFILE
    from cocolon_meaning_experience_engine.natural_reply import NaturalReply
    from test_emlis_premium_watashi_map import _save_map
    import emlis_watashi_map_context

    db, owner, current, first, second, report, *_ = _mapped_thread(
        choice_sql_source, monkeypatch, '手織りの練習をしました。', target='織り機',
        positive='専用のシャトルが店頭受取の対象だった', negative='専用のシャトルが店頭受取の対象ではなかった')
    install_eius(db)
    bind_eius(db, monkeypatch)
    assert 'code' not in db.query('update public.profiles set subscription_tier=$2 where id=$1', [owner, tier])

    async def get(path, *, params, **kw):
        assert path.endswith('/emotions') and params['user_id'] == 'eq.' + owner
        assert params['id'] == 'in.(' + first + ')' and params['is_secret'] == 'eq.false'
        rows = db.query('select * from public.emotions where user_id=$1 and id=$2 and not is_secret',
                        [owner, first])['rows']
        return httpx.Response(200, json=rows)
    monkeypatch.setattr(emlis_watashi_map_context, 'sb_get', get)
    async def saved_nodes(path, *, params, **kw):
        assert path.endswith('/analysis_observed_artifacts')
        assert params['user_id'] == 'eq.' + owner and params['id'] == 'eq.' + report
        data = db.query("select id,user_id,source_profile,private_evidence->>'projection_of' as projection_of,"
                        "private_evidence#>'{graph,nodes}' as nodes from public.analysis_observed_artifacts "
                        'where user_id=$1 and id=$2', [owner, report])
        return httpx.Response(200, json=data['rows'])
    monkeypatch.setattr('supabase_client.sb_get', saved_nodes)

    async def writer(material):
        text = ('贈りたくて、織り機を買ったんですね。' if material.eius_reread and '織り機の方は' in note else
                '家でも練習したくて、織り機を買ったんですね。' if material.eius_reread
                else '専用のシャトルを店頭で受け取れるので、織り機を買ったんですね。')
        return NaturalReply(text, 'synthetic', material.source_prefix_ref)

    service = EmlisThreadService(runtime_profile=Q3_PROFILE, natural_reply_source=writer)
    service.eius_enabled = True
    from fastapi import FastAPI
    import api_self_structure
    app = FastAPI()
    api_self_structure.register_self_structure_routes(app)
    async def resolve(token):
        assert token == 'private-test'
        return owner
    monkeypatch.setattr(api_self_structure, '_resolve_user_id_from_token', resolve)
    async def latest():
        headers = {'Authorization': 'Bearer private-test', 'X-Watashi-Map-Renderer': 'semantic.v3',
                   'X-Watashi-Map-Structure-Relations': 'v1'}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='https://test') as client:
            response = await client.get('/self-structure/latest?ensure=false&background=false', headers=headers)
            assert response.status_code == 200 and 'no-store' in response.headers['cache-control']
            content = response.json()
            assert content['report_id'] == report and content['map_plan_scoped']
            return content
    def read():
        return run(latest())
    with monkeypatch.context() as scoped, _synthetic_provider_consent(owner, scoped):
        dto = run(service.start(owner, first))
    # Starting a thread advances the source guard. Build the comparison
    # after that observation, before receiving the additional explanation.
    report = _save_map(owner, monkeypatch)
    with _synthetic_provider_consent(owner, monkeypatch):
        original = read()
        observation = dto['current_observation']
        saved = run(updates.reread(service, owner, dto['thread_id'], target_event_id=observation['event_id'],
            target_text='織り機を買った', explanation=note,
            expected_revision=dto['revision'], idempotency_key='test'))
        assert saved['state'] == 'ready'
        assert saved['explanation'] == note
        assert '家でも練習したくて' in saved['reply_text']
        def change(action, index, explanation=None):
            assert run(updates.change(owner, saved['id'], action=action,
                      expected_revision=saved['revision'] + index, explanation=explanation))['ok']
        active = read()
        assert not any(word in str(active) for word in ('ミシン', '贈りたかった', '布を織りたかった'))
        assert '家でも練習したかった' in active['content_text'] and active['map_context'] == original['map_context']
        assert '家でも練習したかった' in active['meta']['nodes'][0]['explanation']
        assert '家でも練習したかった' in active['meta']['edges'][0]['explanation']
        assert active['meta']['nodes'][1] == original['meta']['nodes'][1]
        change('pause', 0)
        assert read() == original
        change('resume', 1)
        assert read() == active
        change('edit', 2, '織り機を買ったのは、家族にも教えたかったからです。')
        after = read()
        assert '家族にも教えたかった' in after['content_text'] and '家でも練習' not in str(after)
        change('edit', 3, '練習の間を空けたくなくて織り機を買った')
        revised = read()
        assert '練習の間を空けたくなかった' in revised['content_text']
        assert '練習の間を空けたくなかった' in revised['meta']['edges'][0]['explanation']
        assert '家族にも教え' not in str(revised) and '家でも練習' not in str(revised)
        change('edit', 4, '自分で布を織りたかった。それで、織り機を買いました。')
        connected = read()
        assert '自分で布を織りたかった' in connected['content_text'] and '練習の間' not in str(connected)
        assert '自分で布を織りたかった' in connected['meta']['nodes'][0]['explanation']
        assert '自分で布を織りたかった' in connected['meta']['edges'][0]['explanation']
        assert connected['meta']['nodes'][1] == original['meta']['nodes'][1]
        change('pause', 5)
        assert read() == original
        change('resume', 6)
        assert read() == connected
        change('edit', 7, '母が自分で布を織りたかった。だから、織り機を買いました。')
        assert read() == original
        change('edit', 8, '自分で布を織りたかった。だから、織り機を買いました。')
        assert read() == connected
        change('delete', 9)
        assert read() == original


@pytest.mark.parametrize('note,reason', [
    ('練習の時間を守りたいので、私は係を断りました。', '練習の時間を守りたかった'),
    ('係を断ったのは、練習の時間を守りたいからです。', '練習の時間を守りたかった'),
    ('演奏に集中したくて、係を断りました。', '演奏に集中したかった'),
    ('家族との時間を減らしたくなくて係を断った。', '家族との時間を減らしたくなかった'),
    ('友人が演奏に集中したくて、係を断りました。', None),
    ('演奏に集中したくて、係を断らなかった。', None),
    ('演奏に集中したくて、係を断る予定だ。', None),
    ('演奏に集中したくて、係を断った。訂正、断っていない。', None),
    ('演奏に集中したくて、係を断ったと聞いた。', None),
    ('重たくて係を断った。', None),
    ('冷たいから係を断った。', None),
    ('ありがたくて、係を断った。', None),
])
def test_the_linked_wish_belongs_to_the_author_and_only_this_choice(note, reason):
    choice = _written_choice({'memo': '時間がないので、私は係を断りました。'}, 'memo')
    assert projection._reason(choice, note) == (('係を断った', reason) if reason else None)


@pytest.mark.parametrize('reason, draft, expected', [
    ('家でも練習したかった', '織り機を買ったのは、家でも練習したかったからですね。自宅で自由に練習できる喜びを感じていました。',
     '織り機を買ったのは、家でも練習したかったからですね。'),
    ('家族にも教えたかった', '家族にも教えることができたんですね。', '家族にも教えたくて、織り機を買ったんですね。'),
    ('練習の間を空けたくなかった', '練習が続けられたんですね。', '練習の間を空けたくなくて、織り機を買ったんですね。'),
    ('一人でも試したいと思った', '一人でもできましたね。', '織り機を買ったのは、一人でも試したいと思ったからだったんですね。'),
    ('家でも練習したかった', '家でも練習したいと思っていたんですね。', '家でも練習したいと思っていたんですね。'),
])
def test_receiving_a_purpose_does_not_claim_it_was_achieved(reason, draft, expected):
    source = dict(current=dict(memo='手織りの練習をしました。', memo_action='店頭で受け取れるので、私は織り機を買いました。'),
                  interpretation_corrections=[{}])
    explanation = '織り機を買ったのは、' + reason + 'からです。'
    receive = projection.receive_choice_purpose
    assert receive(source, explanation, draft) == expected
    assert receive(dict(source, current_answers=[{}]), explanation, draft) == draft
    assert receive(source, explanation.replace('買った', '買わなかった'), draft) == draft


@pytest.mark.parametrize('draft', [
    '係を断ったのは、予定が重なったからではなかったんですね。',
    '係を断ったのは、予定が重なったからですね。次の機会は引き受けたいんですね。',
    '予定が重なったので、先輩が係を断ったんですね。',
])
def test_stated_circumstance_cannot_acquire_another_actor_or_intention(draft):
    packet = dict(current={'memo': '時間がないので、私は係を断りました。'}, interpretation_corrections=[{}])
    comment = '係を断ったのは、予定が重なったからです。'
    assert projection.receive_choice_purpose(packet, comment, draft) == '予定が重なったので、係を断ったんですね。'
    accurate = '係を断ったのは、予定が重なったからだったんですね。'
    assert projection.receive_choice_purpose(packet, comment, accurate) == accurate


@pytest.mark.parametrize('link', ['それで、', 'だから、', 'だから', '\r\n　それで、'])
@pytest.mark.parametrize('reason, expected', [
    ('自分で服を作りたかった', '自分で服を作りたかった'),
    ('私は、家でも練習したかったです', '家でも練習したかった'),
    ('修理を人に頼みたくなかった', '修理を人に頼みたくなかった'),
    ('通学用の袋を縫いたいと思いました', '通学用の袋を縫いたいと思った'),
    ('前のミシンが壊れた', '前のミシンが壊れた'),
])
def test_two_sentences_need_an_explicit_link_and_a_completed_action(link, reason, expected):
    memo = '替え針が店頭受取の対象だったので、私はミシンを買いました。'
    choice = _written_choice({'memo': memo}, 'memo')
    for act in ('ミシンを買いました。', '私は、ミシンを買った。'):
        assert projection._reason(choice, reason + '。' + link + act) == ('ミシンを買った', expected)


@pytest.mark.parametrize('note', [
    '自分で服を作りたかった。ミシンを買いました。',
    '自分で服を作りたかった。それから、ミシンを買いました。',
    '自分で服を作りたくて。だから、ミシンを買いました。',
    '妹は自分で服を作りたかった。だから、ミシンを買いました。',
    'あいは自分で服を作りたかった。だから、ミシンを買いました。',
    '友達が服を作りたかった。それで、ミシンを買いました。',
    '妹のミシンが壊れた。だから、ミシンを買いました。',
    '自分で服を作りたかった。それで、家族がミシンを買いました。',
    '自分で服を作りたかった。それで、ミシンを買いませんでした。',
    '自分で服を作りたかった。だから、ミシンを買ったわけではありません。',
    '自分で服を作りたかった。だから、ミシンを買いたいです。',
    '自分で服を作りたかった。だから、ミシンを買う予定です。',
    '自分で服を作りたかった。それで、別のミシンを買いました。',
    '自分で服を作りたかった。それで、布を買いました。',
    '「自分で服を作りたかった。それで、ミシンを買いました。」',
    '自分で服を作りたかった。だから、ミシンを買ったそうです。',
    '自分で服を作りたかった。それで、ミシンを買いました。訂正、買っていません。',
    '訂正、服を作りたかった。だから、ミシンを買いました。',
    '前の話です。服を作りたかった。だから、ミシンを買いました。',
    '服を作りたかった。やっぱり違います。だから、ミシンを買いました。',
    '服を作りたかった。それで、ミシンを買いました。家族の話です。',
    '重たかった。それで、ミシンを買いました。',
])
def test_two_sentences_cannot_strip_a_speaker_a_qualification_or_a_correction(note):
    current = {'memo': '替え針が店頭受取の対象だったので、私はミシンを買いました。'}
    assert projection._reason(_written_choice(current, 'memo'), note) is None
    packet = dict(current=current, interpretation_corrections=[{}])
    assert projection.receive_choice_purpose(packet, note, '原文') == '原文'


def test_negative_choice_and_stated_wish_do_not_imply_the_wish_came_true():
    current = {'memo': '替え針が店頭受取の対象ではなかったので、私はミシンを買いませんでした。'}
    choice = _written_choice(current, 'memo')
    note = '今のミシンを使い続けたかった。だから、ミシンを買いませんでした。'
    assert projection._reason(choice, note) == ('ミシンを買わなかった', '今のミシンを使い続けたかった')
    assert projection._reason(choice, note.replace('買いませんでした', '買った')) is None
    packet = dict(current=current, interpretation_corrections=[{}])
    rendered = projection.receive_choice_purpose(packet, note, '使い続けられたんですね。')
    assert rendered == '今のミシンを使い続けたくて、ミシンを買わなかったんですね。'


@pytest.mark.parametrize('note,expected', [
    ('係を断りました。理由は、練習の時間を守りたかったからです。','練習の時間を守りたかった'),
    ('私は係を断った。\nその理由は予定が重なったから。','予定が重なった'),
    ('係を断った。理由は、僕が無理をしたくなかったからなんです。','無理をしたくなかった'),
    ('係を断った。理由は、先輩が休みたかったからです。', None),
    ('母が係を断った。理由は時間がなかったから。', None),
    ('係を断った。理由は、母の予定が重なったからです。', None),
    ('係を断った。理由は、友人は休みたかったからです。', None),
    ('係を断った。理由は休みたかったからではありません。', None),
    ('係を断った。理由は休みたかったから。いや、別の理由でした。', None),
    ('係を断った。理由は「体を休めたかった」からです。', None),
    ('係を断った。理由は休みたかったからかもしれません。', None),
    ('係を断った。休みたかったです。', None),
    ('係を引き受けた。理由は役に立ちたかったからです。', None),
    ('係を断る予定です。理由は授業があったからです。', None),
])
def test_explicit_reason_after_a_choice(note,expected):
    choice = _written_choice({'memo': '時間がないので、私は係を断りました。'}, 'memo')
    assert projection._reason(choice,note) == (('係を断った',expected) if expected else None)


def test_reread_separates_the_withdrawn_item_and_the_revised_purchase_reason():
    record = dict(memo='野鳥観察をしました。', memo_action='専用のケースが店頭受取の対象だったので、私は双眼鏡を買いました。')
    material = dict(current=record, interpretation_corrections=[{}])
    note = ('双眼鏡を買ったのは、運動会で使いたかったからです。望遠鏡を買ったのは、月を見たかったからです。'
            '望遠鏡の理由は取り消します。訂正、双眼鏡を買ったのは、森で野鳥を観察したかったからです。')
    draft = '双眼鏡を買ったのは運動会ではなく、森で野鳥を観察したかったからですね。'
    assert projection.receive_choice_purpose(material, note, draft) == '森で野鳥を観察したくて、双眼鏡を買ったんですね。'
    withdrawn = note + '双眼鏡の理由も取り消します。'
    actual = projection.receive_choice_purpose(material, withdrawn, draft)
    assert actual == '双眼鏡を買った理由については、先ほどの受け取り方をいったん取り下げますね。'
    assert projection.receive_choice_purpose(material, '望遠鏡の理由を撤回します。', draft) == draft
    assert projection.receive_choice_purpose(material, '双眼鏡を買わなかった理由を撤回します。', draft) == draft


def test_distinguish_purpose_from_success_when_two_reasons_were_given():
    material = dict(current=dict(memo='予備の電池が手元にあったので、私は録音機を買いました。'),
                    interpretation_corrections=[{}])
    note = ('録音機を買った理由は二つあります。一つ目は、講義を聞き直したかったからです。'
            '二つ目は、演奏を録音したかったからです。')
    draft = '録音機を買った理由は、講義を聞き直したいという思いと、演奏を録音したいという思いの両方だったのですね。'
    receive = projection.receive_choice_purpose
    assert receive(material, note, draft) == draft
    assert receive(material, note, draft + '録音もできてよかったですね。') == (
        '講義を聞き直したいという思いも、演奏を録音したいという思いもあって、録音機を買ったんですね。')
    assert receive(material, note + '一つ目の理由だけ取り消します。', draft) == '演奏を録音したくて、録音機を買ったんですね。'
    assert receive(material, note + '後者を撤回します。', draft) == '講義を聞き直したくて、録音機を買ったんですね。'
    changed = note + '一つ目を「野鳥の声を残したかったから」に訂正します。'
    stale = receive(material, changed, draft)
    assert '野鳥の声' in stale and '演奏' in stale and '講義' not in stale
    for edit in ('今の訂正を取り消します。', '一つ目を一つ前に戻します。'):
        reread = receive(material, changed + edit, stale)
        assert '講義' in reread and '演奏' in reread and '野鳥' not in reread
    both = receive(material, note + 'どちらも取り下げました。', draft)
    assert '取り下げ' in both and '講義' not in both and '演奏' not in both
    family = '母が録音機を買ったのは、講義を聞き直したかったからです。私が録音機を買ったのは、演奏を録音したかったからです。'
    assert receive(material, family, draft) == '演奏を録音したくて、録音機を買ったんですね。'


def test_shared_predicate_survives_a_middle_withdrawal_without_repeating_the_verb():
    material = dict(current=dict(memo='予備の電池が手元にあったので、私はカメラを買いました。'),
                    interpretation_corrections=[{}])
    note = ('カメラを買った理由は三つです。一つ目は、運動会を撮りたかったからです。'
            '二つ目は、旅の思い出を残したかったからです。三つ目は、星空を撮りたかったからです。二つ目だけ撤回します。')
    draft = '運動会と星空を撮りたいという気持ちからカメラを買われたんですね。'
    receive = projection.receive_choice_purpose
    assert receive(material, note, draft) == draft
    for wrong in (draft.replace('星空', '旅'), draft.replace('撮りたい', '撮りたくない'), draft + '撮れてよかったですね。'):
        assert receive(material, note, wrong) == '運動会と星空を撮りたいと思って、カメラを買ったんですね。'
    assert projection._linked_reasons(('講義を録音したかった', '演奏を録音したかった')) == '講義と演奏を録音したかったから'
    for first, second in (('運動会を撮りたかった', '星空を撮りたくなかった'),
                          ('運動会を撮りたかった', '星空を描きたかった'),
                          ('運動会を撮りたかった', '友達と星空を撮りたかった'),
                          ('空を比べたかった', '海を比べたかった')):
        assert projection._linked_reasons((first, second)) == f'{first}のと、{second}から'
