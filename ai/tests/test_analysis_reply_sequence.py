"""Map repeated changes without putting one occasion's reasons on another."""
import json

import pytest

import analysis_semantic_map as maps
from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates
from cocolon_meaning_experience_engine.cores.analysis.reply_sequence import SEQUENCE_EDGE
from test_analysis_cumulative import OWNER, source_snapshot
from test_analysis_ordinary_structures import _choices_for_view, _recorded_pairs


EVENT = '同僚から受付を頼まれた。'
CHANGES = EVENT + 'いったん断ったけど、予定が空いたので引き受けた。でも、急用が入ったので断った。'
ACCEPTED = EVENT + '時間があったので、引き受けた。'


def test_separate_sentences_reach_the_saved_map_and_both_plan_projections(monkeypatch):
    import test_analysis_merge_scoped_commitments as history

    assert not _recorded_pairs(((CHANGES, ''), (ACCEPTED, '')), 'reply_difference')
    # The leaf receives each complete memo. The compact merge menu
    # offers its individual sentences instead of a whole-memo choice.
    packet = history.packet

    def select_sentences(stage, nodes):
        return packet(stage, [[[(field, span) for field, text in unit
                                for span in core._semantic_qualification_spans(text)]
                               for unit in units] for units in nodes])

    monkeypatch.setattr(history, 'packet', select_sentences)
    saved = _choices_for_view('reply_sequence', (CHANGES, ACCEPTED))
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert '最初は断りました。その後、予定が空いたので、引き受けました。最後は急用が入ったので、断りました。' in brief
    assert 'その後、引き受けたのは、予定が空いたからです。最後に断ったのは、急用が入ったからです。' in detail
    assert '別のときに引き受けたのは、時間があったからです。' in detail
    assert [n['explanation'] for n in premium['nodes']] == [CHANGES, ACCEPTED]
    assert [n['title'] for n in plus['nodes']] == ['断ったあと、引き受けたが、最後は断った', '引き受けた']
    assert [n['context'] for n in premium['nodes']] == [['選んだ理由', '急用が入った'], ['選んだ理由', '時間があった']]
    assert all(not n['context'] for n in plus['nodes'])
    assert plus['edges'] == premium['edges']
    edge, = plus['edges']
    assert edge['label'] == SEQUENCE_EDGE and edge['explanation'] in brief
    assert map_projection_for_plan(saved, 'plus') == (plus, brief)
    saved['nodes'][0]['explanation'] = CHANGES.replace('急用', '仕事')
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


def test_split_field_same_final_answer_preserves_the_intermediate_acceptance():
    held = EVENT + '最初は返事を保留した。その後、予定が空いたので引き受けたが、急用が入ったので'
    other = EVENT + '先約があったので断った。'
    found, = _recorded_pairs(((other, ''), (held, '断った。')), 'reply_sequence')
    assert found['shared_action'] and not found['comparison']
    assert found['scenes'][1][2] == held + '、断った。'
    assert '最初は返事を保留しました。その後、予定が空いたので、引き受けました。' in found['visible']['description']
    assert 'どちらの場面でも、最後は断りました。' in found['visible']['criterion']


def test_reply_about_attending_is_never_attendance_or_an_implied_motive():
    invitation = '友人から夕食に誘われました。'
    notes = ((invitation + '最初は断りましたが、行くと答えたものの、最後は断りました。', ''),
             (invitation + '予定が空いたので、行くと返事をしました。', ''))
    found, = _recorded_pairs(notes, 'reply_sequence')
    text = found['visible']['description']
    assert '最初は断りました。その後、行くと答えました。最後は断りました。' in text
    assert text.count('予定が空いた') == 1 and '行きました' not in text


@pytest.mark.parametrize('before,after', [
    ('引き受けた', '姉が引き受けた'),
    ('引き受けた', '引き受けたかった'),
    ('引き受けた', '引き受けるつもりだった'),
    ('引き受けた', '断った'),
    ('急用が入った', '姉に急用が入った'),
    ('急用が入った', '急用が入るかもしれないと思った'),
    ('断った。', '断ったらしい。'),
    ('断った。', '断った。実際には別の話だった。'),
    ('受付', '案内係'),
])
def test_a_second_change_cannot_supply_missing_actions_or_join_different_tasks(before, after):
    notes = ((CHANGES.replace(before, after), ''), (ACCEPTED, ''))
    assert not any(entry['connection'][1] == SEQUENCE_EDGE for entry in _recorded_pairs(notes, 'reply_sequence'))


