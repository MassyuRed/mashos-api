"""Two grounds for *this* decision remain individually attributable after revision."""
from dataclasses import replace

import pytest

from cocolon_meaning_experience_engine import emlis_answer_update as update
from cocolon_meaning_experience_engine import emlis_question as questions
from cocolon_meaning_experience_engine.natural_reply import _answered_weighing_response
from test_emlis_combined_answer_reception import _replay
from test_emlis_comparing_two_choices import _continue
from test_emlis_concern_and_decision_follow import _input
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_q2_application import answer, run
from test_emlis_revised_weighing_answers import _record_answers

SCENE = ('前回も今回も同僚から休日出勤を頼まれた。', '前回は引き受けた。今回は断った。')
BOTH = '先約があったし、準備する時間もなかったからです。'
FIX = '「先約があった」ではなく「体調が悪かった」です。'
REST = 'ゆっくり休みたかったです。'
SECOND = '「準備する時間もなかった」ではなく「仕事が忙しかった」です。'


@pytest.mark.parametrize('tier,limit', [('free', 0), ('plus', 1), ('premium', 3)])
@pytest.mark.parametrize('answers,reasons,intent,shared', [
    (('先約があったからです。', '先約を優先したかったです。', '約束です。'), '先約があった', '先約を優先したかった', '約束'),
    ((BOTH, '先約を優先したかったです。', '無理をしないことです。'), '先約があったし、準備する時間もなかった', '先約を優先したかった', '無理をしないこと'),
    ((BOTH, FIX, REST), '体調が悪かったし、準備する時間もなかった', 'ゆっくり休みたかった', ''),
    ((BOTH, REST, FIX), '体調が悪かったし、準備する時間もなかった', 'ゆっくり休みたかった', ''),
    ((BOTH, SECOND, REST), '先約があったし、仕事が忙しかった', 'ゆっくり休みたかった', ''),
])
def test_quotation_revises_one_reason_and_does_not_answer_another_question(
        tier, limit, answers, reasons, intent, shared, natural_questions, qdb, monkeypatch):
    user, key = _input(natural_questions, qdb, tier, *SCENE, ['仕事'])
    calls = []
    owner = _replay(monkeypatch, '前回も今回も先約があったから断ったのですか？', calls)
    dto = run(owner.start(user, key))
    for i, words in enumerate(answers[:limit]):
        _question_only(dto)
        assert dto == run(owner.get(user, key)) and not calls
        prompt = dto['pending_question']['text']
        assert prompt.count('？') == 1
        if i == 0:
            assert prompt == '今回、同僚に頼まれた休日出勤を断ったのは、どんな理由からですか？'
        elif i == 1:
            assert '先約があった' in prompt and 'どうしたい' in prompt
        elif answers[1] in (FIX, SECOND):
            assert reasons in prompt and '希望' in prompt and 'どちらのとき' not in prompt
            assert answers[1].split('」')[0][1:] not in prompt
        else:
            assert 'どちらのときにも' in prompt
        dto = run(answer(owner, user, dto, words, f'answer-{i}'))
        assert dto['answer_assessment'] == 'RESOLVED' and dto['meaning_updated']
        if i + 1 < limit:
            dto = _continue(owner, user, dto)
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == limit and not dto['can_continue']
    assert dto == run(owner.get(user, key)) and len(calls) == 1
    assert [e['text'] for e in dto['timeline'] if e['kind'] == 'ANSWER'] == list(answers[:limit])
    text = dto['current_observation']['text']
    assert '休日出勤' in text and '前回は引き受けた' in text and 'とても不安' in text
    assert '？' not in text and 'ではなく' not in text
    if not limit:
        assert '今回は断った' in text and '先約' not in text
    elif limit == 1:
        assert '今回は' + answers[0].removesuffix('からです。') + 'ので断った' in text
        assert intent not in text and 'どちらのときにも' not in text
    else:
        assert '今回は' + reasons + 'ので断った' in text and intent in text
        assert ('どちらのときにも' in text) == bool(shared)
        if shared:
            assert shared in text
        else:
            assert ('先約があった' if FIX in answers else '準備する時間もなかった') not in text


@pytest.mark.parametrize('change,kept,removed,new', [
    (FIX, '準備する時間もなかった', '先約があった', '体調が悪かった'),
    (SECOND, '先約があった', '準備する時間もなかった', '仕事が忙しかった'),
])
def test_two_claims_in_a_single_span_have_separate_identity_and_one_revised_source(change, kept, removed, new):
    first = update.prepare_emlis_meaning(_record_answers((BOTH,), SCENE))
    added, = first.checkpoint.answer_update.updates
    assert len(set(added.changed_claim_refs)) == 2
    now = update.prepare_emlis_meaning(_record_answers((BOTH, REST, change), SCENE))
    item, = now.checkpoint.answer_update.updates
    assert item.operation == 'REVISE' and len(item.superseded_claim_refs) == 1
    assert item.temporal_binding.about_time == 'ORIGINAL_OCCASION'
    assert item.temporal_binding.anchor_source_ref == now.thread.original.envelope.envelope_id
    plan = update.build_updated_grounded_plan(now)
    index = {n.nucleus_id: n for n in plan.nuclei}
    current = [update._text(n, index, now.thread.resolver()) for n in plan.nuclei if n.source_fields == ('answer_text_private',)]
    assert set(current) == {kept, new, REST.rstrip('。')} and removed not in current


@pytest.mark.parametrize('wrong', [
    '「先約があった」ではなく「体調が悪かったかもしれない」です。', '「先約があった」ではなく「先約があった」です。',
    '「先約があった」ではなく「妹は疲れていた」です。', '「体調が悪かった」ではなく「仕事が忙しかった」です。',
    '「先約があった」ではなく「準備する時間がなかった」です。',
])
def test_invalid_claim_edit_does_not_silently_withdraw_a_known_reason(wrong):
    assert not questions.compared_reply_reasons([BOTH, wrong])
    now = update.prepare_emlis_meaning(_record_answers((BOTH, wrong), SCENE))
    assert not now.checkpoint.inactive_claim_refs and now.checkpoint.assessment_status == 'UNRESOLVED'


def test_matched_prompts_only_and_old_whole_answer_checkpoint_still_reads():
    request = _record_answers((BOTH,), SCENE)
    now = update.prepare_emlis_meaning(request)
    old = update._prepare_emlis_meaning_from_plan_version(request, now.thread,
        questions.original_meaning_plan(now.thread), allow_weighing_revisions=False)
    assert old.checkpoint.checkpoint_id != now.checkpoint.checkpoint_id
    restored = update.prepare_emlis_meaning(replace(request, emlis_thread=replace(request.emlis_thread,
        prepared_meaning_checkpoint_ref=old.checkpoint.checkpoint_id)))
    assert restored.checkpoint == old.checkpoint
    assert questions.compared_reply_reasons([BOTH, FIX]) == ('体調が悪かった', '準備する時間もなかった')
    assert not _answered_weighing_response({'current': dict(zip(('memo', 'memo_action'), SCENE)),
        'current_answers': [{'text': BOTH, 'ai_question_context': '前回どうして引き受けたのですか？'}]})
