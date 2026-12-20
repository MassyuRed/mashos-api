"""A numbered reason belongs only to the action that the author identified."""
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates
from cocolon_meaning_experience_engine.cores.analysis.timed_contacts import CONTACT_EDGE, review_numbered_contacts
from test_analysis_named_contacts import _prepare
from test_analysis_ordinary_structures import _recorded_pairs
from test_analysis_timed_contacts import _save


CALLS = (
    '朝、先輩に三回電話した。三回目は、倉庫の場所を伝えたかったからだ。一回目は、工具の数を確認したかったからだ。',
    '朝、先輩に電話した。朝、先輩に電話したのは、作業の進み具合を聞きたかったからだ。',
)
EMAILS = (
    '夕方、友人に4通メールを送った。2通目は、会場の写真を見せたかったからだ。',
    '夕方、友人に3通メールを送った。3通目は、座席の番号を伝えたかったからだ。',
)
ITEMS = (
    '夜、弟に招待状をメールで送った。夜、弟に座席表をメールで送った。夜、弟に楽譜をメールで送った。'
    '夜、弟に座席表をメールで送ったのは、席の場所を伝えたかったからだ。',
    '夜、弟に写真をメールで送った。夜、弟に写真をメールで送ったのは、会場を見せたかったからだ。',
)
ORDERED = (
    '朝、先輩に1回目の電話をかけた。朝、先輩に2回目の電話をかけた。朝、先輩に3回目の電話をかけた。'
    '朝、先輩に2回目の電話をかけたのは、部品の数を確認したかったからだ。',
    CALLS[1],
)


def _views(notes):
    saved = _save([(s, '') for s in notes])
    free, opening = map_projection_for_plan(saved, 'free')
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert brief.startswith(opening)
    assert all(not n['context'] and n['explanation'] == n['title'] for n in free['nodes'])
    assert all(n['summary'] == n['title'] and not n['context'] for n in plus['nodes'])
    assert all(n['summary'] == n['context'][1] + '。' and n['summary'] != n['title'] for n in premium['nodes'])
    assert [n['title'] for n in plus['nodes']] == [n['title'] for n in premium['nodes']]
    assert len(set(n['title'] for n in premium['nodes'])) == 2
    assert plus['edges'] == premium['edges'] and premium['edges'][0]['label'] == CONTACT_EDGE
    assert map_projection_for_plan(json.loads(json.dumps(saved)), 'premium') == (premium, detail)
    assert map_projection_for_plan(json.loads(json.dumps(saved)), 'plus') == (plus, brief)
    return brief, detail, premium['nodes']


def test_third_then_first_does_not_supply_a_reason_for_the_second_call():
    brief, detail, nodes = _views(CALLS)
    assert '朝、先輩に三回電話しました。' in brief
    assert '一回目は工具の数を確認したかったからです。' in brief
    assert '三回目は倉庫の場所を伝えたかったからです。' in brief
    assert '一回目に電話したのは、工具の数を確認したかったからです。' in detail
    assert '三回目に電話したのは、倉庫の場所を伝えたかったからです。' in detail
    assert nodes[0]['title'] == '朝、先輩に三回電話した（一回目・三回目の理由）'
    for text in (brief, detail, nodes[0]['context'][1]):
        assert '二回目の理由は書かれていません' in text
    assert '作業の進み具合' not in str(nodes[0]) and '工具' not in str(nodes[1])


def test_three_calls_with_no_third_explanation_is_distinct_from_an_unverified_count():
    notes = (CALLS[0].replace('三回目', '二回目'), CALLS[1])
    brief, detail, nodes = _views(notes)
    assert '三回目の理由は書かれていません' in brief and '二回目に電話したのは、倉庫' in detail
    assert '一回目・二回目の理由' in nodes[0]['title']


