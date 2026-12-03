"""The home question keeps the author's exact wording for an open self-understanding focus."""
import json

import pytest

from cocolon_meaning_experience_engine.natural_reply import NaturalReply
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import _active_application_owner
from test_emlis_q2_application import answer, run


FOCUS = 'どういう相手なら引き受けたくなるのか'
OPEN = f'{FOCUS}はまだ分からない。'
FORMAL_FOCUS = 'どのような場面なら友人に相談したくなるか'
FORMAL_OPEN = f'{FORMAL_FOCUS}はまだ分からない。'
CONSULT_FOCUS = 'どんな場面なら相談したくなるのか'
FIRST_PERSON_OPEN = f'私は、{CONSULT_FOCUS}、まだ分かりません。'


@pytest.mark.parametrize(('tier', 'memo', 'focus'), [
    ('plus', '頼られることが好きだと思っていました。' + OPEN, FOCUS),
    ('plus', FORMAL_OPEN, FORMAL_FOCUS),
    ('plus', OPEN + 'できる範囲を選べる相手なら引き受けたいです。', None),
    ('plus', f'友人は「{OPEN}」と言いました。', None),
    ('plus', 'どういう相手なら妹が引き受けたくなるのかはまだ分からない。', None),
    ('free', OPEN, None),
    ('plus', FIRST_PERSON_OPEN, CONSULT_FOCUS),
    ('plus', f'わたしは{CONSULT_FOCUS}はまだ分からない。', CONSULT_FOCUS),
    ('plus', f'友人は、{CONSULT_FOCUS}、まだ分かりません。', None),
    ('plus', f'友人は「{FIRST_PERSON_OPEN}」と書いていました。', None),
    ('plus', f'以前は、{CONSULT_FOCUS}、まだ分かりませんでした。', None),
    ('plus', FIRST_PERSON_OPEN + '今は時間を自分で決められる日に相談したいと分かります。', None),
    ('free', FIRST_PERSON_OPEN, None),
], ids=['everyday', 'formal', 'already-stated', 'quoted', 'other-subject', 'free',
        'first-person-with-pause', 'first-person-without-pause', 'other-person-with-pause',
        'quoted-first-person', 'past-uncertainty', 'currently-resolved', 'free-first-person'])
def test_open_self_understanding_preserves_written_focus(natural_questions, qdb, monkeypatch, tier, memo, focus):
    user, input_id, _, _ = natural_questions(tier=tier, memo=memo)
    assert 'code' not in qdb.query('update public.emotions set emotions=$2,emotion_details=$3 where id=$1',
        [input_id, ['自己理解'], json.dumps([dict(type='自己理解', strength='medium')])])
    received = ('途中で帰る時間を自分で決められる日なら、友人に相談したいです。'
                if focus in (FORMAL_FOCUS, CONSULT_FOCUS) else 'できる範囲を選べる相手なら引き受けたいです。')
    opened = (f'{focus}はまだ分からないんですね。' if focus else '書いてくださったお話を受け取りました。')
    finished = received.removesuffix('です。') + 'んですね。' if focus else opened
    seen = []

    async def provider(material):
        data = json.loads(material.material_json)
        seen.append(data)
        return NaturalReply(finished if data['current_answers'] else opened, 'synthetic-9b', material.source_prefix_ref)

    service = _active_application_owner(monkeypatch, provider, 'paid')
    initial = run(service.start(user, input_id))
    assert initial['issued_count'] == int(focus is not None)
    assert initial['current_observation']['text'] == opened
    assert run(service.get(user, input_id)) == initial
    if focus is None:
        assert initial['pending_question'] is None and len(seen) == 1
        return
    question = initial['pending_question']
    assert question['text'] == f'「{focus}」について、思い当たる場面があれば聞かせてもらえますか？'
    completed = run(answer(service, user, initial, received))
    assert completed['issued_count'] == 1 and completed['pending_question'] is None
    assert completed['current_observation']['text'] == finished
    assert any(event['kind'] == 'ANSWER' and event['text'] == received for event in completed['timeline'])
    assert run(service.get(user, input_id)) == completed
    assert len(seen) == 2
