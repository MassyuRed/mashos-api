"""One person's two replies must survive separate reasons, a correction, and re-reading."""
import pytest

from cocolon_meaning_experience_engine.observation_action_context import (
    paired_work_body, paired_work_replies, receive_action_context,
)
from test_emlis_combined_answer_reception import _replay
from test_emlis_concern_and_decision_follow import _input
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import insert_past
from test_emlis_q2_application import run


MEETING = '上司から会議の進行と議事録の作成を頼まれた。'
REASONS = '私は一度やってみたかったので会議の進行を引き受けた。時間が足りなかったので議事録の作成は断った。'
DESK = '先輩から研修の受付と資料の印刷を頼まれた。'
BOTH = '私は研修の受付を引き受けた。資料の印刷も引き受けた。'
EDIT = '訂正、資料の印刷は先約があったので断った。'
DRAFT = '責任感から、両方とも断れなかったのですね。その慎重さが周りの人にも安心感を与えています。'


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_two_replies_read_back_with_their_own_reasons_and_current_feeling(natural_questions, qdb, monkeypatch, tier):
    for memo, action, old, previous, label, strength, expected, yes, no in (
        (MEETING, REASONS, MEETING, '私は会議の進行を断った。議事録の作成を引き受けた。',
         '不安', 'strong', '強い不安', '会議の進行', '議事録の作成'),
        (DESK + BOTH, EDIT, DESK, '私は資料の印刷を引き受けた。研修の受付は断った。',
         '悲しみ', 'weak', '少し悲しい', '研修の受付', '資料の印刷'),
    ):
        user, key = _input(natural_questions, qdb, tier, memo, action, ['仕事'], label, strength)
        past = insert_past(qdb, user, old, days=7)
        assert 'code' not in qdb.query('update public.emotions set memo_action=$2 where id=$1', [past, previous])
        calls = []
        owner = _replay(monkeypatch, DRAFT, calls)
        result = run(owner.start(user, key))
        assert result['state'] == 'COMPLETED' and not result['issued_count']
        assert len(calls) == 1 and run(owner.get(user, key)) == result
        text = result['current_observation']['text']
        assert expected in text and all(x not in text for x in ('責任感', '慎重', '安心感', '断れなかった'))
        if tier == 'free':
            assert '以前' not in text and no + 'を引き受け' not in text
            now = text
        else:
            prior, now = text.split('今回は')
            assert prior.index(no) < prior.index('引き受け') < prior.index(yes) < prior.index('断った')
            assert expected not in prior and '先約' not in prior and 'やってみたかった' not in prior
        assert now.index(yes) < now.index('引き受け') < now.index(no) < now.index('断った')
        if action == REASONS:
            assert now.index('一度やってみた') < now.index(no) < now.index('時間が足りなかった')
        else:
            assert now.index(no) < now.index('先約があった') < now.index('断った')
        original = run(owner.store.read(user, input_id=key))['original']
        assert (original['memo'], original['memo_action']) == (memo, action)


@pytest.mark.parametrize('replies,yes,no', [
    ('私は研修の受付を引き受けて、資料の印刷は断った。', 1, 1),
    ('私は資料の印刷を断り、研修の受付を引き受けた。', 1, 1),
    ('資料の印刷は断りましたが、研修の受付は引き受けました。', 1, 1),
    ('私はどちらも引き受けた。' + EDIT, 1, 2),
    ('両方とも引き受けた。' + EDIT, 1, 2),
    ('私は二つとも断った。訂正、研修の受付を引き受けた。', 2, 1),
    ('資料の印刷を断った。研修の受付も断った。訂正、研修の受付は引き受けた。', 3, 1),
])
def test_use_the_sentence_about_the_active_choice(replies, yes, no):
    pair = paired_work_replies(DESK, replies)
    assert (pair.accepted, pair.declined) == ('研修の受付', '資料の印刷')
    assert (pair.accept_index, pair.decline_index) == (yes, no)
    assert pair.corrected == (pair.accepted if yes > no else pair.declined if yes < no else '')
    assert '仕事' not in paired_work_body(pair)


def test_do_not_reuse_a_reason_after_its_choice_was_corrected():
    both = '私は以前からやってみたかったので資料の印刷を引き受けた。研修の受付は時間が空いたので引き受けた。'
    pair = paired_work_replies(DESK + both, EDIT)
    assert (pair.accept_reason, pair.decline_reason) == ('時間が空いた', '先約があった')
    assert 'やってみた' not in paired_work_body(pair)


@pytest.mark.parametrize('action', [
    '同僚が研修の受付を引き受けた。私は資料の印刷を断った。',
    '私は研修の受付を引き受けた。先輩が資料の印刷を断った。',
    '私は研修の受付を引き受けた。研修の受付を断った。',
    '私は研修の受付を引き受けた。別の資料の印刷を断った。',
    '私は研修の受付を引き受けた。資料の印刷は断るつもりだ。',
    '私は研修の受付を引き受けた。資料の印刷も断った。',
    '私は研修の受付を引き受けた。資料の印刷は断った。妹の話だった。',
    '私は研修の受付を引き受けた。資料の印刷は断った。訂正、資料の印刷は引き受けた。',
    '私は研修の受付を引き受けた。資料の印刷は断った。訂正、受付の話は取り消す。',
    '両方とも引き受けた。資料の印刷を断った。',
    '両方とも引き受けた。訂正、先輩が資料の印刷を断った。',
    '両方とも引き受けた。訂正、それは断った。',
    '私は研修の受付を引き受けた。訂正、資料の印刷は断った。',
])
def test_no_assignment_by_elimination_and_no_extra_speaker(action):
    assert paired_work_replies(DESK, action) is None


def test_compare_only_the_matching_unrevised_pair_without_dating_the_feeling():
    current = dict(memo=DESK + BOTH, memo_action=EDIT, category=['仕事'], emotions=['怒り'],
                   emotion_details=[dict(type='怒り', strength='strong')], created_at='2026-12-20T12:00:00Z')
    old = dict(current, memo=DESK, memo_action='研修の受付を断った。資料の印刷を引き受けた。',
               created_at='2026-12-14T12:00:00Z')
    base = receive_action_context(current, DRAFT, [])
    assert '今の強い怒り' in base and receive_action_context(current, base, []) is None
    assert receive_action_context(current, '「資料の印刷について', []) is None
    for prior in [dict(original=old, answers=[{}]), dict(original=old, interpretation_corrections=[{}]),
                  dict(original=dict(old, category=['生活'])), dict(original=dict(old, memo=DESK.replace('先輩', '同僚'))),
                  dict(original=dict(old, memo=DESK.replace('研修の受付', '資料作り')))]:
        assert receive_action_context(current, DRAFT, [prior]) == base
    assert receive_action_context(current, DRAFT, [dict(original=old)] * 2) == base
