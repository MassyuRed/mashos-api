"""The reason for postponing a reply and the eventual choice have separate evidence."""
import pytest

from cocolon_meaning_experience_engine.observation_action_context import receive_action_context
from test_emlis_combined_answer_reception import _replay
from test_emlis_concern_and_decision_follow import _input
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import insert_past
from test_emlis_q2_application import run

TRAINING = '上司から新入社員の研修を頼まれた。予定を確認したかったので、いったん返事を保留した。'
DESK = '先輩から土曜の受付を頼まれた。家族と相談したかったので、返事を保留した。'
ACCEPT = '翌日、一度やってみたかった仕事だったので引き受けた。'
DECLINE = '翌日、先約があったので断った。'
DRAFT = '家族との時間を大切にしたいというお気持ち、弱くても確かに感じ取れる弱さの悲しみも、そのまま尊重します。'


def _input_record(memo=TRAINING, action=ACCEPT):
    return dict(memo=memo, memo_action=action, category=['仕事'], emotions=['不安'],
                emotion_details=[dict(type='不安', strength='strong')], created_at='2026-12-20T12:00:00Z')


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_shared_reason_for_waiting_does_not_explain_two_different_final_answers(
        natural_questions, qdb, monkeypatch, tier):
    for memo, current, previous, why, mood, degree, expected in (
        (TRAINING, ACCEPT, DECLINE, '予定を確認した', '不安', 'strong', '強い不安'),
        (DESK, DECLINE, ACCEPT, 'ご家族と相談した', '悲しみ', 'weak', '少し悲しい'),
    ):
        user, key = _input(natural_questions, qdb, tier, memo, current, ['仕事'], mood, degree)
        past = insert_past(qdb, user, memo, days=7)
        assert 'code' not in qdb.query('update public.emotions set memo_action=$2 where id=$1', [past, previous])
        calls = []
        owner = _replay(monkeypatch, DRAFT, calls)
        result = run(owner.start(user, key))
        assert result['state'] == 'COMPLETED' and not result['issued_count']
        text = result['current_observation']['text']
        assert why in text and '返事を保留した' in text and expected in text
        assert memo.split('を頼まれ')[0] in text
        assert not any(x in text for x in ('弱さ', '家族との時間', '相談した結果', '確認してから', '不安を抱えて'))
        if tier == 'free':
            reason, other = ('一度やってみたかった', '先約') if current == ACCEPT else ('先約があった', 'やってみた')
            assert text.index(why) < text.index('保留') < text.index('翌日') < text.index(reason)
            assert other not in text and '以前' not in text
        else:
            before, now = text[text.index('以前は'):].split('今回は')
            accepted, declined = (now, before) if current == ACCEPT else (before, now)
            assert accepted.index('一度やってみたくて') < accepted.index('翌日に引き受け')
            assert declined.index('先約があって') < declined.index('翌日に断')
            assert expected in now and expected not in before
        assert len(calls) == 1 and run(owner.get(user, key)) == result
        original = run(owner.store.read(user, input_id=key))['original']
        assert (original['memo'], original['memo_action']) == (memo, current)


def test_distinguish_today_from_the_request_date_and_keep_both_feelings():
    current = _input_record('昨日、' + DESK, DECLINE.replace('翌日', '今日'))
    current.update(emotions=['喜び', '不安'], emotion_details=[
        dict(type='喜び', strength='weak'), dict(type='不安', strength='strong')])
    text = receive_action_context(current, DRAFT, [])
    assert text.index('昨日、先輩から') < text.index('ご家族と相談したくて') < text.index('今日、断った')
    assert '少しうれしい' in text and 'とても不安な' in text and '悲しみ' not in text
    assert receive_action_context(current, text, []) is None


def test_either_field_can_describe_both_steps_without_actually_checking_a_schedule():
    later = '翌日、部下ならすぐ応じるものだと思ったので引き受けた。'
    for memo, action in [(TRAINING + later, ''), ('', TRAINING + later), (TRAINING, later)]:
        text = receive_action_context(_input_record(memo, action), DRAFT, [])
        assert '予定を確認したくて' in text
        assert '翌日に引き受けたのは、「部下ならすぐ応じるものだ」と考えたから' in text
        assert not any(x in text for x in ('確認した結果', 'その場で引き受け', '断れなかった'))


def test_do_not_supply_a_motive_or_an_outcome_that_the_writer_never_stated():
    request = '上司から出張の手配を頼まれた。返事を保留した。'
    text = receive_action_context(_input_record(request, '翌日、断ることにした。'), DRAFT, [])
    assert '返事を保留したあと、翌日に断ることにした' in text
    assert all(x not in text for x in ('予定', '相談', '先約', '断った'))
    reported = receive_action_context(_input_record(TRAINING, '翌日、引き受けると伝えた。'), DRAFT, [])
    assert '返事を保留したあと、翌日に引き受けると伝えたのですね。' in reported
    for action in ['翌日、同僚が断った。', '翌日、断ろうと思った。', '翌日、引き受けたかった。',
                   '翌日、引き受けた。訂正します。', '翌日、別の仕事を引き受けた。']:
        assert receive_action_context(_input_record(request, action), DRAFT, []) is None


def test_only_compare_the_same_request_and_pause_reason_in_unrevised_history():
    current = _input_record()
    prior = dict(_input_record(TRAINING, DECLINE), created_at='2026-12-15T12:00:00Z')
    baseline = receive_action_context(current, DRAFT, [])
    for item in [
        dict(original=prior, answers=[{}]), dict(original=prior, interpretation_corrections=[{}]),
        dict(original=prior, user_frame_feedback=[{}]), dict(original=dict(prior, category=['生活'])),
        dict(original=dict(prior, memo=TRAINING.replace('上司', '後輩'))),
        dict(original=dict(prior, memo=TRAINING.replace('研修', '説明会'))),
        dict(original=dict(prior, memo=TRAINING.replace('予定を確認', '家族と相談'))),
        dict(original=dict(prior, memo_action=DECLINE.replace('先約', '今日の予定'))),
    ]:
        assert receive_action_context(current, DRAFT, [item]) == baseline
    assert receive_action_context(current, DRAFT, [dict(original=prior)] * 2) == baseline
