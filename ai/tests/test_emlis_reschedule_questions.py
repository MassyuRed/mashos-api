"""A different date was proposed. Neither acceptance nor the meeting follows from that proposal."""
import pytest

from cocolon_meaning_experience_engine.emlis_question import completed_reply, decision_step, reschedule_detail
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_premium_question_completion import _awaiting_next
from test_emlis_question_wording import choose, bind
from test_emlis_q2_application import answer, run
from test_emlis_unsaid_questions import start

MEMO = '友人に夕食に誘われた。'
ACTION = '別の日を提案した。'
ROUNDS = [
    ('ご友人から夕食に誘われて、別の日を提案したのはどうしてですか？', 'その日は家族と過ごす約束があったからです。'),
    ('家族との約束があったなかで、ご友人に別の日を提案しようと思ったのは、どんな気持ちからですか？',
     '久しぶりに友人と話したかったからです。'),
    ('ご友人と久しぶりに話すなら、どんな時間にしたいと思っていましたか？', '時間を気にせずゆっくり話したかったです。')]


@pytest.mark.parametrize('tier,finish,count,answered', [
    ('free', 'complete', 0, 0), ('plus', 'answer', 1, 1), ('plus', 'skip', 1, 0),
    ('premium', 'stop', 1, 1), ('premium', 'skip', 2, 1), ('premium', 'stop', 2, 2),
    ('premium', 'skip', 3, 2), ('premium', 'answer', 3, 3)])
def test_only_supplied_plans_and_wishes(natural_questions, qdb, monkeypatch, tier, finish, count, answered):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, tier, MEMO, ACTION)
    for i, (prompt, text) in enumerate(ROUNDS[:count], 1):
        _question_only(dto)
        assert dto == run(owner.get(user, parent))
        assert dto['pending_question']['text'] == prompt
        if finish == 'skip' and i == count:
            dto = run(owner.action(user, dto['thread_id'], action='skip', expected_revision=dto['revision'],
                                   question_id=dto['pending_question']['question_id'], idempotency_key=f'skip-{i}'))
            break
        dto = run(answer(owner, user, dto, text, f'answer-{i}'))
        if tier == 'premium' and i < 3:
            _awaiting_next(dto)
            action = 'stop' if i == count else 'continue'
            dto = run(owner.action(user, dto['thread_id'], action=action, expected_revision=dto['revision'],
                                   idempotency_key=f'progress-{i}'))
    assert dto['issued_count'] == count and dto['state'] == 'COMPLETED' and not dto['can_continue']
    assert dto == run(owner.get(user, parent))
    text = dto['current_observation']['text']
    assert '夕食' in text and '別の日を提案した' in text and '不安' in text
    assert ('家族と過ごす約束' in text) == (answered >= 1)
    assert ('久しぶりに' in text) == (answered >= 2)
    assert ('時間を気にせずゆっくり話したかった' in text) == (answered == 3)
    assert all(w not in text for w in ('引き受けた', '話せた', '行った', '断った', '約束した', '？'))


@pytest.mark.parametrize('number,answer_text', [
    (1, 'まだ分かりません。'), (2, '母と話したかったからです。'), (2, 'まだ分かりません。'), (3, '今は分かりません。')])
def test_stop_when_the_writer_does_not_supply_the_requested_detail(
        natural_questions, qdb, monkeypatch, number, answer_text):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, 'premium', MEMO, ACTION)
    for i, (_, text) in enumerate(ROUNDS[:number], 1):
        _question_only(dto)
        dto = run(answer(owner, user, dto, answer_text if i == number else text, f'answer-{i}'))
        if i < number:
            _awaiting_next(dto)
            dto = run(owner.action(user, dto['thread_id'], action='continue', expected_revision=dto['revision'],
                                   idempotency_key=f'progress-{i}'))
    assert dto['issued_count'] == number and dto['state'] == 'COMPLETED' and not dto['can_continue']
    assert dto == run(owner.get(user, parent))
    text = dto['current_observation']['text']
    assert '時間を気にせず' not in text
    if number < 3:
        assert 'ご友人と話したかった' not in text
    if '分かりません' in answer_text:
        assert '今は分からない' in text and '別の日を提案した' in text
        assert ('家族と過ごす約束' in text) == (number >= 2)