@pytest.mark.parametrize('mode', ['together', 'missing_middle', 'foreign', 'unknown', 'wish'])
def test_adjacent_sentences_may_share_a_quote_but_each_decision_needs_a_recorded_owner(mode):
    snapshot = source_snapshot(2, tier='plus')
    for row, text in zip(snapshot['members'], (CHANGES, ACCEPTED), strict=True):
        row['original'].update(memo=text, memo_action='', category=['仕事'])
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    first, middle, final = core._semantic_qualification_spans(CHANGES)
    nodes = []
    for i, (number, text) in enumerate([(1, first), (1, final if mode == 'missing_middle' else middle + final),
                                       (2, ACCEPTED)], 1):
        unit = dict(source_mode='RECORDED', unknowns=[], evidence=[dict(field=number, quote=text)])
        node = dict(node_id=f'n{i}', perspective='SELF', units=[unit])
        if i == 2:
            if mode == 'foreign':
                node['perspective'] = 'OBSERVED_INTERACTION'
            if mode == 'wish':
                unit['source_mode'] = 'PERSON_WISH'
            if mode == 'unknown':
                unit['unknowns'] = [dict(source_field=number, source_quote=text)]
        nodes.append(node)
    candidates = ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('reply_sequence'))
    assert any(c['connection'] and c['connection'][1] == SEQUENCE_EDGE for c in candidates) == (mode == 'together')


@pytest.mark.parametrize('changes,reason', [
    ('最初は引き受けたが、仕事が入ったので断った。最後は、仕事がなくなったので引き受けた。', '仕事がなくなった'),
    ('いったん引き受けたけれど、断ったものの、結局引き受けた。', ''),
])
def test_reconsidering_an_acceptance_does_not_borrow_the_other_records_explanation(changes, reason):
    from cocolon_meaning_experience_engine.cores.analysis.reply_sequence import comparison

    note = EVENT + changes
    found, = _recorded_pairs(((note, ''), (ACCEPTED, '')), 'reply_sequence')
    assert found['shared_action'] and not found['comparison']
    branches = comparison([note, ACCEPTED])
    assert branches['labels'][0] == '引き受けたあと、断ったが、最後は引き受けた'
    assert branches['contexts'][1] == ['選んだ理由', '時間があった']
    assert branches['detail'].count('時間があった') == 1
    if reason:
        assert branches['contexts'][0] == ['選んだ理由', reason]
        assert 'その後、断ったのは、仕事が入ったからです。最後に引き受けたのは、仕事がなくなったからです。' in branches['detail']
    else:
        assert branches['contexts'][0] == ['一緒に書いたこと', EVENT.rstrip('。')]
        assert '最初は引き受けました。その後、断りました。最後は引き受けました。' in branches['detail']


def test_polite_invitation_and_another_way_to_accept_do_not_imply_an_extra_reversal():
    event = '友人から夕食のお誘いがありました。'
    other = (event + '断りました。', '')
    original = event + '行くと答えたけど、断りました。その後、参加すると伝えました。'
    found, = _recorded_pairs(((original, ''), other), 'reply_sequence')
    assert found['visible']['title'] == '夕食の誘いにどう答えたか'
    assert '友人から夕食のお誘いがあったとき' in found['visible']['description']
    same = original.replace('断りました', '参加すると伝えました')
    assert not _recorded_pairs(((same, ''), other), 'reply_sequence')


def test_recorded_assent_is_not_a_statement_that_the_work_was_performed():
    note = EVENT + '一度了承したが、急用が入ったので断った。その後、急用がなくなったから了承した。'
    other = EVENT + '時間がなかったので断った。'
    found, = _recorded_pairs(((note, ''), (other, '')), 'reply_sequence')
    assert found['scenes'][0][1] == '了承したあと、断ったが、最後は了承した'
    assert '最後は急用がなくなったので、了承しました。' in found['visible']['description']
    assert '引き受けた' not in found['visible']['description']
    assert not _recorded_pairs(((note.replace('断った', '承諾した'), ''), (other, '')), 'reply_sequence')


