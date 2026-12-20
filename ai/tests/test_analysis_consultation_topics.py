"""Keep each consultation with the right person when the subject matter repeats."""
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.cores.analysis.consultation_topics import TOPIC_EDGE
from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates
from test_analysis_consultation_turns import _save
from test_analysis_named_contacts import _prepare
from test_analysis_ordinary_structures import _recorded_pairs


MIXED = (
    ('姉から図録について相談された。事情を知りたかったので、私は最後まで話を聞いた。'
     '続いて、兄から図録について相談された。考え方を理解したかったので、私はじっくり話を聞いた。', ''),
    ('費用を確認したかったので、私は兄に図録について相談した。次に、意見を聞きたかったので、私は姉に図録について相談した。', ''))
RETURN = (
    ('予算を決めたかったので、私は母に衣装について相談した。次に、私は姉に会場について相談した。'
     '衣装の話に戻り、色を決めたかったので、母に相談した。', ''),
    ('意見を聞きたかったので、私は姉に衣装について相談した。その後、私は兄に舞台について相談した。'
     '続いて、衣装の話に戻って、姉に相談した。', ''))


def _views(records):
    saved = _save(records, reading='topic_consultations')
    free, opening = map_projection_for_plan(saved, 'free')
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert brief.startswith(opening) and detail.startswith(opening)
    assert all(n['summary'] == n['title'] and not n['context'] for n in free['nodes'] + plus['nodes'])
    assert all(n['explanation'] == n['title'] for n in free['nodes'])
    assert [n['explanation'] for n in plus['nodes']] == [memo for memo, _ in records]
    assert all(n['summary'] == n['context'][1] + '。' for n in premium['nodes'])
    assert [n['title'] for n in plus['nodes']] == [n['title'] for n in premium['nodes']]
    assert plus['edges'] == premium['edges'] and plus['edges'][0]['label'] == TOPIC_EDGE
    assert map_projection_for_plan(json.loads(json.dumps(saved)), 'plus') == (plus, brief)
    assert map_projection_for_plan(json.loads(json.dumps(saved)), 'premium') == (premium, detail)
    saved['nodes'][0]['explanation'] = records[1][0]
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')
    return opening, brief, detail, premium['nodes']


def test_one_topic_two_people_and_both_directions():
    opening, brief, detail, nodes = _views(MIXED)
    assert '図録' in opening and '費用' not in opening
    assert [n['title'] for n in nodes] == ['図録の相談を姉、兄の順に聞いた', '図録は兄、姉の順に相談した']
    assert '姉から図録の相談を受けたとき、事情を知りたかったので、最後まで話を聞きました。' in brief
    assert '兄から図録の相談を受けたとき、じっくり話を聞いたのは、考え方を理解したかったからです。' in detail
    assert '費用を確認したくて、兄に図録について相談しました。' in detail
    assert '意見を聞きたくて、姉に図録について相談しました。' in detail
    assert nodes[0]['summary'] == '図録について姉の話を聞いたのは、事情を知りたかったから。図録について兄の話を聞いたのは、考え方を理解したかったから。'
    assert nodes[1]['summary'] == '兄に図録の相談をしたのは、費用を確認したかったから。姉に図録の相談をしたのは、意見を聞きたかったから。'


@pytest.mark.parametrize('notes,expected', [
    (('先輩から発表時間について相談された。事情を知りたかったので、私は最後まで話を聞いた。',
      '後輩から発表時間について相談された。都合を確認したかったので、私はじっくり話を聞いた。'),
     ('発表時間について先輩の話を聞いた', '発表時間について後輩の話を聞いた')),
    (('都合を確認したかったので、私は祖父に帰省について相談した。',
      '場所を決めたかったので、私は祖母に帰省について相談した。'),
     ('祖父に帰省の相談をした', '祖母に帰省の相談をした')),
])
def test_people_may_be_in_different_records(notes, expected):
    _, _, _, nodes = _views(tuple((memo, '') for memo in notes))
    assert tuple(n['title'] for n in nodes) == expected


