"""An intervening action must not inherit a purpose from the resumed topic."""
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates
from cocolon_meaning_experience_engine.cores.analysis.repeated_review import REVIEW_EDGES, UNNUMBERED_EDGE
from cocolon_meaning_experience_engine.cores.analysis.timed_contacts import CONTACT_EDGE
from test_analysis_named_contacts import _prepare
from test_analysis_ordinary_structures import _recorded_pairs
from test_analysis_repeated_review import _save as review_map
from test_analysis_timed_contacts import _save as contact_map


CALLS = (
    '朝、私は祖母に三回電話した。別の用件で父にメールを送った。祖母への電話の話に戻ると、電話したのは診察の時間を確認したかったからだ。',
    '夕方、私は祖母に四回電話した。別の用件で姉にメールを送った。祖母への電話の話に戻ると、二回目は集合場所を伝えたかったからだ。',
)
SCRIPTS = (
    '昼、私は朗読の台本を三回読み返した。途中で会場の案内を印刷した。台本の話に戻ると、読み返したのは発音を確かめたかったからだ。',
    '夜、私は朗読の台本を四回読み返した。途中で座席表を印刷した。台本の話に戻ると、二回目は時間を確認したかったからだ。',
)
MAIL = (
    '私は朝、叔母に3通メールを送った。別件で兄に電話した。メールに話を戻すと、送ったのは見本を見せたかったからだ。',
    '私は夜、叔母に4通メールを送った。途中で資料を整理した。メールの話に戻り、日付を確認したかったからだ。',
)


def _views(notes, save, label):
    saved = save([(s, '') for s in notes])
    free, opening = map_projection_for_plan(saved, 'free')
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert brief.startswith(opening)
    assert [n['title'] for n in plus['nodes']] == [n['title'] for n in premium['nodes']]
    assert [n['explanation'] for n in premium['nodes']] == list(notes)
    assert [n['explanation'] for n in plus['nodes']] == list(notes)
    assert all(n['title'] == n['explanation'] and not n['context'] for n in free['nodes'])
    assert all(not n['context'] for n in plus['nodes'])
    assert all(n['summary'] == n['context'][1] + '。' for n in premium['nodes'])
    assert all([e['label'] for e in g['edges']] == [label] for g in (free, plus, premium))
    for tier, expected in [('plus', (plus, brief)), ('premium', (premium, detail))]:
        assert map_projection_for_plan(json.loads(json.dumps(saved)), tier) == expected
    return brief, detail, premium['nodes']


@pytest.mark.parametrize('notes,save,label,first,second,aside', [
    (CALLS, contact_map, CONTACT_EDGE, '診察の時間を確認したかった', '集合場所を伝えたかった', '父にメール'),
    (SCRIPTS, review_map, UNNUMBERED_EDGE, '発音を確かめたかった', '時間を確認したかった', '案内を印刷'),
])
def test_earlier_subject_is_named_but_only_one_record_supplies_a_number(notes, save, label, first, second, aside):
    brief, detail, (a, b) = _views(notes, save, label)
    for text in (brief, detail):
        left, right = text.split('別の記録では、')
        assert first in left and second not in left and aside not in text
        assert first not in right and second in right and '二回目' in right
        assert '何回目' in left and all(order not in left for order in ('一回目', '二回目', '三回目'))
    assert '何回目の理由かは不明' in a['title'] and '二回目の理由' in b['title']
    assert first in a['summary'] and second not in str(a)
    assert second in b['summary'] and first not in str(b)


def test_two_unspecified_positions_share_one_note_without_assigning_a_message_number():
    brief, detail, nodes = _views(MAIL, contact_map, CONTACT_EDGE)
    for text in (brief, detail):
        assert '1通目' not in text and '2通目' not in text
        assert text.count('どのメールのことかは書かれていません') == 1
        assert '見本を見せたかった' in text and '日付を確認したかった' in text
    assert all('何通目の理由かは不明' in n['title'] for n in nodes)


def test_another_call_needs_a_named_recipient_to_return_to_the_first_call():
    notes = (CALLS[0].replace('メールを送った', '電話した'), CALLS[1])
    _, detail, nodes = _views(notes, contact_map, CONTACT_EDGE)
    assert '祖母への電話' in detail and '父' not in nodes[0]['summary']


