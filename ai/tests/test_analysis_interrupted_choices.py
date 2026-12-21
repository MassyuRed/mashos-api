"""Anonymous remarks and separate errands cannot supply a motive for a change of mind."""
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.cores.analysis.quoted_speakers import SPEAKER_EDGE, speaker_choice
from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import _semantic_qualification_spans
from test_analysis_consultation_turns import _save
from test_analysis_daily_and_repeated_choices import _views
from test_analysis_long_spoken_choices import _check_plan
from test_analysis_named_contacts import _prepare
from test_analysis_ordinary_structures import _recorded_pairs


TRIP = (
    '旅行の移動手段の相談で、姉「私は高速バスがいいな。前に家族で出かけたときも、'
    '窓の外を眺めたり本を読んだりしているうちに着いたし、駅の階段を上り下りすることもなくて楽だったよ」。'
    '私は最初に高速バスに決めた。'
    '「私は早く着きたいから新幹線がいい。朝のうちに着けば海沿いのお店を見て回れるし、'
    'お昼を食べてからゆっくり宿に向かうこともできるよ」。'
    '私は新幹線に決め直した。'
    '弟「レンタカーはどうかな。前に海岸沿いを走ったときに見つけた小さな喫茶店にも寄れるし、'
    '大きな荷物があっても自分たちの都合で出発できるところがいいと思う」。'
    '最後は景色を楽しみたかったので、私は船を選んだ。',
    '旅行の移動手段の相談で、弟「私は高速バスがいい。出発する場所が駅から近いし、'
    '何よりも降りたところのすぐ目の前に泊まる宿があるから、初めて来る人が迷う心配もないよね」。'
    '私は最初に高速バスに決めた。'
    '姉「船でゆっくり行ってみたいな。移動する日にほかの予定を入れず、'
    '船の中で食事をしたり海を眺めたりする時間があるのもいいと思うんだ」。'
    '私は船に決め直した。'
    '「私は費用を節約したいから普通列車がいい。途中の駅で降りて地元の商店街を歩くのも楽しそうだし、'
    '駅の売店で気になっていたお弁当も買えるよ」。'
    '最後は時間を節約したかったので、私は新幹線を選んだ。',
)

REHEARSAL = (
    '練習場所の相談で、先輩「音楽室がいい」。'
    '私は最初に音楽室に決めた。'
    '私は昼休みに郵便局で荷物を送った。'
    '同僚「講堂はどう？」。'
    '私は講堂に決め直した。'
    '先輩「中庭でもいい」。'
    '最後は静かさを優先したかったので、私はスタジオを選んだ。',
    '練習場所の相談で、同僚「音楽室がいい」。'
    '私は最初に音楽室に決めた。'
    '先輩「スタジオもいい」。'
    '私はスタジオに決め直した。'
    '私は帰りに図書館で本を返した。'
    '同僚「講堂はどう？」。'
    '最後は広さを優先したかったので、私は体育館を選んだ。',
)


def test_long_unattributed_remarks_neither_change_owner_nor_supply_a_reason():
    _check_plan(TRIP)
    brief, detail, (first, other) = _views(TRIP, 'quoted_speakers', SPEAKER_EDGE)
    assert max(len(brief), len(detail)) <= 360
    assert '次の発言は、誰のものか書かれていません。自分はその後、新幹線に決め直しました。' in detail
    assert '最後の発言は、誰のものか書かれていません。最後に自分が新幹線を選んだのは、時間を節約したかったからです。' in detail
    assert '新幹線に決め直したあと、景色を楽しみたかったので、最後に船を選びました。' in brief
    assert '船に決め直したあと、時間を節約したかったので、最後に新幹線を選びました。' in brief
    assert [n['title'] for n in (first, other)] == ['船を選んだ', '新幹線を選んだ']
    assert [n['context'][1] for n in (first, other)] == ['景色を楽しみたかった', '時間を節約したかった']
    assert '早く着きたい' in first['explanation'] and '費用を節約したい' in other['explanation']
    for text in (brief, detail, first['summary'], other['summary']):
        assert '早く着きたい' not in text and '費用を節約したい' not in text


def test_two_consecutive_unlabelled_remarks_do_not_inherit_the_opening_speaker():
    notes = [TRIP[0].replace('弟「レンタカー', '「レンタカー'), TRIP[1].replace('姉「船で', '「船で')]
    _, detail, (first, second) = _views(notes, 'quoted_speakers', SPEAKER_EDGE)
    assert detail.count('誰のものか書かれていません') == 4
    assert 'もう一度' not in detail
    assert '姉が話したあと' in detail and '弟が話したあと' in detail
    assert first['title'] == '船を選んだ' and second['title'] == '新幹線を選んだ'


