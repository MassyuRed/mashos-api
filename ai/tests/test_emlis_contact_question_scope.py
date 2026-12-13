"""A question names an interaction or an unresolved concern without guessing its cause."""
from dataclasses import replace

import pytest

from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_premium_question_completion import _awaiting_next, _decision_owner
from test_emlis_q2_application import answer, run
from test_emlis_question_wording import bind, choose


@pytest.mark.parametrize('tier', ['Q3_PLUS', 'Q3_PREMIUM'])
@pytest.mark.parametrize('memo,action,expected', [
    ('来週の発表会が気になる。', '', '「来週の発表会」について、どんなことが気になっていますか？'),
    ('同僚にお昼の当番を頼まれた。', '引き受けた。', 'お昼の当番を引き受けたとき、何が決め手になりましたか？'),
    ('昨日、上司から新しい仕事を頼まれた。', '引き受けると伝えた。', '昨日頼まれた新しい仕事を引き受けると伝えたとき、何が決め手になりましたか？'),
    ('年度末でコーラスを辞めることにした。', '', '「年度末でコーラスを辞める」と決めたのは、どんな理由からですか？'),
    ('親友からお茶会に誘われた。', '行くことにした。', 'お茶会に誘われて、行くことにしたとき、何が決め手になりましたか？'),
    ('同僚に手伝ってもらったとき、少し不安だった。', '', '同僚に手伝ってもらったとき、どんなことが少し不安でしたか？'),
    ('図書館で名前を呼ばれたとき、緊張しました。', '', '図書館で名前を呼ばれたとき、どんなことに緊張しましたか？'),
    ('先輩に話しかけられたとき、少し怖かった。', '', '先輩に話しかけられたとき、どんなことに少し怖さを感じましたか？'),
    ('友人から久しぶりに連絡が来て、少し寂しかった。', '', '友人から久しぶりに連絡が来たとき、どんなことに少し寂しさを感じましたか？'),
    ('明日の保護者会が心配。', '', '「明日の保護者会」について、どんなことが心配ですか？'),
    ('新人研修が不安です。', '', '「新人研修」について、どんなことが不安ですか？'),
    ('先輩に会場の片付けを頼まれた。', '引き受けると伝えた。', '会場の片付けを引き受けると伝えたときの決め手は何でしたか？'),
    ('次の連休は実家には帰らないことにした。', '', '「次の連休は実家には帰らない」と決めたのは、どんな理由からですか？'),
    ('今週末の懇親会は欠席することにした。', '', '「今週末の懇親会は欠席する」と決めたのは、どんな理由からですか？'),
    ('再来月から郷土史の会に入ることにしました。', '', '「再来月から郷土史の会に入る」と決めたのは、どんな理由からですか？'),
    ('来年から家計簿をつけることに決めました。', '', '「来年から家計簿をつける」と決めたのは、どんな理由からですか？'),
    ('弟から引っ越しの準備を頼まれた。', '断ることに決めた。', '引っ越しの準備を断ることに決めたのは、どうしてですか？'),
    ('高校の同級生からお祭りに誘われた。', '一緒に行くことに決めた。', 'お祭りに誘われて、一緒に行くことに決めたのは、どうしてですか？'),
    ('派遣先から採用の連絡をもらったとき、緊張した。', '', '派遣先から採用の連絡をもらったとき、どんなことに緊張しましたか？'),
])
def test_contact_is_visible_in_one_question_and_history(memo, action, tier, expected):
    thread, plan, question = choose(memo, action, tier=tier)
    assert question.prompt_private == expected and expected.count('？') == 1
    assert len(question.decision.supporting_evidence_refs) == (2 if action else 1)
    bind(thread, plan, question)
    history = replace(thread, control=replace(thread.control, capability_snapshot='Q3_FREE'))
    bind(history, plan, question)


@pytest.mark.parametrize('memo,action', [
    ('同僚に話しかけられたら、不安になるかもしれない。', ''),
    ('父が先生から名前を呼ばれたとき、緊張した。', ''),
    ('友達から連絡が来て、嬉しかった。', ''),
    ('先輩に話しかけられて、戸惑いました。', '挨拶しかしたことがなかったからです。'),
    ('新人研修で説明を間違えるのが不安です。', ''),
    ('今夜の打ち合わせが心配。', '新しい資料を渡せるかが心配です。'),
    ('母の名前を呼ばれたとき、緊張した。', ''),
    ('妹は親友にお祭りに誘われて、行くことにした。', ''),
    ('年末で姉が書道をやめることにした。', ''),
    ('来週から入部することにしたと友人から聞いた。', ''),
    ('高校の同級生から祭りに誘われたら、一緒に行くことにした。', ''),
    ('幼なじみにお花見に誘われた。', '一緒に行きたかった。'),
    ('次の連休は実家に帰らないことに決めた。', '交通費が高かったからです。'),
    ('本人が採用通知をもらったとき、少し寂しかった。', ''),
    ('弟が母に荷造りを頼まれて、引き受けた。', ''),
    ('受付で母が名前を呼ばれたとき、少し不安だった。', ''),
    ('上司から連絡が届いて、うれしかった。', ''),
])
def test_explanations_other_people_and_completed_joy_are_not_new_openings(memo, action):
    assert not choose(memo, action)[-1]


