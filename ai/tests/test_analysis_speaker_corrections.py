"""A shared phrase is not a speaker ID. A correction must identify its own line."""
import pytest

from cocolon_meaning_experience_engine.cores.analysis.quoted_speakers import comparison, speaker_choice
from test_analysis_quoted_speakers import _save, _views


CURTAIN = (
    '幕の相談で、友人が「緑がいい」と言い、「深緑がいい」と言い換え、先輩も「深緑がいい」と言った後、'
    '友人はもう一度「緑がいい」と言った。統一感を優先したかったので、私は深緑を選んだ。',
    '幕の相談で「先輩：黄色がいい。先輩：山吹色がいい。友人：山吹色がいい。先輩：黄色がいい」。'
    '明るさを優先したかったので、私は黄色を選んだ。',
)
FLOWERS = (
    '花壇の相談で「私はバラがいい」「私はユリがいい」。最初の発言は父、二つ目は母だった。'
    '訂正、最初の発言は父ではなく姉だった。香りを楽しみたかったので、私はバラを選んだ。',
    '花壇の相談で「私はバラがいい」「私はユリがいい」。最初の発言は父、二つ目は母だった。'
    '訂正、二つ目の発言は母ではなく姉だった。白を優先したかったので、私はユリを選んだ。',
)


def test_two_people_may_use_the_same_words_during_a_rephrasing():
    brief, detail, (a, b) = _views(CURTAIN)
    assert '友人は「緑がいい」と言い、次に「深緑がいい」と言い換えました。先輩も「深緑がいい」と話しました。' in brief
    assert '最後に友人がもう一度「緑がいい」と言いました。' in brief
    for body in (detail, a['summary']):
        assert '友人が最初と最後に言ったのは「緑がいい」です。' in body
        assert '友人が「深緑がいい」と言い換えました。続いて、先輩も「深緑がいい」と話しました。' in body
        assert '自分が深緑を選んだのは、統一感を優先したかったからです。' in body
    assert '先輩が「山吹色がいい」と話しました。続いて、友人も「山吹色がいい」と話しました。' in b['summary']
    assert '言い換え' not in b['summary'] and '統一感' not in str(b) and '明るさ' not in str(a)


def test_only_the_corrected_speaker_is_named_outside_the_original_entry():
    brief, detail, (a, b) = _views(FLOWERS)
    assert a['title'] == '姉・母との会話／自分はバラを選んだ'
    assert b['title'] == '父・姉との会話／自分はユリを選んだ'
    for body in (brief, detail, a['summary']):
        assert '一つ目の発言「私はバラがいい」は、姉のものと訂正されています。母は「私はユリがいい」と話しました。' in body
    for body in (brief, detail, b['summary']):
        assert '父は「私はバラがいい」と話しました。二つ目の発言「私はユリがいい」は、姉のものと訂正されています。' in body
    assert '父' not in a['summary'] and '母' not in b['summary']
    assert '香りを楽しみたかった' in a['summary'] and '白を優先したかった' in b['summary']


def test_interrupting_before_rephrasing_and_correcting_a_unique_quoted_line():
    pair = (
        '昼食の相談で、先輩が「パンがいい」と言い、後輩も「パンがいい」と言った後、先輩が「サンドイッチがいい」と'
        '言い換え、最後に「パンがいい」と言った。私はパンを選んだ。',
        '昼食の相談で「私はパンがいい」と姉が言った。「私はカレーがいい」と妹が言った。私はおにぎりを選んだ。'
        '訂正、「私はパンがいい」と言ったのは姉ではなく兄だった。')
    brief, detail, (a, b) = _views(pair)
    assert '後輩も「パンがいい」と話しました。続いて、先輩が「サンドイッチがいい」と言い換えました。' in detail
    assert '兄・妹との会話／自分はおにぎりを選んだ' in b['title'] and '姉' not in b['summary']
    assert '選んだ理由は書かれていません' in a['summary']


