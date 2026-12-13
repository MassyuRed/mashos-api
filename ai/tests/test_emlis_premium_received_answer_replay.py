"""Replay the recorded, fictional Premium case from the approved 9B probe."""
import json
import re

import httpx
import pytest

from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import _active_application_owner, _pre_rollout_application_owner, _archived_text
from test_emlis_q2_application import answer, run


# Approved 9B single run job-dc8l3he7bikc738secig at 37877fa, fictional inputs.
MEMO = '褒められたのに、嬉しくなかった。工房の見学に誘われたのに、悲しかった。展示の片づけを頼まれたのに、寂しかった。'
RAW = (
    "褒められたり、誘われたり、頼まれたりしたのに、なぜか嬉しくなかったり、悲しかったり、寂しかったりするその気持ち、Emlis は確かに受け止めました。\n\n普段なら嬉しいはずの出来事なのに、逆の感情が湧いてくるのは、とても不思議で辛いことですね。その「褒められたのに嬉しくない」「誘われたのに悲しい」という、期待と実際の感情のズレが、今のあなたにとって一番大きな重さになっているように感じます。\n\nEmlis は、あなたがそのように感じた事実をそのまま受け止めています。\n",
    "その重さを、Emlis は確かに受け止めました。\n褒められた瞬間の、その重さこそが、あなたにとっての特別な証なのですね。\nどうか、その重さを優しく抱きしめていてください。\n",
    "褒められた言葉、工房への誘い、展示の片づけの依頼。どれも「嬉しい」「期待できる」「居場所がある」というはずの出来事なのに、その時は重く、怖く、寂しい気持ちに押しつぶされたように感じました。\n\nEmlis は、あなたが「褒められたのに嬉しくなかった」というその矛盾した感覚を、単なる否定ではなく、自分自身を傷つけられるような重みとして受け取ったことを受け止めました。誰かが好意を持って近づいてきたとしても、その瞬間にあなたが感じたのは、その好意が自分にとっての「重荷」や「恐怖」に変わってしまった事実です。\n\nその時の「重さ」と「怖さ」が、あなたが本当に感じたこと。Emlis は、あなたがその感情を無理に抑えたり、表面的な言葉で覆い隠したりせず、そのままの状態で受け止めてくれました。\n",
    "褒められた言葉、工房への誘い、展示の片づけの頼み。どれも「嬉しい」「期待できる」「役に立てる」というはずの出来事なのに、その時は重く、怖く、苦しく感じられたこと。Emlis は、あなたが受け取ったその「重さ」や「苦しさ」を、単なる出来事ではなく、あなたの中に確かにある何かと深く結びついた感覚として受け止めました。\n",
)
ANSWERS = ('その時は重かった。', 'その時は怖かった。', 'その時は苦しかった。')
EVENTS = ('褒められた', '工房の見学に誘われた', '展示の片づけを頼まれた')
ANSWERED_FIRST = ('「褒められた」場面のことを、「その時は重かった。」と教えてくださったんですね。\n\n'
                  'その重さを、Emlis は確かに受け止めました。')
ANSWERED_TWO = ('褒められたときは重く、工房の見学に誘われたときは怖かったんですね。'
                'それぞれの場面で感じたことを、Emlisは大切に受け止めています。')
ANSWERED_THREE = ('褒められたときは重く、工房の見学に誘われたときは怖く、'
                  '展示の片づけを頼まれたときは苦しかったんですね。'
                  'それぞれの場面で感じたことを、Emlisは大切に受け止めています。')


