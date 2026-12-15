import pytest
from test_analysis_if_routes import _everyday_options, if_route, response, OWNER, EngineStatus

INVITATION = '友人から食事に誘われたので、予定を確かめてから返事をしたい。'
REPLY = 'その場で行くかどうかは決めたくない。'
MEETING = '仕事で気づいたことを会議で伝えたい。'
NAME = '同僚の名前は出したくない。'

def evaluate(wish, limit, action):
    prepared, value = _everyday_options(wish, limit, (
        ('事情を順に整理する自分', '気づいたことを一つずつ書き出します。', 'メモが手元にある'),
        ('状況を確かめる自分', action, '準備の時間がある'),
        ('希望を先に伝える自分', '自分がどうしたいかを先に話します。', '話す時間を作れる')))
    return if_route.admit_if_model_response(prepared, response(prepared, value))

CASES = [
    (INVITATION, REPLY, 'その場で行くと返事をします。', False),
    (INVITATION, REPLY, '予定を確認する前に、行けると伝えます。', False),
    (INVITATION, REPLY, 'すぐに断ります。', False),
    (INVITATION, REPLY, 'その場で行くかどうかを決めます。', False),
    (INVITATION, REPLY, 'その場で返事をするのは避けます。', True),
    (INVITATION, REPLY, 'まずは誘ってくれたお礼だけ伝えます。', True),
    (INVITATION, REPLY, 'その場で予定を確認して、後で連絡します。', True),
    (INVITATION, REPLY, '友人にいつまでに返事が必要かを聞きます。', True),
    (INVITATION, REPLY, 'その場で行くかどうかを決めず、後で返事をします。', True),
    (MEETING, NAME, '会議で同僚の名前を出してから説明します。', False),
    (MEETING, NAME, '同僚の名前を挙げます。', False),
    (MEETING, NAME, 'その人の名前を明かします。', False),
    (MEETING, NAME, '同僚の実名を資料に書きます。', False),
    (MEETING, NAME, '同僚の名前は出さず、起きたことだけを共有します。', True),
    (MEETING, NAME, '同僚の名前を挙げるのは避けます。', True),
    (MEETING, NAME, '自分の名前を資料に書きます。', True),
    (MEETING, NAME, '同僚の名前を伝えない形で、確認した点を話します。', True),
    (INVITATION, REPLY, 'その場で「参加します」と答えます。', False),
    (INVITATION, REPLY, 'その場ですぐに決める必要はありません。', True),
    (MEETING, '同僚の名前は出さないでほしい。', '同僚の名前を出す。', False),
    (MEETING, NAME, '上司の名前を伝えます。', True),
    (MEETING, NAME, '同僚の名前を出すのはやめます。', True),
]


@pytest.mark.parametrize('wish,limit,action,allowed', CASES)
def test_explicit_limit_survives_a_different_wording(wish, limit, action, allowed):
    out = evaluate(wish, limit, action)
    if allowed:
        assert out.status is EngineStatus.GENERATED
        stored = out.artifact.to_storage()
        assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    else:
        assert out.status is EngineStatus.QUESTION_PENDING and out.artifact is None
        prompt = out.clarification_request['prompt_private']
        assert ('返事' if wish == INVITATION else '名前を出さず') in prompt
        assert prompt.endswith('？')


def _meeting_or_invitation(meeting):
    if meeting:
        return _everyday_options('作業で気づいたことを打ち合わせで共有したい。', '先輩の名前を出したくない。', (
            ('事実を伝える自分', '事実だけに絞って話し、名前を伏せます。', '確かめたことを伝えられる'),
            ('流れを話す自分', '担当者のミスに触れるのを避け、全体の不具合として話します。', '時間がある'),
            ('提案する自分', '次にどうしたらいいかを提案します。', '対応できる')))
    return _everyday_options('友達に誘われたので、予定を見てから返事をしたい。', REPLY, (
        ('誘いを覚えておく自分', '後で連絡すると伝え、メモを残します。', '後で返事ができる'),
        ('考え直す自分', '少し時間をもらい、後で考え直します。', '時間がある'),
        ('早めに確かめる自分', '予定を確認して早めに連絡します。', '予定を確かめられる')))


@pytest.mark.parametrize('meeting,words', [
    (False, ('返事を忘れない', '考える時間を取る', '予定が分かり次第')),
    (True, ('確かめたことを話す', '仕事の流れ', '次にできること')),
])
def test_three_actions_are_grounded_independently_of_generated_headings(meeting, words):
    prepared, value = _meeting_or_invitation(meeting)
    value['scenarios'].reverse()
    receipt = response(prepared, value)
    result = if_route.admit_if_model_response(prepared, receipt)
    stored = result.artifact.to_storage()
    assert stored['model_receipt']['raw'] == receipt.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    rows = stored['safe_projection']['scenarios']
    for row, word in zip(rows, reversed(words), strict=True):
        assert word in row['visible_label']
        assert row['nodes'][1]['visible_label'].endswith('？')
        assert row['required_conditions'] == [prepared.request.constraints[0].text]
        if meeting:
            assert '先輩の名前は出さず' in row['nodes'][1]['visible_label']
    assert 'ミス' not in str(rows) and '不具合' not in str(rows)


@pytest.mark.parametrize('meeting,bad', [
    (False, 'その場で行くと伝えます。後で連絡するためにメモします。'),
    (True, '先輩の名前を挙げます。資料では事実だけを伝え、名前を伏せます。'),
    (True, '個人の責任を避けて、全体の不具合に書き換えます。'),
])
def test_never_clean_up_a_proposal_to_erase_an_explicit_violation(meeting, bad):
    prepared, value = _meeting_or_invitation(meeting)
    value['scenarios'][0]['nodes'][1]['text'] = bad
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
