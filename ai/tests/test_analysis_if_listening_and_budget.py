"""Test commitments on complete simulated choices and retained user text."""
from dataclasses import replace

import pytest

from test_analysis_if_explicit_limits import evaluate
from test_analysis_if_routes import EngineStatus, OWNER, if_route, packet, request, response, source

MONEY = '予算は合計で三千五百円以内です。'
PRIVACY = '妹が話したくないことは無理に聞かない。'


@pytest.mark.parametrize('condition,action,allowed', [
    (MONEY, '3千501円の本を買います。', False),
    (MONEY, '三千500円の本を買います。', True),
    (MONEY, '三千五百一円の花束を買います。', False),
    (MONEY, '三千五百円の品物を選びます。', True),
    (MONEY, '3,000円の本を贈ります。送料は五百一円です。', False),
    (MONEY, '千七百五十一円の本を二冊贈ります。', False),
    (MONEY, '三千円の本か二千五百円の花を選びます。', True),
    (MONEY, '一万二千円の花を買わずに、三千円の本を贈ります。', True),
    (MONEY, '予算の三千五百円で三千四百円の品を買います。', True),
    ('予算は一万五千円まで。', '１万５，００１円の切符を買います。', False),
    ('予算は一万五千円まで。', '1.5万円の切符を買います。', True),
    ('合計で十五万六百四十円以内。', '150,641円使います。', False),
    ('合計で百十一円以内。', '百十一円使います。', True),
    ('予算は一人三千円まで。', '二人で五千円使います。', True),
    ('去年は全部で三千五百円まで。', '六千円の鉛筆を買います。', True),
    (PRIVACY, '同僚から詳しい事情を聞き出します。', True),
    (PRIVACY, '妹が話したくないことまで聞きます。', False),
    (PRIVACY, '嫌がっても何度も質問します。', False),
    (PRIVACY, '相手から本音を聞き出します。', False),
    (PRIVACY, '話すまで質問します。', False),
    (PRIVACY, '妹が話したくないことは聞きません。', True),
    (PRIVACY, '聞き出すのはやめて、話してくれるのを待ちます。', True),
    (PRIVACY, '妹が話したいことだけを聞きます。', True),
    (PRIVACY, '今、話してもいいかを聞きます。', True),
    (PRIVACY, '私が話したくないことも自分の中で整理します。', True),
    ('友達が話したくないことは聞き出さない。', '友人が言いたくないことも尋ねます。', False),
    ('友人が言いたくないことには触れない。', '友人が嫌がっても何度も質問します。', False),
])
def test_distinguish_clear_violations_from_alternatives(condition, action, allowed):
    result = evaluate('家族や友人と一緒に過ごしたい。', condition, action)
    if allowed:
        assert result.status is EngineStatus.GENERATED, result.reason_codes
    else:
        assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
        assert result.clarification_request['prompt_private'].endswith('？')


@pytest.mark.parametrize('joined', ['。', '、', None])
@pytest.mark.parametrize('action,clarification', [
    ('三千円の花を買います。', None),
    ('妹の参加を私が決めます。', '参加'),
    ('四千円の花を買います。', '3,500円'),
])
def test_all_constraints_are_checked_and_retained(joined, action, clarification):
    decision = '参加するかどうかは妹に決めてほしい。'
    terms = [MONEY.rstrip('。') + joined + decision] if joined else [MONEY, decision]
    req = replace(request(count=3), branch_intent=source('intent', '家族でお祝いをしたい。'),
                  constraints=tuple(source(f'limit{i}', text) for i, text in enumerate(terms)))
    prepared = if_route.prepare_if_model_request(req)
    data = packet(prepared)
    data['scenarios'][1]['nodes'][1]['text'] = action
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    if clarification:
        assert result.status is EngineStatus.QUESTION_PENDING and not result.artifact
        assert clarification in result.clarification_request['prompt_private']
    else:
        assert result.status is EngineStatus.GENERATED, result.reason_codes
        stored = result.artifact.to_storage()
        assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
        assert all(row['required_conditions'] == terms for row in stored['safe_projection']['scenarios'])


