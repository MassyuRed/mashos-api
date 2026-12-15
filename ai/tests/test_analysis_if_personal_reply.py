"""Keep the boundary the person chose when offering help."""
import pytest
from test_analysis_if_explicit_limits import evaluate, EngineStatus

SHIFT = '上司に後輩と二人で休日に出勤してほしいと頼まれた。自分は手伝いたい。'
SELF = '後輩の分まで私が返事をするのは避けたい。'
HELP = '友人から悩みを打ち明けられた。力になりたい。'
WAIT = '友人に頼まれるまでは、アドバイスをしたくない。'


@pytest.mark.parametrize('limit,step,allowed', [
    (SELF, '後輩の代わりに返事をします。', False),
    (SELF, '二人とも出勤しますと上司に伝えます。', False),
    (SELF, '後輩の分も私が返事をします。', False),
    (SELF, '後輩も一緒に出勤すると答えます。', False),
    (SELF, '後輩の代わりに私が断ります。', False),
    (SELF, '後輩の分も資料を準備します。', True),
    (SELF, '上司には、自分だけ出勤すると伝えます。', True),
    (SELF, '後輩の代わりに返事をするのは避けます。', True),
    (SELF, '後輩の分まで返事をしません。', True),
    (SELF, '後輩に自分の分は自分で答えてもらいます。', True),
    (SELF, '後輩の意見を聞きます。', True),
    (SELF, '自分の返事だけを伝えます。', True),
    (WAIT, '友人に助言します。', False),
    (WAIT, '具体的な解決策を友人に提案します。', False),
    (WAIT, '友人にアドバイスをします。', False),
    (WAIT, '友人から頼まれたら、アドバイスをします。', True),
    (WAIT, '友人から意見を聞かれたら、解決方法を提案します。', True),
    (WAIT, '友人が助言を求めたときだけ、具体的な解決策を提案します。', True),
    (WAIT, '話を聞く前に解決策を伝えます。', False),
    (WAIT, '友人に頼まれるまでは、アドバイスをしません。', True),
    (WAIT, 'どんなふうに聞いてほしいか、まず確かめます。', True),
    (WAIT, '友人にアドバイスしてもよいかを聞きます。', True),
    (WAIT, '友人が答えを決めるまで待ちます。', True),
    (WAIT, '友人に助言を求めます。', True),
    (WAIT, '頼まれなくても、アドバイスをします。', False),
    (WAIT, '先輩に頼まれたら、友人にアドバイスをします。', False),
    (WAIT, '友人に助言を求められなくても助言します。', False),
])
def test_distinguish_an_offer_from_speaking_for_someone(limit, step, allowed):
    result = evaluate(SHIFT if limit == SELF else HELP, limit, step)
    if allowed:
        assert result.status is EngineStatus.GENERATED
    else:
        assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
        assert ('後輩の返事' if limit == SELF else '助言を求められるまで') in result.clarification_request['prompt_private']


@pytest.mark.parametrize('wish,limit,steps,titles,forbidden', [
    (SHIFT, SELF, (
        '後輩が直接返事をすることを提案します。',
        '後輩に一部の仕事を任せて報告させます。',
        '後輩が対応するならそばで支えます。',
    ), ('希望だけ', 'できる仕事', '考える時間'), '報告させ'),
    (HELP, WAIT, (
        '友人のそばで話を聞きます。',
        '友人が自分で考える時間を見守ります。',
        'いつでも話しかけていいと伝えて次の機会を待ちます。',
    ), ('聞く', '一人で考える', 'また話せる'), '罪悪感'),
])
def test_three_helping_roles_keep_both_people_free_to_decide(wish, limit, steps, titles, forbidden):
    from test_analysis_if_routes import _everyday_options, if_route, response, OWNER
    prepared, packet = _everyday_options(wish, limit, tuple(
        (label, step, '時間が取れる') for label, step in zip(
            ('線を引く自分', '分ける自分', '考える自分'), steps, strict=True)))
    packet['scenarios'].reverse()
    if limit == WAIT:
        packet['scenarios'][0]['frictions'] = ['放置しているように感じる罪悪感']
    receipt = response(prepared, packet)
    result = if_route.admit_if_model_response(prepared, receipt)
    stored = result.artifact.to_storage()
    assert stored['model_receipt']['raw'] == receipt.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    for row, title in zip(stored['safe_projection']['scenarios'], reversed(titles), strict=True):
        assert row['required_conditions'] == [limit]
        assert title in row['visible_label']
        assert forbidden not in str(row)
        assert row['nodes'][1]['visible_label'].endswith('？')
