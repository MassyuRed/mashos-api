"""A person seeking help in one part of a conversation can be listening in another."""
import json

import pytest

from cocolon_meaning_experience_engine.observation_action_context import receive_action_context
from test_emlis_combined_answer_reception import _replay
from test_emlis_concern_and_decision_follow import _input
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import insert_past
from test_emlis_q2_application import run


DRAFT = 'お二人とも話を聞いてほしかったのですね。お互いに相談できて、少し不安も和らいだようですね。'
WISH = '友人は「ただ話を聞いてほしい」と言った。私は一緒に解決策を考えてほしかった。'
ACTION = '友人から新居について相談された。私は黙って話を聞いた。その後、私が友人に帰省について相談した。友人は具体的な提案をした。'
MEMO = '私はただ話を聞いてほしかった。妹は「一緒に解決策を考えてほしい」と言った。'
NOW = '私が妹に旅行について相談した。妹は話を聞いた。その後、妹から家計について相談された。私は具体的な提案をした。'
PAST = '妹から家計について相談された。私は口を挟まずに話を聞いた。今度は私が妹に旅行について相談した。妹は助言をした。'
THEN = '妹は「話を聞いてほしい」と言った。私は助言をしてほしかった。'


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_speakers_wishes_and_actions_on_both_sides(tier, natural_questions, qdb, monkeypatch):
    for memo, action, category, mood, degree, ordered in [
        (WISH, ACTION, '人間関係', '不安', 'strong',
         ['ご友人から新居', '「ただ話を聞いてほしい」と言われ', '黙って話を聞いた', 'その後、ご自身が帰省',
          'ご友人が具体的な提案をした', '一緒に解決策を考えてほしかったというご自身の思い', '強い不安']),
        ('私は「意見を聞かせてほしい」と伝えた。姉は「アドバイスはいらない。ただ話を聞いてほしい」と言った。',
         '私は姉に資格の勉強について相談した。姉は助言をした。その後、姉から通勤について相談された。私は最後まで話を聞いた。',
         '生活', '喜び', 'medium',
         ['ご自身が資格の勉強', '「意見を聞かせてほしい」と伝え', 'お姉さんが助言をした', 'その後、お姉さんから通勤',
          '「アドバイスはいらない。ただ話を聞いてほしい」と言われ', '最後まで話を聞いた', '喜び']),
        ('私は、後輩が話を聞いてほしいのかなと思った。私は自分の考えを聞いてほしかった。',
         '後輩から当番について相談された。私はまず話を聞くことにした。今度は私が後輩に研修について相談した。後輩は最後まで話を聞いた。',
         '仕事', '悲しみ', 'weak',
         ['後輩から当番', '「話を聞いてほしいのかな」と思い', 'まず話を聞くことにした', 'ご自身が研修',
          '後輩が最後まで話を聞いた', 'ご自身の考えを聞いてほしかった', '少し悲しい']),
    ]:
        user, key = _input(natural_questions, qdb, tier, memo, action, [category], mood, degree)
        calls = []
        owner = _replay(monkeypatch, DRAFT, calls)
        result = run(owner.start(user, key))
        assert result['state'] == 'COMPLETED'
        text = result['current_observation']['text']
        offsets = [text.find(word) for word in ordered]
        assert min(offsets) >= 0 and offsets == sorted(offsets), text
        assert 'Emlis' in text and not any(word in text for word in ('お二人とも', '和らいだ', 'まず話を聞いた'))
        assert run(owner.get(user, key)) == result and len(calls) == 1
        original = run(owner.store.read(user, input_id=key))['original']
        assert (original['memo'], original['memo_action']) == (memo, action)


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_matching_topics_not_positions_control_previous_action(tier, natural_questions, qdb, monkeypatch):
    user, key = _input(natural_questions, qdb, tier, MEMO, NOW, ['生活'], '不安', 'medium')
    row = insert_past(qdb, user, THEN)
    assert 'code' not in qdb.query(
        "update public.emotions set category=array['生活'],memo_action=$2,emotions=array['不安'],emotion_details=$3 where id=$1",
        [row, PAST, json.dumps([dict(type='不安', strength='weak')])])
    calls = []
    owner = _replay(monkeypatch, DRAFT, calls)
    result = run(owner.start(user, key))
    text = result['current_observation']['text']
    assert ('以前、妹さんから家計について相談を受けたときは、口を挟まずに話を聞いた' in text) == (tier != 'free')
    assert 'ご自身が旅行について相談したとき、妹さんが話を聞いた' in text
    assert '妹さんから家計について相談を受け、「一緒に解決策を考えてほしい」と言われ、具体的な提案をした' in text
    assert 'ただ話を聞いてほしかったというご自身の思い' in text
    assert all(part not in text for part in ('助言をしてほし', '少し不安', '和らいだ'))
    assert len(calls[0]['records']) == (1 if tier == 'free' else 2)
    assert run(owner.get(user, key)) == result and len(calls) == 1


