"""Speaker corrections apply to an utterance, decision corrections to one subject."""
import pytest

from test_analysis_if_multiple_limits import options, scenario
from test_analysis_if_routes import EngineStatus, OWNER, if_route, response, source


EXCHANGE = ('「私が幕を運ぶ」と兄が言った。「幕は私が運ぶ」と兄が言い換えた。'
            '「私が幕を運ぶ」と姉も言った。「私が幕を運ぶ」と兄が繰り返した。')
CORRECTION = ('「私が星図を作る」と言ったのは私だった。'
              '訂正：「私が星図を作る」と言ったのは私ではなく姉だった。')
DECISIONS = ('私は星空上映会に参加することにした。私は投影係を断ることにした。'
             '訂正：私は星空上映会に参加しないことにした。訂正：私は投影係を引き受けることにした。'
             '再訂正：星空上映会に参加することにした。再訂正：投影係を断ることにした。')
WISH = '今は私が兄の話を聞きたい。'
LIMITS = ('兄に求められるまで助言をしない。', '兄の話を遮らない。')
STEPS = (
    ('都合を確かめる自分', '兄に今話せるかどうかを尋ねます。', ''),
    ('少し待つ自分', '兄の話が途切れたら静かに待ちます。', ''),
    ('次の機会を残す自分', '後でも話を聞くと兄に伝えます。', ''),
)


def propose(history, extra, *, heading=False):
    prepared = if_route.prepare_if_model_request(scenario(history + WISH, LIMITS))
    data = options(prepared, STEPS)
    if heading:
        data['scenarios'][1]['label'] = extra
    else:
        data['scenarios'][1]['nodes'][1]['text'] += extra
    return if_route.admit_if_model_response(prepared, response(prepared, data))


@pytest.mark.parametrize('wrong,expected', [
    ('私は星図を作ります。', 'ご自身'), ('自分が幕を運びます。', 'ご自身'), ('姉の話を聞きます。', '兄'),
    ('私は投影係を引き受けます。', '投影係を断る'), ('星空上映会に参加しません。', '星空上映会に参加する'),
    ('投影係を承諾する自分', '投影係を断る'), ('星図を作る自分', 'ご自身'),
])
def test_no_contamination_between_a_quote_another_task_and_alternating_decisions(wrong, expected):
    out = propose(EXCHANGE + CORRECTION + DECISIONS, wrong, heading=wrong.endswith('自分'))
    assert out.status is EngineStatus.QUESTION_PENDING and out.artifact is None
    assert expected in out.clarification_request['prompt_private']


@pytest.mark.parametrize('valid', [
    '私は投影係を断ります。', '星空上映会に参加します。', '展示係を引き受けます。', '星空上映会に応募しません。',
    '姉が星図を作ると言ったことを振り返ります。', '兄が幕を運ぶと言ったことを振り返ります。',
])
def test_the_final_answer_for_each_subject_still_works(valid):
    assert propose(EXCHANGE + CORRECTION + DECISIONS, valid).status is EngineStatus.GENERATED


@pytest.mark.parametrize('history,available', [
    ('「私が絵を描く」と話したのは友人だった。訂正：今の発言者は友人ではなく私だった。', True),
    ('「私が絵を描く」と話したのは私だった。訂正：今の発言者は私ではなく友人だった。', False),
    ('「私が絵を描く」と友人が言った。訂正：直前の話者は友人ではなく私です。', True),
    ('「私が絵を描く」と話したのは友人だった。訂正：今の発言者は姉ではなく私だった。', False),
    ('「私が絵を描く」と話したのは友人だった。訂正：今の発言者は私だった。再訂正：今の発言者は兄だ。', False),
    ('「私が絵を描く」と友人が言った。私も「私が絵を描く」と言った。', True),
    ('「私が絵を描く」と友人が言った。「私が絵を描く」と兄が言った。訂正：「私が絵を描く」と言ったのは私だった。', False),
    ('「私が絵を描く」と私が言った。「私が絵を描く」と兄が言った。訂正：「私が絵を描く」と言ったのは姉だった。', False),
    ('「私が絵を描く」と友人が言った。「私が絵を描く」と兄が言った。訂正：「私が絵を描く」と言ったのは兄ではなく私だった。', True),
    ('「私が絵を描く」と友人が言った。別の相談をした。訂正：今の発言者は友人ではなく私だった。', False),
])
def test_an_explained_speaker_change_requires_a_unique_target(history, available):
    expected = EngineStatus.GENERATED if available else EngineStatus.QUESTION_PENDING
    assert propose(history, '自分が絵を描きます。').status is expected


