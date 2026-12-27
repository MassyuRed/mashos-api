"""The question alone must identify the unknown, including on the first screen."""

from dataclasses import replace

import pytest

from cocolon_meaning_experience_engine.contracts import GenerationRequest
from cocolon_meaning_experience_engine.emlis_question import (
    completed_reply, decision_step, legacy_question_prompt, original_meaning_plan,
    question_candidate, received_question_event, same_question_prompt, validate_question_binding,
)
from cocolon_meaning_experience_engine.emlis_thread_contracts import EmlisQuestionControlV1, EmlisThreadInputV1
from cocolon_meaning_experience_engine.emlis_thread_source import admit_emlis_thread
from cocolon_meaning_experience_engine.source_kernel import freeze_text_source
from emlis_ai_current_input_bundle import build_emlis_current_input_bundle


def choose(memo, action='', *, tier='Q3_PLUS', emotion='不安', strength='medium', categories=('仕事',)):
    raw = dict(id='question-source', created_at='2026-12-13T01:00:00Z', memo=memo,
               memo_action=action, category=list(categories), emotions=[emotion],
               emotion_details=[dict(type=emotion, strength=strength)], is_secret=False)
    request = GenerationRequest('question-source', build_emlis_current_input_bundle(raw), 'question-source')
    source = freeze_text_source(request)
    control = EmlisThreadInputV1('question-thread', source.envelope.envelope_id,
        capability_snapshot=tier, question_control_context=EmlisQuestionControlV1(
            question_limit=3 if tier == 'Q3_PREMIUM' else 1))
    thread = admit_emlis_thread(replace(request, emlis_thread=control))
    plan = original_meaning_plan(thread)
    _, question = question_candidate(thread, plan, parent_request_id=request.request_id,
        allow_affect_question=True, allow_unspecified_concern=True, allow_self_understanding=True)
    return thread, plan, question


def bind(thread, plan, question):
    control = replace(thread.control.question_control_context, pending_question=question,
        issued_count=1, issued_questions=(question,), asked_target_refs=(question.decision.target_ref,))
    bound = replace(thread, control=replace(thread.control, question_control_context=control))
    validate_question_binding(bound, plan)


@pytest.mark.parametrize('tier', ['Q3_PLUS', 'Q3_PREMIUM'])
def test_received_question_keeps_the_written_degree_and_only_accepts_the_actual_historical_target(tier):
    scene = 'ずっと楽しみにしていた撮影会に誘われた'
    thread, plan, question = choose(scene + 'のに、少し寂しかった。',
        '友達から「日曜、久しぶりにみんなで写真を撮りに行かない？」と連絡が来た。「行くよ」と返して、カレンダーに予定を入れた。',
        tier=tier, emotion='悲しみ', strength='weak', categories=('趣味', '人間関係'))
    current = scene + 'とき、どんなことに少し寂しさを感じましたか？'
    old = f'「{scene}」は、あなたにはどんな意味として届きましたか。'
    assert question.prompt_private == current
    assert received_question_event(current) == received_question_event(old) == scene
    assert same_question_prompt(old, current)
    bind(thread, plan, question)
    historical = replace(question, prompt_private=old)
    bind(thread, plan, historical)
    assert historical.prompt_private == old
    # The history reader reconstructs an owned past request under Q3_FREE.
    history = replace(thread, control=replace(thread.control, capability_snapshot='Q3_FREE',
        question_control_context=EmlisQuestionControlV1(question_limit=1)))
    bind(history, plan, historical)
    bind(history, plan, question)
    for invalid in (
        replace(historical, prompt_private=old.replace('撮影会', '同窓会')),
        replace(historical, question_id='foreign-question'),
        replace(historical, decision=replace(question.decision, supporting_evidence_refs=('foreign',))),
        replace(question, prompt_private=current.replace('少し', 'とても')),
        replace(question, prompt_private=current.replace('寂しさ', '怖さ')),
    ):
        with pytest.raises(ValueError, match='emlis_question_noncanonical'):
            bind(thread, plan, invalid)
        with pytest.raises(ValueError, match='emlis_question_noncanonical'):
            bind(history, plan, invalid)


