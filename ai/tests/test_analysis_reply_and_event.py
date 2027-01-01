"""A single unexplained answer plus an unrelated event has no personal rationale."""
import asyncio
from dataclasses import replace
from uuid import UUID

import pytest

import analysis_cumulative_service as service
from test_analysis_cumulative import OWNER
from test_analysis_initial_reply_plan import _model
from test_analysis_original_history import choice_sql_source, sql_source  # noqa: F401
from test_analysis_recorded_reply_update import _seed, stage_resume_storage
from test_analysis_reply_anchors import _prepare, _synthetic_provider_consent, prepared, reader

TEA = '昼、紅茶を飲んだ。'
OTHER = '森田さんに舞台の撤収を頼まれた。父は当番があるから断った。'
MINE = '小森さんから花束の手配を頼まれた。私は断った。'


@pytest.mark.parametrize('reply,event', [
    (MINE, TEA), (OTHER, TEA),
    (OTHER, '港で夕焼けを撮った。'),
    ('小倉さんから会場の掃除を頼まれた。私は引き受けた。', '今朝、靴を磨いた。'),
    ('遠藤さんに送迎を頼まれた。姉は休みなので引き受けた。', '海で夕日を眺めた。'),
])
def test_complete_pair_in_either_order(reply, event):
    for x, y in [(reply, event), (event, reply)]:
        p = prepared(x, y)
        assert reader.reply_without_reason_and_event(p)
        assert not reader.reply_without_reason_and_event(prepared(x, y, '仕事があったからだ。'))
        assert not reader.reply_without_reason_and_event(_prepare([(x, '私は予定を変えた。'), (y, '')]))
        for change in [dict(active_source_updates=True), dict(map_correction_sources_json='[]'),
                       dict(complete_choice_source_json='[]')]:
            assert not reader.reply_without_reason_and_event(replace(p, **change))


@pytest.mark.parametrize('reply,extra', [
    (MINE, OTHER), (MINE, MINE), (TEA, TEA), (MINE, '昼、花を買った。'), (MINE, '店で花束を買った。'),
    (OTHER, '舞台で写真を撮った。'), (OTHER, '当番表を見た。'), (OTHER, '辞退を聞いた。'),
    (MINE, '返事を聞いた。'), (MINE, '撤回を聞いた。'), (MINE, '予定表を見た。'),
    (MINE, '花を植えた。'), (MINE, '母に事情を聞いた。'), (MINE, '連絡を読んだ。'),
    (MINE, '昨日の話は私ではない。'), (MINE, TEA + 'あの時は都合が悪かった。'),
    (MINE + '都合が悪かったからだ。', TEA), (MINE + '本を読んだ。', TEA),
    (MINE.replace('私は', '私は用事があるから'), TEA), (MINE.replace('私は', '私が'), TEA),
    (MINE.replace('私は断った', '「私は断った」と弟が言った'), TEA),
    (OTHER.replace('当番がある', '私が断った'), TEA), (OTHER + '本人の代わりだった。', TEA),
])
def test_never_skip_ambiguous_or_related_material(reply, extra):
    assert not reader.reply_without_reason_and_event(prepared(reply, extra))
    assert not reader.reply_without_reason_and_event(prepared(extra, reply))


@pytest.mark.parametrize('tier,records', [('plus', [OTHER, TEA]), ('premium', [TEA, MINE])])
def test_new_reason_invalidates_shortfall(choice_sql_source, monkeypatch, tier, records):
    sql = _seed(choice_sql_source, monkeypatch)
    stage_resume_storage(choice_sql_source)
    for i, memo in enumerate(records, 11):
        sql("insert into public.emotions values ($1,$2,$3,$4,'',array['生活'],array['平穏'],'[]')",
            str(UUID(int=i)), OWNER, f'2026-11-{i:02d}T01:00:00', memo)
    sql("update public.profiles set subscription_tier=$2 where id=$1", OWNER, tier)

    async def check():
        calls = []
        first = await service.ensure_map(OWNER, paid_only=True, model_source=_model(calls, 503))
        assert first['reason'] == 'insufficient_input' and first['skip_reason'] == service.INSUFFICIENT_MAP_INPUT
        assert not first['report_id'] and not first.get('refresh_status') and not calls
        before = await service._rpc('analysis_cumulative_source_snapshot', dict(p_user_id=OWNER))
        assert before['guard'] == first['_shortfall_guard']
        sql("update public.emotions set memo=$1 where memo=$2", '福井さんに撮影を頼まれた。私は予定があるので断った。', TEA)
        after = await service._rpc('analysis_cumulative_source_snapshot', dict(p_user_id=OWNER))
        assert after['guard'] != first['_shortfall_guard']
        current = await service.ensure_map(OWNER, paid_only=True, model_source=_model(calls))
        assert len(calls) == 1 and current['report_id'] and '撮影' in current['content_text']
        assert '当番' not in current['content_text'] and '花束' not in current['content_text']

    with _synthetic_provider_consent(OWNER, monkeypatch):
        asyncio.run(check())
