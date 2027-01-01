import asyncio
from copy import deepcopy
import json
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest

import analysis_cumulative_service as cs
import emlis_current_map_explanations as em
import emlis_interpretation_updates as updates
import health_consent_guard as consent
from test_analysis_consultation_turns import maps, OWNER
from test_analysis_deferred_replies import _NOTES, _save

_WITHDRAW = '返事を保留した理由の「家族に相談したかった」だけ取り消します。'
_EDIT = '返事を保留した理由を「家族に相談したかった」から「一晩考えたかった」に訂正します。'


@pytest.fixture(scope='module')
def pair():
    review = {}
    original = maps.build_semantic_map

    def collect(*args, **kwargs):
        artifact, rest = original(*args, **kwargs)
        review['nodes'] = artifact.private_evidence()['graph']['nodes']
        return artifact, rest

    with patch.object(maps, 'build_semantic_map', collect):
        return _save(_NOTES, reading='deferred_replies'), review


def _project(pair, tier, explanation, condition='', second=None):
    saved, review = deepcopy(pair)
    graph, text = cs.map_projection_for_plan(saved, tier)
    sources = {n['record_refs'][0]: {'memo': n['explanation']} for n in review['nodes']}
    rid = list(sources)[int(condition == 'other')]
    payload = dict(_map_plan_projected=True, reason='saved', report_id=str(uuid4()),
                   meta=graph, map_subscription_tier=tier, content_text=text)
    note = dict(id=str(uuid4()), input_id=rid, revision=5, explanation=explanation, disputed=False)
    rows = [note]
    if second:
        rows.insert(0, dict(note, id=str(uuid4()), input_id=list(sources)[1], explanation=second))
    reread = deepcopy(rows)
    if condition == 'second_changed':
        reread[0]['revision'] += 1
    if condition == 'action':
        sources[rid]['memo_action'] = '追記。'
    if condition == 'history':
        payload['snapshot_month'] = '2026-02'
    if condition == 'race':
        reread[-1]['revision'] += 1
    if condition == 'disputed':
        rows.append(dict(note, disputed=True))
    if condition == 'conflict':
        rows.append(dict(note, explanation=_EDIT))
    if condition == 'edited':
        sources[rid]['memo'] += '追記。'
    if condition == 'corrected':
        review['map_corrections'] = [dict(cohort_refs=[rid], source=dict(
            owner_scope=OWNER, source_state='ACTIVE', target_context=dict(cohort=[dict(record_ref=rid)])))]
    if condition == 'stale':
        graph['edges'][0]['explanation'] = '別の説明'
    before = deepcopy(payload)
    with patch.object(consent, 'require_bound_consent', AsyncMock()), \
            patch.object(cs, '_saved_branch_review', AsyncMock(return_value=review)), \
            patch.object(updates, '_rpc', AsyncMock(side_effect=[{'items': rows}, {'items': reread}])), \
            patch.object(em, '_visible_records', AsyncMock(return_value=sources)):
        result = asyncio.run(em.explain_current_map(OWNER, payload))
    assert payload == before
    return before, result


@pytest.mark.parametrize('tier', ['plus', 'premium'])
@pytest.mark.parametrize('first', [_EDIT, _WITHDRAW])
@pytest.mark.parametrize('next_reason', ['一晩考えたかった', '予定を確認したかった'])
def test_waiting_notes_from_two_records_do_not_cancel_each_other(pair, tier, first, next_reason):
    second = _EDIT.replace('家族に相談したかった', '勤務表を確認したかった').replace('一晩考えたかった', next_reason)
    before, result = _project(pair, tier, first, second=second)
    graph = result['meta']
    assert graph != before['meta']
    for original in ('家族に相談したかった', '勤務表を確認したかった'):
        assert original not in json.dumps(result, ensure_ascii=False)
    for text in (result['content_text'], graph['edges'][0]['explanation']):
        assert next_reason in text and '予定が空いた' in text and '先約と重なっていた' in text
    a, b = graph['nodes']
    assert '引き受け' in a['explanation'] and '断った' not in a['explanation']
    assert ('一晩考えたかった' in a['explanation']) == (first == _EDIT)
    assert next_reason in b['explanation'] and '断' in b['explanation']
    assert result['content_text'] == graph['overview']['summary']
    assert (result['content_text'].count('どちらも一晩考えたかった') == 1) == (
        tier == 'premium' and first == _EDIT and next_reason == '一晩考えたかった')


