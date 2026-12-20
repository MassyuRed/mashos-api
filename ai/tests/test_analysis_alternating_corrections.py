"""An intervening correction to another choice cannot replace the current value or reason."""
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.cores.analysis.scoped_corrections import ALTERNATING_EDGE, comparison
from test_analysis_consultation_turns import _save
from test_analysis_named_contacts import _prepare
from test_analysis_scoped_corrections import _select


_ROOM = ('私は陶芸教室の会場を工房に決めた。開始時刻は十時に決めた。'
         '会場を訂正、研修室に決めた。開始時刻を訂正、十一時に決めた。'
         '会場を再訂正、水道があるので、実習室に決めた。開始時刻を再訂正、全員が集まれるので、午後一時に決めた。')
_HOUR = ('私は陶芸教室の開始時刻を午後二時に決めた。会場は実習室に決めた。'
         '開始時刻を訂正、正午に決めた。会場を訂正、講堂に決めた。'
         '開始時刻を再訂正、準備が間に合うので、午後二時に決めた。会場を再訂正、窯が使えるので、工房に決めた。')
_NOTES = ((_ROOM, ''), (_HOUR, ''))
_PIER = ('私は灯台見学の集合場所を桟橋に決めた。集合時刻は七時にした。集合場所を訂正、港にした。集合時刻を訂正、八時にした。'
         '集合場所を再訂正、屋根があるので、待合室に決めた。集合時刻を再訂正、全員が集まれるので、九時に決めた。')
_STATION = ('私は灯台見学の集合時刻を九時に決めた。集合場所は駅前にした。集合時刻を訂正、十時にした。集合場所を訂正、広場にした。'
            '集合時刻を再訂正、混雑を避けられるので、七時に決めた。集合場所を再訂正、目印があるので、時計台に決めた。')


def test_each_record_gets_its_own_full_reading_and_previous_receipts_still_open(monkeypatch):
    notes = ((_PIER, ''), (_STATION, ''))
    prepared = _prepare(notes)
    current = core.semantic_node_local_v4_wire_messages(prepared)
    old = core.semantic_node_local_v4_messages(prepared, correction_plan=False)
    assert current[1] == old[1]
    extra = current[0]['content'].removeprefix(old[0]['content'])
    nodes = json.loads(extra[extra.index('['):])
    assert len(nodes) == 2
    for i, node in enumerate(nodes, 1):
        assert node['node_id'] == f'n{i}'
        assert [len(unit['evidence']) for unit in node['units']] == [4, 2]
        assert {item['field'] for unit in node['units'] for item in unit['evidence']} == {i}
    original = core.semantic_node_local_v4_wire_messages

    def previous_plan(source, phase, **options):
        if phase == 'PLAN':
            return core.semantic_node_local_v4_messages(source, phase, correction_plan=False, **options)
        return original(source, phase, **options)

    saved = _save(notes, reading='scoped_corrections')
    monkeypatch.setattr(core, 'semantic_node_local_v4_wire_messages', previous_plan)
    previous = _save(notes, reading='scoped_corrections')
    for tier in ('plus', 'premium'):
        graph, body = map_projection_for_plan(previous, tier)
        current_graph, current_body = map_projection_for_plan(saved, tier)
        assert body == current_body
        assert graph['nodes'] == current_graph['nodes'] and graph['edges'] == current_graph['edges']


