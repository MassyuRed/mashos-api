"""Do not transfer a corrected decision or its reason between consultations."""
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.revised_consultations import (
    REVISION_EDGE, comparison, revised_choice,
)
from test_analysis_consultation_turns import _save
from test_analysis_ordinary_structures import _recorded_pairs


_CHANGED = ('私は兄に合唱祭について相談した。私は参加すると決めた。'
            'もう一度、私は兄に合唱祭について相談した。日程が重なったので、私は参加を見送ることにした。')
_CORRECTED = ('私は兄に合唱祭について相談した。その後、私は兄に合唱祭についてもう一度相談した。'
              '「参加を見送ると決めた」と書いたのは誤りだった。仲間と歌いたかったので、私は最初から参加すると決めていた。')
_RECORDS = ((_CHANGED, ''), (_CORRECTED, ''))
_MODE = 'revised_consultations'


def test_changed_judgment_and_written_error_are_kept_apart_through_replay():
    assert not any(e['connection'][1] == REVISION_EDGE for e in _recorded_pairs(_RECORDS, 'topic_consultations'))
    saved = _save(_RECORDS, reading=_MODE)
    free, opening = map_projection_for_plan(saved, 'free')
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert brief.startswith(opening) and detail.startswith(opening)
    assert '兄に合唱祭について繰り返し相談しています' in opening
    assert '日程が重なった' not in opening
    assert '日程が重なったので、参加を見送ることにしました。' in brief
    assert '仲間と歌いたかったので、最初から参加すると決めていました。' in brief
    assert '「参加を見送る」という記述は書き間違いでした。' in detail
    assert [n['title'] for n in plus['nodes']] == [n['title'] for n in premium['nodes']] == [
        '参加すると決めた後、参加を見送ることにした', '最初から参加すると決めていた']
    assert plus['edges'] == premium['edges'] and plus['edges'][0]['label'] == REVISION_EDGE
    assert [n['explanation'] for n in plus['nodes']] == [_CHANGED, _CORRECTED]
    assert all(not n['context'] for n in free['nodes'] + plus['nodes'])
    assert [n['summary'] for n in premium['nodes']] == [
        '参加を見送ると決めたのは、日程が重なったから。', '最初から参加すると決めていたのは、仲間と歌いたかったから。']
    for n in premium['nodes']:
        assert n['context'][1] + 'です。' in detail
    reread = json.loads(json.dumps(saved))
    assert map_projection_for_plan(reread, 'plus') == (plus, brief)
    assert map_projection_for_plan(reread, 'premium') == (premium, detail)
    reread['nodes'][1]['explanation'] = _CORRECTED.replace('兄', '弟')
    assert map_projection_for_plan(reread, 'premium') == map_projection_for_plan(reread, 'plus')


def test_restatement_with_reason_keeps_its_own_source_and_replaces_no_other_facts():
    earlier = _CORRECTED.replace('仲間と歌いたかったので、', '')
    saved = _save(((earlier, ''), *_RECORDS), reading=_MODE)
    for tier in ('plus', 'premium'):
        graph, text = map_projection_for_plan(saved, tier)
        assert [n['explanation'] for n in graph['nodes']] == [_CHANGED, _CORRECTED]
        assert '日程が重なった' in text and '仲間と歌いたかった' in text


def test_bare_correction_does_not_claim_the_original_judgment_was_ever_made():
    first = ('私は先輩に展示場所について相談した。会議室を使うと決めた。'
             '先輩に展示場所についてもう一度相談した。訂正。中庭を使うと決めた。')
    second = ('私は先輩に展示場所について相談した。講堂を使うと決めた。'
              '先輩に同じ件でもう一度相談した。雨が降ったので、体育館を使うことに変更した。'
              'その後、先輩に展示場所について再び相談した。')
    pair, = _recorded_pairs(((first, ''), (second, '')), _MODE)
    assert pair['connection'][1] == REVISION_EDGE
    result = comparison([first, second])
    for key in ('description', 'detail'):
        assert '会議室' not in result[key] and '書き間違い' not in result[key]
        assert '訂正後の記録には、中庭を使うと決めたとあります。' in result[key]
        assert 'その後、先輩に同じ件でもう一度相談しました。' in result[key]
    assert not comparison([first, second.replace('変更した', 'した')])
    assert not comparison([first, second.replace('その後、先輩', 'その後、後輩')])


@pytest.mark.parametrize('index,before,after', [
    (0, '私は参加すると', '兄は参加すると'),
    (0, '私は参加すると決めた。', '兄が「参加すると決めた」と言った。'),
    (0, 'もう一度、私は兄', 'もう一度、私は姉'),
    (0, 'もう一度、私は兄に合唱祭', 'もう一度、私は兄に同窓会'),
    (0, '私は参加を見送る', '私は出演を見送る'),
    (0, '私は参加を見送る', '兄は参加を見送る'),
    (0, 'ことにした。', 'つもりだ。'),
    (0, 'ことにした。', 'ことにした。訂正。'),
    (0, 'ことにした。', 'ことにした。実際には参加した。'),
    (1, '「参加を見送ると決めた」と書いた', '「参加を見送ると決めた」と兄が書いた'),
    (1, '最初から', ''),
    (1, '誤りだった', '誤りではなかった'),
    (1, '最初から参加する', '最初から参加を見送る'),
    (1, '仲間と歌いたかったので、私は', '仲間と歌いたかったので、兄は'),
])
def test_unknown_actor_wrong_antecedent_or_unresolved_correction_is_not_recovered(index, before, after):
    notes = [_CHANGED, _CORRECTED]
    notes[index] = notes[index].replace(before, after)
    assert not comparison(notes)


@pytest.mark.parametrize('mode', ['complete', 'missing_first', 'missing_decision', 'wish', 'unknown', 'partial'])
def test_only_an_exact_repetition_can_restore_the_opening_of_an_original_memo(mode):
    field = dict(field=1, source_role='ORIGINAL_INPUT', text=_CHANGED, fragment_is_complete_field=mode != 'partial')
    statements = _CHANGED.split('。')[:-1]
    if mode == 'missing_first':
        statements.pop(0)
    if mode == 'missing_decision':
        statements.pop(1)
    origins = {1: [('RECORDED', item + '。') for item in statements]}
    if mode == 'complete':
        # The opening sentence by itself also occurs inside the repeat
        # and therefore does not uniquely identify a passage.
        origins[1] = [('RECORDED', _CHANGED)]
    if mode in ('wish', 'unknown'):
        origins[1].append(('PERSON_WISH' if mode == 'wish' else None, _CHANGED))
    assert bool(revised_choice(1, {'memo': (field, _CHANGED)}, origins)) == (mode in ('complete', 'missing_first'))
    field['source_role'] = 'USER_DEEP_INSIGHT_ANSWER'
    assert bool(revised_choice(1, {'memo': (field, _CHANGED)}, origins)) == (mode == 'complete')


def test_identical_consultation_after_the_change_needs_its_own_coverage():
    text = _CHANGED + 'もう一度、私は兄に合唱祭について相談した。'
    fields = {'memo': (dict(field=1, source_role='ORIGINAL_INPUT', text=text), text)}
    assert not revised_choice(1, fields, {1: [('RECORDED', _CHANGED)]})
    assert revised_choice(1, fields, {1: [('RECORDED', text)]})
    reading = comparison([text, _CORRECTED])
    assert 'その後、兄に同じ件でもう一度相談しました。' in reading['description']
