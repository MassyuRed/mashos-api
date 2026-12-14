"""A paid Emlis answer and the map worker must bind the same authored text."""
import json

import pytest

from analysis_semantic_map import SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, prepare_semantic_map
from cocolon_meaning_experience_engine.natural_reply import NaturalReply, QWEN_9B_NATURAL_ALIAS
from test_analysis_emlis_direct_feeling_correction import direct_correction_migrations
from test_analysis_interpretation_correction_sources import sql_snapshot
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import _active_application_owner
from test_emlis_q2_application import answer, run


@pytest.mark.parametrize('tier', ['plus', 'premium'])
def test_saved_setting_question_replays_in_cumulative_map(
        qdb, direct_correction_migrations, monkeypatch, natural_questions, tier):
    memo = '来週の保護者会が心配です。'
    detail = '先生に相談できるかが心配です。'
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)

    async def provider(material):
        return NaturalReply('先生に相談できるかが心配なのですね。',
                            QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    owner.kokoro_comparison_source = None
    started = run(owner.start(user, parent))
    assert started['pending_question']['text'] == '「来週の保護者会」について、どんなことが心配ですか？'
    result = run(answer(owner, user, started, detail))
    assert result['state'] == 'COMPLETED'
    assert run(owner.get(user, parent)) == result

    prepared = prepare_semantic_map(user, sql_snapshot(qdb, user),
        prompt_version=SEMANTIC_MAP_OCCURRENCE_V24_PROFILE,
        primary_structures='karen.v3', recover_witnessed_structures=True)
    assert [field['text'] for field in json.loads(prepared.material_json)['fields']] == [memo, detail]
