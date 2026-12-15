"""An intention and a missed opportunity are not a refusal or a motive."""
import pytest

from cocolon_meaning_experience_engine.emlis_question import completed_reply, decision_step, open_experience
from cocolon_meaning_experience_engine.natural_reply import _open_experience_response
from cocolon_meaning_experience_engine.observation_action_context import receive_action_context
from test_emlis_mixed_preparations import _details
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_premium_question_completion import _awaiting_next
from test_emlis_q2_application import answer, run
from test_emlis_question_wording import bind, choose
from test_emlis_unsaid_questions import start


@pytest.mark.parametrize('memo', [
    '後輩に自分から声をかけられなかった。', '職場で自分から後輩に声を掛けることができなかった。',
    '同僚に話しかけることができなかった。', '友人に声をかけるタイミングを逃した。',
    '後輩に話しかけようとしたけど、できなかった。', '友達に会いたかったけど、会えなかった。',
    '先生に相談したかったけど、できませんでした。', '家族と話したかったけど、話せなかった。',
    '会議で質問したかったけれど、質問できなかった。', '母にありがとうと言いたかったけど、言えなかった。',
    '上司に相談しようとしたけど、できなかった。', '妻に連絡したかったけど、連絡できなかった。',
])
def test_one_question_on_the_unexplained_situation(memo):
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        thread, plan, q = choose(memo, tier=tier, emotion='悲しみ')
        assert q and q.prompt_private == f'「{memo[:-1].replace("ませんでした", "なかった")}」とのことですが、そのときはどんな状況でしたか？'
        bind(thread, plan, q)


@pytest.mark.parametrize('memo', [
    '後輩に声をかけられなかった。', '母に話しかけられなかった。', '父が自分から声をかけられなかった。',
    '母に相談したかったけど、父には話せなかった。', '姉に話したかったのに、会えなかった。',
    '先輩に声をかけることができなかったらどうしよう。', '先生に質問したかったけれど、できなかったの？',
    '母に相談したかったけど、できなかった。時間がなかったから。', '後輩に声をかけたかったけれど、やめた。',
    '後輩が声をかけたかったけどできなかったと言った。', '同僚に声をかける勇気が出なかった。',
])
def test_no_invention_of_a_role_or_unresolved_motive(memo):
    assert not open_experience(memo, '')
    assert not choose(memo)[2]


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium', 'skip'])
def test_reopen_missed_attempt(natural_questions, qdb, monkeypatch, tier):
    memo = '後輩に声をかけたかったけど、できなかった。'
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch,
                                     'premium' if tier == 'skip' else tier, memo, '')
    if tier != 'free':
        _question_only(dto)
        assert run(owner.get(user, parent)) == dto
        question = dto['pending_question']
        assert 'どんな状況' in question['text']
        if tier == 'skip':
            dto = run(owner.action(user, dto['thread_id'], action='skip', question_id=question['question_id'],
                                   expected_revision=dto['revision'], idempotency_key='skip'))
        else:
            dto = run(answer(owner, user, dto, '会議が始まったからです。', 'first'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == int(tier != 'free')
    assert run(owner.get(user, parent)) == dto
    text = dto['current_observation']['text']
    assert memo[:-1] in text and '不安' in text and '責任感' not in text and '後悔' not in text
    assert ('会議が始まったから' in text) == (tier in ('plus', 'premium'))


def test_answer_preserves_when_and_why():
    scene = open_experience('先生に質問するタイミングを逃した。', '')
    reason = '授業のあと、すぐに先生が教室を出た'
    assert _open_experience_response(scene, reason + 'からです。') == (
        '授業のあと、すぐに先生が教室を出たので、質問するタイミングを逃したのですね。')
    assert '先生に質問' in _open_experience_response(scene, '授業のあと、すぐに私が教室を出たからです。')
    text = _open_experience_response(scene, reason + '。')
    assert reason in text and 'ので' not in text and 'から' not in text


def test_premium_future_condition_is_not_a_second_decision(natural_questions, qdb, monkeypatch):
    memo = '同僚に食事に誘われて、断った。'
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, 'premium', memo, '')
    for index, (focus, words) in enumerate((
        ('断ったとき、何が決め手', '翌朝が早かったからです。'),
        ('今回とは違う返事', '翌日が休みなら行く。'),
        ('何を大切にしていますか', '睡眠時間を大切にしています。'),
    )):
        _question_only(dto)
        assert run(owner.get(user, parent)) == dto
        assert focus in dto['pending_question']['text']
        dto = run(answer(owner, user, dto, words, f'answer-{index}'))
        if index < 2:
            _awaiting_next(dto)
            dto = run(owner.action(user, dto['thread_id'], action='continue', expected_revision=dto['revision'],
                                   idempotency_key=f'continue-{index}'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == 3 and not dto['can_continue']
    assert run(owner.get(user, parent)) == dto
    text = dto['current_observation']['text']
    assert all(w in text for w in ('断った', '翌朝が早かった', '翌日が休みなら行く', '睡眠時間', '不安')), text
    assert not any(w in text for w in ('責任感', '行った', '早く寝た', '？'))
    event = completed_reply(memo, '')
    for uncertain in ('翌朝が早かった。', '今思えば翌朝が早かったからです。', '同僚の翌朝が早かったからです。'):
        assert not decision_step(event, [uncertain], False)


@pytest.mark.parametrize('memo,previous,current,expected', [
    ('明日の試合に出るのが楽しみ。でも、本番で間違えないか不安。', '試合のルールを確認した。', '試合のルールを見直した。',
     ('前は確認して、今回は見直した', '本番で間違えないか、少し不安', '不安は小さく')),
    ('明日の説明会が楽しみ。でも、人前でうまく話せるか心配。', '説明会の資料を見直した。', '説明会の原稿を声に出して読んだ。',
     ('前は「説明会の資料を見直した」、今回は「説明会の原稿を声に出して読んだ」', '人前でうまく話せるか、少し心配', '心配は小さく')),
])
def test_compare_distinct_preparations_only_for_the_same_occasion(memo, previous, current, expected):
    record = dict(memo=memo, memo_action=current, created_at='2026-12-15T02:00:00Z', category=['趣味'],
                  emotions=['不安', '喜び'], emotion_details=_details('strong', 'weak'))
    older = dict(record, memo=memo.replace('明日', '明後日'), memo_action=previous,
                 created_at='2026-12-14T02:00:00Z', emotion_details=_details('weak', 'strong'))
    draft = '準備の成果で不安が消え、自信がついたのですね。'
    text = receive_action_context(record, draft, [dict(original=older)])
    assert all(part in text for part in (*expected, 'とても楽しみ', '楽しみな気持ちは大きく'))
    assert all(part not in text for part in ('自信', '成果', '消え', '明後日'))
    for other in (dict(older, memo=memo), dict(older, memo_action='友人が' + previous),
                  dict(older, memo_action='別の' + previous)):
        assert receive_action_context(record, draft, [dict(original=other)]) is None