@pytest.mark.parametrize('notes,mode,old,new', [
    (CALLS, 'timed_contacts', '私は祖母', '兄は祖母'),
    (CALLS, 'timed_contacts', '祖母への電話の話', '父への電話の話'),
    (CALLS, 'timed_contacts', '祖母への電話の話', 'その話'),
    (CALLS, 'timed_contacts', '父にメールを送った。祖母への電話', '父に電話した。電話'),
    (CALLS, 'timed_contacts', '父にメールを送った', '祖母に電話した'),
    (CALLS, 'timed_contacts', '父にメールを送った', '父がメールを送った'),
    (CALLS, 'timed_contacts', '電話したのは', '四回目は'),
    (CALLS, 'timed_contacts', '電話したのは', '三通目は'),
    (CALLS, 'timed_contacts', '電話したのは', '兄が電話したのは'),
    (CALLS, 'timed_contacts', '電話したのは', 'メールを送ったのは'),
    (CALLS, 'timed_contacts', '電話したのは', '電話したのはたぶん'),
    (CALLS, 'timed_contacts', '電話したのは', '実際は電話していない。電話したのは'),
    (CALLS, 'timed_contacts', 'からだ。', 'からかもしれない。'),
    (SCRIPTS, 'repeated_review', '会場の案内', '演劇の台本'),
    (SCRIPTS, 'repeated_review', '会場の案内', '台本'),
    (SCRIPTS, 'repeated_review', '台本の話', '案内の話'),
    (SCRIPTS, 'repeated_review', '読み返したのは', '印刷したのは'),
    (SCRIPTS, 'repeated_review', '読み返したのは', '母が読み返したのは'),
    (SCRIPTS, 'repeated_review', '読み返したのは', '五回目は'),
    (SCRIPTS, 'repeated_review', '発音を', 'もしかして発音を'),
    (SCRIPTS, 'repeated_review', 'からだ。', 'からだ。さっきの話は訂正する。'),
])
def test_no_motive_from_an_ambiguous_reference_competing_actor_or_guess(notes, mode, old, new):
    records = [(notes[0].replace(old, new), ''), (notes[1], '')]
    entries = _recorded_pairs(records, mode)
    assert not any(e['connection'][1] in (*REVIEW_EDGES, CONTACT_EDGE) for e in entries)


@pytest.mark.parametrize('notes,mode', [(CALLS, 'timed_contacts'), (SCRIPTS, 'repeated_review')])
@pytest.mark.parametrize('state', ['missing', 'other', 'unknown', 'wish'])
def test_a_topic_alone_does_not_authorize_a_reason(notes, mode, state):
    prepared = _prepare([(s, '') for s in notes])
    material = json.loads(prepared.material_json)
    nodes = []
    for field in material['fields']:
        units = [dict(source_mode='RECORDED', unknowns=[], evidence=[dict(field=field['field'], quote=s)])
                 for s in core._semantic_qualification_spans(field['text'])]
        nodes.append(dict(node_id=f"n{field['field']}", perspective='SELF', units=units))
    if state == 'missing':
        nodes[0]['units'].pop()
    if state == 'other':
        nodes[0]['perspective'] = 'OBSERVED_INTERACTION'
    if state == 'unknown':
        nodes[0]['units'][-1]['unknowns'] = [dict(source_field=1, source_quote=notes[0].split('。')[2] + '。')]
    if state == 'wish':
        nodes[0]['units'][0]['source_mode'] = 'PERSON_WISH'
    entries = ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options(mode))
    assert not any(e['connection'] and e['connection'][1] in (*REVIEW_EDGES, CONTACT_EDGE) for e in entries)


AGAIN = (
    '午前中、私は妹に二回電話した。途中で友人にメールを送った。妹への電話の話に戻って、開演時刻を確認したかったので、また電話した。',
    '夜、私は妹に三回電話した。別件で兄にメールを送った。妹への電話の話に戻り、忘れ物を知らせたくて、もう一度電話した。',
)


def test_calling_again_is_not_evidence_of_an_extra_numbered_call():
    brief, detail, (first, second) = _views(AGAIN, contact_map, CONTACT_EDGE)
    for text in (brief, detail):
        assert '二回電話しました' in text and '三回電話しました' in text
        assert all(s not in text for s in ('三回目', '四回', '3回', '4回'))
        assert text.count('何回目の電話のことかは書かれていません') == 1
    assert 'また電話したのは、開演時刻を確認したかったから' in first['summary']
    assert 'もう一度電話したのは、忘れ物を知らせたかったから' in second['summary']
    assert '忘れ物' not in str(first) and '開演時刻' not in str(second)


@pytest.mark.parametrize('old,new', [
    ('妹への電話', '電話'), ('私は妹', '妹'), ('また電話した', 'またメールを送った'),
    ('また電話した', '兄がまた電話した'), ('また電話した', 'また電話したい'),
    ('また電話した', '友人にまた電話した'),
])
def test_returning_to_a_topic_does_not_establish_a_new_caller_or_a_future_call(old, new):
    records = [(AGAIN[0].replace(old, new), ''), (AGAIN[1], '')]
    assert not any(e['connection'][1] == CONTACT_EDGE for e in _recorded_pairs(records, 'timed_contacts'))


def test_polite_reason_is_still_an_explanation_not_another_call():
    notes = (CALLS[0].replace('からだ。', 'からです。'), CALLS[1])
    brief, detail, nodes = _views(notes, contact_map, CONTACT_EDGE)
    assert 'また電話' not in detail and '何回目' in brief
    assert '診察の時間を確認したかった' in nodes[0]['summary']
