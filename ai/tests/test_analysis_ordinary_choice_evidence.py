import json

import pytest

import analysis_semantic_map as maps
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.cores.analysis.ordinary_choice_evidence import ordinary_choices
from test_analysis_cumulative import OWNER, source_snapshot


def _read_records(*records):
    snapshot = source_snapshot(len(records), tier='plus')
    for member, (memo, action) in zip(snapshot['members'], records, strict=True):
        member['original'].update(memo=memo, memo_action=action)
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    return prepared, ordinary_choices(prepared, json.loads(prepared.material_json))


@pytest.mark.parametrize(('memo', 'condition', 'action', 'kind'), [
    ('原稿を読み返したくて、私は奥の席を選んだ。', '原稿を読み返したくて', '私は奥の席を選んだ', 'reason'),
    ('原稿を読み返したくて奥の席を選びました。', '原稿を読み返したくて', '奥の席を選びました', 'reason'),
    ('筆跡を残すために、手紙を写真に撮った。', '筆跡を残すために', '手紙を写真に撮った', 'reason'),
    ('手元でも見られるように、昨日は写真を一枚残した。', '手元でも見られるように', '昨日は写真を一枚残した', 'reason'),
    ('翌朝も手元で読めるように、資料をかばんに入れた。', '翌朝も手元で読めるように', '資料をかばんに入れた', 'reason'),
    ('夜は風が強かったから、散歩を見送った。', '夜は風が強かった', '散歩を見送った', 'reason'),
    ('案内を確かめたいから、先に窓口へ電話した。', '案内を確かめたい', '先に窓口へ電話した', 'reason'),
    ('入口が暗いため、私は裏の扉を開いた。', '入口が暗い', '私は裏の扉を開いた', 'reason'),
    ('遅い時間だったので先に連絡しなかった。', '遅い時間だった', '先に連絡しなかった', 'reason'),
    ('予定を一つ取り下げたら、昼食を落ち着いて食べられた。', '昼食を落ち着いて食べられた', '予定を一つ取り下げた', 'observed_after'),
    ('予定は一つ減らしたあと、昼食の時間は静かだった。', '昼食の時間は静かだった', '予定は一つ減らした', 'observed_after'),
    ('夕方の予定を空けていたら、気持ちが落ち着いた。', '気持ちが落ち着いた', '夕方の予定を空けていた', 'observed_after'),
    ('午後に作業を入れずにいたら、少し安心した。', '少し安心した', '午後に作業を入れずにいた', 'observed_after'),
    ('会場を確認したら出入口が絞れたので、明日向かうのが気楽になった。', '出入口が絞れたので、明日向かうのが気楽になった', '会場を確認した', 'observed_after'),
    ('全部を決めずに次の確認日だけ決めたら少し落ち着いた。', '少し落ち着いた', '全部を決めずに次の確認日だけ決めた', 'observed_after'),
    ('無理に予定を全部決めず、小さくやることを一つ決めたら少し落ち着いた。', '少し落ち着いた', '無理に予定を全部決めず、小さくやることを一つ決めた', 'observed_after'),
])
def test_authored_choices_allow_ordinary_purpose_and_observations(memo, condition, action, kind):
    prepared, (choice,) = _read_records((memo, ''))
    assert (choice.condition, choice.action, choice.kind) == (condition, action, kind)
    assert choice.roots == (dict(field=prepared.fields[0][0], quote=memo),)
    assert action.endswith(choice.forms)
    _, evidence = core._semantic_map_evidence(prepared, choice.roots[0])
    assert evidence['scalar_start'] == 0
    assert evidence['scalar_end'] == len(memo)
    assert (choice.choice is None) == (kind == 'observed_after')


def test_adjacent_reason_and_action_can_span_exact_original_fields():
    prepared, choices = _read_records(
        ('朝食を落ち着いて取りたかった。', 'そのため、出発の時刻を遅らせた。'),
        ('閉店時刻を忘れたくなかった。そこで、先に時刻を手帳に書いた。', ''),
        ('私は早い便を選んだ。午後の作業に間に合うからです。', ''),
        ('朝食を落ち着いて取りたかった。', '出発の時刻を遅らせた。'),
    )
    assert [(choice.condition, choice.action) for choice in choices] == [
        ('朝食を落ち着いて取りたかった', '出発の時刻を遅らせた'),
        ('閉店時刻を忘れたくなかった', '先に時刻を手帳に書いた'),
        ('午後の作業に間に合う', '私は早い便を選んだ'),
    ]
    assert len({choice.record for choice in choices}) == 3
    assert all(len(choice.roots) == 2 for choice in choices)
    assert len({root['field'] for root in choices[0].roots}) == 2
    for choice in choices:
        for root in choice.roots:
            assert core._semantic_map_evidence(prepared, root)


def test_observed_after_keeps_an_explicit_sequence_without_guessing_a_reason():
    _, (choice,) = _read_records(
        ('実際には雨が降らなかった。寄り道をやめた。そのあと、家での昼食は穏やかだった。', ''),
        ('寄り道をやめた。家での昼食は穏やかだった。', ''),
    )
    assert choice.kind == 'observed_after'
    assert choice.choice is None
    assert choice.condition == '家での昼食は穏やかだった'
    assert choice.action == '寄り道をやめた'
    assert [root['quote'] for root in choice.roots] == ['寄り道をやめた。', 'そのあと、家での昼食は穏やかだった。']


@pytest.mark.parametrize(('memo', 'action'), [
    ('雨を避けたくて、私は屋根の下を選びたかった。', ''),
    ('雨を避けたくて、私は屋根の下を選ぶことにした。', ''),
    ('雨を避けたくて、姉が屋根の下を選んだ。', ''),
    ('雨を避けたくて、太郎が屋根の下を選んだ。', ''),
    ('雨を避けたくて、昨日、太郎が屋根の下を選んだ。', ''),
    ('姉は雨を避けたくて、屋根の下を選んだ。', ''),
    ('雨を避けたくて、駅で姉が屋根の下を選んだ。', ''),
    ('もし予定を一つ減らしたら、気持ちが落ち着いた。', ''),
    ('予定を一つ減らしたら、気持ちが落ち着くかもしれない。', ''),
    ('予定を一つ減らしたら、あとは手紙を出す予定だった。', ''),
    ('予定を一つ減らしたらよかった。', ''),
    ('出かけなかったら落ち着けた。', ''),
    ('これは次に向けた仮定です。雨を避けたくて、私は屋根の下を選んだ。', ''),
    ('「雨を避けたくて、私は屋根の下を選んだ」と聞いた。', ''),
    ('雨を避けたくて、私は屋根の下を選んだ。', '本当は、屋根の下を選ばなかった。'),
    ('雨を避けたくて、私は屋根の下を選んだ。', '私は屋根の下を選ばなかった。'),
    ('雨を避けたくて、私は屋根の下を選んだ。', '雨を避けたくて、私は屋根の下を選ばなかった。'),
    ('屋根が広かった。ベンチが空いていた。', 'だから、私は奥の席を選んだ。'),
])
def test_preserves_unfinished_third_person_and_contradictory_sources(memo, action):
    _, choices = _read_records((memo, action))
    assert choices == ()