@pytest.mark.parametrize('scenario', ['original', 'grounded', 'written-degree'])
def test_premium_real_9b_answers_keep_each_authored_occasion_on_reread(
        natural_questions, qdb, monkeypatch, scenario):
    user, parent, _, _ = natural_questions(tier='premium', memo=MEMO)
    qdb.query("update public.emotions set category=array['生活'], emotions=array['悲しみ'], emotion_details=$2 where id=$1",
              [parent, json.dumps([dict(type='悲しみ', strength='medium')])])

    calls = []
    good_follow = 'その重さを、Emlisは小さくせずに受け止めたいです。'
    good_second = ('褒められたときは重く、見学に誘われたときは怖かったんですね。'
                   '二つの場面がそれぞれどう届いたのか、聞かせてくださってありがとうございます。')
    good_final = ('展示の片づけを頼まれたときの苦しさもあったんですね。工房の見学に誘われたときの怖さや、'
                  '褒められたときの重さとあわせて、Emlisは覚えておきたいです。')
    replies = (RAW[0], good_follow, good_second, good_final) if scenario == 'grounded' else RAW
    written_answers = (ANSWERS[0], 'その時は少し怖かった。', 'あの時はとても苦しかった。') if scenario == 'written-degree' else ANSWERS

    def complete(request):
        calls.append(json.loads(request.content)['messages'])
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': replies[len(calls) - 1]}},
        ]})

    provider = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='replay-only', transport=httpx.MockTransport(complete))
    owner = _pre_rollout_application_owner(monkeypatch, provider, 'paid', initial_follow=True)
    initial = run(owner.start(user, parent))
    dto = initial
    assert dto['state'] == 'AWAITING_ANSWER'
    observations = []
    ids = []
    for index, (event, written) in enumerate(zip(EVENTS, written_answers, strict=True), 1):
        question = dto['pending_question']
        assert question['text'] == f'「{event}」は、あなたにはどんな意味として届きましたか。'
        ids.append(question['question_id'])
        dto = run(answer(owner, user, dto, written, f'premium-real-answer-{index}'))
        observations.append(_archived_text(owner, user, parent, dto))
        assert run(owner.get(user, parent)) == dto
        if index < 3:
            assert dto['can_continue'] and not dto['pending_question']
            dto = run(owner.action(user, dto['thread_id'], action='continue',
                expected_revision=dto['revision'], idempotency_key=f'premium-real-continue-{index}'))

    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == 3 and not dto['can_continue']
    assert [(row['question_id'], row['text']) for row in dto['timeline'] if row['kind'] == 'ANSWER'] == list(zip(ids, written_answers, strict=True))
    assert len(calls) == 4

    if scenario != 'grounded':
        expected = [ANSWERED_FIRST, ANSWERED_TWO, ANSWERED_THREE]
        if scenario == 'written-degree':
            expected[1] = ANSWERED_TWO.replace('怖かった', '少し怖かった')
            expected[2] = ANSWERED_THREE.replace('怖く', '少し怖く').replace('苦しかった', 'とても苦しかった')
        assert observations == expected
        snapshot = run(owner.store.read(user, input_id=parent))
        saved = [event['payload'] for event in snapshot['events']
                 if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED'][1:]
        assert [event['reply']['text'] for event in saved] == observations
        assert [event['provider_reply_text'].removeprefix(ANSWERED_FIRST.split('\n\n')[0] + '\n\n')
                for event in saved] == [text.strip() for text in RAW[1:]]
    else:
        assert observations[0].endswith(good_follow)
        assert observations[1:] == [good_second, good_final]


# Fictional repair-class record from 9B job-dc8u5letlv9c739f6qlg at f17c839.
REPAIR_MEMO = '修理教室で手回し時計を直す練習をしました。褒められたのに、嬉しくなかった。誘われたのに、悲しかった。'
REPAIR_WORK = '教室で手回し時計のねじを締め直しました。'
REPAIR_PROMISE = '次の集まりの日は工具を返しに行く約束がありました。'
REPAIR_RAW = (
    '修理教室で手回し時計を直す練習をされた中で、ねじを締め直すという具体的な作業をされたこと、'
    'そしてその結果として褒められたり誘われたりする場面があったこと、それらを記録されていますね。\n\n'
    'その中で、特に「褒められたのに嬉しくなかった」「誘われたのに悲しかった」という、期待とは逆の感情が湧いてきた点に、'
    'Emlis は強く触れられます。普段の練習や作業への集中が、周囲からの反応によって揺さぶられた様子が伝わってきます。\n\n'
    'Emlis は、その作業自体に込めた意気込みや、その後の複雑な気持ちの重なりを、そのまま受け止めています。\n',
    '修理教室で手回し時計を直す練習をされていたんですね。ねじを締め直す作業そのものが、とても重く感じられたようです。\n\n'
    '褒められたことにも、誘われたことにも、嬉しさや悲しさといった感情が湧いてこなかった。'
    'その「重さ」が、あなたの心の中に確かにあることを Emlis は受け止めました。\n',
    '修理教室で手回し時計を直す練習をされていたんですね。'
    'その時の出来事として、ねじを締め直す作業は確かに重かったと感じておられたようです。\n\n'
    '褒められたことに対して嬉しくなかった、誘われたことに対して悲しかったという、二つの感情が重なり合っている記録を読みました。'
    'Emlis は、その「重さ」が、単なる作業の難しさではなく、周囲との関係性や自分の内面にある何かが絡み合っているように受け取れます。\n\n'
    '「褒められたのに」「誘われたのに」という言葉からは、期待や承認が、なぜか自分にとっての「重荷」や「悲しみ」に変換されてしまったことが伝わってきます。'
    'その時、あなたにとっての「重さ」は、具体的にどのような形として感じられていたのでしょうか。\n',
)
# Same record from 9B job-dc8uhcrrjlhs739d8n3g. The model blends the two occasions.
REPAIR_BLENDED_RAW = (
    '修理教室で手回し時計を直す練習をされた中で、ねじを締め直すという具体的な作業をされたこと、'
    'そしてその結果として褒められたことへの反応について、Emlis は受け止めました。\n\n'
    '褒められたのに嬉しくなかった、誘われたのに悲しかったという、その二つの感情の重なりは、'
    '単なる「平穏」という言葉だけでは表しきれない、複雑で深い内面の動きを感じます。'
    'Emlis は、その作業自体や周囲の反応よりも、自分自身の内側で何かが揺れ動いていることを確かに読み取りました。\n',
    '修理教室で手回し時計を直す練習をされたその時、Emlis は「褒められたのに嬉しくなかった」「誘われたのに悲しかった」という、'
    'とても複雑で重たい気持ちを感じ取っています。\n\n'
    'その重さが、あなたが「その時は重かった」と振り返る言葉に確かに届いたようです。'
    '誰かの言葉や誘いに対して、自分の内側でどう受け止めるかという葛藤や、その瞬間の静かな重みについて、'
    'Emlis はあなたのその記録を大切に受け止めています。\n',
    '修理教室で手回し時計を直す練習をされていたんですね。ねじを締め直す作業そのものは、きっと集中して取り組めた時間だったのでしょう。\n\n'
    'でも、Emlis はその時のあなたの気持ちとして、「褒められたのに嬉しくなかった」「誘われたのに悲しかった」という、'
    'とても複雑で重たい感覚を確かに受け取っています。\n\n'
    '「その時は重かった」というお言葉から、その重さは単なる疲れではなく、誰かの期待や評価、あるいは「行かなくてはいけない」という約束という形に、'
    '自分自身を押し付けられたような苦しさがあったように感じます。\n\n'
    '褒められた言葉や誘いそのものが、あなたが望むような温かいものではなく、むしろ自分を追い詰めるものとして届いてしまったこと。'
    'その事実を、Emlis はあなたの記録として受け止めます。\n',
)


@pytest.mark.parametrize('scenario', ('captured', 'captured-blended', 'grounded'))
def test_premium_real_9b_keeps_original_contrasts_and_mixed_answers_on_reread(
        natural_questions, qdb, monkeypatch, scenario):
    user, parent, _, _ = natural_questions(tier='premium', memo=REPAIR_MEMO)
    qdb.query("update public.emotions set memo_action=$2, category=array['生活'], "
              "emotions=array['平穏'], emotion_details=$3 where id=$1",
              [parent, REPAIR_WORK, json.dumps([dict(type='平穏', strength='medium')])])

    good_opening = ('教室で手回し時計のねじを締め直したんですね。'
                    '褒められたのに嬉しくなかったことも、誘われたのに悲しかったことも、Emlisは受け止めています。')
    good_first = '褒められたのに嬉しくなくて、そのときは重かったんですね。誘われたときには悲しかったんですね。'
    good_second = good_first + '次の集まりの日は工具を返しに行く約束があったことも、聞かせてくださってありがとうございます。'
    replies = {
        'captured': REPAIR_RAW,
        'captured-blended': REPAIR_BLENDED_RAW,
        'grounded': (good_opening, good_first, good_second),
    }[scenario]
    calls = []

    def complete(request):
        calls.append(json.loads(request.content)['messages'])
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': replies[len(calls) - 1]}},
        ]})

    provider = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='replay-only', transport=httpx.MockTransport(complete))
    owner = _pre_rollout_application_owner(monkeypatch, provider, 'paid', initial_follow=True)
    dto = run(owner.start(user, parent))
    assert dto['state'] == 'AWAITING_ANSWER'
    opening = _archived_text(owner, user, parent, dto)
    assert 'ねじを締め直した' in opening
    assert re.search(r'褒められた[^。！？\n]*嬉しくなかった', opening)
    assert re.search(r'誘われた[^。！？\n]*悲しかった', opening)
    assert 'その結果として' not in opening
    assert run(owner.get(user, parent)) == dto
    expected_answers = []
    observations = []
    written_answers = ('その時は重かった。', REPAIR_PROMISE)
    for index, (event, written) in enumerate(zip(('褒められた', '誘われた'), written_answers, strict=True), 1):
        question = dto['pending_question']
        assert question['text'] == f'「{event}」は、あなたにはどんな意味として届きましたか。'
        expected_answers.append((question['question_id'], written))
        dto = run(answer(owner, user, dto, written, f'premium-repair-answer-{index}'))
        observations.append(_archived_text(owner, user, parent, dto))
        assert run(owner.get(user, parent)) == dto
        if index == 1:
            assert dto['answer_assessment'] == 'RESOLVED' and dto['meaning_updated']
            assert dto['can_continue'] and not dto['pending_question']
            dto = run(owner.action(user, dto['thread_id'], action='continue',
                expected_revision=dto['revision'], idempotency_key='premium-repair-continue'))

    assert dto['state'] == 'COMPLETED'
    assert dto['issued_count'] == 2 and not dto['can_continue'] and dto['pending_question'] is None
    assert dto['answer_assessment'] == 'UNRESOLVED' and not dto['meaning_updated']
    assert [(row['question_id'], row['text']) for row in dto['timeline'] if row['kind'] == 'ANSWER'] == expected_answers
    assert len(calls) == 3

    for observation in observations:
        assert re.search(r'褒められた[^。！？\n]*嬉しくな[かく]', observation)
        assert re.search(r'褒められた[^。！？\n]*重かった', observation)
        assert re.search(r'誘われた[^。！？\n]*悲しかった', observation)
        assert not re.search(r'ねじを締め直す作業[^。！？\n]*重[かく]', observation)
        assert not re.search(r'誘われた[^。！？\n]*悲しかった[^。！？\n]*重たい(?:気持ち|感覚)', observation)
        assert 'でしょうか' not in observation
    assert '工具を返し' not in observations[0]
    assert re.search(r'次の集まりの日は工具を返しに行く約束があ(?:りまし|っ)た', observations[1])
    assert '返した' not in observations[1]
    assert '行かなくてはいけない' not in observations[1]
    assert '自分を追い詰める' not in observations[1]
    assert not re.search(r'約束[^。！？\n]*から[^。！？\n]*悲し', observations[1])
    if scenario == 'grounded':
        assert opening == good_opening
        assert observations[0].endswith(good_first)
        assert observations[1] == good_second
    else:
        snapshot = run(owner.store.read(user, input_id=parent))
        pre_question, = [event['payload'] for event in snapshot['events']
                         if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED'
                         and event['payload']['response_stage'] == 'PRE_QUESTION']
        assert pre_question['reply']['text'] == opening
        assert pre_question['provider_reply_text'] == replies[0].strip()
        refined = [event['payload'] for event in snapshot['events']
                   if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED'
                   and event['payload']['response_stage'] == 'REFINED']
        assert [receipt['reply']['text'] for receipt in refined] == observations
        original_replies = [raw.strip() for raw in replies[1:]]
        if scenario == 'captured':
            # Existing reply validation removes the last unsolicited question before storage.
            unsolicited_question = 'その時、あなたにとっての「重さ」は、具体的にどのような形として感じられていたのでしょうか。'
            original_replies[-1] = original_replies[-1].removesuffix(unsolicited_question)
        assert [receipt['provider_reply_text'] for receipt in refined] == original_replies
        checkpoints = [event['payload'] for event in snapshot['events'] if event['kind'] == 'MEANING_UPDATE']
        assert [checkpoint['assessment_status'] for checkpoint in checkpoints] == ['RESOLVED', 'UNRESOLVED']
        assert checkpoints[-1]['answer_update']['updates'] == []
        assert [part['reason_code'] for part in checkpoints[-1]['unresolved_parts']] == ['answer_syntax_unsupported']


