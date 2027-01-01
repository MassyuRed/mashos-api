"""A model's cue needs two independent, complete, attributable answers."""
import asyncio
from dataclasses import replace
import hashlib
import json
from unittest.mock import AsyncMock

from fastapi import HTTPException
import httpx
import pytest

import analysis_cumulative_service as service
import analysis_model_source as source
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.cores.analysis import reply_anchors as reader
from cocolon_meaning_experience_engine.cores.analysis.original_history import read_original_history
from test_analysis_named_contacts import _prepare
from test_emlis_natural_reply_application import _synthetic_provider_consent


ASK = '野島さんに防災訓練で豚汁を作る係を頼まれた。'
YES = ASK + '大きな鍋を一人で運べるか不安で、すぐには返事ができなかった。翌日、鍋は消防団の人が運んでくれると聞いて引き受けた。'
NO = ASK + '朝の集合時間が気になって返事を保留した。翌日、子どもを送り出す前に集合しないと間に合わないとわかって断った。'


def prepared(*records):
    return _prepare([(r, '') for r in records])


def answer(messages, part=-1):
    material = json.loads(messages[1]['content'])
    nodes = []
    for i, field in enumerate(material['fields'], 1):
        cue = next(word[0] for word in field['passages'][part] if isinstance(word, list))
        root = dict(field=field['field'], quote=cue)
        nodes.append(dict(node_id=f'n{i}', units=[dict(evidence=[root])]))
    return json.dumps(dict(schema_version=material['model_schema'] + '.plan',
        source_choices_sha256=material['source_choices_sha256'], nodes=nodes), ensure_ascii=False)


def receipt(p, part=-1):
    messages = reader.selection_messages(p, core.semantic_node_local_v4_wire_messages(p, 'PLAN'))
    raw = answer(messages, part)
    return dict(phase='PLAN', raw=raw, messages_sha256=core.semantic_map_hash(messages),
                raw_sha256=hashlib.sha256(raw.encode()).hexdigest(), finish_reason='stop')


def test_selection_cannot_replace_source_or_promote_a_pause():
    p = prepared(YES, NO)
    report = {}
    selected = receipt(p)
    assert reader.verified(p, selected, report)
    assert report['reply_selection']['phase'] == selected
    assert not reader.verified(p, receipt(p, 0), {})
    assert not reader.verified(p, receipt(p, 1), {})
    for edit in (dict(phase='NODES'), dict(raw='{}'), dict(messages_sha256='a'*64), dict(finish_reason='length')):
        assert not reader.verified(p, dict(selected, **edit), {})
    assert not reader.verified(prepared(NO, YES), selected, {})
    assert not reader.eligible(replace(p, map_correction_sources_json='{}'))
    assert not reader.eligible(replace(p, source_count=3))
    assert not read_original_history(p, saved={'proof': []}, selection=selected)


@pytest.mark.parametrize('other', [
    ASK + '一晩保留。翌日、母が引き受けた。',
    ASK + '返事は一晩保留。翌日、太郎が代わって引き受けた。',
    ASK + '返事は一晩保留。翌日の予定を確認して、その場で引き受けた。',
    ASK + '返事は一晩保留。翌日、引き受けたそうだ。',
    ASK + '返事は一晩保留。翌日、無理なら断るつもりだ。',
    ASK + '返事は一晩保留。翌日、断った。別件の会計を引き受けた。',
    ASK + '返事は一晩保留。翌日、大丈夫ですと答えた。',
    ASK + '返事は一晩保留。翌日、断った。',
    ASK + '返事は一晩保留。翌日、やるよと伝える予定だ。',
    YES.replace('野島さん', '友達'),
    YES.replace('豚汁を作る係', '焼き芋を作る係'),
    YES.replace('頼まれた', 'お願いした'),
    YES.replace('翌日', 'その日'),
    YES.replace('引き受けた', '引き受けたが、撤回した'),
])
def test_cannot_infer_a_contrast(other):
    assert not reader.eligible(prepared(other, NO))


def test_recheck_later_records_and_other_fields():
    assert not reader.eligible(prepared(YES, NO, 'さっきの返事は撤回した。'))
    assert not reader.eligible(_prepare([(YES, '母の返事だった。'), (NO, '')]))
    assert reader.eligible(_prepare([(YES, 'ほっとした。'), (NO, '')]))
    assert reader.eligible(prepared(YES, NO, '庭で花を見た。'))
    yes = '昨日、' + ASK + 'ひと晩考えて、今日、引き受けた。'
    no = '昨日、' + ASK + '返事を待ってもらって、今朝、断った。'
    p = prepared(yes, no)
    assert reader.eligible(p)
    assert reader.verified(p, receipt(p), {})
    assert not reader.eligible(prepared(yes.replace('今日、', '今朝、友人が'), no))
    assert reader.eligible(prepared(ASK + '道具のことが気になっていた。翌日、借りられたので引き受けた。', NO))
    assert not reader.eligible(prepared(ASK + '道具を翌日取りに行くことにして引き受けた。', NO))
    assert not reader.eligible(prepared(ASK + 'もう断った。翌日、また声をかけられて引き受けた。', NO))


