"""The intended conversation, what the writer did, and another person's apparent state stay distinct."""
from dataclasses import replace
import json

import pytest

from cocolon_meaning_experience_engine.emlis_question import completed_reply, decision_step, hesitation_detail
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_premium_question_completion import _awaiting_next, _decision_owner
from test_emlis_question_wording import choose, bind
from test_emlis_q2_application import answer, run


MEMO = '妹に本当の気持ちを伝えたかった。'
ACTION = '言わずにいた。'
ROUNDS = [
    ('妹さんに本当の気持ちを伝えたかったけれど、言わずにいたとき、どんなことを考えていましたか？',
     '妹に心配をかけたくなかったからです。'),
    ('妹さんに心配をかけたくないと思ったのは、どんなことからですか？', '最近、妹は仕事で忙しそうだったからです。'),
    ('妹さんが仕事で忙しそうだと感じたとき、妹さんにどんなふうに過ごしてほしいと思いましたか？',
     '少しでも休んでほしかったです。')]


def start(natural_questions, qdb, monkeypatch, tier, memo=MEMO, action=ACTION):
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    assert 'code' not in qdb.query(
        "update public.emotions set memo_action=$2, category=array['人間関係'], emotions=array['不安'], emotion_details=$3 where id=$1",
        [parent, action, json.dumps([dict(type='不安', strength='medium')])])
    owner = _decision_owner(monkeypatch)
    return user, parent, owner, run(owner.start(user, parent))


@pytest.mark.parametrize('tier,finish,count,answered', [
    ('free', 'complete', 0, 0), ('plus', 'answer', 1, 1), ('plus', 'skip', 1, 0),
    ('premium', 'stop', 1, 1), ('premium', 'skip', 2, 1), ('premium', 'stop', 2, 2),
    ('premium', 'skip', 3, 2), ('premium', 'answer', 3, 3)])
def test_wish_to_speak_remains_unspoken(natural_questions, qdb, monkeypatch, tier, finish, count, answered):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, tier)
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
    assert '本当の気持ちを伝えたかった' in text and '言わずにいた' in text and '不安' in text
    assert ('心配をかけたくなかった' in text) == (answered >= 1)
    assert ('仕事で忙しそう' in text) == (answered >= 2)
    assert ('少しでも休んでほしかった' in text) == (answered == 3)
    assert all(w not in text for w in ('引き受けた', '話せた', '心配した', '仕事で忙しかった', '？'))


@pytest.mark.parametrize('words', ['分かりません。', '母に心配をかけたくなかったからです。', '妹が心配をかけたくなかったからです。',
                                    '今なら話せます。', '妹はそう言っていません。', '違います。', 'まだ話したくありません。'])
