"""The home question keeps the author's exact wording for an open self-understanding focus."""
import json

import httpx
import pytest

from cocolon_meaning_experience_engine.natural_reply import (
    NaturalReply,
    QWEN_9B_NATURAL_ALIAS,
    SelfHostedNaturalReplySource,
)
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import _active_application_owner, insert_past
from test_emlis_q2_application import answer, run


FOCUS = 'どういう相手なら引き受けたくなるのか'
OPEN = f'{FOCUS}はまだ分からない。'
FORMAL_FOCUS = 'どのような場面なら友人に相談したくなるか'
FORMAL_OPEN = f'{FORMAL_FOCUS}はまだ分からない。'
CONSULT_FOCUS = 'どんな場面なら相談したくなるのか'
FIRST_PERSON_OPEN = f'私は、{CONSULT_FOCUS}、まだ分かりません。'


@pytest.mark.parametrize(('tier', 'memo', 'focus'), [
    ('plus', '頼られることが好きだと思っていました。' + OPEN, FOCUS),
    ('plus', FORMAL_OPEN, FORMAL_FOCUS),
    ('plus', OPEN + 'できる範囲を選べる相手なら引き受けたいです。', None),
    ('plus', f'友人は「{OPEN}」と言いました。', None),
    ('plus', 'どういう相手なら妹が引き受けたくなるのかはまだ分からない。', None),
    ('free', OPEN, None),
    ('plus', FIRST_PERSON_OPEN, CONSULT_FOCUS),
    ('plus', f'わたしは{CONSULT_FOCUS}はまだ分からない。', CONSULT_FOCUS),
    ('plus', f'友人は、{CONSULT_FOCUS}、まだ分かりません。', None),
    ('plus', f'友人は「{FIRST_PERSON_OPEN}」と書いていました。', None),
    ('plus', f'以前は、{CONSULT_FOCUS}、まだ分かりませんでした。', None),
    ('plus', FIRST_PERSON_OPEN + '今は時間を自分で決められる日に相談したいと分かります。', None),
    ('free', FIRST_PERSON_OPEN, None),
], ids=['everyday', 'formal', 'already-stated', 'quoted', 'other-subject', 'free',
        'first-person-with-pause', 'first-person-without-pause', 'other-person-with-pause',
        'quoted-first-person', 'past-uncertainty', 'currently-resolved', 'free-first-person'])
def test_open_self_understanding_preserves_written_focus(natural_questions, qdb, monkeypatch, tier, memo, focus):
    user, input_id, _, _ = natural_questions(tier=tier, memo=memo)
    assert 'code' not in qdb.query('update public.emotions set emotions=$2,emotion_details=$3 where id=$1',
        [input_id, ['自己理解'], json.dumps([dict(type='自己理解', strength='medium')])])
    received = ('途中で帰る時間を自分で決められる日なら、友人に相談したいです。'
                if focus in (FORMAL_FOCUS, CONSULT_FOCUS) else 'できる範囲を選べる相手なら引き受けたいです。')
    opened = (f'{focus}はまだ分からないんですね。' if focus else '書いてくださったお話を受け取りました。')
    finished = received.removesuffix('です。') + 'んですね。' if focus else opened
    seen = []

    async def provider(material):
        data = json.loads(material.material_json)
        seen.append(data)
        return NaturalReply(finished if data['current_answers'] else opened, 'synthetic-9b', material.source_prefix_ref)

    service = _active_application_owner(monkeypatch, provider, 'paid')
    initial = run(service.start(user, input_id))
    assert initial['issued_count'] == int(focus is not None)
    assert run(service.get(user, input_id)) == initial
    if focus is None:
        assert initial['current_observation']['text'] == opened
        assert initial['pending_question'] is None and len(seen) == 1
        return
    assert initial['current_observation'] is None and not seen
    question = initial['pending_question']
    assert question['text'] == f'「{focus}」について、思い当たる場面があれば聞かせてもらえますか？'
    completed = run(answer(service, user, initial, received))
    assert completed['issued_count'] == 1 and completed['pending_question'] is None
    assert completed['current_observation']['text'] == finished
    assert any(event['kind'] == 'ANSWER' and event['text'] == received for event in completed['timeline'])
    assert run(service.get(user, input_id)) == completed
    assert len(seen) == 1


