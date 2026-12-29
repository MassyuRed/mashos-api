"""Each decision remains attached to its task, requester and setting."""

import json

import pytest

import test_analysis_consultation_turns as turns
from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis import paired_requests as pairs
from test_analysis_named_contacts import OWNER, core, maps, source_snapshot


_SCENES = [
    (
        '私は上司から司会と受付を頼まれた。司会は自分の担当だったので引き受けた。受付は先約があったので断った。',
        '私は先輩から受付と司会を頼まれた。受付は自分の担当だったので引き受けた。司会は先約があったので断った。',
        '仕事',
        '趣味',
    ),
    (
        '私は同僚から司会と受付を頼まれた。両方とも引き受けた。翌日、先約があったので司会だけ断った。',
        '私は友人から司会と受付を頼まれた。両方とも引き受けた。その後、準備する時間がなかったので受付だけ断った。',
        '仕事',
        '趣味',
    ),
    (
        '私は先生から司会と受付を頼まれた。司会は引き受けた。受付は家族との約束を守りたかったので断った。',
        '私は先輩から司会と受付を頼まれた。司会は引き受けた。受付は自分の経験を積みたかったので引き受けた。',
        '学校',
        '趣味',
    ),
    (
        '私は同僚から司会を頼まれた。先輩から受付を頼まれた。同僚からの依頼は引き受けた。先輩からの依頼は断った。',
        '私は同僚から司会を頼まれた。先輩から受付を頼まれた。同僚からの依頼は断った。先輩からの依頼は引き受けた。',
        '仕事',
        '趣味',
    ),
    (
        '私は店長から品出しと会計を頼まれた。品出しは引き受けた。会計は準備する時間がなかったので断った。',
        '私は店長から品出しと会計を頼まれた。品出しは引き受けた。会計は準備する時間があったので引き受けた。',
        '仕事',
        '仕事',
    ),
    (
        '私は同僚から司会と受付を頼まれた。どちらも引き受けた。翌日、受付だけ辞退した。',
        '私は同僚から司会と受付を頼まれた。どちらも引き受けた。翌日、司会だけ辞退した。',
        '仕事',
        '仕事',
    ),
]


def _save(monkeypatch, entries):
    def prepare(records):
        snapshot = source_snapshot(len(records), tier='plus')
        for row, (memo, topic) in zip(snapshot['members'], entries, strict=True):
            row['original'].update(
                memo=memo,
                memo_action='',
                category=[topic],
                emotions=['平穏'],
                emotion_details=[dict(type='平穏', strength='medium')],
            )
        return maps.prepare_semantic_map(
            OWNER,
            snapshot,
            prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE,
            primary_structures='karen.v3',
        )

    monkeypatch.setattr(turns, '_prepare', prepare)
    return turns._save([(text, '') for text, _ in entries], reading='paired_requests')