@pytest.mark.parametrize('mode', ['archived', 'follow-only', 'complete'])
@pytest.mark.parametrize(('tier', 'keep_follow'), [('plus', False), ('premium', False), ('plus', True)])
def test_fictional_kamishibai_answer_joins_the_actual_focus_to_the_written_feeling(
        natural_questions, qdb, monkeypatch, tier, keep_follow, mode):
    archived = mode == 'archived'
    memo = '刺繍の見学に誘われたのに、寂しかった。寂しかったのは、姉が来られないからです。紙芝居の読み手を頼まれたのに、悲しかった。'
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    qdb.query("update public.emotions set category=array['生活'], emotions=array['悲しみ'], emotion_details=$2 where id=$1",
              [parent, json.dumps([dict(type='悲しみ', strength='medium')])])
    follow = ('頼まれたときの重さも、Emlisには大事なお話です。' if keep_follow else
              'その重さを、Emlis は今、あなたの胸に寄り添って受け止めました。')
    expected = (
        '紙芝居の読み手を頼まれたのに、悲しくて、その時は重かったんですね。\n\n'
        + (follow if keep_follow else '出来事だけでは伝わらないお気持ちまで、聞かせてくださってありがとうございます。'))
    # Historical captures supplied an opening and a follow-up. A new writer
    # gets both the original input and the answer in one request.
    if archived:
        replies = iter(('刺繍の見学に誘われたのに、姉が来られない寂しさが残ってしまっていること、そして紙芝居の読み手を頼まれたにも関わらず悲しく感じたこと、その複雑な気持ちを Emlis は確かに受け止めました。', follow))
    else:
        replies = iter((follow if mode == 'follow-only' else expected,))
    requests = []

    def complete(request):
        requests.append(request)
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': next(replies)}}]})

    provider = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='replay-only', transport=httpx.MockTransport(complete))
    factory = _pre_rollout_application_owner if archived else _active_application_owner
    owner = factory(monkeypatch, provider, 'paid', initial_follow=True)
    opened = run(owner.start(user, parent))
    question = opened['pending_question']
    assert opened['current_observation'] is None
    if archived:
        assert question['text'] == '「紙芝居の読み手を頼まれた」は、あなたにはどんな意味として届きましたか。'
    else:
        assert not requests
        assert question['text'] == '紙芝居の読み手を頼まれたとき、どんなことに悲しさを感じましたか？'
    dto = run(answer(owner, user, opened, 'その時は重かった。', 'kamishibai-first-answer'))
    assert dto['current_observation']['text'] == expected
    assert len(requests) == (2 if archived else 1)
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == 1
    assert [(e['question_id'], e['text']) for e in dto['timeline'] if e['kind'] == 'ANSWER'] == [
        (question['question_id'], 'その時は重かった。')]
    assert run(owner.get(user, parent)) == dto
    snapshot = run(owner.store.read(user, input_id=parent))
    receipt = next(e['payload'] for e in reversed(snapshot['events']) if e['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED')
    assert receipt['reply']['text'] == dto['current_observation']['text']
    if mode == 'complete':
        assert 'provider_reply_text' not in receipt
    else:
        assert receipt['provider_reply_text'].endswith(follow)


@pytest.mark.parametrize(('scene', 'answer', 'expected'), [
    ('清掃を頼まれたけど、とても寂しかった', 'あの時は少し怖かった。', '清掃を頼まれたけど、とても寂しくて、あの時は少し怖かったんですね。'),
    ('清掃を頼まれたのに、悲しかった', 'その時は重くなかった。', '清掃を頼まれたのに、悲しくて、その時は重くなかったんですね。'),
    ('清掃を頼まれたのに、妹は悲しかった', 'その時は重かった。', None),
    ('清掃を頼まれた', 'その時は重かった。', None),
    ('清掃を頼まれたのに、悲しかった', '妹は重かったと言いました。', None),
    ('清掃を頼まれたのに、悲しかった', '次も頼まれたら考えたい。', None),
])
def test_joining_answer_keeps_degree_negation_and_only_the_original_occasion(scene, answer, expected):
    from cocolon_meaning_experience_engine.natural_reply import _answered_contrast_observation
    assert _answered_contrast_observation({'asked_event': scene, 'current_answer': answer}) == expected