def test_a_separate_errand_between_revisions_stays_only_in_its_original_evidence():
    brief, detail, (first, other) = _views(REHEARSAL, 'quoted_speakers', SPEAKER_EDGE)
    assert '講堂に決め直したあと、静かさを優先したかったので、最後にスタジオを選びました。' in brief
    assert 'スタジオに決め直したあと、広さを優先したかったので、最後に体育館を選びました。' in brief
    assert detail.index('同僚が「講堂はどう？」') < detail.index('自分はその後、講堂に決め直しました。')
    assert '郵便局' in first['explanation'] and '図書館' in other['explanation']
    assert [n['context'][1] for n in (first, other)] == ['静かさを優先したかった', '広さを優先したかった']
    for text in (brief, detail, first['summary'], other['summary']):
        assert '郵便局' not in text and '図書館' not in text


@pytest.mark.parametrize('pair', [TRIP, REHEARSAL], ids=['unlabelled', 'errands'])
def test_all_turns_and_any_intervening_event_still_require_full_recorded_evidence(pair):
    for note in pair:
        field = dict(field=1, record=1, field_path='memo', text=note, source_role='ORIGINAL_INPUT')
        roots = [('RECORDED', s) for s in _semantic_qualification_spans(note)]
        fields = {'memo': (field, note)}
        assert speaker_choice(1, fields, {1: roots}).roots == (dict(field=1, quote=note),)
        for i, (_, text) in enumerate(roots):
            assert not speaker_choice(1, fields, {1: roots[:i] + roots[i + 1:]})
            assert not speaker_choice(1, fields, {1: roots[:i] + [('PERSON_WISH', text)] + roots[i + 1:]})
        field['fragment_is_complete_field'] = False
        assert not speaker_choice(1, fields, {1: roots})


@pytest.mark.parametrize('pair', [TRIP, REHEARSAL], ids=['unlabelled', 'errands'])
def test_a_whole_unrelated_entry_between_the_records_is_not_a_reason_or_a_new_turn(pair):
    notes = [pair[0], '帰り道に買い物をした。', pair[1]]
    saved = _save([(t, '') for t in notes], reading='quoted_speakers')
    for plan in ('plus', 'premium'):
        graph, text = map_projection_for_plan(json.loads(json.dumps(saved)), plan)
        assert [n['explanation'] for n in graph['nodes']] == list(pair)
        assert len(graph['edges']) == 1 and '買い物' not in text + str(graph)


@pytest.mark.parametrize('before,after', [
    ('姉「私は高速', '「私は高速'), ('私は新幹線に決め直した', '弟は新幹線に決め直した'),
    ('私は新幹線に決め直した', '新幹線に決め直した'), ('私は船を選んだ', '船を選んだ'),
    ('私は船を選んだ', '姉が船を選んだ'), ('最後は景色', 'もし景色'),
    ('「私は早く', '「弟「私は早く'), ('「私は早く', '私は「私は早く'),
    ('私は船を選んだ。', '私は船を選んだ。後で訂正した。'),
])
def test_an_unknown_decision_owner_is_not_equivalent_to_an_unlabelled_remark(before, after):
    changed = TRIP[0].replace(before, after)
    assert changed != TRIP[0]
    assert not _recorded_pairs([(changed, ''), (TRIP[1], '')], 'quoted_speakers')


@pytest.mark.parametrize('aside', [
    '私は講堂を選んだ。', '同僚が音楽室を断った。', '私は別の会場も候補に入れた。',
    '私は昼休みに郵便局で荷物を送ったつもりだった。', '訂正。', 'これは仮定の話だった。',
    '私は休憩を取った。だから、', '私は休憩を取った。私はお茶を飲んだ。', '私はお茶を飲みたい。',
])
def test_no_silent_skipping_of_a_qualification_another_judgment_or_a_wish(aside):
    changed = REHEARSAL[0].replace('私は昼休みに郵便局で荷物を送った。', aside)
    assert not _recorded_pairs([(changed, ''), (REHEARSAL[1], '')], 'quoted_speakers')


def test_two_separate_errands_and_an_unnamed_voice_keep_every_plan_root():
    pair = (REHEARSAL[0].replace('先輩「中庭', '私は休憩を取った。「中庭'),
            REHEARSAL[1].replace('先輩「スタジオ', '私は水を飲んだ。先輩「スタジオ'))
    prepared = _prepare([(text, '') for text in pair])
    instructions, material = core.semantic_node_local_v4_wire_messages(prepared, 'PLAN')
    nodes = json.loads(instructions['content'].split('nodesは次の通りです。')[-1])
    packet = dict(schema_version=core._semantic_v4_schema('PLAN'),
                  source_choices_sha256=json.loads(material['content'])['source_choices_sha256'], nodes=nodes)
    plan = core.admit_semantic_node_local_v4_plan_response(prepared, packet)
    for node, note in zip(plan['nodes'], pair, strict=True):
        assert len(node['units']) == 2
        assert all(1 <= len(u['evidence']) <= 4 for u in node['units'])
        assert ''.join(e['quote'] for u in node['units'] for e in u['evidence']) == note
    brief, detail, (first, second) = _views(pair, 'quoted_speakers', SPEAKER_EDGE)
    assert '「中庭でもいい」とありますが、誰の発言かは書かれていません。' in detail
    assert '先輩が「中庭' not in detail
    assert '休憩' not in brief + detail and '水を飲んだ' not in brief + detail
    assert first['title'] == 'スタジオを選んだ' and second['title'] == '体育館を選んだ'