@pytest.mark.parametrize('quote,review', [
    ('急用が入ったので断った。', 'STATED'),
    ('急用が入ったので断った。', 'OPEN'),
    ('急用が入ったので', None),
    ('断った。', None),
])
def test_last_reply_may_be_reviewed_but_only_a_resolved_whole_clause_can_support_the_map(quote, review):
    snapshot = source_snapshot(2, tier='plus')
    for row, text in zip(snapshot['members'], (CHANGES, ACCEPTED), strict=True):
        row['original'].update(memo=text, memo_action='', category=['仕事'])
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    plan, bodies = dict(nodes=[]), dict(nodes={})
    first, middle, last = core._semantic_qualification_spans(CHANGES)
    # The first unit quotes both replies together, while the second
    # quotes the beginning again. Only the last reply needs review.
    selections = (((first, middle + last), (first, first + middle)),
                  ((first, ACCEPTED.removeprefix(first), ACCEPTED),))
    for number, units in enumerate(selections, 1):
        ref = f'n{number}'
        roots = [dict(evidence=[dict(field=number, quote=part) for part in parts]) for parts in units]
        plan['nodes'].append(dict(node_id=ref, units=roots))
        bodies['nodes'][ref] = dict(node_kind='CHOICE_OUTPUT', perspective='SELF', title=first, meaning='',
            units={f'u{i}': dict(source_mode='RECORDED', fact=''.join(parts), unknowns=[])
                   for i, parts in enumerate(units, 1)})
    pending = bodies['nodes']['n1']['units']['u1']['unknowns']
    pending.append(dict(source_field=1, source_quote=quote))
    variants = dict(core.semantic_node_local_v4_ordinary_structure_variants(prepared, plan, bodies,
                    [dict(role='system', content=''), dict(role='user', content='{}')]))
    assert ('reply_sequence' in variants) == (review is not None)
    nodes = core._semantic_v4_join(plan, bodies)
    options = core._ordinary_reading_options('reply_sequence')

    def has_sequence():
        entries = ordinary_structure_candidates(prepared, material, nodes, **options)
        return any(e['connection'] and e['connection'][1] == SEQUENCE_EDGE for e in entries)

    assert not has_sequence()
    if review:
        key, = core._semantic_qualification_candidates(nodes, predicate_cues=True)
        decision = dict(status=review, source_quote=quote) if review == 'OPEN' else dict(status=review)
        core._apply_semantic_qualification_review(prepared, nodes, {key: decision})
        assert has_sequence() == (review == 'STATED')
    assert pending == [dict(source_field=1, source_quote=quote)]


SHIFT = '店長からシフトの交代を頼まれた。'
SHIFT_NOTES = (SHIFT + '最初は引き受けたけど、予定が入ったので断った。その後、予定が空いたので引き受けた。',
               SHIFT + '時間がなかったので断った。')


@pytest.mark.parametrize('selection', ['answers', 'other_task', 'missing_first', 'missing_last', 'partial',
                                       'wish', 'judgment', 'foreign', 'unknown'])
def test_only_the_original_opening_request_may_be_omitted_from_the_selected_quotes(selection):
    snapshot = source_snapshot(2, tier='plus')
    for row, text in zip(snapshot['members'], SHIFT_NOTES, strict=True):
        row['original'].update(memo=text, memo_action='', category=['仕事'])
    if selection == 'other_task':
        snapshot['members'][1]['original']['memo'] = SHIFT_NOTES[1].replace('シフトの交代', '棚卸し')
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    nodes = []
    for f in material['fields']:
        event, *replies = core._semantic_qualification_spans(f['text'])
        text = ''.join(replies)
        if f['field'] == 1:
            if selection == 'missing_first':
                text = replies[-1]
            if selection == 'missing_last':
                text = replies[0]
            if selection == 'partial':
                text = text.removeprefix('最初は引き受けたけど、')
        unit = dict(source_mode='RECORDED', unknowns=[], evidence=[dict(field=f['field'], quote=text)])
        nodes.append(dict(node_id=f"n{f['field']}", perspective='SELF', units=[unit]))
    if selection in ('wish', 'judgment', 'foreign', 'unknown'):
        review = dict(source_mode={'wish': 'PERSON_WISH', 'judgment': 'PERSON_JUDGMENT'}.get(selection, 'RECORDED'),
                      unknowns=[], evidence=[dict(field=1, quote=SHIFT)])
        if selection == 'unknown':
            review['unknowns'] = [dict(source_field=1, source_quote=SHIFT)]
        nodes.append(dict(node_id='n3', perspective='OBSERVED_INTERACTION' if selection == 'foreign' else 'SELF',
                          units=[review]))
    found = ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('reply_sequence'))
    pairs = [c for c in found if c['connection'] and c['connection'][1] == SEQUENCE_EDGE]
    if selection != 'answers':
        assert not pairs
        return
    pair, = pairs
    assert [scene[2] for scene in pair['scenes']] == list(SHIFT_NOTES)
    assert [scene[0][0]['quote'] for scene in pair['scenes']] == list(SHIFT_NOTES)
    assert pair['visible']['title'] == 'シフトの交代を頼まれたときの返事'


