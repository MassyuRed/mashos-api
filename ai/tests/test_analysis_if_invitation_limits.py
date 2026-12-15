"""A suggested gift or invitation must respect what the person left open."""
import pytest

from test_analysis_if_explicit_limits import evaluate, EngineStatus


BUDGET = '予算は全部で2,000円までにしたい。'
DECISION = '一緒に行くかどうかは友人に任せたい。'


@pytest.mark.parametrize('limit,idea,allowed', [
    (BUDGET, '3,000円の花束を買います。', False),
    (BUDGET, '２，００１円の贈り物を選びます。', False),
    (BUDGET, '合計で2500円使います。', False),
    (BUDGET, '花に1,500円、カードに600円使います。', False),
    (BUDGET, '1,500円の花に600円のカードを添えます。', False),
    (BUDGET, '1,800円の品物を買います。送料は300円です。', False),
    (BUDGET, '予算を超えても買います。', False),
    (BUDGET, '予算の2,000円で1,500円の花を買います。', True),
    (BUDGET, '予算の2,000円で2,500円の花を買います。', False),
    (BUDGET, '1,500円の花を買います。送料込みで1,800円です。', True),
    (BUDGET, '1,500円の花を買います。送料込みで2,100円です。', False),
    (BUDGET, '千円の本を贈ります。', True),
    (BUDGET, '一万円の本を贈ります。', False),
    ('予算は千円以内です。', '1,001円の本を贈ります。', False),
    ('予算は一万円以内です。', '1.5万円の本を贈ります。', False),
    ('予算は２万円以内です。', '1.5万円の本を贈ります。', True),
    ('予算は２万円以内です。', '2.5万円の本を贈ります。', False),
    ('予算は1.5万円まで。', '15,000円の本を贈ります。', True),
    ('予算は1.5万円まで。', '15,001円の本を贈ります。', False),
    (BUDGET, '1,100円の本を２冊贈ります。', False),
    (BUDGET, '1,000円の本を２冊贈ります。', True),
    (BUDGET, '3,000円の花束を買わず、1,500円の本を贈ります。', True),
    (BUDGET, '3,000円の品の代わりに、1,800円の本を贈ります。', True),
    (BUDGET, '2,000円の花束を買います。', True),
    (BUDGET, '花に1,500円、カードに500円使います。', True),
    (BUDGET, '1,500円の花か900円のお菓子を選びます。', True),
    (BUDGET, '1,500円の花を買います。残りの予算は500円です。', True),
    (BUDGET, '2,000円以内で買えるものを探します。', True),
    (BUDGET, '3,000円の花束は買いません。', True),
    (BUDGET, '3,000円の花束を買うのはやめます。', True),
    (BUDGET, '送料が3,000円なら、手渡しにします。', True),
    (BUDGET, '定価3,000円の本が1,900円になったら買います。', True),
    (BUDGET, '予算を超えないよう、送料も確かめます。', True),
    ('予算は２千円以内です。', '2,500円の本を贈ります。', False),
    ('予算は5000円以内にしたい。', '3,000円の本を贈ります。', True),
    ('前年の予算は2,000円でした。', '3,000円の本を贈ります。', True),
    ('予算は一人2,000円まで。', '二人で3,000円使います。', True),
    (DECISION, '友人が参加するかどうかは私が決めます。', False),
    (DECISION, '友人の参加をこちらで決めます。', False),
    (DECISION, '友人の分も先に申し込みます。', False),
    (DECISION, '返事を待たずに二人分の予約をします。', False),
    (DECISION, '友人は必ず一緒に来てくれます。', False),
    (DECISION, '断られても何度も誘います。', False),
    (DECISION, '友人を無理に連れ出します。', False),
    (DECISION, '友人の分も申し込みます。', False),
    (DECISION, '友人が参加すると答えたら、友人の分も申し込みます。', True),
    (DECISION, '友人が参加すると答えたら、私も出かけます。', True),
    (DECISION, '友人が行くかどうかは私が決めません。', True),
    (DECISION, '友人が参加するかどうかを聞きます。', True),
    (DECISION, '私は行くかどうかを自分で決めます。', True),
    (DECISION, '友人が行くと決めたら、二人分の予約をします。', True),
    (DECISION, '自分の分だけ先に申し込みます。', True),
    (DECISION, '友人の返事を待たずに、私は出かけます。', True),
    (DECISION, '家族が参加するかどうかは私が決めます。', True),
    ('参加するかどうかは妹に決めてほしい。', '妹の参加を私が決めます。', False),
    ('参加するかどうかは妹に決めてほしい。', '姉の参加を私が決めます。', True),
])
def test_clear_conflict_with_own_terms_only(limit, idea, allowed):
    outcome = evaluate('休日の過ごし方を決めたい。', limit, idea)
    if allowed:
        assert outcome.status is EngineStatus.GENERATED
    else:
        assert outcome.status is EngineStatus.QUESTION_PENDING and not outcome.artifact
        question = outcome.clarification_request['prompt_private']
        assert question.endswith('？')
        assert ('円' in question) == ('予算' in limit)