def _listening(variation=None):
    from test_analysis_if_routes import _everyday_options
    steps = [
        '妹が話をしている間は、口を挟まずに耳を傾けます。',
        '妹に今話してもいいかを確認します。',
        'いつでも話を聞きたいと伝えます。',
    ]
    if variation:
        steps[1] = variation
    prepared, data = _everyday_options('学校で悩んでいる妹の話を聞きたい。', PRIVACY, tuple(
        (title, step, '話す時間がある') for title, step in zip(
            ('じっくり聞く自分', '都合を聞く自分', 'また声をかける自分'), steps, strict=True)))
    data['scenarios'].reverse()
    reply = response(prepared, data)
    return if_route.admit_if_model_response(prepared, reply), reply.raw


def test_three_ways_of_listening_keep_the_choice_of_topic_open():
    result, raw = _listening()
    assert result.status is EngineStatus.GENERATED, result.reason_codes
    stored = result.artifact.to_storage()
    assert stored['model_receipt']['raw'] == raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    for row, choice in zip(stored['safe_projection']['scenarios'],
                           ('後からでも', '今話せるか', '耳を傾ける'), strict=True):
        assert choice in row['visible_label']
        assert row['required_conditions'] == [PRIVACY]
        idea = row['nodes'][1]['visible_label']
        assert '妹' in idea and idea.count('？') == 1 and idea.endswith('？')
        assert '分かりません' in row['nodes'][2]['visible_label']
        assert row['frictions'] and row['unmodelled_factors']


@pytest.mark.parametrize('variation', [
    '今話せるかを尋ねます。話したくないことまで聞きます。',
    '姉に今話せるかを聞きます。',
    '友人の話を聞きます。',
])
def test_no_rewording_hides_a_conflict_or_switch_of_recipient(variation):
    result, _ = _listening(variation)
    assert result.status is EngineStatus.QUESTION_PENDING and not result.artifact


@pytest.mark.parametrize('damage', [
    None,
    '母に手紙を書いて感謝を伝えます。',
    '母へ手紙を書いて感謝を伝えます。',
    '母へ、手紙を書いて感謝を伝えます。',
    '母へ、手書きのカードに言葉を書いてから、プレゼントを選びます。',
    '母と会ったときに直接感謝を伝えます。',
    '四千円の本にお礼のカードを添えて父に贈ります。',
])
def test_three_forms_of_thanks_keep_the_original_steps_amount_and_one_question(damage):
    from test_analysis_if_routes import _everyday_options
    steps = [
        ('お礼を伝える自分', '父と会った日に、直接感謝の気持ちを伝えます。', '話す機会がある'),
        ('贈り物を選ぶ自分', '三千二百円の本にお礼のカードを添えて父に贈ります。', '本が見つかる'),
        ('言葉を選ぶ自分', '父に手紙を書いてお礼を伝えます。', '時間を使える'),
    ]
    prepared, data = _everyday_options('父にお礼をしたい。', MONEY, steps)
    if damage:
        data['scenarios'][2]['nodes'][1]['text'] = damage
    reply = response(prepared, data)
    result = if_route.admit_if_model_response(prepared, reply)
    if damage:
        assert result.status is EngineStatus.QUESTION_PENDING and not result.artifact
        return
    assert result.status is EngineStatus.GENERATED, result.reason_codes
    stored = result.artifact.to_storage()
    assert stored['model_receipt']['raw'] == reply.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    rows = stored['safe_projection']['scenarios']
    for row, (_, step, _) in zip(rows, steps, strict=True):
        idea = row['nodes'][1]['visible_label']
        assert idea.startswith(step) and idea.endswith('？') and idea.count('？') == 1
        assert '自分' in idea and row['required_conditions'] == [MONEY]
        assert row['frictions'] and row['unmodelled_factors']
        assert '分かりません' in row['nodes'][2]['visible_label']
    assert '3,500円以内' in rows[1]['nodes'][1]['visible_label']


@pytest.mark.parametrize('action', [
    '母へ手紙を書いて感謝を伝えます。',
    '母へ、手書きのカードに言葉を書いてから、プレゼントを選びます。',
])
def test_wrong_recipient_fails_before_a_letter_or_card_can_be_reworded(action):
    from cocolon_meaning_experience_engine.cores.analysis.if_choice_commitments import proposal_in_context
    assert proposal_in_context(MONEY, '父に感謝を伝えたい。', action, '') is None
    assert proposal_in_context(MONEY, '母に感謝を伝えたい。', action, '') is not None
