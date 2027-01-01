import asyncio
import hashlib
import json
from unittest.mock import AsyncMock
from uuid import UUID

import httpx
import pytest

import analysis_job_progress
import health_consent_guard as consent_guard
import analysis_merge_wire as wire
import analysis_semantic_map as maps
from analysis_cumulative_service import ensure_map, map_projection_for_plan, map_response_for_renderer
from analysis_model_source import SEMANTIC_OCCURRENCE_V24_9B_MODEL, SelfHostedSemanticAnalysisModelSource
from analysis_plan_source_choices import restore_view
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.cores.analysis.structure_continuity import REVIEW_KEY, valid_axis_proof
from test_analysis_commitment_distinction import ACTION
from test_analysis_cumulative import OWNER, source_snapshot
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import _merge_snapshot, choice_sql_source as choice_sql_source, merge_artifact, response
from test_analysis_v24_direct_capacity_recovery import bind_reply


@pytest.fixture
def synthetic_map_owner(monkeypatch):
    """Bind only this fixture's owner for the isolated mock model requests."""
    async def receipt(name, args, **kwargs):
        assert name == 'emlis_server_health_consent' and args == {'p_user_id': OWNER}
        return httpx.Response(200, json=dict(version='test-only', revision=1, granted=True))

    monkeypatch.setattr(consent_guard, 'sb_post_rpc', receipt)
    token = consent_guard.bind_owner(OWNER, 'test-only', 1)
    try:
        yield
    finally:
        consent_guard.reset_owner(token)


WRITTEN_TIMES = ('窓口が開いていたときは、私は手渡しを選びました。',
                 '午後に窓口が閉まっていた時は、私は手渡しを選びませんでした。')
WRITTEN_ORDERS = (('掲示を確かめる前は、', '私は夕方の枠を選びませんでした。'),
                  ('掲示を確かめた後は、', '私は夕方の枠を選びました。'))
WRITTEN_ROLE_APPRAISALS = (
    ('展示室では、私は案内係を、すべての質問に答える役だと思っていました。', '私は質問に一人で答えました。'),
    ('資料室では、私は案内係を、質問を担当者につなぐ役だと捉えました。', '私は質問を担当者に伝えました。'),
)


def _bind_ordinarily(stage, artifact, *, commitment=False, ordinary=True, ordinary_reading='original'):
    version = artifact['merge_wire_version']
    plan = nodes = None
    for receipt in artifact['phases']:
        phase = receipt['phase']
        messages = core.semantic_node_local_v4_wire_messages(stage, phase, plan=plan, nodes=nodes)
        packet = wire.response_codec(messages).decode(json.loads(receipt['raw']))
        if phase == 'PLAN':
            plan = core.admit_semantic_node_local_v4_plan_response(stage, packet, merge_anchors=True,
                merge_action_sources=True, context_sources=True, distinct_context_sources=True,
                speaker_context_sources=True, attributed_context_sources=True)
        elif phase == 'NODES':
            nodes = core.admit_semantic_node_local_v4_nodes_response(stage, plan, packet,
                                                                   bound_titles=True, ordered_titles=True)
        else:
            if commitment:
                bound = core.semantic_node_local_v4_commitment_distinction_messages(stage, plan, nodes, messages,
                                                                                   wire_version=version)
                assert bound is not messages
                messages = bound
            if ordinary:
                variants = dict(core.semantic_node_local_v4_ordinary_structure_variants(stage, plan, nodes, messages,
                                                                                         wire_version=version))
                messages = variants[ordinary_reading]
            receipt['messages_sha256'] = core.semantic_map_hash(messages)
            receipt['logical_messages_sha256'] = core.semantic_map_hash(wire.legacy_messages(messages))
            receipt['raw'] = wire.compact_json(wire.response_codec(messages).encode(packet))
            receipt['raw_sha256'] = hashlib.sha256(receipt['raw'].encode()).hexdigest()
    return artifact


def test_completed_actions_under_distinct_ordinary_conditions_compile_as_a_plus_comparison():
    snapshot = source_snapshot(2, tier='plus')
    notes = ('時刻表をもう一度見たくて、私は海側の席を選んだ。',
             '窓の外を撮るために、私は海側の席を選んだ。')
    for row, note in zip(snapshot['members'], notes, strict=True):
        row['original'].update(memo=note, memo_action='')
    stage = _merge_snapshot(snapshot)
    older = merge_artifact(stage, source_reading=True)
    assert not core.assemble_semantic_node_local_v4(stage, older)['overview']['primary_structures']
    new = _bind_ordinarily(stage, merge_artifact(stage, source_reading=True))
    result = core.build_semantic_stage(stage, response(stage, new))
    projection = result.artifact.safe_projection(authenticated_owner_scope=OWNER)
    axis, = projection['overview']['primary_structures']
    assert axis['scope'] == 'across_records'
    assert '時刻表をもう一度見たくて' in axis['description']
    assert '窓の外を撮るために' in axis['description']
    assert projection['edges'][0]['relation_kind'] == 'CONTEXT_CONTRAST'
    assert result.coverage['mapped_count'] == 2
    plus, text = map_projection_for_plan(projection, 'plus')
    assert plus['overview']['primary_structures'] == [{key: value for key, value in axis.items() if key != 'criterion'}]
    assert axis['title'] in text
    review = result.artifact.private_evidence()['graph']['meaning_review']
    proof, = review[REVIEW_KEY]
    assert valid_axis_proof(proof)
    assert not proof['contrasts'][0]['different_choices']
    assert len(proof['records']) == 2


@pytest.mark.parametrize('punctuated', [True, False])
def test_watashi_map_compares_completed_choices_split_across_the_input_fields(punctuated):
    snapshot = source_snapshot(2, tier='plus')
    first_marker, second_marker = ('ので、', 'ため、') if punctuated else ('ので', 'ので')
    records = (
        (f'窓際で音の変化を確かめたかった。外の音が小さかった{first_marker}',
         '私は窓側の席を選びました。そこで録音を聞き直しました。'),
        (f'録音の小さい音も拾って聞きたい。外の工事音が続いていた{second_marker}',
         '私は窓側の席を選びませんでした。入口側で録音を聞きました。'),
    )
    for row, (thought, action) in zip(snapshot['members'], records, strict=True):
        row['original'].update(memo=thought, memo_action=action)
    stage = _merge_snapshot(snapshot)
    older = merge_artifact(stage, source_reading=True)
    assert not core.assemble_semantic_node_local_v4(stage, older)['overview']['primary_structures']
    artifact = _bind_ordinarily(stage, merge_artifact(stage, source_reading=True),
                                ordinary_reading='original' if punctuated else 'unpunctuated_reason')
    result = core.build_semantic_stage(stage, response(stage, artifact))
    projection = result.artifact.safe_projection(authenticated_owner_scope=OWNER)
    axis, = projection['overview']['primary_structures']
    assert axis['scope'] == 'across_records'
    assert '外の音が小さかったため、窓側の席を選びました。' in axis['description']
    assert '外の工事音が続いていたため、窓側の席を選びませんでした。' in axis['description']
    assert 'そこで録音を聞き直し' not in axis['description']
    assert projection['edges'][0]['relation_kind'] == 'CONTEXT_CONTRAST'
    proof, = result.artifact.private_evidence()['graph']['meaning_review'][REVIEW_KEY]
    assert valid_axis_proof(proof)
    assert len(proof['records']) == 2


@pytest.mark.parametrize('thought, action', [
    ('外の音が小さかった。', '私は窓側の席を選びました。'),
    ('外の音が小さかったので。録音の時刻を確認した。', '私は窓側の席を選びました。'),
    ('外の音が小さかったので', '姉が窓側の席を選びました。'),
    ('外の音が小さかったので', '私は窓側の席を選ぶつもりでした。'),
])
def test_unpunctuated_reason_does_not_join_unqualified_action_or_unconnected_fields(thought, action):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_choice_evidence import ordinary_choices

    snapshot = source_snapshot(2, tier='plus')
    for row in snapshot['members']:
        row['original'].update(memo=thought, memo_action=action)
    stage = _merge_snapshot(snapshot)
    assert not ordinary_choices(stage, json.loads(stage.material_json), allow_unpunctuated_reason=True)


@pytest.mark.parametrize('text', (
    'もし窓口が開いていたときは、私は手渡しを選びました。',
    '窓口が開いているときは、私は手渡しを選びます。',
    '窓口が開いていたときは、私は手渡しを選ぶつもりでした。',
    '窓口が開いていたときは、友人は手渡しを選びました。',
    '窓口が開いていたときは、手渡しを選びました。',
    '以下は架空の例です。窓口が開いていたときは、私は手渡しを選びました。',
))
def test_written_time_keeps_existing_action_qualification_guards(text):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_choice_evidence import ordinary_choices

    snapshot = source_snapshot(2, tier='plus')
    for row in snapshot['members']:
        row['original'].update(memo=text, memo_action='')
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    assert not ordinary_choices(prepared, json.loads(prepared.material_json), allow_written_time=True)


@pytest.mark.parametrize(('thought', 'action'), (
    ('もし掲示を確かめた後は、', '私は夕方の枠を選びました。'),
    ('たぶん掲示を確かめた後は、', '私は夕方の枠を選びました。'),
    ('掲示を確かめた後は。別の出来事も思い出した。', '私は夕方の枠を選びました。'),
    ('掲示を確かめた後は、', '別の人も来ました。私は夕方の枠を選びました。'),
    ('掲示を確かめた後は、', '同僚は夕方の枠を選びました。'),
    ('掲示を確かめた後は、', '私は夕方の枠を選ぶつもりでした。'),
))
def test_written_order_requires_same_source_boundary_and_actual_self_choice(thought, action):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_choice_evidence import ordinary_choices

    snapshot = source_snapshot(2, tier='plus')
    for row in snapshot['members']:
        row['original'].update(memo=thought, memo_action=action)
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    assert not ordinary_choices(prepared, json.loads(prepared.material_json), allow_written_order=True)


@pytest.mark.parametrize(('thought', 'action'), (
    ('展示室では、同僚は案内係を、すべての質問に答える役だと思っていました。', '私は質問に一人で答えました。'),
    (WRITTEN_ROLE_APPRAISALS[0][0], '私は廊下を掃除しました。'),
    (WRITTEN_ROLE_APPRAISALS[0][0], '私は質問に答えるつもりでした。'),
    (WRITTEN_ROLE_APPRAISALS[0][0], '父は質問に一人で答えました。'),
    ('展示室では、案内係はすべての質問に答える役と決まっていました。', '私は質問に一人で答えました。'),
    ('もし展示室では、私は案内係を、すべての質問に答える役だと思っていました。', '私は質問に一人で答えました。'),
    ('架空の話し合いでは、私は案内係を、すべての質問に答える役だと思っていました。', '私は質問に一人で答えました。'),
    ('上司から聞いた話では、私は案内係を、すべての質問に答える役だと思っていました。', '私は質問に一人で答えました。'),
))
def test_role_appraisal_requires_the_writers_own_view_and_reported_action_on_the_same_topic(thought, action):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_choice_evidence import ordinary_choices

    snapshot = source_snapshot(2, tier='plus')
    for row in snapshot['members']:
        row['original'].update(memo=thought, memo_action=action)
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    assert not ordinary_choices(prepared, json.loads(prepared.material_json), allow_role_appraisal=True)


@pytest.mark.parametrize('difference', ('view', 'label', 'expression'))
def test_role_appraisal_can_compare_different_written_views_with_the_same_action(difference):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates

    snapshot = source_snapshot(2, tier='plus')
    first = '午前の話し合いでは、私は記録係を、経過を詳しく書く役だと思っていました。'
    second = '夕方の話し合いでは、私は記録係を、経過をあとで共有する役だと捉えました。'
    if difference == 'label':
        second = second.replace('記録係', '当番係')
    if difference == 'expression':
        second = first.replace('午前', '夕方').replace('思っていました', '捉えました')
    for row, thought in zip(snapshot['members'], (first, second), strict=True):
        row['original'].update(memo=thought, memo_action='私は経過をノートに書きました。')
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    candidates = ordinary_structure_candidates(prepared, json.loads(prepared.material_json), [],
                                               allow_role_appraisal=True)
    if difference == 'view':
        comparison, = candidates
        assert comparison['visible']['scope'] == 'across_records'
        assert comparison['comparison'] is False
        assert first in comparison['visible']['description'] and second in comparison['visible']['description']
    else:
        assert not candidates


FIELD_TIMES = (
    ('舞台袖が空いていたときは、', '私は照明の点検を引き受けました。'),
    ('舞台袖に機材が積まれていた時は、', '私は照明の点検を引き受けませんでした。'),
)


@pytest.mark.parametrize('thought, action, expected', [
    ('空きがあったときは', '私は受付を引き受けました。', 1),
    ('搬入が始まる前は', '私は受付を引き受けました。', 1),
    ('空きがあった。', '私は受付を引き受けました。', 0),
    ('空きがあったときは、', '父は受付を引き受けました。', 0),
    ('空きがあったときは、', '私は受付を引き受けたいです。', 0),
    ('たぶん空きがあったときは、', '私は受付を引き受けました。', 0),
])
def test_field_boundary_timing_needs_an_open_clause_and_completed_personal_action(thought, action, expected):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_choice_evidence import ordinary_choices
    snapshot = source_snapshot(2, tier='plus')
    for member in snapshot['members']:
        member['original'].update(memo=thought, memo_action=action)
    stage = _merge_snapshot(snapshot)
    found = ordinary_choices(stage, json.loads(stage.material_json), allow_field_time=True)
    assert len(found) == expected * 2
    assert all(len(entry.roots) == 2 for entry in found)


SHARED_ROLE_ACTIONS = (
    ('午前の当番では、私は連絡係を、予定を確かめる役だと思っていました。', '予定を確かめました。'),
    ('夕方の当番では、私は連絡係を、予定を伝える役だと捉えました。', '予定を伝えました。'),
)
ROLE_IN_SETTING = (
    ('読書会では、進行役は順番を決める役だと思っていました。', '順番を決めました。'),
    ('読書会では、進行役は意見を整理する役だと捉えました。', '意見を整理しました。'),
)
SETTING_DECISIONS = (
    ('仕事では、予定が詰まっていた日も、私は依頼を引き受けました。', ''),
    ('私生活では、予定が詰まっていた日は、私は依頼を断りました。', ''),
)
AVAILABILITY_REASONS = (
    ('時間に余裕があったから', '資料の確認を引き受けた'),
    ('時間に余裕がなかったから', '資料の確認を断った'),
)
EVENT_STATES = (
    ('発表の前は緊張していた', '資料を説明した'),
    ('発表の前は落ち着いていた', '資料を説明した'),
)
ACTION_APPRAISALS = (
    ('練習に参加するのが怖かった。', '練習に参加した。'),
    ('練習に参加するのが楽しみだった。', '練習に参加した。'),
)
ACTION_CONTRAST = (
    ('手紙を書くのが不安だった。', '手紙を書きました。'),
    ('手紙を書くのは不安でした。', '手紙を書かなかった。'),
)
ACTION_STRENGTHS = (('練習に参加するのが不安だった。', '練習に参加した。'),) * 2
ACTION_REACTIONS = (
    ('手紙を書いてほっとした。', '手紙を書いた。'),
    ('手紙を書いて寂しくなった。', '手紙を書いた。'),
)
TIMED_APPRAISALS = (
    ('朝は本を読むのが楽しみだった。', '本を読んだ。'),
    ('夜は本を読むのがつらかった。', '本を読んだ。'),
)
MEMO_REACTIONS = (('写真を見て嬉しかった。', ''), ('写真を見て寂しくなった。', ''))
MEMO_WISHES = (('日記を書きたかった。日記を書いた。', ''), ('日記を書きたかった。日記を書かなかった。', ''))


@pytest.mark.parametrize('variant', (
    'reaction', 'polite', 'voiced', 'compound', 'time', 'mixed_fields', 'wishes', 'split', 'separate_wish', 'shared_prefix',
    'wish_only', 'wish_as_act', 'plan', 'other_action', 'other_target', 'other_actor', 'hearsay', 'unsure',
    'negative', 'correction', 'unmatched', 'different_category', 'same_state', 'duplicate', 'other_field',
    'observed', 'unknown', 'partial', 'no_actual', 'conflicting', 'appraisal_only', 'no_verb',
))
def test_memo_experience_never_supplies_an_event_from_a_wish_or_a_selection(variant):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates

    wishes = variant in ('wishes', 'split', 'separate_wish', 'shared_prefix', 'wish_only', 'wish_as_act', 'plan', 'other_action',
                         'other_target', 'no_actual', 'conflicting')
    records = {
        'shared_prefix': (('練習に参加したかった。練習に参加した。', ''), ('練習に参加したかった。練習に参加しなかった。', '')),
        'voiced': (('本を読んで嬉しかった。', ''), ('本を読んで落ち着いた。', '')),
        'compound': (('練習に参加して緊張した。', ''), ('練習に参加して安心しました。', '')),
        'time': (('朝は写真を見て嬉しかった。', ''), ('夜は写真を見て寂しくなった。', '')),
    }.get(variant, MEMO_WISHES if wishes else MEMO_REACTIONS)
    snapshot = source_snapshot(2, tier='plus')
    for i, (row, (thought, action)) in enumerate(zip(snapshot['members'], records, strict=True)):
        if not i:
            thought = {
                'polite': '私は写真を見て、うれしかったです。', 'wish_only': '日記を書きたかった。',
                'wish_as_act': '日記を書きたかった。日記を書きたい。', 'plan': '日記を書きたかった。日記を書く予定だった。',
                'other_action': '日記を書きたかった。日記を読んだ。', 'other_target': '日記を書きたかった。手紙を書いた。',
                'other_actor': '母が写真を見て嬉しかった。', 'hearsay': '写真を見て嬉しかったと聞いた。',
                'unsure': 'たぶん写真を見て嬉しかった。', 'negative': '写真を見なくて嬉しかった。',
                'correction': '写真を見て嬉しかった。これは嘘だった。', 'unmatched': '手紙を見て嬉しかった。',
                'same_state': '写真を見て寂しくなりました。', 'duplicate': '写真を見て嬉しかった。写真を見て嬉しかった。',
                'appraisal_only': '写真を見るのが嬉しかった。', 'no_verb': '写真で嬉しかった。',
            }.get(variant, thought)
            action = {'other_field': '写真を見なかった。', 'mixed_fields': '写真を見た。'}.get(variant, action)
        row['original'].update(memo=thought, memo_action=action, category=['生活' if i and variant == 'different_category' else '趣味'])
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    nodes = []
    for field in material['fields']:
        quote = field['text'][:3] if variant == 'partial' else field['text']
        split = variant in ('split', 'separate_wish', 'shared_prefix', 'no_actual', 'conflicting')
        units = []
        for i, part in enumerate(core._semantic_qualification_spans(quote) if split else [quote]):
            if i and variant == 'no_actual':
                continue
            mode = 'PERSON_WISH' if not i and variant in ('separate_wish', 'shared_prefix') else 'RECORDED'
            units.append(dict(source_mode=mode, unknowns=['未確認'] if variant == 'unknown' else [],
                              evidence=[dict(field=field['field'], quote=part)]))
        nodes.append(dict(node_id=f"n{field['field']}", units=units,
                          perspective='OBSERVED_INTERACTION' if variant == 'observed' else 'SELF'))
        if variant == 'conflicting':
            nodes.append(dict(nodes[-1], node_id=f"other{field['field']}", perspective='OBSERVED_INTERACTION'))
    assert not ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('action_experience'))
    entries = ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('memo_experience'))
    if variant not in ('reaction', 'polite', 'voiced', 'compound', 'time', 'mixed_fields', 'wishes', 'split', 'separate_wish', 'shared_prefix'):
        assert not entries
        return
    entry, = entries
    assert entry['comparison'] == wishes and entry['visible']['scope'] == 'across_records'
    description = entry['visible']['description']
    assert '理由' not in description and 'ため' not in description
    if wishes:
        assert all(text.split('。')[1] in description for text, _ in records)
        assert all(len(roots) == 2 and roots[0]['field'] == roots[1]['field'] for roots, *_ in entry['scenes'])
        if variant == 'split':
            from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import bind_distinct_scene_titles

            captions = [dict(n, title='日記を書きたかった。', meaning='') for n in nodes]
            first, second = captions
            for invalid in ([first, second, dict(second)], [first, dict(second, units=second['units'][:1])],
                            [first, dict(second, perspective='OBSERVED_INTERACTION')],
                            [dict(n, title='日記を書いた。') for n in captions]):
                before = json.dumps(invalid)
                bind_distinct_scene_titles(invalid, entries)
                assert json.dumps(invalid) == before
            bind_distinct_scene_titles(captions, entries)
            assert [n['title'] for n in captions] == ['日記を書いた', '日記を書かなかった']
            assert [n['meaning'].replace('\n', '') for n in captions] == [t for t, _ in records]
    else:
        common = {'voiced': '本を読んだ', 'compound': '練習に参加した'}.get(variant, '写真を見た')
        assert common + 'ことは、二つの記録に共通しています。' in description
        if variant != 'mixed_fields':
            assert all(len(roots) == 1 for roots, *_ in entry['scenes'])


@pytest.mark.parametrize('variant', (
    'letters', 'time', 'polite', 'mixed', 'missing_selection', 'reversed', 'suru', 'voiced', 'vowel',
    'different_verb', 'different_object', 'different_case', 'different_category', 'unperformed',
    'reported', 'other_actor', 'other_thought', 'wish', 'future', 'unsure', 'correction', 'unmatched_pair',
    'same_feeling', 'same_timed_feeling', 'no_thought', 'no_action', 'disputed', 'uncertain', 'review',
))
def test_action_experience_requires_two_independent_written_pairs(variant):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates

    records = {
        'time': TIMED_APPRAISALS,
        'same_timed_feeling': (TIMED_APPRAISALS[0], ('夜は本を読むのが楽しみでした。', '本を読みました。')),
        'suru': (('練習に参加して安心しました。', '練習に参加した。'), ('練習に参加して緊張した。', '練習に参加しました。')),
        'voiced': (('本を読んで落ち着いた。', '本を読んだ。'), ('本を読んで悲しくなった。', '本を読みました。')),
        'vowel': (('意見を伝えてほっとした。', '意見を伝えた。'), ('意見を伝えて後悔しました。', '意見を伝えました。')),
        'unmatched_pair': (ACTION_REACTIONS[0], ('本を読んで悲しくなった。', '本を読んだ。')),
    }.get(variant, ACTION_REACTIONS)
    snapshot = source_snapshot(2, tier='plus')
    for i, (row, (thought, action)) in enumerate(zip(snapshot['members'], records, strict=True)):
        if not i:
            thought = {
                'polite': '私は手紙を書いて、ほっとしました。',
                'different_verb': '手紙を読んでほっとした。', 'different_object': '日記を書いてほっとした。',
                'different_case': '手紙に書いてほっとした。', 'reported': '手紙を書いてほっとしたと聞いた。',
                'other_thought': '母は手紙を書いてほっとした。', 'unsure': '多分手紙を書いてほっとした。',
                'same_feeling': '手紙を書いて寂しくなりました。',
            }.get(variant, thought)
            action = {
                'polite': '私は手紙を書きました。', 'other_actor': '母が手紙を書いた。',
                'wish': '手紙を書きたかった。', 'future': '手紙を書く予定だった。',
                'correction': '手紙を書いた。訂正します。', 'unperformed': '手紙を書かなかった。',
            }.get(variant, action)
        details = [dict(type='悲しみ', strength='medium') if i else dict(type='平穏', strength='strong')]
        if variant == 'mixed':
            details.append(dict(type='喜び', strength='weak'))
        row['original'].update(memo=thought, memo_action=action,
            category=['仕事' if i and variant == 'different_category' else '趣味'],
            emotions=[d['type'] for d in details], emotion_details=details if variant != 'missing_selection' else [])
    if variant == 'reversed':
        snapshot['members'].reverse()
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    nodes, pending = [], set()
    for field in material['fields']:
        thought = field['field_path'] == 'memo'
        if (thought and variant == 'no_thought') or (not thought and variant == 'no_action'):
            continue
        quote = field['text']
        unknowns = []
        if thought and variant in ('uncertain', 'review'):
            unknowns.append(dict(source_field=field['field'], source_quote=quote))
            pending.add((field['field'], quote))
        nodes.append(dict(node_id=f"n{field['field']}", perspective='SELF', units=[
            dict(source_mode='PERSON_JUDGMENT' if thought else 'RECORDED', unknowns=unknowns,
                 evidence=[dict(field=field['field'], quote=quote)])]))
        if variant == 'disputed' and not thought:
            nodes.append(dict(nodes[-1], node_id=f"other{field['field']}", perspective='OBSERVED_INTERACTION'))
    assert not ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('action_appraisal'))
    options = core._ordinary_reading_options('action_experience')
    if variant == 'review':
        assert ordinary_structure_candidates(prepared, material, nodes, pending_appraisals=pending, **options)
    entries = ordinary_structure_candidates(prepared, material, nodes, **options)
    if variant not in ('letters', 'time', 'polite', 'mixed', 'missing_selection', 'reversed', 'suru', 'voiced', 'vowel'):
        assert not entries
        return
    entry, = entries
    assert not entry['comparison'] and entry['visible']['scope'] == 'across_records'
    assert len(entry['scenes']) == 2 and all(len(roots) == 2 for roots, *_ in entry['scenes'])
    description = entry['visible']['description']
    assert 'から' not in description and '理由' not in description and 'ため' not in description
    if variant == 'time':
        assert '「朝は本を読むのが楽しみだった」' in description and '「夜は本を読むのがつらかった」' in description
        assert '朝に本を読んだ' not in description and '夜に本を読んだ' not in description
    if variant == 'mixed':
        assert description.count('少しの喜び') == 2
    if variant == 'missing_selection':
        assert '深い穏やかさ' not in description and '悲しみ' not in description
    else:
        assert '深い穏やかさ' in description and '悲しみ' in description


