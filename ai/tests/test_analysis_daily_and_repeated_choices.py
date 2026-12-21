"""The map contrasts choices without borrowing motives from adjacent events or other speakers."""
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.activity_options import OPTION_EDGE
from cocolon_meaning_experience_engine.cores.analysis.quoted_speakers import SPEAKER_EDGE, speaker_choice
from test_analysis_consultation_turns import _save
from test_analysis_ordinary_structures import _recorded_pairs


LAUNDRY = ('雨が降っていたので洗濯物を部屋に干した。', 'よく晴れていたので洗濯物をベランダに干した。')
VENUE = (
    '朗読会の会場の相談で、姉「私は公民館がいい」。私は最初に公民館に決めた。'
    '兄「私は駅前のホールがいい」。私はホールに決め直した。'
    '姉「私は体育館でもいい」。最後は静かさを優先したかったので、私は図書館を選んだ。',
    '朗読会の会場の相談で、兄「私は公民館がいい」。私は最初に公民館に決めた。'
    '姉「私は学校の講堂がいい」。私は講堂に決め直した。'
    '兄「私は図書館でもいい」。最後は広さを優先したかったので、私は体育館を選んだ。')


def _views(notes, reading, edge):
    saved = _save([(s, '') for s in notes], reading=reading)
    free, _ = map_projection_for_plan(saved, 'free')
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert not any(n['context'] for n in free['nodes'] + plus['nodes'])
    assert all(n['title'] == n['summary'] for n in free['nodes'])
    assert plus['edges'] == premium['edges'] and plus['edges'][0]['label'] == edge
    assert plus['edges'][0]['explanation'] in brief
    assert [n['title'] for n in plus['nodes']] == [n['title'] for n in premium['nodes']]
    for plan, view, text in [('plus', plus, brief), ('premium', premium, detail)]:
        assert [n['explanation'] for n in view['nodes']] == list(notes)
        assert map_projection_for_plan(json.loads(json.dumps(saved)), plan) == (view, text)
    for node in premium['nodes']:
        assert node['context'][0] == '選んだ理由' and node['context'][1] in node['explanation']
        assert node['context'][1] in node['summary']
    saved['nodes'][0]['explanation'] = notes[1]
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')
    return brief, detail, premium['nodes']


def test_daily_choice_keeps_its_own_weather_and_place():
    brief, detail, (a, b) = _views(LAUNDRY, 'activity_options', OPTION_EDGE)
    assert '雨が降っていたので、洗濯物を部屋に干しました。' in brief
    assert 'よく晴れていたので、洗濯物をベランダに干しました。' in brief
    assert '洗濯物を部屋に干したのは、雨が降っていたからです。' in detail
    assert '洗濯物をベランダに干したのは、よく晴れていたからです。' in detail
    assert [a['title'], b['title']] == ['洗濯物を部屋に干した', '洗濯物をベランダに干した']
    assert a['context'][1] == '雨が降っていた' and b['context'][1] == 'よく晴れていた'


@pytest.mark.parametrize('pair,reading,expected', [
    (('花粉が多かったから部屋干しにした。', '天気がよかったので、庭で洗濯物を干しました。'),
     'activity_options', '庭で洗濯物を干したのは、天気がよかったからです。'),
    (('雨だったから洗濯物は室内に干した。', '天気が良かったので、私は外干しにした。'),
     'activity_options', '洗濯物を室内に干したのは、雨だったからです。'),
    (('雨が降っていたから、自宅で運動した。', 'よく晴れたので公園で運動しました。'),
     'activity_options', '公園で運動したのは、よく晴れたからです。'),
    (('風が強かったので、駅までバスで行った。', 'よく晴れたので、駅まで歩いて行った。'),
     'diary_options', '駅までバスで行ったのは、風が強かったからです。'),
])
def test_same_weather_reasons_can_explain_other_daily_activities(pair, reading, expected):
    saved = _save([(s, '') for s in pair], reading=reading)
    graph, detail = map_projection_for_plan(saved, 'premium')
    assert expected in detail
    assert all(n['context'][1] in n['explanation'] for n in graph['nodes'])


@pytest.mark.parametrize('note', [
    '雨が降っていた。洗濯物を部屋に干した。', '晴れたので、母が洗濯物を部屋に干した。',
    '雨だったので洗濯物を部屋に干したかった。', '雨だったので洗濯物を部屋に干したらしい。',
    '風が強かったので洗濯物を部屋に干さなかった。', '雨だったら洗濯物を部屋に干した。',
    '雨だったので洗濯物をベランダに干しました。', '晴れたので公園で運動した。',
    '風が強かったので洗濯物を外に干した。', '天気がよかったので洗濯物をバルコニーに干した。',
    '雨だったので部屋干しにした。その後で外に干し直した。', '人から聞いた話。雨だったので部屋干しにした。',
])
def test_diary_does_not_supply_an_unwritten_owner_cause_or_action(note):
    for reading in ('activity_options', 'diary_options'):
        assert not _recorded_pairs([(note, ''), (LAUNDRY[1], '')], reading)