def test_a_long_pair_preserves_each_revision_but_only_gives_the_current_reasons():
    first = _PIER + '集合場所を再々訂正、雨を避けられるので、展示室に決めた。集合時刻を再々訂正、始発で行けるので、午前八時半に決めた。'
    second = _STATION + '集合時刻を再々訂正、時間に余裕があるので、午前九時半に決めた。集合場所を再々訂正、ベンチがあるので、船着場に決めた。'
    saved = _save(((first, ''), (second, '')), reading='scoped_corrections')
    for tier in ('plus', 'premium'):
        graph, body = map_projection_for_plan(json.loads(json.dumps(saved)), tier)
        assert [n['explanation'] for n in graph['nodes']] == [first, second]
        assert graph['edges'][0]['label'] == ALTERNATING_EDGE
        assert '集合場所の記載は「桟橋」、「港」、「待合室」、「展示室」の順です。' in body
        assert '集合時刻の記載は「九時」、「十時」、「七時」、「午前九時半」の順です。' in body
        assert not any(s in body for s in ('屋根', '全員', '混雑', '目印'))
        assert all(s in body for s in ('雨を避けられる', '始発で行ける', '時間に余裕がある', 'ベンチがある'))
        if tier == 'premium':
            assert '集合場所を展示室に決めたのは、雨を避けられるから' in graph['nodes'][0]['summary']
            assert '集合時刻を午前九時半に決めたのは、時間に余裕があるから' in graph['nodes'][1]['summary']


def test_large_initial_and_final_names_never_truncate_a_graph_label():
    first = _PIER.replace('桟橋', '中央連絡通路北側案内所').replace('待合室', '中央連絡通路南側案内所')
    first = first.replace('七時', '午前七時三十分').replace('九時', '午前九時十五分')
    result = comparison([first, _STATION])
    assert result['labels'][0] == '集合場所は中央連絡通路南側案内所／集合時刻は午前九時十五分'
    assert '中央連絡通路北側案内所' in result['description']


def test_the_saved_graph_keeps_the_order_and_separate_reasons_even_if_a_value_returns():
    saved = _save(_NOTES, reading='scoped_corrections')
    free, opening = map_projection_for_plan(saved, 'free')
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert '陶芸教室の会場と開始時刻' in opening and '交互に訂正' in opening
    assert brief.startswith(opening) and detail.startswith(opening) and '水道がある' not in opening
    assert not any(n['context'] for n in free['nodes'] + plus['nodes'])
    assert plus['edges'] == premium['edges'] and plus['edges'][0]['label'] == ALTERNATING_EDGE
    assert [n['title'] for n in plus['nodes']] == [n['title'] for n in premium['nodes']] == [
        '会場は工房から実習室へ／開始時刻は十時から午後一時へ', '開始時刻は当初の午後二時に訂正／会場は実習室から工房へ']
    assert [n['explanation'] for n in premium['nodes']] == [_ROOM, _HOUR]
    for text in (brief, detail):
        assert '会場を研修室に、開始時刻を十一時に訂正しました。その後、会場を実習室に、開始時刻を午後一時に' in text
        assert '開始時刻を正午に、会場を講堂に訂正しました。その後、開始時刻を午後二時に、会場を工房に' in text
        assert '決め直し' not in text
    assert '水道があるので、会場は実習室に決めました。全員が集まれるので、開始時刻は午後一時に決めました。' in brief
    assert '準備が間に合うので、開始時刻は午後二時に決めました。窯が使えるので、会場は工房に決めました。' in brief
    assert [n['context'] for n in premium['nodes']] == [
        ['記録にある理由', '会場を実習室に決めたのは、水道があるから。開始時刻を午後一時に決めたのは、全員が集まれるから'],
        ['記録にある理由', '開始時刻を午後二時に決めたのは、準備が間に合うから。会場を工房に決めたのは、窯が使えるから']]
    for node in premium['nodes']:
        assert node['summary'] == node['context'][1] + '。'
        assert all(reason + 'です。' in detail for reason in node['context'][1].split('。'))
    reread = json.loads(json.dumps(saved))
    assert map_projection_for_plan(reread, 'plus') == (plus, brief)
    assert map_projection_for_plan(reread, 'premium') == (premium, detail)
    reread['nodes'][0]['explanation'] = _ROOM.replace('十一時', '十二時')
    assert map_projection_for_plan(reread, 'premium') == map_projection_for_plan(reread, 'plus')


