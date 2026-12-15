"""A reason follows, and belongs to, the writer's own completed reply."""
import pytest

from analysis_cumulative_service import map_projection_for_plan
from test_analysis_ordinary_structures import _choices_for_view, _recorded_pairs
from test_analysis_reply_chains import DINNER


RECEPTION = (
    ('上司に受付を頼まれた。引き受けたのは、部下として応じるべきだと思ったから。', ''),
    ('友人から受付を頼まれた。引き受けたのは、自分からやってみたかったから。', ''),
)
TRIP = (
    ('友人から旅行に誘われた。断ったのは、先約があったから。', ''),
    ('友人から旅行に誘われた。行くと答えたのは、久しぶりに会いたかったから。', ''),
)


@pytest.mark.parametrize('notes', [RECEPTION, TRIP])
def test_owner_reason_and_reply_stay_together_in_the_saved_graph_and_both_views(notes):
    assert not _recorded_pairs(notes, 'reply_chain')
    saved = _choices_for_view('reply_explanation', notes)
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    axis, = saved['overview']['primary_structures']
    edge, = saved['edges']
    assert edge['explanation'] == saved['overview']['summary'] == axis['description']
    assert plus['edges'] == premium['edges'] and all(not n['context'] for n in plus['nodes'])
    for node, (text, _) in zip(premium['nodes'], notes, strict=True):
        assert node['explanation'] == text
        reason = text.split('のは、')[-1].removesuffix('から。')
        assert node['context'] == ['選んだ理由', reason]
        assert reason in brief and reason in edge['explanation']
    if notes == RECEPTION:
        assert '上司に頼まれたときは「部下として応じるべきだと思った」と、友人から頼まれたときは「自分からやってみたかった」' in brief
        assert '上司に受付を頼まれたときは、「部下として応じるべきだ」と考えて引き受けました。' in detail
        assert '友人から受付を頼まれたときは、自分からやってみたいという気持ちで引き受けました。' in detail
        assert [n['title'] for n in premium['nodes']] == ['上司に受付を頼まれて引き受けた', '友人から受付を頼まれて引き受けた']
    else:
        assert '先約があったので、断りました。' in brief
        assert '久しぶりに会いたかったので、行くと答えました。' in brief
        assert '別のときに行くと答えたのは、久しぶりに会いたかったからです。' in detail
        assert '行きました' not in brief + detail
    assert map_projection_for_plan(saved, 'plus') == (plus, brief)
    saved['nodes'][1]['explanation'] = saved['nodes'][0]['explanation']
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


def test_shared_storage_keeps_the_second_reason_even_before_plan_projection():
    legacy = _choices_for_view('reply_chain', DINNER)
    current = _choices_for_view('reply_explanation', DINNER)
    assert current['overview']['primary_structures'] == legacy['overview']['primary_structures']
    for field in (current['overview']['summary'], current['edges'][0]['explanation']):
        assert '仕事が入って、疲れていたし、翌朝も早かった' in field
        assert '予定が空いて、久しぶりに会いたかった' in field
    for tier in ('plus', 'premium'):
        current_graph, current_body = map_projection_for_plan(current, tier)
        legacy_graph, legacy_body = map_projection_for_plan(legacy, tier)
        # These are different saved artifacts with identical visible data.
        assert current_body == legacy_body
        assert current_graph == dict(legacy_graph, projection_of=current_graph['projection_of'])


def test_different_settings_and_reason_order_do_not_merge_requesters():
    notes = (
        ('職場では上司に受付を頼まれた。引き受けた理由は、部下として応じるべきだと思ったからです。', ''),
        ('私生活では友人に受付を頼まれた。先約があったので', '断った。'),
    )
    saved = _choices_for_view('reply_explanation', notes)
    graph, text = map_projection_for_plan(saved, 'premium')
    assert '職場では上司に受付を頼まれました。' in text
    assert '私生活では友人に受付を頼まれました。' in text
    assert [n['context'][1] for n in graph['nodes']] == ['部下として応じるべきだと思った', '先約があった']
    assert graph['nodes'][0]['explanation'] == notes[0][0]