_BOOK_CLUB_FOCUS = 'どんな場面なら読書会で話したくなるのか'
_BOOK_CLUB_QUESTION = f'「{_BOOK_CLUB_FOCUS}」について、思い当たる場面があれば聞かせてもらえますか？'
_BOOK_CLUB_REPORTED_WISH = '友人は、手元のしおりの話から始められるなら読書会で話したいと言いました。'
# Exactly the synthetic opening and answer captured by Render job job-dc8tg8m7bikc73dnvu40.
_BOOK_CLUB_9B_OPENING = (
    '夕方の読書会がいつも好きだとおっしゃる中、どんな場面で話したくなるかまだ分からないとのこと、'
    'Emlis もその感覚を共有します。\n'
)
_BOOK_CLUB_9B_ANSWER = (
    '夕方の読書会で、友人が「手元のしおりの話から始められるなら話したい」と言ってくれたこと、'
    'その瞬間にあなたが「どんな場面で話したくなるのか」という自分の基準が見えてきたこと、'
    'Emlis はとても大切に受け取りました。\n\n'
    '以前は「どんな場面なら」という問いに対して、まだ自分自身で答えが見つからなかったけれど、'
    '友人の言葉を通じて「手元のしおり」という具体的なきっかけがあるなら、自分も話したくなるのだと気づけたんですね。'
    'その小さな発見が、読書会という場でのあなたの気持ちに新しい光を当てたように感じます。\n\n'
    '「手元のしおり」から始まる会話、それはあなたが準備しているものや、すでに持っている想いから自然に生まれる話なのかもしれません。'
    'その具体的な「しおり」や、そこから始まるかもしれない会話のイメージについて、もう少し教えていただけますか？\n'
)


