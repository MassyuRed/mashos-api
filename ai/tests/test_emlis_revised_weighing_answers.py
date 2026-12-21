"""Only the writer's corrected detail changes. Keep the other answers and the original timeline."""
from dataclasses import replace

import pytest

from cocolon_meaning_experience_engine import emlis_question as questions
from cocolon_meaning_experience_engine import emlis_answer_update as update
from cocolon_meaning_experience_engine.emlis_thread_contracts import SupplementalAnswerSource
from cocolon_meaning_experience_engine.natural_reply import _answered_weighing_response
from test_cmee_emlis_q3_thread import begin
from test_emlis_combined_answer_reception import _replay
from test_emlis_concern_and_decision_follow import _input
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_q2_application import answer, run


FILM = ('友人から映画に誘われた。', '行くか迷う。')
MEAL = ('先輩から食事に誘われた。', '行くかどうか悩みます。')
REVISED = ('参加費。', '参加費じゃなくて、終電に間に合うか心配です。')


def _next(owner, user, dto, action='continue'):
    assert dto['can_continue'] and not dto['current_observation']
    return run(owner.action(user, dto['thread_id'], action=action, expected_revision=dto['revision'],
                            idempotency_key=f"next-{dto['revision']}"))


@pytest.mark.parametrize('tier,limit', [('free', 0), ('plus', 1), ('premium', 3)])
@pytest.mark.parametrize('event,category,strength,topic,answers,focus,first,kept,removed', [
    (FILM, '趣味', 'strong', '映画',
     ('交通費ではなく、帰りの時間です。', '友人に会いたい。', '友人に会いたいのではなく、みんなと話したいです。'),
     ('帰りの時間', '何を大切に'), '帰りの時間', ('帰りの時間', 'みんなと話したい'), ('交通費', '会いたい')),
    (MEAL, '人間関係', 'medium', '食事',
     (*REVISED, 'みんなと話したいです。'), ('参加費', '終電'), '参加費', ('終電に間に合うか心配', 'みんなと話したい'), ('参加費',)),
    (('同僚から資料の作成を頼まれた。', '引き受けるか迷ってる。'), '仕事', 'weak', '資料の作成',
     ('体力。', '同僚を手伝いたいです。', '体力ではなく、自分の仕事が終わるか心配です。'),
     ('ご自身はどうしたい', '何を大事に'), '体力', ('ご自身の仕事が終わるか心配', '同僚を手伝いたい'), ('体力',)),
    (('同僚から資料の作成を頼まれた。', '引き受けるか迷ってる。'), '仕事', 'weak', '資料の作成',
     ('私は体力が心配です。', '私は同僚を手伝いたい。', '「同僚を手伝いたい」ではなく「後輩の力になりたい」です。'),
     ('ご自身はどうしたい', '何を大事に'), '体力', ('体力が心配', '後輩の力になりたい'), ('手伝いたい', '「', '私は')),
    (MEAL, '人間関係', 'medium', '食事',
     ('体力。', 'わたしは先輩に会いたいです。', '私は約束を守りたい。'),
     ('体力', '何を大切に'), '体力', ('先輩に会いたい', '約束を守りたい'), ('私は', 'わたしは')),
    (('妹に買い物に誘われた。', '先約がなくなって行けるようになったけど、行こうか迷ってる。'), '生活', 'medium', '買い物',
     ('時間じゃなくて、体調です。', '妹に会いたいのではなく、妹と話したいです。', '自分の体調を優先したいです。'),
     ('体調', '何を大切に'), '体調', ('体調', '妹さんと話したい', '体調を優先したい'), ('会いたい', '時間が気になる')),
    (('友達から旅行に誘われた。', '参加しようか迷う。'), '人間関係', 'strong', '旅行',
     ('交通費。', 'みんなに会いたい。', '予算ではなく、休む時間です。'),
     ('交通費', '何を大切に'), '交通費', ('交通費', 'みんなに会いたい', '休む時間'), ('予算',)),
])
def test_revised_detail_and_original_answers_survive_reload(tier, limit, event, category, strength, topic, answers,
        focus, first, kept, removed, natural_questions, qdb, monkeypatch):
    user, key = _input(natural_questions, qdb, tier, *event, [category], '不安', strength)
    calls = []
    owner = _replay(monkeypatch, '費用の心配もなく参加すると決めたのですね。', calls)
    dto = run(owner.start(user, key))
    for i, words in enumerate(answers[:limit]):
        _question_only(dto)
        assert dto == run(owner.get(user, key)) and not calls
        prompt = dto['pending_question']['text']
        assert (topic, *focus)[i] in prompt and prompt.count('？') == 1
        if i == 2:
            assert not any(word in prompt for word in removed)
        dto = run(answer(owner, user, dto, words, f'answer-{i}'))
        if i + 1 < limit:
            dto = _next(owner, user, dto)
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == limit and not dto['can_continue']
    assert dto == run(owner.get(user, key)) and len(calls) == 1
    assert [e['text'] for e in dto['timeline'] if e['kind'] == 'ANSWER'] == list(answers[:limit])
    text = dto['current_observation']['text']
    assert topic in text and {'strong': 'とても', 'weak': '少し', 'medium': ''}[strength] + '不安' in text
    assert not any(word in text for word in ('決めた', '引き受けた', '参加した', '？'))
    if limit == 3:
        assert all(word in text for word in kept) and not any(word in text for word in removed)
    elif limit == 1:
        assert first in text and 'ではなく' not in text and 'じゃなくて' not in text
    else:
        assert first not in text


