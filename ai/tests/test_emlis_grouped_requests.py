"""A reason belongs to one reply, not the next request or the selected feeling."""
import pytest

from cocolon_meaning_experience_engine.emlis_question import completed_reply, decision_step, open_experience
from cocolon_meaning_experience_engine.observation_action_context import paired_work_replies, receive_action_context
from test_emlis_combined_answer_reception import _replay
from test_emlis_concern_and_decision_follow import _input
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_natural_reply_application import insert_past
from test_emlis_premium_question_completion import _awaiting_next
from test_emlis_q2_application import answer, run
from test_emlis_question_wording import bind, choose

THREE = '同僚から資料作りと発表と受付を頼まれた。'
FIRST = '私は資料作りを引き受けた。'
SECOND = '発表は断った。'
THIRD = '受付は引き受けた。'
INTEREST = '私は一度やってみたかったので資料作りを引き受けた。'
NO_TIME = '発表は練習する時間がなかったので断った。'
TIME = '時間があったので受付を引き受けた。'
SETUP = '先輩から会場の設営を頼まれた。'
ALSO = '同僚からも会場の設営を頼まれた。'
ACCEPT = '私は時間があったので引き受けた。'
BOTH = SETUP + ACCEPT + ALSO
DECLINE = '先約があったので断った。'
ORIGINAL = '上司から会場の案内と片付けを頼まれた。'
LATER = ORIGINAL + 'その後、片付けは受付に変わった。'
EDIT = ORIGINAL + '訂正、片付けではなく受付を頼まれた。'
SHOW = '私は会場の案内を引き受けた。'
DRAFT = '責任感から全て引き受けたことで、少し安心したのですね。'


@pytest.mark.parametrize('memo,action,target,index', [
    (THREE, FIRST + SECOND + THIRD, '発表を断った', 3),
    (THREE, INTEREST + SECOND + TIME, '発表を断った', 3),
    (THREE, INTEREST + NO_TIME + THIRD, '受付を引き受けた', 4),
    (THREE + FIRST, SECOND + THIRD, '発表を断った', 3),
    (THREE + FIRST + SECOND + THIRD, '', '発表を断った', 3),
    (THREE.replace('と', '、'), FIRST + SECOND + THIRD, '発表を断った', 3),
    (THREE.replace('と', '、', 1), INTEREST + SECOND + THIRD, '発表を断った', 3),
    (BOTH, '私は断った。', '同僚から頼まれた会場の設営を断った', 4),
    (SETUP, ACCEPT + ALSO + '断った。', '同僚から頼まれた会場の設営を断った', 4),
    (SETUP + '私は引き受けた。' + ALSO, DECLINE, '先輩から頼まれた会場の設営を引き受けた', 2),
    (LATER, SHOW + '受付は断った。', '受付を断った', 4),
    (EDIT, '私は会場の案内は断った。受付は引き受けた。', '受付を引き受けた', 4),
    (LATER + SHOW + '受付は断った。', '', '受付を断った', 4),
    (LATER, SHOW + '受付は先約があったので断った。', '会場の案内を引き受けた', 3),
    (THREE + '私は三つとも引き受けた。', '訂正、発表は断った。', '発表を断った', 3),
    ('同僚と先輩からそれぞれ会場の設営を頼まれた。', '先輩の依頼は断った。同僚からの依頼は引き受けた。',
     '先輩から頼まれた会場の設営を断った', 2),
])
def test_only_ask_about_the_selected_reply(memo, action, target, index):
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        thread, plan, question = choose(memo, action, tier=tier)
        bind(thread, plan, question)
        assert target in question.prompt_private and question.prompt_private.count('？') == 1
        assert '片付け' not in question.prompt_private
        focus, = [n for n in plan.nuclei if n.nucleus_id in question.decision.affected_meaning_refs]
        assert focus.source_span_ids == (f's{index}',)
        assert len(question.decision.supporting_evidence_refs) == (memo + action).count('。')


