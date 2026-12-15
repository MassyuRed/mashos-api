"""Keep each explicit reason with its own occasion, even in a partial plan."""
import json

import pytest

import analysis_semantic_map as maps
from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates
from test_analysis_cumulative import OWNER, source_snapshot
from test_analysis_ordinary_structures import _choices_for_view, _recorded_pairs


DINNER = (
    ('友人から夕食に誘われた。行くと返事をしたけど、仕事が入って、疲れていたし、翌朝も早かったので', '断った。'),
    ('友人から夕食に誘われた。予定が空いて、久しぶりに会いたかったので', '行くと答えた。'),
)
REQUESTS = (
    ('上司に受付を頼まれた。先約があって、疲れていたし、翌朝も早かったので', '断った。'),
    ('同僚から引っ越しの手伝いを頼まれた。先に予定が入っていたので', '返事を保留した。'),
)


@pytest.mark.parametrize('joined', [True, False])
@pytest.mark.parametrize('entries', [DINNER, REQUESTS])
def test_initial_response_and_every_reason_survive_projection(entries, joined):
    # A replay of the previous RELATIONS prompt must keep its own interpretation.
    assert not _recorded_pairs(entries, 'request_deliberation')
    notes = tuple(t + '、' + a for t, a in entries) if joined else entries
    saved = _choices_for_view('reply_chain', notes)
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert len(plus['edges']) == 1 and plus['edges'] == premium['edges']
    assert all(not n['context'] for n in plus['nodes'])
    for (memo, action), node in zip(entries, premium['nodes'], strict=True):
        assert node['explanation'] == memo + '、' + action
        reason = memo.split('。')[-1].split('けど、')[-1][:-2]
        assert node['context'] == ['選んだ理由', reason]
        assert reason in brief
    if entries == DINNER:
        assert '最初は行くと返事をしましたが、仕事が入って、疲れていたし、翌朝も早かったので、断りました。' in brief
        assert 'いったん行くと返事をしました。その後、断った理由は、仕事が入ったこと、疲れていたこと、そして翌朝が早いことです。' in detail
        assert '別のときに行くと答えたのは、予定が空いて、久しぶりに会いたかったからです。' in detail
        assert '行きました' not in brief + detail
        assert [n['title'] for n in premium['nodes']] == ['最初は行くと返事をしたが、その後断った', '行くと答えた']
    else:
        assert '共通する理由は、先に入っていた予定です。' in detail
        assert '疲れていたことに加え、翌朝が早いこともあって、断りました。' in detail
        assert '同僚から引っ越しの手伝いを頼まれたときは、返事を保留しました。' in detail
        assert [n['title'] for n in premium['nodes']] == [
            '上司に受付を頼まれたときは断った', '同僚から引っ越しの手伝いを頼まれたときは返事を保留した']
    assert map_projection_for_plan(saved, 'plus') == (plus, brief)
    saved['nodes'][1]['explanation'] = saved['nodes'][0]['explanation']
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


def test_two_shared_reasons_do_not_hide_the_third_or_turn_the_wish_into_a_motive():
    notes = (
        ('友人から花見に誘われた。会いたかったけど、先約があって翌朝も早かったし疲れていたので', '断った。'),
        ('知人に散歩に誘われた。翌朝が早くて、先約もあったし、体調も悪かったので', '断った。'),
    )
    saved = _choices_for_view('reply_chain', notes)
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert '共通する理由は、先に入っていた予定と、翌朝が早いことです。' in detail
    assert '会いたかったけれど、疲れていたこともあって、断りました。' in detail
    assert '知人から散歩に誘われたときは、体調が悪かったこともあって、断りました。' in detail
    assert [n['context'][1] for n in premium['nodes']] == [
        '先約があって翌朝も早かったし疲れていた', '翌朝が早くて、先約もあったし、体調も悪かった']
    assert len({n['title'] for n in premium['nodes']}) == 2


def test_different_reasons_for_the_same_request_do_not_require_a_shared_motive():
    notes = (
        ('上司に受付を頼まれた。時間に余裕がなくて、疲れていたので', '断った。'),
        ('上司に受付を頼まれた。時間に余裕があって、手伝いたかったから', '引き受けた。'),
    )
    saved = _choices_for_view('reply_chain', notes)
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert '断ったのは、時間に余裕がなくて、疲れていたからです。' in detail
    assert '引き受けたのは、時間に余裕があって、手伝いたかったからです。' in detail
    assert not _recorded_pairs((notes[0], DINNER[1]), 'reply_chain')
    assert not _recorded_pairs((notes[0], ('上司に受付を頼まれた。疲れていたし、時間に余裕がなかったので', '断った。')), 'reply_chain')


@pytest.mark.parametrize('reason', [
    '行くと返事するつもりだったけど、仕事が入って、疲れていたし、翌朝も早かったので',
    '姉が行くと返事をしたけど、仕事が入って、疲れていたし、翌朝も早かったので',
    '行くと返事をしたけど、仕事が入って、相手が疲れていたし、翌朝も早かったので',
    '行くと返事をしたけど、仕事が入って、疲れていたらしいし、翌朝も早かったので',
    '行くと返事をしたけど、仕事が入って、疲れていなかったし、翌朝も早かったので',
    '行くと返事をしたけど、仕事が入って、疲れていたし、翌朝も早かった。',
    '行くと返事をしたけど、先約がなくなって、先約もあったし、疲れていたので',
    '予定が空いて、仕事が入って、疲れていたので',
    '時間に余裕があって、疲れていたし、時間に余裕がなかったので',
    '先約があって、翌朝が早かったし、先に予定が入っていたので',
    '疲れていて、翌朝が早かったし、たぶん仕事が入ったので',
])
def test_no_partial_reading_of_a_denial_conflict_other_actor_or_prediction(reason):
    assert not _recorded_pairs((('友人から夕食に誘われた。' + reason, '断った。'), DINNER[1]), 'reply_chain')


@pytest.mark.parametrize('missing,disputed,found', [(3, False, True), (1, False, False), (3, True, False), (4, False, False)])
def test_only_the_omitted_reason_between_confirmed_event_and_action_is_recoverable(missing, disputed, found):
    snapshot = source_snapshot(2, tier='plus')
    for row, (memo, action) in zip(snapshot['members'], DINNER, strict=True):
        row['original'].update(memo=memo, memo_action=action, category=['友人'])
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    nodes = []
    for field in material['fields']:
        number, text = field['field'], field['text']
        if number == missing == 4:
            continue
        if number == missing:
            text = core._semantic_qualification_spans(text)[0]
        unit = dict(source_mode='RECORDED', unknowns=[], evidence=[dict(field=number, quote=text)])
        if disputed and number == missing:
            unit['unknowns'] = [dict(source_field=number, source_quote=text)]
        nodes.append(dict(node_id=f'n{number}', perspective='SELF', units=[unit]))
    candidates = ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('reply_chain'))
    assert any(c['connection'] for c in candidates) == found
    if found:
        assert '予定が空いて、久しぶりに会いたかった' in candidates[0]['visible']['description']