@pytest.mark.parametrize('ending', ['から。', 'からだ。', 'からです。'])
def test_separate_sentence_needs_an_explicit_link(ending):
    entry = ('友人から旅行に誘われた。行くと答えた。久しぶりに会いたかった' + ending, '')
    pair, = _recorded_pairs((TRIP[0], entry), 'reply_explanation')
    assert pair['scenes'][1][-1] == entry[0]


@pytest.mark.parametrize('other', [
    '兄が行くと答えたのは、久しぶりに会いたかったから。',
    '行くと答えようと思ったのは、久しぶりに会いたかったから。',
    '行くと答える予定なのは、久しぶりに会いたかったから。',
    '行くと答えたのは、母が久しぶりに会いたかったから。',
    '行くと答えたのは、久しぶりに会いたかったからかもしれない。',
    '行くと答えたのは、久しぶりに会いたかったからと聞いた。',
    '行くと答えた。久しぶりに会いたかった。',
    '行くと答えた。先約があったから。違う話だった。',
    '映画に行ったのは、久しぶりに会いたかったから。',
    '行くと答えたのは、疲れていたし、姉に先約があったから。',
])
def test_partial_statements_cannot_supply_an_unrecorded_reason_or_change_the_actor(other):
    assert not _recorded_pairs((TRIP[0], ('友人から旅行に誘われた。' + other, '')), 'reply_explanation')


def test_an_exact_three_sentence_memo_replays_the_same_choices_as_separate_sentences():
    import analysis_semantic_map as maps
    from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
    from test_analysis_cumulative import OWNER, source_snapshot
    from test_analysis_v24_direct_capacity_recovery import bind_reply

    original = '上司に受付を頼まれた。引き受けた。部下として応じるべきだと思ったからだ。'
    snapshot = source_snapshot(1, tier='plus')
    snapshot['members'][0]['original'].update(memo=original, memo_action='', category=['仕事'])
    parent = maps.prepare_semantic_map(OWNER, snapshot, prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE,
                                       primary_structures='karen.v3')
    leaf = core.prepare_semantic_leaf(parent, (parent.frozen.members[0].saved_record_ref,))
    messages = core.semantic_node_local_v4_wire_messages(leaf, 'PLAN')
    _, _, authored = bind_reply(messages)
    unit = authored['nodes'][0]['units'][0]
    unit['evidence'] = [dict(field=1, quote=original)]
    plan = core.admit_semantic_node_local_v4_plan_response(leaf, authored)
    assert unit['evidence'] == [dict(field=1, quote=original)]
    parts = core._semantic_qualification_spans(original)
    assert plan['nodes'][0]['units'][0]['evidence'] == [dict(field=1, quote=text) for text in parts]
    unit['evidence'] = [dict(field=1, quote=text.rstrip('。')) for text in parts]
    assert core.admit_semantic_node_local_v4_plan_response(leaf, authored) == plan
    for field, text in [(2, original), (1, original.replace('上司', '友人')),
                        (1, original.replace('思った', '思わなかった')), (1, original[1:])]:
        unit['evidence'] = [dict(field=field, quote=text)]
        with pytest.raises(core.AnalysisSemanticMapError):
            core.admit_semantic_node_local_v4_plan_response(leaf, authored)


@pytest.mark.parametrize('entries', [RECEPTION, TRIP])
def test_compact_history_uses_the_three_numbered_passages_without_moving_the_reason(monkeypatch, entries):
    import test_analysis_merge_scoped_commitments as history
    from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core

    # The compact writer selects three menu items instead of emitting
    # an unavailable identifier for an entire three-sentence memo.
    packet = history.packet

    def select_sentences(stage, nodes):
        return packet(stage, [[[(field, span) for field, text in unit
                                for span in core._semantic_qualification_spans(text)]
                               for unit in units] for units in nodes])

    monkeypatch.setattr(history, 'packet', select_sentences)
    notes = tuple((text.replace('のは、', '。'), '') for text, _ in entries)
    saved = _choices_for_view('reply_explanation', notes)
    premium, _ = map_projection_for_plan(saved, 'premium')
    for node, (memo, _) in zip(premium['nodes'], notes, strict=True):
        assert node['explanation'] == memo
        assert node['context'] == ['選んだ理由', memo.split('。')[2].removesuffix('から')]
