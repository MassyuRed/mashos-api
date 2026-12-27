import json
from dataclasses import replace
from unittest.mock import AsyncMock

from contextlib import contextmanager

import pytest

import test_analysis_emlis_pending_choice as home
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source as choice_sql_source  # noqa: PLC0414


@pytest.mark.parametrize('ending', ['まだわかりません。', '今は答えたくありません。'])
@pytest.mark.parametrize('follow', [False, True])
def test_undecided_or_private_followup_preserves_only_earlier_answers(
        choice_sql_source, monkeypatch, ending, follow):
    db = choice_sql_source
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    monkeypatch.setenv('COCOLON_ANALYSIS_PREMIUM_RELATION_ROLLOUT', 'grounded.v1')
    monkeypatch.setattr('fcm_push_queue.enqueue_single_user_push_notification', AsyncMock())
    with contextmanager(home.natural_questions.__wrapped__)(db, monkeypatch) as make:
        memo, action = '目的地まで歩くかタクシーに乗るか考え中です。', '地図を確認した。'
        concern, wish = '足元が心配です。', '無事に着きたいです。'
        user, parent = home._input(make, db, 'premium', memo, action, ['生活'], '不安', 'medium')
        owner = home._replay(monkeypatch, '歩くことに決めたのですね。', [])
        dto = home.run(owner.start(user, parent))
        replies = [concern, wish] if follow else [concern]
        for index, answer in enumerate([*replies, ending]):
            if index:
                dto = home.run(home.cont(owner, user, dto, f'cont-{index}'))
            assert dto['pending_question']
            dto = home.run(home.answer(owner, user, dto, answer, f'answer-{index}'))
        assert dto['state'] == 'COMPLETED' and not dto['can_continue']
        assert dto == home.run(owner.get(user, parent))
        assert [e['text'] for e in dto['timeline'] if e['kind'] == 'ANSWER'] == [*replies, ending]
        prepared = home.maps.prepare_semantic_map(user, home.sql_snapshot(db, user),
            prompt_version=home.core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
        assert [f['text'] for f in json.loads(prepared.material_json)['fields']] == [memo, action, *replies]
        assert ending not in prepared.material_json
        member, = prepared.request.members
        control = member.supplements[-1].received_answer_control
        assert control and control.answers[-1].answer_text_private == ending
        wrong = replace(control, questions=(*control.questions[:-1], replace(control.questions[-1],
            prompt_private='もう決めましたか？')))
        altered = replace(member, supplements=tuple(replace(s, received_answer_control=wrong) for s in member.supplements))
        with pytest.raises(home.AnalysisSourceError, match='analysis_supplement_binding_invalid'):
            home.freeze_analysis_sources(replace(prepared.request, members=(altered,)))
        service = home.service
        saved = home.run(service.ensure_map(user, model_source=home._model(prepared), paid_only=True))
        assert saved['report_id']
        for tier in ('plus', 'premium', 'plus', 'premium'):
            assert 'code' not in db.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
            view = service.map_response_for_renderer(home.run(service.ensure_map(user, ensure=False)), 'semantic.v3')
            assert view['report_id'] == saved['report_id']
            node, = view['meta']['nodes']
            assert '未定' in node['title'] and not view['meta']['edges']
            for text in (view['content_text'], node['explanation']):
                assert '足元が心配' in text and ('無事に着きたい' in text) == follow
                assert all(word not in text for word in (ending, '特に希望は', '特に優先', 'に決めました'))
            raw = home.run(service._rpc('analysis_cumulative_evidence',
                dict(p_user_id=user, p_id=view['report_id'], p_node=node['node_ref'])))
            original, = service._project_evidence(user, raw)
            assert original['id'] == parent


@pytest.mark.parametrize('memo, action, replies, status, concern, wish, value, decision', [
    ('洗濯を今夜するか、明日の朝にするか決めきれない。', '天気予報を見た。',
     ['天気が気になります。', '外に干したいです。', '乾きやすさです。'],
     '洗濯を今夜するか、明日の朝にするか', '天気が気に', '外に干したい', '乾きやすさ', '洗濯をいつするか'),
    ('今からレポートを書くか、明日に回すかで迷い中。', '締め切りを確認した。',
     ['締め切りが心配です。', '落ち着いて書きたいです。', '正確さです。'],
     'レポートを書くか、明日に回すか', '締め切りが心配', '落ち着いて書きたい', '正確さ', 'レポートをいつ書くか'),
    ('宿題を今日のうちに済ませるか明日にするか、まだ決めていません。', '残りのページ数を見た。',
     ['明日の予定です。', '早く終わらせたいです。', '睡眠時間です。'],
     '宿題を今日のうちに済ませるか、明日にするか', '明日の予定が気に', '早く終わらせたい', '睡眠時間', '宿題をいつ済ませるか'),
    ('予定表を見た。掃除を今やるか明日に回すか迷ってる。', '',
     ['疲れです。', '少しずつ進めたいです。', '無理をしないことです。'],
     '掃除を今やるか、明日に回すか', '疲れが気に', '少しずつ進めたい', '無理をしないこと', '掃除をいつするか'),
])
def test_preparation_is_not_the_start_of_the_task(
        choice_sql_source, monkeypatch, memo, action, replies, status, concern, wish, value, decision):
    from test_analysis_unsettled_home_choices import test_saved_consideration_shows_the_answer_and_open_decision
    test_saved_consideration_shows_the_answer_and_open_decision(
        choice_sql_source, monkeypatch, memo, action, replies, status, concern, wish, value, decision)


@pytest.mark.parametrize('other', [
    'まだ分かりませんが、明日します。', '希望はないです。', '今は答えたくありません。訂正します。',
    '特にありません。', '妹が答えたくない。', '「今は答えたくない」と言われた。', '雨かどうか分からない。',
])
def test_qualified_answers_are_never_silently_discarded(other):
    from cocolon_meaning_experience_engine.cores.analysis.answered_replies import closed_without_detail
    assert not closed_without_detail(other)
