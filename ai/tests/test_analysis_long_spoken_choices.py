"""Keep long attributed remarks intact while comparing the writer's decisions."""
import json

import pytest

from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.cores.analysis.quoted_speakers import SPEAKER_EDGE, speaker_choice
from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import _semantic_qualification_spans
from test_analysis_daily_and_repeated_choices import VENUE, _views
from test_analysis_named_contacts import _prepare
from test_analysis_ordinary_structures import _recorded_pairs


EXHIBITION = (
    '写真展の会場の相談で、先輩「私は駅前の公民館がいいな。'
    '去年は会場への行き方を何度も聞かれて案内係の人が大変だったし、'
    '初めて来る人にも駅を出てすぐ見える建物なら伝えやすいと思う。雨の日に外で長く待たなくて済むのも助かるよね'
    '」。私は最初に公民館に決めた。後輩「商店街のギャラリーはどうですか？'
    '去年の写真を見返したら親子で来てくれた人が多かったし、買い物に来た人がふらっと立ち寄れるのも魅力だと思うんです'
    '」。私はギャラリーに決め直した。先輩「私はやっぱり駅前がいいけど、遠くから電車で来る人もいるから、'
    '帰りの時間を気にせずに作品をゆっくり見てもらえる場所なら文化センターもいいと思うよ'
    '」。最後は明るさを優先したかったので、私は美術館を選んだ。',
    '写真展の会場の相談で、後輩「私は駅前の公民館がいいです。'
    'この前みんなで展示の準備をしたときに大きな額を何枚も運ぶのが大変だったので、'
    '駅から近いところなら助かると思うんです。搬入口も一階にあるって会場の人が教えてくれました'
    '」。私は最初に公民館に決めた。先輩「美術館なら大きな作品も並べられるし、'
    '前に展示を手伝ってくれた人が照明の使い方も教えてくれるそうだから、今回初めて出す人も準備しやすいんじゃないかな'
    '」。私は美術館に決め直した。後輩「私は美術館よりも商店街のギャラリーが好きで、'
    'いつも通る道で見かけた写真がきっかけで自分も撮り始めたから、そんな出会いがある場所にしたいです'
    '」。最後は広さを優先したかったので、私は文化センターを選んだ。',
)


def _check_plan(pair):
    prepared = _prepare([(t, '') for t in pair])
    instructions, material = core.semantic_node_local_v4_wire_messages(prepared, 'PLAN')
    nodes = json.loads(instructions['content'].split('nodesは次の通りです。')[-1])
    packet = dict(schema_version=core._semantic_v4_schema('PLAN'),
                  source_choices_sha256=json.loads(material['content'])['source_choices_sha256'], nodes=nodes)
    plan = core.admit_semantic_node_local_v4_plan_response(prepared, packet)
    for node, note in zip(plan['nodes'], pair, strict=True):
        assert len(node['units']) == 2
        assert all(len(unit['evidence']) in (1, 2, 4) for unit in node['units'])
        assert ''.join(e['quote'] for u in node['units'] for e in u['evidence']) == note


@pytest.mark.parametrize('pair', [EXHIBITION, VENUE], ids=['long', 'short'])
def test_three_turn_guidance_fits_the_plan_contract_and_recovers_every_sentence(pair):
    _check_plan(pair)


def test_long_remarks_are_not_cut_to_fit_the_map():
    assert all(300 <= len(note) <= 400 for note in EXHIBITION)
    brief, detail, (left, right) = _views(EXHIBITION, 'quoted_speakers', SPEAKER_EDGE)
    assert max(len(brief), len(detail)) <= 360
    assert '先輩が話したあと、自分は公民館に決めました。次に後輩が話し、自分はギャラリーに決め直しました。' in detail
    assert '続いて先輩がもう一度話しました。最後に自分が美術館を選んだのは、明るさを優先したかったからです。' in detail
    assert '後輩が話したあと、自分は公民館に決めました。次に先輩が話し、自分は美術館に決め直しました。' in detail
    assert '続いて後輩がもう一度話しました。最後に自分が文化センターを選んだのは、広さを優先したかったからです。' in detail
    assert 'ギャラリーに決め直したあと、明るさを優先したかったので、最後に美術館を選びました。' in brief
    assert '美術館に決め直したあと、広さを優先したかったので、最後に文化センターを選びました。' in brief
    assert [left['title'], right['title']] == ['美術館を選んだ', '文化センターを選んだ']
    assert [left['context'][1], right['context'][1]] == ['明るさを優先したかった', '広さを優先したかった']
    assert '雨の日に外で長く待たなくて済む' in left['explanation']
    assert '搬入口も一階にある' in right['explanation']
    assert not any(word in brief + detail for word in ('雨の日', '搬入口', '駅前', '…'))


def test_incomplete_long_remark_or_missing_decision_is_not_reconstructed():
    note = EXHIBITION[0]
    field = dict(field=1, record=1, field_path='memo', text=note, source_role='ORIGINAL_INPUT')
    roots = _semantic_qualification_spans(note)
    assert len(roots) == 6 and ''.join(roots) == note

    def read(texts):
        return speaker_choice(1, {'memo': (field, note)}, {1: [('RECORDED', t) for t in texts]})

    assert read(roots).roots == (dict(field=1, quote=note),)
    assert not read([roots[0][:54]] + roots[1:])
    assert not read(roots[:-1])
    assert not read(roots[:2] + roots[3:])
    assert not read(roots[:3] + roots[4:])
    field['fragment_is_complete_field'] = False
    assert not read(roots)


@pytest.mark.parametrize('before,after', [
    ('後輩「商店街', '「商店街'), ('私はギャラリー', '後輩はギャラリー'),
    ('先輩「私は駅前', '先輩「後輩「私は駅前'), ('公民館がいいな。', '公民館がいいな。先輩：'),
    ('私は美術館を選んだ。', '私は美術館を選んだ。ところが、これは仮定の話。'),
    ('美術館を選んだ。', '美術館を選んだらしい。'),
    ('雨の日に外で', '雨の日に外で' * 18),
])
def test_long_quotes_do_not_let_unresolved_or_nested_speakers_through(before, after):
    altered = EXHIBITION[0].replace(before, after)
    assert altered != EXHIBITION[0]
    assert not _recorded_pairs([(altered, ''), (EXHIBITION[1], '')], 'quoted_speakers')


@pytest.mark.parametrize('turns', [2, 4])
def test_compact_body_preserves_each_turn_without_reusing_a_partial_remark(turns):
    pair = []
    for note in EXHIBITION:
        spans = _semantic_qualification_spans(note)
        if turns == 2:
            del spans[2:4]
            spans[2] = '同僚' + spans[2][2:]
        else:
            spans[4:4] = ['同僚「去年の展示は地域の小学校からもたくさんの人が来てくれたし、'
                          '子どもが学校から歩いて来られるような近くの会場でもいいと思う」。', '私は図書室に決め直した。']
        pair.append(''.join(spans))
    _check_plan(pair)
    brief, detail, nodes = _views(pair, 'quoted_speakers', SPEAKER_EDGE)
    assert max(len(brief), len(detail)) <= 360
    assert [n['title'] for n in nodes] == ['美術館を選んだ', '文化センターを選んだ']
    if turns == 4:
        assert detail.count('同僚が話したあと、自分は図書室に決め直しました。') == 2
    else:
        assert 'ギャラリーに決め直した' not in brief + detail
