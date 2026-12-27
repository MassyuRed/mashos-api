"""A question about a possibility must not become evidence of a decision."""
from unittest.mock import AsyncMock

from contextlib import contextmanager

import pytest

from cocolon_meaning_experience_engine.cores.analysis.answered_replies import _daily, verified_reply
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source as choice_sql_source  # noqa: PLC0414
import test_analysis_emlis_pending_choice as home


@pytest.mark.parametrize('memo, expected, reply', [
    ('今夜は自炊か外食か考えている。', '自炊か、外食かを考えている', '後片付けです。'),
    ('次の休みは家で休むか散歩に行くか、まだ決めかねている。', '散歩に行くか、まだ決めかねている', '暑さです。'),
    ('帰りはタクシーに乗るか歩くか決めかねています。', '歩くか、決めかねている', '疲れです。'),
    ('今すぐ返事をするか明日にするか、決められない。', '明日にするか、決められない', '伝え方です。'),
])
def test_pending_choice_preserves_the_writers_own_state(memo, expected, reply):
    scene = _daily(memo, '', [reply])
    assert scene['title'].endswith(expected + 'とき')
    assert '未定' in scene['label'] and '決まっていません' in scene['detail']


def test_old_generic_purchase_label_can_still_identify_the_exact_saved_map():
    memo, action = '財布を買おうか迷っています。', '価格を見た。'
    replies = ['予算です。', '毎日使いたいです。']
    reading = _daily(memo, action, replies)
    assert reading['label'] == '価格を見た。買うかどうかは未定'
    axis = {k: reading[k] for k in ('title', 'criterion', 'description')}
    old = dict(node_kind='STATE_CONTEXT', perspective='SELF', context=[], unknowns=[],
               evidence_badge_count=4, title='価格を見た。どちらにするかは未定',
               explanation=memo + action + ''.join(replies))
    assert verified_reply(axis, old)['detail'] == reading['detail']
    assert not verified_reply(axis, dict(old, title='価格を比べた。どちらにするかは未定'))
    assert not verified_reply(dict(axis, criterion='好みです。'), old)


@pytest.mark.parametrize('memo,action,replies,status,check,wish,value,decision', [
    ('学校まで歩くかバスに乗るか考え中です。', 'バスの時間を調べた。',
     ['遅刻が心配です。', '早く着きたいです。', '特にありません。'],
     'バスに乗るかを考えている', '遅刻が心配です', '早く着きたい', '特に優先したいことはありません', 'どちらにするか'),
    ('気になっているイヤホンを買おうか考えている。', '重さを調べた。',
     ['重さが気になります。', '通勤に使いたいです。', '使いやすさです。'],
     'イヤホンを買うかどうかを考えている', '重さが気になっています', '通勤に使いたい', '使いやすさ', '買うかどうか'),
    ('家まで歩くか電車に乗るか、決めかねています。', '',
     ['寒さが心配です。', '早く帰りたいです。', '安全です。'],
     '歩くか、電車に乗るか、決めかねている', '寒さが心配です', '早く帰りたい', '安全', 'どちらにするか'),
])
def test_saved_consideration_shows_the_answer_and_open_decision(
        choice_sql_source, monkeypatch, memo, action, replies, status, check, wish, value, decision):
    db = choice_sql_source
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    monkeypatch.setenv('COCOLON_ANALYSIS_PREMIUM_RELATION_ROLLOUT', 'grounded.v1')
    monkeypatch.setattr('fcm_push_queue.enqueue_single_user_push_notification', AsyncMock())
    with contextmanager(home.natural_questions.__wrapped__)(db, monkeypatch) as make:
        user, parent = home._input(make, db, 'premium', memo, action, ['生活'], '不安', 'medium')
        owner = home._replay(monkeypatch, 'もう決めましたね。', [])
        dto = home.run(owner.start(user, parent))
        for i, text in enumerate(replies):
            if i:
                dto = home.run(home.cont(owner, user, dto, f'continue-{i}'))
            assert dto['pending_question'] and not dto['current_observation']
            dto = home.run(home.answer(owner, user, dto, text, f'answer-{i}'))
        assert dto['state'] == 'COMPLETED' and dto['issued_count'] == 3
        assert dto == home.run(owner.get(user, parent))
        prepared = home.maps.prepare_semantic_map(user, home.sql_snapshot(db, user),
            prompt_version=home.core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
        service = home.service
        initial = home.run(service.ensure_map(user, model_source=home._model(prepared), paid_only=True))
        assert initial['report_id']
        for tier in ('plus', 'premium', 'plus', 'premium'):
            assert 'code' not in db.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
            view = service.map_response_for_renderer(home.run(service.ensure_map(user, ensure=False)), 'semantic.v3')
            assert view['report_id'] == initial['report_id']
            node, = view['meta']['nodes']
            assert node['node_kind'] == 'STATE_CONTEXT' and not view['meta']['edges']
            assert node['title'].endswith(decision + 'は未定')
            assert status in view['content_text']
            for body in (view['content_text'], node['explanation']):
                assert check in body and wish in body and '決めました' not in body
                assert (value in body) == (tier == 'premium')
            raw = home.run(service._rpc('analysis_cumulative_evidence',
                dict(p_user_id=user, p_id=view['report_id'], p_node=node['node_ref'])))
            original, = service._project_evidence(user, raw)
            assert original['id'] == parent


def test_absence_refers_to_the_last_question_only():
    memo = '職場まで徒歩かバスか考えています。'
    scene = _daily(memo, '', ['運賃が気になります。', '特にありません。'])
    assert '運賃が気になっています' in scene['description'] and '特に希望はありません' in scene['description']
    assert '未定' in scene['label'] and '優先' not in scene['detail']
    for unbound in ('特にありませんでしたが、バスにしました。', '答えたくありません。', 'まだわかりません。', ''):
        assert not _daily(memo, '', ['運賃です。', unbound])
    assert not _daily(memo, '', ['特にありません。'])
    assert not _daily(memo, '', ['運賃です。', '特にありません。', '特にありません。'])


@pytest.mark.parametrize('memo,reply,subject,concern', [
    ('バスの運賃を確認した。駅まで徒歩かバスか考え中。', '交通費です。', '徒歩か、バスか', '交通費が気になっています'),
    ('夕ご飯は外食か自炊か決めかねています。食材を見た。', '時間です。', '外食か、自炊か', '時間が気になっています'),
])
def test_both_sentences_in_one_field_reach_the_saved_map(
        choice_sql_source, monkeypatch, memo, reply, subject, concern):
    home.test_one_answer_can_explain_an_open_choice_without_an_action(
        choice_sql_source, monkeypatch, memo, reply, subject, concern)