@pytest.mark.parametrize('tier', ['Q3_PLUS', 'Q3_PREMIUM'])
@pytest.mark.parametrize('memo,action,phrase', [
    ('友達から映画に誘われた。', '今度にしたいと伝えた。', '映画に誘われて、今度にしたいと伝えた'),
    ('弟から外食に誘われた。', '別の日なら行けると答えた。', '弟さんから外食に誘われて、別の日なら行けると答えた'),
    ('大学の友人から食事に誘われました。', '別の日を提案しました。', '食事に誘われて、別の日を提案した'),
    ('母に買い物に誘われた。', '別の時間を提案した。', 'お母さんから買い物に誘われて、別の時間を提案した'),
    ('友だちから水族館に誘われた。', '他の日を提案した。', '水族館に誘われて、他の日を提案した'),
    ('職場の同僚から飲み会に誘われた。', '別の日にしたいと伝えた。', '飲み会に誘われて、別の日にしたいと伝えた'),
    ('友人に演奏会に誘われた。', '別の日にしようと返事をした。', '演奏会に誘われて、別の日にしようと返事をした'),
    ('兄からドライブに誘われた。', '別の日なら行けると伝えました。', 'ドライブに誘われて、別の日なら行けると伝えた'),
    ('同級生からランチに誘われた。', '日を改めたいと伝えた。', 'ランチに誘われて、日を改めたいと伝えた'),
    ('妹にお茶に誘われた。', '日程の変更をお願いした。', 'お茶に誘われて、日程の変更をお願いした'),
    ('先輩に夕飯に誘われた。', '別の日にできないか聞いた。', '夕飯に誘われて、別の日にできないか聞いた'),
    ('先週、友人からハイキングに誘われた。', '別の週末を提案した。', '先週、ご友人からハイキングに誘われて、別の週末を提案した'),
    ('家族に旅行に誘われた。', '来月にしようと提案した。', '旅行に誘われて、来月にしようと提案した'),
    ('友達から夕食に誘われた。', '別の日にできるか尋ねた。', '夕食に誘われて、別の日にできるか尋ねた'),
    ('父から散歩に誘われた。', '明日にしようと提案した。', '散歩に誘われて、明日にしようと提案した'),
    ('親友からランチに誘われた。', '別の日でもいいか聞いた。', 'ランチに誘われて、別の日でもいいか聞いた'),
    (MEMO, '今回は遠慮した。', '夕食に誘われて、今回は遠慮した'),
    ('同僚に飲み会に誘われた。', '今回は見送りました。', '飲み会に誘われて、今回は見送った'),
    ('友人から今夜の食事に誘われた。', '今回は見送った。', '今夜の食事に誘われて、今回は見送った'),
    ('後輩に映画に誘われた。', '今回はやめておいた。', '映画に誘われて、今回はやめておいた'),
    ('友達に海に誘われた。', '行きたかったけど断った。', '海に行きたかったけれど、断った'),
    ('親友から食事に誘われた。', '行きたかったけれど、断った。', '食事に行きたかったけれど、断った'),
    ('同級生に同窓会に誘われた。', '参加したかったけど断りました。', '同窓会に参加したかったけれど、断った'),
    ('後輩に食事に誘われた。', '迷ったけど断った。', '食事に誘われて、迷ったけど断った'),
    ('同僚に歓迎会に誘われた。', '悩んだ末に断りました。', '歓迎会に誘われて、悩んだ末に断った'),
    ('友達からお花見に誘われた。', '少し迷ってから断った。', 'お花見に誘われて、少し迷ってから断った'),
    ('高校の友人にキャンプに誘われた。', '予定を確認してから断った。', 'キャンプに誘われて、予定を確認してから断った'),
    ('友人に買い物に誘われた。', '行きたい気持ちはあったけど、断った。', '買い物に行きたい気持ちはあったけれど、断った'),
    ('友人から映画に誘われた。', '迷った末に行くことにした。', '映画に誘われて、迷った末に行くことにした'),
])
def test_proposal_preference_or_final_decision(tier, memo, action, phrase):
    thread, plan, question = choose(memo, action, tier=tier, categories=('人間関係',))
    assert question and phrase in question.prompt_private
    assert question.prompt_private.count('？') == 1
    assert len(question.decision.supporting_evidence_refs) == 2
    bind(thread, plan, question)