@pytest.mark.parametrize('condition', ['history', 'second_changed', 'edited', 'corrected', 'stale', 'disputed'])
def test_both_notes_need_the_same_visible_current_version(pair, condition):
    other = _WITHDRAW.replace('家族に相談したかった', '勤務表を確認したかった')
    before, result = _project(pair, 'premium', _EDIT, condition, second=other)
    assert result == before


def test_the_same_explanation_cannot_be_transferred_to_another_record(pair):
    before, result = _project(pair, 'premium', _EDIT, second=_EDIT)
    assert result == before


@pytest.mark.parametrize('tier', ['plus', 'premium'])
@pytest.mark.parametrize('note', [
    _EDIT, _WITHDRAW,
    '返事を待ってもらったのは『家族に相談したかった』ではなく『一晩考えたかった』です。',
    '私が返答を保留にしたのは、家族に相談したかったからじゃなくて、一晩考えたかったからです。',
    '返答を待ってもらった理由の「家族に相談したかった」を取り下げます。',
    '返事を保留したのは、家族に相談したかったからではありません。',
])
def test_revise_only_the_waiting_reason(pair, tier, note):
    before, result = _project(pair, tier, note)
    graph = result['meta']
    assert '家族に相談したかった' not in json.dumps(graph, ensure_ascii=False)
    assert graph['nodes'][1] == before['meta']['nodes'][1]
    assert result['content_text'] == graph['overview']['summary']
    for line in (result['content_text'], graph['edges'][0]['explanation'], graph['nodes'][0]['explanation']):
        assert '翌日' in line and '予定が空いた' in line and '引き受け' in line and '保留' in line
        assert ('一晩考えたかった' in line) == ('一晩考えたかった' in note)
    assert '先約と重なっていた' in result['content_text'] and '勤務表を確認したかった' in result['content_text']


@pytest.mark.parametrize('condition', ['free', 'history', 'action', 'race', 'disputed', 'conflict', 'edited', 'corrected', 'stale'])
def test_do_not_reuse_an_ineligible_note(pair, condition):
    before, result = _project(pair, 'free' if condition == 'free' else 'premium', _WITHDRAW, condition)
    assert result == before


@pytest.mark.parametrize('note', [_WITHDRAW.replace('保留した', '断った'), _WITHDRAW.replace('家族に', '友人に'),
                                  _WITHDRAW + 'と同僚が言った。', _EDIT.replace('一晩考えたかった', '予定が空いた'),
                                  '「家族に相談したかった」だけ取り消すか迷っています。',
                                  '母が返事を待ってもらったのは『家族に相談したかった』ではなく『一晩考えたかった』です。',
                                  '返事を待ってもらったのは勤務表を確認したかったからではなく、一晩考えたかったからです。',
                                  '返事を保留したのは、家族に相談したかったからではなく、一晩考えたかったからかもしれない。'])
def test_leave_other_choices_questions_and_speakers_alone(pair, note):
    before, result = _project(pair, 'plus', note)
    assert result == before


@pytest.mark.parametrize('tier', ['plus', 'premium'])
def test_second_reply_loses_only_its_own_waiting_reason(pair, tier):
    note = _WITHDRAW.replace('家族に相談したかった', '勤務表を確認したかった')
    before, result = _project(pair, tier, note, 'other')
    assert '勤務表を確認したかった' not in json.dumps(result['meta'], ensure_ascii=False)
    assert result['meta']['nodes'][0] == before['meta']['nodes'][0]
    assert '先約と重なっていた' in result['content_text'] and '断' in result['content_text']
    assert '図書室の当番' in result['meta']['nodes'][1]['explanation']
