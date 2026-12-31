"""A pair of checks can precede a choice without settling it."""
from unittest.mock import AsyncMock

import httpx
import pytest

import health_consent_guard as guard
from cocolon_meaning_experience_engine import emlis_question as questions
from cocolon_meaning_experience_engine.cores.analysis.answered_replies import _daily, verified_reply
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
import test_analysis_emlis_pending_choice as home
from test_emlis_combined_answer_reception import _replay, answer, natural_questions, qdb, run
from test_emlis_concern_and_decision_follow import _input
from test_emlis_everyday_choice_follow import _continue
from test_emlis_question_wording import bind, choose


CASES = [
    ('駅まで歩くかバスに乗るか迷っています。', '時刻表を見て、運賃も調べた。', '生活', 'strong',
     ('雨が心配です。', '濡れずに行きたいです。', '安全に着くことです。'),
     ('時刻表を見て', '運賃も調べた'), ('雨が心配', '濡れずに行きたい', '安全に着くこと')),
    ('友達に誘われた来月の料理教室に申し込もうかまだ迷っている。', '日程と受講料を確認しました。', '趣味', 'medium',
     ('仕事との両立が気になっています。', '基礎から学びたいです。', '通いやすさを重視したいです。'),
     ('日程と', '受講料を確認した'), ('仕事との両立', '基礎から学びたい', '通いやすさを重視したい')),
    ('新しいカメラを買おうか迷っています。', '値段を比べてレビューを読みました。', '趣味', 'weak',
     ('重さが少し気になります。', '旅行に持っていきたいです。', '持ち運びやすさです。'),
     ('値段を比べて', 'レビューを読んだ'), ('重さが少し気に', '旅行に持っていきたい', '持ち運びやすさ')),
    ('同僚から誘われた週末の食事会に参加するか、まだ決めていません。', '案内を読んだ。予定を確認した。', '人間関係', 'medium',
     ('帰りの時間が心配です。', 'みんなと話したいです。', '翌日の予定を大切にしたいです。'),
     ('案内を読んで', '予定を確認した'), ('帰りの時間が心配', 'みんなと話したい', '翌日の予定を大切にしたい')),
]


@pytest.fixture
def consent(monkeypatch):
    def accept(user):
        async def receipt(name, payload, **kwargs):
            assert name == 'emlis_server_health_consent' and payload == {'p_user_id': user}
            return httpx.Response(200, json=dict(version='test-only', revision=1, granted=True))

        monkeypatch.setattr(guard, 'sb_post_rpc', receipt)
        tokens.append(guard.bind_owner(user, 'test-only', 1))

    tokens = []
    yield accept
    for token in reversed(tokens):
        guard.reset_owner(token)


@pytest.mark.parametrize('memo,action,category,strength,replies,checks,details', CASES)
@pytest.mark.parametrize('tier,limit', [('free', 0), ('plus', 1), ('premium', 3)])
def test_two_checks_do_not_supply_a_decision(natural_questions, qdb, monkeypatch, consent, tier, limit,
                                            memo, action, category, strength, replies, checks, details):
    user, key = _input(natural_questions, qdb, tier, memo, action, [category], '不安', strength)
    consent(user)
    calls, prompts = [], []
    owner = _replay(monkeypatch, 'すでに決めたのですね。次の予定は何ですか？', calls)
    dto = run(owner.start(user, key))
    scene = questions.pending_experience(memo, action)
    assert scene.daily_preparation == action[:-1]
    for i, reply in enumerate(replies[:limit]):
        if i:
            dto = _continue(owner, user, dto)
        assert not calls and not dto['current_observation'] and dto == run(owner.get(user, key))
        prompt = dto['pending_question']['text']
        assert prompt.count('？') == 1 and prompt not in prompts
        assert (scene.subject, details[0], details[1])[i] in prompt
        if i == 2:
            assert '何を大切に' in prompt and '誘われた' not in prompt
        prompts.append(prompt)
        dto = run(answer(owner, user, dto, reply, f'answer-{i}'))
        assert dto['answer_assessment'] == 'RESOLVED'
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == limit and not dto['can_continue']
    assert dto == run(owner.get(user, key)) and len(calls) == 1
    text = dto['current_observation']['text']
    assert scene.subject in text and all(word in text for word in checks + details[:limit])
    assert {'weak': '少し', 'medium': '', 'strong': 'とても'}[strength] + '不安' in text
    assert not any(word in text for word in details[limit:] + ('決めた', '参加した', '買った', '申し込んだ', '？'))
    assert all(word in str(calls[0]) for word in (memo, action, *prompts, *replies[:limit]))


@pytest.mark.parametrize('idx,action', [
    (0, '時刻表を見て電車の運賃も確認した。'), (0, '地図と電車の時刻表を調べた。'),
    (0, '時刻表を見た。母が運賃を調べた。'), (0, '時刻表を調べて、バスに乗った。'),
    (1, '日程と価格を確認した。'), (1, '日程と受講料を確認しなかった。'),
    (1, '日程を見た。締め切りを調べた。申し込んだ。'), (1, '日程を見て、友人が受講料を調べた。'),
    (2, '値段を比べて、購入した。'), (2, '父が値段を調べてレビューを読んだ。'),
    (3, '案内を読んだ。帰りの時間が心配です。'), (3, '案内を読んで、参加すると返事をした。'),
])
def test_only_a_pair_of_relevant_preparations_is_admitted(idx, action):
    memo = CASES[idx][0]
    assert not questions.pending_experience(memo, action)
    assert not choose(memo, action, tier='Q3_PREMIUM')[2]


