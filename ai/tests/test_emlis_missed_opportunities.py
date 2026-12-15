"""Distinguish not being able to act, lacking a chance, and explicit regret."""
import pytest

from cocolon_meaning_experience_engine.emlis_question import open_experience
from cocolon_meaning_experience_engine.natural_reply import _open_experience_response
from cocolon_meaning_experience_engine.observation_action_context import receive_action_context
from test_emlis_mixed_preparations import _details
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_q2_application import answer, run
from test_emlis_question_wording import bind, choose
from test_emlis_unsaid_questions import start


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium', 'skip'])
@pytest.mark.parametrize('focus,explanation', [
    ('子どもの試合を見に行けなかった', '会議が長引いた'),
    ('同僚と話す機会がなかった', '勤務時間が違った'),
])
def test_no_assignment_of_intent_on_read(natural_questions, qdb, monkeypatch, tier, focus, explanation):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch,
                                     'premium' if tier == 'skip' else tier, focus + '。', '')
    if tier != 'free':
        _question_only(dto)
        question = dto['pending_question']
        assert focus in question['text'] and 'どんな状況' in question['text']
        assert run(owner.get(user, parent)) == dto
        if tier == 'skip':
            dto = run(owner.action(user, dto['thread_id'], action='skip', question_id=question['question_id'],
                                   expected_revision=dto['revision'], idempotency_key='skip'))
        else:
            dto = run(answer(owner, user, dto, explanation + 'からです。', 'first'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == int(tier != 'free')
    assert run(owner.get(user, parent)) == dto
    text = dto['current_observation']['text']
    assert focus in text and '不安' in text and '後悔' not in text and '責任感' not in text
    assert (explanation + 'からなのですね' in text) == (tier in ('plus', 'premium'))


@pytest.mark.parametrize('tier', ['Q3_PLUS', 'Q3_PREMIUM'])
@pytest.mark.parametrize('memo,focus,question', [
    ('母の話をもっと聞けばよかった。', 'もっと聞けばよかった', 'きっかけ'),
    ('先輩にお礼を言えばよかった。', '言えばよかった', 'きっかけ'),
    ('母の話を最後まで聞けなかった。', '聞けなかった', '状況'),
    ('母の話を最後まで聞けなかったのを後悔している。', '聞けなかったこと', '後悔しているのは'),
    ('息子の発表会に行かなかったことを後悔しています。', '行かなかったこと', '後悔しているのは'),
    ('先生に質問するタイミングを逃しました。', 'タイミングを逃した', '状況'),
    ('友達に会う時間が取れませんでした。', '時間が取れなかった', '状況'),
    ('職場で意見を言う機会がなかった。', '機会がなかった', '状況'),
    ('会議で発言できなかった。', '発言できなかった', '状況'),
])
def test_ask_about_the_reported_part_only(tier, memo, focus, question):
    thread, plan, q = choose(memo, tier=tier, emotion='悲しみ')
    assert focus in q.prompt_private and question in q.prompt_private
    bind(thread, plan, q)


@pytest.mark.parametrize('memo', [
    '姉が試合を見に行けなかった。', '娘の発表会に行かなかった。', '母は先生に質問できなかった。',
    '弟に声をかけられなかった。', '母の話を聞く時間がなかったと父が言った。',
    '先生に質問できなかったの？', '残業で友達に会えなかった。', '父と話す時間がなかった。忙しかったから。',
    '友人に会いたくなかった。', '学校で発言する機会がなかったらどうしよう。',
    '母に気持ちを伝えられなかったけど後悔していない。',
])
def test_no_assumption_about_ambiguous_voice_or_choice(memo):
    assert not open_experience(memo, '')
    assert not choose(memo)[2]


def test_no_causation_without_an_answer_and_no_missing_strength():
    scene = open_experience('母に会えなかった。', '')
    text = _open_experience_response(scene, '雨が降っていました。')
    assert '雨が降っていました' in text and 'から' not in text and '会えなかった' in text
    assert '終わりにします' in _open_experience_response(scene, '今は話したくありません。')
    regret = open_experience('母の話を最後まで聞けなかったことを後悔している。', '')
    metadata = dict(emotions=['悲しみ'], emotion_details=[dict(type='悲しみ', strength='strong')])
    text = _open_experience_response(regret, '大切な話だったからです。', original=metadata)
    assert '後悔しているのは、大切な話だったから' in text and 'とても悲しい' in text


def test_lyrics_are_not_evidence_that_the_author_is_the_singer():
    record = dict(memo='明日の発表会に出るのが楽しみ。でも、本番で間違えないか不安。',
                  memo_action='歌詞を見直した。', emotions=['喜び', '不安'], emotion_details=_details('weak', 'strong'))
    text = receive_action_context(record, '歌える自信がつきましたね。', [])
    assert '少し楽しみ' in text and 'とても不安' in text and '歌詞を見直した' in text
    assert '落ち着いて発表会を迎えられるよう' in text and '自信' not in text and '歌える' not in text


def test_declining_an_invitation_does_not_explain_the_selected_sadness():
    from types import SimpleNamespace
    from cocolon_meaning_experience_engine.emlis_question import completed_reply, decision_step
    from cocolon_meaning_experience_engine.natural_reply import premium_decision_text

    memo = '友人に食事に誘われて、断った。'
    event = completed_reply(memo, '')
    answers = ['仕事で疲れていたからです', '余裕があるときは行く', '自分の時間を大切にしています']
    prompts = [event[1]] + [decision_step(event, answers[:n], False)[1] for n in (1, 2)]
    issued = [SimpleNamespace(question_id=str(i), prompt_private=q) for i, q in enumerate(prompts)]
    replies = [SimpleNamespace(source=SimpleNamespace(question_id=str(i), answer_text_private=answer))
               for i, answer in enumerate(answers)]
    fields = dict(memo=memo, emotions=['悲しみ'], emotion_details=[dict(type='悲しみ', strength='weak')])
    thread = SimpleNamespace(original=SimpleNamespace(normalized_current_input=fields, categories=['人間関係']),
                             control=SimpleNamespace(question_control_context=SimpleNamespace(issued_questions=issued),
                                                     admitted_history=(), interpretation_corrections=(),
                                                     frame_feedback_sources=(), capability_snapshot='Q3_PREMIUM'),
                             answers=replies)
    text = premium_decision_text(None, SimpleNamespace(thread=thread))
    assert '断ったのは、仕事で疲れていたからなのですね。' in text
    assert '「余裕があるときは行く」' in text and '自分の時間を大切にしている' in text
    assert '少し悲しい' in text and '悲しかったのは' not in text