def test_shared_start_different_intermediate_and_final_decisions():
    brief, detail, (a, b) = _views(VENUE, 'quoted_speakers', SPEAKER_EDGE)
    assert 'どちらも最初に自分が選んだのは公民館です。' in brief
    assert 'ホールに決め直したあと、静かさを優先したかったので、最後に図書館を選びました。' in brief
    assert '講堂に決め直したあと、広さを優先したかったので、最後に体育館を選びました。' in brief
    assert '姉が「私は体育館でもいい」と話しました。最後に自分が図書館を選んだのは、静かさを優先したかったからです。' in detail
    assert '兄が「私は図書館でもいい」と話しました。最後に自分が体育館を選んだのは、広さを優先したかったからです。' in detail
    assert [a['title'], b['title']] == ['図書館を選んだ', '体育館を選んだ']
    assert [a['context'][1], b['context'][1]] == ['静かさを優先したかった', '広さを優先したかった']
    assert 'ホールに決め直しました' in a['summary'] and '講堂に決め直しました' in b['summary']
    assert '体育館' not in a['summary'] and '図書館' not in b['summary']


def test_no_reason_is_transferred_from_an_earlier_decision_or_a_quotation():
    notes = ('集合場所の相談で、母「駅はどう？」。私は近さを優先したかったので、駅に決めた。'
             '父「雨を避けたかったので図書館を選んだ」。私は最後に公園に決め直した。',
             '集合場所の相談で、父「駅がいい」。私は駅に決めた。母「公園もいい」。'
             '私は最後に雨を避けたかったので、図書館を選んだ。')
    saved = _save([(s, '') for s in notes], reading='quoted_speakers')
    graph, detail = map_projection_for_plan(saved, 'premium')
    assert '最初に自分が駅に決めたのは、近さを優先したかったからです。' in detail
    assert '自分は最後に公園に決め直しました。' in detail
    assert '雨を避け' not in graph['nodes'][0]['summary']
    assert all(n['context'][0] != '選んだ理由' for n in graph['nodes'])


@pytest.mark.parametrize('before,after', [
    ('兄「私は駅前', '「私は駅前'), ('私はホール', '兄はホール'), ('私はホール', 'ホール'),
    ('私は図書館', '姉は図書館'), ('最初に公民館', '最後に公民館'), ('ホールに決め直した', 'ホールに決め直す予定だ'),
    ('私は図書館を選んだ。', '私は図書館を選んだつもりだ。'), ('私は図書館を選んだ。', '私は図書館を選んだ。訂正。'),
    ('朗読会', '発表会'), ('図書館を選んだ', '体育館を選んだ'), ('最後は静かさ', 'もし静かさ'),
])
def test_ambiguous_or_incomplete_turns_cannot_complete_a_story(before, after):
    assert not _recorded_pairs([(VENUE[0].replace(before, after), ''), (VENUE[1], '')], 'quoted_speakers')


def test_all_turns_have_to_be_supported_even_when_citations_cover_multiple_sentences():
    text = VENUE[0]
    field = dict(record=1, field=1, field_path='memo', text=text, source_role='ORIGINAL_INPUT')
    parts = text[:-1].split('。')
    turns = [('RECORDED', '。'.join(parts[i:i+2]) + '。') for i in range(0, len(parts), 2)]

    def read(readings):
        return speaker_choice(1, {'memo': (field, text)}, {1: readings})

    assert read(turns)
    for i in range(3):
        assert not read(turns[:i] + turns[i+1:])
        assert not read(turns[:i] + [('PERSON_WISH', turns[i][1])] + turns[i+1:])


def test_multiple_spoken_turns_with_speakers_before_and_after_the_quotation():
    pair = ('集合場所の相談で、母が「私は駅がいい。」と言った。私は駅に決めた。'
             '「公園はどう？」と父が話した。私は公園に決め直した。母は「私は広場でもいい」と答えた。私は広場に決め直した。'
             '姉「コンビニはどう？」。最後は混雑を避けたくて、私は図書館を選んだ。',
             '集合場所の相談で、「私は駅がいい」と父が話した。私は駅に決めた。母が「広場がいい」と言った。私は広場を選び直した。'
             '姉「公園もいい」。私は最後に雨を避けたかったので、カフェに決め直した。')
    brief, detail, (a, b) = _views(pair, 'quoted_speakers', SPEAKER_EDGE)
    assert '父が「公園はどう？」と話しました。' in detail
    assert '姉が「コンビニはどう？」と話しました。' in detail
    assert '一方では、公園に決め直しました。広場に決め直したあと、' in brief
    assert [a['title'], b['title']] == ['図書館を選んだ', 'カフェに決め直した']
    assert [a['context'][1], b['context'][1]] == ['混雑を避けたくて', '雨を避けたかった']
