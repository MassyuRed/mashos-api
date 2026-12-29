"""Each decision remains attached to its task, requester and setting."""

import json

import pytest

import test_analysis_consultation_turns as turns
from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis import paired_requests as pairs
from test_analysis_named_contacts import OWNER, core, maps, source_snapshot


_SCENES = [
    (
        '私は同僚から撮影を頼まれた。撮影は引き受けた。先輩から編集を頼まれた。編集は断った。',
        '私は先輩から編集を頼まれた。編集は引き受けた。同僚から撮影を頼まれた。撮影は断った。',
        ['仕事', '人間関係'],
        ['人間関係', '趣味'],
    ),
    (
        '私は先輩から案内を頼まれた。友人から受付を頼まれた。受付は先約があったので断った。案内は引き受けた。',
        '私は先輩から案内を頼まれた。友人から受付を頼まれた。案内は引き受けた。受付も自分の担当だったので引き受けた。',
        ['仕事'],
        ['趣味'],
    ),
    (
        '私は先輩から案内を頼まれた。案内は引き受けた。友人から受付を頼まれた。受付は先約があったので断った。',
        '私は先輩から案内を頼まれた。案内は引き受けた。友人から受付を頼まれた。受付は準備する時間がなかったので断った。',
        ['仕事'],
        ['趣味'],
    ),
    (
        '私は先輩から撮影と編集を頼まれた。撮影は自分の担当だったので引き受けた。編集は先約があったので断った。',
        '私は先輩から撮影と編集を頼まれた。編集は自分の担当だったので引き受けた。撮影は先約があったので断った。',
        ['仕事', '人間関係'],
        ['人間関係', '趣味'],
    ),
    (
        '私は父から掃除を頼まれた。掃除は引き受けた。母から買い物を頼まれた。買い物は時間がなかったので断った。',
        '私は母から買い物を頼まれた。買い物は時間があったので引き受けた。父から掃除を頼まれた。掃除は引き受けた。',
        ['家庭'],
        ['家庭'],
    ),
]


@pytest.mark.parametrize('one,two,a,b', _SCENES)
@pytest.mark.parametrize('reverse', [False, True])
def test_saved_roles_retain_their_requester_reason_and_setting(monkeypatch, one, two, a, b, reverse):
    entries = [(one, a), (two, b)]
    if reverse:
        entries.reverse()

    def prepare(records):
        snapshot = source_snapshot(len(records), tier='plus')
        for row, (memo, topics) in zip(snapshot['members'], entries, strict=True):
            row['original'].update(
                memo=memo, memo_action='', category=topics, emotions=['平穏'],
                emotion_details=[dict(type='平穏', strength='medium')],
            )
        return maps.prepare_semantic_map(
            OWNER,
            snapshot,
            prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE,
            primary_structures='karen.v3',
        )

    monkeypatch.setattr(turns, '_prepare', prepare)
    saved = turns._save([(text, '') for text, _ in entries], reading='paired_requests')
    original = json.dumps(saved, ensure_ascii=False)
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(json.loads(original), 'premium')
    assert brief != detail and json.dumps(saved, ensure_ascii=False) == original
    assert plus['edges'] == premium['edges'] and len(plus['edges']) == 1
    for graph, text in [(plus, brief), (premium, detail)]:
        assert graph['overview']['summary'] == text
        for node, (memo, topics) in zip(graph['nodes'], entries, strict=True):
            account = pairs._read(memo)
            setting, = set(topics) - {'人間関係'}
            assert node['explanation'] == memo
            assert setting in node['title'] and setting in node['summary'] and setting in text
            for d in account.decisions:
                assert d.task in text and d.reason in text and (d.requester or account.who) in text
                assert d.reason in node['summary'] and d.task in node['summary']
            assert bool(node['context']) == (graph is premium)
    if '買い物' in one:
        assert '時間があるかどうか' in detail
    if '準備する時間' in two:
        assert '仕事では先約があった' in detail and '趣味では準備する時間がなかった' in detail
    saved['nodes'][0]['explanation'] = entries[1][0]
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize('substitution', [
    ('受付は', '案内は'), ('受付は', '姉が受付を'), ('案内は', 'どちらも'),
    ('案内は', '案内も'), ('案内は', '私は撮影を'), ('私は', ''),
    ('友人から受付', '先輩から受付'), ('友人から受付', '友人から案内'),
    ('引き受けた', '引き受けるか迷った'), ('引き受けた', '引き受けたらしい'),
])
@pytest.mark.parametrize('index', [1, 2])
def test_replies_cannot_be_inferred_by_elimination_or_by_proximity(substitution, index):
    invalid = _SCENES[index][0].replace(*substitution)
    assert not pairs.read_requesters(invalid)


def test_two_conflicting_categories_cannot_disambiguate_a_setting():
    one, two = _SCENES[0][:2]
    a = pairs.comparison([one, two], categories=[('仕事', '人間関係', '学校'), ('人間関係', '趣味')])
    assert '仕事' not in a['detail'] and '学校' not in a['detail']
    assert '趣味' in a['detail'] and '趣味' not in a['labels'][0]
    assert a == pairs.comparison([one, two], heading=a['title'], labels=a['labels'])
