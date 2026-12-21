"""Compare what was selected with what was prioritized across two recorded decisions."""

import asyncio
from copy import deepcopy
from uuid import UUID

import pytest

import analysis_cumulative_service as service
from test_analysis_premium_structure_relations import OWNER, _artifact, source_snapshot
from test_analysis_premium_structure_relations import saved_map_source, sql_source, sql_script  # noqa: F401


RECORDS = (
    '準備時間に余裕があったので、私は朗読劇の録音を引き受けた。',
    '準備時間に余裕があったので、私は紙芝居の録音を断った。',
    '上映期限に間に合ったので、私は短編映画の録音を引き受けた。',
    '上映期限に間に合わなかったので、私は人形劇の録音を断った。',
)
FIRST = '私は上映期限より準備時間を優先して、夕方の収録を選んだ。'
SECOND = '私は準備時間より上映期限を優先して、夕方の収録を選んだ。'
BOTH = '私は準備時間も上映期限も守れると考えて、夕方の収録を選んだ。どちらも守れた。'


def _recordings(actions, records=RECORDS):
    snapshot = source_snapshot(len(records) + len(actions))
    for index, (member, text) in enumerate(zip(snapshot['members'], (*records, *actions), strict=True)):
        note = index < len(records)
        member['original'].update(memo=text if note else '', memo_action='' if note else text, emotions=[], category=[])
    artifact, _, _ = _artifact(actions[-1], snapshot, authored_axes=False, recover_witnessed_structures=True)
    graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
    review = artifact.private_evidence()['graph']['meaning_review'].get('structure_relations', {})
    return dict(content_json=dict(watashiMap=graph, structure_relations=review.get('views', [])))


def _show(row, tier='premium', renderer='semantic.v3', capability='v1'):
    item, scoped = service.map_report_for_plan(row, tier)
    payload = dict(item=item, _map_plan_projected=scoped, map_subscription_tier=tier)
    shown = service.map_response_for_renderer(payload, renderer, capability)['item']
    figure = shown['content_json']['watashiMap']
    assert figure['overview']['summary'] == shown['content_text']
    return shown['content_text'], figure


@pytest.fixture(autouse=True)
def rollout(monkeypatch):
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    monkeypatch.setenv('COCOLON_ANALYSIS_PREMIUM_RELATION_ROLLOUT', 'grounded.v1')


@pytest.mark.parametrize('actions, comparison', [
    ((FIRST, SECOND), 'どちらも「夕方の収録」を選んでいますが、優先したものは違います。'
                      '一方では「上映期限」、もう一方では「準備時間」を優先しています。'),
    ((FIRST, BOTH), 'どちらも「夕方の収録」を選んでいます。一方では「準備時間」を優先し、'
                    'もう一方では「準備時間」と「上映期限」を両立できたと書いています。'),
    ((BOTH, FIRST), 'どちらも「夕方の収録」を選んでいます。一方では「準備時間」を優先し、'
                    'もう一方では「準備時間」と「上映期限」を両立できたと書いています。'),
    ((FIRST, FIRST.replace('夕方', '午前')), '「午前の収録」を選んだときも「夕方の収録」を選んだときも、'
                                        '「上映期限」より「準備時間」を優先しています。'),
    ((BOTH, BOTH.replace('夕方', '午前')), '「午前の収録」を選んだときも「夕方の収録」を選んだときも、'
                                      '「準備時間」と「上映期限」を両立できたと書いています。'),
])
def test_compare_the_choice_and_the_priority_independently(actions, comparison):
    saved = _recordings(actions)
    before = deepcopy(saved)
    text, figure = _show(saved)
    assert comparison in text
    assert all(text.count(action) == 1 for action in actions)
    assert [view['description'] for view in figure['overview']['structure_relations']] == list(actions[::-1])
    assert [s['title'] for s in figure['overview']['primary_structures']] == ['準備時間', '上映期限']
    assert '「準備時間に余裕があった」という理由は共通していますが、返事は分かれています。' in text
    assert [(n['context'], n['title']) for n in figure['nodes'][:2]] == [
        (['選んだ理由', '準備時間に余裕があった'], '朗読劇の録音を引き受けた'),
        (['選んだ理由', '準備時間に余裕があった'], '紙芝居の録音を断った')]
    for tier in ('free', 'plus'):
        view, limited = _show(saved, tier)
        assert comparison not in view and all(action not in view for action in actions)
        assert 'structure_relations' not in limited['overview']
        assert '返事は分かれています。' in view
    assert _show(saved, renderer='semantic.v2')[0] == text
    assert comparison not in _show(saved, capability=None)[0]
    assert saved == before