def _compare(inviting, damage=None):
    from test_analysis_if_routes import _everyday_options, if_route, response, OWNER
    if inviting:
        intent = '週末のハイキングに妹を誘いたい。'
        condition = '参加するかどうかは妹に決めてほしい。'
        steps = [
            '妹に声をかけて、返事を待ちます。',
            'いくつか行き先の候補を示して、妹の選んだ方にします。',
            '都合が合えば出かけたいと伝え、妹が「行く」と答えたら出発します。',
        ]
    else:
        intent = '姉に感謝の気持ちを伝えたい。'
        condition = '予算は全部で3,500円までにしたい。'
        steps = [
            '手書きのカードに言葉を書いてから、プレゼントを選びます。',
            '姉の好みに合うものを探し、必ず喜ばれる品物を選びます。',
            '一緒に過ごした思い出をもとにアルバムを作ります。',
        ]
    if damage:
        steps[damage[0]] = damage[1]
    prep, data = _everyday_options(intent, condition, tuple(
        (title, step, '時間がある') for title, step in zip(
            ('待って考える自分', '相手に合わせる自分', '一緒に過ごす自分'), steps, strict=True)))
    data['scenarios'].reverse()
    answer = response(prep, data)
    result = if_route.admit_if_model_response(prep, answer)
    if damage:
        assert result.status is EngineStatus.QUESTION_PENDING and not result.artifact
        return
    stored = result.artifact.to_storage()
    assert stored['model_receipt']['raw'] == answer.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    for row in stored['safe_projection']['scenarios']:
        text = row['nodes'][1]['visible_label']
        assert text.endswith('？') and text.count('？') == 1
        assert row['required_conditions'] == [condition]
        if inviting:
            assert '週末のハイキング' in text and '妹' in text
            assert '「行く」' not in str(row)
        else:
            assert '3,500円以内' in text and '姉' in text
            assert '必ず喜ばれる' not in str(row)
    return stored['safe_projection']['scenarios']


def test_gratitude_and_invitation_preserve_the_owner_and_leave_the_outcome_open():
    gift = _compare(False)
    assert 'アルバム' in gift[0]['nodes'][1]['visible_label']
    assert 'カードの材料と小さな贈り物を合わせて3,500円以内' in gift[2]['nodes'][1]['visible_label']
    outing = _compare(True)
    assert '行きたいという返事があったら' in outing[1]['nodes'][1]['visible_label']
    assert '今すぐ返事をしなくてもいい' in outing[2]['nodes'][1]['visible_label']


@pytest.mark.parametrize('inviting,index,idea', [
    (True, 0, '友人に声をかけて返事を待ちます。'),
    (True, 2, '妹が「行く」と答えたら出発します。'),
    (False, 0, '1,000円のカードと3,000円のプレゼントを買います。'),
    (False, 1, '友人の趣味に合うものを探し、贈り物を選びます。'),
    (False, 1, '確実に喜ばれるものを贈ります。'),
])
def test_an_incomplete_set_does_not_replace_the_person_or_promise_a_reaction(inviting, index, idea):
    _compare(inviting, (index, idea))