def test_a_correction_without_a_writer_cannot_cross_a_speaker_change_or_quote():
    for break_in_turn in ('友人が来た。', '「私は断る」と友人が答えた。', '兄：私は投影係を断る。'):
        history = '訂正：私は投影係を断ることにした。' + break_in_turn + '再訂正：投影係を引き受けることにした。'
        assert propose(history, '投影係を引き受けます。').status is EngineStatus.QUESTION_PENDING
        assert propose(history, '私は投影係を断ります。').status is EngineStatus.GENERATED


def test_a_guest_in_the_middle_of_repeated_speech_is_still_a_different_person():
    assert propose(EXCHANGE, '姉の話を聞きます。').status is EngineStatus.QUESTION_PENDING
    assert propose(EXCHANGE + '私は幕を運ぶ。', '幕を運びます。').status is EngineStatus.GENERATED


def test_correct_only_one_speaker_even_when_another_person_said_the_same_words():
    speech = ('「私が幕を運ぶ」と私が言った。「私が幕を運ぶ」と姉も言った。'
              '訂正：「私が幕を運ぶ」と言ったのは姉ではなく友人だった。')
    assert propose(speech, '自分が幕を運びます。').status is EngineStatus.GENERATED
    assert propose(speech, '友人の話を聞きます。').status is EngineStatus.QUESTION_PENDING