def test_return_without_subject_or_number_keeps_the_new_reason_only_at_the_return():
    opening, brief, detail, nodes = _views(RETURN)
    assert '衣装の相談に戻っています' in opening
    assert '衣装の話に戻り、色を決めたかったので、母に相談しました。' in brief
    assert '衣装の話に戻り、色を決めたくて、母に相談しました。' in detail
    assert '衣装の話に戻り、姉に相談しました。' in detail
    assert '母に衣装、姉に会場、母に衣装の相談' == nodes[0]['title']
    assert nodes[0]['summary'] == '母に衣装の相談をしたのは、予算を決めたかったから。衣装の話に戻って母に相談したのは、色を決めたかったから。'
    assert nodes[1]['summary'] == '姉に衣装の相談をしたのは、意見を聞きたかったから。'
    assert not any(s in brief + detail + str(nodes) for s in ('一回目', '二回目', '三回目'))


@pytest.mark.parametrize('source,before,after', [
    (RETURN, '衣装の話に戻り、', '別の話に戻り、'),
    (RETURN, '衣装の話に戻り、', '会場の話に戻り、'),
    (RETURN, '母に相談した。', '相談した。'),
    (RETURN, '母に相談した。', '兄に相談した。'),
    (RETURN, '母に相談した。', '姉が母に相談した。'),
    (RETURN, '私は姉に会場について相談した。', '姉から会場について相談された。私は話を聞いた。'),
    (RETURN, '母に相談した。', '母に相談しなかった。'),
    (RETURN, '母に相談した。', '母に相談したい。'),
    (MIXED, '兄から図録', '兄から写真'),
    (MIXED, '私はじっくり', '友人はじっくり'),
    (MIXED, 'じっくり話を聞いた。', 'じっくり話を聞いた。実際には聞いていない。'),
    (MIXED, '姉から図録', '兄から図録'),
])
def test_unresolved_return_or_other_actor_does_not_supply_the_consultation(source, before, after):
    first = source[0][0].replace(before, after)
    entries = _recorded_pairs(((first, ''), source[1]), 'topic_consultations')
    assert not any(e['connection'][1] == TOPIC_EDGE for e in entries)


@pytest.mark.parametrize('mode', [
    'complete', 'fragment', 'partial', 'observed', 'disputed', 'unknown', 'plan', 'actual_wish', 'different_actor',
])
def test_only_one_complete_self_citation_can_separate_two_completed_actions_from_their_desires(mode):
    second = MIXED[1][0]
    if mode == 'actual_wish':
        second = second.removesuffix('した。') + 'したかった。'
    elif mode == 'different_actor':
        second = second.replace('私は姉に', '叔父が姉に')
    prepared = _prepare((MIXED[0], (second, '')))
    material = json.loads(prepared.material_json)
    nodes = []
    for f in material['fields']:
        unit = dict(source_mode='RECORDED' if f['record'] == 1 else 'PERSON_WISH',
                    unknowns=[], evidence=[dict(field=f['field'], quote=f['text'])])
        nodes.append(dict(node_id=f"n{f['record']}", perspective='SELF', units=[unit]))
    if mode == 'partial':
        unit['evidence'][0]['quote'] = '費用を確認したかった'
    elif mode == 'fragment':
        material['fields'][1]['fragment_is_complete_field'] = False
    elif mode == 'observed':
        nodes[1]['perspective'] = 'OBSERVED_INTERACTION'
    elif mode == 'disputed':
        nodes[1]['units'].append(dict(unit, source_mode='RECORDED'))
    elif mode == 'unknown':
        unit['unknowns'] = [dict(source_field=2, source_quote='費用')]
    elif mode == 'plan':
        unit['source_mode'] = 'DECIDED_PLAN'
    for reading in ('repeated_review', 'topic_consultations'):
        entries = ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options(reading))
        assert any(e['connection'] and e['connection'][1] == TOPIC_EDGE for e in entries) == (
            mode == 'complete' and reading == 'topic_consultations')


