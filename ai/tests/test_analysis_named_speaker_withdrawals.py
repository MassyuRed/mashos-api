"""Disambiguate people sharing a role and undo only the stated speaker amendment."""
import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.quoted_speakers import comparison, speaker_choice
from test_analysis_quoted_speakers import _save, _views
from test_analysis_speaker_corrections import BREAD, _read


CLOTH = (
    '生地の相談で、同僚の田中さん「青がいい」同僚の山田さん「白がいい」。'
    '統一感を優先したかったので、私は紺を選んだ。',
    '生地の相談で、同僚の山田さん「青がいい」同僚の田中さん「緑がいい」。'
    '明るさを優先したかったので、私は白を選んだ。',
)
PAINT = (
    '絵の相談で「姉：海がいい。妹：山がいい」。訂正、最初の発言は姉ではなく兄だった。'
    'この訂正を取り消す。景色を楽しみたかったので、私は海を選んだ。',
    '絵の相談で「兄：川がいい。弟：湖がいい」。訂正、二つ目の発言は弟ではなく妹だった。'
    'この訂正を撤回する。静かさを優先したかったので、私は湖を選んだ。',
)


def test_two_colleagues_use_the_same_words_in_different_records():
    brief, detail, (a, b) = _views(CLOTH)
    assert a['title'] == '同僚の田中さん・山田さんとの会話／自分は紺を選んだ'
    assert b['title'] == '同僚の山田さん・田中さんとの会話／自分は白を選んだ'
    assert '「青がいい」と話したのは、一つ目の記録では同僚の田中さん、二つ目では同僚の山田さんです。' in detail
    assert '同僚の山田さんが「白がいい」と話しました。自分が紺を選んだのは、統一感を優先したかったからです。' in detail
    assert '同僚の田中さんが「緑がいい」と話しました。自分が白を選んだのは、明るさを優先したかったからです。' in detail
    for text in (brief, a['summary']):
        assert '同僚の田中さんは「青がいい」、同僚の山田さんは「白がいい」' in text
    for text in (brief, b['summary']):
        assert '同僚の山田さんは「青がいい」、同僚の田中さんは「緑がいい」' in text
    assert '明るさ' not in str(a) and '統一感' not in str(b)


def test_names_may_follow_the_quotes_or_be_repeated_when_someone_resumes():
    note = CLOTH[0].replace('同僚の田中さん「青がいい」同僚の山田さん「白がいい」。',
                            '「青がいい」「白がいい」。発言者は順に同僚の田中さん、同僚の山田さんだった。')
    assert comparison((note, CLOTH[1])) == comparison(CLOTH)
    note = ('生地の相談で、同僚の田中さんは「青がいい」と言い、「紺がいい」と言い換えた。'
            '同僚の山田さんも「紺がいい」と言った。最後に田中さんはもう一度「青がいい」と言った。私は紺を選んだ。')
    assert _read(note)
    assert '同僚の山田さんも「紺がいい」と話しました。最後に同僚の田中さんが' in comparison((note, CLOTH[1]))['description']
    for who in ('同僚', '山田さん', '同僚の山田さん'):
        assert not _read(note.replace('最後に田中さん', '最後に' + who))


@pytest.mark.parametrize('person', ['同僚', '田中さん', '上司の田中さん'])
def test_never_infer_two_people_from_a_bare_role_or_the_same_name(person):
    assert not _read(CLOTH[0].replace('同僚の山田さん', person))


def test_a_retracted_speaker_correction_does_not_cancel_the_writers_choice():
    brief, detail, (a, b) = _views(PAINT)
    assert a['title'] == '姉・妹との会話／自分は海を選んだ'
    assert b['title'] == '兄・弟との会話／自分は湖を選んだ'
    for text in (brief, detail, a['summary']):
        assert '一つ目の発言「海がいい」は、訂正が取り消され、姉の言葉として残っています。' in text
    for text in (brief, detail, b['summary']):
        assert '二つ目の発言「湖がいい」は、訂正が取り消され、弟の言葉として残っています。' in text
    assert '兄' not in a['summary'] and '妹' not in b['summary']
    assert '自分が海を選んだのは、景色を楽しみたかったからです。' in a['summary']
    assert '自分が湖を選んだのは、静かさを優先したかったからです。' in b['summary']


