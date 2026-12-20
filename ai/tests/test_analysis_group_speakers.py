"""Keep individual remarks with their speakers and both choices with their own reasons."""
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.cores.analysis.quoted_speakers import comparison
from test_analysis_named_contacts import _prepare
from test_analysis_quoted_speakers import _save, _views
from test_analysis_speaker_corrections import _read


PHOTO = (
    '写真の相談で、同僚の浅野さん、北村さん、森さんの三人が話した。'
    '北村さん「海がいい」森さん「山がいい」浅野さん「海がいい」。'
    '静かさを優先したかったので、私は湖を選んだ。',
    '写真の相談で、同僚の北村さん、森さん、浅野さんの三人が話した。'
    '森さん「海がいい」浅野さん「山がいい」北村さん「山がいい」。'
    '明るさを優先したかったので、私は海を選んだ。',
)
TEA = (
    '茶葉の相談で「友人の小林さん：煎茶がいい。友人の高野さん：紅茶がいい。友人の上田さん：紅茶がいい」と三人が話した。'
    '香りを楽しみたかったので、私は紅茶を選んだ。',
    '茶葉の相談で「友人の上田さん：紅茶がいい。友人の小林さん：紅茶がいい。友人の高野さん：緑茶がいい」と三人が話した。'
    '体を温めたかったので、私は紅茶を選んだ。',
)


def test_the_introduction_does_not_determine_who_said_what():
    brief, detail, (a, b) = _views(PHOTO)
    assert '同僚の北村さんは「海がいい」、森さんは「山がいい」、浅野さんは「海がいい」' in brief
    assert '同僚の森さんは「海がいい」、浅野さんは「山がいい」、北村さんも「山がいい」' in brief
    assert '自分が湖を選んだのは、静かさを優先したかったからです。' in detail
    assert 'もう一方で自分が海を選んだのは、明るさを優先したかったからです。' in detail
    assert '同僚の北村さんと浅野さんが「海がいい」、森さんが「山がいい」' in a['summary']
    assert '同僚の森さんが「海がいい」、浅野さんと北村さんが「山がいい」' in b['summary']
    assert a['title'] == '静かさを優先したかったので、湖を選んだ'
    assert b['title'] == '明るさを優先したかったので、海を選んだ'
    assert '明るさ' not in str(a) and '静かさ' not in str(b)


def test_identical_choices_keep_both_reasons_and_the_three_other_speakers():
    brief, detail, (a, b) = _views(TEA)
    assert 'どちらの記録でも、自分が選んだのは紅茶です。' in brief
    assert '高野さんと上田さんが「紅茶がいい」' in a['summary']
    assert '上田さんと小林さんが「紅茶がいい」' in b['summary']
    assert 'もう一方でも自分は紅茶を選びましたが、理由は体を温めたかったからです。' in detail
    assert a['title'] == '香りを楽しみたかったので、紅茶を選んだ'
    assert b['title'] == '体を温めたかったので、紅茶を選んだ'
    assert '緑茶' not in str(a) and '煎茶' not in str(b)


def test_separate_action_fields_and_saved_free_titles():
    parts = [s.rsplit('。', 2) for s in PHOTO]
    saved = _save([(memo + '。', action + '。') for memo, action, _ in parts], reading='quoted_speakers')
    free, opening = map_projection_for_plan(saved, 'free')
    assert '静かさ' not in opening and '明るさ' not in opening
    assert free['nodes'][0]['title'] == '同僚の北村さん・森さん・浅野さんとの会話／自分は湖を選んだ'
    plus, brief = map_projection_for_plan(saved, 'plus')
    assert all(n['summary'] in brief for n in plus['nodes'])
    assert [n['explanation'] for n in plus['nodes']] == list(PHOTO)
    assert [n['title'] for n in plus['nodes']] == comparison(PHOTO)['choice_titles']
    assert map_projection_for_plan(saved, 'free') == (free, opening)


@pytest.mark.parametrize('note, old, new', [
    (PHOTO[0], 'さんの三人', 'さんの四人'),
    (PHOTO[0], '浅野さん、北村さん', '森さん、北村さん'),
    (PHOTO[0], '北村さん「', '「'),
    (PHOTO[0], '北村さん「', '高野さん「'),
    (PHOTO[0], '北村さん「', '友人の北村さん「'),
    (PHOTO[0], '森さん「山がいい」', ''),
    (TEA[0], 'と三人が', 'と二人が'),
    (TEA[0], 'と三人が', 'と４人が'),
    (TEA[0], '友人の高野さん：', '友人の小林さん：'),
    (TEA[0], '友人の高野さん：', ''),
])
def test_no_guess_from_the_headcount_or_the_roster(note, old, new):
    assert old in note
    assert not _read(note.replace(old, new))


def test_plan_keeps_the_dialogue_between_introduction_and_decision():
    p = _prepare([(s, '') for s in PHOTO])
    messages = core.semantic_node_local_v4_messages(p, 'PLAN')
    previous = core.semantic_node_local_v4_messages(p, 'PLAN', correction_plan=False)
    assert messages[1] == previous[1]
    nodes = json.loads(messages[0]['content'].partition('nodesは次の通りです。')[2])
    packet = dict(schema_version=core._semantic_v4_schema('PLAN'),
                  source_choices_sha256=json.loads(messages[1]['content'])['source_choices_sha256'], nodes=nodes)
    restored = core.admit_semantic_node_local_v4_plan_response(p, packet)
    for note, node in zip(PHOTO, restored['nodes'], strict=True):
        assert ''.join(e['quote'] for e in node['units'][0]['evidence']) == note


def test_existing_plan_receipt_can_still_be_read(monkeypatch):
    from test_analysis_consultation_turns import receipt

    def earlier(phase, messages, raw):
        if phase == 'PLAN':
            system, user = messages
            prefix, separator, _ = system['content'].partition(' 各記録の参加者、')
            assert separator
            messages = [dict(system, content=prefix), user]
        return receipt(phase, messages, raw)

    monkeypatch.setattr('test_analysis_consultation_turns.receipt', earlier)
    _views(PHOTO)


def test_people_and_reasons_are_not_enough_without_the_cited_remarks():
    for text in PHOTO:
        lines = core._semantic_qualification_spans(text)
        assert _read(text, lines)
        assert not _read(text, [lines[0], lines[-1]])


def test_identical_words_do_not_count_as_one_participant():
    notes = [s.replace('煎茶がいい', '紅茶がいい').replace('緑茶がいい', '紅茶がいい').replace('三人が', '３人が')
             for s in TEA]
    details = comparison(notes)
    assert '友人の小林さん、高野さん、上田さんは、三人とも「紅茶がいい」' in details['description']
    assert '友人の上田さん、小林さん、高野さんは、三人とも「紅茶がいい」' in details['detail']