@pytest.mark.parametrize('sep', ['。', '\n'])
def test_two_sentences_keep_both_sources_and_one_question_target(sep):
    memo, action, _, _, replies, *_ = CASES[3]
    action = action.replace('。', sep, 1)
    thread, plan, question = choose(memo, action)
    bind(thread, plan, question)
    assert len(question.decision.supporting_evidence_refs) == 3
    target, = [row for row in plan.nuclei if row.nucleus_id in question.decision.affected_meaning_refs]
    assert target.source_fields == ('memo',)
    reading = _daily(memo, action, replies)
    assert '案内を読みました。予定を確認しました。' in reading['description']
    axis = {key: reading[key] for key in ('title', 'criterion', 'description')}
    explanation = memo + action.replace('\n', '。') + ''.join(replies)
    node = dict(node_kind='STATE_CONTEXT', perspective='SELF', context=[], unknowns=[],
                evidence_badge_count=1, title=reading['label'], explanation=explanation)
    assert verified_reply(axis, node) == reading
    assert not verified_reply(axis, dict(node, explanation=explanation.replace('案内を読んだ。', '')))


@pytest.fixture
def choice_questions(choice_sql_source, monkeypatch):
    # Keep setup and teardown on the same database as the saved map.
    yield from natural_questions.__wrapped__(choice_sql_source, monkeypatch)


def test_both_preparations_reopen_with_the_saved_answers(choice_sql_source, monkeypatch, consent, choice_questions):
    db = choice_sql_source
    memo, action, category, strength, replies, _, details = CASES[3]
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    monkeypatch.setenv('COCOLON_ANALYSIS_PREMIUM_RELATION_ROLLOUT', 'grounded.v1')
    monkeypatch.setattr('fcm_push_queue.enqueue_single_user_push_notification', AsyncMock())
    user, key = _input(choice_questions, db, 'premium', memo, action, [category], '不安', strength)
    consent(user)
    owner = _replay(monkeypatch, 'もう決めましたね。', [])
    dto = run(owner.start(user, key))
    for i, words in enumerate(replies):
        if i:
            dto = _continue(owner, user, dto)
        dto = run(answer(owner, user, dto, words, f'answer-{i}'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == 3
    prepared = home.maps.prepare_semantic_map(user, home.sql_snapshot(db, user),
        prompt_version=home.core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    service = home.service
    initial = run(service.ensure_map(user, model_source=home._model(prepared), paid_only=True))
    assert initial['report_id']
    for tier in ('plus', 'premium'):
        assert 'code' not in db.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
        view = service.map_response_for_renderer(run(service.ensure_map(user, ensure=False)), 'semantic.v3')
        assert view['report_id'] == initial['report_id']
        node, = view['meta']['nodes']
        assert '未定' in node['title'] and node['node_kind'] == 'STATE_CONTEXT'
        for text in (node['explanation'], view['content_text']):
            assert '案内を読みました。予定を確認しました。' in text and 'もし参加するとしたら' in text
            assert details[0] in text and details[1] in text and (details[2] in text) == (tier == 'premium')


@pytest.mark.parametrize('action', ['時刻表を見た。運賃も調べた。', '時刻表を見てから、運賃も調べました。',
                                     '時刻表と運賃を調べました。'])
def test_two_checks_keep_the_written_action_and_can_lead_to_a_question(action):
    memo = '駅まで歩くか、バスに乗るか迷っています。'
    thread, plan, question = choose(memo, action)
    assert question
    bind(thread, plan, question)
    scene = questions.pending_experience(memo, action)
    assert scene.daily_preparation == action[:-1] and scene.multiple_checks
    assert '運賃' in scene.observation and '時刻表' in scene.observation


@pytest.mark.parametrize('answered,stop', [(0, False), (1, False), (2, False), (1, True), (2, True)])
def test_skip_or_stop_preserves_only_the_answers_received(natural_questions, qdb, monkeypatch, consent,
                                                         answered, stop):
    memo, action, category, strength, replies, checks, details = CASES[2]
    user, key = _input(natural_questions, qdb, 'premium', memo, action, [category], '不安', strength)
    consent(user)
    calls = []
    owner = _replay(monkeypatch, 'すでに購入したのですね。', calls)
    dto = run(owner.start(user, key))
    for i, reply in enumerate(replies[:answered]):
        if i:
            dto = _continue(owner, user, dto)
        assert not calls and not dto.get('current_observation')
        dto = run(answer(owner, user, dto, reply, f'answer-{i}'))
    if stop:
        dto = _continue(owner, user, dto, 'stop')
    else:
        if answered:
            dto = _continue(owner, user, dto)
        assert not calls and not dto.get('current_observation')
        dto = run(owner.action(user, dto['thread_id'], action='skip', question_id=dto['pending_question']['question_id'],
                               expected_revision=dto['revision'], idempotency_key='skip'))
    assert dto['state'] == 'COMPLETED' and not dto['can_continue'] and dto == run(owner.get(user, key))
    text = dto['current_observation']['text']
    assert len(calls) == 1 and all(token in text for token in checks) and '購入した' not in text
    assert [e['text'] for e in dto['timeline'] if e['kind'] == 'ANSWER'] == list(replies[:answered])
    for i, detail in enumerate(details):
        assert (detail in text) == (i < answered)