@pytest.mark.parametrize('variant', (
    'written', 'polite', 'reordered', 'mixed', 'unchanged_feeling', 'missing_strength', 'opposite_actions',
    'godan', 'vowel', 'same_acts_negated', 'same_appraisal', 'other_actor', 'other_object', 'other_verb',
    'mismatch_both', 'different_category', 'wish', 'plan', 'rumor', 'second_sentence', 'unsure',
    'not_recorded', 'unknown', 'observed', 'partial', 'disputed',
    'review', 'same_wording', 'same_strength', 'different_label', 'missing_selection',
))
def test_same_named_action_retains_its_own_appraisal_without_deriving_a_motive(variant):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates

    snapshot = source_snapshot(2, tier='plus')
    records = {
        'opposite_actions': ACTION_CONTRAST,
        **{v: ACTION_STRENGTHS for v in ('same_wording', 'same_strength', 'different_label', 'missing_selection')},
        'godan': (('本を読むのが嫌だった。', '本を読んだ。'), ('本を読むのが楽しかった。', '本を読みました。')),
        'vowel': (('意見を伝えるのが怖かった。', '意見を伝えた。'), ('意見を伝えることは平気だった。', '意見を伝えました。')),
    }.get(variant, ACTION_APPRAISALS)
    for i, (row, (thought, action)) in enumerate(zip(snapshot['members'], records, strict=True)):
        if not i:
            thought = {
                'polite': '私は練習に参加することは怖かったです。',
                'same_appraisal': '練習に参加することが楽しみでした。',
                'rumor': '兄は練習に参加するのが怖かったと聞いた。',
                'unsure': 'たぶん練習に参加するのが怖かった。',
                'other_verb': '練習に協力するのが怖かった。',
            }.get(variant, thought)
            action = {
                'polite': '私は練習に参加しました。', 'other_actor': '母が練習に参加した。',
                'other_object': '大会に参加した。', 'mismatch_both': '練習に参加しなかった。',
                'wish': '練習に参加したかった。', 'plan': '練習に参加する予定だった。',
                'second_sentence': '練習に参加した。これは嘘だった。',
            }.get(variant, action)
        if variant == 'same_acts_negated':
            action = ('練習に参加しませんでした。', '練習に参加しなかった。')[i]
        emotion, strength = ('喜び', 'medium') if i or variant == 'unchanged_feeling' else ('不安', 'strong')
        if records == ACTION_STRENGTHS and variant != 'different_label':
            emotion, strength = '不安', ('weak' if i and variant != 'same_strength' else 'strong')
        details = [dict(type=emotion, strength=strength)]
        if variant == 'mixed':
            details.append(dict(type='悲しみ', strength='weak'))
        row['original'].update(memo=thought, memo_action=action,
            category=['仕事' if i and variant == 'different_category' else '趣味'],
            emotions=[d['type'] for d in details], emotion_details=details)
    if variant == 'reordered':
        snapshot['members'].reverse()
    if variant in ('missing_strength', 'missing_selection'):
        snapshot['members'][0]['original']['emotion_details'] = []
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    nodes = []
    for field in material['fields']:
        quote = field['text'][:3] if variant == 'partial' else field['text']
        recorded = field['field_path'] == 'memo_action' and variant != 'not_recorded'
        nodes.append(dict(node_id=f"n{field['field']}",
            perspective='OBSERVED_INTERACTION' if variant == 'observed' else 'SELF',
            units=[dict(source_mode='RECORDED' if recorded else 'PERSON_JUDGMENT',
                        unknowns=['未確認'] if variant == 'unknown' else [],
                        evidence=[dict(field=field['field'], quote=quote)])]))
        if variant == 'disputed' and recorded:
            nodes.append(dict(nodes[-1], node_id=f"other{field['field']}", perspective='OBSERVED_INTERACTION'))
        if variant == 'review' and not recorded:
            nodes[-1]['units'][0]['unknowns'] = [dict(source_field=field['field'], source_quote=quote)]
    assert not ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('paired_context'))
    if variant == 'review':
        pending = {(f['field'], f['text']) for f in material['fields'] if f['field_path'] == 'memo'}
        assert ordinary_structure_candidates(prepared, material, nodes, pending_appraisals=pending,
                                             **core._ordinary_reading_options('action_appraisal'))
        # A potential comparison must not become a result if the source is still in question.
        assert all(n['units'][0]['unknowns'] for n in nodes if n['units'][0]['source_mode'] == 'PERSON_JUDGMENT')
    entries = ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('action_appraisal'))
    if variant not in ('written', 'polite', 'reordered', 'mixed', 'unchanged_feeling', 'missing_strength',
                       'opposite_actions', 'godan', 'vowel', 'same_acts_negated', 'same_wording'):
        assert not entries
        return
    entry, = entries
    assert entry['visible']['scope'] == 'across_records'
    assert len(entry['scenes']) == 2 and all(len(roots) == 2 for roots, *_ in entry['scenes'])
    text = entry['visible']['description']
    assert '理由' not in text and 'ため' not in text
    if variant == 'opposite_actions':
        assert entry['comparison'] and '手紙を書きました' in text and '手紙を書かなかった' in text
        return
    assert not entry['comparison']
    common = {'godan': '本を読んだ', 'vowel': '意見を伝えた', 'same_acts_negated': '練習に参加しなかった'}
    assert common.get(variant, '練習に参加した') + 'ことは、二つの記録に共通しています。' in text
    if variant == 'same_wording':
        assert '強い不安' in text and '少しの不安' in text
        assert '変わった' not in text and '以前' not in text
    elif variant in ('missing_strength', 'unchanged_feeling'):
        assert '不安' not in text and '喜び' not in text
    elif variant == 'mixed':
        assert '強い不安' in text and '少しの悲しみ' in text and '喜び' in text
    else:
        assert '強い不安' in text and '喜び' in text


@pytest.mark.parametrize(('records', 'variant'), (
    *((AVAILABILITY_REASONS, variant) for variant in (
        'written', 'polite', 'one_field', 'reverse_decision', 'reordered', 'no_link', 'finished', 'other_factor',
        'other_object', 'same_decision', 'no_contrast', 'other_person', 'reported', 'wish', 'planned',
        'observed', 'not_done', 'uncertain', 'disputed', 'partial', 'category')),
    *((EVENT_STATES, variant) for variant in (
        'written', 'plain', 'polite', 'negative', 'other_event', 'other_time', 'other_object',
        'other_person', 'no_contrast', 'same_state', 'observed', 'reported', 'unknown', 'disputed',
        'partial', 'category', 'unequal_action', 'no_action', 'missing_strength')),
))
def test_paired_context_never_turns_an_independent_state_into_a_cause(records, variant):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates

    snapshot = source_snapshot(2, tier='plus')
    reason = records == AVAILABILITY_REASONS
    for i, (row, (thought, action)) in enumerate(zip(snapshot['members'], records, strict=True)):
        if i == 0:
            thought = ({
                'polite': '時間に余裕がありましたから',
                'no_link': '時間に余裕があった',
                'finished': '時間に余裕があったから。',
                'other_factor': '体力に余裕があったから',
                'uncertain': 'たぶん時間に余裕があったから',
            } if reason else {
                'polite': '発表の前は、緊張していました。',
                'plain': '発表の前は緊張してた',
                'other_event': '練習の前は緊張していた',
                'other_time': '発表の後は緊張していた',
                'same_state': '発表の前は落ち着いていました',
            }).get(variant, thought)
            thought = {'reported': '人から聞いた話では、' + thought,
                       'no_contrast': records[1][0]}.get(variant, thought)
            action = {
                'other_object': action.replace('資料', '予定'), 'other_person': '先輩が' + action,
                'same_decision': '資料の確認を断った', 'no_action': '', 'unequal_action': '資料を説明しなかった',
                'wish': '資料の確認を引き受けたかった', 'not_done': '資料の確認を引き受けなかった',
                'planned': '資料の確認を引き受けることにした',
                'polite': '私は資料の確認を引き受けました。' if reason else '私は資料を説明しました。',
            }.get(variant, action)
        if variant == 'one_field':
            thought, action = thought + action, ''
        if variant == 'negative':
            action = ('資料を説明しませんでした', '資料を説明しなかった')[i]
        if variant == 'reverse_decision':
            action = records[1 - i][1]
        feeling, strength = ('不安', 'strong') if not i else ('平穏', 'medium')
        row['original'].update(memo=thought, memo_action=action, category=['生活' if i and variant == 'category' else '仕事'],
                               emotions=[feeling], emotion_details=[dict(type=feeling, strength=strength)])
    if variant == 'reordered':
        snapshot['members'].reverse()
    if variant == 'missing_strength':
        snapshot['members'][0]['original']['emotion_details'] = []
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    nodes = []
    for field in material['fields']:
        quote = field['text'][:3] if variant == 'partial' else field['text']
        modes = ('RECORDED', 'PERSON_WISH') if variant == 'disputed' else ('RECORDED',)
        nodes.append(dict(node_id=f"n{field['field']}",
            perspective='OBSERVED_INTERACTION' if variant == 'observed' else 'SELF',
            units=[dict(source_mode=mode, unknowns=['未確定'] if variant == 'unknown' else [],
                        evidence=[dict(field=field['field'], quote=quote)]) for mode in modes]))
    assert not ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('setting_decision'))
    entries = ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('paired_context'))
    if variant not in ('written', 'plain', 'polite', 'negative', 'one_field', 'reverse_decision', 'reordered', 'missing_strength'):
        assert not entries
        return
    entry, = entries
    assert entry['visible']['scope'] == 'across_records'
    description = entry['visible']['description']
    if reason:
        assert '資料の確認を引き受けた理由にも、断った理由にも、時間に余裕があるかどうかが関わっています。' in description
        expected = '断り、なかったときは引き受けました。' if variant == 'reverse_decision' else '引き受け、なかったときは断りました。'
        assert description.endswith(expected)
    elif variant == 'missing_strength':
        assert '緊張していた' in description and '落ち着いていた' in description
        assert '不安' not in description and '穏やかさ' not in description
    else:
        assert '発表の前' in description and '強い不安' in description and '穏やかさ' in description
        assert '理由' not in description and 'ため' not in description
        assert ('資料を説明しなかったこと' if variant == 'negative' else '資料を説明したこと') in description


@pytest.mark.parametrize('variant', (
    'written', 'plain', 'same_setting', 'same_decision', 'different_condition', 'different_request',
    'other', 'reported', 'guess', 'quoted', 'wish', 'not_declined', 'not_accepted', 'planned',
    'disputed', 'unknown', 'partial', 'observed', 'second_statement', 'reversed', 'same_feeling',
))
def test_same_condition_in_two_settings_compares_only_completed_choices_in_the_thought(variant):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates

    records = SETTING_DECISIONS if variant != 'reversed' else SETTING_DECISIONS[::-1]
    snapshot = source_snapshot(2, tier='plus')
    for member, (thought, action) in zip(snapshot['members'], records, strict=True):
        work = thought.startswith('仕事')
        label, strength = ('不安', 'strong') if work and variant != 'same_feeling' else ('平穏', 'medium')
        member['original'].update(memo=thought, memo_action=action, category=['仕事' if work else '生活'],
                                  emotions=[label], emotion_details=[dict(type=label, strength=strength)])
    first = snapshot['members'][0]['original']
    thought = first['memo']
    first['memo'] = {
        'plain': '仕事では予定が詰まっていた日は依頼を引き受けた',
        'same_setting': thought.replace('仕事', '私生活'),
        'same_decision': thought.replace('引き受けました', '断りました'),
        'different_condition': thought.replace('詰まっていた', '空いていた'),
        'different_request': thought.replace('依頼', '当番'),
        'other': thought.replace('私は', '先輩が'),
        'reported': thought.replace('ました。', 'たと聞きました。'),
        'guess': thought.replace('予定', 'たぶん予定'),
        'quoted': f'「{thought}」',
        'wish': thought.replace('ました。', 'たかった。'),
        'not_accepted': thought.replace('ました。', 'ませんでした。'),
        'not_declined': thought.replace('引き受けました。', '断りませんでした。'),
        'second_statement': thought + '今のは仮の話です。',
    }.get(variant, thought)
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    nodes = []
    for field in material['fields']:
        quote = field['text'][:3] if variant == 'partial' else field['text']
        modes = ('RECORDED', 'PERSON_WISH') if variant == 'disputed' else (
            'DECIDED_PLAN' if variant == 'planned' else 'RECORDED',)
        nodes.append(dict(node_id=f"n{field['field']}",
            perspective='OBSERVED_INTERACTION' if variant == 'observed' else 'SELF',
            units=[dict(source_mode=mode, unknowns=['未確定'] if variant == 'unknown' else [],
                        evidence=[dict(field=field['field'], quote=quote)]) for mode in modes]))
    assert not ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('role_in_setting'))
    entries = ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('setting_decision'))
    if variant not in ('written', 'plain', 'reversed', 'same_feeling'):
        assert not entries
        return
    entry, = entries
    axis = entry['visible']
    assert axis['description'].startswith('どちらも予定が詰まっていた日でしたが、依頼への対応は異なりました。'
                                          '仕事では引き受け、私生活では断りました。')
    assert ('仕事の記録には強い不安が、私生活の記録には穏やかさが' in axis['description']) is (variant != 'same_feeling')


@pytest.mark.parametrize('variant', (
    'written', 'negated', 'plain', 'separate_scene', 'separate_role', 'same_task', 'third_party', 'reported',
    'other_actor', 'other_task', 'other_object', 'intended', 'no_action', 'uncertain', 'other_perspective',
    'unresolved', 'wish', 'partial', 'missing_thought', 'missing_action',
))
def test_role_in_its_written_setting_requires_independent_evidence_of_both_tasks(variant):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates

    snapshot = source_snapshot(2, tier='plus')
    for member, (thought, action) in zip(snapshot['members'], ROLE_IN_SETTING, strict=True):
        member['original'].update(memo=thought, memo_action=action)
    first = snapshot['members'][0]['original']
    first['memo'] = {
        'plain': '読書会では進行役を順番を決める役だと思っていた',
        'third_party': '読書会では、同僚は進行役を順番を決める役だと思っていました。',
        'reported': '先輩から聞いた話では、進行役は順番を決める役だと思っていました。',
        'uncertain': '読書会では、たぶん進行役は順番を決める役だと思っていました。',
        'separate_scene': first['memo'].replace('読書会', '練習会'),
        'separate_role': first['memo'].replace('進行役', '連絡係'),
        'same_task': '読書会では、進行役は意見を整理する係だと思っていました。',
    }.get(variant, first['memo'])
    first['memo_action'] = {
        'plain': '順番を決めた',
        'same_task': '意見を整理しました。',
        'negated': '順番を決めませんでした。',
        'other_actor': '先輩が順番を決めました。',
        'other_task': '私は順番を伝えました。',
        'other_object': '私は予定を決めました。',
        'intended': '順番を決めることにしました。',
        'no_action': '',
    }.get(variant, first['memo_action'])
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    nodes = []
    for field in material['fields']:
        action = field['field_path'] == 'memo_action'
        if variant == ('missing_action' if action else 'missing_thought'):
            continue
        quote = field['text'][:2] if action and variant == 'partial' else field['text']
        mode = ('PERSON_WISH' if variant == 'wish' else 'RECORDED') if action else 'PERSON_JUDGMENT'
        nodes.append(dict(node_id=f"n{field['field']}",
            perspective='OBSERVED_INTERACTION' if variant == 'other_perspective' else 'SELF',
            units=[dict(source_mode=mode, unknowns=['未確認'] if variant == 'unresolved' else [],
                        evidence=[dict(field=field['field'], quote=quote)])]))
    assert not ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('mixed_feelings'))
    candidates = ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('role_in_setting'))
    if variant not in ('written', 'plain', 'negated'):
        assert not candidates
        return
    entry, = candidates
    axis = entry['visible']
    assert axis['scope'] == 'across_records' and axis['title'] == '読書会での進行役の捉え方と行動'
    assert '順番を決める役' in axis['criterion'] and '意見を整理する役' in axis['criterion']
    assert ('重なっています' in axis['description']) is (variant != 'negated')
    if variant == 'negated':
        assert '順番を決めませんでした' in axis['description']


@pytest.mark.parametrize('variant', [
    'written', 'negated', 'other_writer', 'other_actor', 'wish', 'other_task', 'other_object',
    'only_action', 'only_thought', 'partial', 'observed', 'planned', 'uncertain', 'reported',
])
def test_role_with_omitted_action_pronoun_needs_both_self_passages_and_matching_work(variant):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates

    snapshot = source_snapshot(2, tier='plus')
    for member, (thought, action) in zip(snapshot['members'], SHARED_ROLE_ACTIONS, strict=True):
        member['original'].update(memo=thought, memo_action=action)
    first = snapshot['members'][0]['original']
    first['memo_action'] = {
        'negated': '予定を確かめませんでした。',
        'other_actor': '妹が予定を確かめました。',
        'wish': '予定を確かめたいです。',
        'other_task': '予定を伝えました。',
        'other_object': '時間を確かめました。',
    }.get(variant, first['memo_action'])
    if variant == 'other_writer':
        first['memo'] = first['memo'].replace('私は', '姉は')
    if variant == 'reported':
        first['memo'] = first['memo'].replace('午前の当番では', '友人から聞いた話では')
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    nodes = []
    for field in material['fields']:
        text = field['text']
        is_action = field['field_path'] == 'memo_action'
        if (variant == 'only_action' and not is_action) or (variant == 'only_thought' and is_action):
            continue
        if variant == 'partial' and is_action:
            text = text[:2]
        mode = 'DECIDED_PLAN' if variant == 'planned' and is_action else 'RECORDED'
        perspective = 'OBSERVED_INTERACTION' if variant == 'observed' and is_action else 'SELF'
        nodes.append(dict(node_id=f"n{field['field']}", perspective=perspective, units=[
            dict(source_mode=mode, unknowns=['本人か不明'] if variant == 'uncertain' else [],
                 evidence=[dict(field=field['field'], quote=text)])]))
    assert not ordinary_structure_candidates(prepared, material, nodes, allow_role_appraisal=True)
    axes = ordinary_structure_candidates(prepared, material, nodes, allow_role_appraisal=True, allow_shared_actor=True)
    if variant in ('written', 'negated'):
        axis, = axes
        assert first['memo_action'] in axis['visible']['description']
        assert axis['visible']['scope'] == 'across_records'
    else:
        assert not axes


WISH_ACTIONS = (
    ('朝は写真を撮りたかった。', '写真を撮りました。'),
    ('夕方も写真を撮りたかった。', '写真を撮りませんでした。'),
)
OPPOSITE_WISHES = (
    ('午前は練習に参加したかった。', '練習に参加しました。'),
    ('午後は練習に参加したくなかった。', '練習に参加しました。'),
)
SHARED_WISH_AND_ACTION = (
    ('朝は手紙を書きたかった。', '手紙を書きました。'),
    ('夜も手紙を書きたかった。', '手紙を書きました。'),
)
MIXED_FEELINGS = (
    ('朝は本を読みたかった。', '本を読みました。'),
    ('夜も本を読みたかった。', '本を読みました。'),
)
MIXED_DETAILS = (
    [dict(type='喜び', strength='strong'), dict(type='不安', strength='weak')],
    [dict(type='喜び', strength='weak'), dict(type='不安', strength='strong')],
)


@pytest.mark.parametrize('variant', (
    'different', 'weaker', 'stronger', 'same', 'missing', 'several', 'alias', 'insight',
    'reordered', 'one_change', 'mixed_alias', 'mixed_duplicate', 'mixed_missing', 'mixed_invalid', 'mixed_insight', 'all',
    'same_scene', 'unknown_time', 'different_category', 'observed', 'future', 'other_action', 'other_object',
))
def test_feeling_comparison_uses_each_selection_only_for_its_own_witnessed_scene(variant):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates

    snapshot = source_snapshot(2, tier='plus')
    records = (
        ('午前は練習に参加したかった。', '練習に参加した。'),
        ('午後も練習に参加したかった。', '練習に参加しました。'),
    )
    for row, (thought, action) in zip(snapshot['members'], records, strict=True):
        row['original'].update(memo=thought, memo_action=action, emotions=['不安'],
                               emotion_details=[dict(type='不安', strength='medium')])
    first = snapshot['members'][0]['original']
    if variant in ('weaker', 'stronger'):
        first['emotion_details'][0]['strength'] = 'weak' if variant == 'weaker' else 'strong'
    elif variant != 'same':
        first.update(emotions=['喜び'], emotion_details=[dict(type='喜び', strength='strong')])
    if variant == 'different_category':
        first['category'] = ['生活']
    if variant == 'missing':
        first['emotion_details'] = []
    if variant in ('several', 'reordered', 'one_change') or variant.startswith('mixed_'):
        first['emotions'].append('悲しみ')
        first['emotion_details'].append(dict(type='悲しみ', strength='weak'))
    if variant in ('reordered', 'one_change'):
        snapshot['members'][1]['original'].update(emotions=first['emotions'][::-1],
                                                  emotion_details=first['emotion_details'][::-1])
        if variant == 'one_change':
            snapshot['members'][1]['original']['emotion_details'][0] = dict(type='悲しみ', strength='strong')
    if variant == 'all':
        first['emotions'] = ['喜び', '悲しみ', '怒り', '不安', '平穏']
        first['emotion_details'] = [dict(type=label, strength='strong') for label in first['emotions']]
    if variant == 'insight':
        first.update(emotions=['自己理解'], emotion_details=[dict(type='自己理解', strength='medium')])
    first['memo'] = {
        'same_scene': '午後は練習に参加したかった。',
        'unknown_time': '練習に参加したかった。',
        'other_object': '発表会に参加したかった。',
    }.get(variant, first['memo'])
    if variant == 'other_action':
        first['memo_action'] = '練習を見学しました。'
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    if variant == 'alias':
        material['records'][0]['emotion_details'][0]['type'] = '怒り'
    selected = material['records'][0]
    if variant == 'mixed_alias':
        selected['emotion_details'][1]['type'] = '怒り'
    if variant == 'mixed_duplicate':
        selected['selected_emotions'][1] = selected['emotion_details'][1]['type'] = '喜び'
    if variant == 'mixed_missing':
        selected['emotion_details'].pop()
    if variant == 'mixed_invalid':
        selected['emotion_details'][1]['strength'] = 'unknown'
    if variant == 'mixed_insight':
        selected['selected_emotions'][1] = '自己理解'
        selected['emotion_details'][1] = dict(type='自己理解', strength='medium')
    nodes = []
    for field in material['fields']:
        action = field['field_path'] == 'memo_action'
        mode = ('DECIDED_PLAN' if variant == 'future' else 'RECORDED') if action else 'PERSON_WISH'
        nodes.append(dict(node_id=f"n{field['field']}",
                          perspective='OBSERVED_INTERACTION' if action and variant == 'observed' else 'SELF',
                          units=[dict(source_mode=mode, unknowns=[],
                                      evidence=[dict(field=field['field'], quote=field['text'])])]))
    assert not ordinary_structure_candidates(prepared, material, nodes, allow_wish_contrast=True)
    axes = ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('feeling_contrast'))
    mixed = ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('mixed_feelings'))
    if variant == 'one_change':
        assert not axes
        axis, = mixed
        assert axis['visible']['criterion'] == 'どちらの記録にも喜びと悲しみがあります。悲しみは午後の記録でより強く表れています。'
        return
    if variant in ('several', 'all'):
        assert not axes
        axis, = mixed
        phrase = '強い喜びと少しの悲しみ' if variant == 'several' else '強い喜び、強い悲しみ、強い怒り、強い不安と深い穏やかさ'
        assert f'午前の記録には{phrase}が、午後の記録には不安が' in axis['visible']['description']
        return
    assert mixed == axes
    if variant not in ('different', 'weaker', 'stronger'):
        assert not axes
        return
    axis, = axes
    assert not axis['comparison']
    assert axis['connection'][0] == 'CONTEXT_CONTRAST'
    assert {'different': '午前の記録には強い喜びが、午後の記録には不安が',
            'weaker': '午前よりも午後の記録で強く',
            'stronger': '午後よりも午前の記録で強く'}[variant] in axis['visible']['description']


@pytest.mark.parametrize('variant', (
    'written', 'plain', 'self', 'different_topic', 'different_action', 'different_object',
    'other_actor', 'other_wisher', 'speculative', 'reported', 'wish_only', 'intended', 'two_negative',
    'missing_action', 'missing_thought', 'partial', 'observed', 'unknown', 'planned', 'wish_on_action', 'disputed',
))
def test_wishes_only_compare_separate_matching_self_actions_with_distinct_polarities(variant):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates

    records = {
        'plain': (('手紙を書きたい。', '手紙を書かなかった。'), ('手紙を書きたかった。', '手紙を書いた。')),
        'self': (('朝は私は本を読みたいです。', '私は本を読んだ。'), ('本を読みたかったです。', '本を読みませんでした。')),
    }.get(variant, WISH_ACTIONS)
    snapshot = source_snapshot(2, tier='plus')
    for member, (thought, action) in zip(snapshot['members'], records, strict=True):
        member['original'].update(memo=thought, memo_action=action)
    first = snapshot['members'][0]['original']
    first['memo'] = {
        'different_topic': '動画を撮りたい。',
        'other_wisher': '同僚は写真を撮りたかった。',
        'speculative': 'たぶん写真を撮りたかった。',
        'reported': '写真を撮りたかったと聞いた。',
    }.get(variant, first['memo'])
    first['memo_action'] = {
        'different_topic': '動画を撮った。',
        'different_action': '写真を送った。',
        'different_object': '動画を撮った。',
        'other_actor': '友人が写真を撮りました。',
        'wish_only': '写真を撮りたい。',
        'intended': '写真を撮ることにした。',
        'two_negative': '写真を撮らなかった。',
    }.get(variant, first['memo_action'])
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    nodes = []
    for field in material['fields']:
        action = field['field_path'] == 'memo_action'
        if (action and variant == 'missing_action') or (not action and variant == 'missing_thought'):
            continue
        quote = field['text']
        if variant == 'partial' and action:
            quote = quote[:2]
        mode = 'PERSON_WISH'
        if action:
            mode = {'planned': 'DECIDED_PLAN', 'wish_on_action': 'PERSON_WISH'}.get(variant, 'RECORDED')
        perspective = 'OBSERVED_INTERACTION' if variant == 'observed' and action else 'SELF'
        nodes.append(dict(node_id=f"n{field['field']}", perspective=perspective, units=[
            dict(source_mode=mode, unknowns=['本人か不明'] if variant == 'unknown' else [],
                 evidence=[dict(field=field['field'], quote=quote)])]))
        if variant == 'disputed' and not action:
            nodes.append(dict(nodes[-1], node_id=f"other{field['field']}", perspective='OBSERVED_INTERACTION'))
    assert not ordinary_structure_candidates(prepared, material, nodes)
    axes = ordinary_structure_candidates(prepared, material, nodes, allow_wish_action=True)
    if variant in ('written', 'plain', 'self'):
        axis, = axes
        assert axis['visible']['scope'] == 'across_records'
        for thought, action in records:
            assert thought.rstrip('。') in axis['visible']['description']
            assert action.removeprefix('私は').rstrip('。') in axis['visible']['description']
    else:
        assert not axes