def test_original_quote_and_reaction_take_precedence_without_rewriting_old_questions(monkeypatch):
    from cocolon_meaning_experience_engine import emlis_question
    memo = '上司に「大丈夫だよ」と言われたのに、少し悲しかった。'
    # The historical route used a reception anchor with quotation marks removed.
    with monkeypatch.context() as legacy:
        class FullUtterancesOnly:
            @staticmethod
            def match(text):
                return original.fullmatch(text)
        original = emlis_question._CONVERSATION_EVENT
        legacy.setattr(emlis_question, '_CONVERSATION_EVENT', FullUtterancesOnly)
        thread, plan, former = choose(memo, emotion='悲しみ')
    assert former.prompt_private == '上司に大丈夫だよと言われたとき、ご自身の気持ちに影響したのは、どんなことですか？'
    bind(thread, plan, former)
    thread, plan, current = choose(memo, emotion='悲しみ')
    assert '「大丈夫だよ」' in current.prompt_private and '少し悲し' in current.prompt_private
    bind(thread, plan, current)
    with pytest.raises(ValueError, match='emlis_question_noncanonical'):
        bind(thread, plan, replace(current, prompt_private=current.prompt_private.replace('少し', 'とても')))


@pytest.mark.parametrize('memo,action,decision', [
    ('今度の連休は実家に帰らないことに決めた。', '', '実家に帰らないことに決めた'),
    ('年末でフルートをやめることにしました。', '', '年末でフルートをやめることにした'),
    ('親友からお花見に誘われた。', '一緒に行くことに決めた。', '一緒に行くことに決めた'),
])
def test_first_skip_keeps_the_decision_without_inventing_a_reason(
        natural_questions, qdb, monkeypatch, memo, action, decision):
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, action])
    owner = _decision_owner(monkeypatch)
    dto = run(owner.start(user, parent))
    _question_only(dto)
    assert dto == run(owner.get(user, parent))
    dto = run(owner.action(user, dto['thread_id'], action='skip', question_id=dto['pending_question']['question_id'],
                           expected_revision=dto['revision'], idempotency_key='first-skip'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == 1 and not dto['answer_saved']
    assert dto == run(owner.get(user, parent))
    text = dto['current_observation']['text']
    assert decision in text and '責任感' not in text and '？' not in text


@pytest.mark.parametrize('tier,limit', [('free', 0), ('plus', 1), ('premium', 3)])
def test_role_image_is_followed_only_after_an_answer_and_an_explicit_continue(
        natural_questions, qdb, monkeypatch, tier, limit):
    user, parent, _, _ = natural_questions(tier=tier, memo='講習会で初めて司会を頼まれたとき、少し胸が高鳴りました。')
    owner = _decision_owner(monkeypatch)
    dto = run(owner.start(user, parent))
    turns = [
        ('「司会」と聞いて、どんなことをイメージしましたか？', '参加者が質問しやすい雰囲気をつくる役だと思いました。'),
        ('「参加者が質問しやすい雰囲気をつくる役」だとしたら、ご自身はどんなふうに関わりたいですか？', 'ひとりずつ話を聞きたいです。'),
        ('「ひとりずつ話を聞きたい」というお気持ちの中で、大切にしていることは何ですか？', '全員の声を大切にしています。'),
    ]
    for n, (prompt, words) in enumerate(turns[:limit], 1):
        _question_only(dto)
        assert dto['pending_question']['text'] == prompt and dto == run(owner.get(user, parent))
        dto = run(answer(owner, user, dto, words, f'role-answer-{n}'))
        if n < limit:
            _awaiting_next(dto)
            dto = run(owner.action(user, dto['thread_id'], action='continue', expected_revision=dto['revision'],
                                   idempotency_key=f'choose-next-{n}'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == limit
    assert dto == run(owner.get(user, parent)) and not dto['can_continue']
    assert len([e for e in dto['timeline'] if e['kind'] == 'OBSERVATION']) == 1
    if limit == 3:
        text = dto['current_observation']['text']
        assert '質問しやすい雰囲気をつくる役' in text and 'ひとりずつ話を聞きたい' in text and '全員の声' in text
        assert '引き受けた' not in text


@pytest.mark.parametrize('memo,scene', [
    ('妹の手紙に返事が来たとき、悲しかった。', '妹の手紙に返事が来た'),
    ('お礼の手紙に返事が来たとき、悲しかった。', 'お礼の手紙に返事が来た'),
    ('上司のメールに返信が来て、悲しかった。', '上司のメールに返信が来た'),
    ('妹に返信が届いて、悲しかった。', '妹に返信が届いた'),
])
def test_contact_of_unproven_recipient_only_reconstructs_an_issued_question(memo, scene):
    from cocolon_meaning_experience_engine.emlis_question import identity, question_candidate

    thread, plan, question = choose(memo, emotion='悲しみ')
    assert not question
    original = next(row for row in plan.nuclei if row.source_fields == ('memo',))
    target = identity('emlis-target', thread.original.envelope.envelope_id, original.nucleus_id, 'conversation_reaction')
    _, previous = question_candidate(thread, plan, parent_request_id='question-source', respect_control=False,
                                     replay_received_target=target)
    assert previous.prompt_private == f'{scene}とき、どんなことに悲しさを感じましたか？'
    bind(thread, plan, previous)
    with pytest.raises(ValueError, match='emlis_question_noncanonical'):
        bind(thread, plan, replace(previous, prompt_private='いつお返事を受け取りましたか？'))
