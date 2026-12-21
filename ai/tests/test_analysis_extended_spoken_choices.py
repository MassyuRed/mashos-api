"""The opening speaker and the owner of the first decision are independent."""
import json

import pytest

import test_analysis_consultation_turns as conversations
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.cores.analysis.quoted_speakers import SPEAKER_EDGE, _read, speaker_choice
from test_analysis_daily_and_repeated_choices import _views
from test_analysis_named_contacts import _prepare
from test_analysis_ordinary_structures import _recorded_pairs


PICNIC = (
    '昼食の相談で、「私は早く食べたいからパンにする」。私は最初にパンに決めた。'
    '妹「外でおにぎりを食べない？」。私はおにぎりに決め直した。'
    '弟「そばもいいね」。最後は体を温めたかったので、私はうどんを選んだ。',
    '昼食の相談で、「お昼はパンにしようよ」。私は最初にパンに決めた。'
    '弟「駅の前にうどん屋さんができたよ」。私はうどんに決め直した。'
    '妹「そばも食べたいな」。最後は景色を楽しみたかったので、私はお弁当を選んだ。',
)

CONCERT = (
    '演奏会の会場の相談で、「駅前のホールなら初めて来る人も迷わずに済むし、楽器を運ぶときも助かると思うよ」。私は最初にホールに決めた。'
    '先輩「中庭で演奏できたら気持ちよさそう」。私は中庭に決め直した。'
    '私は昼休みに郵便局で小包を送った。'
    '「私は費用を節約したいから音楽室がいい」。私は音楽室に決め直した。'
    '後輩「講堂はどうですか？」。私は講堂に決め直した。'
    '私は帰りに図書館で雑誌を返した。'
    '先輩「体育館も借りられるよ」。最後は静かさを優先したかったので、私はスタジオを選んだ。',
    '演奏会の会場の相談で、「ホールは空いている？」。私は最初にホールに決めた。'
    '後輩「文化センターに大きなピアノがありますよ」。私は文化センターに決め直した。'
    '先輩「体育館なら去年も使ったよね」。私は体育館に決め直した。'
    '私は休憩中に水を飲んだ。'
    '「私は駅の前のホールがいいな。演奏を聴いたあとで友達と晩ご飯も一緒に食べて帰りたいし」。私はホールに決め直した。'
    '私は夕方にコンビニで牛乳を買った。'
    '後輩「スタジオも探しましょうか」。私はスタジオに決め直した。'
    '「音楽室に集まるのはどう？」。最後は広さを優先したかったので、私は講堂を選んだ。',
)


def _proposed_plan(prepared):
    instructions, material = core.semantic_node_local_v4_wire_messages(prepared, 'PLAN')
    nodes = json.loads(instructions['content'].split('nodesは次の通りです。')[-1])
    return dict(schema_version=core._semantic_v4_schema('PLAN'),
                source_choices_sha256=json.loads(material['content'])['source_choices_sha256'], nodes=nodes)


def test_opening_quotation_in_the_first_person_is_not_the_writers_reason():
    brief, detail, nodes = _views(PICNIC, 'quoted_speakers', SPEAKER_EDGE)
    assert '早く食べたい' not in brief
    assert '「私は早く食べたいからパンにする」とありますが、誰の発言かは書かれていません。' in detail
    assert '妹が「外でおにぎりを食べない？」' in detail
    assert [n['title'] for n in nodes] == ['うどんを選んだ', 'お弁当を選んだ']
    assert [n['context'][1] for n in nodes] == ['体を温めたかった', '景色を楽しみたかった']
    assert all('早く食べたい' not in n['summary'] for n in nodes)


