"""Replay the recorded, fictional Premium case from the approved 9B probe."""
import json

import httpx
import pytest

from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import _active_application_owner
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


@pytest.mark.parametrize('opening', ['original', 'grounded'])
def test_premium_real_9b_first_answer_keeps_the_persons_meaning_on_reread(
        natural_questions, qdb, monkeypatch, opening):
    user, parent, _, _ = natural_questions(tier='premium', memo=MEMO)
    qdb.query("update public.emotions set category=array['生活'], emotions=array['悲しみ'], emotion_details=$2 where id=$1",
              [parent, json.dumps([dict(type='悲しみ', strength='medium')])])

    calls = []
    good_follow = 'その重さを、Emlisは小さくせずに受け止めたいです。'
    replies = RAW if opening == 'original' else (RAW[0], good_follow, *RAW[2:])

    def complete(request):
        calls.append(json.loads(request.content)['messages'])
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': replies[len(calls) - 1]}},
        ]})

    provider = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='replay-only', transport=httpx.MockTransport(complete))
    owner = _active_application_owner(monkeypatch, provider, 'paid', initial_follow=True)
    initial = run(owner.start(user, parent))
    dto = initial
    assert dto['state'] == 'AWAITING_ANSWER'
    observations = []
    ids = []
    for index, (event, written) in enumerate(zip(EVENTS, ANSWERS, strict=True), 1):
        question = dto['pending_question']
        assert question['text'] == f'「{event}」は、あなたにはどんな意味として届きましたか。'
        ids.append(question['question_id'])
        dto = run(answer(owner, user, dto, written, f'premium-real-answer-{index}'))
        observations.append(dto['current_observation']['text'])
        assert run(owner.get(user, parent)) == dto
        if index < 3:
            assert dto['can_continue'] and not dto['pending_question']
            dto = run(owner.action(user, dto['thread_id'], action='continue',
                expected_revision=dto['revision'], idempotency_key=f'premium-real-continue-{index}'))

    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == 3 and not dto['can_continue']
    assert [row['question_id'] for row in dto['timeline'] if row['kind'] == 'ANSWER'] == ids
    assert len(calls) == 4

    if opening == 'original':
        assert observations[0] == ANSWERED_FIRST
        snapshot = run(owner.store.read(user, input_id=parent))
        first_answer = [event['payload'] for event in snapshot['events']
                        if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED'][1]
        assert RAW[1].strip() in first_answer['provider_reply_text']
    else:
        assert observations[0].endswith(good_follow)
