"""Recover only the writer's own sequence between attributed decisions."""
import json

import pytest

import test_analysis_consultation_turns as conversations
from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.cores.analysis.quoted_speakers import SPEAKER_EDGE, _read, speaker_choice
from test_analysis_daily_and_repeated_choices import _views
from test_analysis_extended_spoken_choices import _proposed_plan
from test_analysis_named_contacts import _prepare


MEETING = (
    '待ち合わせ場所の相談で、姉「駅なら分かりやすいよ」。私は最初に駅に決めた。'
    '「公園はどう？」。その後、公園に決め直した。'
    '「カフェは？」。次にカフェに決め直した。'
    '「駅に戻す？」。私は最後に図書館を選んだ。',
    '待ち合わせ場所の相談で、兄「駅は近いよ」。私は最初に駅に決めた。'
    '「図書館は？」。次に図書館に決め直した。'
    '「広場はどう？」。その後、広場に決め直した。'
    '「駅の方がいい？」。私は最後にカフェを選んだ。',
)

EXHIBIT = (
    '写真展の会場の相談で、「隣の美術館には大きな窓もあるよ」。私は最初に美術館に決めた。'
    '「公民館はどう？」。その後、公民館に決め直した。'
    '「ギャラリーは？」。次にギャラリーを選び直した。'
    '私は昼休みにお茶を飲んだ。'
    '先輩「学校なら教室も借りられる」。私は学校に決め直した。'
    '「中庭はどう？」。その後、中庭に決め直した。'
    '後輩「私は駅の近くがいい」。最後は明るさを優先したかったので、私はホールを選んだ。',
    '写真展の会場の相談で、「駅前の美術館はどうかな」。私は最初に美術館に決めた。'
    '「講堂はどう？」。その後、講堂に決め直した。'
    '「ホールは？」。次にホールを選び直した。'
    '私は休憩中にコーヒーを飲んだ。'
    '後輩「体育館なら空いていましたよ」。私は体育館に決め直した。'
    '「美術館はどう？」。次に美術館に決め直した。'
    '先輩「私は学校がいいと思う」。最後は広さを優先したかったので、私は文化センターを選んだ。',
)


def test_unnamed_questions_and_revisions_keep_what_changed_but_do_not_invent_a_reason(monkeypatch):
    monkeypatch.setattr(conversations, 'packet', lambda prepared, _: _proposed_plan(prepared))
    saved = conversations._save([(note, '') for note in MEETING], reading='quoted_speakers')
    free, _ = map_projection_for_plan(saved, 'free')
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert [n['title'] for n in premium['nodes']] == ['図書館を選んだ', 'カフェを選んだ']
    assert all(not n['context'] for n in free['nodes'] + plus['nodes'])
    assert '公園、カフェの順に選び直し、最後に図書館を選びました。' in brief
    assert '図書館、広場の順に選び直し、最後にカフェを選びました。' in brief
    assert '姉が「駅なら分かりやすいよ」' in detail and '兄が「駅は近いよ」' in detail
    assert detail.count('誰の発言か') == 2
    assert '姉が「公園' not in detail and '兄が「図書館' not in detail
    assert premium['edges'] == plus['edges'] and premium['edges'][0]['label'] == SPEAKER_EDGE
    assert [n['context'] for n in premium['nodes']] == [
        ['直前の選択', 'カフェに決め直した'], ['直前の選択', '広場に決め直した']]
    assert all(n['context'][1] in n['explanation'] for n in premium['nodes'])
    assert '分かりやすい' not in brief and '近い' not in brief
    for tier, graph, text in [('plus', plus, brief), ('premium', premium, detail)]:
        assert [n['explanation'] for n in graph['nodes']] == list(MEETING)
        assert map_projection_for_plan(json.loads(json.dumps(saved)), tier) == (graph, text)


def test_spoken_questions_and_interrupted_revisions_stay_with_their_original_sequence(monkeypatch):
    monkeypatch.setattr(conversations, 'packet', lambda prepared, _: _proposed_plan(prepared))
    brief, detail, (a, b) = _views(EXHIBIT, 'quoted_speakers', SPEAKER_EDGE)
    assert '公民館、ギャラリー、学校、中庭の順に選び直しました。' in brief
    assert '講堂、ホール、体育館、美術館の順に選び直しました。' in brief
    assert '後輩が「私は駅の近くがいい」と話しました。' in detail
    assert '最後に自分がホールを選んだのは、明るさを優先したかったからです。' in detail
    assert '先輩が「私は学校がいいと思う」と話しました。' in detail
    assert '先輩が話したあと、自分は学校、中庭の順に選び直しました。' in a['summary']
    assert '後輩が話したあと、自分は体育館、美術館の順に選び直しました。' in b['summary']
    assert '最後に自分が文化センターを選んだのは、広さを優先したかったからです。' in detail
    assert a['context'] == ['選んだ理由', '明るさを優先したかった']
    assert b['context'] == ['選んだ理由', '広さを優先したかった']
    assert all(word not in brief + detail + a['summary'] + b['summary'] for word in ('お茶', 'コーヒー', '次に公民館、次に'))
    assert '駅の近く' not in a['summary'] and '学校' not in b['summary']


@pytest.mark.parametrize('question, order', [
    ('公園はどうですか？', 'それから'), ('公園でどう？', '続いて'),
    ('公園はどうかな？', 'そのあと'), ('公園は?', '今度は'),
])
def test_follow_up_question_matches_the_full_option_name(question, order):
    changed = MEETING[0].replace('公園はどう？', question).replace('その後、', order + '、')
    assert _read(changed).decisions == _read(MEETING[0]).decisions
    assert not _read(changed.replace(question, '駅前の' + question))


@pytest.mark.parametrize('before, after', [
    ('私は最初に駅', '最初に駅'), ('私は最後に図書館', '最後に図書館'),
    ('その後、公園に', 'その後、兄は公園に'), ('その後、公園に', '公園に'),
    ('その後、公園に', 'その後、広さを優先したかったので、公園に'),
    ('その後、公園に決め直した', 'その後、公園に決めた'),
    ('その後、公園に決め直した', 'その後、公園に決め直す予定だ'),
    ('「公園はどう？」', '兄「公園はどう？」'), ('「公園はどう？」', '「私は公園がいい」'),
    ('「公園はどう？」', '「広場はどう？」'), ('「公園はどう？」', '「お母さんは公園がいい？」'),
    ('「公園はどう？」', '私は昼休みに水を飲んだ。「公園はどう？」'),
])
def test_omission_cannot_cross_another_speaker_errand_or_intent(before, after):
    changed = MEETING[0].replace(before, after)
    assert changed != MEETING[0]
    assert not _read(changed)


def test_only_recognise_a_revision_if_all_questions_and_explicit_decisions_are_covered():
    prepared = _prepare([(t, '') for t in EXHIBIT])
    plan = core.admit_semantic_node_local_v4_plan_response(prepared, _proposed_plan(prepared))
    for n, (node, text) in enumerate(zip(plan['nodes'], EXHIBIT, strict=True), 1):
        citations = [('RECORDED', e['quote']) for u in node['units'] for e in u['evidence']]
        assert ''.join(q for _, q in citations) == text
        field = dict(record=n, field=n, field_path='memo', text=text, source_role='ORIGINAL_INPUT')
        assert speaker_choice(n, {'memo': (field, text)}, {n: citations})
        for i in range(len(citations)):
            partial = citations[:i] + citations[i+1:]
            assert not speaker_choice(n, {'memo': (field, text)}, {n: partial})
