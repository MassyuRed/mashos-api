"""A later answer is not, by itself, a withdrawal of an earlier answer."""
import pytest

import emlis_watashi_map_context as context
from test_emlis_premium_map_request_scope import _ACCEPT, _DECLINE, request_map as request_map
from test_emlis_premium_watashi_map import (
    ANSWER_MAP_LINE, HISTORY, POSITIVE, TARGET, _synthetic_consent as _synthetic_consent,
    choice_sql_source as choice_sql_source, mapped_thread as mapped_thread, run, sql_source as sql_source,
)


_REASSIGNED = '引き受けたのは私ではなく兄です。'


@pytest.fixture
def comparison(request_map):
    receive, original, add_pair, saved, visible, _ = request_map
    add_pair('機材の貸し出し', ['n1', 'n2'], contrast=True)

    def compare(*earlier, final=_ACCEPT):
        original['memo_action'] = final
        visible.return_value[original['id']].update(original)
        return receive(answers=[*earlier, final])

    return compare, saved, visible


@pytest.mark.parametrize('earlier', [
    (_REASSIGNED,),
    ('その時は怖かった。', _REASSIGNED),
    (_REASSIGNED, '今は嬉しいです。'),
    ('よく考えた。実際に引き受けたのは、僕じゃなくて母でした。',),
    ('その件を引き受けたのは姉です。',),
    ('引き受けたのは兄だったからです。',),
    ('私は引き受けていないからです。',),
    ('私は引き受けていません。',),
    ('私は断りました。',),
    ('あの時は私が引き受けなかった。',),
    (_REASSIGNED, '「引き受けたのは私ではなく姉です」は誤りです。'),
    (_REASSIGNED, '「引き受けたのは私ではなく兄です」は誤りですか？'),
    (_ACCEPT, f'「{_ACCEPT[:-1]}」は誤りです。'),
])
def test_omitted_object_does_not_hide_the_conflict(comparison, earlier):
    compare, saved, visible = comparison
    assert compare(*earlier) is None
    saved.assert_not_awaited()
    visible.assert_not_awaited()


@pytest.mark.parametrize('earlier', [
    ('機材の運搬を引き受けたのは私ではなく兄です。',),
    ('私は機材の運搬を断った。',),
    ('実際に断ったのは私ではなく兄です。',),
    ('兄は断った。',),
    ('私は断りたかった。',),
    ('引き受けたのは兄ではなく私です。',),
    ('「引き受けたのは私ではなく兄です」と姉は言った。',),
    ('断ったらどうなるか心配でした。',),
    ('今は嬉しい。', 'まだわかりません。'),
    (_REASSIGNED, '「引き受けたのは私ではなく兄です」は誤りです。'),
])
def test_do_not_lose_separate_or_explicitly_corrected_choices(comparison, earlier):
    compare, _, _ = comparison
    line = compare(*earlier)['text']
    assert line == compare()['text']
    assert '今のお答えから' in line and '倉庫の鍵を持っていたこと' in line


def test_denied_decline_is_not_the_writers_decline(comparison):
    compare, _, _ = comparison
    assert compare('断ったのは私ではありません。', final=_DECLINE) is None
    assert compare('引き受けたのは私ではありません。', final=_DECLINE)['text'] == compare(final=_DECLINE)['text']


@pytest.mark.parametrize('earlier', [
    '買ったのは私じゃなくて友人です。',
    '自分は買っていない。',
    '私は買いませんでした。',
])
def test_check_the_actual_choice_verb(earlier):
    answer = '予算があったので、私は机を買いました。'
    original = dict(memo_action='私は机を買った。')
    assert context._answered_choice(original, ['座ったのは私ではなく友人です。', answer])
    assert context._answered_choice(original, [earlier, answer]) is None


@pytest.mark.parametrize('correction', [
    '買ったのは私ではなく兄だったからです。', '買ったのは私の兄だったからです。', '買ってはいないからです。',
    '買ったのは私の兄でした。', '買ってはいません。',
    'まだ買っていなかったからです。', '買ったのではなかったからです。',
])
@pytest.mark.parametrize('other_item', ['', '収納箱を'])
def test_contradictory_answers_survive_without_an_unwarranted_comparison(mapped_thread, other_item, correction):
    _, owner, current, _, _, _, insert, service, calls, _ = mapped_thread
    service.natural_questions_enabled = True
    insert(current, '0 seconds', HISTORY + '褒められたのに、嬉しくなかった。誘われたのに、悲しかった。',
           f'私は{TARGET}を買いました。', '平穏')
    state = run(service.start(owner, current))
    # Explanatory answers leave another open question. A direct
    # correction can end the exchange before any reason is supplied.
    answers = [other_item + correction]
    if correction.endswith('からです。'):
        answers.append(f'{POSITIVE}ので、私は{TARGET}を買いました。')
    compare = bool(other_item) and len(answers) == 2
    for i, answer in enumerate(answers):
        if i:
            assert state['state'] == 'AWAITING_CONTINUE'
            state = run(service.action(owner, state['thread_id'], action='continue',
                expected_revision=state['revision'], idempotency_key='continue-revision'))
        assert state['pending_question'] and not calls
        state = run(service.answer(owner, state['thread_id'], question_id=state['pending_question']['question_id'],
            expected_revision=state['revision'], idempotency_key=f'answer-revision-{i}', answer_text=answer))
    assert state['state'] == 'COMPLETED' and state['issued_count'] == len(answers)
    assert run(service.get(owner, current)) == state
    assert [row['text'] for row in state['timeline'] if row['kind'] == 'ANSWER'] == answers
    text = state['current_observation']['text']
    assert (ANSWER_MAP_LINE in text) == compare
    assert '不安' in text and '平穏' in text
    saved = run(service.store.read(owner, input_id=current))
    payload, = [event['payload'] for event in saved['events'] if event['kind'] == 'OBSERVATION']
    assert ('watashi_map_reception' in payload) == compare
    assert len(calls) == 1


@pytest.mark.parametrize('earlier', [
    '断らなかった。', '私は断りませんでした。', '私はまだ断っていません。',
    '断ったんじゃないんです。', '断ったのではありません。',
])
def test_decline_comparison_requires_a_consistent_decision(comparison, earlier):
    compare, saved, _ = comparison
    assert compare(earlier, final=_DECLINE) is None
    saved.assert_not_awaited()
    assert compare('展示を' + earlier.removeprefix('私は'), final=_DECLINE)['text'] == compare(final=_DECLINE)['text']