def _read(note, cites=None):
    field = dict(field=1, source_role='ORIGINAL_INPUT', text=note)
    return speaker_choice(1, {'memo': (field, note)}, {1: [('RECORDED', s) for s in cites or [note]]})


@pytest.mark.parametrize('note, old, changed', [
    (CURTAIN[0], '友人はもう一度', '先輩はもう一度'),
    (CURTAIN[0], '友人はもう一度', 'もう一度'),
    (CURTAIN[0], '先輩も', '誰かが'),
    (CURTAIN[0], 'もう一度「緑', 'もう一度「黄緑'),
    (FLOWERS[0], '父ではなく', '母ではなく'),
    (FLOWERS[0], '最初の発言は父では', '三つ目の発言は父では'),
    (FLOWERS[0], '父ではなく姉だった', '父ではなく姉だったらしい'),
    (FLOWERS[0], '父ではなく姉だった', '父ではなく私だった'),
    (FLOWERS[0], '最初の発言は父、', ''),
    (FLOWERS[0], '姉だった。', '姉だった。訂正。最初の発言は兄だった。'),
    (FLOWERS[0], '姉だった。', '姉だった。訂正、私はユリを選んだ。'),
])
def test_never_assign_by_proximity_or_a_conflicting_correction(note, old, changed):
    assert _read(note) and not _read(note.replace(old, changed))


def test_identical_utterances_require_a_position_and_evidence_for_the_correction():
    note = FLOWERS[0].replace('私はユリがいい', '私はバラがいい')
    assert _read(note)
    assert not _read(note.replace('最初の発言は父では', '「私はバラがいい」は父では'))
    cites = [s + '。' for s in note.split('。') if s]
    assert _read(note, cites)
    for i in range(len(cites)):
        assert not _read(note, cites[:i] + cites[i + 1:])


def test_saved_older_four_line_maps_keep_their_premium_details():
    from analysis_cumulative_service import map_projection_for_plan
    pair = (CURTAIN[1], CURTAIN[1].replace('先輩', '姉').replace('黄色を選んだ', '山吹色を選んだ'))
    saved = _save([(n, '') for n in pair], reading='quoted_speakers')
    old = comparison(pair, previous=True)
    axis = saved['overview']['primary_structures'][0]
    axis['description'] = old['description']
    graph, body = map_projection_for_plan(saved, 'premium')
    assert old['detail'] in body and all(n['context'] for n in graph['nodes'])
    axis['description'] = old['description'].replace('友人は', '弟は')
    graph, _ = map_projection_for_plan(saved, 'premium')
    assert not any(n['context'] for n in graph['nodes'])


def test_interruption_requires_the_person_to_be_named_after_a_sentence_break():
    note = CURTAIN[0].replace('言い換え、', '言い換えた。').replace('言った後、', '言った。')
    assert _read(note) and not _read(note.replace('友人はもう一度', 'もう一度'))


def test_a_meal_name_does_not_enable_arbitrary_clauses():
    note = '昼食の相談で「兄：麺がいい。妹：肉がいい」。訂正。最初の発言は兄ではなく姉。私は焼き魚を選んだ。'
    assert _read(note) and _read(note.replace('焼き魚', 'お弁当'))
    assert not _read(note.replace('昼食', '進路')) and not _read(note.replace('焼き魚', '妹が食べたもの'))