def test_does_not_confirm_another_person_or_a_withheld_answer(natural_questions, qdb, monkeypatch, words):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, 'premium')
    dto = run(answer(owner, user, dto, words, 'uncertain'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == 1 and not dto['can_continue']
    assert dto == run(owner.get(user, parent))
    assert '妹さんに心配をかけたくなかった' not in dto['current_observation']['text']


@pytest.mark.parametrize('tier', ['Q3_PLUS', 'Q3_PREMIUM'])
@pytest.mark.parametrize('memo,action,focus', [
    ('友達に謝りたかった。', '言い出せなかった。', '謝りたかったけれど、言い出せなかった'),
    ('母に相談しようか迷った。', '結局、何も言わなかった。', 'お母さんに相談しようか迷って、結局、何も言わなかった'),
    ('友人に声をかけたかった。', '声をかけずに帰った。', '声をかけずに帰ったとき、どんな思いがありましたか？'),
    ('昨日、父に進路のことを相談したかった。', '相談できなかった。', '昨日、お父さんに進路のことを相談したかった'),
    ('親友に本音を話したかったけど、話せなかった。', '', '本音を話したかったけれど、話せなかった'),
    ('家族に転職のことを話したかった。', '言い出せませんでした。', 'ご家族に転職のことを話したかったけれど、言い出せなかった'),
    ('友人に謝ろうか迷った。', '結局、決められなかった。', 'ご友人に謝ろうかどうか迷っていたとき、何が気になっていましたか？'),
    ('弟にお礼を言いたかった。', '何も言わずに帰りました。', 'お礼を言いたかったけれど、何も言わずに帰った'),
    ('娘に声をかけようか迷った。', '声をかけなかった。', '声をかけようか迷って、声をかけなかった'),
    ('息子に話したかった。', '言うのをためらった。', '言うのをためらったとき、何が気になっていましたか？'),
    ('妻に伝えたいことがあった。', '結局、黙っていました。', '伝えたいことがあったけれど、結局、黙っていた'),
    ('夫に相談したかったけれど、相談できなかった。', '', '相談したかったけれど、相談できなかった'),
    ('姉に本音を打ち明けたかった。', 'その場では言えなかった。', 'お姉さんに本音を打ち明けたかったけれど、その場では言えなかった'),
    ('部活の先輩に相談したかった。', '言い出せないまま帰った。', '部活の先輩に相談したかったけれど、言い出せないまま帰った'),
    ('同級生に謝りたかった。', 'ごめんと言えなかった。', 'ごめんと言えなかった'),
    ('先週、祖母に感謝を伝えたかった。', 'でも、伝えられなかった。', '先週、おばあさんに感謝を伝えたかったけれど、伝えられなかった'),
    ('上司に相談しようか迷った。', 'その場では決められませんでした。', '上司に相談しようかどうか迷っていたとき'),
    ('父に謝りたかった。', '謝れませんでした。', '謝れなかった'),
    ('同期に謝りたかった。', '謝らなかった。', '謝らなかった'),
    ('親に進路のことを話したかった。', '何も言えずにいた。', '進路のことを話したかったけれど、何も言えずにいた'),
    ('先生に聞きたいことがあった。', '聞けなかった。', '先生に聞きたいことがあったけれど、聞けなかった'),
    ('母に仕事のことを相談したかった。', '相談するのをためらった。', '相談するのをためらった'),
])
def test_preserve_the_unperformed_act_and_its_modality(tier, memo, action, focus):
    thread, plan, question = choose(memo, action, tier=tier, categories=('人間関係',))
    assert question and focus in question.prompt_private
    assert question.prompt_private.count('？') == 1 and '決め手' not in question.prompt_private
    assert len(question.decision.supporting_evidence_refs) == 1 + bool(action)
    bind(thread, plan, question)
    with pytest.raises(ValueError, match='emlis_question_noncanonical'):
        bind(thread, plan, replace(question, prompt_private='本当はどうしたかったですか？'))


@pytest.mark.parametrize('memo,action', [
    ('妹が母に相談したかった。', '言わずにいた。'),
    ('母に相談しようか迷った。', '父が何も言わなかった。'),
    ('母に相談しようか迷った。', '母に相談した。'),
    ('もし母に相談したかったら、黙っていたと思う。', ''),
    (MEMO, '忙しそうだったから言わずにいた。'),
    ('友人に声をかけたかった。', '励ましたくて声をかけなかった。'),
    ('友達に言いたいことがあった。', '実際に伝えた。'),
    ('昨日、父に進路のことを相談したかった。', '母に話せなかった。'),
    ('家族に転職のことを話したかった。', '「言うな」と言われました。'),
    ('友人に謝ろうか迷った。', '相談しなかった。'),
    ('弟にお礼を言いたかった。', '謝らなかった。'),
    ('祖母に感謝を伝えたかった。', '謝らなかった。'),
    ('娘に声をかけようか迷った。', '決めた。'),
    (MEMO, '言わなかったかもしれない。'),
    ('妹に本音を打ち明けたかった。', '言えなかったと聞いた。'),
    ('父に相談したかったと言われた。', '何も言わなかった。'),
])
def test_no_question_about_a_report_a_different_action_or_an_explicit_reason(memo, action):
    assert choose(memo, action, categories=('人間関係',))[2] is None
    assert completed_reply(memo, action) is None


@pytest.mark.parametrize('who,answer,appearance,question', [
    ('友人', '友人を傷つけたくなかった。', '友人が寂しそうだった。', 'ご友人を傷つけたくない'),
    ('父', '無理をさせたくなかったです。', 'その頃、父はとても疲れていそうでした。', 'お父さんに無理をさせたくない'),
    ('同僚', '迷惑をかけたくなかったんです。', '同僚は育児で大変そうでした。', '同僚に迷惑をかけたくない'),
])
def test_next_question_uses_only_the_same_person_and_situation(who, answer, appearance, question):
    event = completed_reply(f'{who}に相談したかった。', '相談できなかった。')
    assert decision_step(event, [answer], False)[1].startswith(question)
    assert 'そうだと感じたとき' in decision_step(event, [answer, appearance], False)[1]
    assert hesitation_detail(event, 'ゆっくり休んでほしかったです。', 3)['wish'] == 'ゆっくり休んでほしかった'
    for words in ['母を困らせたくなかった。', '母が無理をさせたくなかった。', '今思えば、心配をかけたくなかった。',
                  '違います。', 'まだ答えたくありません。', '無理をさせたくなかったと聞いた。']:
        assert not decision_step(event, [words], False)
    for words in ['妹は仕事で忙しそうだった。', '母がそう言っていた。', '今になって忙しそうだと思った。', '疲れたそうです。']:
        assert not decision_step(event, [answer, words], False)
    assert not hesitation_detail(event, '妹に休んでほしかった。', 3)
    assert not hesitation_detail(event, '今は休んでほしかった。', 3)


@pytest.mark.parametrize('count', [1, 2, 3])
def test_unsure_answer_preserves_only_what_has_already_been_said(natural_questions, qdb, monkeypatch, count):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, 'premium')
    for i, (_, words) in enumerate(ROUNDS[:count], 1):
        _question_only(dto)
        dto = run(answer(owner, user, dto, 'まだ分かりません。' if i == count else words, f'answer-{i}'))
        if i < count:
            _awaiting_next(dto)
            dto = run(owner.action(user, dto['thread_id'], action='continue', expected_revision=dto['revision'],
                                   idempotency_key=f'continue-{i}'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == count and not dto['can_continue']
    assert run(owner.get(user, parent)) == dto
    text = dto['current_observation']['text']
    assert '今は分からない' in text and '言わずにいた' in text and '不安' in text
    assert ('心配をかけたくなかった' in text) == (count >= 2)
    assert ('仕事で忙しそう' in text) == (count == 3)
    assert '少しでも休んでほしかった' not in text