def test_each_record_has_its_own_ordinal_scope_and_only_one_reason():
    brief, detail, nodes = _views(EMAILS)
    assert '4通メールを送りました。2通目は会場の写真を見せたかったからです。' in brief
    assert '別の記録では、夕方に友人へ3通メールを送りました。3通目は座席の番号を伝えたかったからです。' in brief
    assert '2通目を送ったのは、会場の写真を見せたかったからです。' in detail
    assert '3通目を送ったのは、座席の番号を伝えたかったからです。' in detail
    assert '座席' not in str(nodes[0]) and '写真' not in str(nodes[1])
    for text in (brief, detail):
        assert text.count('ほかのメールの理由は書かれていません') == 1
        assert text.endswith('どちらの記録にも、ほかのメールの理由は書かれていません。')
    assert all('ほかのメールの理由は書かれていません' in n['context'][1] for n in nodes)


def test_different_gaps_stay_in_their_respective_records():
    notes = (EMAILS[0], EMAILS[1] + '1通目は、時間を確認したかったからだ。')
    brief, detail, nodes = _views(notes)
    for text in (brief, detail):
        before, after = text.split('別の記録では、')
        assert 'ほかのメールの理由は書かれていません' in before and '2通目の理由' not in before
        assert '2通目の理由は書かれていません' in after and 'ほかのメールの理由' not in after
    assert '2通目の理由は書かれていません' in nodes[1]['context'][1]


def test_separate_complete_actions_keep_even_the_unexplained_items():
    brief, detail, nodes = _views(ITEMS)
    assert '招待状、座席表、楽譜' in nodes[0]['title']
    assert '座席表を送ったのは、席の場所を伝えたかったからです。' in brief
    assert '招待状と楽譜を送った理由は書かれていません' in detail
    assert '写真' not in str(nodes[0]) and '座席表' not in str(nodes[1])


def test_numbered_calls_with_a_single_explanation_keep_the_whole_count():
    brief, detail, nodes = _views(ORDERED)
    assert '3回電話しました。2回目は部品の数を確認したかったからです。' in brief
    assert '2回目に電話したのは、部品の数を確認したかったからです。' in detail
    assert 'ほかの電話の理由は書かれていません' in nodes[0]['context'][1]


@pytest.mark.parametrize('before,after', [
    ('三回電話した', '何度か電話した'), ('三回電話した', '三回電話したい'),
    ('三回電話した', '三回電話する予定だ'), ('三回電話した', '三通電話した'),
    ('先輩に三回', '父が先輩に三回'), ('三回目は', '四回目は'), ('三回目は', '１度目は'),
    ('三回目は', 'ある時は'), ('三回目は', '三通目は'), ('一回目は', '最後は'),
    ('工具', '妹が工具'), ('倉庫', 'たぶん倉庫'), ('倉庫', '弟が倉庫'),
    ('三回目は', '後輩に電話した。三回目は'), ('からだ。一回目は', 'からだ。実際は電話していません。一回目は'),
    ('一回目は', '理由を訂正した。一回目は'), ('一回目は', '「一回目は'),
])
def test_no_swapped_actor_invented_position_or_retraction(before, after):
    entries = _recorded_pairs(((CALLS[0].replace(before, after), ''), (CALLS[1], '')), 'timed_contacts')
    assert not any(e['connection'][1] == CONTACT_EDGE for e in entries)


def test_review_preview_does_not_authorize_an_open_qualification_or_mutate_the_receipt():
    prep = _prepare([(s, '') for s in CALLS])
    material = json.loads(prep.material_json)
    nodes = []
    for field in material['fields']:
        quote = field['text'].split('一回目は')[0]
        root = dict(field=field['field'], quote=quote)
        unknown = dict(source_field=field['field'], source_quote=quote)
        unit = dict(source_mode='RECORDED', unknowns=[unknown], evidence=[root])
        nodes.append(dict(node_id=f"n{field['field']}", perspective='SELF', units=[unit]))

    def eligible(candidate):
        entries = ordinary_structure_candidates(prep, material, candidate, **core._ordinary_reading_options('timed_contacts'))
        return any(e['connection'] and e['connection'][1] == CONTACT_EDGE for e in entries)
    assert eligible(review_numbered_contacts(material['fields'], nodes))
    assert not eligible(nodes)
    assert nodes[0]['units'][0]['unknowns']
    nodes[0]['units'][0]['source_mode'] = 'PERSON_WISH'
    assert not eligible(review_numbered_contacts(material['fields'], nodes))