@pytest.mark.parametrize('status', [200, 503, 401])
def test_direct_failure_reads_the_same_owner_and_never_publishes_the_model_text(monkeypatch, status):
    parent = prepared(YES, NO)
    calls = []

    def handler(request):
        body = json.loads(request.content)
        messages = body['messages']
        calls.append(messages)
        if len(calls) == 1:
            return httpx.Response(401 if status == 401 else 503)
        assert len(calls) == 2 and calls[0][1] == messages[1] and calls[0][0] != messages[0]
        if status != 200:
            return httpx.Response(status)
        return httpx.Response(200, json=dict(model=body['model'], usage=dict(completion_tokens=170),
            choices=[dict(index=0, finish_reason='stop', message=dict(role='assistant', content=answer(messages)))]))

    model = source.SelfHostedSemanticAnalysisModelSource(endpoint='https://synthetic.invalid/chat/completions',
        model=source.SEMANTIC_OCCURRENCE_V24_9B_MODEL, api_key='synthetic', transport=httpx.MockTransport(handler),
        semantic_prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE)
    monkeypatch.setattr(service, 'read_maps', AsyncMock(return_value={'subscription_tier': 'plus', 'items': []}))
    monkeypatch.setattr(service, 'observed_mode', lambda: 'development')
    with _synthetic_provider_consent(parent.frozen.owner_scope, monkeypatch):
        request = service._read_current_history_map(model, parent, per_phase=False,
            current_row=None, monthly=False, tier='plus')
        if status == 200:
            artifact, coverage = asyncio.run(request)
            assert coverage['mapped_count'] == 2
            projection = artifact.safe_projection(authenticated_owner_scope=parent.frozen.owner_scope)
            for tier in ('plus', 'premium'):
                graph, text = service.map_projection_for_plan(projection, tier)
                assert len(graph['nodes']) == 2 and len(graph['edges']) == 1
                assert '消防団' in text and '子ども' in text
                assert 'reply_selection' not in json.dumps(graph)
            assert 'reply_selection' in artifact.private_evidence()['graph']['meaning_review']
        else:
            with pytest.raises(HTTPException) as failure:
                asyncio.run(request)
            assert failure.value.status_code == 503
    assert len(calls) == (1 if status == 401 else 2)


def test_direct_object_must_be_present_in_the_request():
    assert reader._same_object('翌日、会って伴奏を', '合唱の伴奏')
    assert not reader._same_object('翌日、会って受付を', '合唱の伴奏')
    assert not reader._same_object('翌日、展示の受付を', '食事会の受付')
    base = '友人から合唱の伴奏を頼まれた。予定を調べた。翌日、'
    assert reader.eligible(prepared(base + '伴奏を引き受けた。', base + '伴奏を断った。'))
    assert not reader.eligible(prepared(base + '受付を引き受けた。', base + '伴奏を断った。'))


def test_first_person_decisions_need_no_invented_day():
    yes = ASK + '今回は余裕があるので、私は引き受けた。'
    no = ASK + '仕事が終わらず、私は断った。'
    p = prepared(yes, no)
    assert reader.eligible(p)
    entry = reader.verified(p, receipt(p), {})
    assert entry and '翌日' not in str(entry) and 'ひと晩' not in str(entry)
    assert not reader.eligible(prepared(yes.replace('私は', '友達は'), no))
    assert not reader.eligible(prepared(yes.replace('私は', '私なら'), no))
    assert not reader.eligible(prepared(yes.replace('私は', '「私は'), no))


@pytest.mark.parametrize('tail', [
    '翌日、葵は部活があるからと断った。',
    '翌日、私はまだ返事をしていない。葵は部活があるからと断った。',
    '翌日、ケイが都合をつけて引き受けた。',
    '翌日、晴人は予定に余裕があるので引き受けた。',
])
def test_bare_names_are_not_first_person(tail):
    rival = NO if '引き受けた' in tail else YES
    assert not reader.eligible(prepared(ASK + '返事は保留した。' + tail, rival))