@pytest.mark.parametrize(('before', 'after', 'common_action'), (
    (*OPPOSITE_WISHES, '練習に参加しました'),
    (('私は手紙を書きたかった。', '私は手紙を書いた。'), ('手紙を書きたくありませんでした。', '手紙を書きました。'),
     '手紙を書きました'),
    (('本を読みたくないです。', '本を読みませんでした。'), ('本を読みたいです。', '本を読まなかった。'),
     '本を読みませんでした'),
    (('朝は原稿を提出したい。', '原稿を提出しました。'), ('夜は原稿を提出したくない。', '原稿を提出した。'),
     '原稿を提出しました'),
    (('相談をしたい。', '相談をしました。'), ('相談をしたくない。', '相談をした。'), '相談をしました'),
    (('練習に参加したくない。', '練習に参加した。'), OPPOSITE_WISHES[1], None),
    (('練習に参加したかった。', '練習に参加しませんでした。'), OPPOSITE_WISHES[1], None),
    (('練習に参加したい。', '練習に参加する予定でした。'), OPPOSITE_WISHES[1], None),
    (('練習に参加したかった。', '練習に参加したかった。'), OPPOSITE_WISHES[1], None),
    (('練習に参加したかった。', '友人が練習に参加しました。'), OPPOSITE_WISHES[1], None),
    (('練習に参加したかった。', '練習に参加しました。訂正します。'), OPPOSITE_WISHES[1], None),
    (('兄は練習に参加したかった。', '練習に参加しました。'), OPPOSITE_WISHES[1], None),
    (('練習に参加したかったと聞いた。', '練習に参加しました。'), OPPOSITE_WISHES[1], None),
    (('試合に参加したかった。', '練習に参加しました。'), OPPOSITE_WISHES[1], None),
    (('試合に参加したかった。', '試合に参加しました。'), OPPOSITE_WISHES[1], None),
))
def test_contrast_keeps_the_same_action_separate_from_whether_it_was_wanted(before, after, common_action):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates

    snapshot = source_snapshot(2, tier='plus')
    for row, (thought, action) in zip(snapshot['members'], (before, after), strict=True):
        row['original'].update(memo=thought, memo_action=action)
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    nodes = [dict(node_id=f"n{field['field']}", perspective='SELF', units=[
        dict(source_mode='PERSON_WISH' if field['field_path'] == 'memo' else 'RECORDED', unknowns=[],
             evidence=[dict(field=field['field'], quote=field['text'])])]) for field in material['fields']]
    assert not ordinary_structure_candidates(prepared, material, nodes, allow_wish_action=True)
    axes = ordinary_structure_candidates(prepared, material, nodes, allow_wish_contrast=True)
    if not common_action:
        assert not axes
        return
    axis, = axes
    assert not axis['comparison']  # Different wishes never assert a change of behavior.
    assert common_action in axis['visible']['criterion']
    for thought, action in (before, after):
        assert thought.rstrip('。') in axis['visible']['description']
    nodes[-1]['units'][0]['source_mode'] = 'DECIDED_PLAN'
    assert not ordinary_structure_candidates(prepared, material, nodes, allow_wish_contrast=True)


@pytest.mark.parametrize('variant', ('same_pair', 'wish_only', 'separate', 'partial', 'unknown', 'other', 'plan'))
def test_a_repeated_wish_only_coexists_with_a_separately_attested_action(variant):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates

    snapshot = source_snapshot(2, tier='plus')
    for row, (thought, action) in zip(snapshot['members'], OPPOSITE_WISHES, strict=True):
        row['original'].update(memo=thought, memo_action=action)
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    nodes = []
    for number in (1, 2):
        pair = [dict(field=field['field'], quote=field['text']) for field in material['fields']
                if field['record'] == number]
        units = [dict(source_mode='RECORDED', unknowns=[], evidence=pair)]
        nodes.append(dict(node_id=f'n{number}', perspective='SELF', units=units))
        if number != 1:
            continue
        if variant == 'wish_only':
            units.clear()
        if variant == 'partial':
            pair = [pair[0], dict(pair[1], quote='練習に参加')]
        if variant == 'separate':
            pair = pair[1:]
        if variant == 'other':
            nodes[-1]['perspective'] = 'OBSERVED_INTERACTION'
        units.append(dict(source_mode='DECIDED_PLAN' if variant == 'plan' else 'PERSON_WISH',
                          unknowns=['未確認'] if variant == 'unknown' else [], evidence=pair))
    axes = ordinary_structure_candidates(prepared, material, nodes, allow_wish_contrast=True)
    assert bool(axes) == (variant == 'same_pair')


RECORDED_CONTEXT = (
    ('仕事で疲れていた。', '練習に行かなかった。'),
    ('友達に会いたかった。', '練習に行った。'),
)
LINKED_CONTEXT = (
    ('先約があった。でも、仲間の力になりたかったから', '当番を引き受けた。'),
    ('仲間の力になりたかった。でも、先約があったから', '当番を断った。'),
)
RELATED_CONTEXT = (
    ('準備ができた。', '応募書類を出した。'),
    ('予定があった。', '応募書類を出さなかった。'),
)
SITUATED_CONTEXT = (
    ('引き継ぎが心配だったけど、後輩に任せたかったから', '当番を断った。'),
    ('後輩に任せたかったけど、引き継ぎが心配だったから', '当番を引き受けた。'),
)
SUPPORT_SETTINGS = (
    ('仕事では、手戻りを減らしたかったから', '同僚に相談した。'),
    ('家では、自分のペースで進めたかったから', '一人で進めた。'),
)
SUPPORT_BACKGROUND = (
    ('職場では、一人では間に合わないと思った。期限に間に合わせたかったので', '同僚に相談した。'),
    ('自宅では、時間に余裕があった。期限に間に合わせたかったので', '一人で進めた。'),
)
SUPPORT_SPOKEN = (
    ('職場では、一人じゃ間に合わないと思った。期限に間に合わせたかったので', '同僚に相談した。'),
    ('自宅では、時間に余裕があった。期限に間に合わせたかったので', '一人で進めた。'),
)
REQUEST_ROLE = (
    ('上司から会議の進行を頼まれた。部下ならすぐ応じるものだと思ったので', '引き受けた。'),
    ('上司から会議の進行を頼まれた。一度やってみたかった仕事だったので', '引き受けた。'),
)
SUPPORT_AIM = (
    ('仕事では、期限に間に合わせたかったので', '同僚に手伝いを頼んだ。'),
    ('家では、期限に間に合わせたかったので', '自分でやった。'),
)
DINNER_INVITATIONS = (
    ('友人に夕食に誘われた。翌朝が早かったので', '断った。'),
    ('友人に夕食に誘われた。久しぶりに会いたかったので', '誘いに応じた。'),
)
MEAL_REPLIES = (
    ('同僚から食事会に誘われた。翌日は早番だったから', '誘いを断った。'),
    ('同僚から食事会に誘われた。ゆっくり話したかったから', '参加すると返事をした。'),
)
MOVIE_THOUGHTS = (
    ('友達に映画に誘われた。家で休みたかった。', '誘いを断った。'),
    ('友達に映画に誘われた。前から見たかった。', '誘いに応じた。'),
)
REQUEST_THOUGHT = (
    ('同僚に当番を頼まれた。予定が空いていた。', '当番を引き受けた。'),
    ('同僚に当番を頼まれた。家族との予定があった。', '当番を断った。'),
)
REQUEST_CONTEXT = (
    ('職場の同僚からシフトの交代を頼まれた。予定が空いていたので', '引き受けた。'),
    ('職場の同僚からシフトの交代を頼まれた。家族との先約を守りたかったので', '断った。'),
)
NAMED_REPLIES = (
    ('一人で頼まれたときは、すぐに力になりたかったから', '展示会の受付を引き受けた。'),
    ('後輩と一緒に頼まれたときは、自分が先に引き受けると後輩が断りづらくなると思ったから', '展示会の受付については返事を保留した。'),
)
SCENE_REASON = (
    ('一人のときは、自分の仕事を先に終えたかったから', '準備の手伝いを断った。'),
    ('新人と一緒のときは、手順を伝えたかったから', '準備の手伝いを引き受けた。'),
)
COMPETING_REASONS = (
    ('友達に会いたかったけど、仕事で疲れていたので', '練習に行かなかった。'),
    ('仕事で疲れていたけど、友達に会いたかったので', '練習に行った。'),
)
DAILY_REASONS = (
    ('仕事で疲れていたから', '練習に行かなかった。'),
    ('友達に会いたかったから', '練習に行った。'),
)
REPLY_REASONS = (
    ('友達と約束があったから', '休日出勤を断った。'),
    ('午後に時間があったから', '休日出勤を引き受けた。'),
)
LINKED_REPLIES = (
    ('後輩が断りづらくなるかもしれないと思った。', 'だから、返事を保留した。'),
    ('後輩が休みやすくなると思った。', 'そこで、休日出勤を引き受けた。'),
)


@pytest.mark.parametrize(('reading', 'records', 'guidance'), (
    ('linked_context', LINKED_CONTEXT, '同じ記録で「でも」などを挟んで'),
    ('related_context', RELATED_CONTEXT, '同じ活動でも行ったことと参加したことは区別し'),
    ('situated_context', SITUATED_CONTEXT, '同じ記録で迷った二つの事情は、'),
    ('support_context', SUPPORT_SETTINGS, '何を考えて誰に相談したか、どんなときに自分で進めたかを比べます。'),
    ('support_context', SUPPORT_AIM, '何を考えて誰に相談したか、どんなときに自分で進めたかを比べます。'),
    pytest.param('support_context', SUPPORT_BACKGROUND, '別の場面にも通じる目的は本人が両方に明記した場合だけ示します。',
                 id='support_background'),
    ('invitation_context', DINNER_INVITATIONS, '何に誘われたかと本人の返事を同じ記録で確かめます。'),
    ('invitation_context', MEAL_REPLIES, '何に誘われたかと本人の返事を同じ記録で確かめます。'),
    ('invitation_context', MOVIE_THOUGHTS, '何に誘われたかと本人の返事を同じ記録で確かめます。'),
    ('request_context', REQUEST_THOUGHT, '依頼と返事は同じ記録の中で結びつけます。'),
    ('request_context', REQUEST_CONTEXT, '依頼と返事は同じ記録の中で結びつけます。'),
    ('deliberation', NAMED_REPLIES, 'どんな状況で何を考え、'),
    ('scene_reason', SCENE_REASON, '場面と本人が理由として書いた考えを分け'),
    ('recorded_context', RECORDED_CONTEXT, '理由が書かれていないときは因果を補いません。'),
    ('daily_reasons', DAILY_REASONS, '同じ行動をしたときとしなかったとき、'),
    ('reply_reasons', REPLY_REASONS, '同じ対象を引き受けたときと断ったときに、'),
    ('linked_reply', LINKED_REPLIES, '本人が一度考えた返事、その後の予想、実際の返事を分けます。'),
    ('memo_experience', MEMO_REACTIONS, '行動欄が空でも、思考欄に本人が書いた出来事と感じ方、'),
    ('memo_experience', MEMO_WISHES, '行動欄が空でも、思考欄に本人が書いた出来事と感じ方、'),
    ('memo_experience', MEMO_REACTIONS + MEMO_WISHES, '行動欄が空でも、思考欄に本人が書いた出来事と感じ方、'),
    ('action_experience', ACTION_REACTIONS, '両欄に同じ行動が明記されているときは、'),
    ('action_experience', TIMED_APPRAISALS, '両欄に同じ行動が明記されているときは、'),
    ('action_appraisal', ACTION_APPRAISALS, '同じ行動に対する気持ちと、実際にしたかどうかを別々に比べます。'),
    ('action_appraisal', ACTION_CONTRAST, '同じ行動に対する気持ちと、実際にしたかどうかを別々に比べます。'),
    ('action_appraisal', ACTION_STRENGTHS, '同じ行動に対する気持ちと、実際にしたかどうかを別々に比べます。'),
    ('paired_context', AVAILABILITY_REASONS, '本人が「から」で行動の理由を明記した場合と、'),
    ('paired_context', EVENT_STATES, '本人が「から」で行動の理由を明記した場合と、'),
    ('setting_decision', SETTING_DECISIONS, '同じ条件での場面による違いを比べます。'),
    ('role_in_setting', ROLE_IN_SETTING, '同じ場での役割の捉え方と、本人が実際にしたことを記録ごとに照合します。'),
    ('mixed_feelings', MIXED_FEELINGS, '複数の感情はそれぞれの強さと組にして比べます。'),
    ('feeling_contrast', SHARED_WISH_AND_ACTION, '本人が場面ごとに示した感情や強さに違いがあれば比べます。'),
    ('wish_contrast', OPPOSITE_WISHES, '同じ行動が書かれた二つの記録では、'),
    ('wish_action', WISH_ACTIONS, '同じ希望がある二つの記録では、'),
    ('shared_actor', SHARED_ROLE_ACTIONS, '行動欄で主語を繰り返していないときは、'),
    ('field_time', FIELD_TIMES, '両欄の言葉を同じ記録内で照合します。'),
    ('written_time', tuple((text, '') for text in WRITTEN_TIMES), '時点の条件から理由や動機を決めません。'),
    ('written_order', WRITTEN_ORDERS, '前後の違いから理由や動機を決めません。'),
    ('role_appraisal', WRITTEN_ROLE_APPRAISALS, '場面と本人の捉え方、実際の行動をそれぞれ残します。'),
))
@pytest.mark.parametrize('read_temporal_connection', [False, True], ids=['prior-guidance', 'new-guidance'])
def test_plus_watashi_map_saves_and_rereads_choices_bound_to_written_past_times(
        synthetic_map_owner, choice_sql_source, monkeypatch, reading, records, guidance, read_temporal_connection):
    db = choice_sql_source
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    monkeypatch.setenv('COCOLON_ANALYSIS_PREMIUM_RELATION_ROLLOUT', 'grounded.v1')
    monkeypatch.setattr('fcm_push_queue.enqueue_single_user_push_notification', AsyncMock())
    assert 'code' not in db.query('insert into auth.users values ($1)', [OWNER])
    assert 'code' not in db.query("insert into public.profiles values ($1, 'plus')", [OWNER])
    for i, (thought, action) in enumerate(records, 1):
        feeling = ('喜び' if i == 1 else '不安') if reading == 'feeling_contrast' else '平穏'
        details = MIXED_DETAILS[i - 1] if reading == 'mixed_feelings' else [dict(type=feeling, strength='medium')]
        if reading == 'memo_experience':
            labels = ('喜び', '悲しみ') if (thought, action) in MEMO_REACTIONS else ('平穏', '不安')
            details = [dict(type=labels[0], strength='strong') if i % 2 else dict(type=labels[1], strength='medium')]
        if reading == 'action_experience':
            label = '平穏' if records == ACTION_REACTIONS else '喜び'
            details = [dict(type=label, strength='strong') if i == 1 else dict(type='悲しみ', strength='medium')]
        if reading == 'daily_reasons':
            details = [dict(type='不安', strength='weak') if i == 1 else dict(type='喜び', strength='strong')]
        if reading == 'action_appraisal':
            details = [dict(type='不安', strength='strong') if i == 1 else dict(type='喜び', strength='medium')]
            if i == 2 and records == ACTION_STRENGTHS:
                details = [dict(type='不安', strength='weak')]
        category = ('仕事', '生活')[i - 1] if reading == 'support_context' else '趣味'
        result = db.query('''insert into public.emotions values ($1,$2,
            (now() at time zone 'UTC') - $3::integer * interval '1 day',$4,$5,$6,$7,$8)''',
            [str(UUID(int=920 + i)), OWNER, len(records) + 1 - i, thought, action, [category], [item['type'] for item in details],
             json.dumps(details, ensure_ascii=False)])
        assert 'code' not in result, result

    if not read_temporal_connection:
        variants = core.semantic_node_local_v4_ordinary_structure_variants

        def previous_guidance(*args, **kwargs):
            # Reconstruct the reader before wish contrasts. The later
            # deliberation reader can already describe these as two settings.
            absent = {reading, 'deliberation'} if reading == 'wish_contrast' else {reading}
            yield from ((name, messages) for name, messages in variants(*args, **kwargs) if name not in absent)

        monkeypatch.setattr(core, 'semantic_node_local_v4_ordinary_structure_variants', previous_guidance)
    seen = []

    def provider(request):
        body = json.loads(request.content)
        _, phase, authored = bind_reply(body['messages'])
        seen.append(phase)
        if phase == 'PLAN' and records == MEMO_WISHES:
            # The model can cite both sentences separately, even twice in
            # one node, then use the wish as a shared caption for both.
            view, choices, _ = restore_view(json.loads(body['messages'][1]['content']))
            aliases = {(field, quote): cue for (field, cue), quote in choices.items()}
            for node, field in zip(authored['nodes'], view['fields'], strict=True):
                number = field['field']
                parts = core._semantic_qualification_spans(field['text'])
                node['units'] = [dict(evidence=[dict(field=number, quote=aliases.get((number, part), part))
                                               for part in parts])] * (2 if number == 1 else 1)
        if phase == 'NODES' and records == MEMO_WISHES:
            for node in authored['nodes'].values():
                node['title'] = '日記を書きたかった。'
        if phase == 'PLAN' and any(action for _, action in records):
            view, choices, _ = restore_view(json.loads(body['messages'][1]['content']))
            aliases = {(field, quote): cue for (field, cue), quote in choices.items()}
            by_record = {}
            for field in view['fields']:
                number, quote = field['field'], field['text']
                by_record.setdefault(field['record'], []).append(
                    dict(evidence=[dict(field=number, quote=aliases.get((number, quote), quote))]))
            authored['nodes'] = [dict(node_id=f'n{i}', units=units) for i, units in enumerate(by_record.values(), 1)]
        if phase == 'RELATIONS':
            assert (guidance in body['messages'][0]['content']) is read_temporal_connection
            authored.setdefault('primary_structures', [])
            if reading in ('wish_action', 'wish_contrast'):
                # The two source fields establish the comparison, not a cause.
                authored['primary_structures'] = [dict(
                    anchors=['n1.u1.e1', 'n1.u2.e1', 'n2.u1.e1', 'n2.u2.e1'], scope='self_report',
                    decision_factor='不安の強さ', criterion='不安が強いと行動を抑制する',
                    case_reading='夕方は不安が強いため行動しなかった', heading='不安による選択')]
        return httpx.Response(200, json=dict(model=body['model'], usage=dict(completion_tokens=100),
            choices=[dict(finish_reason='stop', message=dict(role='assistant', content=json.dumps(authored)))]))

    source = SelfHostedSemanticAnalysisModelSource(endpoint='https://test.invalid/chat/completions',
        model=SEMANTIC_OCCURRENCE_V24_9B_MODEL, api_key='test', transport=httpx.MockTransport(provider),
        semantic_prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE)

    async def check():
        if records in (ACTION_STRENGTHS, MEMO_WISHES) and not read_temporal_connection:
            from fastapi import HTTPException
            # The identical captions could hide either the selected strength
            # or the different outcomes written after a common wish.
            with pytest.raises(HTTPException) as failure:
                await ensure_map(OWNER, model_source=source, paid_only=True)
            assert failure.value.status_code == 422 and failure.value.detail == 'analysis_saved_source_unavailable'
            return
        saved = map_response_for_renderer(await ensure_map(OWNER, model_source=source, paid_only=True), 'semantic.v3')
        if not read_temporal_connection and records == SUPPORT_BACKGROUND:
            assert saved['report_id'] and not saved['meta']['edges']
            assert saved['content_text'] == '同僚に相談した理由\n期限に間に合わせたかったため、同僚に相談しました。'
            return
        if not read_temporal_connection and records == SUPPORT_AIM:
            assert saved['report_id'] and not saved['meta']['edges']
            assert '同僚に手伝いを頼んだ理由' in saved['content_text']
            assert '自分でや' not in saved['content_text'] and '家では' not in saved['content_text']
            return
        if not read_temporal_connection and records == DINNER_INVITATIONS:
            # Previously the isolated refusal survived, but the other
            # reply and the invitation tying them together were lost.
            assert saved['report_id'] and not saved['meta']['edges']
            assert '断った理由' in saved['content_text']
            assert '夕食' not in saved['content_text'] and '応じ' not in saved['content_text']
            return
        if not read_temporal_connection and records == REQUEST_CONTEXT:
            # The older reading detected two isolated reasons but could
            # not retain the shared request or connect the decisions.
            assert saved['report_id'] and not saved['meta']['edges']
            assert 'シフトの交代' not in saved['content_text']
            assert all(word in saved['content_text'] for word in ('引き受けた理由', '断った理由'))
            return
        if reading in ('field_time', 'written_time', 'written_order', 'role_appraisal'):
            # The old guidance still produces no structure. The full original
            # records now independently support the same comparison. Verify
            # how it was recovered before checking the saved text and graph.
            assert saved['report_id'] and saved['has_visible_content']
            proof, = db.query(
                "select private_evidence->'graph'->'meaning_review'->'original_history' as recovery "
                "from public.analysis_observed_artifacts where id=$1 and user_id=$2",
                [saved['report_id'], OWNER])['rows']
            if read_temporal_connection:
                assert proof['recovery'] is None
            else:
                assert proof['recovery']['provider_phase'] == 'DIRECT_NO_STRUCTURE'
                assert proof['recovery']['method'] == 'CMEE_ORIGINAL_CHOICES'
                assert proof['recovery']['reviewed_count'] == len(records)
        elif not read_temporal_connection:
            assert saved['report_id'] is None and not saved['has_visible_content']
            assert saved['skip_reason'] == 'analysis_primary_structure_unavailable'
            return
        assert saved['refreshed'] and saved['report_id']
        if reading == 'memo_experience':
            assert saved['map_context']['mapped_count'] == len(records)
            axes = saved['meta']['overview']['primary_structures']
            assert len(axes) == len(saved['meta']['edges']) == len(records) // 2
            assert len(saved['meta']['nodes']) == len(records)
            assert {tuple(a['node_refs']) for a in axes} == {
                (e['from_ref'], e['to_ref']) for e in saved['meta']['edges'] if e['relation_kind'] == 'CONTEXT_CONTRAST'}
            if records != MEMO_WISHES:
                assert '「嬉しかった」と書いた記録には強い喜びが、「寂しくなった」と書いた記録には悲しみが' in saved['content_text']
                assert '写真を見たことは、二つの記録に共通' in saved['content_text']
            if records == MEMO_WISHES:
                assert {n['title'] for n in saved['meta']['nodes']} == {'日記を書いた', '日記を書かなかった'}
            if records != MEMO_REACTIONS:
                assert '日記を書きたいという気持ちは共通していますが、実際の行動は異なりました。' in saved['content_text']
                assert '「日記を書いた」という記録には深い穏やかさが、「日記を書かなかった」という記録には不安が' in saved['content_text']
            stored, = db.query("select private_evidence->'graph' as graph from public.analysis_observed_artifacts "
                               'where id=$1 and user_id=$2', [saved['report_id'], OWNER])['rows']
            for i, (thought, _) in enumerate(records, 1):
                record = str(UUID(int=920 + i))
                node, = (node for node in stored['graph']['nodes'] if node['record_refs'] == [record])
                assert {root['field_path'] for root in node['evidence_refs']} == {'memo'}
                assert {root['literal_sha256'] for root in node['evidence_refs']} == {
                    hashlib.sha256(part.encode()).hexdigest() for part in core._semantic_qualification_spans(thought)}
            reread = map_response_for_renderer(await ensure_map(OWNER, ensure=False, paid_only=True), 'semantic.v3')
            assert all(reread[key] == saved[key] for key in ('report_id', 'content_text', 'meta'))
            return
        assert saved['map_context']['mapped_count'] == 2
        axis, = saved['meta']['overview']['primary_structures']
        assert axis['scope'] == 'across_records'
        if reading in ('wish_action', 'wish_contrast'):
            assert '不安' not in json.dumps(saved['meta'], ensure_ascii=False)
        if reading == 'wish_contrast':
            assert 'どちらの場面でも練習に参加しました' in axis['description']
            assert {n['title'] for n in saved['meta']['nodes']} == {t.rstrip('。') for t, _ in records}
        if reading == 'role_in_setting':
            assert axis['description'] == ('読書会での進行役を、一方では「順番を決める役」、もう一方では「意見を整理する役」と捉えていました。'
                                           'どちらの場面でも、役割の捉え方と実際の行動が重なっています。')
            assert {n['title'] for n in saved['meta']['nodes']} == {'順番を決めました', '意見を整理しました'}
        if reading == 'setting_decision':
            assert axis['description'] == ('どちらも予定が詰まっていた日でしたが、依頼への対応は異なりました。'
                                           '仕事では引き受け、私生活では断りました。')
            assert {n['title'] for n in saved['meta']['nodes']} == {'仕事では依頼を引き受けました', '私生活では依頼を断りました'}
        if reading == 'paired_context':
            expected = {a if records == AVAILABILITY_REASONS else t for t, a in records}
            assert {n['title'] for n in saved['meta']['nodes']} == expected
            assert ('引き受けた理由' in axis['description']) == (records == AVAILABILITY_REASONS)
        if reading == 'action_experience':
            assert {n['title'] for n in saved['meta']['nodes']} == {t.rstrip('。') for t, _ in records}
            if records == ACTION_REACTIONS:
                assert '「ほっとした」と書いた記録には深い穏やかさが、「寂しくなった」と書いた記録には悲しみが' in axis['description']
                assert all(node['explanation'].count('手紙') == 1 for node in saved['meta']['nodes'])
            else:
                assert '「朝は本を読むのが楽しみだった」と書いた記録には強い喜びが' in axis['description']
                assert '「夜は本を読むのがつらかった」と書いた記録には悲しみが' in axis['description']
                assert '朝に本を読んだ' not in saved['content_text'] and '夜に本を読んだ' not in saved['content_text']
        if reading == 'action_appraisal':
            expected = {(t if records == ACTION_APPRAISALS else a).rstrip('。') for t, a in records}
            if records == ACTION_STRENGTHS:
                expected = {'強い不安', '少しの不安'}
                assert all(name in axis['description'] for name in expected)
            assert {n['title'] for n in saved['meta']['nodes']} == expected
            if records == ACTION_APPRAISALS:
                assert '「怖かった」と書いた記録には強い不安が、「楽しみだった」と書いた記録には喜びが' in axis['description']
                assert '練習に参加したことは、二つの記録に共通' in axis['description']
        if reading == 'feeling_contrast':
            assert '朝の記録には喜びが、夜の記録には不安が' in axis['description']
            assert {n['title'] for n in saved['meta']['nodes']} == {'朝の記録にある喜び', '夜の記録にある不安'}
            assert '朝の記録には喜びが、夜の記録には不安が' in saved['meta']['edges'][0]['explanation']
        if reading == 'mixed_feelings':
            difference = 'どちらの記録にも喜びと不安があります。喜びは朝の記録で、不安は夜の記録でより強く表れています。'
            assert axis['description'] == difference + '本を読みたいという気持ちも、本を読んだことも、二つの場面で共通しています。'
            assert {n['title'] for n in saved['meta']['nodes']} == {
                '朝の記録にある強い喜びと少しの不安', '夜の記録にある少しの喜びと強い不安'}
            assert saved['meta']['edges'][0]['explanation'] == difference
        for thought, action in records:
            expected = thought.replace('時は', 'ときは') + action.removeprefix('私は')
            if reading in ('action_appraisal', 'action_experience'):
                expected = action.rstrip('。')
            elif reading in ('recorded_context', 'related_context'):
                expected = f'「{action[:-1]}」と書いた記録には「{thought[:-1]}」とあります。'
            elif reading == 'support_context':
                expected = thought + '、' + {'同僚に相談した。': '同僚に相談しました。', '一人で進めた。': '一人で進めました。',
                                          '同僚に手伝いを頼んだ。': '同僚に手伝いを頼みました。', '自分でやった。': '自分でやりました。'}[action]
                if records == SUPPORT_BACKGROUND:
                    expected = expected.partition('。')[2]
                assert saved['meta']['edges'][0]['label'] == '進め方の違い'
                assert all(not n['context'] for n in saved['meta']['nodes'])
            elif reading == 'invitation_context':
                expected = thought.split('。')[1]
                assert '参加しました' not in axis['description']
                if records == MOVIE_THOUGHTS:
                    assert '理由' not in axis['description']
            elif records == REQUEST_THOUGHT:
                assert '同僚に当番を頼まれた' in axis['description']
                assert '理由' not in axis['description']
                expected = thought.split('。')[1]
            elif reading == 'request_context':
                assert '職場の同僚からシフトの交代を頼まれた' in axis['description']
                expected = thought.split('。')[1] + ('、引き受けました。' if action == '引き受けた。' else '、断りました。')
            elif reading == 'deliberation':
                expected = thought + '、展示会の受付' + ('を引き受けました。' if '引き受けた' in action else 'については返事を保留しました。')
            elif reading == 'scene_reason':
                expected = thought + '、' + ('準備の手伝いを断りました。' if '断った' in action else '準備の手伝いを引き受けました。')
            elif reading == 'situated_context':
                expected = f'{action[:-1]}理由'
                assert '「' + thought.split('、')[-1][:-2] + '」' in axis['description']
            elif reading == 'linked_context':
                earlier, reason = thought.split('。でも、')
                expected = f'「{earlier}」と書いた場面では、{action[:-1]}理由に「{reason[:-2]}」を挙げています。'
            elif reading == 'daily_reasons':
                assert '「練習に行かなかった」という記録には少しの不安が、「練習に行った」という記録には強い喜びがあります。' in axis['description']
                expected = thought + ('、練習に行きませんでした。' if '行かな' in action else '、練習に行きました。')
            elif reading == 'reply_reasons':
                expected = ('断ったのは' if '断った' in action else '引き受けたのは') + f'「{thought}」'
            elif reading == 'linked_reply':
                assert thought.rstrip('。') in axis['description']
                expected = '返事を保留しました' if '保留' in action else '休日出勤を引き受けました'
            elif reading == 'paired_context':
                expected = '時間に余裕があったときは引き受け、なかったときは断りました。' if records == AVAILABILITY_REASONS else '資料を説明したこと'
            elif reading == 'setting_decision':
                expected = '予定が詰まっていた日'
            elif reading == 'role_in_setting':
                expected = thought.split('進行役は')[1].split('だと')[0]
            elif reading == 'mixed_feelings':
                expected = '本を読みたいという気持ちも、本を読んだことも'
            elif reading == 'feeling_contrast':
                expected = '手紙を書きたいという気持ちも、手紙を書いたことも'
            elif reading == 'wish_action':
                expected = f'「{thought.rstrip("。")}」という記録では、{action}'
            elif reading == 'wish_contrast':
                expected = f'「{thought.rstrip("。")}」'
            elif reading not in ('role_appraisal', 'shared_actor'):
                expected = expected.replace('私は', '')
            assert expected in axis['description']
        assert 'ため' not in axis['description']
        edge, = saved['meta']['edges']
        assert edge['relation_kind'] == 'CONTEXT_CONTRAST'
        if any(action for _, action in records):
            stored, = db.query("select private_evidence->'graph' as graph from public.analysis_observed_artifacts "
                'where id=$1 and user_id=$2', [saved['report_id'], OWNER])['rows']
            for i, (thought, action) in enumerate(records, 1):
                record = str(UUID(int=920 + i))
                node, = (node for node in stored['graph']['nodes'] if record in node['record_refs'])
                assert {root['field_path']: root['literal_sha256'] for root in node['evidence_refs']} == {
                    'memo': hashlib.sha256(thought.encode()).hexdigest(),
                    'memo_action': hashlib.sha256(action.encode()).hexdigest(),
                }
        reread = map_response_for_renderer(await ensure_map(OWNER, ensure=False, paid_only=True), 'semantic.v3')
        assert reread['report_id'] == saved['report_id']
        assert reread['content_text'] == saved['content_text'] and reread['meta'] == saved['meta']
        if records == SUPPORT_BACKGROUND:
            assert 'code' not in db.query("update public.profiles set subscription_tier='premium' where id=$1", [OWNER])
            premium = map_response_for_renderer(await ensure_map(OWNER, ensure=False, paid_only=True), 'semantic.v3')
            assert premium['report_id'] == saved['report_id']
            assert premium['meta']['edges'] == saved['meta']['edges']
            assert [(n['title'], n['context']) for n in premium['meta']['nodes']] == [
                (action[:-1], ['選んだ理由', '期限に間に合わせたかった']) for _, action in records]
            assert '時間に余裕がありました' in premium['content_text']

    asyncio.run(check())
    assert seen == ['PLAN', 'NODES', 'RELATIONS']


