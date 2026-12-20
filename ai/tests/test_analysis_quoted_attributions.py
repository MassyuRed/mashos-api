"""The speaker and the order of their words stay anchored in the same diary entry."""
import pytest

from cocolon_meaning_experience_engine.cores.analysis.quoted_speakers import SPEAKER_EDGE, speaker_choice
from test_analysis_ordinary_structures import _recorded_pairs
from test_analysis_quoted_speakers import _views


COVER = (
    '表紙の相談で、妹は「青がいい」と言い、「紺がいい」と言い換えた後、もう一度「青がいい」と言った。明るさを優先したかったので、私は白を選んだ。',
    '表紙の相談で、弟は「赤がいい」と言い、「朱色がいい」と言い換えた後、もう一度「赤がいい」と言った。統一感を優先したかったので、私は赤を選んだ。',
)
PROGRAM = (
    '演目の相談で「私は合唱がいい」と祖母が言った。「私は落語がいい」と祖父が言った。声を休めたかったので、私は演奏を選んだ。',
    '演目の相談で「私は合唱がいい」「私は落語がいい」。最初の発言は祖父、二つ目の発言は祖母だった。準備の時間を短くしたかったので、私は落語を選んだ。',
)
SEATS = (
    '座席の相談で「前列がいい」「後列がいい」「中央がいい」。最初と最後の発言は父、二つ目は弟だった。私は後列に決めた。',
    '座席の相談で「前列がいい」「後列がいい」「中央がいい」。発言者は順に弟、父、姉だった。私は前列に決めた。',
)
SITE = (
    '出発場所の相談で「父：駅がいい。父：改札がいい。父：駅がいい」。私は公園を選んだ。',
    '出発場所の相談で「駅がいい」と母が言った。「広場がいい」と母が言った。「駅がいい」と母が言った。私は港を選んだ。',
)


def test_rewording_preserves_both_wordings_and_never_supplies_the_authors_reason():
    brief, detail, (a, b) = _views(COVER)
    assert '妹は「青がいい」と言い、途中で「紺がいい」と言い換え、最後にもう一度「青がいい」と言いました。' in brief
    assert '妹が最初と最後に言ったのは「青がいい」です。その間に「紺がいい」と言い換えました。' in detail
    assert '自分が白を選んだのは、明るさを優先したかったからです。' in a['summary']
    assert '自分が赤を選んだのは、統一感を優先したかったからです。' in b['summary']
    assert '朱色' not in str(a) and '紺' not in str(b)


def test_names_after_individual_quotes_and_after_the_group_belong_to_that_record():
    brief, detail, (a, b) = _views(PROGRAM)
    for body in (brief, a['summary']):
        assert '祖母は「私は合唱がいい」、祖父は「私は落語がいい」' in body
    assert '祖父は「私は合唱がいい」、祖母は「私は落語がいい」' in b['summary']
    assert '「私は合唱がいい」と話したのは、一つ目の記録では祖母、二つ目では祖父です。' in detail
    assert '自分は演奏を選んだ' in a['title'] and '自分は落語を選んだ' in b['title']
    assert '準備の時間' not in str(a) and '声を休め' not in str(b)


def test_two_positions_out_of_order_and_an_ordered_list():
    brief, detail, (a, b) = _views(SEATS)
    assert '父は「前列がいい」、弟は「後列がいい」、父は「中央がいい」' in a['summary']
    assert '弟は「前列がいい」、父は「後列がいい」、姉は「中央がいい」' in b['summary']
    assert 'どちらの記録にも、自分が決めた理由は書かれていません。' in detail


def test_a_return_to_the_same_words_alone_does_not_prove_a_change_of_mind():
    brief, detail, (a, b) = _views(SITE)
    assert '父は最初と最後に「駅がいい」と話し、その間に「改札がいい」と話しました。' in a['summary']
    assert '母は最初と最後に「駅がいい」と話し、その間に「広場がいい」と話しました。' in b['summary']
    assert '言い換え' not in detail and '決め直し' not in brief


def test_partial_attribution_leaves_the_unnamed_quotation_open():
    note = PROGRAM[1].replace('最初の発言は祖父、', '')
    brief, detail, (a, b) = _views((PROGRAM[0], note))
    assert '誰が「私は合唱がいい」と話したかは書かれていません' in b['summary']
    assert '祖母は「私は落語がいい」' in b['summary'] and '祖父' not in b['summary']
    assert '自分は落語を選んだ' in b['title']


def test_postposed_name_can_also_refer_to_the_writer():
    pair = ('朝食の相談で「粥がいい」と言ったのは母で、「私はパンを選んだ」と言ったのは私だった。',
            '朝食の相談で「私は粥を選んだ」「パンがいい」。最初の発言は私、最後の発言は母だった。')
    brief, detail, (a, b) = _views(pair)
    assert '母は「粥がいい」、自分は「私はパンを選んだ」' in brief
    assert '自分は「私は粥を選んだ」、母は「パンがいい」' in detail