@pytest.mark.parametrize('undo', [
    'この訂正を取り消したい。', 'この訂正を取り消さない。', 'この訂正を取り消すかもしれない。',
    '二つ目の発言者の訂正を撤回する。', 'この選択を撤回する。', 'この訂正を取り消す。もう一度撤回する。',
    'この訂正を撤回した。訂正、最初の発言は兄ではなく父だった。',
])
def test_do_not_guess_which_amendment_or_whether_it_was_retracted(undo):
    assert not _read(PAINT[0].replace('この訂正を取り消す。', undo))


def test_only_the_explicitly_withdrawn_last_change_is_undone():
    note = BREAD[1].replace('香りを楽しみ', '直前の訂正を取り消した。香りを楽しみ')
    assert _read(note)
    pair = comparison((BREAD[0], note))
    assert pair['labels'][0].startswith('姉・弟') and pair['labels'][1].startswith('父・母')
    assert '父の言葉として残っています' in pair['contexts'][1][1]
    assert not _read(note.replace('直前の訂正', '訂正'))
    assert not _read(note.replace('直前の訂正', '最初の発言の訂正'))
    assert _read(PAINT[0].replace('この訂正', '最初の発言者の訂正'))


def test_undo_and_choice_must_both_be_cited_in_the_same_record():
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import _semantic_qualification_spans

    records = []
    for note in PAINT:
        citations = _semantic_qualification_spans(note)
        assert len(citations) == 4 and not _read(note, [s + '。' for s in note.split('。') if s])
        assert _read(note, citations)
        for i in range(len(citations)):
            assert not _read(note, citations[:i] + citations[i + 1:])
        records.append((''.join(citations[:2]), ''.join(citations[2:])))
    split = _save(records, reading='quoted_speakers')
    together = _save([(note, '') for note in PAINT], reading='quoted_speakers')
    for tier in ('free', 'plus', 'premium'):
        graph, body = map_projection_for_plan(split, tier)
        expected, text = map_projection_for_plan(together, tier)
        assert body == text and graph['nodes'] == expected['nodes'] and graph['edges'] == expected['edges']
    memo, action = records[0]
    fields = {k: (dict(field=n, record=1, source_role='ORIGINAL_INPUT', text=value), value)
              for n, (k, value) in enumerate([('memo', memo), ('memo_action', action)], 1)}
    evidence = {1: [('RECORDED', memo)], 2: [('RECORDED', action)]}
    assert speaker_choice(1, fields, evidence)
    assert not speaker_choice(1, fields, {1: evidence[1], 2: [('RECORDED', action.split('。', 1)[1])]})
    fields['memo_action'][0]['record'] = 2
    assert not speaker_choice(1, fields, evidence)


def test_a_role_does_not_transfer_a_named_correction_to_the_other_person():
    base = CLOTH[0]
    correction = '訂正、最初の発言は同僚の田中さんではなく同僚の鈴木さんだった。'
    note = base.replace('統一感', correction + '統一感')
    pair = comparison((note, CLOTH[1]))
    assert pair['labels'][0].startswith('同僚の鈴木さん・山田さん')
    assert '同僚の鈴木さんのものと訂正されています' in pair['contexts'][0][1]
    assert '田中さん' not in str(pair['contexts'][0])
    for wrong in ('同僚', '同僚の山田さん', '田中さん'):
        assert not _read(note.replace('同僚の田中さんでは', wrong + 'では'))
    cancel = note.replace('統一感', 'この訂正を取り消した。統一感')
    pair = comparison((cancel, CLOTH[1]))
    assert pair['labels'][0].startswith('同僚の田中さん・山田さん')
    assert '同僚の田中さんの言葉として残っています' in pair['contexts'][0][1]
    assert '鈴木さん' not in str(pair['contexts'][0])


def test_identical_words_do_not_turn_two_colleagues_into_one_speaker():
    note = CLOTH[0].replace('「白がいい」', '「青がいい」')
    brief, detail, (a, _) = _views((note, CLOTH[1]))
    for text in (brief, detail, a['summary']):
        assert '同僚の田中さんも山田さんも「青がいい」と話しました。' in text
        assert '二度' not in text
    assert '自分が紺を選んだのは、統一感を優先したかったからです。' in a['summary']
