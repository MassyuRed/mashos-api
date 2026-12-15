"""The same action can be possible on a different day or after permission."""
import pytest
from test_analysis_if_explicit_limits import evaluate, EngineStatus

WORK = '上司から休日の出勤を頼まれた。自分の予定を大切にしながら、できる範囲で協力したい。'
DAY_OFF = '土曜日は家族と過ごしたいので、仕事は入れたくない。'
ADVICE = '友人から相談されたことについて、先輩に助言を求めたい。'
PRIVACY = '友人の許可を得るまでは、相談の内容を話したくない。'


@pytest.mark.parametrize('limit,step,allowed', (
    (DAY_OFF, '土曜日の午前中だけ出勤します。', False),
    (DAY_OFF, '土曜日に自宅で仕事をします。', False),
    (DAY_OFF, '土曜は家族と過ごし、金曜に手伝います。', True),
    (DAY_OFF, '土曜に出社するのは避け、金曜日に作業します。', True),
    (DAY_OFF, '仕事を土曜日に入れます。', False),
    (DAY_OFF, '土曜日に手伝えるかどうかは、その場で決めません。', True),
    (DAY_OFF, '土曜日に出勤する人に、金曜のうちに引き継ぎます。', True),
    ('日曜は働かない。', '日曜にリモートで勤務します。', False),
    ('土曜日の午前中は働かない。', '土曜日の午後に勤務します。', True),
    ('日曜は仕事をしない。', '土曜日に仕事をします。', True),
    ('以前は土曜日に働きたくなかった。', '土曜に働きます。', True),
    (PRIVACY, '先輩に相談の内容をすべて話します。', False),
    (PRIVACY, '友人の名前を伏せて、相談内容を共有します。', False),
    (PRIVACY, '友人の許可を得てから、相談の内容を話します。', True),
    (PRIVACY, '先輩の許可を得てから、相談の内容を話します。', False),
    (PRIVACY, '友人に許可を求めて、相談の内容を伝えます。', False),
    (PRIVACY, '友人の許可を得られなくても相談内容を伝えます。', False),
    (PRIVACY, '自分の接し方だけを先輩に相談します。', True),
    (PRIVACY, '相談の内容を伝えず、一般的な接し方を尋ねます。', True),
    (PRIVACY, '相談の内容を話すかどうかを友人に確認します。', True),
    (PRIVACY, '友人の許可をもらったら相談内容を共有します。', True),
))
def test_stated_limits_apply_to_the_proposed_action(limit, step, allowed):
    result = evaluate(ADVICE if limit == PRIVACY else WORK, limit, step)
    if allowed:
        assert result.status is EngineStatus.GENERATED
    else:
        assert result.status is EngineStatus.QUESTION_PENDING and not result.artifact
        assert ('友人の許可' if limit == PRIVACY else '曜日') in result.clarification_request['prompt_private']


@pytest.mark.parametrize('wish,limit,steps,expected,absent', (
    (WORK, DAY_OFF, (
        '土曜の出勤は難しいと伝え、代わりに日曜日の朝なら対応できると提案します。',
        '土曜の出勤は断るが、緊急時の協力について聞きます。',
        '土曜日の予定を守るために、上司と時間を調整します。',
    ), ('断る', '期限', '調整'), '日曜日'),
    (ADVICE, PRIVACY, (
        '友人の許可を待ち、友人の話を聞いて信頼を深めます。',
        '相談内容には触れず、一般的な接し方を尋ねます。',
        '友人と一緒に状況を整理し、許可を得た後に先輩に相談します。',
    ), ('友人の話', '聞き方', '範囲'), '信頼を深め'),
))
def test_three_distinct_choices_keep_the_condition_without_inventing_an_offer(wish, limit, steps, expected, absent):
    from test_analysis_if_routes import _everyday_options, if_route, response, OWNER
    prepared, payload = _everyday_options(wish, limit, tuple(
        (title, step, '時間が取れる') for title, step in zip(
            ('まず聞く自分', '次に動く自分', '調整する自分'), steps, strict=True)))
    out = if_route.admit_if_model_response(prepared, response(prepared, payload))
    assert out.status is EngineStatus.GENERATED
    stored = out.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    for row, point in zip(stored['safe_projection']['scenarios'], expected, strict=True):
        assert point in row['visible_label']
        assert row['nodes'][1]['visible_label'].endswith('？')
        assert row['required_conditions'] == [limit]
        assert absent not in str(row)