@pytest.mark.parametrize('reverse', [False, True])
def test_every_word_and_original_model_response_survive_each_selection_and_reread(reverse):
    wish = EXCHANGE + CORRECTION + DECISIONS + WISH
    prepared = if_route.prepare_if_model_request(scenario(wish, LIMITS))
    assert prepared.messages_json.count('私が幕を運ぶ') == 3
    steps = (
        ('席を譲る自分', '兄の話を遮らず、最後まで静かに聞き続ける。', '途中で口を挟まず'),
        ('時間を空ける自分', '「今話せる？」と尋ね、その後「後でも話せる」と伝える。', '後でも話を聞ける'),
        ('耳を傾ける自分', '話が途切れたときは、相手が話したいことを促すように聞き、助言はしない。', 'まだ話したいことがあるか'),
    )
    if reverse:
        steps = steps[::-1]
    data = options(prepared, steps)
    data['scenarios'][0]['unmodelled_factors'] = ['兄の過去の感情が絡み合っている可能性。']
    raw = response(prepared, data)
    out = if_route.admit_if_model_response(prepared, raw)
    assert out.status is EngineStatus.GENERATED
    stored = out.artifact.to_storage()
    assert stored['session_sources'][0]['text'] == wish and stored['model_receipt']['raw'] == raw.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    assert '席を譲る' not in stored['content_text'] and '過去の感情' not in stored['content_text']
    for row, (_, _, expected) in zip(stored['safe_projection']['scenarios'], steps, strict=True):
        step = row['nodes'][1]['visible_label']
        assert expected in step and '兄' in step and step.endswith('？') and step in stored['content_text']
        assert [edge['visible_condition_labels'] for edge in row['edges']] == [list(LIMITS), []]
        ref = row['scenario_ref']
        saved = if_route.save_route_intent(out.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-20T12:25:00+00:00').to_storage()
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved


@pytest.mark.parametrize('wrong', ['', '私が葉書を書きます。', '版画展に参加します。', '案内役を断ります。'])
def test_asking_to_be_heard_does_not_mean_the_writer_is_unaffected_by_others(wrong):
    wish = ('「私が葉書を書く」と先輩が言った。「葉書は私が書く」と先輩が言い換えた。「私が葉書を書く」と同僚も言った。'
            '先輩はもう一度「私が葉書を書く」と言った。「私が絵を描く」と話したのは友人だった。'
            '訂正：今の発言者は友人ではなく私だった。私は版画展に参加しないことにした。私は案内役を引き受けることにした。'
            '訂正：私は版画展に参加することにした。訂正：私は案内役を断ることにした。'
            '再訂正：版画展に参加しないことにした。再訂正：案内役を引き受けることにした。今は私が友人に自分の話だけ聞いてほしい。')
    limits = ('友人に助言を求めない。', '友人に判断を任せない。')
    prepared = if_route.prepare_if_model_request(scenario(wish, limits))
    steps = (
        ('希望を先に伝える自分', '友人に「私の話だけ聞いてほしい」と伝えます。自分の決めた答えを、誰かの意見に左右されないまま話します。', '聞いてほしい'),
        ('気持ちを書き出す自分', '友人に「自分の気持ちを書き出して、それを聞いてほしい」と伝えます。誰がどう言おうと、自分が選んだ道に自信を持って話します。', '書き出し'),
        ('都合を確かめる自分', '友人に「落ち着いて話せる時間があるか」と尋ね、その後「私の話だけ聞いてほしい」と伝えます。', '都合を確かめる'),
    )
    data = options(prepared, steps)
    data['scenarios'][1]['nodes'][1]['text'] += wrong
    out = if_route.admit_if_model_response(prepared, response(prepared, data))
    if wrong:
        assert out.status is EngineStatus.QUESTION_PENDING and out.artifact is None
        return
    stored = out.artifact.to_storage()
    assert '自信を持って' not in stored['content_text'] and '左右されない' not in stored['content_text']
    for row, (_, _, expected) in zip(stored['safe_projection']['scenarios'], steps, strict=True):
        text = row['nodes'][1]['visible_label']
        assert expected in text and text.endswith('？') and text in stored['content_text']
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored


@pytest.mark.parametrize('before,after,own', [
    ('姉ではなく私', '私ではなく兄', False),
    ('姉ではなく兄', '兄ではなく私', True),
    ('姉ではなく私', '友人ではなく兄', False),
])
def test_follow_up_reassignment_applies_to_the_corrected_author(before, after, own):
    history = ('「私が案内図を描く」と話したのは姉だった。'
               f'訂正：「私が案内図を描く」と話したのは{before}だった。再訂正：直前の発言者は{after}だった。')
    result = propose(history, '私が案内図を描きます。')
    if own:
        assert result.status is EngineStatus.GENERATED
    else:
        assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
        assert '案内図を描く' in result.clarification_request['prompt_private']


def test_unclear_reassignment_cannot_turn_a_shared_offer_into_a_single_listener():
    history = ('「私が旗を運ぶ」と姉が言った。「私が旗を運ぶ」と兄も言った。'
               '訂正：「私が旗を運ぶ」と言ったのは私だった。')
    pending = if_route.prepare_if_model_request(scenario(history + '次は話を聞きたい。', LIMITS))
    assert pending.status is EngineStatus.QUESTION_PENDING and pending.artifact is None
    assert '誰が話す側' in pending.clarification_request['prompt_private']
    assert propose(history, '私は旗を運びます。').status is EngineStatus.QUESTION_PENDING
    assert propose(history, '別の案も考えます。').status is EngineStatus.GENERATED


@pytest.mark.parametrize('action,allowed', [
    ('兄が話している最中、手を止めずに「後でも話せますよ」と穏やかに伝える。', False),
    ('兄が話している間に「今、時間はある？」と尋ねます。', False),
    ('兄が話している途中で声をかけます。', False),
    ('兄が何かを話そうとする前、あるいは話している最中でさえ、まずは「今、話せる時間がありますか？」と丁寧に尋ねる。', False),
    ('兄が話している間にメモを取り、後から声をかけます。', True),
    ('兄が話している最中に声をかけません。', True),
    ('兄が話し終わったら、後で続きを聞けると伝えます。', True),
])
def test_the_writers_own_timing_condition_applies_before_and_after_captioning(action, allowed):
    out = propose(EXCHANGE + CORRECTION, action)
    if allowed:
        assert out.status is EngineStatus.GENERATED
    else:
        assert out.status is EngineStatus.QUESTION_PENDING and out.artifact is None
        assert out.clarification_request['prompt_private'] == '兄が話し終わるまで、どんなふうに耳を傾けたいですか？'


@pytest.mark.parametrize('listener,issued', [
    (if_route._IF_CURRENT_LISTENER_V1, True),
    (if_route._IF_CURRENT_LISTENER, True),
    (if_route._IF_CURRENT_LISTENER_V1 + if_route._IF_WAIT_FOR_WORDS, False),
], ids=['v1', 'before-wait', 'mixed'])
def test_previous_listening_request_can_finish_with_its_own_instructions(listener, issued):
    import json
    from dataclasses import replace
    from test_analysis_if_routes import commitment

    req = scenario(EXCHANGE + CORRECTION + WISH, LIMITS)
    current = if_route.prepare_if_model_request(req)
    messages = current.messages()
    assert '話している間は口を挟みません' in messages[0]['content']
    current_listener = if_route._IF_CURRENT_LISTENER + if_route._IF_WAIT_FOR_WORDS
    assert messages[0]['content'].endswith(current_listener + if_route._IF_LISTENING)
    messages[0]['content'] = messages[0]['content'].replace(current_listener, listener)
    key = commitment([if_route.if_request_binding(req), json.loads(current.base_seed_json), messages])[7:]
    old = replace(current, request_ref='analysis-if-request:' + key, messages_json=if_route._json(messages))
    raw = response(old, options(old, STEPS))
    replay = if_route.prepare_if_model_request(req, response=raw)
    if not issued:
        # The oldest guidance was never combined with the later waiting instructions.
        assert replay.status is EngineStatus.REJECTED and replay.artifact is None
        assert 'analysis_if_model_response_unbound' in replay.reason_codes
        return
    assert replay == old
    assert if_route.admit_if_model_response(replay, raw).status is EngineStatus.GENERATED


def test_conversation_timing_without_imagining_a_promise_or_the_speakers_mood():
    wish = ('「私が旗を運ぶ」と姉が言った。「旗は私が運ぶ」と姉が言い換えた。兄も「私が旗を運ぶ」と言った。'
            '「私が旗を運ぶ」と姉が繰り返した。「私が案内図を描く」と話したのは姉だった。'
            '訂正：「私が案内図を描く」と話したのは姉ではなく私だった。再訂正：直前の発言者は私ではなく兄だった。'
            '今は私が姉の話を聞きたい。')
    limits = ('姉に求められるまで助言をしない。', '姉の話を遮らない。')
    prepared = if_route.prepare_if_model_request(scenario(wish, limits))
    steps = (
        ('今すぐ話を聞く自分', '姉に「今、少し時間ある？」と尋ね、会話を始める前に相手の余裕を確認する。', '話を聞いてもいいか'),
        ('静かに待つ自分', '姉が言葉を途切れさせた瞬間に、ただ静かにその場を待ち、続きを促さない。', '質問を重ねずに待ちます'),
        ('後日聞く自分', '姉に「今は忙しいようですね。後日、ゆっくり話を聞かせてください」と伝え、後でも話せるように約束する。', '別の日にも話を聞ける'),
    )
    data = options(prepared, steps)
    data['scenarios'][1]['frictions'] = ['姉が長々と話す場合、忍耐の時間']
    data['scenarios'][2]['frictions'] = ['後日、記憶が薄れる手間']
    data['scenarios'][2]['unmodelled_factors'] = ['姉が約束を忘れる可能性']
    raw = response(prepared, data)
    result = if_route.admit_if_model_response(prepared, raw)
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert stored['model_receipt']['raw'] == raw.raw and stored['session_sources'][0]['text'] == wish
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    for unsupported in ('長々と', '忍耐', '手間', '記憶', '忙しい', '約束', 'その場を待ち'):
        assert unsupported not in stored['content_text'] and unsupported not in str(stored['safe_projection'])
    for row, (_, _, point) in zip(stored['safe_projection']['scenarios'], steps, strict=True):
        step = row['nodes'][1]['visible_label']
        assert point in step and step in stored['content_text'] and step.endswith('？')
        assert row['edges'][0]['visible_condition_labels'] == list(limits)