@pytest.mark.parametrize('finish', ['stop', 'skip', 'unknown', 'none'])
def test_restatement_alone_is_not_a_wish(finish, natural_questions, qdb, monkeypatch):
    user, key = _input(natural_questions, qdb, 'premium', *MEAL, ['人間関係'])
    owner = _replay(monkeypatch, '参加費を気にして断ったのですね。', [])
    dto = run(owner.start(user, key))
    dto = _next(owner, user, run(answer(owner, user, dto, REVISED[0], 'one')))
    dto = run(answer(owner, user, dto, REVISED[1], 'two'))
    dto = _next(owner, user, dto, 'stop' if finish == 'stop' else 'continue')
    if finish == 'skip':
        dto = run(owner.action(user, dto['thread_id'], action='skip', question_id=dto['pending_question']['question_id'],
                               expected_revision=dto['revision'], idempotency_key='skip'))
    elif finish != 'stop':
        dto = run(answer(owner, user, dto, '特にないです。' if finish == 'none' else '分かりません。', 'three'))
    assert dto['state'] == 'COMPLETED' and dto == run(owner.get(user, key))
    text = dto['current_observation']['text']
    assert '終電に間に合うか心配' in text and 'とても不安' in text
    assert not any(word in text for word in ('断った', '参加費', '何を大事に', '決めた'))


@pytest.mark.parametrize('answers', [
    ('参加費。', '交通費ではなく、体調です。'), ('交通費。', '交通費ではなく、体調かもしれません。'),
    ('交通費。', '交通費ではなく、兄が体調を心配しています。'), ('交通費。', '交通費ではなく、体調ではありません。'),
    ('交通費。', '交通費ではなく、体調だそうです。'), ('交通費。', '「交通費ではなく、体調」と言われた。'),
    ('参加費。', '参加費ではなく、参加費です。'), ('体力。', '友人に会いたい。', '体力ではなく、体調です。'),
    ('帰りの時間。', '友人に会いたい。', '姉に会いたいのではなく、みんなと話したいです。'),
    ('交通費。', '友人に会いたい。', '友人に会いたいのではなく、行きたくないです。'),
    ('参加費。', '参加費じゃなくて、交通費。', '参加費じゃなくて、体力。'),
    ('参加費。', '「交通費」ではなく「体力」です。'),
    ('参加費。', '「参加費」ではなく「体力」と母が言った。'),
    ('参加費。', '「参加費」ではなく「体力かもしれない」です。'),
    ('参加費。', '「参加費」ではなく「私は参加費」です。'),
    ('参加費。', '「参加費」ではなく「先輩に会いたい」です。'),
    ('参加費。', '友人は先輩に会いたい。'),
])
def test_other_voices_ambiguity_and_unknown_corrections_are_not_assumed(answers):
    scene = questions.pending_experience(*MEAL)
    assert not questions.weighing_answers(scene, answers)
    assert not questions.schedule_prompt(scene, answers)


def test_answer_recovery_requires_the_actual_question_after_a_change():
    scene = questions.pending_experience(*MEAL)
    answers = (*REVISED, 'みんなと話したいです。')
    rows = [{'text': words, 'ai_question_context': scene.prompt if i == 0 else questions.schedule_prompt(scene, answers[:i])[1]}
            for i, words in enumerate(answers)]
    material = {'current': dict(zip(('memo', 'memo_action'), MEAL)), 'current_answers': rows}
    text = _answered_weighing_response(material)
    assert '終電' in text and '参加費' not in text and 'みんなと話したい' in text
    rows[2]['ai_question_context'] = questions.schedule_prompt(scene, ['参加費。', '友人に会いたい。'])[1]
    assert not _answered_weighing_response(material)