def test_five_and_six_choices_keep_the_return_to_the_opening_venue(monkeypatch):
    # The short dialogue fixture only sends up to eight sentences. Use
    # the model's actual menu of contiguous turn pairs for this projection.
    monkeypatch.setattr(conversations, 'packet', lambda prepared, _: _proposed_plan(prepared))
    brief, detail, nodes = _views(CONCERT, 'quoted_speakers', SPEAKER_EDGE)
    assert '中庭、音楽室、講堂の順に選び直しました。' in brief
    assert '文化センター、体育館、ホール、スタジオの順に選び直しました。' in brief
    assert '先輩が話したあとに中庭' in detail
    assert '先輩が「体育館も借りられるよ」と話しました。' in detail
    assert '「音楽室に集まるのはどう？」とありますが、誰の発言かは書かれていません。' in detail
    assert '最後に自分がスタジオを選んだのは、静かさを優先したかったからです。' in detail
    assert '最後に自分が講堂を選んだのは、広さを優先したかったからです。' in detail
    assert [n['title'] for n in nodes] == ['スタジオを選んだ', '講堂を選んだ']
    assert [n['context'][1] for n in nodes] == ['静かさを優先したかった', '広さを優先したかった']
    assert '先輩が話したあとに中庭' in nodes[0]['summary']
    assert '文化センター' in nodes[1]['summary'] and '次にホール' in nodes[1]['summary']
    assert all(len(n['summary']) <= 160 for n in nodes)
    assert all(word not in brief + detail + ''.join(n['summary'] for n in nodes)
               for word in ('費用', '郵便局', 'コンビニ', '図書館', '晩ご飯', '休憩中'))
    assert '牛乳を買った' in nodes[1]['explanation']


def test_two_units_hold_eight_distinct_turns_or_errands_without_truncating_the_last_one():
    first = CONCERT[1].replace('私は休憩中に水を飲んだ。', '後輩「庭はどう？」。私は中庭に決め直した。')
    first = first.replace('私は夕方にコンビニで牛乳を買った。', '先輩「公園もいいね」。私は公園に決め直した。')
    assert len(_read(first).decisions) == 8
    planned = _proposed_plan(_prepare([(first, ''), (CONCERT[1], '')]))
    assert [len(unit['evidence']) for node in planned['nodes'] for unit in node['units']] == [4] * 4
    for entry in [first, CONCERT[1]]:
        for extra in ('私は昼休みにお茶を飲んだ。', '先輩「学校はどう？」。私は学校に決め直した。'):
            assert not _read(entry.replace('後輩「文化センター', extra + '後輩「文化センター'))


@pytest.mark.parametrize('pair', [CONCERT, PICNIC], ids=['extended', 'anonymous'])
def test_single_missing_turn_or_errand_still_prevents_a_full_conversation(pair):
    prepared = _prepare([(t, '') for t in pair])
    plan = core.admit_semantic_node_local_v4_plan_response(prepared, _proposed_plan(prepared))
    for n, (node, text) in enumerate(zip(plan['nodes'], pair, strict=True), 1):
        assert len(node['units']) == 2 and all(1 <= len(unit['evidence']) <= 4 for unit in node['units'])
        roots = [('RECORDED', e['quote']) for unit in node['units'] for e in unit['evidence']]
        assert ''.join(s for _, s in roots) == text
        field = dict(record=n, field=n, field_path='memo', text=text, source_role='ORIGINAL_INPUT')
        fields = {'memo': (field, text)}
        assert speaker_choice(n, fields, {n: roots}).roots == (dict(field=n, quote=text),)
        for i, (_, quote) in enumerate(roots):
            assert not speaker_choice(n, fields, {n: roots[:i] + roots[i+1:]})
            assert not speaker_choice(n, fields, {n: roots[:i] + [('PERSON_WISH', quote)] + roots[i+1:]})


@pytest.mark.parametrize('before,after', [
    ('私は最初にホール', '先輩は最初にホール'), ('私は最初にホール', '最初にホール'),
    ('私は音楽室', '後輩は音楽室'), ('私は講堂に決め直した', '私は講堂に決め直すつもりだ'),
    ('私はスタジオを選んだ。', '私はスタジオを選んだ。訂正した。'),
    ('私は昼休みに郵便局で小包を送った。', '私は別の会場を探した。'),
    ('「駅前のホール', '私「駅前のホール'), ('「駅前のホール', '「「駅前のホール'),
])
def test_must_identify_decision_owner_at_each_step(before, after):
    changed = CONCERT[0].replace(before, after)
    assert changed != CONCERT[0]
    assert not _recorded_pairs([(changed, ''), (CONCERT[1], '')], 'quoted_speakers')