def _record(memo=WISH, action=ACTION, date='2026-12-20T08:30:00Z'):
    return dict(memo=memo, memo_action=action, created_at=date, category=['生活'],
                emotions=['不安'], emotion_details=[dict(type='不安', strength='medium')])


def test_unstated_responses_and_times_are_not_supplied():
    words = '僕は「意見を聞かせてほしい」と伝えました。兄が「とても不安だ」と言いました。'
    action = '兄が僕に介護の相談をしました。僕は兄に仕事のことで相談しました。'
    text = receive_action_context(_record(words, action), DRAFT, [])
    assert 'お兄さんから介護について相談を受け、「とても不安だ」と言われた' in text
    assert 'ご自身がお兄さんに仕事について相談し、「意見を聞かせてほしい」と伝えた' in text
    assert all(word not in text for word in ('その後', '話を聞いた', '強い不安', '助言をした'))
    assert receive_action_context(_record(words, action), text, []) is None
    joined = ACTION.replace('相談された。', '相談され、').replace('相談した。', '相談して、')
    assert receive_action_context(_record(action=joined), DRAFT, []) == receive_action_context(_record(), DRAFT, [])


def test_ambiguous_or_unrelated_statements_do_not_force_a_switch():
    for record in [
        _record(WISH.replace('友人は', '同僚は')), _record(WISH.replace('言った', '言っていない')),
        _record(WISH.replace('私は', '友人は')), _record(WISH + 'というのは誤解です。'),
        _record(WISH.replace('私は', '')), _record(action=ACTION.replace('私は', '姉は')),
        _record(action=ACTION.replace('友人に', '母に')), _record(action=ACTION.replace('友人は', '私は')),
        _record(action=ACTION.replace('帰省について相談した', '帰省について相談したい')),
        _record(action=ACTION.replace('私が友人に', '友人から').replace('相談した', '相談された')),
        _record(action=ACTION + '後で話し直した。'), _record(action=ACTION.replace('相談された', '相談されたら')),
        dict(_record(), emotions=['自己理解']), dict(_record(), emotion_details=[]),
    ]:
        assert receive_action_context(record, DRAFT, []) is None, record
    record = _record(MEMO, NOW)
    prior = _record(THEN, PAST, '2026-12-19T08:30:00Z')
    baseline = receive_action_context(record, DRAFT, [])
    for past in [
        dict(original=prior, answers=[{}]), dict(original=prior, interpretation_corrections=[{}]),
        dict(original=prior, user_frame_feedback=[{}]), dict(original=dict(prior, category=['仕事'])),
        dict(original=dict(prior, memo_action=PAST.replace('家計', '仮題').replace('旅行', '家計').replace('仮題', '旅行'))),
        dict(original=dict(prior, memo_action=PAST.replace('家計', '家事'))),
        dict(original=dict(prior, memo_action=PAST.replace('妹', '母'), memo=THEN.replace('妹', '母'))),
        dict(original=dict(prior, created_at=record['created_at'])),
    ]:
        assert receive_action_context(record, DRAFT, [past]) == baseline


def test_one_turn_per_field_needs_both_the_switch_and_the_right_speaker():
    first = '友人から新居について相談された。友人は「ただ話を聞いてほしい」と言った。私は黙って話を聞いた。'
    second = 'その後、私が友人に帰省について相談した。私は一緒に解決策を考えてほしかった。友人は具体的な提案をした。'
    assert receive_action_context(_record(first, second), DRAFT, []) == receive_action_context(_record(), DRAFT, [])
    assert receive_action_context(_record(first, second.removeprefix('その後、')), DRAFT, []) is None
    wrong = first.replace('友人は「ただ話を聞いてほしい」と言った', '私は一緒に解決策を考えてほしかった')
    also_wrong = second.replace('私は一緒に解決策を考えてほしかった', '友人は「ただ話を聞いてほしい」と言った')
    assert receive_action_context(_record(wrong, also_wrong), DRAFT, []) is None