def test_sign_names_keep_their_exact_spelling_and_speakers_in_both_plans():
    notes = (
        '入口の相談で「先輩：案内板がいい。先輩：看板がいい。後輩：看板がいい。先輩：案内板がいい」。'
        '視界を確保したかったので、私は横断幕を選んだ。',
        '入口の相談で「私は看板がいい」「私は案内板がいい」。発言者は順に後輩、先輩だった。'
        '訂正、最初の発言は後輩ではなく同僚だった。予算を守りたかったので、私は垂れ幕を選んだ。')
    brief, detail, (a, b) = _views(notes)
    assert '自分は横断幕を選びました。' in brief and '自分は垂れ幕を選びました。' in brief
    assert '自分が垂れ幕を選んだのは、予算を守りたかったからです。' in detail
    assert a['title'] == '先輩・後輩との会話／自分は横断幕を選んだ'
    assert b['title'] == '同僚・先輩との会話／自分は垂れ幕を選んだ'
    assert '後輩' not in b['summary'] and '垂れ幕' not in str(a) and '横断幕' not in str(b)


def test_sign_choices_must_be_nouns_in_the_same_topic_and_in_the_writers_voice():
    note = '掲示の相談で「兄：看板がいい。妹：旗がいい」。私は立て看板を選んだ。'
    for name in ('立て看板', '垂れ幕', '懸け幕', 'のぼり旗', 'のぼり', '吊り看板', 'のれん'):
        assert _read(note.replace('立て看板', name))
    for change in ('私は兄が作った垂れ幕', '私は迷い、妹が垂れ幕', '兄は垂れ幕', '私はのぼりを見た後に垂れ幕'):
        assert not _read(note.replace('私は立て看板', change))
    assert not _read(note.replace('掲示', '昼食'))


LIGHTS = (
    '照明の相談で、兄は「白がいい」と言い、「昼白色がいい」と言い換えた。妹も「白がいい」と言った。'
    '最後に兄はもう一度「白がいい」と言った。明るさを優先したかったので、私は白を選んだ。',
    '照明の相談で、妹は「白がいい」と言い、「昼光色がいい」と言い換えた。兄も「昼光色がいい」と言った。'
    '最後に妹はもう一度「白がいい」と言った。目を休めたかったので、私は電球色を選んだ。',
)
BREAD = (
    'パンの相談で「私はクロワッサンがいい」「私は食パンがいい」。最初の発言は母、二つ目は父だった。'
    '訂正、最初の発言は母ではなく姉だった。二つ目は父ではなく弟だった。時間を節約したかったので、私は食パンを選んだ。',
    'パンの相談で「私はクロワッサンがいい」「私は食パンがいい」。発言者は順に姉、母だった。'
    '訂正、最初の発言は姉ではなく父だった。再訂正、最初の発言は父ではなく兄だった。'
    '香りを楽しみたかったので、私はクロワッサンを選んだ。',
)


def test_the_other_speaker_may_repeat_either_the_initial_or_the_revised_phrase():
    brief, detail, (a, b) = _views(LIGHTS)
    assert '妹も「白がいい」と話しました。最後に兄がもう一度「白がいい」と言いました。' in brief
    assert '兄も「昼光色がいい」と話しました。最後に妹がもう一度「白がいい」と言いました。' in brief
    assert '兄が「昼白色がいい」と言い換えました。続いて、妹も「白がいい」と話しました。' in a['summary']
    assert '妹が「昼光色がいい」と言い換えました。続いて、兄も「昼光色がいい」と話しました。' in b['summary']
    assert '自分が電球色を選んだのは、目を休めたかったからです。' in detail


def test_two_corrected_speakers_and_two_revisions_of_one_speaker_are_distinct():
    brief, detail, (a, b) = _views(BREAD)
    assert a['title'] == '姉・弟との会話／自分は食パンを選んだ'
    assert b['title'] == '兄・母との会話／自分はクロワッサンを選んだ'
    for text in (brief, detail, a['summary']):
        assert '「私はクロワッサンがいい」と話したのは姉、「私は食パンがいい」と話したのは弟です。' in text
    for text in (brief, detail, b['summary']):
        assert '二度の訂正を経て、兄のものと記されています。母は「私は食パンがいい」と話しました。' in text
    assert '父' not in brief + detail and '姉' not in b['summary']
    assert '相談で出た希望は同じでも、自分が選んだものとその理由は違いました。' in detail
    assert '時間を節約' not in str(b) and '香りを楽しみ' not in str(a)