@pytest.mark.parametrize(('prior_reading', 'fresh_reading'), (
    ('original', 'unpunctuated_reason'), ('unpunctuated_reason', 'written_time'), ('written_time', 'written_order'),
    ('written_order', 'role_appraisal'), ('role_appraisal', 'field_time'), ('field_time', 'shared_actor'),
    ('shared_actor', 'wish_action'), ('wish_action', 'wish_contrast'), ('deliberation', 'wish_contrast'), ('wish_contrast', 'feeling_contrast'),
    ('feeling_contrast', 'mixed_feelings'),
    ('mixed_feelings', 'role_in_setting'),
    ('role_in_setting', 'setting_decision'),
    ('setting_decision', 'paired_context'),
    ('paired_context', 'action_appraisal'),
    ('action_appraisal', 'action_experience'),
    ('action_experience', 'memo_experience'),
    ('unpunctuated_reason', 'daily_reasons'),
))
def test_merge_reuses_old_ordinary_receipts_and_selects_wider_guidance_for_fresh_work(
        synthetic_map_owner, monkeypatch, prior_reading, fresh_reading):
    records = (
        ('外の音が小さかったので', '私は窓側の席を選びました。'),
        ('外の工事音が続いていたので', '私は窓側の席を選びませんでした。'),
        ('手帳を閉じたら、心拍が落ち着いた。', ''),
    )
    # A standalone action now also supports a direct comparison of the
    # two reasons. Keep testing the earlier guidance on a multi-event note.
    if fresh_reading != 'daily_reasons':
        records = ((records[0][0], records[0][1] + 'そこで録音を聞き直しました。'), *records[1:])
    if fresh_reading in ('written_time', 'written_order'):
        records += tuple((text, '') for text in WRITTEN_TIMES)
    if fresh_reading == 'written_order':
        records += WRITTEN_ORDERS
    if fresh_reading == 'role_appraisal':
        records = WRITTEN_ORDERS + WRITTEN_ROLE_APPRAISALS
    if fresh_reading == 'field_time':
        records = WRITTEN_ROLE_APPRAISALS + FIELD_TIMES
    if fresh_reading == 'shared_actor':
        records = FIELD_TIMES + SHARED_ROLE_ACTIONS
    if fresh_reading == 'wish_action':
        records = SHARED_ROLE_ACTIONS + WISH_ACTIONS
    if fresh_reading == 'wish_contrast':
        records = OPPOSITE_WISHES if prior_reading == 'deliberation' else WISH_ACTIONS + OPPOSITE_WISHES
    if fresh_reading == 'feeling_contrast':
        records = OPPOSITE_WISHES + SHARED_WISH_AND_ACTION
    if fresh_reading == 'mixed_feelings':
        records = MIXED_FEELINGS + SHARED_WISH_AND_ACTION
    if fresh_reading == 'role_in_setting':
        records = MIXED_FEELINGS + ROLE_IN_SETTING
    if fresh_reading == 'setting_decision':
        records = ROLE_IN_SETTING + SETTING_DECISIONS
    if fresh_reading == 'paired_context':
        records = SETTING_DECISIONS + EVENT_STATES
    if fresh_reading == 'action_appraisal':
        records = EVENT_STATES + ACTION_APPRAISALS
    if fresh_reading == 'action_experience':
        records = ACTION_APPRAISALS + ACTION_REACTIONS
    if fresh_reading == 'memo_experience':
        records = ACTION_REACTIONS + MEMO_REACTIONS
    snapshot = source_snapshot(len(records), tier='plus')
    for row, (thought, action) in zip(snapshot['members'], records, strict=True):
        row['original'].update(memo=thought, memo_action=action)
    if fresh_reading in ('mixed_feelings', 'role_in_setting'):
        for row, details in zip(snapshot['members'][:2], MIXED_DETAILS, strict=True):
            row['original'].update(emotions=[item['type'] for item in details], emotion_details=details)
    if fresh_reading in ('feeling_contrast', 'mixed_feelings'):
        for row, feeling in zip(snapshot['members'][-2:], ('喜び', '不安'), strict=True):
            row['original'].update(emotions=[feeling], emotion_details=[dict(type=feeling, strength='strong')])
    stage = _merge_snapshot(snapshot)
    old = _bind_ordinarily(stage, merge_artifact(stage, source_reading=True), ordinary_reading=prior_reading)
    new = _bind_ordinarily(stage, merge_artifact(stage, source_reading=True), ordinary_reading=fresh_reading)
    assert old['phases'][-1]['messages_sha256'] != new['phases'][-1]['messages_sha256']

    cache = {}
    remaining = core.SEMANTIC_MAP_NODE_LOCAL_V4_TOKEN_BUDGET
    for receipt in old['phases']:
        cache[receipt['phase']] = (remaining, receipt)
        remaining -= receipt['completion_tokens']

    async def read_cache(source, prepared):
        return cache

    monkeypatch.setattr(analysis_job_progress, 'map_merge_phase_responses', read_cache)
    calls = []

    def provider(request):
        receipt = new['phases'][len(calls)]
        assert core.semantic_map_hash(json.loads(request.content)['messages']) == receipt['messages_sha256']
        calls.append(receipt['phase'])
        return httpx.Response(200, json=dict(model='test-map-model', usage=dict(completion_tokens=100),
            choices=[dict(finish_reason='stop', message=dict(role='assistant', content=receipt['raw']))]))

    transport = SelfHostedSemanticAnalysisModelSource(endpoint='https://test.invalid/chat/completions',
        model='test-map-model', api_key='test', transport=httpx.MockTransport(provider),
        semantic_prompt_version=stage.prompt_version)
    resumed = asyncio.run(transport(stage, per_phase=True))
    assert json.loads(resumed.raw) == old and not calls
    cache.clear()
    acquired = asyncio.run(transport(stage, per_phase=True))
    assert json.loads(acquired.raw) == new and calls == ['PLAN', 'NODES', 'RELATIONS']


def test_preserves_existing_commitment_and_appends_a_separately_supported_comparison():
    snapshot = source_snapshot(3, tier='plus')
    snapshot['members'][0]['original'].update(memo='対応できる範囲は先に伝えたあと、追加の依頼も担当する前提で話が進められていた。',
                                             memo_action=ACTION)
    snapshot['members'][1]['original'].update(memo='静かに過ごしたくて、私は夕方の予定を見送った。', memo_action='')
    snapshot['members'][2]['original'].update(memo='夜の予定を取り下げたら、家でゆっくり食べられた。', memo_action='')
    stage = _merge_snapshot(snapshot)
    artifact = _bind_ordinarily(stage, merge_artifact(stage, source_reading=True), commitment=True)
    result = core.build_semantic_stage(stage, response(stage, artifact))
    projection = result.artifact.safe_projection(authenticated_owner_scope=OWNER)
    first, second = projection['overview']['primary_structures']
    assert first['scope'] == 'in_this_record' and '追加の依頼への返事' in first['title']
    assert second['scope'] == 'across_records' and '予定の調整' in second['title']
    assert {edge['relation_kind'] for edge in projection['edges']} == {'SHARED_MEANING', 'CONTEXT_CONTRAST'}
    assert result.coverage['mapped_count'] == 3
    review = result.artifact.private_evidence()['graph']['meaning_review']
    assert len(review[REVIEW_KEY]) == 2 and all(valid_axis_proof(proof) for proof in review[REVIEW_KEY])
    ordinary, = review['original_ordinary_structure_roots']
    assert ordinary['title'] == second['title'] and len(ordinary['records']) == 2
    artifact['phases'][-1]['logical_messages_sha256'] = '0' * 64
    with pytest.raises(core.AnalysisSemanticMapError, match='lineage_invalid'):
        core.assemble_semantic_node_local_v4(stage, artifact)


def test_distinct_actions_with_the_same_written_result_get_a_shared_edge():
    snapshot = source_snapshot(2, tier='plus')
    notes = ('手帳を閉じたら、心拍が落ち着いた。', '窓を開いたら、心拍が落ち着いた。')
    for row, note in zip(snapshot['members'], notes, strict=True):
        row['original'].update(memo=note, memo_action='')
    stage = _merge_snapshot(snapshot)
    artifact = _bind_ordinarily(stage, merge_artifact(stage, source_reading=True))
    result = core.build_semantic_stage(stage, response(stage, artifact))
    projection = result.artifact.safe_projection(authenticated_owner_scope=OWNER)
    axis, = projection['overview']['primary_structures']
    assert axis['scope'] == 'across_records'
    assert axis['criterion'] == 'どちらの場面でも、行動したあとに、心拍が落ち着いたと記録しています。'
    assert axis['description'].count('手帳を閉じた') == axis['description'].count('窓を開いた') == 1
    assert projection['edges'][0]['relation_kind'] == 'SHARED_MEANING'
    assert result.coverage['mapped_count'] == 2


def test_keeps_the_different_written_outcomes_of_a_shared_aspect():
    snapshot = source_snapshot(2, tier='plus')
    notes = ('午後の遠出の予定を取り下げたら、落ち着いて夕食を食べられた。',
             '翌日の予定を増やさずにいたら、気持ちが落ち着いた。')
    for row, note in zip(snapshot['members'], notes, strict=True):
        row['original'].update(memo=note, memo_action='')
    stage = _merge_snapshot(snapshot)
    artifact = _bind_ordinarily(stage, merge_artifact(stage, source_reading=True))
    result = core.build_semantic_stage(stage, response(stage, artifact))
    projection = result.artifact.safe_projection(authenticated_owner_scope=OWNER)
    axis, = projection['overview']['primary_structures']
    assert axis['scope'] == 'across_records'
    assert axis['title'] == '予定の調整をめぐる二つの場面' and 'その後の落ち着き' in axis['criterion']
    assert '落ち着いて夕食を食べられた' in axis['description'] and '気持ちが落ち着いた' in axis['description']
    assert projection['edges'][0]['relation_kind'] == 'CONTEXT_CONTRAST'


@pytest.mark.parametrize('tier', ['plus', 'premium'])
@pytest.mark.parametrize('reading,before,after,act,first,second', [
    ('memo_experience', '散歩に行って、とても嬉しかった。', '散歩に行って少し寂しくなった。', '', 'とても嬉しかった', '少し寂しくなった'),
    ('memo_experience', '手紙を読んですごく嬉しかった。', '手紙を読んでちょっと寂しくなった。', '', 'すごく嬉しかった', 'ちょっと寂しくなった'),
    ('paired_context', '発表の前はとても緊張していた。', '発表の前は少し落ち着いていた。', '資料を説明した。', 'とても緊張していた', '少し落ち着いていた'),
    ('action_appraisal', '練習に参加するのがとても怖かった。', '練習に参加するのが少し楽しみだった。', '練習に参加した。', 'とても怖かった', '少し楽しみだった'),
    ('action_experience', '本を読んでとても嬉しかった。', '本を読んで少し寂しくなった。', '本を読んだ。', 'とても嬉しかった', '少し寂しくなった'),
])
def test_degree_words_stay_in_the_same_supported_comparison(tier, reading, before, after, act, first, second):
    snapshot = source_snapshot(2, tier=tier)
    for row, thought in zip(snapshot['members'], (before, after), strict=True):
        row['original'].update(memo=thought, memo_action=act, category=['趣味'])
    stage = _merge_snapshot(snapshot)
    artifact = _bind_ordinarily(stage, merge_artifact(stage, source_reading=True), ordinary_reading=reading)
    result = core.build_semantic_stage(stage, response(stage, artifact))
    projection = result.artifact.safe_projection(authenticated_owner_scope=OWNER)
    plus, plus_text = map_projection_for_plan(projection, 'plus')
    premium, premium_text = map_projection_for_plan(projection, 'premium')
    assert len(plus['edges']) == 1 and plus['edges'] == premium['edges']
    assert result.coverage['mapped_count'] == 2
    assert all(part in plus_text and part in premium_text for part in (first, second))


@pytest.mark.parametrize('tier', ['plus', 'premium'])
@pytest.mark.parametrize('before,after,action,common,check_time', [
    ('友達と話して、少し安心した。', '友達と話して、とても寂しくなった。', '', '友達と話した', False),
    ('私は友達と話して、少し安心しました。', '友達と話して、とても寂しくなった。',
     '友達と話しました。', '友達と話した', False),
    ('同僚と電話して少し安心した！', '同僚と電話してとても寂しくなった。', '', '同僚と電話した', False),
    ('昨日、散歩して少し安心した。', '今日、散歩してとても寂しくなった。', '', '散歩した', True),
    ('休憩して少し安心した。', '休憩してとても寂しくなった。', '休憩しました。', '休憩した', False),
    ('帰って少し安心した。', '帰ってとても寂しくなった。', '', '帰った', False),
    ('昨日、母と会って少し安心した。', '今日、母と会ってとても寂しくなった。', '', '母と会った', True),
    ('昨日、映画を見て少し安心した！', '今日、映画を見てとても寂しくなった。', '', '映画を見た', True),
    ('手紙を読んで少し安心した!', '手紙を読んでとても寂しくなった。', '手紙を読んだ。', '手紙を読んだ', False),
])
def test_shared_reaction_keeps_the_person_time_and_selected_feelings(tier, before, after, action, common, check_time):
    snapshot = source_snapshot(2, tier=tier)
    for row, thought, emotion, strength in zip(snapshot['members'], (before, after),
                                              ('平穏', '悲しみ'), ('weak', 'strong'), strict=True):
        row['original'].update(memo=thought, memo_action=action, category=['人間関係' if 'と' in common else '趣味'],
                               emotions=[emotion], emotion_details=[dict(type=emotion, strength=strength)])
    stage = _merge_snapshot(snapshot)
    reading = 'action_experience' if action else 'memo_experience'
    artifact = _bind_ordinarily(stage, merge_artifact(stage, source_reading=True), ordinary_reading=reading)
    result = core.build_semantic_stage(stage, response(stage, artifact))
    projection = result.artifact.safe_projection(authenticated_owner_scope=OWNER)
    plus, text = map_projection_for_plan(projection, 'plus')
    premium, premium_text = map_projection_for_plan(projection, 'premium')
    assert result.coverage['mapped_count'] == 2
    assert len(plus['edges']) == 1 and premium['edges'] == plus['edges']
    for body in (text, premium_text):
        assert common + 'ことは、二つの記録に共通しています。' in body
        assert all(s in body for s in ('少し安心し', '少しの穏やかさ', 'とても寂しくなった', '強い悲しみ'))
        assert all(s not in body for s in ('からです', 'ためです', '！。', '!。'))
        if check_time:
            assert '昨日、' in body and '今日、' in body


@pytest.mark.parametrize('tier', ['plus', 'premium'])
@pytest.mark.parametrize('first,act', [
    ('母が友達と話して少し安心した。', ''),
    ('「友達と話して少し安心した」と聞いた。', ''),
    ('友達と話して少し安心したらしい。', ''),
    ('友達と話して少し安心した？', ''),
    ('友達と話して少し安心した！？', ''),
    ('明日、友達と話して少し安心した。', ''),
    ('仮に友達と話して少し安心した。', ''),
    ('同僚と話して少し安心した。', ''),
    ('友達と電話して少し安心した。', ''),
    ('友達と話してとても寂しくなりました！', ''),
    ('友達と話して少し安心した。', '友達と話さなかった。'),
    ('友達と話して少し安心した。', '母が友達と話した。'),
    ('友達と話して少し安心した。', '友達と話したかった。'),
    ('友達と話して少し安心した。', '同僚と話した。'),
])
def test_shared_reaction_rejects_unsupported_interactions(tier, first, act):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates

    snapshot = source_snapshot(2, tier=tier)
    for row, thought, action, emotion in zip(snapshot['members'], (first, '友達と話してとても寂しくなった。'),
                                            (act, ''), ('平穏', '悲しみ'), strict=True):
        row['original'].update(memo=thought, memo_action=action, category=['人間関係'],
                               emotions=[emotion], emotion_details=[dict(type=emotion, strength='strong')])
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    nodes = [dict(node_id=f"n{f['field']}", perspective='SELF', units=[
        dict(source_mode='RECORDED', unknowns=[], evidence=[dict(field=f['field'], quote=f['text'])])])
        for f in material['fields']]
    assert not ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('memo_experience'))


@pytest.mark.parametrize('tier', ['plus', 'premium'])
@pytest.mark.parametrize('first,second,emotion,strength,admit', [
    ('会議に参加して疲れた。', '会議に参加して疲れた。', '平穏', 'strong', True),
    ('会議に参加して疲れた。', '会議に参加して疲れた。', '不安', 'weak', False),
    ('昨日、散歩して疲れた。', '今日、散歩して疲れた。', '平穏', 'strong', True),
    ('兄が散歩して疲れた。', '散歩して疲れた。', '平穏', 'strong', False),
    ('散歩しなくて疲れた。', '散歩して疲れた。', '平穏', 'strong', False),
    ('会議に参加して、少し安心しました。', '会議に参加して、とても不安でした。', '平穏', 'strong', True),
    ('昨日、上司に相談して不安になった。', '今日、上司に相談して不安になった。', '不安', 'strong', True),
    ('昨日、上司に相談して不安になった。', '今日、上司に相談して不安になった。', '不安', 'weak', False),
    ('昨日、上司に相談して不安になった。', '上司に相談して不安になった。', '不安', 'strong', False),
    ('昨日、妹が上司に相談して不安になった。', '今日、上司に相談して不安になった。', '不安', 'strong', False),
])
def test_shared_experience_uses_distinct_written_scenes_and_selected_strength(tier, first, second, emotion, strength, admit):
    snapshot = source_snapshot(2, tier=tier)
    for row, memo, label, level in zip(snapshot['members'], (first, second), (emotion, '不安'), ('weak', strength), strict=True):
        row['original'].update(memo=memo, memo_action='', category=['仕事'], emotions=[label],
                               emotion_details=[dict(type=label, strength=level)])
    stage = _merge_snapshot(snapshot)
    artifact = merge_artifact(stage, source_reading=True)
    if not admit:
        with pytest.raises(KeyError, match='memo_experience'):
            _bind_ordinarily(stage, artifact, ordinary_reading='memo_experience')
        return
    art = _bind_ordinarily(stage, artifact, ordinary_reading='memo_experience')
    result = core.build_semantic_stage(stage, response(stage, art))
    projection = result.artifact.safe_projection(authenticated_owner_scope=OWNER)
    view, text = map_projection_for_plan(projection, tier)
    assert result.coverage['mapped_count'] == len(view['nodes']) == 2 and len(view['edges']) == 1
    assert '強い不安' in text and ('少しの不安' if emotion == '不安' else '少しの穏やかさ') in text
    if emotion == '不安':
        assert all(word in text for word in ('昨日、', '今日、', '感情の強さ'))


def _choices_for_view(reading, notes):
    snapshot = source_snapshot(len(notes), tier='plus')
    for row, note in zip(snapshot['members'], notes, strict=True):
        memo, action = (note, '') if isinstance(note, str) else note
        row['original'].update(memo=memo, memo_action=action, category=['仕事'])
    stage = _merge_snapshot(snapshot)
    data = _bind_ordinarily(stage, merge_artifact(stage, source_reading=True), ordinary_reading=reading)
    result = core.build_semantic_stage(stage, response(stage, data))
    return result.artifact.safe_projection(authenticated_owner_scope=OWNER)


@pytest.mark.parametrize('reading,notes,kind', [
    ('split_decision', (('忘れないように', 'メモを取った。'), ('忘れないように', '写真を撮った。')), '行動の目的'),
    ('split_decision', (('記録に残したくて', '私はメモを取った。'), ('記録に残したくて', '私は写真を撮った。')), '行動の目的'),
    ('split_decision', (('後で確認するために、', 'メモを取りました。'), ('後で確認するために、', '写真を撮った。')), '行動の目的'),
    ('split_decision', (('後輩が断りづらくなるかもしれないと思ったので', '返事を保留した。'),
                        ('後輩が休みやすくなると思ったので', '休日出勤を引き受けた。')), '選んだ理由'),
    ('role_in_setting', ROLE_IN_SETTING, '役割の捉え方'),
    ('paired_context', AVAILABILITY_REASONS, '選んだ理由'),
    ('original', ('忘れないように、私はメモを取った。', '忘れないように、私は写真を撮った。'), '行動の目的'),
    ('original', ('忘れないように、私はメモを取りました。', '忘れないように、私は写真を撮りました。'), '行動の目的'),
    ('original', ('後で確認するために、私はメモを取った。', '後で確認するために、私は写真を撮った。'), '行動の目的'),
])
def test_two_witnessed_choices_are_readable_without_a_second_structure(reading, notes, kind):
    saved = _choices_for_view(reading, notes)
    plus, original = map_projection_for_plan(saved, 'plus')
    premium, body = map_projection_for_plan(saved, 'premium')
    assert body != original and all(n['title'] in body for n in premium['nodes'])
    assert premium['edges'] == plus['edges']
    assert len(premium['nodes']) == 2
    for node, old in zip(premium['nodes'], plus['nodes'], strict=True):
        label, source = node['context']
        assert label == kind and source in node['explanation']
        assert dict(node, context=[]) == old
    assert (plus, original) == map_projection_for_plan(saved, 'plus')
    assert all(not n['context'] for n in map_projection_for_plan(saved, 'free')[0]['nodes'])
    saved['nodes'][0]['unknowns'] = ['未確認です。']
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


def test_chronology_is_not_a_reason_and_does_not_suppress_another_comparison():
    saved = _choices_for_view('written_order', ('時刻表を確かめた後は、私は乗車券を買いました。',
                               '手帳を閉じたら、心拍が落ち着いた。', '窓を開いたら、心拍が落ち着いた。'))
    plus, body = map_projection_for_plan(saved, 'plus')
    assert '心拍が落ち着いた' in body and '乗車券を買いました' in body
    assert len(plus['edges']) == 1 and all(not node['context'] for node in plus['nodes'])
    assert (plus, body) == map_projection_for_plan(saved, 'premium')


