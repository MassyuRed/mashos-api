"""The same acceptance can reflect the writer's role or their wish to try the work."""
import pytest

from cocolon_meaning_experience_engine.observation_action_context import receive_action_context
from test_emlis_combined_answer_reception import _replay
from test_emlis_concern_and_decision_follow import _input
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import insert_past
from test_emlis_q2_application import run

ROLE = '引き受けたのは、部下ならすぐ応じるものだと思ったからです。'
WISH = '引き受けたのは、一度やってみたかった仕事だったからです。'
GUIDE = '今朝、上司から工場見学の案内を頼まれて、その場で引き受けた。'
DRAFT = '部下への配慮から断れなかったのですね。その瞬間に不安が湧き上がり、重く感じられたようです。'


def _record(memo=ROLE, action=GUIDE):
    return dict(memo=memo, memo_action=action, category=['仕事'], emotions=['不安'],
                emotion_details=[dict(type='不安', strength='strong')], created_at='2026-12-20T06:00:00Z')


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_reason_is_already_known_and_not_the_cause_of_anxiety(natural_questions, qdb, monkeypatch, tier):
    for memo, other, expected in [(ROLE, WISH, '部下ならすぐ応じるものだ'), (WISH, ROLE, '一度やってみたかった')]:
        user, key = _input(natural_questions, qdb, tier, memo, GUIDE, ['仕事'], '不安', 'strong')
        prior = insert_past(qdb, user, other, days=7)
        assert 'code' not in qdb.query('update public.emotions set memo_action=$2 where id=$1',
                                       [prior, GUIDE.replace('今朝', '先週').replace('その場で', '')])
        calls = []
        owner = _replay(monkeypatch, DRAFT, calls)
        result = run(owner.start(user, key))
        assert result['state'] == 'COMPLETED' and result['issued_count'] == 0
        text = result['current_observation']['text']
        assert all(part in text for part in ['上司から', '工場見学の案内', 'その場で引き受けた', '強い不安', 'Emlis'])
        assert text.index('今朝') < text.index(expected)
        assert not any(part in text for part in ['断れ', '配慮', '責任感', '瞬間', '重く', '勇気', '先週'])
        old = '一度やってみたくて' if memo == ROLE else '部下ならすぐ応じるものだ'
        if tier == 'free':
            assert old not in text and '以前' not in text
        else:
            assert text.index('以前') < text.index(old) < text.index('今朝')
        assert run(owner.get(user, key)) == result and len(calls) == 1
        original = run(owner.store.read(user, input_id=key))['original']
        assert (original['memo'], original['memo_action']) == (memo, GUIDE)


def test_acceptance_does_not_mean_immediate_compliance_or_a_duty():
    action = '今日は上司に社内報の撮影を頼まれ、引き受けました。'
    current = _record('部下ならすぐに応じるものだと思い、引き受けました。', action)
    current.update(emotions=['悲しみ'], emotion_details=[dict(type='悲しみ', strength='weak')])
    text = receive_action_context(current, DRAFT, [])
    assert '今日、上司から社内報の撮影を頼まれたとき' in text
    assert '「部下ならすぐに応じるものだ」と考えて引き受けた' in text
    assert '少し悲しい' in text
    assert not any(p in text for p in ('その場で', 'すぐに引き受け', '義務', '不安'))
    assert receive_action_context(current, text, []) is None
    current.update(memo='一度やってみたかった仕事なので、引き受けました。',
                   emotions=['喜び'], emotion_details=[dict(type='喜び', strength='strong')])
    text = receive_action_context(current, DRAFT, [])
    assert '一度やってみたかった' in text and '大きな喜び' in text and '部下' not in text


def test_only_matching_unrevised_history_can_supply_a_comparison():
    current = _record()
    past = dict(_record(WISH), created_at='2026-12-10T00:00:00Z')
    baseline = receive_action_context(current, DRAFT, [])
    for prior in [
        dict(original=past, answers=[{}]), dict(original=past, interpretation_corrections=[{}]),
        dict(original=past, user_frame_feedback=[{}]), dict(original=dict(past, category=['生活'])),
        dict(original=dict(past, created_at=current['created_at'])),
        dict(original=dict(past, memo_action=GUIDE.replace('上司', '部下'))),
        dict(original=dict(past, memo_action=GUIDE.replace('工場見学', '美術館'))),
    ]:
        assert receive_action_context(current, DRAFT, [prior]) == baseline
    assert receive_action_context(current, DRAFT, [dict(original=past)] * 2) == baseline


def test_no_reason_is_inferred_from_quotes_hypotheticals_or_other_people():
    for record in [
        _record('先輩が' + ROLE), _record('「' + WISH + '」と同僚が話した。'),
        _record(ROLE.replace('からです', 'からではありません')),
        _record('部下ならすぐ応じるものだと思った。'), _record(WISH + 'というのは言い過ぎだ。'),
        _record(action=GUIDE.replace('その場で', '同僚が')),
        _record(action=GUIDE.replace('引き受けた', '引き受けたかった')),
        _record(action=GUIDE.replace('引き受けた', '引き受けなかった')),
        _record(action=GUIDE.replace('案内', '案内と受付')),
        dict(_record(), emotion_details=[]), dict(_record(), emotions=['自己理解']),
    ]:
        assert receive_action_context(record, DRAFT, []) is None, record