def test_numbers_disambiguate_identical_quotes_even_with_two_corrections_in_one_sentence():
    note = BREAD[0].replace('私は食パンがいい', '私はクロワッサンがいい').replace('姉だった。二つ目', '姉、二つ目')
    brief, detail, (a, _) = _views((note, BREAD[1]))
    for text in (brief, detail, a['summary']):
        assert '「私はクロワッサンがいい」と話したのは一度目が姉、二度目が弟です。' in text
    assert not _read(note.replace('二つ目は父ではなく', '「私はクロワッサンがいい」は父ではなく'))


@pytest.mark.parametrize('i, old, new', [
    (0, '二つ目は父ではなく', '二つ目は姉ではなく'),
    (0, '二つ目は父ではなく', '三つ目は父ではなく'),
    (0, '二つ目は父ではなく', '再訂正、二つ目は父ではなく'),
    (0, '弟だった。', '弟かもしれない。'),
    (1, '再訂正、最初の発言は父ではなく', '再訂正、最初の発言は姉ではなく'),
    (1, '再訂正、最初の発言は父ではなく', '再訂正、最初の発言は'),
    (1, '再訂正、最初の発言は父ではなく', '再訂正、最初の発言は母ではなく'),
    (1, '兄だった。', '私だった。'),
    (1, '兄だった。', '兄だった、'),
])
def test_a_broken_chain_cannot_overwrite_the_speaker(i, old, new):
    assert _read(BREAD[i]) and not _read(BREAD[i].replace(old, new))


@pytest.mark.parametrize('topic', ['飾り', '装飾'])
def test_corrected_speakers_must_still_match_the_recorded_number_of_people(topic):
    note = f'{topic}の相談で「父：花がいい。母：旗がいい」と二人が話した。訂正、最初の発言は父ではなく姉だった。私は旗を選んだ。'
    assert _read(note)
    assert not _read(note.replace('姉だった', '母だった'))


def test_every_link_in_a_speaker_change_needs_its_own_evidence():
    for note in BREAD:
        citations = [s + '。' for s in note.split('。') if s]
        assert _read(note, citations)
        for i in range(len(citations)):
            assert not _read(note, citations[:i] + citations[i + 1:])


def test_split_fields_still_require_both_complete_sources_from_the_same_record():
    memo, action, _ = BREAD[0].rsplit('。', 2)
    memo, action = memo + '。', action + '。'
    fields = {k: (dict(field=n, record=1, source_role='ORIGINAL_INPUT', text=value), value)
              for n, (k, value) in enumerate([('memo', memo), ('memo_action', action)], 1)}
    evidence = {1: [('RECORDED', memo)], 2: [('RECORDED', action)]}
    choice = speaker_choice(1, fields, evidence)
    assert choice.roots == (dict(field=1, quote=memo), dict(field=2, quote=action))
    for missing in (1, 2):
        assert not speaker_choice(1, fields, {missing: evidence[missing]})
    for mode in ('PERSON_WISH', 'DECIDED_PLAN', None):
        assert not speaker_choice(1, fields, {1: evidence[1], 2: [(mode, action)]})
    assert not speaker_choice(1, fields, {1: evidence[1], 2: [('RECORDED', '私は食パンを選んだ。')]})
    for change in (dict(record=2), dict(source_role='USER_DEEP_INSIGHT_ANSWER'), dict(fragment_is_complete_field=False)):
        modified = dict(fields, memo_action=(dict(fields['memo_action'][0], **change), action))
        assert not speaker_choice(1, modified, evidence)


