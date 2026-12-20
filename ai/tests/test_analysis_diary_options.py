"""Regressions for a stated reason and choice surrounded by unrelated entries."""
import json

import pytest

import analysis_semantic_map as maps
from analysis_cumulative_service import map_projection_for_plan
from analysis_plan_source_choices import restore_view
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.cores.analysis.activity_options import OPTION_EDGE
from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates
from test_analysis_cumulative import OWNER, source_snapshot
from test_analysis_ordinary_structures import _choices_for_view, _recorded_pairs


TRAVEL = ('駅の売店でお茶を買った。荷物が重かったので、駅から家までバスで帰った。夕食はうどんだった。',
          '今日は晴れていた。少し体を動かしたかったので、駅から家まで歩いて帰った。花に水をやった。')
CONTACT = ('今日は早めに仕事を終えた。声を聞きたかったので、母に電話をかけた。夕食にスープを作った。',
           '玄関の掃除をした。写真を見せたかったので、母にメッセージを送った。夜は少し眠かった。')


def _save_diary(monkeypatch, notes):
    import test_analysis_merge_scoped_commitments as history

    # Whole three-sentence entries are not in the plan menu. Cite the
    # individual sentence choices through both leaf and merge validation.
    packet, bind_reply = history.packet, history.bind_reply

    def select_sentences(stage, nodes):
        return packet(stage, [[[(field, span) for field, text in unit
                                for span in core._semantic_qualification_spans(text)]
                               for unit in units] for units in nodes])

    def select_leaf(messages):
        kind, phase, reply = bind_reply(messages)
        if phase == 'PLAN' and kind == 'LEAF':
            restored, choices, _ = restore_view(json.loads(messages[1]['content']))
            for field, node in zip(restored['fields'], reply['nodes'], strict=True):
                selected = {quote: cue for (number, cue), quote in choices.items() if number == field['field']}
                node['units'][0]['evidence'] = [
                    dict(field=field['field'], quote=selected.get(span, span))
                    for span in core._semantic_qualification_spans(field['text'])]
        return kind, phase, reply

    monkeypatch.setattr(history, 'packet', select_sentences)
    monkeypatch.setattr(history, 'bind_reply', select_leaf)
    return _choices_for_view('diary_options', notes)


@pytest.mark.parametrize('notes,heading,titles,reasons', [
    (TRAVEL, '駅から家までの帰り方', ['駅から家までバスで帰った', '駅から家まで歩いて帰った'],
     ['荷物が重かった', '少し体を動かしたかった']),
    (CONTACT, '母への連絡方法', ['母に電話をかけた', '母にメッセージを送った'],
     ['声を聞きたかった', '写真を見せたかった']),
    (('朝は窓を開けた。すぐに返事がほしかったので、姉に電話した。午後は映画を観た。',
      '家で紅茶を飲んだ。写真を送りたかったので、姉にメールを送った。夜は本を読んだ。'),
     '姉への連絡方法', ['姉に電話した', '姉にメールを送った'], ['すぐに返事がほしかった', '写真を送りたかった']),
])
def test_plus_and_premium_show_only_the_two_reasoned_choices(monkeypatch, notes, heading, titles, reasons):
    assert not _options(notes, 'activity_options')
    saved = _save_diary(monkeypatch, notes)
    free, opening = map_projection_for_plan(saved, 'free')
    assert reasons[0] in opening and reasons[1] not in opening
    assert all(not node['context'] and node['explanation'] == node['title'] for node in free['nodes'])
    free_edge, = free['edges']
    assert free_edge['explanation'] == free_edge['label'] == OPTION_EDGE
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert heading in brief and heading in detail
    assert [node['title'] for node in plus['nodes']] == [node['title'] for node in premium['nodes']] == titles
    assert not any(node['context'] for node in plus['nodes'])
    assert [node['context'] for node in premium['nodes']] == [['選んだ理由', reason] for reason in reasons]
    assert plus['edges'] == premium['edges']
    edge, = plus['edges']
    assert edge['label'] == OPTION_EDGE and edge['explanation'] in brief
    for note, reason, title, node in zip(notes, reasons, titles, premium['nodes'], strict=True):
        before, quote, after = core._semantic_qualification_spans(note)
        assert node['explanation'] == quote
        assert reason in brief and f'{title}のは、{reason}からです。' in detail
        assert all(unrelated not in brief + detail + str(plus) + str(premium) for unrelated in (before, after))
    assert all(outcome not in brief + detail for outcome in ('声を聞けた', '返事が来た', '写真を見せた。'))
    saved['nodes'][0]['explanation'] = notes[0].split('。')[0] + '。'
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


def _options(notes, reading='diary_options'):
    return [entry for entry in _recorded_pairs([(note, '') for note in notes], reading)
            if entry['connection'][1] == OPTION_EDGE]


def test_repeated_asides_do_not_hide_a_unique_decision_or_its_retraction():
    before = '朝起きてカーテンを開けた。台所の棚を片付けて、近所の商店街まで散歩に出かけた。'
    after = '喫茶店で紅茶を注文して、窓際のテーブルで昨日買った小説を読み終えた。夕方にはベランダの花に水をやった。'
    notes = [before + note + after for note in TRAVEL]
    assert all(len(note) > 120 for note in notes)
    axis, = _options(notes)
    assert [scene[2] for scene in axis['scenes']] == [note.split('。')[1] + '。' for note in TRAVEL]
    repeated = 'さっきのは勘違いだった。'
    assert not _options((repeated + notes[0] + repeated, notes[1]))