def test_an_explained_answer_retains_its_own_full_source():
    earlier = _ROOM.replace('水道があるので、', '')
    saved = _save(((earlier, ''), *_NOTES), reading='scoped_corrections')
    graph, detail = map_projection_for_plan(saved, 'premium')
    assert [n['explanation'] for n in graph['nodes']] == [_ROOM, _HOUR]
    assert '実習室に決めたのは、水道があるからです' in detail


def test_a_further_correction_supersedes_only_its_own_reason_and_checks_the_per_item_count():
    one = _ROOM + '会場を再々訂正、講習室に決めた。'
    r = comparison([one, _HOUR])
    assert '水道' not in str(r)
    assert r['contexts'][0] == ['記録にある理由', '開始時刻を午後一時に決めたのは、全員が集まれるから']
    assert '会場は工房から講習室へ' in r['labels'][0]
    three = one + '開始時刻を再々訂正。正午に決めた。'
    r = comparison([three, _HOUR])
    assert '水道' not in str(r) and '全員' not in str(r)
    assert r['contexts'][0][0] == '訂正の経緯'
    assert '会場を講習室に、開始時刻を正午に' in r['detail']


@pytest.mark.parametrize('role', ['ORIGINAL_INPUT', 'USER_DEEP_INSIGHT_ANSWER'])
def test_all_initial_intervening_and_final_decisions_must_be_in_the_same_evidence(role):
    sentences = [s + '。' for s in _ROOM.split('。')[:-1]]
    assert _select(_ROOM, sentences, role=role)
    for i in range(len(sentences)):
        assert not _select(_ROOM, sentences[:i] + sentences[i+1:] + [sentences[(i+1) % 6]], role=role)
    assert not _select(_ROOM, sentences, role=role, fragment=True)
    assert not _select(_ROOM, sentences, role=role, extra=[('PERSON_WISH', sentences[-1])])


@pytest.mark.parametrize('before,after', [
    ('開始時刻を訂正、', '開始時刻を再訂正、'),
    ('開始時刻を訂正、', '会場を訂正、'),
    ('会場を再訂正、', '再訂正、'),
    ('会場を再訂正、', '会場を再々訂正、'),
    ('会場を再訂正、', '別の会の会場を再訂正、'),
    ('水道があるので、', '水道があるので、母が'),
    ('実習室に決めた。', '研修室に決めた。'),
    ('実習室に決めた。', '開始時刻は九時に決めた。'),
    ('開始時刻を再訂正、', '再訂正、'),
    ('午後一時に決めた。', '午後一時に決めたい。'),
    ('午後一時に決めた。', '午後一時に決めた。実際には決めていない。'),
    ('午後一時に決めた。', '午後一時に決めた。開始時刻を再々訂正、午前九時に決めた。'),
])
def test_ambiguous_or_inconsistent_chains_are_not_resolved_by_alternation(before, after):
    assert not comparison([_ROOM.replace(before, after), _HOUR])


def test_different_correction_order_or_intermediate_values_alone_are_not_a_distinct_outcome():
    other = _ROOM.replace('研修室', '講堂').replace('十一時', '正午')
    assert not comparison([_ROOM, other])


def test_a_third_independent_choice_keeps_its_own_value_and_reason():
    a = ('私は散策会の集合場所を北門にした。集合時刻は十時にした。'
         '集合時刻を訂正、九時にした。集合場所を訂正、西門にした。'
         '始発で行けるので、移動手段は電車にした。集合時刻を再訂正、八時にした。集合場所を再訂正、東門にした。')
    b = a.replace('東門', '正門').replace('始発で行けるので、', '').replace('電車', 'バス')
    result = comparison([a, b])
    assert result['labels'][0] == '集合時刻は十時から八時へ／集合場所は北門から東門へ／移動手段は電車'
    assert result['contexts'][0] == ['記録にある理由', '移動手段を電車に決めたのは、始発で行けるから']
    assert '移動手段はバスに決めました。' in result['detail']
    other_target = b.replace('集合場所', '道具').replace('移動手段', '集合場所').replace('道具', '移動手段')
    assert not comparison([a, other_target])