@pytest.mark.parametrize('memo,action', [
    (MEMO, '別の日を提案された。'), (MEMO, '別の日を提案しようと思った。'), (MEMO, '別の日を提案する予定だ。'),
    (MEMO, '別の日を提案できなかった。'), (MEMO, '友人が別の日を提案した。'),
    (MEMO, '先約があったので、別の日を提案した。'), ('友人が妹に夕食に誘われた。', ACTION),
    ('もし友人に夕食に誘われたら、別の日を提案したい。', ''),
    ('同僚にお茶に誘われた。', '別の日にしようと言われた。'), ('姉から散歩に誘われた。', 'いつか行きたい。'),
    ('母に映画に誘われた。', '別の時間なら行けたと思う。'), ('友達から歌舞伎に誘われた。', '弟が迷った末に断った。'),
    (MEMO, '行けなくて残念だ。'), (MEMO, '迷ったけれど、結局返事ができなかった。'),
    ('友人から食事に誘われた。', '母と約束していたから断った。'), (MEMO, '別の日を提案したと聞いた。'),
    ('先輩に飲み会に誘われた。', '別の店を提案した。'), ('職場の同僚から飲み会に誘われた。', '行こうと言われた。'),
    ('父に散歩に誘われた。', 'もう出かけた。'), ('友達に本当に誘われたら、どうしよう。', ''),
])
def test_no_unstated_proposal_or_question_about_an_explained_reply(memo, action):
    assert not choose(memo, action, categories=('人間関係',))[2]
    assert completed_reply(memo, action) is None


@pytest.mark.parametrize('source,first,second,prompt', [
    ('友人', 'その日は家族と過ごす約束があったからです。', '友人と久しぶりに話したかった。', 'ご友人と久しぶりに話すなら'),
    ('兄', 'その日は授業があったからです。', '兄と話をしたかったです。', 'お兄さんと話をするなら'),
    ('同僚', 'その時間は会議の予定があったからです。', 'また同僚と食事をしたかったです。', '同僚とまた食事をするなら'),
    ('母', '部活が入っていました。', '母に会いたかった。', 'お母さんと会うなら'),
])
def test_follow_up_uses_the_inviter_and_the_wish_in_the_actual_answer(source, first, second, prompt):
    event = completed_reply(f'{source}からランチに誘われた。', '別の時間を提案した。')
    assert '別の時間' in decision_step(event, [first], False)[1]
    assert decision_step(event, [first, second], False)[1].startswith(prompt)
    assert not decision_step(event, [first, '妹と話したかった。'], False)
    assert not decision_step(event, [first, '話したかったと聞きました。'], False)
    assert not decision_step(event, ['仕事かもしれなかった。'], False)
    assert not reschedule_detail(event, 'ゆっくり過ごしたと聞きました。', 3)


def test_early_start_and_wanting_to_rest_explain_a_decline():
    from cocolon_meaning_experience_engine.emlis_question import authored_decision_reason

    words = '翌朝が早かったので、早めに休みたかったからです。'
    assert authored_decision_reason(words) == '翌朝が早かったので、早めに休みたかった'
    for action in ['断った。', '今回は遠慮した。', '行きたかったけど断った。']:
        event = completed_reply(MEMO, action)
        assert '夕食のお誘い' in decision_step(event, [words], False)[1]
        assert '誘いに応じるかどうか' in decision_step(event, [words, '翌日が休みなら行きます。'], False)[1]
        assert not decision_step(event, ['母は翌朝が早かったので、早めに休みたかったからです。'], False)