@pytest.mark.parametrize('memo,action', [
    (THREE, INTEREST + NO_TIME + TIME),
    (THREE, FIRST + SECOND + '受付は同僚が引き受けた。'),
    (THREE, FIRST + SECOND + '受付は引き受けたと思う。'),
    (THREE, FIRST + SECOND + '受付は引き受けていない。'),
    (THREE, FIRST + SECOND + '受付は私が引き受けたそうだ。'),
    (THREE, FIRST + SECOND + '受付を引き受けるつもりだ。'),
    (THREE, FIRST + SECOND + THIRD + '実は別の人の話だ。'),
    (THREE, FIRST + SECOND + '受付はもしかしたら引き受けた。'),
    (THREE, '私は三つとも引き受けた。訂正、一つだけ断った。'),
    (BOTH, DECLINE), (BOTH, '同僚は断った。'), (BOTH, '先輩の依頼は断った。'),
    (BOTH, 'その人は断った。'), (BOTH.replace('同僚', '先輩'), '私は断った。'),
    (LATER, SHOW + '片付けは断った。'), (EDIT, SHOW + '片付けは断った。'),
    (LATER, '私は時間があったので会場の案内を引き受けた。先約があったので受付は断った。'),
    (LATER, SHOW + '受付は同僚が断った。'),
])
def test_no_prompt_about_a_known_uncertain_or_replaced_decision(memo, action):
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        assert not choose(memo, action, tier=tier)[2]


def test_correction_changes_the_words_but_not_the_event():
    current = dict(memo_action=SHOW + '受付は断った。', category=['仕事'], emotions=['悲しみ'],
                   emotion_details=[dict(type='悲しみ', strength='weak')])
    for memo, key in [(LATER, '片付けから受付に変わった'), (EDIT, '片付けではなく受付だった')]:
        body = receive_action_context(dict(current, memo=memo), DRAFT, [])
        assert key in body and '会場の案内は引き受け、受付は断った' in body and '少し悲しい' in body
    assert not paired_work_replies(LATER, SHOW + '片付けは断った。')


def test_next_question_requires_the_reason_for_the_right_person_and_task():
    for event, words in (
        (completed_reply(THREE, FIRST + SECOND + THIRD), '受付を引き受けたのは、時間があったからです。'),
        (completed_reply(THREE, FIRST + NO_TIME + THIRD), '引き受けたのは、時間があったからです。'),
        (completed_reply(BOTH, '断った。'), '先輩からの依頼を断ったのは、時間がなかったからです。'),
        (completed_reply(LATER, SHOW + '受付は断った。'), '片付けを断ったのは、先約があったからです。'),
    ):
        assert event and not decision_step(event, [words], True)


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_three_replies_with_history_and_no_open_reason(natural_questions, qdb, monkeypatch, tier):
    user, key = _input(natural_questions, qdb, tier, THREE, INTEREST + NO_TIME + TIME, ['仕事'])
    past = insert_past(qdb, user, THREE, days=7)
    qdb.query('update public.emotions set memo_action=$2 where id=$1',
              [past, FIRST + '発表を引き受けた。受付は断った。'])
    owner = _replay(monkeypatch, DRAFT, [])
    dto = run(owner.start(user, key))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == 0
    assert dto == run(owner.get(user, key))
    text = dto['current_observation']['text']
    assert ('以前は発表を引き受け、受付を断った' in text) == (tier != 'free')
    assert all(term in text for term in ('資料作りは一度やってみたくて引き受けた', '発表は練習する時間がなかったので断り',
                                         '受付は時間があって引き受けた', '強い不安'))
    assert not any(term in text for term in ('責任感', '安心', '？'))