@pytest.mark.parametrize('act', ('引き受けました', '引き受けた'))
def test_same_decision_keeps_two_personal_reasons_separate(act):
    saved = _choices_for_view('original', (f'部下として上司の力になりたくて、私は休日出勤を{act}。',
                                           f'仕事そのものに興味があったので、私は休日出勤を{act}。'))
    plus, first = map_projection_for_plan(saved, 'plus')
    premium, second = map_projection_for_plan(saved, 'premium')
    assert first != second
    assert all(part in first for part in ('部下として上司の力になりたかった', '仕事そのものに興味があった', '休日出勤を引き受けた'))
    assert all(part in second for part in ('部下として上司の力になりたい', '仕事そのものへの興味', '休日出勤を引き受けた'))
    assert len({n['title'] for n in plus['nodes']}) == 2 and all(not n['context'] for n in plus['nodes'])
    assert all(n['title'] == '休日出勤を' + act for n in premium['nodes'])
    assert {n['context'][1] for n in premium['nodes']} == {'部下として上司の力になりたくて', '仕事そのものに興味があったため'}
    for n in premium['nodes']:
        assert n['context'][0] == '選んだ理由' and n['context'][1] in n['explanation']
    assert plus['edges'] == premium['edges'] and map_projection_for_plan(saved, 'plus') == (plus, first)
    assert all(not n['context'] for n in map_projection_for_plan(saved, 'free')[0]['nodes'])
    saved['nodes'][0]['unknowns'] = ['未確認です。']
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize('variant', ('review', 'no_categories', 'other', 'different', 'future', 'third_party',
                                     'different_person', 'same_response', 'unconnected', 'missing_action'))
def test_split_decision_keeps_an_expectation_separate_from_the_outcome(variant):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates

    first = {'different_person': '先輩が断りづらくなると思ったので', 'unconnected': '後輩が断りづらくなると思った。'
             }.get(variant, '後輩が断りづらくなるかもしれないと思ったので')
    action = {'future': '返事を保留する予定だ。', 'third_party': '部長が返事を保留した。',
              'same_response': '休日出勤を引き受けました。'}.get(variant, '返事を保留した。')
    snapshot = source_snapshot(2, tier='plus')
    cases = [(first, action), ('後輩が休みやすくなると思ったので', '休日出勤を引き受けた。')]
    for i, (row, (thought, act)) in enumerate(zip(snapshot['members'], cases, strict=True)):
        category = [] if variant == 'no_categories' else ['家族' if i and variant == 'different' else '仕事']
        row['original'].update(memo=thought, memo_action=act, category=category)
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    nodes, pending = [], set()
    for i, record in enumerate(material['records']):
        fields = [f for f in material['fields'] if f['record'] == record['record']]
        memo = next(f for f in fields if f['field_path'] == 'memo')
        unknowns = []
        if variant == 'review':
            pending.add((memo['field'], memo['text']))
            unknowns.append(dict(source_field=memo['field'], source_quote=memo['text']))
        roots = [dict(field=f['field'], quote=f['text']) for f in fields
                 if variant != 'missing_action' or f['field_path'] != 'memo_action']
        nodes.append(dict(node_id=f'n{i+1}', perspective='OBSERVED_INTERACTION' if variant == 'other' and i else 'SELF',
                          units=[dict(source_mode='RECORDED', unknowns=unknowns, evidence=roots)]))
    options = core._ordinary_reading_options('split_decision')
    if variant == 'review':
        assert ordinary_structure_candidates(prepared, material, nodes, pending_appraisals=pending, **options)
        assert not ordinary_structure_candidates(prepared, material, nodes, **options)
        for node in nodes:
            node['units'][0]['unknowns'] = []
    entries = ordinary_structure_candidates(prepared, material, nodes, **options)
    if variant in ('review', 'no_categories'):
        entry, = entries
        assert all(s in entry['visible']['description'] for s in (first, '返事を保留しました', '休みやすくなると思った'))
        assert all(len(roots) == 2 for roots, *_ in entry['scenes'])
    else:
        assert not entries


@pytest.mark.parametrize('notes,kind', [
    (('後輩が断りづらくなるかもしれないと思ったので、返事を保留した。',
      '後輩が休みやすくなると思ったので休日出勤を引き受けた。'), '選んだ理由'),
    ((('後輩が断りづらくなるかもしれないと思ったので', '返事を保留した。'),
      '後輩が休みやすくなると思ったので、休日出勤を引き受けた。'), '選んだ理由'),
    (('忘れないようにメモを取った。', '忘れないように写真を撮った。'), '行動の目的'),
])
def test_written_decision_keeps_the_same_comparison_across_field_boundaries(notes, kind):
    saved = _choices_for_view('written_decision', notes)
    plus, original = map_projection_for_plan(saved, 'plus')
    premium, body = map_projection_for_plan(saved, 'premium')
    assert len(plus['edges']) == 1 and plus['edges'] == premium['edges'] and original != body
    assert all(node['context'][0] == kind and node['context'][1] in node['explanation'] for node in premium['nodes'])


@pytest.mark.parametrize('variant', ('past', 'unknown', 'fragment', 'partial', 'future', 'unanswered',
                                     'not_self', 'original', 'different_actor', 'second_sentence', 'unconnected'))
def test_written_decision_never_takes_a_prediction_or_question_as_a_past_act(variant):
    reply = '後輩が休みやすくなると思ったので、休日出勤を引き受けた。'
    quote = {'partial': '後輩が休みやすくなると思ったので',
             'different_actor': reply.replace('休日', '母が休日'),
             'future': reply.replace('引き受けた', '引き受けたい'),
             'second_sentence': reply + 'というのは私の想像です。',
             'unconnected': reply.replace('ので、', '。')}.get(variant, reply)
    root = dict(field=1, quote=quote)
    field = dict(field=1, record=1, field_path='memo', text=reply if variant == 'partial' else quote,
                 fragment_is_complete_field=variant != 'fragment',
                 source_role='ORIGINAL_INPUT' if variant == 'original' else 'USER_DEEP_INSIGHT_ANSWER')
    record = dict(record=1, deep_insight_question=None if variant == 'unanswered' else '出勤を引き受けた理由は何ですか？')
    unit = dict(evidence=[root], unknowns=[{}] if variant == 'unknown' else [], source_mode='PERSON_WISH')
    node = dict(units=[unit], perspective='OTHER' if variant == 'not_self' else 'SELF', meaning='実行したい')
    core._ground_written_answer_choices(dict(records=[record],fields=[field]), [node])
    if variant == 'past':
        assert unit['source_mode'] == 'RECORDED' and not node['meaning'] and node['title'] == '休日出勤を引き受けた'
    else:
        assert unit['source_mode'] == 'PERSON_WISH'


@pytest.mark.parametrize('notes', [
    LINKED_REPLIES,
    tuple(memo + act for memo, act in LINKED_REPLIES),
    (('引き受けようかと考えた。でも、自分が先に引き受けると後輩が断りづらくなると思ったので', '返事を保留した。'),
     ('一度は断ろうかと思った。けれど、後輩が休みやすくなると思った。', 'そのため、休日出勤を引き受けた。')),
])
def test_linked_reply_compares_predictions_without_treating_the_first_thought_as_a_reply(notes):
    saved = _choices_for_view('linked_reply', notes)
    plus, comparison = map_projection_for_plan(saved, 'plus')
    premium, reading = map_projection_for_plan(saved, 'premium')
    assert len(plus['edges']) == 1 and plus['edges'] == premium['edges']
    assert all(not n['context'] for n in plus['nodes'])
    assert all(part in comparison for part in ('断りづらくなる', '休みやすくなる', '保留しました', '引き受けました'))
    assert {n['title'] for n in premium['nodes']} == {'返事を保留した', '休日出勤を引き受けた'}
    for node in premium['nodes']:
        label, reason = node['context']
        assert label == '選んだ理由' and reason in node['explanation'] and node['title'] in reading
        assert ('断りづらくなる' in reason) == ('保留' in node['title'])
    if '引き受けようか' in notes[0][0]:
        assert '「引き受けようか」' in reading and '「断ろうか」' in reading
        assert '引き受けようか' not in comparison
        assert '引き受けようか' in premium['nodes'][0]['context'][1]
    assert '後輩が断りづらくなった' not in comparison + reading
    assert (plus, comparison) == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize('variant', ('unlinked', 'guess', 'other', 'review', 'partial', 'other_reply', 'different',
                                     'later_wish', 'future', 'unresolved', 'fragment', 'only_first_reason'))
def test_linked_reply_excludes_unwitnessed_or_unrelated_decisions(variant):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates

    snapshot = source_snapshot(2, tier='plus')
    for i, (row, (thought, action)) in enumerate(zip(snapshot['members'], LINKED_REPLIES, strict=True)):
        if not i:
            thought = {'guess': 'たぶん' + thought, 'other': '先輩が' + thought,
                       'different': thought.replace('後輩', '同僚'),
                       'later_wish': '後で断ればよかったと思った。でも、' + thought,
                       'only_first_reason': '断ろうかと思った。でも、' + LINKED_REPLIES[1][0]}.get(variant, thought)
            action = {'unlinked': '返事を保留した。', 'other_reply': 'だから、同僚が返事を保留した。',
                      'future': 'だから、返事を保留する予定だ。', 'unresolved': action + 'というのは想像です。'}.get(variant, action)
        row['original'].update(memo=thought, memo_action=action, category=['仕事'])
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    nodes = []
    for field in material['fields']:
        if variant == 'fragment':
            field['fragment_is_complete_field'] = False
        quote = field['text'][:3] if variant == 'partial' else field['text']
        nodes.append(dict(node_id=f"n{field['field']}", perspective='SELF',
            units=[dict(source_mode='RECORDED', unknowns=['未確定'] if variant == 'review' else [],
                        evidence=[dict(field=field['field'], quote=quote)])]))
    entries = ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('linked_reply'))
    assert not entries


@pytest.mark.parametrize('notes', [
    REPLY_REASONS,
    REPLY_REASONS[::-1],
    (('家族との約束があったから', '私は資料の確認を断りました。'), ('時間に余裕があったから', '資料の確認を引き受けました。')),
])
def test_reply_reasons_stay_with_the_correct_choice(notes):
    saved = _choices_for_view('reply_reasons', notes)
    plus, comparison = map_projection_for_plan(saved, 'plus')
    premium, reading = map_projection_for_plan(saved, 'premium')
    assert len(plus['edges']) == 1 and plus['edges'] == premium['edges']
    assert all(not n['context'] for n in plus['nodes'])
    assert {tuple(n['context']) for n in premium['nodes']} == {('選んだ理由', t) for t, _ in notes}
    for thought, action in notes:
        node, = [n for n in premium['nodes'] if n['context'][1] == thought]
        assert node['title'] == action.removeprefix('私は').rstrip('。')
        assert thought in node['explanation'] and thought in reading and node['title'] in reading
        assert thought.removesuffix('から') in comparison
    assert (plus, comparison) == map_projection_for_plan(saved, 'plus')
    assert all(not n['context'] for n in map_projection_for_plan(saved, 'free')[0]['nodes'])


@pytest.mark.parametrize('variant', ('unlinked', 'other_person', 'wish', 'later', 'observed', 'different',
                                     'other_object', 'unconfirmed', 'guess', 'partial', 'same_reply', 'same_reason'))
def test_reply_reasons_must_belong_to_two_confirmed_replies(variant):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates

    snapshot = source_snapshot(2, tier='plus')
    for i, (row, (thought, action)) in enumerate(zip(snapshot['members'], REPLY_REASONS, strict=True)):
        if not i:
            thought = {'unlinked': '友達と約束があった。', 'guess': 'たぶん' + thought,
                       'same_reason': REPLY_REASONS[1][0]}.get(variant, thought)
            action = {'other_person': '兄が' + action, 'wish': '休日出勤を断りたかった。',
                      'later': '休日出勤を断るつもりだ。', 'other_object': '幹事を断った。',
                      'same_reply': REPLY_REASONS[1][1]}.get(variant, action)
        row['original'].update(memo=thought, memo_action=action, category=['生活' if i and variant == 'different' else '仕事'])
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    nodes = []
    for field in material['fields']:
        quote = field['text'][:3] if variant == 'partial' else field['text']
        nodes.append(dict(node_id=f"n{field['field']}", perspective='OBSERVED_INTERACTION' if variant == 'observed' else 'SELF',
            units=[dict(source_mode='RECORDED', unknowns=['未確認'] if variant == 'unconfirmed' else [],
                        evidence=[dict(field=field['field'], quote=quote)])]))
    entries = ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('reply_reasons'))
    assert not any(e['visible']['scope'] == 'across_records' for e in entries)


@pytest.mark.parametrize('notes', [
    DAILY_REASONS,
    DAILY_REASONS[::-1],
    (('時間がないから', '練習に行かなかった。'), ('友達に会いたいから', '練習に行った。')),
    (('疲れていたから', '読書会への参加を見送った。'), ('本の感想を話したかったから', '読書会に参加した。')),
    (('疲れていたから', '休日出勤を断った。'), ('少しでも役に立ちたかったから', '休日出勤を引き受けた。')),
    (('仕事で疲れていたので', '練習に行きませんでした。'), ('友達に会いたかったので', '練習に行きました。')),
])
def test_daily_reasons_separate_what_was_wanted_from_what_was_done(notes):
    saved = _choices_for_view('daily_reasons', notes)
    plus, comparison = map_projection_for_plan(saved, 'plus')
    premium, reading = map_projection_for_plan(saved, 'premium')
    assert len(plus['edges']) == 1 and plus['edges'] == premium['edges']
    assert all(not n['context'] for n in plus['nodes'])
    assert all(not n['context'] for n in map_projection_for_plan(saved, 'free')[0]['nodes'])
    for thought, action in notes:
        node, = [n for n in premium['nodes'] if n['context'] == ['選んだ理由', thought]]
        assert node['title'] == action.rstrip('。')
        assert node['explanation'] == thought + '、' + action
        assert thought in comparison and thought[:-2] + 'からです。' in reading
    assert (plus, comparison) == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize('variant', ('location', 'unlinked', 'other', 'other_thought', 'future', 'other_target',
                                     'unknown', 'observed', 'different', 'partial', 'wish_action', 'same_action',
                                     'same_reason', 'hypothetical', 'fragment', 'guess'))
def test_daily_reasons_require_two_distinct_written_past_choices_about_the_same_thing(variant):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates

    snapshot = source_snapshot(2, tier='plus')
    for i, (row, (thought, action)) in enumerate(zip(snapshot['members'], DAILY_REASONS, strict=True)):
        if not i:
            thought = {'location': '駅から', 'unlinked': '仕事で疲れていた。',
                       'other_thought': '兄が疲れていたから', 'guess': 'たぶん' + thought,
                       'same_reason': '友達に会いたかったので', 'hypothetical': 'もし疲れていたから'}.get(variant, thought)
            action = {'other': '兄が' + action, 'future': '練習に行かないつもりだ。',
                      'other_target': '打ち合わせに行かなかった。', 'same_action': '練習に行きました。'}.get(variant, action)
        row['original'].update(memo=thought, memo_action=action, category=['生活' if i and variant == 'different' else '趣味'])
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    nodes = []
    for field in material['fields']:
        if variant == 'fragment':
            field['fragment_is_complete_field'] = False
        quote = field['text'][:3] if variant == 'partial' else field['text']
        mode = 'PERSON_WISH' if variant == 'wish_action' and field['field_path'] == 'memo_action' else 'RECORDED'
        nodes.append(dict(node_id=f"n{field['field']}", perspective='OBSERVED_INTERACTION' if variant == 'observed' else 'SELF',
            units=[dict(source_mode=mode, unknowns=['未確認'] if variant == 'unknown' else [],
                        evidence=[dict(field=field['field'], quote=quote)])]))
    entries = ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('daily_reasons'))
    assert not any(e['visible']['scope'] == 'across_records' for e in entries)


def test_one_stated_reason_reads_naturally_in_saved_plus_and_premium_views():
    saved = _choices_for_view('split_decision', (('友達の力になりたくて、', '受付を引き受けました。'), ('休みたい。', '')))
    for tier in ('plus', 'premium'):
        result, text = map_projection_for_plan(saved, tier)
        assert text == '受付を引き受けた理由\n友達の力になりたくて、受付を引き受けました。'
        assert not result['edges']
    assert saved['overview']['primary_structures'][0]['title'] == '受付を引き受けました場面'


def test_daily_reasons_can_share_one_field_with_the_action_but_never_cross_records():
    saved = _choices_for_view('daily_reasons', tuple(t + '、' + a for t, a in DAILY_REASONS))
    premium, text = map_projection_for_plan(saved, 'premium')
    assert len(premium['edges']) == 1
    for thought, action in DAILY_REASONS:
        assert action[:-1] + 'のは、' + thought + 'です。' in text
        node, = [n for n in premium['nodes'] if n['title'] == action[:-1]]
        assert node['context'] == ['選んだ理由', thought]


SAME_ACT = ('本を借りたかったから、図書館に行った。', '静かな場所で勉強したかったから、図書館に行った。')


@pytest.mark.parametrize('notes', [
    SAME_ACT, SAME_ACT[::-1], (('', SAME_ACT[0]), ('', SAME_ACT[1])),
    ('仕事で疲れたから、早く寝た。', '翌朝の予定があったから、早く寝た。'),
    (('本を借りたかったから', '図書館に行った。'), ('静かな場所で勉強したかったから', '図書館に行きました。')),
    ('疲れていたから、練習に行かなかった。', '仕事が残っていたから、練習に行かなかった。'),
    ('家族との時間を大切にしたくて、休日出勤を断った。', '自分の予定があったから、休日出勤を断った。'),
])
def test_shared_action_keeps_both_reasons_and_the_selected_branch(notes):
    from cocolon_meaning_experience_engine.cores.analysis.if_route_realizer import _choice_anchors

    saved = _choices_for_view('shared_action', notes)
    plus, comparison = map_projection_for_plan(saved, 'plus')
    premium, reading = map_projection_for_plan(saved, 'premium')
    assert len(plus['edges']) == 1 and plus['edges'] == premium['edges']
    assert len(set(n['title'] for n in plus['nodes'])) == 2
    assert comparison != reading
    for note in notes:
        if not isinstance(note, str) and not note[0]:
            note = note[1]
        reason, act = note.split('、') if isinstance(note, str) else note
        choice, = [n for n in premium['nodes'] if n['context'] == ['選んだ理由', reason]]
        assert choice['title'] == act.rstrip('。')
        original, = [n for n in plus['nodes'] if n['node_ref'] == choice['node_ref']]
        assert not original['context'] and original['title'] in comparison and original['title'] in reading
        anchor, = _choice_anchors(saved, [dict(node_ref=choice['node_ref'], visible_label=choice['title'])])
        assert anchor['visible_label'] == choice['explanation'] == reason + '、' + act
    assert (plus, comparison) == map_projection_for_plan(saved, 'plus')
    assert all(not n['context'] for n in map_projection_for_plan(saved, 'free')[0]['nodes'])
    saved['nodes'][0]['unknowns'] = ['未確認です。']
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize('variant', ('full', 'same_reason', 'same_wish', 'other', 'other_target', 'opposite', 'future',
                                     'partial', 'fragment', 'wish', 'unknown', 'observed', 'guess', 'different_setting'))
def test_shared_action_requires_whole_self_choices_with_distinct_reasons(variant):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates

    snapshot = source_snapshot(2, tier='plus')
    second = {'same_reason': '本を借りたいので、図書館に行った。', 'same_wish': '本を借りたくて、図書館に行った。',
              'other': '妹が勉強したかったから、図書館に行った。', 'other_target': '勉強したかったから、学校に行った。',
              'opposite': '勉強したかったから、図書館に行かなかった。', 'future': '勉強したいから、図書館に行くつもりだ。',
              'guess': 'たぶん勉強したかったから、図書館に行った。'}.get(variant, SAME_ACT[1])
    for i, (row, note) in enumerate(zip(snapshot['members'], (SAME_ACT[0], second), strict=True)):
        row['original'].update(memo=note, memo_action='', category=['仕事' if i and variant == 'different_setting' else '生活'])
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    nodes = []
    for field in material['fields']:
        if variant == 'fragment':
            field['fragment_is_complete_field'] = False
        quote = field['text'][:3] if variant == 'partial' else field['text']
        nodes.append(dict(node_id=f"n{field['field']}", perspective='OBSERVED_INTERACTION' if variant == 'observed' else 'SELF',
            units=[dict(source_mode='PERSON_WISH' if variant == 'wish' else 'RECORDED',
                        unknowns=['未確認'] if variant == 'unknown' else [], evidence=[dict(field=field['field'], quote=quote)])]))
    entries = ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('shared_action'))
    assert any(e.get('shared_action') for e in entries) == (variant == 'full')


def test_shared_action_keeps_each_feeling_with_its_own_reason():
    snapshot = source_snapshot(2, tier='plus')
    for row, memo, emotion in zip(snapshot['members'], SAME_ACT, ('喜び', '不安'), strict=True):
        row['original'].update(memo=memo, memo_action='', category=['生活'], emotions=[emotion],
                               emotion_details=[dict(type=emotion, strength='medium')])
    stage = _merge_snapshot(snapshot)
    data = _bind_ordinarily(stage, merge_artifact(stage, source_reading=True), ordinary_reading='shared_action')
    saved = core.build_semantic_stage(stage, response(stage, data)).artifact.safe_projection(authenticated_owner_scope=OWNER)
    for plan in ('plus', 'premium'):
        _, text = map_projection_for_plan(saved, plan)
        assert '「本を借りたかった」と書いた記録には喜びが' in text
        assert '「静かな場所で勉強したかった」と書いた記録には不安が' in text
        assert text.count('本を借りたかった') == text.count('勉強したかった') == 1


@pytest.mark.parametrize('notes', [
    RECORDED_CONTEXT, RECORDED_CONTEXT[::-1],
    (('予算が気になっていた。', '写真集を買わなかった。'), ('家でゆっくり眺めたかった。', '写真集を買った。')),
    (('目が疲れていた。', '小説を読まなかった。'), ('続きが気になった。', '小説を読んだ。')),
    (('雨が降っていた。', '散歩に行かなかった。'), ('外の空気を吸いたかった。', '散歩に行きました。')),
    (('時間がなかった。', '散歩しなかった。'), ('気分転換したかった。', '散歩した。')),
    (('先約があった。', '休日出勤を断った。'), ('同僚の力になりたかった。', '休日出勤を引き受けた。')),
    (RECORDED_CONTEXT[0], ('友達に会いたかったので', '練習に行った。')),
])
def test_recorded_context_in_separate_fields_does_not_turn_cooccurrence_into_a_reason(notes):
    saved = _choices_for_view('recorded_context', notes)
    plus, comparison = map_projection_for_plan(saved, 'plus')
    premium, reading = map_projection_for_plan(saved, 'premium')
    assert len(plus['edges']) == 1 and plus['edges'] == premium['edges']
    assert all(not n['context'] for n in plus['nodes'])
    assert all(not n['context'] for n in map_projection_for_plan(saved, 'free')[0]['nodes'])
    for thought, action in notes:
        context = thought.rstrip('。')
        node, = [n for n in premium['nodes'] if n['context'] == ['一緒に書いたこと', context]]
        assert node['title'] == action.rstrip('。')
        assert node['explanation'] == (thought if thought.endswith('。') else thought + '、') + action
        assert context in comparison and context in reading
    assert '理由' not in reading + comparison
    assert all(t.rstrip('。') in plus['edges'][0]['explanation'] for t, _ in notes)
    assert (plus, comparison) == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize('separate', [False, True])
@pytest.mark.parametrize('reverse', [False, True])
def test_recorded_context_shows_what_is_shared_and_which_reason_went_with_each_choice(reverse, separate):
    notes = COMPETING_REASONS[::-1] if reverse else COMPETING_REASONS
    saved = _choices_for_view('recorded_context', notes if separate else tuple(t + '、' + a for t, a in notes))
    plus, comparison = map_projection_for_plan(saved, 'plus')
    premium, reading = map_projection_for_plan(saved, 'premium')
    assert len(plus['edges']) == 1 and plus['edges'] == premium['edges']
    assert '二つの場面に共通しています' in reading
    for thought, action in notes:
        node, = [n for n in premium['nodes'] if n['context'] == ['選んだ理由', thought]]
        assert node['title'] == action[:-1] and node['explanation'] == thought + '、' + action
        assert thought in comparison
        assert f'{action[:-1]}理由は「{thought.split("、")[1][:-2]}」' in plus['edges'][0]['explanation']
        assert f'{action[:-1]}理由として挙げたのは「{thought.split("、")[1][:-2]}」' in reading
    saved['nodes'][0]['unknowns'] = ['未確認です。']
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize('variant', ('other', 'other_thought', 'hypothetical', 'future', 'wish_action', 'unknown',
                                      'observed', 'different', 'partial', 'fragment', 'same_context', 'same_choice',
                                      'other_target', 'hearsay', 'event', 'contradiction', 'incomplete', 'reworded', 'full',
                                      'reported', 'reported_wish', 'other_wish', 'imagined_wish', 'quoted_content',
                                      'uncertain_talk', 'another_person'))
def test_recorded_context_requires_complete_comparable_confirmed_self_choices(variant):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates

    snapshot = source_snapshot(2, tier='plus')
    for i, (row, (thought, action)) in enumerate(zip(snapshot['members'], RECORDED_CONTEXT, strict=True)):
        if not i:
            thought = {'other_thought': '太郎が疲れていた。', 'hypothetical': 'もし疲れていた。',
                       'same_context': RECORDED_CONTEXT[1][0], 'hearsay': '疲れていたと聞いた。',
                       'incomplete': '疲れていた、', 'reworded': '私は友達に会いたい。', 'contradiction': '練習に行った。',
                       'reported': '疲れていたと話していた。', 'reported_wish': '近所の人と話したかったと聞いた。',
                       'other_wish': '姉が近所の人と話したかった。', 'imagined_wish': 'もし近所の人と話したかった。',
                       'quoted_content': '私は元気だと話したかった。', 'uncertain_talk': '近所の人と話したかったらしい。',
                       'another_person': '美咲が疲れていた。'}.get(variant, thought)
            action = {'other': '兄が' + action, 'future': '練習に行かない予定だ。',
                      'same_choice': RECORDED_CONTEXT[1][1], 'other_target': '職場に行かなかった。'}.get(variant, action)
        if variant == 'event':
            action = '発熱した。' if i else '発熱しなかった。'
        row['original'].update(memo=thought, memo_action=action, category=['生活' if i and variant == 'different' else '趣味'])
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    nodes = []
    for field in material['fields']:
        if variant == 'fragment':
            field['fragment_is_complete_field'] = False
        quote = field['text'][:3] if variant == 'partial' else field['text']
        mode = 'PERSON_WISH' if variant == 'wish_action' and field['field_path'] == 'memo_action' else 'RECORDED'
        nodes.append(dict(node_id=f"n{field['field']}", perspective='OBSERVED_INTERACTION' if variant == 'observed' else 'SELF',
            units=[dict(source_mode=mode, unknowns=['未確認'] if variant == 'unknown' else [],
                        evidence=[dict(field=field['field'], quote=quote)])]))
    entries = ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('recorded_context'))
    assert any(e['connection'] and e['connection'][1] == '行動と一緒に書いたこと' for e in entries) == (variant == 'full')