def test_history_merge_recovers_the_request_in_each_original_note_without_swapping_the_reasons(monkeypatch):
    import test_analysis_merge_scoped_commitments as history

    packet = history.packet

    def select_only_replies(stage, nodes):
        return packet(stage, [[[(field, span) for field, text in unit
                                for span in core._semantic_qualification_spans(text)[1:]]
                               for unit in units] for units in nodes])

    monkeypatch.setattr(history, 'packet', select_only_replies)
    saved = _choices_for_view('reply_sequence', SHIFT_NOTES)
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert '最初は引き受けました。その後、予定が入ったので、断りました。最後は予定が空いたので、引き受けました。' in brief
    assert 'その後、断ったのは、予定が入ったからです。最後に引き受けたのは、予定が空いたからです。' in detail
    assert [n['explanation'] for n in plus['nodes']] == list(SHIFT_NOTES)
    assert [n['context'] for n in premium['nodes']] == [['選んだ理由', '予定が空いた'], ['選んだ理由', '時間がなかった']]


_SWITCH = '友人から司会を頼まれた。先約があったので断った。その後、先約がなくなったので引き受けた。'
_OTHER = '友人から司会を頼まれた。時間がなかったので断った。その後、時間が空いたので引き受けた。'
_CORRECT = '引き受けた理由を「先約がなくなった」から「午前中だけでよくなった」に訂正した。'


@pytest.mark.parametrize('left,right,reason', [
    (_SWITCH, _OTHER, '先約がなくなった'),
    (_SWITCH, '友人から司会を頼まれた。時間があったので引き受けた。その後、急用ができたので断った。', '先約がなくなった'),
    (_SWITCH + _CORRECT, _OTHER, '午前中だけでよくなった'),
    (_SWITCH + _CORRECT.replace('に訂正', 'へ訂正'), _OTHER, '午前中だけでよくなった'),
    (_SWITCH + _CORRECT.replace('理由を', '理由だけを'), _OTHER, '午前中だけでよくなった'),
    (_SWITCH + '引き受けた理由は先約がなくなったからではなく、午前中だけでよくなったからだ。', _OTHER, '午前中だけでよくなった'),
    ('友人から司会を頼まれた。先約があったので一度断った。その後、午前中だけでよくなったので司会を引き受けた。',
     '友人から司会を頼まれた。時間がなかったので断った。その後、同僚と分担できることになったので司会を引き受けた。',
     '午前中だけでよくなった'),
])
def test_compare_two_explained_replies_without_requiring_a_third(monkeypatch, left, right, reason):
    import test_analysis_merge_scoped_commitments as history

    packet = history.packet

    def select_sentences(stage, nodes):
        return packet(stage, [[[(field, span) for field, text in unit
                                for span in core._semantic_qualification_spans(text)]
                               for unit in units] for units in nodes])

    monkeypatch.setattr(history, 'packet', select_sentences)
    saved = _choices_for_view('reply_sequence', (left, right))
    for tier in ('plus', 'premium'):
        view, text = map_projection_for_plan(saved, tier)
        assert '先約があった' in text and reason in text
        assert [n['explanation'] for n in view['nodes']] == [left, right]
        assert len({n['title'] for n in view['nodes']}) == 2
        if '訂正' in left or 'ではなく' in left:
            assert '先約がなくなった' not in text
            assert not _recorded_pairs(((left, ''), (right, '')), 'request_context')
        assert map_projection_for_plan(json.loads(json.dumps(saved)), tier) == (view, text)


@pytest.mark.parametrize('other', [
    _OTHER.replace('時間が空いたので', ''), _OTHER.replace('時間が空いた', '妹の時間が空いた'),
    _OTHER.replace('司会', '会計'), _OTHER.replace('引き受けた', '引き受けるか迷っている'),
    _OTHER.replace('断った', '妹が断った'), _SWITCH + _CORRECT.replace('先約がなくなった', '時間が空いた'),
    _SWITCH + _CORRECT.replace('引き受けた', '断った'), _SWITCH + _CORRECT.replace('午前中だけでよくなった', '未定'),
])
def test_unverified_or_different_replies_do_not_supply_a_second_record(other):
    found = _recorded_pairs(((_SWITCH, ''), (other, '')), 'reply_sequence')
    assert not any(item['connection'] and item['connection'][1] == SEQUENCE_EDGE for item in found)
