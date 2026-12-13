"""A person's answer binds the circumstance to the wish they were asked about."""
import json

import pytest

from cocolon_meaning_experience_engine import emlis_answer_update as meaning
from cocolon_meaning_experience_engine.natural_reply import NaturalReply, QWEN_9B_NATURAL_ALIAS
from emlis_thread_service import _json, _request
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import _active_application_owner
from test_emlis_q2_application import answer, run


ACTIVITY = '進行役を引き受け'
FOCUS = f'どんな場面なら{ACTIVITY}たくなるのか'
CLAUSE = '参加する順番を自分で選べる日なら、進行役を引き受けたいです'
DENIAL = 'みんなの役の決め方を変えたいわけではありません'
MEMO = f'手話サークルで、発表の順番を先に選べるなら自分のペースで参加したいと気づきました。{FOCUS}はまだ分からない。'


@pytest.mark.parametrize('written', [
    '友人は' + CLAUSE, '友人も' + CLAUSE, '友人によれば' + CLAUSE,
    '「' + CLAUSE + '」と母が言いました。', CLAUSE + '。' + '母は' + DENIAL,
    CLAUSE.replace('引き受けたい', '引き受けたくない'),
    CLAUSE.replace('たいです', 'たいと思った'),
    CLAUSE.replace('進行役', '受付係'), CLAUSE.replace('選べる日なら', '選べるので'),
    CLAUSE + '。進行役を引き受けたいわけではありません。',
    CLAUSE + '。みんなの役の決め方を変えたいかもしれません。',
])
def test_foreign_disclaimed_uncertain_or_other_activity_cannot_resolve_the_focus(written):
    assert meaning.self_understanding_wish_answer(written, ACTIVITY) is None


def test_other_activity_and_negative_condition_remain_verbatim():
    written = '午前中に集まれない日なら、脚本を読みたいです。公演の会場を変えたいわけではない。'
    wish = meaning.self_understanding_wish_answer(written, '脚本を読み')
    assert (wish.condition, wish.connector, wish.wish) == ('午前中に集まれない日', 'なら', '脚本を読みたい')
    assert wish.denial == '公演の会場を変えたいわけではない'


@pytest.mark.parametrize(('tier', 'denial', 'legacy'), [
    ('premium', True, False), ('plus', False, False), ('plus', True, True),
])
def test_bound_self_understanding_answer_checkpoint_and_saved_reread(natural_questions, qdb, monkeypatch, tier, denial, legacy):
    user, parent, _, _ = natural_questions(tier=tier, memo=MEMO)
    details = json.dumps([dict(type='自己理解', strength='medium')])
    assert 'code' not in qdb.query('update public.emotions set emotions=$2,emotion_details=$3 where id=$1',
                                   [parent, ['自己理解'], details])
    written = CLAUSE + '。' + (DENIAL + '。' if denial else '')
    generated = []

    async def provider(material):
        answered = json.loads(material.material_json)['current_answers']
        generated.append(bool(answered))
        text = ('参加する順番を選べる日なら、進行役を引き受けたいんですね。' if answered
                else '参加する順番を選べるなら、自分のペースで参加したいと思ったんですね。')
        return NaturalReply(text, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    provider.model = QWEN_9B_NATURAL_ALIAS
    service = _active_application_owner(monkeypatch, provider, 'paid')
    opened = run(service.start(user, parent))
    assert opened['current_observation'] is None and not generated
    question = opened['pending_question']
    assert question['text'] == f'「{FOCUS}」について、思い当たる場面があれば聞かせてもらえますか？'
    with monkeypatch.context() as prior:
        if legacy:
            prior.setattr(meaning, 'self_understanding_wish_answer', lambda *_: None)
        completed = run(answer(service, user, opened, written))
    assert completed['state'] == 'COMPLETED'
    assert completed['answer_assessment'] == ('UNRESOLVED' if legacy else 'RESOLVED')
    assert completed['meaning_updated'] == (not legacy)
    saved = run(service.store.read(user, input_id=parent))
    checkpoint, = (e['payload'] for e in saved['events'] if e['kind'] == 'MEANING_UPDATE')
    prepared = meaning.prepare_emlis_meaning(_request(saved, checkpoint_ref=checkpoint['checkpoint_id']))
    assert _json(prepared.checkpoint) == checkpoint
    if not legacy:
        claims = prepared.accepted_nuclei
        assert len(claims) == (2 if denial else 1)
        assert [prepared.thread.resolver().resolve(n.source_span_ids[0]).raw_text for n in claims] == (
            [CLAUSE, DENIAL] if denial else [CLAUSE])
        assert all((n.kind, n.semantic_frame.actor, n.semantic_frame.modality, n.semantic_frame.time_scope)
                   == ('wish', 'current_user', 'wish', 'present') for n in claims)
        assert [n.semantic_frame.polarity for n in claims] == (['positive', 'negative'] if denial else ['positive'])
        updates = prepared.checkpoint.answer_update.updates
        assert updates[0].target_meaning_refs == prepared.thread.control.question_control_context.pending_question.decision.affected_meaning_refs
        assert updates[0].temporal_binding.about_time == 'ANSWER_TIME'
        if denial:
            assert not updates[1].target_meaning_refs
            assert 'thread_subject:disclaimed_wish' in claims[1].semantic_frame.attribute_codes
    assert run(service.get(user, parent)) == completed
    assert run(answer(service, user, opened, written))['timeline'] == completed['timeline']
    assert generated == [True]