def test_recorded_context_keeps_the_two_complete_sentences_in_each_memo_together():
    saved = _choices_for_view('recorded_context', tuple(t + a for t, a in RECORDED_CONTEXT))
    premium, text = map_projection_for_plan(saved, 'premium')
    assert len(premium['edges']) == 1 and '理由' not in text
    for thought, action in RECORDED_CONTEXT:
        node, = [n for n in premium['nodes'] if n['title'] == action[:-1]]
        assert node['context'] == ['一緒に書いたこと', thought[:-1]]
        assert node['explanation'] == thought + action


def test_recorded_context_previews_unresolved_conditions_only_for_qualification_review():
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates

    snapshot = source_snapshot(2, tier='plus')
    for row, (thought, action) in zip(snapshot['members'], COMPETING_REASONS, strict=True):
        row['original'].update(memo=thought, memo_action=action, category=['趣味'])
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    nodes, pending = [], set()
    for i, record in enumerate(material['records']):
        fields = [f for f in material['fields'] if f['record'] == record['record']]
        memo = next(f for f in fields if f['field_path'] == 'memo')
        pending.add((memo['field'], memo['text']))
        units = [dict(source_mode='RECORDED', unknowns=[dict(source_field=memo['field'], source_quote=memo['text'])],
                      evidence=[dict(field=f['field'], quote=f['text']) for f in fields]) for _ in range(2)]
        nodes.append(dict(node_id=f'n{i+1}', perspective='SELF', units=units))
    options = core._ordinary_reading_options('recorded_context')
    provisional, = ordinary_structure_candidates(prepared, material, nodes, pending_appraisals=pending, **options)
    assert not ordinary_structure_candidates(prepared, material, nodes, **options)
    for node in nodes:
        for unit in node['units']:
            unit['unknowns'] = []
    reviewed, = ordinary_structure_candidates(prepared, material, nodes, **options)
    assert provisional == reviewed


@pytest.mark.parametrize('partner', ('近所の人', '学校の友達', '同僚'))
def test_recorded_context_does_not_mistake_a_wish_to_talk_with_someone_for_reported_speech(partner):
    wish = f'{partner}と話したかった'
    notes = ((wish + 'けど、腰が痛かったから', '地域清掃に参加しなかった。'),
             ('腰が痛かったけど、' + wish + 'から', '地域清掃に参加した。'))
    saved = _choices_for_view('recorded_context', notes)
    plus, comparison = map_projection_for_plan(saved, 'plus')
    premium, reading = map_projection_for_plan(saved, 'premium')
    assert len(plus['edges']) == 1 and plus['edges'] == premium['edges']
    assert '参加しなかった理由として挙げたのは「腰が痛かった」' in reading
    assert f'参加した理由として挙げたのは「{wish}」' in reading
    for thought, action in notes:
        node, = [n for n in premium['nodes'] if n['title'] == action[:-1]]
        assert node['context'] == ['選んだ理由', thought]
        assert thought in comparison


@pytest.mark.parametrize('notes', [
    (('みんなと歌いたかった。', '合唱練習に参加した。'), ('喉が痛かった。', '合唱練習を休んだ。')),
    (('発表を聞きたかった。', '研究会に出席した。'), ('出張の予定があった。', '研究会を欠席した。')),
    (('別の予定があった。', '打ち合わせに出なかった。'), ('直接説明したかった。', '打ち合わせに出た。')),
    (('運動したかった。', '体育館に行った。'), ('疲れていた。', '体育館まで行かなかった。')),
    (('体を動かしたかった。', 'ヨガ教室へ行った。'), ('予定があった。', 'ヨガ教室に行かなかった。')),
    (('写真を見せたかった。', '写真部の集まりに参加した。'), ('外せない用事があった。', '写真部の集まりへの参加を見送った。')),
    (('前から気になっていた。', '研修に参加しました。'), ('仕事が忙しかった。', '研修は欠席しました。')),
    (('予定があった。', '読書会に参加しなかった。'), ('最初の作品が気になっていた。', '読書会に参加した。')),
    (('早く寝たかった。', 'テニスをしなかった。'), ('体を動かしたかった。', 'テニスをした。')),
    (('心配になった。', '母に連絡をした。'), ('時間がなかった。', '母に連絡しなかった。')),
])
def test_parallel_action_preserves_the_written_verb_and_its_own_thought(notes):
    saved = _choices_for_view('recorded_context', notes)
    plus, text = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert len(plus['edges']) == 1 and premium['edges'] == plus['edges']
    assert '理由' not in text + detail
    for thought, action in notes:
        node, = [n for n in premium['nodes'] if n['title'] == action[:-1]]
        assert node['context'] == ['一緒に書いたこと', thought[:-1]]
        assert node['explanation'] == thought + action
        assert f'「{action[:-1]}」と書いた記録には「{thought[:-1]}」' in text
        assert f'「{action[:-1]}」' in plus['edges'][0]['explanation']


@pytest.mark.parametrize('separate', [True, False])
@pytest.mark.parametrize('notes', [
    (('音楽を聴きたかったから', '演奏会へ行った。'), ('頭が痛かったので', '演奏会には行かなかった。')),
    (('仲間に会いたかったけど、足が痛かったから', '早朝練習を休んだ。'),
     ('足が痛かったけど、仲間に会いたかったから', '早朝練習に参加した。')),
    (('発表を聞きたかったけど、出張の予定があったので', '研究会を欠席した。'),
     ('発表を聞きたかったけど、予定が空いたので', '研究会に参加した。')),
])
def test_parallel_action_preserves_the_explicit_reason_and_any_competing_wish(notes, separate):
    saved = _choices_for_view('recorded_context', notes if separate else tuple(t + '、' + a for t, a in notes))
    plus, text = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert len(plus['edges']) == 1 and premium['edges'] == plus['edges']
    for thought, action in notes:
        node, = [n for n in premium['nodes'] if n['title'] == action[:-1]]
        assert node['context'] == ['選んだ理由', thought]
        assert node['explanation'] == thought + '、' + action
        assert thought in text
        assert thought.split('、')[-1][:-2] in detail and action[:-1] in detail


@pytest.mark.parametrize('notes', [
    (('疲れていた。', '散歩した。'), ('外の空気を吸いたかった。', '散歩した。')),
    (('みんなと歌いたかった。', '合唱練習に参加した。'), ('喉が痛かった。', '合唱練習に参加した。')),
    (('目が疲れていた。', '小説を読みました。'), ('続きが気になった。', '小説を読んだ。')),
    (('運動したかったけど、足が痛かった。', '体育館に行かなかった。'),
     ('運動したかったけど、別の予定があった。', '体育館に行かなかった。')),
    (('発表を聞きたかった。', '研究会を欠席した。'), ('出張の予定があった。', '研究会を欠席した。')),
    (('心配になった。', '母に連絡をした。'), ('声を聞きたかった。', '母に連絡をした。')),
])
def test_repeated_context_same_action_two_distinct_notes_no_inferred_motives(notes):
    saved = _choices_for_view('recorded_context', notes)
    plus, text = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert len(plus['edges']) == 1 and premium['edges'] == plus['edges']
    assert plus['edges'][0]['label'] == '同じ行動を取った二つの場面'
    assert {n['title'] for n in plus['nodes']} == {t[:-1] for t, _ in notes}
    assert all(not n['context'] for n in plus['nodes'])
    assert '理由' not in text + detail
    for thought, action in notes:
        node, = [n for n in premium['nodes'] if n['context'] == ['一緒に書いたこと', thought[:-1]]]
        assert node['title'] == action[:-1] and node['explanation'] == thought + action
        assert thought[:-1] in text and thought[:-1].split('、')[-1] in detail
    assert (plus, text) == map_projection_for_plan(saved, 'plus')


def _recorded_pairs(notes, reading='recorded_context'):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates

    snapshot = source_snapshot(len(notes), tier='plus')
    for row, (thought, action) in zip(snapshot['members'], notes, strict=True):
        row['original'].update(memo=thought, memo_action=action, category=['趣味'])
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    nodes = [dict(node_id=f"n{f['field']}", perspective='SELF',
                  units=[dict(source_mode='RECORDED', unknowns=[], evidence=[dict(field=f['field'], quote=f['text'])])])
             for f in material['fields']]
    entries = ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options(reading))
    return [e for e in entries if e['connection']]


@pytest.mark.parametrize('thought,action', [
    ('時間がなかった。', '別の研究会を欠席した。'),
    ('時間がなかった。', '研究会の会場まで行かなかった。'),
    ('時間がなかった。', '研究会に出席しなかったらしい。'),
    ('時間がなかった。', '研究会を欠席する予定だ。'),
    ('時間がなかった。', '研究会を欠席しなかった。'),
    ('時間がなかった。', '研究会に参加しなかったと聞いた。'),
    ('時間がなかった。', '兄が研究会を欠席した。'),
    ('太郎が疲れていた。', '研究会を欠席した。'),
    ('もし疲れていた。', '研究会を欠席した。'),
    ('私は発表を聞きたい。', '研究会に参加しました。'),
    ('発表を聞きたかった。', '研究会に参加した。'),
])
def test_parallel_action_only_compares_complete_self_reports_with_distinct_contexts(thought, action):
    assert not _recorded_pairs((('発表を聞きたかった。', '研究会に参加した。'), (thought, action)))


def test_repeated_context_does_not_displace_a_distinct_choice_in_a_later_record():
    pair, = _recorded_pairs((('発表を聞きたかった。', '研究会に参加した。'),
                             ('仲間に会いたかった。', '研究会に参加した。'),
                             ('時間がなかった。', '研究会を欠席した。')))
    assert pair['connection'][1] == '行動と一緒に書いたこと'
    assert {s[1] for s in pair['scenes']} == {'研究会に参加した', '研究会を欠席した'}


@pytest.mark.parametrize('plain,polite', [
    ('心配になった。', '心配になりました。'),
    ('時間があった。', '時間がありました。'),
    ('時間がなかった。', '時間がありませんでした。'),
    ('疲れていた。', '疲れていました。'),
])
def test_repeated_context_does_not_compare_a_change_of_register(plain, polite):
    assert not _recorded_pairs(((plain, '散歩した。'), (polite, '散歩しました。')))


@pytest.mark.parametrize('separate', [True, False])
@pytest.mark.parametrize('reverse', [True, False])
def test_linked_context_preserves_both_considerations_and_the_decisive_one(separate, reverse):
    notes = LINKED_CONTEXT[::-1] if reverse else LINKED_CONTEXT
    assert not _recorded_pairs(notes)
    saved = _choices_for_view('linked_context', notes if separate else tuple(t + '、' + a for t, a in notes))
    plus, text = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert len(plus['edges']) == 1 and plus['edges'] == premium['edges']
    assert '二つの場面に共通しています' in detail
    for thought, action in notes:
        earlier, reason = thought.split('。でも、')
        node, = [n for n in premium['nodes'] if n['title'] == action[:-1]]
        assert node['context'] == ['選んだ理由', thought]
        assert node['explanation'] == thought + '、' + action
        assert f'「{earlier}」と書いた場面では、{action[:-1]}理由に「{reason[:-2]}」' in text
        assert f'{action[:-1]}理由は「{reason[:-2]}」' in plus['edges'][0]['explanation']
        assert f'{action[:-1]}理由として挙げたのは「{reason[:-2]}」' in detail
    assert (plus, text) == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize('same', [True, False])
def test_two_considerations_can_lead_to_the_same_action(same):
    notes = (('喉が痛かったけど、仲間に会いたかったから', '合唱練習に参加した。'),
             ('仕事で疲れてた。でも、' + ('仲間に会いたかった' if same else '楽譜を渡したかった') + 'ので',
              '合唱練習に参加しました。'))
    saved = _choices_for_view('linked_context', notes)
    plus, text = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert len(plus['edges']) == 1 and plus['edges'] == premium['edges']
    assert {n['title'] for n in plus['nodes']} == (
        {'喉が痛かった', '仕事で疲れてた'} if same else {'仲間に会いたかった', '楽譜を渡したかった'})
    assert 'どちらの場面でも合唱練習に参加しました。' in text
    assert '喉が痛かった' in detail and '仕事で疲れてた' in detail
    for thought, action in notes:
        node, = [n for n in premium['nodes'] if n['title'] == action[:-1]]
        assert node['context'] == ['選んだ理由', thought]
        assert node['explanation'] == thought + '、' + action


@pytest.mark.parametrize('separate', [True, False])
@pytest.mark.parametrize('notes', [
    (('昨日は疲れてた。', '散歩しなかった。'), ('今日は元気だった。', '散歩した。')),
    (('腰の具合が悪かった。', '朝の集まりに行かなかった。'), ('天気が良かった。', '朝の集まりに行った。')),
    (('今週は雪が降ってた。', '勉強会に参加しなかった。'), ('先週は晴れてた。', '勉強会に参加した。')),
    (('交通費が気になってた。', '旅行しなかった。'), ('予算に余裕があった。', '旅行した。')),
    (('時間があった。', '書類を出した。'), ('時間がなかった。', '書類を出さなかった。')),
    (('仕事が忙しかった。', '仮眠しなかった。'), ('ゆっくりできた。', '仮眠した。')),
    (('調子が悪かった。', '勉強会に行かなかった。'), ('体調が良かった。', '勉強会に行った。')),
    (('早めに帰りたかった。', '残業を断った。'), ('家計が心配だった。', '残業を引き受けた。')),
])
def test_dated_diary_keeps_each_original_time_and_does_not_infer_a_reason(notes, separate):
    saved = _choices_for_view('linked_context', notes if separate else tuple(t + a for t, a in notes))
    for tier in ('plus', 'premium'):
        graph, text = map_projection_for_plan(saved, tier)
        assert len(graph['edges']) == 1 and '理由' not in text
        for thought, action in notes:
            node, = [n for n in graph['nodes'] if n['title'] == action[:-1]]
            assert node['explanation'] == thought + action
            assert thought[:-1] in text and action[:-1] in text
            if tier == 'premium':
                assert node['context'] == ['一緒に書いたこと', thought[:-1]]


@pytest.mark.parametrize('thought, action', [
    ('姉が疲れていた。でも、先約があったから', '当番を断った。'),
    ('美咲が迷ってた。でも、先約があったから', '当番を断った。'),
    ('美咲も迷ってた。でも、先約があったから', '当番を断った。'),
    ('本当は先約があったらしい。でも、先約があったから', '当番を断った。'),
    ('時間がなかった。でも、友達が困ってたから', '当番を断った。'),
    ('仲間の力になりたかった。でも、たぶん先約があったから', '当番を断った。'),
    ('仲間の力になりたかった。でも、先約があったから', '同僚が当番を断った。'),
    ('仲間の力になりたかった。でも、先約があったから', '当番を断る予定だ。'),
    ('仲間の力になりたかった。でも、先約があったから', '別の当番を断った。'),
    ('仲間の力になりたかった。でも、先約があったから', '当番を断ったと聞いた。'),
    ('昨日は先約があった。でも、仲間の力になりたかったので', '当番を引き受けました。'),
])
def test_linked_context_needs_distinct_confirmed_choices(thought, action):
    assert not _recorded_pairs((LINKED_CONTEXT[0], (thought, action)), reading='linked_context')


@pytest.mark.parametrize('variant', ('selected', 'fragment', 'partial', 'unknown', 'observed', 'plan', 'unbound'))
def test_linked_context_rechecks_the_full_source_when_only_the_final_reason_was_selected(variant):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates

    snapshot = source_snapshot(2, tier='plus')
    for row, (thought, action) in zip(snapshot['members'], LINKED_CONTEXT, strict=True):
        row['original'].update(memo=thought, memo_action=action, category=['趣味'])
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    nodes = []
    for f in material['fields']:
        memo = f['field_path'] == 'memo'
        quote = f['text'].split('。')[1] if memo else f['text']
        if memo and variant == 'fragment':
            f['fragment_is_complete_field'] = False
        if memo and variant == 'partial':
            quote = quote[:4]
        if not memo and variant == 'unbound':
            continue
        mode = 'DECIDED_PLAN' if not memo and variant == 'plan' else 'RECORDED'
        units = [dict(source_mode=mode, unknowns=[], evidence=[dict(field=f['field'], quote=quote)])]
        if memo and variant == 'unknown':
            units.append(dict(source_mode='RECORDED', unknowns=['未確認'],
                              evidence=[dict(field=f['field'], quote=f['text'].split('。')[0])]))
        nodes.append(dict(node_id=f"n{f['field']}", units=units,
                          perspective='OBSERVED_INTERACTION' if variant == 'observed' else 'SELF'))
    entries = ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('linked_context'))
    assert any(e['connection'] and e['connection'][1] == '二つの事情と選んだ理由' for e in entries) == (variant == 'selected')


def test_linked_context_does_not_apply_one_date_to_both_records():
    notes = (('喉が痛かった。でも、昨日は仲間に会いたかったから', '合唱練習に参加した。'),
             ('眠かった。でも、今日は仲間に会いたかったから', '合唱練習に参加しました。'))
    saved = _choices_for_view('linked_context', notes)
    for tier in ('plus', 'premium'):
        _, text = map_projection_for_plan(saved, tier)
        assert '昨日は仲間に会いたかった' in text and '今日は仲間に会いたかった' in text


@pytest.mark.parametrize('variant', ('same_action', 'other_record', 'partial', 'unknown', 'plan', 'no_record', 'disputed'))
def test_linked_context_wish_and_fact_can_quote_the_same_completed_action_but_a_wish_cannot_supply_it(variant):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates

    snapshot = source_snapshot(2, tier='plus')
    for row, (thought, action) in zip(snapshot['members'], LINKED_CONTEXT, strict=True):
        row['original'].update(memo=thought, memo_action=action, category=['趣味'])
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    m1, a1, m2, a2 = material['fields']

    def root(field, quote=None):
        return dict(field=field['field'], quote=quote or field['text'])

    first = dict(source_mode='DECIDED_PLAN' if variant == 'plan' else 'RECORDED',
                 unknowns=['未確認'] if variant == 'unknown' else [],
                 evidence=[root(m1, m1['text'].split('。')[0] + '。'),
                           root(a2 if variant == 'other_record' else a1, '当番' if variant == 'partial' else None)])
    wish = dict(source_mode='PERSON_WISH', unknowns=[],
                evidence=[root(m1, m1['text'].split('。')[1]), root(a1)])
    units = [wish] if variant == 'no_record' else [first, wish]
    if variant == 'disputed':
        units.append(dict(source_mode='RECORDED', unknowns=['未確認'], evidence=[root(a1)]))
    nodes = [dict(node_id='n1', perspective='SELF', units=units),
             dict(node_id='n2', perspective='SELF', units=[dict(source_mode='RECORDED', unknowns=[],
                  evidence=[root(m2, m2['text'].split('。')[1]), root(a2)])])]
    entries = ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('linked_context'))
    assert any(e['connection'] and e['connection'][1] == '二つの事情と選んだ理由' for e in entries) == (variant == 'same_action')


@pytest.mark.parametrize('notes', [
    RELATED_CONTEXT,
    (('忘れ物が心配だった。', '集まりに行かなかった。'), ('顔を見たかった。', '集まりに行った。')),
    (('帰りが遅かった。', '買い物しなかった。'), ('時間が残ってた。', '買い物した。')),
    (('明日のことが気になっていた。', '早く寝なかった。'), ('朝が早かった。', '早く寝た。')),
    (('資料の準備ができた。', '会議に出席した。'), ('予定が重なってた。', '会議を欠席した。')),
    (('余裕があった。', '清掃当番を引受けた。'), ('用事があった。', '清掃当番をお断りしました。')),
    (('時間があった。', '仕事の依頼をお引き受けしました。'), ('先約があった。', '仕事の依頼を断った。')),
])
@pytest.mark.parametrize('separate', (True, False))
def test_related_contexts_bind_the_actual_state_and_action_without_a_causal_claim(notes, separate):
    assert not _recorded_pairs(notes, 'linked_context')
    saved = _choices_for_view('related_context', notes if separate else tuple(t + a for t, a in notes))
    for tier in ('plus', 'premium'):
        graph, text = map_projection_for_plan(saved, tier)
        assert len(graph['edges']) == 1 and '理由' not in text
        for thought, action in notes:
            node, = [n for n in graph['nodes'] if n['title'] == action[:-1]]
            assert node['explanation'] == thought + action and thought[:-1] in text
            assert node['context'] == ([] if tier == 'plus' else ['一緒に書いたこと', thought[:-1]])


@pytest.mark.parametrize('notes', [
    (('予定が空いていたので', '料理教室に行きました。'), ('外せない約束があったから', '料理教室を休んだ。')),
    (('疲れていたけど、友達に会いたかったので', '練習に行った。'), ('友達に会いたかったけど、疲れていたから', '練習を休んだ。')),
    (('時間があったけど、体を休めたかったから', '散歩した。'), ('膝が痛かったけど、体を休めたかったので', '散歩しなかった。')),
    (('一人で休みたくて', '図書館に行かなかった。'), ('静かに過ごしたくて', '図書館に行った。')),
])
@pytest.mark.parametrize('reverse', (True, False))
def test_related_choices_keep_verbs_and_distinguish_shared_and_swapped_reasons(notes, reverse):
    notes = notes[::-1] if reverse else notes
    saved = _choices_for_view('related_context', notes)
    plus, text = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert '参加し' not in text + detail and len(plus['edges']) == 1 and premium['edges'] == plus['edges']
    for thought, action in notes:
        node, = [n for n in premium['nodes'] if n['title'] == action[:-1]]
        assert node['context'] == ['選んだ理由', thought]
        assert node['explanation'] == thought + '、' + action
    if '散歩' in text:
        assert '体を休めたかった' in text and '体を休めたかった' in detail
        assert '時間があった' in detail and '膝が痛かった' in detail
    elif '練習' in text:
        assert '選んだ理由が入れ替わっています' in detail
    assert (plus, text) == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize(('thought', 'action'), (
    ('先約があった。', '別の練習を休んだ。'),
    ('時間が残ってた。', '練習を休むことにした。'),
    ('姉が迷ってた。', '練習を休んだ。'),
    ('先約があった。', '兄が練習を休んだ。'),
    ('明日は時間が空いてた。', '練習を休んだ。'),
    ('上司の準備ができた。', '練習を休んだ。'),
    ('先約があった。', '練習を休まなかった。'),
))
def test_related_context_rejects_unconfirmed_actions_and_different_targets(thought, action):
    assert not _recorded_pairs((('時間があった。', '練習に行った。'), (thought, action)), 'related_context')


@pytest.mark.parametrize('reverse', (True, False))
@pytest.mark.parametrize('separate', (True, False))
def test_situated_context_traces_both_considerations_and_the_reason_named_for_each_outcome(reverse, separate):
    notes = SITUATED_CONTEXT[::-1] if reverse else SITUATED_CONTEXT
    assert not _recorded_pairs(notes, 'related_context')
    saved = _choices_for_view('situated_context', notes if separate else tuple(t + '、' + a for t, a in notes))
    plus, text = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert len(plus['edges']) == 1 and premium['edges'] == plus['edges']
    assert 'どちらの記録にも' in detail and '入れ替わっています' in detail
    for thought, action in notes:
        reason = thought.split('、')[-1][:-2]
        assert action[:-1] + '理由' in text and '「' + reason + '」' in text
        assert action[:-1] + '理由は「' + reason + '」' in detail
        node, = [n for n in premium['nodes'] if n['title'] == action[:-1]]
        assert node['context'] == ['選んだ理由', thought] and node['explanation'] == thought + '、' + action
    assert map_projection_for_plan(saved, 'plus') == (plus, text)


@pytest.mark.parametrize('notes', (
    (('薬が足りてた。', '通院しなかった。'), ('薬がなかった。', '通院した。')),
    (('打ち合わせの準備が整ってた。', '打ち合わせに出た。'), ('体調が良くなかった。', '打ち合わせを欠席した。')),
    (('用事があった。', '帰省しなかった。'), ('時間が残ってた。', '帰省した。')),
    (('集まりに出たかったけど、時間がなくて', '読書会を休んだ。'), ('久しぶりに友達と会いたくて', '読書会に行った。')),
))
@pytest.mark.parametrize('separate', (True, False))
def test_situated_context_holds_the_limits_of_each_source_when_a_reason_is_missing(notes, separate):
    def sentence(thought, action):
        return thought + ('' if thought.endswith('。') else '、') + action

    assert not _recorded_pairs(notes, 'related_context')
    saved = _choices_for_view('situated_context', notes if separate else tuple(sentence(*n) for n in notes))
    for tier in ('plus', 'premium'):
        graph, text = map_projection_for_plan(saved, tier)
        assert len(graph['edges']) == 1 and '理由' not in text and '入れ替わって' not in text
        for thought, action in notes:
            node, = [n for n in graph['nodes'] if n['title'] == action[:-1]]
            assert node['explanation'] == sentence(thought, action)
            assert node['context'] == ([] if tier == 'plus' else ['一緒に書いたこと', thought.rstrip('。')])


@pytest.mark.parametrize(('thought','action'), (
    ('姉が心配だった。', '通院しなかった。'),
    ('薬が足りてた。', '母が通院しなかった。'),
    ('薬が足りてた。', '通院しなかったと聞いた。'),
    ('通院が心配だったらしい。', '通院しなかった。'),
    ('明日は時間がなくて', '通院しなかった。'),
    ('通勤時間が足りなくて', '通院しない予定だ。'),
    ('時間がなくて', '通勤しなかった。'),
    ('昨日は薬がなかった。', '通院しなかった。'),
))
def test_situated_context_requires_owner_event_distinct_circumstances_and_the_same_activity(thought, action):
    assert not _recorded_pairs((('薬がなかった。', '通院した。'), (thought, action)), 'situated_context')


@pytest.mark.parametrize('exact', [True, False])
def test_situated_context_may_preview_a_complete_reason_but_still_requires_resolution(exact):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates

    snapshot = source_snapshot(2, tier='plus')
    for row, (thought, action) in zip(snapshot['members'], SITUATED_CONTEXT, strict=True):
        row['original'].update(memo=thought, memo_action=action, category=['仕事'])
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    plan, bodies = dict(nodes=[]), dict(nodes={})
    for i, record in enumerate(material['records'], 1):
        memo, action = [f for f in material['fields'] if f['record'] == record['record']]
        reason = memo['text'].split('、')[1]
        key = f'n{i}'
        plan['nodes'].append(dict(node_id=key, units=[
            dict(evidence=[dict(field=f['field'], quote=f['text']) for f in (action, memo)]),
            dict(evidence=[dict(field=memo['field'], quote=memo['text'])])]))
        bodies['nodes'][key] = dict(node_kind='CHOICE_OUTPUT', perspective='SELF', title=action['text'], meaning='',
            units=dict(u1=dict(source_mode='RECORDED', fact=action['text'] + memo['text'],
                               unknowns=[dict(source_field=memo['field'], source_quote=reason if exact else reason[:4])]),
                       u2=dict(source_mode='PERSON_WISH', fact=memo['text'], unknowns=[])))
    variants = dict(core.semantic_node_local_v4_ordinary_structure_variants(prepared, plan, bodies,
                    [dict(role='system', content=''), dict(role='user', content='{}')]))
    assert ('situated_context' in variants) == exact
    options = core._ordinary_reading_options('situated_context')
    nodes = core._semantic_v4_join(plan, bodies)
    assert not ordinary_structure_candidates(prepared, material, nodes, **options)
    for node in nodes:
        node['units'][0]['unknowns'] = []
    entry, = ordinary_structure_candidates(prepared, material, nodes, **options)
    assert entry['connection'][1] == '同じ二つの事情と選んだ理由の違い'


