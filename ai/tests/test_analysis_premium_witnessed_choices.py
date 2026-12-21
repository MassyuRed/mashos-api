"""End-to-end receipt and plan views for two independently grounded criteria."""

from copy import deepcopy

import pytest

import analysis_cumulative_service as service
from test_analysis_premium_structure_relations import OWNER, _artifact, source_snapshot


MUSIC = (
    '練習時間に余裕があったので、私は年末に市民ホールで開かれる祝賀会のピアノ伴奏を引き受けた。',
    '練習時間に余裕がなかったので、私は来月の広場で行われる秋の合唱祭のピアノ伴奏を断った。',
    '家族との時間が取れたので、私は発表会の司会を引き受けた。',
    '家族との時間が取れなかったので、私は音楽会の司会を断った。',
)
PRIORITY = '私は練習時間よりも家族との時間を優先して、日曜の午後の出演を選んだ。'
BOTH = '私は練習時間と家族との時間を両立できると考えて、朝の練習を選んだ。実際に練習時間と家族との時間を両立できた。'


def _music_map(text, *, cite_outcome=True, categories=True):
    snapshot = source_snapshot(5)
    for member, note in zip(snapshot['members'], (*MUSIC, ''), strict=True):
        member['original'].update(memo=note, memo_action='' if note else text)
        if not categories:
            member['original'].update(emotions=[], category=[])
    artifact, _, _ = _artifact(text, snapshot, authored_axes=False, recover_witnessed_structures=True,
                               separate_outcome=text.count('。') > 1, cite_outcome=cite_outcome)
    return (artifact.safe_projection(authenticated_owner_scope=OWNER),
            artifact.private_evidence()['graph']['meaning_review'].get('structure_relations'))


@pytest.mark.parametrize('text, first, outcome', [
    (PRIORITY, 1, None),
    (PRIORITY.replace('よりも', 'よりも、'), 1, None),
    ('私は、練習時間を家族との時間よりも優先し、早朝の出演にしました。', 0, None),
    (BOTH, 0, '練習時間と家族との時間を両立できた'),
    ('私は家族との時間も練習時間も守れると考えて、夜の練習を選んだ。どちらも守れた。', 1, 'どちらも守れた'),
])
def test_choice_is_located_and_shown_at_the_correct_tier(monkeypatch, text, first, outcome):
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    monkeypatch.setenv('COCOLON_ANALYSIS_PREMIUM_RELATION_ROLLOUT', 'grounded.v1')
    graph, review = _music_map(text)
    factors = ['練習時間', '家族との時間']
    assert [a['title'] for a in graph['overview']['primary_structures']] == factors
    witness, = review['witnesses']
    for key, index in [('first_factor', first), ('second_factor', 1 - first)]:
        span = witness[key]
        assert text[span['start']:span['end']] == span['quote'] == factors[index]
    assert (witness['confirmed_outcome'] or {}).get('quote') == outcome
    relation = dict(kind='COEXISTENCE' if outcome else 'PRIORITY', first_index=first,
                    second_index=1 - first, description=text)
    assert review['views'] == [relation]
    saved = dict(content_json=dict(watashiMap=graph, structure_relations=[relation]))
    before = deepcopy(saved)
    for tier in ('premium', 'plus', 'free'):
        item, scoped = service.map_report_for_plan(saved, tier)
        shown = service.map_response_for_renderer(dict(item=item, _map_plan_projected=scoped,
            map_subscription_tier=tier), 'semantic.v3', 'v1')['item']
        figure = shown['content_json']['watashiMap']
        assert (text in shown['content_text']) is (tier == 'premium')
        assert figure['overview']['summary'] == shown['content_text']
        assert figure['overview'].get('structure_relations') == ([relation] if tier == 'premium' else None)
        if tier != 'free':
            assert [(e['from_ref'], e['to_ref']) for e in figure['edges']] == [('n1', 'n2'), ('n3', 'n4')]
            assert [n['explanation'] for n in figure['nodes']] == list(MUSIC)
        if tier == 'premium':
            node = figure['nodes'][0]
            assert node['title'] == '練習時間に余裕があった → 年末に市民ホールで開かれる祝賀会のピアノ伴奏を引き受けた'
            assert node['context'] == graph['nodes'][0]['context']
            assert node['summary'] == '練習時間に余裕があったので、年末に市民ホールで開かれる祝賀会のピアノ伴奏を引き受けました。'
            assert all(n['summary'] in shown['content_text'] for n in figure['nodes'])
        assert saved == before


@pytest.mark.parametrize('text', [
    PRIORITY.replace('出演を選んだ', '出演を選びたい'),
    PRIORITY.replace('日曜', '妹が日曜'),
    PRIORITY.replace('優先して', '優先せず'),
    BOTH.replace('両立できた。', '両立できそうだ。'),
    BOTH.replace('両立できた。', '両立できなかった。'),
    BOTH.replace('実際に練習時間', '実際に休憩時間'),
    BOTH + '実際には選びませんでした。',
])
def test_qualified_unconfirmed_and_other_peoples_choices_stay_out(text):
    _, review = _music_map(text)
    assert review is None


def test_unquoted_outcome_cannot_establish_coexistence():
    _, review = _music_map(BOTH, cite_outcome=False)
    assert review is None


def test_premium_flow_keeps_each_condition_with_its_own_action(monkeypatch):
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    monkeypatch.setenv('COCOLON_ANALYSIS_PREMIUM_RELATION_ROLLOUT', 'grounded.v1')
    graph, review = _music_map(PRIORITY, categories=False)
    saved = dict(content_json=dict(watashiMap=graph, structure_relations=review['views']))
    item, _ = service.map_report_for_plan(saved, 'premium')
    nodes = item['content_json']['watashiMap']['nodes']
    assert [(n['context'], n['title']) for n in nodes[-2:]] == [
        (['選んだ理由', '家族との時間が取れた'], '発表会の司会を引き受けた'),
        (['選んだ理由', '家族との時間が取れなかった'], '音楽会の司会を断った')]
    graph['edges'][1]['label'] = '同じ選択'
    item, _ = service.map_report_for_plan(saved, 'premium')
    assert [n['title'] for n in item['content_json']['watashiMap']['nodes'][-2:]] == list(MUSIC[-2:])


def test_comparison_marker_does_not_consume_the_first_letter_of_a_confirmed_name():
    from cocolon_meaning_experience_engine.cores.analysis.structure_relations import written_structure_factors
    text = '私は練習時間よりものづくりを優先し、陶芸の講座を選んだ。'
    notes = ('練習時間に余裕があったので、私は伴奏を引き受けた。', 'ものづくりに集中できたので、私は窯の管理を引き受けた。')
    assert written_structure_factors(text, original_texts=notes) == ('ものづくり', '練習時間')