@pytest.mark.parametrize('other', [
    '準備時間に余裕があったので、私は紙芝居の録音を引き受けた。',
    '準備時間に余裕があったので、妹は紙芝居の録音を断った。',
    '準備時間に余裕があったので、私は紙芝居の録音を断りたい。',
    '準備時間に余裕があったので、私は紙芝居の録音を断った。これは架空の例です。',
])
def test_common_reason_needs_two_independently_completed_opposite_replies(other):
    row = _recordings((FIRST, SECOND), (RECORDS[0], other, *RECORDS[2:]))
    assert not row['content_json']['structure_relations']
    assert '返事は分かれています。' not in str(row)


@pytest.mark.parametrize('other', [
    SECOND.replace('夕方', '先に姉が夕方'),
    SECOND.replace('夕方', '翌日は先に姉が夕方'),
    SECOND.replace('夕方', 'その場で担当者が夕方'),
    SECOND.replace('選んだ。', '選んだことにした。'),
    BOTH.replace('守れた。', '守れそうだ。'),
    BOTH.replace('夕方', '代わりに友だちが夕方'),
])
def test_false_second_choice_does_not_change_the_supported_one(other):
    text, figure = _show(_recordings((FIRST, other)))
    assert [r['description'] for r in figure['overview']['structure_relations']] == [FIRST]
    assert FIRST in text and other not in text and '優先したものは違います。' not in text


@pytest.mark.parametrize('actions', [
    (FIRST.replace('夕方の収録', 'その案'), SECOND.replace('夕方の収録', 'その案')),
    (FIRST, SECOND.replace('夕方', '午前')),
    (FIRST, SECOND, BOTH),
])
def test_unidentified_option_or_extra_choice_keeps_separate_statements(actions):
    text, figure = _show(_recordings(actions))
    assert [r['description'] for r in figure['overview']['structure_relations']] == list(actions[::-1])
    assert text.endswith('\n'.join(actions[::-1]))


def test_saved_priority_and_reflection_answer_survive_a_plan_change(saved_map_source):
    db, rpc, _, originals, _ = saved_map_source
    sql_script(db, '20261125205000_analysis_premium_structure_relations.sql')
    for original, note in zip(originals, (*RECORDS, ''), strict=True):
        assert 'code' not in db.query('update public.emotions set memo=$1,memo_action=$2 where id=$3',
                                       [note, '' if note else FIRST, original['id']])
    assert 'code' not in db.query("update public.profiles set subscription_tier='premium' where id=$1", [OWNER])
    question_id = str(UUID(int=972))
    assert 'code' not in db.query('''insert into public.deep_insight_questions
        (id,user_id,lane,question_text,issued_on,issued_at,question_key,text_key)
        values ($1,$2,'records',$3,(now() at time zone 'Asia/Tokyo')::date,now(),'recording','recording-choice')''',
        [question_id, OWNER, '別の日はどの時間帯の収録を選びましたか？'])
    answer = SECOND + '次は、午前の収録を選びたいです。'
    saved = asyncio.run(rpc('deep_insight_answer', dict(p_user_id=OWNER, p_question_id=question_id,
                                                        p_answer_text=answer)))
    assert saved['question']['answer_text'] == answer
    snapshot = asyncio.run(rpc('analysis_cumulative_source_snapshot', dict(p_user_id=OWNER)))
    artifact, coverage, _ = _artifact(answer, snapshot, authored_axes=False, recover_witnessed_structures=True)
    graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
    private = artifact.private_evidence()
    review = private['graph']['meaning_review']['structure_relations']
    assert [r['description'] for r in review['views']] == [SECOND, FIRST]
    assert review['witnesses'][0]['settlement']['record_ref'] == question_id
    private.update(coverage=coverage, source_record_refs=[row['original']['id'] for row in snapshot['members']])
    rid = asyncio.run(rpc('analysis_cumulative_commit', dict(p_user_id=OWNER, p_guard=snapshot['guard'],
        p_artifact_id=artifact.artifact_id, p_private_evidence=private, p_projection=graph,
        p_text=artifact.safe_text_projection(authenticated_owner_scope=OWNER)['text'],
        p_start=snapshot['period_start'], p_end=snapshot['period_end'])))
    for tier in ('premium', 'plus', 'premium'):
        assert 'code' not in db.query('update public.profiles set subscription_tier=$1 where id=$2', [tier, OWNER])
        row, = asyncio.run(service.read_maps(OWNER, report_id=rid, limit=1))['items']
        assert row['id'] == rid and row['content_json']['watashiMap'] == graph
        text, figure = _show(row, tier)
        assert ('優先したものは違います。' in text) is (tier == 'premium')
        assert '午前の収録' not in text
        assert len(figure['edges']) == 2


def test_old_report_does_not_reintroduce_a_different_chooser_or_erase_an_independent_choice():
    saved = _recordings((FIRST, SECOND))
    saved['content_json']['structure_relations'][0]['description'] = SECOND.replace('夕方', '先に姉が夕方')
    before = deepcopy(saved)
    text, graph = _show(saved)
    assert [row['description'] for row in graph['overview']['structure_relations']] == [FIRST]
    assert '姉が' not in text and '優先したものは違います。' not in text
    assert saved == before