@pytest.mark.parametrize('separate', [True, False])
@pytest.mark.parametrize('notes', [
    SCENE_REASON, SCENE_REASON[::-1],
    (('後輩といるときは、自分から動くのが自分の役目だと思ったので', '当番を引き受けた。'),
     ('先輩といるときは、仕事を優先するべきだと考えたので', '当番を断った。')),
    (('午前中は、仕事を終えたかったので', '食事に行かなかった。'),
     ('夕方は、同僚と話したかったので', '食事に行った。')),
    (('後輩がいたときは、無理をしない方がいいと思ったから', '残業を断った。'),
     ('一人のときは、今日のうちに終えるべきだと思ったから', '残業を引き受けた。')),
    (('一人のときは、整理したかったから', 'メモを取った。'),
     ('上司といるときは、あとで確認したかったので', 'メモを取った。')),
    (('平日は、家族と過ごしたかったので', '外食しなかった。'),
     ('休日は、家族と過ごしたかったから', '外食した。')),
])
def test_scene_reason_keeps_settings_reasons_and_executed_choices_together(notes, separate):
    assert not _recorded_pairs(notes, 'situated_context')
    saved = _choices_for_view('scene_reason', notes if separate else tuple(t + '、' + a for t, a in notes))
    plus, text = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert len(plus['edges']) == 1 and plus['edges'] == premium['edges']
    assert all(not node['context'] for node in plus['nodes'])
    for thought, action in notes:
        scene, reason = thought.split('、')
        assert thought in text and scene in detail and reason[:-2] in detail
        branch, = [n for n in premium['nodes'] if n['context'] == ['選んだ理由', thought]]
        assert branch['title'] == action[:-1] and branch['explanation'] == thought + '、' + action
    if notes[0][1] == notes[1][1]:
        assert 'その理由は場面によって違います' in detail
        assert len({n['title'] for n in plus['nodes']}) == 2
    if '外食' in text:
        assert '理由はどちらも' in detail
    assert map_projection_for_plan(saved, 'plus') == (plus, text)
    saved['nodes'][0]['unknowns'] = ['未確認です。']
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize('notes', [
    (('検査の時間が取れなかった。', '受診しなかった。'), ('休みが取れた。', '受診した。')),
    (('電池が残ってた。', 'カメラを持って行った。'), ('電池がなかった。', 'カメラを持って行かなかった。')),
    (('稽古の時間が気になってた。', '手伝いを断った。'), ('余力があった。', '手伝いを引き受けた。')),
    (('起きるのが遅くなった。', '片付けをしなかった。'), ('時間が余ってた。', '片付けをした。')),
    (('家を出るのが遅くなった。', 'バスに乗らなかった。'), ('今日は余裕があった。', 'バスに乗った。')),
])
def test_scene_reason_does_not_turn_a_state_into_a_reason(notes):
    assert not _recorded_pairs(notes, 'situated_context')
    saved = _choices_for_view('scene_reason', notes)
    for tier in ('plus', 'premium'):
        graph, text = map_projection_for_plan(saved, tier)
        assert len(graph['edges']) == 1 and '理由' not in text
        for thought, action in notes:
            node, = [n for n in graph['nodes'] if n['title'] == action[:-1]]
            assert node['explanation'] == thought + action
            assert node['context'] == ([] if tier == 'plus' else ['一緒に書いたこと', thought[:-1]])


@pytest.mark.parametrize('notes', [
    (SCENE_REASON[0], ('新人と一緒のときは、新人がやりたかったから', '準備の手伝いを引き受けた。')),
    (SCENE_REASON[0], ('新人と一緒のときは、新人が休むべきだと思ったから', '準備の手伝いを引き受けた。')),
    (SCENE_REASON[0], ('新人といるときは、先輩が動くのが自分の役目だと思ったから', '準備の手伝いを引き受けた。')),
    (SCENE_REASON[0], ('新人といるときは、自分から動くのが新人の役目だと思ったから', '準備の手伝いを引き受けた。')),
    (SCENE_REASON[0], (SCENE_REASON[1][0], '母が準備の手伝いを引き受けた。')),
    (SCENE_REASON[0], (SCENE_REASON[1][0], '準備の手伝いを引き受ける予定だ。')),
    (SCENE_REASON[0], (SCENE_REASON[1][0], '片付けの手伝いを引き受けた。')),
    (('電池が残ってた。', 'カメラを持って帰った。'), ('電池がなかった。', 'カメラを持って行かなかった。')),
    (('余裕があった。', '犬を連れて行った。'), ('時間がなかった。', '猫を連れて行かなかった。')),
    (('起きるのが遅くなった。', 'バスに乗らなかった。'), ('今日は余裕があった。', '電車に乗った。')),
])
def test_scene_reason_never_substitutes_another_person_object_plan_or_direction(notes):
    assert not _recorded_pairs(notes, 'scene_reason')


@pytest.mark.parametrize('combined', [False, True])
@pytest.mark.parametrize('notes', [
    NAMED_REPLIES, NAMED_REPLIES[::-1],
    (('上司から頼まれたときは、役に立ちたかったから', '当番を引き受けた。'),
     ('同僚に頼まれたときは、予定を確認したかったので', '当番の返事をいったん保留しました。')),
    (('店長に頼まれたときは、先約があったから', '片付けを断った。'),
     ('新人に頼まれたときは、予定を確認したかったから', '片付けについて回答を保留した。')),
    (('一人でいるときは、お金を貯めたかったから', '外食しなかった。'),
     ('友達と出かけたときは、ゆっくり話したかったから', '外食した。')),
    (('一人のときは、体力がなかったから', '練習を休んだ。'),
     ('友達がいたときは、一緒に練習したかったから', '練習に行った。')),
    (('上司に頼まれたときは、自分から動くのが自分の役目だと思ったから', '資料の確認を引き受けた。'),
     ('新人に頼まれたときは、作業を一緒に進めたかったので', '資料の確認を引き受けた。')),
    (('仕事が残っていた日は、早く帰りたかったから', '買い物をしなかった。'),
     ('時間に余裕があった日は、食材を揃えたかったから', '買い物をした。')),
    (('後輩と一緒のときは、後輩が休みやすくなると思ったから', '休日出勤を引き受けた。'),
     ('一人のときは、家族と過ごしたかったから', '休日出勤を断った。')),
])
def test_decision_conditions_keep_anticipated_effects_and_each_named_response(notes, combined):
    assert not _recorded_pairs(notes, 'scene_reason')
    saved = _choices_for_view('deliberation', tuple(t + '、' + a for t, a in notes) if combined else notes)
    plus, summary = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert len(plus['nodes']) == 2 and len(plus['edges']) == 1 and plus['edges'] == premium['edges']
    assert all(not n['context'] for n in plus['nodes'])
    for thought, action in notes:
        assert thought in summary
        branch, = [n for n in premium['nodes'] if n['context'] == ['選んだ理由', thought]]
        assert branch['title'] == action[:-1]
        assert branch['explanation'] == thought + '、' + action
    if '断りづらく' in summary:
        assert 'すぐに力になりたいという思い' in detail
        assert '「自分が先に引き受けると後輩が断りづらくなる」と考え' in detail
        assert '後輩が断りづらくなった' not in detail + summary
        assert '展示会の受付については返事を保留しました' in detail + summary
        assert '断りました' not in detail + summary
    if '練習を休' in summary:
        assert '練習に行きました' in summary and '参加' not in detail + summary
    assert map_projection_for_plan(saved, 'plus') == (plus, summary)
    saved['nodes'][0]['unknowns'] = ['未確認です。']
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize('second', [
    ('後輩と一緒に頼まれたときは、後輩が休みたかったので', '展示会の受付を断った。'),
    ('後輩と一緒に頼まれたときは、後輩が断りづらくなったから', '展示会の受付を断った。'),
    ('後輩が余裕を持てた日は、予定があったので', '展示会の受付を断った。'),
    ('一人で頼まれた時は、休みたかったので', '展示会の受付について返事を保留した。'),
    ('上司に頼まれたときは、予定を確認したかった。', '展示会の受付について返事を保留した。'),
    (NAMED_REPLIES[1][0], '返事を保留した。'),
    (NAMED_REPLIES[1][0], '展示会の案内については返事を保留した。'),
    (NAMED_REPLIES[1][0], '展示会の受付については後輩が返事を保留した。'),
    (NAMED_REPLIES[1][0], '担当者が展示会の受付については返事を保留した。'),
    (NAMED_REPLIES[1][0], '展示会の受付については返事を保留する予定です。'),
    (NAMED_REPLIES[1][0], '展示会の受付については返事を保留したかった。'),
    (NAMED_REPLIES[1][0], '展示会の受付については返事を保留しなかった。'),
    (NAMED_REPLIES[1][0], '展示会の受付を断らなかった。'),
])
def test_named_reply_requires_same_target_distinct_setting_and_a_completed_personal_decision(second):
    assert not _recorded_pairs((NAMED_REPLIES[0], second), 'deliberation')


@pytest.mark.parametrize('combined', [False, True])
@pytest.mark.parametrize('notes', [
    (('上司に頼まれたときは、予定を確認しようかと考えた。', '休日出勤を引き受けた。'),
     ('同僚に頼まれたときは、予定を確認しようかと考えた。', '休日出勤の返事を保留した。')),
    (('先輩から頼まれたときは、断ろうかと思った。', '担当を引き受けた。'),
     ('後輩に頼まれたときは、断ろうかと考えた。', '担当を断った。')),
    (('先生に頼まれたときは、引き受けようかと考えた。', '演奏会の司会を引き受けた。'),
     ('友達に頼まれたときは、断ろうかと思った。', '演奏会の司会を引き受けた。')),
    (('一人のときは、予定を確認したかった。', '当番を引き受けた。'),
     ('後輩と一緒のときは、予定を確認したかった。', '当番の返事を保留した。')),
    (('一人のときは、余裕がなかった。', '残業を断った。'),
     ('後輩がいたときは、後輩が断りづらくなるかもしれないと思った。', '残業を引き受けた。')),
])
def test_considering_a_reply_is_a_thought_and_not_a_report_of_performance_or_motive(notes, combined):
    assert not _recorded_pairs(notes, 'scene_reason')
    saved = _choices_for_view('deliberation', tuple(t + a for t, a in notes) if combined else notes)
    plus, summary = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert len(plus['edges']) == len(premium['edges']) == 1
    assert all(not n['context'] for n in plus['nodes'])
    assert '理由' not in detail + summary
    assert '予定を確認しました' not in detail + summary
    for thought, action in notes:
        node, = [n for n in premium['nodes'] if n['context'] == ['一緒に書いたこと', thought[:-1]]]
        assert node['title'] == action[:-1] and node['explanation'] == thought + action
    if '予定を確認しようか' in summary:
        assert 'どちらの場面でも「予定を確認しようか」と考えました。' in detail
        assert '休日出勤を引き受けました' in detail and '休日出勤の返事を保留しました' in detail
    if '演奏会' in summary:
        assert 'どちらも演奏会の司会を引き受けました。' in detail
        assert '司会を断りました' not in detail + summary
    assert map_projection_for_plan(saved, 'plus') == (plus, summary)
    saved['edges'][0]['label'] = '場面ごとに選んだ理由'
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize('combined', [False, True])
@pytest.mark.parametrize('notes', [
    REQUEST_CONTEXT, REQUEST_CONTEXT[::-1],
    (('同僚から当番の交代を頼まれたときは、予定が空いていたので', '引き受けた。'),
     ('同僚から当番の交代を頼まれたときは、家族との約束があったので', '断った。')),
    (('上司に休日出勤を頼まれた。後輩が断りづらくなると思ったから', '返事を保留した。'),
     ('同僚に休日出勤を頼まれた。時間があったので', '引き受けた。')),
    (('家族に買い出しを頼まれた。時間に余裕があったので', 'その場で引き受けた。'),
     ('家族に買い出しを頼まれた。約束があったから', '今回は断った。')),
    (('姉に子どもの送迎を頼まれた。姉の力になりたかったので', '私は引き受けた。'),
     ('弟に子どもの送迎を頼まれた。帰りの時間が気になっていたので', '予定を確認したいと伝えた。')),
])
def test_request_context_resolves_only_the_task_in_the_same_record(notes, combined):
    assert not _recorded_pairs(notes, 'deliberation')
    saved = _choices_for_view('request_context', tuple(t + '、' + a for t, a in notes) if combined else notes)
    plus, summary = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert len(plus['nodes']) == 2 and len(plus['edges']) == 1
    assert plus['edges'] == premium['edges']
    assert all(not n['context'] for n in plus['nodes'])
    for thought, action in notes:
        request, reason = thought.replace('ときは、', '。').split('。')
        node, = [n for n in premium['nodes'] if n['title'] == action.removeprefix('私は')[:-1]]
        # SemanticWatashiMap.choicePair needs a shared label and a
        # literal span from each individual explanation.
        assert node['perspective'] == 'SELF' and node['node_kind'] == 'CHOICE_OUTPUT'
        assert node['context'][0] == '選んだ理由' and len(node['context']) == 2
        assert reason[:-2] in node['context'][1] and node['context'][1] in node['explanation']
        assert node['context'][1] in thought and thought in node['explanation']
        if 'シフトの交代' in request:
            assert node['context'][1] == reason[:-2]
        assert node['title'] == action.removeprefix('私は')[:-1]
        assert reason in summary and request in summary and request[:-1] in detail
        assert reason in node['explanation'] and request in node['explanation']
        assert node['explanation'].endswith(action.removeprefix('私は'))
    if 'シフトの交代' in summary:
        assert '予定の違いで返事が分かれました' in detail
        assert '引き受けたのは、予定が空いていたからです' in detail
        assert '断ったのは、家族との先約を守りたかったからです' in detail
        assert '同じ同僚' not in detail + summary
    if '後輩' in summary:
        assert '「後輩が断りづらくなる」と考え、返事を保留しました。' in detail
        assert '断りました' not in summary + detail
    if '送迎' in summary:
        assert '予定を確認したいと伝えました' in summary
        assert '予定を確認しました' not in summary + detail
    assert map_projection_for_plan(saved, 'plus') == (plus, summary)
    saved['nodes'][0]['explanation'] = saved['nodes'][1]['explanation']
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize('second', [
    ('職場の同僚からシフトの交代を頼まれた。先約があったから', '別の仕事を断った。'),
    ('職場の同僚からシフトの交代を頼まれた。先約があったから', '当番について返事を保留した。'),
    ('職場の同僚からシフトの交代を頼まれた。先約があったから', '同僚が断った。'),
    ('職場の同僚からシフトの交代を頼まれた。先約があったから', '断ったつもりだった。'),
    ('職場の同僚からシフトの交代を頼まれた。先約があったから', '断る予定だ。'),
    ('職場の同僚からシフトの交代を頼まれた。先約があったから', '断りたかった。'),
    ('職場の同僚からシフトの交代を頼まれた。先約があったから', '断らなかった。'),
    ('職場の同僚からシフトの交代を頼まれた。先約があったから', '断ったかもしれない。'),
    ('職場の同僚からシフトの交代を頼まれた。先約があったから', '断ったと聞いた。'),
    ('職場の同僚からシフトの交代を頼まれた。後輩が休みたかったから', '断った。'),
    ('もし職場の同僚からシフトの交代を頼まれたら、先約があるので', '断った。'),
    ('家族が職場の同僚からシフトの交代を頼まれた。先約があったから', '断った。'),
    ('同僚から残業を頼まれた。先約があったから', '断った。'),
    ('同僚からシフトの交代と残業を頼まれた。先約があったから', '断った。'),
    ('同僚からシフトの交代を頼まれた。別の仕事を頼まれた。先約があったから', '断った。'),
    ('先約があったので', '断った。'),
])
def test_request_context_excludes_unbound_ambiguous_and_hypothetical_replies(second):
    assert not _recorded_pairs((REQUEST_CONTEXT[0], second), 'request_context')


@pytest.mark.parametrize('notes', [
    REQUEST_THOUGHT,
    (('仕事では、課長から会議の進行を頼まれた。少し余裕があったので', '引き受けた。'),
     ('私生活では、友人から会議の進行を頼まれた。予定を確認しようかと考えた。', '返事を保留した。')),
    (('店長に休日出勤を頼まれた。', '引き受けた。'), ('同僚から休日出勤を頼まれた。', '返事を保留した。')),
])
def test_request_context_keeps_unexplained_replies_separate_from_considered_options(notes):
    saved = _choices_for_view('request_context', notes)
    plus, text = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert '理由' not in text + detail and '予定の違いで' not in detail
    assert all(n['context'] for n in premium['nodes'])
    assert all(not n['context'] for n in plus['nodes'])
    if '進行' in detail:
        assert '「予定を確認しようか」と考えました。実際には返事を保留しました。' in detail
        assert '予定を確認しました' not in text + detail
        assert premium['nodes'][0]['context'][0] == '選んだ理由'
        assert premium['nodes'][1]['context'][0] == '一緒に書いたこと'
    assert not all(n['context'][0] == '選んだ理由' for n in premium['nodes'])
    for node in premium['nodes']:
        assert node['context'][1] in node['explanation']


@pytest.mark.parametrize('combined', [False, True])
def test_request_context_only_connects_different_tasks_with_the_same_explicit_aim(combined):
    notes = (('仕事では、上司から資料の確認を頼まれた。先にした約束を守りたかったので', '断った。'),
             ('私生活では、友達に引っ越しの手伝いを頼まれた。先にした約束を守りたかったから', '返事を保留した。'))
    snapshot = source_snapshot(2, tier='plus')
    for row, (t, a), category in zip(snapshot['members'], notes, ['仕事', '生活'], strict=True):
        row['original'].update(memo=t + '、' + a if combined else t, memo_action='' if combined else a, category=[category])
    stage = _merge_snapshot(snapshot)
    data = _bind_ordinarily(stage, merge_artifact(stage, source_reading=True), ordinary_reading='request_context')
    result = core.build_semantic_stage(stage, response(stage, data))
    saved = result.artifact.safe_projection(authenticated_owner_scope=OWNER)
    plus, text = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert 'どちらの返事にも「先にした約束を守りたかった」という理由がありました。' in detail
    assert all(word in text and word in detail for word in ('資料の確認', '引っ越しの手伝い', '断りました', '返事を保留しました'))
    assert all('必ず' not in t and 'いつも' not in t for t in (text, detail))
    assert len(plus['nodes']) == len(premium['nodes']) == 2
    for (thought, _), node in zip(notes, premium['nodes'], strict=True):
        assert node['context'] == ['選んだ理由', thought[:-2]]
        assert thought in node['explanation']
    for replacement in ('予定があったので', '先にした約束を守りたかった。'):
        changed = (notes[1][0].replace('先にした約束を守りたかったから', replacement), notes[1][1])
        assert not _recorded_pairs((notes[0], changed), 'request_context')


@pytest.mark.parametrize('notes', [
    (('学校で先生から図書係を頼まれた。本が好きだったので', '引き受けた。'),
     ('学校で先生から図書係を頼まれた。部活に集中したかったので', '断った。')),
    (('友人から結婚式の司会を頼まれた。人前で話すのが不安だった。', '返事を保留した。'),
     ('姉から結婚式の司会を頼まれた。姉の役に立ちたかったので', '引き受けた。')),
    (('店長から棚卸しを頼まれた。収入を増やしたかったから', '引き受けた。'),
     ('店長から棚卸しを頼まれた。先約があったから', '断った。')),
    (('母に犬の散歩を頼まれた。時間があった。', '引き受けた。'),
     ('父から犬の散歩を頼まれた。暗い道が怖かった。', '断った。')),
    (('友達にイベントの撮影を頼まれた。撮影に挑戦したかったから', 'その場で引き受けた。'),
     ('兄にイベントの撮影を頼まれた。機材がなかったので', '断った。')),
    (('弟から祖母の送迎を頼まれた。運転が心配だった。', '断った。'),
     ('姉に祖母の送迎を頼まれた。予定がなかった。', '引き受けた。')),
])
def test_request_context_preserves_the_task_and_the_writers_feeling_or_availability(notes):
    assert not _recorded_pairs(notes, 'deliberation')
    saved = _choices_for_view('request_context', notes)
    plus, text = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert len(plus['edges']) == len(premium['edges']) == 1
    for (t, a), node in zip(notes, premium['nodes'], strict=True):
        feeling = t.split('。')[1].removesuffix('ので').removesuffix('から').rstrip('。')
        assert feeling in text and feeling in detail
        assert node['title'] == a[:-1] and t in node['explanation'] and a in node['explanation']
        assert node['context'][0] == ('一緒に書いたこと' if t.endswith('。') else '選んだ理由')
        assert feeling in node['context'][1] and node['context'][1] in t


@pytest.mark.parametrize('statement', [
    '田中さんが怖かった', '太郎が好きだった', '姉が運転するのが心配だった', '後輩が人前で話すのが不安だった',
    '本が好きだったらしい', '道が怖かったと聞いた', '機材がなかったかもしれない', 'たぶん機材がなかった',
])
def test_request_context_does_not_supply_another_persons_thought_or_an_uncertain_reason(statement):
    other = (f'職場の同僚からシフトの交代を頼まれた。{statement}から', '断った。')
    assert not _recorded_pairs((REQUEST_CONTEXT[0], other), 'request_context')


@pytest.mark.parametrize('combined', [False, True])
@pytest.mark.parametrize('notes', [
    DINNER_INVITATIONS, DINNER_INVITATIONS[::-1], MEAL_REPLIES,
    (('友人からコンサートの誘いがあった。翌朝が早かったので', '断った。'),
     ('友人からコンサートの誘いがあった。予定が空いていたので', '行った。')),
    (('友達から読書会に誘われた。予定が空いていたので', '行くと返事をした。'),
     ('友達から読書会に誘われた。仕事が残っていたので', '行かなかった。')),
    (('友人に夕飯に誘われた。次の朝が早かったから', '誘いを断りました。'),
     ('友人に夕飯に誘われた。久しぶりに話したかったので', 'その場で誘いに応じました。')),
    (('大学の友達に映画に誘われた。前から見たかったので', '映画を見に行った。'),
     ('大学の友達に映画に誘われた。疲れていたので', '断った。')),
    (('高校の友達に同窓会に誘われた。久しぶりに会いたかったので', '出席すると伝えた。'),
     ('高校の友達に同窓会に誘われた。遠かったので', '欠席すると伝えた。')),
    (('友達からテニスに誘われた。体を動かしたかったので', '参加すると返事した。'),
     ('友達からテニスに誘われた。疲れが残っていたので', '断った。')),
    (('姉に週末の買い物に誘われた。約束があったので', '断った。'),
     ('姉に週末の買い物に誘われた。必要な物があったので', '一緒に行った。')),
    (('友人から海に誘われた。日焼けしたくなかったので', '断った。'),
     ('友人から海に誘われた。泳ぎたかったので', '誘いに応じた。')),
])
def test_invitation_context_keeps_every_reply_with_its_own_reason(notes, combined):
    assert not _recorded_pairs(notes, 'request_context')
    saved = _choices_for_view('invitation_context', tuple(t + '、' + a for t, a in notes) if combined else notes)
    plus, text = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert len(plus['nodes']) == 2 and len(plus['edges']) == 1 and plus['edges'] == premium['edges']
    assert all(not n['context'] for n in plus['nodes'])
    assert plus['edges'][0]['label'] == '誘われたときの選択'
    for (thought, action), node in zip(notes, premium['nodes'], strict=True):
        reason = thought.split('。')[1][:-2]
        assert reason in text
        assert node['perspective'] == 'SELF' and node['node_kind'] == 'CHOICE_OUTPUT'
        assert node['context'] == ['選んだ理由', reason]
        assert node['title'] == action[:-1] and node['explanation'] == thought + '、' + action
    if '夕飯' in text:
        assert '今回は' not in text + detail
        assert 'その場で誘いに応じました。' in text and 'その場で誘いに応じました。' in detail
    if '夕食' in text:
        assert '断ったのは、翌朝が早かったからです。' in detail
        assert '久しぶりに会いたいという気持ちから、誘いに応じました。' in detail
        assert '一緒に食事' not in text + detail and '会いました' not in text + detail
    if '食事会' in text:
        assert '参加すると返事をしました。' in detail and '参加しました' not in text + detail
    if '同窓会' in text:
        assert '出席しました' not in text + detail and '欠席しました' not in text + detail
    if '読書会' in text:
        assert '行くと返事をしたのは' in detail and '行きませんでした。' in text
        assert '行きました' not in text + detail
    assert map_projection_for_plan(saved, 'plus') == (plus, text)
    saved['nodes'][0]['unknowns'] = ['未確認です。']
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize('second', [
    ('友人に夕食に誘われた。先約があったので', '友人が断った。'),
    ('友人に夕食に誘われた。先約があったので', '参加すると友人が返事した。'),
    ('友人に夕食に誘われた。先約があったので', '断りたかった。'),
    ('友人に夕食に誘われた。先約があったので', '断ったはず。'),
    ('友人に夕食に誘われた。先約があったので', '断ろうと思った。'),
    ('友人に夕食に誘われた。先約があったので', '断らなかった。'),
    ('友人に夕食に誘われた。先約があったので', '行く予定だ。'),
    ('友人に夕食に誘われた。先約があったので', '映画の誘いに応じた。'),
    ('友人に夕食に誘われた。先約があったので', '飲み会に行った。'),
    ('友人に夕食に誘われた。先約があったので', 'その依頼を引き受けた。'),
    ('友人に映画に誘われた。休みたかったので', '断った。'),
    ('友人に夕食を頼まれた。先約があったので', '断った。'),
    ('友人に誘われた。先約があったので', '断った。'),
    ('友人に夕食の誘いがあった。先約があったので', '断った。'),
    ('友人が夕食に誘われた。先約があったので', '断った。'),
    ('友人から夕食に誘われたら、先約があったので', '断った。'),
    ('もし友人から夕食に誘われた。先約があったので', '断った。'),
    ('友人に夕食に誘われた。母が忙しかったので', '断った。'),
    ('友人に夕食に誘われた。仕事だったらしいので', '断った。'),
    ('友人に夕食に誘われた。映画にも誘われた。先約があったので', '断った。'),
    ('友人に夕食に誘われた。翌朝が早かったので', '誘いを断りました。'),
])
def test_invitation_context_requires_an_actual_personal_reply_to_the_named_activity(second):
    assert not _recorded_pairs((DINNER_INVITATIONS[0], second), 'invitation_context')