def test_same_matter_uses_the_topic_within_the_memo_but_preserves_each_named_person():
    records = (
        ('山下さんから選曲について相談された。事情を知りたかったので、私は話を聞いた。'
         '次に、中野さんからも同じ件で相談された。私は最後まで話を聞いた。', ''),
        ('曲数を決めたかったので、私は中野さんに選曲について相談した。'
         '続いて、意見を聞きたかったので、私は山下さんにも同じ用件について相談した。', ''))
    _, brief, detail, nodes = _views(records)
    assert '中野さんから選曲の相談を受け、最後まで話を聞きました。' in brief
    assert '山下さんに選曲について相談しました。' in detail
    assert '中野さん' not in nodes[0]['summary']
    assert '中野さんに選曲の相談をしたのは、曲数を決めたかったから。' in nodes[1]['summary']
    assert '山下さんに選曲の相談をしたのは、意見を聞きたかったから。' in nodes[1]['summary']
    no_topic = (records[0][0].replace('選曲について', '同じ件で'), '')
    assert not any(e['connection'][1] == TOPIC_EDGE
                   for e in _recorded_pairs((no_topic, records[1]), 'topic_consultations'))


def test_two_cited_exchanges_and_an_explicit_return_keep_the_full_memo_without_inventing_ordinals():
    saved = _save(RETURN, reading='topic_consultations', cited=((0, 1), (0, 1)))
    for tier in ('plus', 'premium'):
        graph, text = map_projection_for_plan(saved, tier)
        assert [n['explanation'] for n in graph['nodes']] == [memo for memo, _ in RETURN]
        assert len(graph['edges']) == 1 and graph['edges'][0]['label'] == TOPIC_EDGE
        assert text.index('母に衣装') < text.index('姉に会場') < text.index('色を決め')
        assert text.index('姉に衣装') < text.index('兄に舞台') < text.index('衣装の話に戻り、姉に相談しました。')
        assert not any(s in text + str(graph) for s in ('回目', '度目', '一度', '二度', '三度', '2回', '3回'))
    assert '衣装の話に戻って母に相談したのは、色を決めたかったから' in graph['nodes'][0]['summary']
    assert '戻って' not in graph['nodes'][1]['summary']


@pytest.mark.parametrize('change', [
    'none', 'question', 'other-recipient', 'wrong-topic', 'unnamed', 'different-person', 'plural',
    'other-actor', 'uncited-middle', 'uncited-first', 'fragment', 'wish', 'duplicate-antecedent',
    'disputed', 'uncertain', 'not-performed', 'no-topic', 'retraction',
])
def test_omitted_final_citation_does_not_move_a_motive_to_a_different_person_or_topic(change):
    from cocolon_meaning_experience_engine.cores.analysis.consultation_topics import topic_choice

    memo = RETURN[0][0]
    edits = {
        'other-recipient': ('母に相談した。', '姉に相談した。'),
        'wrong-topic': ('衣装の話に戻り', '配色の話に戻り'),
        'unnamed': ('母に相談した。', '相談した。'),
        'different-person': ('母に相談した。', '兄に相談した。'),
        'plural': ('私は姉に会場', '私は姉と兄に会場'),
        'other-actor': ('私は姉に会場', '兄が姉に会場'),
        'duplicate-antecedent': ('次に、', '次に、私は兄に衣装の相談をした。続いて、'),
        'not-performed': ('母に相談した。', '母に相談するつもりだった。'),
        'no-topic': ('衣装の話に戻り', '最初の話に戻り'),
        'retraction': ('母に相談した。', '母に相談した。実際は相談しなかった。'),
    }
    if change in edits:
        memo = memo.replace(*edits[change])
    field = dict(field=1, field_path='memo', source_role='USER_DEEP_INSIGHT_ANSWER' if change == 'question'
                 else 'ORIGINAL_INPUT', text=memo, fragment_is_complete_field=change != 'fragment')
    sentences = core._semantic_qualification_spans(memo)
    earlier = [('RECORDED', s) for s in sentences[:-1]]
    if change == 'uncited-middle':
        earlier.pop()
    elif change == 'uncited-first':
        earlier.pop(0)
    elif change == 'wish':
        earlier[0] = ('PERSON_WISH', earlier[0][1])
    elif change == 'disputed':
        earlier.append(('DECIDED_PLAN', sentences[-1]))
    elif change == 'uncertain':
        earlier.append((None, sentences[-1]))
    # Repeating the same selection cannot compensate for a missing turn.
    candidate = topic_choice(1, {'memo': (field, memo)}, {1: earlier + earlier[::-1]})
    assert bool(candidate) == (change == 'none')