def test_two_different_topics_in_interleaved_entries_keep_their_own_ground():
    notes = (CONTACT[1], TRAVEL[0], CONTACT[0], TRAVEL[1])
    axes = {entry['visible']['title']: entry for entry in _options(notes)}
    assert set(axes) == {'母への連絡方法', '駅から家までの帰り方'}
    for topic, pair in (('母への連絡方法', CONTACT[::-1]), ('駅から家までの帰り方', TRAVEL)):
        assert [scene[2] for scene in axes[topic]['scenes']] == [note.split('。')[1] + '。' for note in pair]


@pytest.mark.parametrize('notes,topic', [
    (('昼食はパンを食べた。雨が降っていたので学校へ電車で行きました。夕方に本を買った。',
      '運動したかったから学校に自転車で行った。帰宅後は洗濯した。'), '学校への行き方'),
    (('朝は晴れていた。資料が必要だったので、図書館で原稿を書いた。公園に寄った。',
      '落ち着いて書きたかったので、家で原稿を書いた。夕飯はカレーだった。'), '原稿を書いた場所とその理由'),
    (('朝は寝坊した。進路のことで迷った。授業の内容を知りたかったので、先生に相談した。紅茶を飲んだ。',
      '通学中に本を読んだ。進路について悩んだ。意見を聞きたかったので、両親に相談した。'), '進路について相談した相手'),
    (('朝は新聞を読んだ。雨が降っていたので職場から家までタクシーで帰った。帰宅後はピアノを弾いた。',
      '運動したかったので、職場から家まで徒歩で帰りました。'), '職場から家までの帰り方'),
])
def test_other_destinations_activities_and_consultations_can_be_read_in_a_diary(notes, topic):
    axis, = _options(notes)
    assert axis['visible']['title'] == topic
    for note, scene in zip(notes, axis['scenes'], strict=True):
        root, = scene[0]
        assert scene[2] == root['quote'] and root['quote'] in note
        assert all(word not in root['quote'] for word in ('昼食', '寝坊', 'ピアノ', 'カレー', '晴れ'))


@pytest.mark.parametrize('change', [
    '友人から聞いた話だ。{}', '姉は旅行中だ。{}', '弟の話。{}', '仮定の話だ。{}', '夢を見た。{}',
    'たとえば。{}', '{}勘違いだった。', 'これは小説の一節。{}', '{}姉から聞いた。',
    '「{}」と聞いた。', '{}実際には電話しなかった。', '{}今のは嘘だった。', '{}母には連絡しなかった。',
    '{}電話したのは姉だ。', '{}訂正。', '{}{}', '昼食を食べた。声を聞きたかった。母に電話をかけた。',
    '声を聞きたかったので、姉が母に電話をかけた。', '声を聞きたかったので、母に電話をかけなかった。',
    '声を聞きたかったので、母に電話をかけたかった。', '声を聞きたかったので、母に電話をかけたらしい。',
    '声を聞きたかったので、母に電話をかける予定だった。', '声を聞きたかったので、父に電話をかけた。',
    '声を聞きたかったので、母にメッセージを送った。', '写真を見せたかったので、母に電話をかけた。',
])
def test_no_comparison_for_other_people_retractions_wishes_or_unmatched_choices(change):
    note = change.replace('{}', '声を聞きたかったので、母に電話をかけた。')
    assert not _options((note, CONTACT[1]))


@pytest.mark.parametrize('change', [
    '駅から家まで徒歩で帰った。', '学校から家までバスで帰った。', '駅から家までバスで行った。',
    '駅から家までバスで帰った。結局バスには乗らなかった。', '駅から家までバスで帰った。前の記録は誤り。',
])
def test_route_direction_and_modality_must_match_the_written_trip(change):
    assert not _options(('早く起きた。荷物が重かったので、' + change, TRAVEL[1]))


@pytest.mark.parametrize('evidence', ['preceding', 'following', 'missing_action', 'missing_reason', 'wish', 'unknown', 'other'])
def test_a_reviewed_quote_may_include_neighbours_but_must_cover_the_decision(evidence):
    snapshot = source_snapshot(2, tier='plus')
    for row, note in zip(snapshot['members'], TRAVEL, strict=True):
        row['original'].update(memo=note, memo_action='', category=['生活'])
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    nodes = []
    for field in material['fields']:
        before, quote, after = core._semantic_qualification_spans(field['text'])
        if field['field'] == 1:
            quote = dict(preceding=before + quote, following=quote + after, missing_action=quote.split('、')[0],
                         missing_reason=quote.split('、')[1]).get(evidence, quote)
        unit = dict(source_mode='RECORDED', unknowns=[], evidence=[dict(field=field['field'], quote=quote)])
        nodes.append(dict(node_id=f"n{field['field']}", perspective='SELF', units=[unit]))
    if evidence == 'wish':
        nodes[0]['units'][0]['source_mode'] = 'PERSON_WISH'
    if evidence == 'unknown':
        nodes[0]['units'][0]['unknowns'] = [dict(source_field=1, source_quote=TRAVEL[0])]
    if evidence == 'other':
        nodes[0]['perspective'] = 'OBSERVED_INTERACTION'
    entries = ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('diary_options'))
    options = [entry for entry in entries if entry['connection'] and entry['connection'][1] == OPTION_EDGE]
    assert bool(options) == (evidence in ('preceding', 'following'))
    if options:
        assert [scene[2] for scene in options[0]['scenes']] == [note.split('。')[1] + '。' for note in TRAVEL]