@pytest.mark.parametrize('notes', [
    MOVIE_THOUGHTS,
    (('先輩に読書会に誘われた。予定が空いていた。', '参加すると伝えた。'),
     ('先輩に読書会に誘われた。予定を確認しようかと思った。', '返事を保留した。')),
    (('姉にランチに誘われた。家族との予定があった。', '断った。'),
     ('姉にランチに誘われた。予定が空いていたので', '行くと答えた。')),
])
def test_invitation_context_does_not_convert_a_nearby_thought_into_a_reason(notes):
    saved = _choices_for_view('invitation_context', notes)
    plus, text = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert len(plus['edges']) == len(premium['edges']) == 1
    assert '参加しました' not in detail + text and '予定を確認しました' not in detail + text
    assert premium['nodes'][0]['context'][0] == '一緒に書いたこと'
    for (thought, action), node in zip(notes, premium['nodes'], strict=True):
        assert node['title'] == action[:-1] and thought in node['explanation']
        assert node['context'][1] in thought
        assert node['context'][0] == ('選んだ理由' if thought.endswith('ので') else '一緒に書いたこと')


def test_invitation_context_distinguishes_a_conflicting_wish_from_the_reason_for_declining():
    notes = (('友人からランチに誘われた。行きたかったけど先約があったから', '断った。'),
             ('友人からランチに誘われた。時間があったから', '誘いに応じた。'))
    saved = _choices_for_view('invitation_context', notes)
    _, text = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert '行きたかった' in text and '行きたかった' in detail
    assert premium['nodes'][0]['context'] == ['選んだ理由', '先約があった']
    assert '行きたかったけど先約があったから' in premium['nodes'][0]['explanation']
    assert '行きました' not in text + detail


@pytest.mark.parametrize('variant', [
    'selected', 'thought_only', 'invitation_wish', 'future_reply', 'unknown', 'partial', 'other_person',
])
def test_invitation_context_preserves_separately_cited_event_reason_and_action(variant):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates

    snapshot = source_snapshot(2, tier='plus')
    for row, (memo, action) in zip(snapshot['members'], DINNER_INVITATIONS, strict=True):
        row['original'].update(memo=memo, memo_action=action, category=['人間関係'])
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    nodes = []
    for i, (memo, act) in enumerate(zip(material['fields'][::2], material['fields'][1::2], strict=True)):
        event, reason = core._semantic_qualification_spans(memo['text'])
        units = [dict(source_mode='RECORDED', unknowns=[], evidence=[dict(field=f['field'], quote=q)])
                 for f, q in ((memo, event), (memo, reason), (act, act['text']))]
        node = dict(node_id=f'n{i + 1}', perspective='SELF', units=units)
        if i:
            units[1]['source_mode'] = 'PERSON_WISH'
            if variant == 'thought_only':
                del units[0]
            if variant == 'invitation_wish':
                units[0]['source_mode'] = 'PERSON_WISH'
            if variant == 'future_reply':
                units[2]['source_mode'] = 'DECIDED_PLAN'
            if variant == 'unknown':
                units[2]['unknowns'] = ['未確認']
            if variant == 'partial':
                units[0]['evidence'][0]['quote'] = '夕食に誘われた'
            if variant == 'other_person':
                node['perspective'] = 'OBSERVED_INTERACTION'
        nodes.append(node)
    entries = ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('invitation_context'))
    assert any(e['connection'] == ('CONTEXT_CONTRAST', '誘われたときの選択') for e in entries) == (variant == 'selected')


SUPPORT_TASK = (
    ('会議の準備で迷った。先に方向を確認したかったので', '先輩に相談した。'),
    ('会議の準備で迷った。まず自分で考えたかったので', '一人で進めた。'),
)


@pytest.mark.parametrize('combined', [False, True])
@pytest.mark.parametrize('notes', [
    SUPPORT_SETTINGS, SUPPORT_SETTINGS[::-1], SUPPORT_AIM, SUPPORT_TASK,
    (('会社では、ミスを減らしたかったので', '同僚に意見を求めました。'),
     ('私生活では、自分のペースを守りたかったから', '自分で考えました。')),
    (('職場では、分からないことがあったので', '先輩に相談した。'),
     ('自宅では、自信があったので', '自分で決めた。')),
    (('遅れを取り戻したかったので', '上司に相談しました。'), ('遅れを取り戻したかったから', 'ひとりで進めました。')),
    (('学校では、責任が重かったので', '先生に相談した。'), ('家では、時間があったので', '自分で調べた。')),
    (('仕事では、一人では間に合わないと思ったので', '手伝いを頼んだ。'),
     ('家では、時間に余裕があったから', '自分でやった。')),
])
def test_support_context_preserves_choices_and_only_explicit_reasons(notes, combined):
    assert not _recorded_pairs(notes, 'invitation_context')
    saved = _choices_for_view('support_context', tuple(t + '、' + a for t, a in notes) if combined else notes)
    plus, text = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert len(plus['nodes']) == 2 and all(not n['context'] for n in plus['nodes'])
    assert len(plus['edges']) == 1 and plus['edges'] == premium['edges']
    assert plus['edges'][0]['label'] == '進め方の違い'
    assert plus['edges'][0]['explanation'] in text
    for (thought, action), node in zip(notes, premium['nodes'], strict=True):
        reason = thought.split('。')[-1][:-2]
        assert reason in text and reason.split('、')[-1] in detail
        assert (node['node_kind'], node['perspective']) == ('CHOICE_OUTPUT', 'SELF')
        assert node['title'] == action[:-1] and node['explanation'] == thought + '、' + action
        assert node['context'] == ['選んだ理由', reason]
        assert node['context'][1] in node['explanation']
    assert not any(w in text + detail for w in ('相談しなかった', '手伝ってもら', '間に合いました', 'いつも'))
    if notes == SUPPORT_AIM:
        assert 'どちらも「期限に間に合わせたかった」と同じ理由を挙げています。' in detail
    if notes == SUPPORT_SETTINGS:
        assert '仕事では同僚に相談しました。手戻りを減らしたかったからです。' in detail
        assert '家では一人で進めました。自分のペースで進めたかったからです。' in detail
    assert map_projection_for_plan(saved, 'plus') == (plus, text)
    saved['nodes'][0]['explanation'] = saved['nodes'][1]['explanation']
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize('notes', [
    (('仕事では、締切に間に合わせるために', '同僚に手伝いを頼んだ。'),
     ('家では、締切に間に合わせるために', '自分でやった。')),
    (('職場では、ミスを防ぎたくて', '上司に相談した。'), ('家庭では、ゆっくり考えたくて', 'ひとりで進めた。')),
    (('準備を早く済ませるために', '同僚に相談した。'), ('準備を早く済ませるために', '自分でやった。')),
])
def test_support_context_keeps_the_purpose_distinct_from_results(notes):
    saved = _choices_for_view('support_context', notes)
    premium, text = map_projection_for_plan(saved, 'premium')
    for (thought, action), node in zip(notes, premium['nodes'], strict=True):
        assert node['context'] == ['行動の目的', thought]
        assert node['explanation'] == thought + '、' + action
    assert not any(word in text for word in ('間に合いました', '防げました', '手伝ってもらいました', '済ませました'))


@pytest.mark.parametrize('first,second', [
    ('仕事では、時間がなかった。', '家では、時間があった。'),
    ('会社では、急いでいたので', '家庭では、余裕があった。'),
    ('仕事では、', '家では、'),
])
def test_support_context_setting_or_nearby_thought_is_not_an_explanation(first, second):
    notes = ((first, '同僚に相談した。'), (second, '自分で決めた。'))
    saved = _choices_for_view('support_context', notes)
    plus, text = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert len(plus['edges']) == 1 and '理由' not in text + detail
    assert premium['nodes'][1]['context'][0] not in ('選んだ理由', '行動の目的')
    assert all('では。' not in n['explanation'] for n in premium['nodes'])


@pytest.mark.parametrize('second', [
    ('家では、時間があったので', '母が自分で決めた。'),
    ('家では、時間があったので', '一人で進める予定だった。'),
    ('家では、時間があったので', '一人で進めたらしい。'),
    ('家では、時間があったので', '一人で進めたい。'),
    ('家では、時間があったので', '一人で進めなかった。'),
    ('家では、時間があったので', '自分で決めた。訂正します。'),
    ('家では、時間があったので', '友達に相談した。'),
    ('家では、妹が急いでいたから', '自分でやった。'),
    ('家では、太郎が困っていたので', '自分でやった。'),
    ('もし家では、時間があったので', '自分でやった。'),
    ('家では、同僚が休むために', '自分で進めた。'),
    ('早く帰りたかったので', '自分で進めた。'),
    ('会議の準備で迷った。時間があったので', '自分で進めた。'),
])
def test_support_context_requires_two_actual_personal_approaches_and_a_basis_for_comparison(second):
    assert not _recorded_pairs((SUPPORT_SETTINGS[0], second), 'support_context')


@pytest.mark.parametrize('action', [
    '同僚が相談した。', '同僚に相談された。', '同僚に手伝ってもらった。', '同僚に手伝いを頼まれた。',
    '同僚に手伝ってほしい。', '同僚に相談するか迷った。', '同僚に相談することにした。', '同僚に相談しなかった。',
])
def test_support_context_does_not_mix_a_request_with_a_response_or_an_intention(action):
    assert not _recorded_pairs(((SUPPORT_SETTINGS[0][0], action), SUPPORT_SETTINGS[1]), 'support_context')


@pytest.mark.parametrize('variant', [
    'selected', 'scene_wish', 'partial_reason', 'uncertain', 'other_person', 'planned', 'missing_scene',
])
def test_support_context_rejoins_only_complete_same_field_citations(variant):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates

    snapshot = source_snapshot(2, tier='plus')
    for row, (memo, action), category in zip(snapshot['members'], SUPPORT_SETTINGS, ('仕事', '生活'), strict=True):
        row['original'].update(memo=memo, memo_action=action, category=[category])
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    nodes = []
    for memo, action in zip(material['fields'][::2], material['fields'][1::2], strict=True):
        place, reason = memo['text'].split('、')
        fact = dict(source_mode='RECORDED', unknowns=[], evidence=[
            dict(field=memo['field'], quote=place), dict(field=action['field'], quote=action['text'][:-1])])
        thought = dict(source_mode='PERSON_WISH', unknowns=[], evidence=[dict(field=memo['field'], quote=reason)])
        nodes.append(dict(node_id=f'n{len(nodes) + 1}', perspective='SELF', units=[fact, thought]))
    if variant == 'partial_reason':
        thought['evidence'][0]['quote'] = reason[:-2]
    if variant == 'uncertain':
        thought['unknowns'] = ['未確認']
    if variant == 'other_person':
        nodes[-1]['perspective'] = 'OBSERVED_INTERACTION'
    if variant == 'planned':
        fact['source_mode'] = 'DECIDED_PLAN'
    if variant in ('missing_scene', 'scene_wish'):
        scene = fact['evidence'].pop(0)
        if variant == 'scene_wish':
            thought['evidence'].append(scene)
    entries = ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('support_context'))
    pairs = [e for e in entries if e['connection'] == ('CONTEXT_CONTRAST', '進め方の違い')]
    assert bool(pairs) == (variant == 'selected')
    if pairs:
        for row, (memo, action) in zip(pairs[0]['scenes'], SUPPORT_SETTINGS, strict=True):
            assert [root['quote'] for root in row[0]] == [memo, action]


@pytest.mark.parametrize('combined', [False, True])
@pytest.mark.parametrize('records', [
    SUPPORT_BACKGROUND, SUPPORT_BACKGROUND[::-1],
    (('学校では、失敗が心配だった。手戻りを減らしたかったから', '先生に意見を求めた。'),
     ('家では、時間があった。手戻りを減らしたかったので', '自分で調べた。')),
])
def test_support_background_keeps_the_shared_reason_and_both_distinct_settings(records, combined):
    assert not _recorded_pairs(records, 'invitation_context')
    notes = tuple(t + '、' + a for t, a in records) if combined else records
    view = _choices_for_view('support_context', notes)
    plus, first = map_projection_for_plan(view, 'plus')
    premium, detail = map_projection_for_plan(view, 'premium')
    assert len(plus['edges']) == 1 and plus['edges'] == premium['edges']
    assert plus['edges'][0]['label'] == '進め方の違い'
    assert all(not node['context'] for node in plus['nodes'])
    assert 'どちらにも' in detail and '進め方は違っても' in detail
    for (thought, action), node in zip(records, premium['nodes'], strict=True):
        setting, rest = thought.split('、')
        background, reason = rest.split('。')
        assert setting in first and setting in detail
        assert reason[:-2] in first and reason[:-2] in detail and background in node['explanation']
        assert node['title'] == action[:-1] and node['explanation'] == thought + '、' + action
        assert node['context'] == ['選んだ理由', reason[:-2]]
    if records == SUPPORT_BACKGROUND:
        assert '職場では同僚に相談し、自宅では一人で進めました。' in detail
        assert '「一人では間に合わない」と思いました。' in detail
        assert '時間に余裕がありました。' in first and '時間に余裕がありました。' in detail
    assert not any(word in first + detail for word in ('いつも', '間に合いました', '手伝ってもらいました'))
    view['nodes'][0]['explanation'] = view['nodes'][1]['explanation']
    assert map_projection_for_plan(view, 'premium') == map_projection_for_plan(view, 'plus')


@pytest.mark.parametrize('second', [
    ('自宅では、妹が困っていた。期限に間に合わせたかったので', '一人で進めた。'),
    ('自宅では、時間があった。後輩が期限に間に合わせたかったので', '一人で進めた。'),
    ('自宅では、時間があった。期限に間に合わせたかった。', '一人で進めた。'),
    ('自宅では、時間があった。実際は違った。期限に間に合わせたかったので', '一人で進めた。'),
    ('自宅では、時間があった。期限に間に合わせたかったので', '一人で進めることにした。'),
    ('自宅では、時間があった。期限に間に合わせたかったので', '友人が一人で進めた。'),
    ('自宅では、時間があった。期限に間に合わせたかったので', '一人で進めた。訂正します。'),
])
def test_support_background_rejects_missing_cause_other_actor_and_unconfirmed_act(second):
    assert not _recorded_pairs((SUPPORT_BACKGROUND[0], second), 'support_context')


def test_support_background_different_reasons_do_not_create_a_common_purpose():
    notes = (SUPPORT_BACKGROUND[0], ('自宅では、時間に余裕があった。自分のペースで進めたかったから', '自分でやった。'))
    view = _choices_for_view('support_context', notes)
    premium, detail = map_projection_for_plan(view, 'premium')
    assert 'どちらも' not in detail and 'どちらにも' not in detail
    assert [n['context'][1] for n in premium['nodes']] == ['期限に間に合わせたかった', '自分のペースで進めたかった']


@pytest.mark.parametrize('act,expected', [
    ('私は音楽教室に参加した', '参加した'),
    ('私は講演会に出席しませんでした', '出席しなかった'),
    ('私は説明会に参加できなかった', None),
    ('私は演奏会に参加することにした', None),
    # Registration is a completed choice in its own right. It is not attendance.
    ('私は水泳教室に申し込んだ', '申し込んだ'),
    ('私は水泳教室に申し込まなかった', '申し込まなかった'),
    ('私は水泳教室に申し込めなかった', None),
    ('私は水泳教室に申し込むつもりだった', None),
    ('友人は水泳教室に申し込んだ', None),
    ('私は講演会に行った', None),
    ('私はその教室に参加した', None),
    ('私は同僚が水泳教室に参加したと聞いた', None),
    ('友人は研修に参加した', None),
])
def test_complete_answer_distinguishes_attendance_from_plans_ability_and_others(act, expected):
    text = f'{act}。時間に余裕があったからです。'
    field = dict(field=1, field_path='memo', text=text, source_role='USER_DEEP_INSIGHT_ANSWER')
    case = core._original_complete_choice(field, text, {}, allow_completed_answer=True)
    assert (case[2] if case else None) == expected
    assert not core._original_complete_choice(dict(field, fragment_is_complete_field=False), text, {},
                                               allow_completed_answer=True)


def test_support_background_preview_does_not_resolve_an_open_qualification():
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates

    snapshot = source_snapshot(2, tier='plus')
    for row, (memo, action) in zip(snapshot['members'], SUPPORT_BACKGROUND, strict=True):
        row['original'].update(memo=memo, memo_action=action, category=['仕事'])
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    nodes = []
    for i, (thought, action) in enumerate(zip(material['fields'][::2], material['fields'][1::2], strict=True), 1):
        evidence = [dict(field=f['field'], quote=f['text']) for f in (thought, action)]
        nodes.append(dict(node_id=f'n{i}', perspective='SELF',
                          units=[dict(source_mode='RECORDED', unknowns=[], evidence=evidence)]))
    unit = nodes[0]['units'][0]
    note = unit['evidence'][0]
    unit['unknowns'] = [dict(source_field=note['field'], source_quote=note['quote'])]

    def paired(pending=()):
        entries = ordinary_structure_candidates(prepared, material, nodes, pending_appraisals=pending,
                                                 **core._ordinary_reading_options('support_context'))
        return any(e['connection'] == ('CONTEXT_CONTRAST', '進め方の違い') for e in entries)

    assert not paired()
    assert not paired({(note['field'], note['quote'].split('。')[0])})
    assert paired({(note['field'], note['quote'])})
    assert unit['unknowns'] and not paired()
    unit['unknowns'] = []
    assert paired()


@pytest.mark.parametrize('reason', [
    '部下ならすぐ応じるものだと思ったので', '自分の役目だと思ったから',
    '自分が引き受けるべきだと思ったので', '部下だから断れないと思ったので', '上司の頼みは断れないと思ったので',
    '引き受けるのが自分の役割だと思ったので', '担当者だから応えたいと思ったので',
])
def test_matching_request_and_reply_can_hide_a_different_reason(reason):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import _request_comparison

    notes = (('上司から会議の進行を頼まれた。' + reason, '引き受けた。'), REQUEST_ROLE[1])
    pair = _request_comparison([a[:-1] for _, a in notes], [m for m, _ in notes])
    assert '同じ返事でも、理由は' in pair['detail']
    for (thought, _), context in zip(notes, pair['contexts'], strict=True):
        exact = thought.split('。')[1][:-2]
        assert exact in pair['description'] and '「' + exact + '」' in pair['detail']
        assert context == ['選んだ理由', exact]


@pytest.mark.parametrize('reason', [
    '後輩が引き受けるべきだと思ったので', '部下ならすぐ応じるものだと言われたので',
    '上司が自分の役目だと思ったので', '担当者なのに断れないと先輩が思ったので',
    '自分の役割だとは思わなかったので', '自分の役割だと思ったと聞いたので',
    '部下ならすぐ応じるものだと思ったけど違ったので',
])
def test_anothers_role_or_report_cannot_stand_in_for_a_personal_judgment(reason):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_choice_evidence import _request_reply

    assert not _request_reply('上司から会議の進行を頼まれた。' + reason, '引き受けた')


@pytest.mark.parametrize('background,spoken', [
    ('一人じゃ間に合わないと思った', '「一人じゃ間に合わない」と思いました'),
    ('ひとりでは難しいと感じた', '「ひとりでは難しい」と感じました'),
    ('一人だと間に合わないと考えた', '「一人だと間に合わない」と考えました'),
    ('一人では間に合いそうになかった', '一人では間に合いそうにありませんでした'),
    ('時間があまりなかった', '時間があまりありませんでした'),
    ('あまり時間がなかった', 'あまり時間がありませんでした'),
    ('時間にあまり余裕がなかった', '時間にあまり余裕がありませんでした'),
])
def test_support_spoken_background_keeps_the_qualifier_and_only_the_stated_reason(background, spoken):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import _support_comparison

    notes = ((f'職場では、{background}。期限に間に合わせたかったので', '同僚に相談した。'), SUPPORT_BACKGROUND[1])
    pair = _support_comparison([a[:-1] for _, a in notes], [m for m, _ in notes])
    assert spoken in pair['description'] and spoken in pair['detail']
    assert pair['contexts'][0] == ['選んだ理由', '期限に間に合わせたかった']
    assert '進め方は違っても' in pair['detail'] and '間に合いました' not in pair['detail']


@pytest.mark.parametrize('reading,records', [
    ('request_context', REQUEST_ROLE),
    ('support_context', SUPPORT_SPOKEN),
])
def test_role_or_spoken_setting_is_bound_to_the_actual_reply_in_each_branch(reading, records):
    view = _choices_for_view(reading, records)
    plus, summary = map_projection_for_plan(view, 'plus')
    premium, detail = map_projection_for_plan(view, 'premium')
    assert plus['edges'] == premium['edges'] and len(plus['edges']) == 1
    assert all(not node['context'] for node in plus['nodes'])
    for (thought, action), node in zip(records, premium['nodes'], strict=True):
        reason = thought.split('。')[1][:-2]
        assert node['context'] == ['選んだ理由', reason]
        assert node['title'] == action[:-1] and node['explanation'] == thought + '、' + action
        assert reason in detail and reason in summary
    if records == REQUEST_ROLE:
        assert '同じ返事でも、理由は' in detail
    else:
        assert '「一人じゃ間に合わない」と思いました' in summary and '進め方は違っても' in detail
    assert map_projection_for_plan(view, 'plus') == (plus, summary)
    view['nodes'][0]['explanation'] = view['nodes'][1]['explanation']
    assert map_projection_for_plan(view, 'premium') == map_projection_for_plan(view, 'plus')


def test_shared_support_wish_stays_a_wish_in_the_text_and_a_literal_span_in_the_figure():
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import _support_comparison

    thoughts = [t.replace('たかったので', 'たくて') for t, _ in SUPPORT_SPOKEN]
    pair = _support_comparison([a[:-1] for _, a in SUPPORT_SPOKEN], thoughts)
    assert 'どちらも、期限に間に合わせたいという思いから選んだ行動です。' in pair['detail']
    assert '間に合いました' not in pair['detail']
    assert pair['contexts'] == [['行動の目的', '期限に間に合わせたくて']] * 2


CONFLICTING_INVITATIONS = (
    ('友人から夕食に誘われた。行きたかったけど、翌朝が早かったので', '断った。'),
    ('友人から夕食に誘われた。翌朝が早かったけど、久しぶりに会いたかったので', '誘いに応じた。'),
)
CONFLICTING_REQUESTS = (
    ('上司から会議の進行を頼まれた。引き受けたかったけど、先約があったので', '断った。'),
    ('上司から会議の進行を頼まれた。先約があったけど、自分の役目だと思ったので', '引き受けた。'),
)


@pytest.mark.parametrize('reading,notes,shared,other', [
    ('invitation_context', CONFLICTING_INVITATIONS, '翌朝が早かった', '久しぶりに会いたかった'),
    ('request_context', CONFLICTING_REQUESTS, '先約があった', '自分の役目だと思った'),
])
def test_reply_contrast_only_the_final_reason_is_on_the_branch(reading, notes, shared, other):
    saved = _choices_for_view(reading, notes)
    plus, summary = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert plus['edges'] == premium['edges'] and len(plus['edges']) == 1
    assert all(not node['context'] for node in plus['nodes'])
    assert f'どちらにも「{shared}」' in detail
    assert notes[0][0].split('。')[1].split('けど')[0] in detail
    for (memo, action), reason, node in zip(notes, (shared, other), premium['nodes'], strict=True):
        assert memo.split('。')[1].replace('けど', 'けれど') in summary
        assert node['title'] == action[:-1] and node['explanation'] == memo + '、' + action
        assert node['context'] == ['選んだ理由', reason]
        assert f'{action[:-1]}のは、{reason}からです。' in detail
    assert '行きました' not in detail + summary and '進行しました' not in detail + summary
    assert map_projection_for_plan(saved, 'plus') == (plus, summary)
    saved['nodes'][1]['explanation'] = saved['nodes'][0]['explanation']
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize('statement', [
    '母が忙しかったけど、翌朝が早かったので',
    '翌朝が早かったけど、母が忙しかったので',
    '翌朝が早かったけど、会いたかったらしいので',
    '行きたかったけど、先約があったけど、翌朝が早かったので',
    '行きたかったけど、翌朝が早かった',
    'もし行きたかったら、翌朝が早かったので',
])
def test_reply_contrast_rejects_unattributed_or_unlinked_claims(statement):
    other = ('友人から夕食に誘われた。' + statement, '誘いに応じた。')
    assert not _recorded_pairs((CONFLICTING_INVITATIONS[0], other), 'invitation_context')


@pytest.mark.parametrize('exact', [True, False])
def test_invitation_review_of_both_sentences_still_requires_each_to_be_resolved(exact):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates

    snapshot = source_snapshot(2, tier='plus')
    for row, (memo, action) in zip(snapshot['members'], CONFLICTING_INVITATIONS, strict=True):
        row['original'].update(memo=memo, memo_action=action, category=['人間関係'])
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    plan, bodies = dict(nodes=[]), dict(nodes={})
    for i, (memo, action) in enumerate(zip(material['fields'][::2], material['fields'][1::2], strict=True), 1):
        key = f'n{i}'
        event, reason = core._semantic_qualification_spans(memo['text'])
        evidence = [dict(field=memo['field'], quote=q) for q in (event, reason)]
        evidence.append(dict(field=action['field'], quote=action['text']))
        plan['nodes'].append(dict(node_id=key, units=[dict(evidence=evidence)]))
        unknowns = [dict(source_field=memo['field'], source_quote=q) for q in (event, reason)]
        if not exact and i == 1:
            unknowns[1]['source_quote'] = reason.split('、')[0]
        bodies['nodes'][key] = dict(node_kind='CHOICE_OUTPUT', perspective='SELF', title=event, meaning='',
            units=dict(u1=dict(source_mode='RECORDED', fact=memo['text'] + action['text'], unknowns=unknowns)))
    variants = dict(core.semantic_node_local_v4_ordinary_structure_variants(prepared, plan, bodies,
                    [dict(role='system', content=''), dict(role='user', content='{}')]))
    assert ('invitation_context' in variants) == exact
    options = core._ordinary_reading_options('invitation_context')
    nodes = core._semantic_v4_join(plan, bodies)

    def comparisons():
        return [entry['connection'] for entry in ordinary_structure_candidates(prepared, material, nodes, **options)
                if entry['connection']]

    for node in nodes:
        for _ in range(2):
            # A fully resolved note can stand alone while the second is
            # still under review. Neither can support a comparison yet.
            assert not comparisons()
            node['units'][0]['unknowns'].pop()
    assert comparisons() == [('CONTEXT_CONTRAST', '誘われたときの選択')]