@pytest.mark.parametrize('pair, index, before, after', [
    (COVER, 0, 'もう一度「青がいい」', 'もう一度「水色がいい」'),
    (COVER, 0, '「紺がいい」', '兄が「紺がいい」'),
    (COVER, 0, '妹は', ''), (COVER, 0, '妹は', '妹と弟は'),
    (COVER, 0, '「紺がいい」', '「紺がいい』'),
    (COVER, 0, 'と言った。', 'と言ったらしい。'),
    (COVER, 0, '私は白を選んだ', '妹は白を選んだ'),
    (PROGRAM, 0, '祖母が言った', '祖母が言ったかもしれない'),
    (PROGRAM, 0, '「私は合唱がいい」', '祖父「私は合唱がいい」'),
    (PROGRAM, 1, '二つ目の発言は', '最初の発言は'),
    (PROGRAM, 1, '二つ目の発言は', '三つ目の発言は'),
    (PROGRAM, 1, '最初の発言は', '次の発言は'),
    (PROGRAM, 1, '祖母だった。', '祖母だった。訂正。どちらも祖父だった。'),
    (SEATS, 1, '順に弟、父、姉', '順に弟、父'),
    (SEATS, 1, '順に弟、父、姉', '順に弟、父、姉、妹'),
    (SEATS, 1, '発言者は順に', '発言者は'),
    (SEATS, 0, '二つ目は', '最後は'),
])
def test_do_not_restore_an_uncertain_or_conflicting_speaker(pair, index, before, after):
    changed = list(pair)
    changed[index] = changed[index].replace(before, after)
    assert changed[index] != pair[index]
    found = _recorded_pairs([(text, '') for text in changed], 'quoted_speakers')
    assert all(item['connection'][1] != SPEAKER_EDGE for item in found)


def test_the_attribution_sentence_must_itself_be_grounded():
    text = PROGRAM[1]
    field = dict(field=1, source_role='ORIGINAL_INPUT', text=text)
    cites = [('RECORDED', s + '。') for s in text.split('。') if s]
    assert speaker_choice(1, {'memo': (field, text)}, {1: cites})
    for i in range(3):
        assert not speaker_choice(1, {'memo': (field, text)}, {1: cites[:i] + cites[i + 1:]})
    field.update(fragment_is_complete_field=False)
    assert not speaker_choice(1, {'memo': (field, text)}, {1: cites})


def test_two_line_references_may_quote_the_wording_or_use_former_and_latter():
    pair = (PROGRAM[1].replace('最初の発言は祖父、二つ目の発言は祖母', '前者は祖父、後者は祖母'),
            PROGRAM[1].replace('最初の発言は祖父、二つ目の発言は祖母',
                               '最初の「私は合唱がいい」は祖母、次の「私は落語がいい」は祖父').replace('落語を選んだ', '合唱を選んだ'))
    brief, detail, (a, b) = _views(pair)
    assert '祖父は「私は合唱がいい」、祖母は「私は落語がいい」' in a['summary']
    assert '祖母は「私は合唱がいい」、祖父は「私は落語がいい」' in b['summary']
    wrong = pair[1].replace('次の「私は落語がいい」', '次の「私は合唱がいい」')
    assert not _recorded_pairs([(pair[0], ''), (wrong, '')], 'quoted_speakers')


def test_a_previously_saved_repeated_speaker_retains_their_wording_and_premium_context():
    from analysis_cumulative_service import map_projection_for_plan
    from test_analysis_quoted_speakers import _save
    pair = (SITE[0], SITE[0].replace('父', '妹').replace('公園を', '港を'))
    saved = _save([(s, '') for s in pair], reading='quoted_speakers')
    axis = saved['overview']['primary_structures'][0]
    text = axis['description']
    for person in ('父', '妹'):
        text = text.replace('次に「改札がいい」、最後にもう一度', f'{person}は「改札がいい」、{person}はもう一度', 1)
    axis['description'] = text
    saved['edges'][0]['explanation'] = text
    graph, detail = map_projection_for_plan(saved, 'premium')
    assert '父は「駅がいい」、父は「改札がいい」、父はもう一度「駅がいい」' in detail
    assert all(n['context'] for n in graph['nodes'])
    axis['description'] = text.replace('父はもう一度', '妹はもう一度')
    saved['edges'][0]['explanation'] = axis['description']
    graph, _ = map_projection_for_plan(saved, 'premium')
    assert not any(n['context'] for n in graph['nodes'])


def test_first_quote_can_name_the_speaker_of_the_rewording_after_their_words():
    note = COVER[0].replace('妹は「青がいい」と言い、', '「青がいい」と妹が言い、次に')
    brief, detail, (a, b) = _views((note, COVER[1]))
    assert '妹が最初と最後に言ったのは「青がいい」です。' in detail
    assert 'その間に「紺がいい」と言い換えました。' in a['summary']
    changed = note.replace('次に「紺がいい」', '次に姉が「紺がいい」')
    assert not _recorded_pairs([(changed, ''), (COVER[1], '')], 'quoted_speakers')


def test_the_writers_spoken_preference_is_not_a_decision():
    note = COVER[0].replace('妹は', '私は')
    brief, detail, (a, b) = _views((note, COVER[1]))
    assert '自分が最初と最後に言ったのは「青がいい」です。' in detail
    assert '自分は白を選んだ' in a['title'] and '青を選んだ' not in brief
    for changed in (note.split('。')[0] + '。', note.replace('私は白を', '妹は白を'),
                    note.replace('青がいい', '青を選んだ')):
        assert not _recorded_pairs([(changed, ''), (COVER[1], '')], 'quoted_speakers')