@pytest.mark.parametrize(('reported', 'wish'), [
    pytest.param(_BOOK_CLUB_REPORTED_WISH, '話したい', id='direct-topic'),
    pytest.param(_BOOK_CLUB_REPORTED_WISH.replace('話したい', '話したくない'), '話したくない', id='negative-wish'),
    pytest.param('友人は「手元のしおりの話から始められるなら、読書会で話したくないです。」と話しました。',
                 '話したくない', id='quoted-negative-wish'),
    pytest.param(f'「{_BOOK_CLUB_REPORTED_WISH}」と本に書いてありました。', None, id='quoted-report'),
    pytest.param(_BOOK_CLUB_REPORTED_WISH.replace('友人は、', '姉は、友人が'), None, id='nested-speaker'),
    pytest.param(_BOOK_CLUB_REPORTED_WISH + '今のは取り消します。', None, id='retracted-report'),
    pytest.param(_BOOK_CLUB_REPORTED_WISH.replace('と言いました', 'と言ったそうです'), None, id='hearsay'),
    pytest.param(_BOOK_CLUB_REPORTED_WISH.replace('読書会で話したい', '司会を引き受けたい'), None, id='unrelated-wish'),
])
def test_reading_club_recovery_keeps_the_same_authored_speaker(natural_questions, qdb, monkeypatch,
                                                            reported, wish):
    memo = f'夕方の読書会はいつも好きだと思っていました。私は、{_BOOK_CLUB_FOCUS}、まだ分かりません。'
    user, input_id, _, _ = natural_questions(tier='plus', memo=memo)
    assert 'code' not in qdb.query(
        'update public.emotions set category=$2,emotions=$3,emotion_details=$4 where id=$1',
        [input_id, ['生活'], ['自己理解'], json.dumps([dict(type='自己理解', strength='medium')])])
    calls = []

    async def complete(request):
        calls.append(json.loads(request.content))
        text = _BOOK_CLUB_9B_ANSWER
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': text}}]})

    provider = SelfHostedNaturalReplySource(endpoint='https://example.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='fixture-only', transport=httpx.MockTransport(complete))
    service = _active_application_owner(monkeypatch, provider, 'paid', initial_follow=True)
    initial = run(service.start(user, input_id))
    assert not calls and initial['current_observation'] is None
    assert initial['pending_question']['text'] == _BOOK_CLUB_QUESTION
    question_id = initial['pending_question']['question_id']
    finished = run(answer(service, user, initial, reported))
    assert finished['issued_count'] == 1 and finished['pending_question'] is None and not finished['can_continue']
    saved_answer, = [entry for entry in finished['timeline'] if entry['kind'] == 'ANSWER']
    assert saved_answer['question_id'] == question_id and saved_answer['text'] == reported
    assert run(service.get(user, input_id)) == finished
    assert run(answer(service, user, initial, reported))['current_observation'] == finished['current_observation']
    assert len(calls) == 1
    if wish is None:
        assert finished['state'] == 'RESPONSE_FAILED' and finished['current_observation'] is None
        return
    assert finished['state'] == 'COMPLETED'
    assert finished['current_observation']['text'] == (
        f'手元のしおりの話から始められるなら、読書会で{wish}と、ご友人が話したんですね。'
        f'{_BOOK_CLUB_FOCUS}を考える中で、そのお話もEmlisに聞かせてくださってありがとうございます。')

_LIBRARY_FOCUS = 'どんな場面なら図書館の受付を手伝いたくなるのか'
_LIBRARY_PRIOR = '町の図書館では返却台の案内を書くのは好きだ'
_LIBRARY_ANSWER = '友人は、開始前に係を二人で分けられるなら図書館の受付を手伝いたいと言いました。'
# Responses captured by Render job job-dc8u5letlv9c739f6qlg on f17c839.
_LIBRARY_OPENINGS = {
    'free': ("返却台の案内を書くのが好きだとおっしゃるんですね。"
             "その気持ち、Emlis も受け止めました。"
             "一方で、どんな場面なら受付を手伝いたくなるのかまだ分からないという点も、大切にしていることとして伝わりました。"
             "\n"),
    'plus': ("町の図書館で返却台の案内を書くのが好きだとおっしゃるのですね。"
             "\n"
             "ただ、どんな場面なら受付を手伝いたくなるのかは、まだ Emlis には分かりませんでした。"
             "\n"),
}
_LIBRARY_9B_ANSWER = ("友人の言葉から、あなたが「二人で係を分けられる」という具体的な条件を思い浮かべたことが、図書館の受付を手伝いたいという気持ちに形を与えたのですね。"
    "それまで「どんな場面なら」という漠然とした問いかけに対して、友人との協働という現実的な状況が答えとして浮かび上がってきた。"
    "Emlis は、そのように「誰と、どう関わるか」という関係性が、あなたの関心や行動のきっかけになるのだと受け取りました。"
    "\n"
    "\n"
    "友人とのそのやり取りを通じて、あなたが自分自身の関わり方をもう少し具体的に捉えられたことを、Emlis はとても嬉しく思います。"
    "\n")
_LIBRARY_RECEIVED_ANSWER = (
    '開始前に係を二人で分けられるなら、図書館の受付を手伝いたいと、ご友人が話したんですね。'
    f'{_LIBRARY_FOCUS}を考える中で、そのお話もEmlisに聞かせてくださってありがとうございます。')


@pytest.mark.parametrize('tier, report_form', [
    ('free', 'unquoted'), ('plus', 'unquoted'), ('plus', 'grounded-reply'),
    ('plus', 'direct-quotation'), ('plus', 'related-history'), ('plus', 'grounded-history'),
])
def test_library_replay_keeps_the_past_view_and_the_friend_as_speaker(
        natural_questions, qdb, monkeypatch, tier, report_form):
    memo = f'{_LIBRARY_PRIOR}と思っていました。私は、{_LIBRARY_FOCUS}、まだ分かりません。'
    user, input_id, _, _ = natural_questions(tier=tier, memo=memo)
    assert 'code' not in qdb.query(
        'update public.emotions set category=$2,emotions=$3,emotion_details=$4 where id=$1',
        [input_id, ['生活'], ['自己理解'], json.dumps([dict(type='自己理解', strength='medium')])])
    written = _LIBRARY_ANSWER
    earlier = '図書館の受付で、初めて来た人を案内できるなら手伝いたいと思っていました。'
    if report_form == 'direct-quotation':
        written = '友人は「開始前に係を二人で分けられるなら、図書館の受付を手伝いたい」と言いました。'
    elif report_form in {'related-history', 'grounded-history'}:
        insert_past(qdb, user, earlier)
    keep_existing_report = report_form == 'grounded-reply'
    received = '二人で係を分けられるならと、ご友人は話したんですね。' if keep_existing_report else _LIBRARY_RECEIVED_ANSWER
    if report_form == 'grounded-history':
        received = ('前の記録では、初めて来た人を案内できるなら受付を手伝いたいと思っていたんですね。' + received)
    drafts = iter([_LIBRARY_OPENINGS[tier] if tier == 'free' else
                   received if keep_existing_report or report_form == 'grounded-history' else _LIBRARY_9B_ANSWER])
    requests = []

    async def complete(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': next(drafts)}}]})

    provider = SelfHostedNaturalReplySource(endpoint='https://example.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='fixture-only', transport=httpx.MockTransport(complete))
    service = _active_application_owner(monkeypatch, provider, 'paid', initial_follow=True)
    opened = run(service.start(user, input_id))
    expected = (f'{_LIBRARY_PRIOR}と思っていたんですね。'
                '図書館の受付を手伝いたくなるのがどんな場面か、まだ分からないところまで、'
                'Emlisに聞かせてくださってありがとうございます。')
    assert run(service.get(user, input_id)) == opened
    if tier == 'free':
        assert opened['current_observation']['text'] == expected and len(requests) == 1
        assert opened['issued_count'] == 0 and opened['pending_question'] is None
        return

    assert not requests and opened['current_observation'] is None
    assert opened['issued_count'] == 1
    question_id = opened['pending_question']['question_id']
    finished = run(answer(service, user, opened, written))
    if report_form in {'related-history', 'grounded-history'}:
        assert earlier in requests[0]['messages'][-1]['content']
    assert finished['state'] == 'COMPLETED' and finished['pending_question'] is None
    saved_answer, = [item for item in finished['timeline'] if item['kind'] == 'ANSWER']
    assert saved_answer['question_id'] == question_id and saved_answer['text'] == written
    assert finished['current_observation']['text'] == received and len(requests) == 1
    assert run(service.get(user, input_id)) == finished
