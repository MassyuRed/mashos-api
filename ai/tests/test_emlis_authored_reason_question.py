"""The first Emlis question respects the author's reason across the two memo fields."""
import json

import pytest

from cocolon_meaning_experience_engine import emlis_question
from cocolon_meaning_experience_engine.natural_reply import NaturalReply
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import _active_application_owner
from test_emlis_q2_application import answer, run


SCENE = '紙漉きの体験に誘われたのに、寂しかった。'
REASON = '寂しかったのは、前に一緒に紙を漉いた姉が今月は来られないからです。'
FINISHED = ('紙漉きに誘われたとき、前に一緒に紙を漉いたお姉さんが今月は来られなくて寂しかったんですね。'
            'また一緒に紙を漉ける日があるといいなと、Emlisも思っています。')
SHORT_FINISHED = ('お姉さんが今月は来られないから、紙漉きに誘われたときも寂しかったんですね。'
                  'その理由まで話してくださって、お誘いがどう届いたかEmlisにも伝わってきました。')
OPENED = '紙漉きに誘われたとき、寂しさがあったんですね。'


@pytest.mark.parametrize(('tier', 'memo', 'action', 'issued'), [
    ('plus', REASON, SCENE, 0),
    ('plus', '私が寂しかった理由は、姉が今月は来られないためです。', SCENE, 0),
    ('plus', SCENE, REASON, 0),
    ('plus', SCENE + 'その理由は、姉が今月は来られないからです。', '', 0),
    ('plus', '妹が寂しかったのは、姉が今月は来られないからです。', SCENE, 1),
    ('plus', '昨日寂しかったのは、姉が紙を漉けなかったからです。', SCENE, 1),
    ('plus', '嬉しかったのは、姉に会えたからです。', SCENE, 1),
    ('plus', f'妹は「{REASON}」と話しました。', SCENE, 1),
    ('plus', REASON + 'ただ、その理由は私には当てはまりません。', SCENE, 1),
    ('plus', 'その理由は、姉が今月は来られないからです。' + SCENE, '', 1),
    ('plus', SCENE + 'その理由は、姉が今月は来られないからです。ただ、その理由は私には当てはまりません。', '', 1),
    ('plus', SCENE + '妹は「その理由は、姉が今月は来られないからです」と話しました。', '', 1),
    ('free', REASON, SCENE, 0),
], ids=['thought-reason', 'thought-first-person', 'action-reason', 'same-field-reason',
        'other-actor', 'different-time', 'different-feeling', 'quote', 'withdrawn', 'before-scene',
        'same-field-withdrawn', 'same-field-quote', 'free'])
def test_first_question_uses_authored_reason(natural_questions, qdb, monkeypatch, tier, memo, action, issued):
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    assert 'code' not in qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, action])
    calls = []
    final_text = FINISHED if REASON in (memo, action) else SHORT_FINISHED

    async def provider(material):
        data = json.loads(material.material_json)
        calls.append(data)
        text = OPENED if data.get('response_purpose', {}).get('stage') == 'PRE_QUESTION' else final_text
        return NaturalReply(text, 'synthetic-single-provider', material.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    started = run(owner.start(user, parent))
    assert started['issued_count'] == issued
    assert started['state'] == ('AWAITING_ANSWER' if issued else 'COMPLETED')
    assert started['current_observation']['text'] == (OPENED if issued else final_text)
    if issued:
        assert started['pending_question']['text'] == '「紙漉きの体験に誘われた」は、あなたにはどんな意味として届きましたか。'
    else:
        assert started['pending_question'] is None
    assert calls[0]['current']['memo'] == memo and calls[0]['current']['memo_action'] == action
    original = run(owner.store.read(user, input_id=parent))['original']
    assert original['memo'] == memo and original['memo_action'] == action
    assert run(owner.get(user, parent)) == started
    assert len(calls) == 1


def test_question_issued_before_reason_fix_can_still_be_answered(natural_questions, qdb, monkeypatch):
    user, parent, service, _ = natural_questions(tier='plus', memo=REASON)
    assert 'code' not in qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, SCENE])
    owner = _active_application_owner(monkeypatch, service.natural_reply_source, 'paid')
    with monkeypatch.context() as before_fix:
        before_fix.setattr(emlis_question, '_states_received_reaction_reason', lambda *args, **kwargs: False)
        started = run(owner.start(user, parent))
    question = started['pending_question']
    assert started['issued_count'] == 1 and question is not None
    assert run(owner.get(user, parent)) == started

    authored = 'その時は重かった。'
    completed = run(answer(owner, user, started, authored))
    assert completed['state'] == 'COMPLETED' and completed['issued_count'] == 1
    assert completed['pending_question'] is None
    assert any(event['kind'] == 'ANSWER' and event['text'] == authored for event in completed['timeline'])
    assert run(owner.get(user, parent)) == completed