def test_only_fully_cited_multiple_changes_get_the_extra_node_instruction():
    from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
    from test_analysis_named_contacts import _prepare
    from test_analysis_occurrence_v17_record_owners import packet

    for pair, complete in ((BREAD, True), (BREAD, False), (FLOWERS, True), (LIGHTS, True)):
        prepared = _prepare([(s, '') for s in pair])
        citations = []
        for i, text in enumerate(pair, 1):
            spans = core._semantic_qualification_spans(text)
            entries = [(i, s) for s in spans if complete or s != spans[-1]]
            citations.append([entries[j:j + 4] for j in range(0, len(entries), 4)])
        plan = core.admit_semantic_node_local_v4_plan_response(prepared, packet(prepared, citations))
        usual = core.semantic_node_local_v4_messages(prepared, 'NODES', plan=plan, correction_plan=False)
        current = core.semantic_node_local_v4_messages(prepared, 'NODES', plan=plan)
        assert usual[1] == current[1]
        if pair == BREAD and complete:
            assert '発言も選択もRECORDED' in current[0]['content'] and current[0]['content'].startswith(usual[0]['content'])
        else:
            assert current == usual


@pytest.mark.parametrize('retry', [False, True])
def test_saved_node_receipts_keep_their_exact_binding_after_the_guidance_change(monkeypatch, retry):
    from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
    from test_analysis_consultation_turns import receipt

    def earlier(phase, messages, raw):
        if phase == 'NODES':
            system, user = messages
            prefix, separator, _ = system['content'].partition(' 今回の会話では、')
            assert separator
            messages = [dict(system, content=prefix), user]
            if retry:
                messages = core.semantic_node_local_v4_nodes_retry_messages(messages)
        return receipt(phase, messages, raw)

    monkeypatch.setattr('test_analysis_consultation_turns.receipt', earlier)
    _views(BREAD)


@pytest.mark.parametrize('notes', [LIGHTS, BREAD])
def test_a_separate_action_field_preserves_the_same_map_and_both_sources(notes):
    from analysis_cumulative_service import map_projection_for_plan

    records = []
    for note in notes:
        memo, action, _ = note.rsplit('。', 2)
        records.append((memo + '。', action + '。'))
    split = _save(records, reading='quoted_speakers')
    together = _save([(note, '') for note in notes], reading='quoted_speakers')
    for tier in ('plus', 'premium'):
        graph, body = map_projection_for_plan(split, tier)
        whole, expected = map_projection_for_plan(together, tier)
        assert body == expected and graph['edges'] == whole['edges']
        assert [node['explanation'] for node in graph['nodes']] == list(notes)
        # The badge counts records. Both fields come from the same entry.
        assert all(node['evidence_badge_count'] == 1 for node in graph['nodes'])


def test_compare_the_same_choice_for_distinct_reasons_and_the_reverse():
    note = LIGHTS[1].replace('電球色を選んだ', '白を選んだ')
    assert 'どちらも白を選んだ記録ですが、理由はそれぞれ違います。' in comparison((LIGHTS[0], note))['detail']
    note = LIGHTS[1].replace('目を休めたかった', '明るさを優先したかった')
    assert 'どちらも明るさを優先したかったという理由で、違う選択をしています。' in comparison((LIGHTS[0], note))['detail']
    note = LIGHTS[1].replace('目を休めたかったので、', '')
    assert '違う選択' not in comparison((LIGHTS[0], note))['detail']


def test_a_second_correction_can_follow_the_choice_without_changing_its_reason():
    start, correction, choice, _ = BREAD[1].rsplit('。', 3)
    note = '。'.join((start, choice, correction, ''))
    assert _read(note)
    assert comparison((BREAD[0], note)) == comparison(BREAD)
    assert not _read(note.replace('父ではなく兄', '姉ではなく兄'))
    assert not _read(note.replace('再訂正', choice + '。再訂正'))
    reversed_pair = comparison(tuple(reversed(BREAD)))
    assert '別の記録では、訂正後の記録では' not in reversed_pair['detail']
    assert reversed_pair['contexts'][1][1].startswith('訂正後の記録では、')