@pytest.mark.parametrize('memo,action,expected,legacy', [
    ('温室の水やりを頼まれたとき、少し怖かった。', '',
     '温室の水やりを頼まれたとき、どんなことに少し怖さを感じましたか？',
     '「温室の水やりを頼まれた」は、あなたにはどんな意味として届きましたか。'),
    ('担当の交代を伝えられた直後、少し寂しかった。', '',
     '担当の交代を伝えられた直後、どんなことに少し寂しさを感じましたか？',
     '「担当の交代を伝えられた」は、あなたにはどんな意味として届きましたか。'),
    ('褒められたのに、嬉しくなかった。', '',
     '褒められたとき、嬉しくなかった理由に、何か心当たりはありますか？',
     '「褒められた」は、あなたにはどんな意味として届きましたか。'),
    ('今日、友人に誘われて少し戸惑いました。', '',
     '今日、友人に誘われたとき、どんなところに少し戸惑いましたか？',
     '今日、友人に誘われたとき、どんなことが心に残りましたか？'),
    ('そのとき、少し不安でした。', '新入生歓迎会で幹事を頼まれた。',
     '新入生歓迎会で幹事を頼まれたとき、どんなことが少し不安でしたか？',
     '新入生歓迎会で幹事を頼まれたとき、どんなことが心に残りましたか？'),
    ('つらかった。', '', 'お仕事でどんなことがつらかったですか？', 'なにがつらかったんですか？'),
    ('不安です。', '', 'お仕事でどんなことが不安ですか？', 'なにが不安なんですか？'),
    ('そのとき、なぜか寂しかった。', '古い写真を見た。',
     '古い写真を見たときの「なぜか寂しかった」という気持ちが生まれたきっかけに、何か心当たりはありますか？',
     '古い写真を見たときの「なぜか寂しかった」という気持ちについて、何か思い当たることはありますか？'),
    ('今日は一人で過ごすことにした。', '',
     '「今日は一人で過ごす」と決めたのは、どんな理由からですか？', 'そう決めたのは、どんな理由からですか？'),
    ('今日は洗濯した。何もできなかった。', '',
     '「何もできなかった」と感じたとき、何かできたらよかったと思うことはありましたか？',
     '「何もできなかった」は、やりたかったことには手が届かなかった、ということでしょうか。違っていたら、その意味を教えてください。'),
    ('奥の席を選びました。なぜそうしたのか、自分でもまだ分かりません。', '',
     '「奥の席を選びました」と書かれていますが、そうしたきっかけに心当たりはありますか？',
     '「奥の席を選びました」という場面で、理由として思い当たることはありますか。'),
    ('上司に「任せるよ」と言われて、少し不安でした。', '',
     '「任せるよ」と言われたとき、どんなことが少し不安でしたか？',
     '「任せるよ」という言葉を、どう受け取りましたか？'),
    ('その言葉がまだ引っかかっています。', 'コーチから「次は任せた」と言われた。',
     '「次は任せた」という言葉のどんなところが、まだ引っかかっていますか？',
     '「次は任せた」という言葉を、どう受け取りましたか？'),
    ('そのとき、なぜか引っかかりました。', '先輩から「もう大丈夫」と言われた。',
     '「もう大丈夫」という言葉のどんなところが引っかかりましたか？',
     '「もう大丈夫」という言葉を、どう受け取りましたか？'),
    ('その直後、何となく寂しかった。', '先生から「助かりました」と言われた。',
     '「助かりました」と言われた直後、「何となく寂しかった」とのことですが、きっかけに心当たりはありますか？',
     '「助かりました」という言葉を、どう受け取りましたか？'),
    ('来週の面接が不安です。', '', '「来週の面接」について、どんなことが不安ですか？', None),
    ('職場の会議で初めて進行役を頼まれたとき、胸が高鳴った。', '', '「進行役」と聞いて、どんなことをイメージしましたか？', None),
])
def test_bound_detail_in_one_polite_question(memo, action, expected, legacy):
    thread, plan, question = choose(memo, action)
    assert question.prompt_private == expected
    assert expected.count('？') == 1
    bind(thread, plan, question)
    if expected.startswith('お仕事でどんなことが'):
        previous = expected.removeprefix('お仕事で')
        bind(thread, plan, replace(question, prompt_private=previous))
        assert legacy_question_prompt(previous) == legacy
    else:
        assert legacy_question_prompt(expected) == (legacy or expected)
    if legacy:
        bind(thread, plan, replace(question, prompt_private=legacy))


def test_reason_already_given_in_the_other_field():
    _, _, question = choose('紙漉きの体験に誘われたのに、寂しかった。',
        '寂しかったのは、前に一緒に紙を漉いた姉が今月は来られないからです。')
    assert question is None


def test_follow_up_is_about_the_answered_choice_and_does_not_equate_different_conditions():
    event = completed_reply('今日は一人で過ごすことにした。', '')
    step = decision_step(event, ['仕事で疲れていたからです。', '明日も仕事のときは早く寝ます。'], False)
    assert step == ('criterion', '「明日も仕事のときは早く寝ます」という選び方で、特に大切にしていることは何ですか？')
    assert same_question_prompt(step[1], 'その選び方で、特に大切にしていることは何ですか？')
    assert not same_question_prompt(step[1], step[1].replace('早く寝ます', '遅く寝ます'))


def test_work_followup_asks_about_the_setting_without_adding_a_motive():
    event = completed_reply('上司から新人研修の資料作りを頼まれました。', '引き受けることにしました。')
    step = decision_step(event, ['頼まれたら引き受けるものだと思っていたからです。'], True)
    assert step == ('setting', '「頼まれたら引き受けるものだと思っていた」とのことですが、仕事の依頼だったことも関係していましたか？')
    assert same_question_prompt(step[1], '仕事の依頼だったことも、そう考えた理由の一つですか？')