@pytest.mark.parametrize('one,two,a,b', _SCENES)
@pytest.mark.parametrize('reverse', [False, True])
def test_the_same_roles_can_have_a_different_outcome(monkeypatch, one, two, a, b, reverse):
    entries = [(one, a), (two, b)]
    if reverse:
        entries.reverse()
    saved = _save(monkeypatch, entries)
    original = json.dumps(saved, ensure_ascii=False)
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(json.loads(original), 'premium')
    assert brief != detail and json.dumps(saved, ensure_ascii=False) == original
    assert plus['edges'] == premium['edges'] and len(plus['edges']) == 1
    for graph, text in [(plus, brief), (premium, detail)]:
        assert graph['overview']['summary'] == text and '記録では' not in text
        for node, (memo, category) in zip(graph['nodes'], entries, strict=True):
            account = pairs._read(memo)
            assert node['explanation'] == memo and category in text
            if a != b:
                assert category in node['title'] and category in node['summary']
            for d in account.decisions:
                assert d.task in node['title'] and d.task in text and d.reason in text
                assert (d.requester or account.who) in text and (d.requester or account.who) in node['title']
                assert d.reason in node['summary']
            assert bool(node['context']) == (graph is premium)
            if account.changed:
                assert (
                    account.when in node['title']
                    and account.decisions[0].task + 'は引き受けたまま' in node['title']
                )
    if '自分の担当' in one:
        assert 'どちらも自分の担当だったことが決め手' in detail
    if '品出し' in one:
        assert '準備する時間があるかどうか' in detail
    if '辞退' in one:
        assert '受付を辞退' in detail and '司会を辞退' in detail
    if '同僚からの依頼は' in one:
        assert '同僚からは司会' in detail and '先輩からは受付' in detail
    saved['nodes'][0]['explanation'] = entries[1][0]
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize(
    'change',
    [
        ('先輩からの依頼', '同僚からの依頼'),
        ('先輩からの依頼', '先輩からの司会'),
        ('先輩からの依頼', '姉からの依頼'),
        ('先輩から受付', '同僚から受付'),
        ('先輩から受付', '先輩から司会'),
        ('先輩からの依頼は断った', '先輩からの依頼は断るか迷った'),
        ('先輩からの依頼は断った', '先輩からの依頼は妹が断った'),
        ('私は', ''),
        ('先輩からの依頼は断った', '先輩からの依頼は断った。訂正、引き受けた'),
    ],
)
def test_the_second_request_cannot_be_inferred_or_borrowed(change):
    one, two = _SCENES[3][:2]
    wrong = one.replace(*change)
    assert not pairs.read_requesters(wrong) and not pairs.comparison([wrong, two])


def test_which_request_was_answered_is_independent_of_reply_order():
    one, two = _SCENES[3][:2]
    changed = one.replace(
        '同僚からの依頼は引き受けた。先輩からの依頼は断った。',
        '先輩からの受付は断った。同僚からの司会を引き受けた。',
    )
    result = pairs.comparison([changed, two])
    assert '同僚から頼まれた司会を引き受けた' in result['labels'][0]
    assert '先輩から頼まれた受付を断った' in result['labels'][0]
    assert not pairs.comparison([one, changed])


@pytest.mark.parametrize(
    'change',
    [
        '受付だけ辞退したい。',
        '受付だけ辞退しなかった。',
        '受付だけ辞退したと聞いた。',
        '友人は受付だけ辞退した。',
        'どちらかは辞退した。',
        '会計だけ辞退した。',
        '受付だけ辞退した。翌日、引き受けた。',
        '受付だけ辞退した。実際の話ではない。',
    ],
)
def test_an_unverified_withdrawal_is_not_the_writers_reply(change):
    invalid = _SCENES[5][0].replace('受付だけ辞退した。', change)
    assert not pairs.read_request_group(invalid)


def test_a_setting_cannot_be_chosen_from_a_list_or_used_as_the_reason():
    one, two = _SCENES[0][:2]
    a = pairs.comparison([one, two], categories=[('仕事', '学校'), ('趣味',)])
    assert '仕事' not in a['detail'] and '学校' not in a['detail']
    assert '趣味' in a['detail'] and '趣味' not in a['labels'][0]
    assert all('趣味' not in item[1] for item in a['contexts'])
    assert a == pairs.comparison([one, two], heading=a['title'], labels=a['labels'])


def test_changing_both_replies_together_does_not_mean_switching_between_roles():
    one, two = _SCENES[0][:2]
    both = one.split('。')[0] + '。両方引き受けた。'
    neither = two.split('。')[0] + '。両方断った。'
    a = pairs.comparison([both, neither], categories=[('仕事',), ('趣味',)])
    assert '両方とも引き受けたときと、両方とも断ったとき' in a['description']
    assert 'どちらを引き受けたか' not in a['detail']
    assert '入れ替わって' not in a['detail']


def test_two_different_settings_do_not_require_two_different_people(monkeypatch):
    one, two, a, b = _SCENES[0]
    saved = _save(monkeypatch, [(one, a), (two.replace('先輩', '上司'), b)])
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert brief != detail and all(s in detail for s in (a, b, '上司'))
    for graph in (plus, premium):
        for node, category in zip(graph['nodes'], (a, b), strict=True):
            assert category in node['title'] and category in node['summary']