def _record_answers(answers, event=MEAL):
    request = begin(*event)
    for i, words in enumerate(answers, 1):
        prepared = update.prepare_emlis_meaning(request)
        plan = update.build_updated_grounded_plan(prepared)
        _, prompt = questions.question_candidate(prepared.thread, plan, parent_request_id=request.request_id,
                                                   allow_affect_question=True)
        control = request.emlis_thread
        previous = control.question_control_context
        reply = SupplementalAnswerSource(f'answer-{i}', control.thread_id, prompt.question_id,
            i, control.original_source_ref, words, f'2026-09-{10+i:02}T01:00:00Z')
        ctx = replace(previous, pending_question=prompt, issued_count=i,
            asked_target_refs=(*previous.asked_target_refs, prompt.decision.target_ref),
            issued_questions=(*previous.issued_questions, prompt))
        control = replace(control, answers=(*control.answers, reply), current_round=i, question_control_context=ctx)
        request = replace(request, emlis_thread=control)
    return request


@pytest.mark.parametrize('words', ['私は約束を守りたい。', '私は同僚を手伝いたい。'])
def test_a_wish_does_not_date_itself_as_the_reason_for_a_past_reaction(words):
    request = _record_answers((words,), ('褒められたのに、嬉しくなかった。', '私は資料を調べた。'))
    checkpoint = update.prepare_emlis_meaning(request).checkpoint
    assert checkpoint.assessment_status == 'UNRESOLVED'
    assert [part.reason_code for part in checkpoint.unresolved_parts] == ['answer_target_time_unresolved']


@pytest.mark.parametrize('answers,previous', [
    (REVISED, 'UNRESOLVED'),
    (('体力。', '私は先輩に会いたい。'), 'UNRESOLVED'),
    (('体力。', '友人に会いたい。', '「友人に会いたい」ではなく「みんなと話したい」です。'), 'RESOLVED'),
    (('体力。', '同僚を手伝いたい。', '「同僚を手伝いたい」ではなく「後輩の力になりたい」です。'), 'PARTIAL'),
])
def test_prior_checkpoint_remains_readable(answers, previous):
    request = _record_answers(answers)
    now = update.prepare_emlis_meaning(request)
    old = update._prepare_emlis_meaning_from_plan_version(request, now.thread,
        questions.original_meaning_plan(now.thread), allow_weighing_revisions=False)
    assert old.checkpoint.assessment_status == previous
    assert now.checkpoint.assessment_status == 'RESOLVED'
    if previous == 'RESOLVED':
        assert now.checkpoint == old.checkpoint
    else:
        assert now.checkpoint.checkpoint_id != old.checkpoint.checkpoint_id
    restored = update.prepare_emlis_meaning(replace(request, emlis_thread=replace(request.emlis_thread,
        prepared_meaning_checkpoint_ref=old.checkpoint.checkpoint_id)))
    assert restored.checkpoint == old.checkpoint


@pytest.mark.parametrize('answers,active,removed', [
    (REVISED, ('終電に間に合うか心配です',), ('参加費',)),
    (('参加費。', '友人に会いたい。', '参加費ではなく、帰りの時間です。'), ('帰りの時間です', '友人に会いたい'), ('参加費',)),
    (('参加費。', '友人に会いたい。', '友人に会いたいのではなく、みんなと話したいです。'),
     ('参加費', 'みんなと話したいです'), ('友人に会いたい',)),
    (('参加費。', '私は友人に会いたい。', '「友人に会いたい」ではなく「みんなと話したい」です。'),
     ('参加費', 'みんなと話したい'), ('私は友人に会いたい',)),
])
def test_only_the_replaced_claim_becomes_inactive(answers, active, removed):
    now = update.prepare_emlis_meaning(_record_answers(answers))
    plan = update.build_updated_grounded_plan(now)
    index = {row.nucleus_id: row for row in plan.nuclei}
    current = [update._text(row, index, now.thread.resolver()) for row in plan.nuclei
               if row.source_fields == ('answer_text_private',)]
    assert set(current) == set(active) and set(current).isdisjoint(removed)
    item, = now.checkpoint.answer_update.updates
    assert item.operation == 'REVISE' and len(item.superseded_claim_refs) == 1


def test_correcting_a_correction_keeps_the_original_occasion():
    answers = ('体力。', '体力ではなく、体調です。', '体調ではなく、帰りの時間です。')
    now = update.prepare_emlis_meaning(_record_answers(answers))
    item, = now.checkpoint.answer_update.updates
    assert item.temporal_binding.anchor_source_ref == now.thread.answers[0].envelope.envelope_id
    prior = next(row for row in now.original_plan.nuclei if row.nucleus_id in item.superseded_claim_refs)
    assert now.thread.resolver().qualified_ref(prior.source_span_ids[0]).source_envelope_id == now.thread.answers[1].envelope.envelope_id
    plan = update.build_updated_grounded_plan(now)
    index = {row.nucleus_id: row for row in plan.nuclei}
    assert [update._text(row, index, now.thread.resolver()) for row in plan.nuclei
            if row.source_fields == ('answer_text_private',)] == ['帰りの時間です']