@pytest.mark.parametrize('tier,rounds,finish', [
    ('free', 0, 'complete'), ('plus', 1, 'skip'), ('plus', 1, 'answer'),
    ('premium', 1, 'stop'), ('premium', 2, 'skip'), ('premium', 2, 'stop'),
    ('premium', 3, 'skip'), ('premium', 3, 'answer'),
])
def test_one_task_two_people_through_final_save(natural_questions, qdb, monkeypatch, tier, rounds, finish):
    user, key = _input(natural_questions, qdb, tier, BOTH, '私は断った。', ['仕事'])
    owner = _replay(monkeypatch, DRAFT, [])
    dto = run(owner.start(user, key))
    prompts = [
        ('同僚から頼まれた会場の設営を断ったのはどうしてですか？', '別の予定があったからです。'),
        ('もう一度同僚から会場の設営を頼まれたら、どんなときに返事が変わりそうですか？', '余裕があれば引き受けます。'),
        ('「余裕があれば引き受けます」とのことですが、同僚から会場の設営を頼まれたとき、何を大切にして返事を決めますか？',
         '家族との約束を大切にしています。'),
    ]
    saved = []
    for n, (prompt, words) in enumerate(prompts[:rounds], 1):
        _question_only(dto)
        assert dto == run(owner.get(user, key))
        q = dto['pending_question']
        assert q['text'] == prompt
        if n == rounds and finish == 'skip':
            dto = run(owner.action(user, dto['thread_id'], action='skip', expected_revision=dto['revision'],
                                   question_id=q['question_id'], idempotency_key='skip'))
            break
        saved.append((q['question_id'], words))
        dto = run(answer(owner, user, dto, words, f'answer-{n}'))
        if n < rounds or finish == 'stop':
            _awaiting_next(dto)
            dto = run(owner.action(user, dto['thread_id'], action='stop' if n == rounds else 'continue',
                                   expected_revision=dto['revision'], idempotency_key=f'next-{n}'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == rounds and not dto['can_continue']
    assert dto == run(_replay(monkeypatch, DRAFT, []).get(user, key))
    assert [(x['question_id'], x['text']) for x in dto['timeline'] if x['kind'] == 'ANSWER'] == saved
    text = dto['current_observation']['text']
    assert '先輩からの依頼は時間があって引き受け' in text and '同僚からの依頼は' in text
    assert '断った' in text and '不安' in text and '責任感' not in text and '？' not in text
    for n, term in enumerate(('同僚からの依頼は別の予定があって断った', '余裕があれば引き受ける', '家族との約束'), 1):
        assert (term in text) == (n <= len(saved))


@pytest.mark.parametrize('memo,action', [
    ('また断れなかった。', ''), ('頼まれごとを断れなかった。', ''), ('言いたいことが言えなかった。', ''),
    ('会議で言いたかったことが言えなかった。', ''), ('同僚に資料作りを頼まれたけど、断れなかった。', ''),
    ('残業を頼まれた。断れなかった。', ''), ('同僚から残業を頼まれました。', '断れませんでした。'),
    ('また断れなかった。', '先輩から残業を頼まれた。'), ('友達に食事に誘われた。', '断れなかった。'),
])
def test_a_difficulty_is_not_a_completed_decision(memo, action):
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        thread, plan, q = choose(memo, action, tier=tier)
        bind(thread, plan, q)
        assert 'そのときはどんな状況でしたか？' in q.prompt_private
        assert '引き受け' not in q.prompt_private


@pytest.mark.parametrize('memo,action', [
    ('後輩が断れなかった。', ''), ('同僚から残業を頼まれた。', '先輩が断れなかった。'),
    ('もし断れなかったら。', ''), ('また断れなかったと聞いた。', ''), ('断れなかった。', '仕事だったから。'),
    ('断れなかった。', '同僚が誘われた。'), ('断れなかった。', '残業を頼まれたらどうしよう。'),
    ('先輩から残業を頼まれた。', '誘いを断れなかった。'),
])
def test_no_new_situation_inferred_from_other_people_or_conditions(memo, action):
    assert not open_experience(memo, action)


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
def test_difficulty_through_the_observation(natural_questions, qdb, monkeypatch, tier):
    user, key = _input(natural_questions, qdb, tier, 'また断れなかった。', '', ['仕事'])
    owner = _replay(monkeypatch, DRAFT, [])
    dto = run(owner.start(user, key))
    if tier != 'free':
        _question_only(dto)
        dto = run(answer(owner, user, dto, '会議が始まった直後でした。', 'clarification'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == int(tier != 'free')
    assert dto == run(owner.get(user, key))
    text = dto['current_observation']['text']
    assert 'また断れなかった' in text and '不安' in text and '引き受けた' not in text
    assert ('会議が始まった直後' in text) == (tier != 'free')
