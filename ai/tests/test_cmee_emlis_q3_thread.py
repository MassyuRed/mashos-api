"""Actual Q3 bodies: cumulative meaning, source time, pair composition and inverse."""

from helpers.retained_assertions import continue_assertions, retained_assertion
from dataclasses import replace
from functools import lru_cache
import pytest
from test_cmee_emlis_q1_thread import initial
from cocolon_meaning_experience_engine import MeaningExperienceEngine
from cocolon_meaning_experience_engine.emlis_thread_contracts import EmlisQuestionControlV1,SupplementalAnswerSource
from cocolon_meaning_experience_engine.emlis_answer_update import prepare_emlis_meaning,build_updated_grounded_plan
from cocolon_meaning_experience_engine.emlis_thread_surface import realize_emlis_thread_body
from cocolon_meaning_experience_engine.emlis_thread_projection import project_thread_meaning
from emlis_ai_grounded_observation_gate import evaluate_grounded_surface_body_inverse
import emlis_ai_grounded_sentence_surface as surface
from test_emlis_q3_application import qdb, qcase

MEMO='褒められたのに、嬉しくなかった。誘われたのに、悲しかった。頼まれたのに、寂しかった。'
def begin(memo=MEMO,memo_action=''):
    r=initial(memo,memo_action)
    return replace(r,emlis_thread=replace(r.emlis_thread,capability_snapshot='Q3_PREMIUM',question_control_context=EmlisQuestionControlV1(question_limit=3)))


_CURRENT_FEAR = '今は怖いという言葉を見過ごさず、小さくせずに受け止めています。'


def assert_invitation_reception(follow, *, answer=None, two_events=False, prefix=''):
    """The added feeling belongs to the invitation, never to a later request."""
    sentences = {
        (False, None): '誘われたのに、悲しさを感じたのですね。',
        (True, None): '誘われたのに、悲しさを感じ、頼まれたのに、寂しさを感じたのですね。',
        (False, '重かった'): '誘われたのに、悲しかったし、その時は重かったのですね。',
        (True, '重かった'): '誘われたのに、悲しかったし、その時は重かったし、頼まれたのに、寂しさを感じたのですね。',
        (True, '苦しかった'): '誘われたのに、悲しかったし、その時は苦しかったし、頼まれたのに、寂しさを感じたのですね。',
    }
    feeling = {'その時の重さ': '重かった', 'その時の苦しさ': '苦しかった', None: None}[answer]
    expected = prefix + sentences[two_events, feeling]
    retained_assertion(lambda: follow.startswith(expected), 'follow.startswith(expected)', lambda: (expected, follow))
    retained_assertion(lambda: follow.count('誘われた') == 1, "follow.count('誘われた') == 1")
    retained_assertion(lambda: follow.count('頼まれた') == int(two_events), "follow.count('頼まれた') == int(two_events)")
    for verb, nominal in [('重かった', '重さ'), ('苦しかった', '苦しさ')]:
        retained_assertion(lambda: follow.count(verb) == int(verb == feeling) and nominal not in follow,
                           'the active answer occurs once, and withdrawn wording is absent', lambda: (feeling, follow))


@pytest.mark.parametrize('positive,burden', [
    ('その時は嬉しかった。','その時は重かった。'),
    ('今は嬉しい。','その時は重かった。'),
    ('その時は嬉しかった。','今は怖くない。'),
])
@pytest.mark.parametrize('positive_first',[False,True])
@continue_assertions
def test_mixed_answer_follow_retains_each_event_and_existing_feeling(positive,burden,positive_first):
    answers=(positive,burden) if positive_first else (burden,positive)
    r=advance(advance(begin(),answers[0]),answers[1])
    out=MeaningExperienceEngine().generate(r);retained_assertion(lambda: (out.artifact), 'out.artifact', lambda: (out.reason_codes))
    follow=out.artifact.reception
    first, second = follow.removesuffix('。').split('。')
    shared = positive_first and positive.startswith('今は')
    joy, weight = (first, second) if shared else (second, first)
    retained_assertion(lambda: follow.index('褒められた') < follow.index('誘われた') < follow.index('頼まれた'),
                       'original event order')
    when = 'その時は嬉しかった' if positive.startswith('その時は') else '回答した時点では嬉しい'
    event = '褒められた' if positive_first else '誘われた'
    anchor = '当時、褒められたことは、嬉しさにはつながらず、' if shared else event + 'ことについて、'
    retained_assertion(lambda: joy == anchor + when + 'のですね', 'positive answer, event and time')
    burden_time = 'その時は重かった' if burden.startswith('その時は') else '回答した時点では怖くない'
    if positive_first:
        original = '' if shared else '褒められたことは、嬉しさにはつながらなかったし、'
        prefix = original + '誘われたのに、悲しかったし、'
        following = ''
    else:
        prefix = '褒められたのに、嬉しくなかったし、'
        following = '誘われたのに、悲しさを感じたし、'
    retained_assertion(lambda: weight == prefix + burden_time + 'し、' + following + '頼まれたのに、寂しさを感じたのですね',
                       'burden and all original reactions retain their events')
    p=prepare_emlis_meaning(r);plan=build_updated_grounded_plan(p)
    moves=plan.response_plan.human_reception_plan.moves
    positive_id = 'answer:s7' if positive_first else 'answer:s8'
    positive_move = next(m for m in moves if m.reception_act == 'recognize_lived_change')
    burden_move, = (m for m in moves if m.reception_act == 'stay_with_current_burden'
                    and 'nucleus:s3:reaction' in m.support_nucleus_ids)
    retained_assertion(lambda: (positive_move.target_nucleus_ids == (positive_id,)), 'positive_move.target_nucleus_ids == (positive_id,)')
    retained_assertion(lambda: ('nucleus:s3:reaction' in burden_move.support_nucleus_ids), "'nucleus:s3:reaction' in burden_move.support_nucleus_ids")
    retained_assertion(lambda: (('answer:s8' if positive_first else 'answer:s7') in burden_move.support_nucleus_ids), "('answer:s8' if positive_first else 'answer:s7') in burden_move.support_nucleus_ids")
    retained_assertion(lambda: ({m.reception_act for m in moves}=={'recognize_lived_change','stay_with_current_burden'}), "{m.reception_act for m in moves} == {'recognize_lived_change', 'stay_with_current_burden'}")


@pytest.mark.parametrize('third,old,new',[
    ('「重かった」ではなく「苦しかった」です。','重かった','苦しかった'),
    ('「重かった」は誤りです。','重かった',None),
])
@continue_assertions
def test_mixed_answer_correction_or_withdrawal_keeps_the_other_answer(third,old,new):
    r=advance(advance(advance(begin(),'その時は重かった。'),'その時は嬉しかった。'),third)
    out=MeaningExperienceEngine().generate(r);retained_assertion(lambda: (out.artifact), 'out.artifact', lambda: (out.reason_codes))
    retained_assertion(lambda: (old not in out.artifact.text), 'old not in out.artifact.text')
    retained_assertion(lambda: ('誘われたことについて、その時は嬉しかったのですね。' in out.artifact.reception), "'誘われたことについて、その時は嬉しかったのですね。' in out.artifact.reception")
    if new is not None:
        retained_assertion(lambda: '褒められたのに、嬉しくなかったし、その時は' + new + 'し、' in out.artifact.reception,
                           'the correction belongs to the first event')
    else:
        retained_assertion(lambda: '褒められたことは、嬉しさにはつながらず' in out.artifact.reception,
                           'withdrawal retains the original reaction')


@continue_assertions
def test_mixed_answer_body_inverse_rejects_missing_swapped_and_changed_answers():
    p=prepare_emlis_meaning(advance(advance(begin(),'その時は重かった。'),'その時は嬉しかった。'))
    plan=build_updated_grounded_plan(p);resolver=p.thread.resolver()
    projection=project_thread_meaning(p,plan);out=realize_emlis_thread_body(p)
    sentence=surface.build_grounded_sentence_plan(plan,resolver,recovery_stage='full')
    def passes(body):
        return evaluate_grounded_surface_body_inverse(body=body.encode(),plan=plan,
            sentence_plan=sentence,resolver=resolver,selected_subjective_input=projection.selected_reception).passed
    retained_assertion(lambda: (passes(out.artifact.text)), 'passes(out.artifact.text)')
    follow=out.artifact.reception
    mutations=[follow.split('。',1)[1],
        follow.replace('誘われたのに、悲しさを感じたし、', ''),
        follow.replace('誘われたのに、悲しさを感じたし', '誘われたのに、悲しさを感じるし'),
        follow.replace('その時は重かった','回答した時点では重かった'),
        follow.replace('嬉しかった','嬉しくなかった'),
        follow.replace('褒められた','TEMP').replace('誘われた','褒められた').replace('TEMP','誘われた')]
    for changed in mutations:
        retained_assertion(lambda: (changed!=follow and not passes(out.artifact.text.replace(follow,changed))), 'changed != follow and (not passes(out.artifact.text.replace(follow, changed)))')


@pytest.mark.parametrize('replacement',[
    '回答した時点では嬉しかったのですね',
    'その時は嬉しくなかったのですね',
    '嬉しかったのですね',
    '「その時は嬉しかったのですね」',
])
@continue_assertions
def test_positive_answer_time_and_source_are_checked_without_replay(replacement):
    p=prepare_emlis_meaning(advance(advance(begin(),'その時は重かった。'),'その時は嬉しかった。'))
    plan=build_updated_grounded_plan(p);resolver=p.thread.resolver();projection=project_thread_meaning(p,plan)
    result=realize_emlis_thread_body(p)
    sentence=surface.build_grounded_sentence_plan(plan,resolver,recovery_stage='full')
    body=result.artifact.text.replace('その時は嬉しかったのですね',replacement)
    from types import SimpleNamespace
    from unittest.mock import patch
    assert body != result.artifact.text
    changed = result.artifact.reception.replace('その時は嬉しかったのですね', replacement)
    with patch('emlis_ai_grounded_observation_gate.replay_source_grounded_human_reception_from_plan',
               return_value=SimpleNamespace(text=changed)), patch(
            'emlis_ai_grounded_human_reception._author_source_grounded_reception_clauses',
            side_effect=AssertionError('no replay')):
        inverse=evaluate_grounded_surface_body_inverse(body=body.encode(),plan=plan,sentence_plan=sentence,
            resolver=resolver,selected_subjective_input=projection.selected_reception)
    retained_assertion(lambda: (not inverse.passed), 'not inverse.passed')
    positive, = (m for m in plan.response_plan.human_reception_plan.moves if m.reception_act == 'recognize_lived_change')
    failure = ('body_inverse_positive_answer_source_time_missing:' if replacement.startswith('「')
               else 'body_inverse_reception_finite_duty_unverified:')
    retained_assertion(lambda: failure + positive.move_id in inverse.failure_codes,
                       'independent positive answer duty')


def test_mixed_shared_claim_partition_keeps_complete_disjoint_source_contributions():
    import emlis_ai_grounded_human_reception as hr
    p=prepare_emlis_meaning(advance(advance(begin(),'その時は重かった。'),'その時は嬉しかった。'))
    plan=build_updated_grounded_plan(p);projection=project_thread_meaning(p,plan)
    selected=projection.selected_reception;left,right=selected.decisions
    assert left.projected_claim_ref==right.projected_claim_ref
    assert left.subjective_proposition==right.subjective_proposition
    assert set(left.selected_contribution_refs).isdisjoint(right.selected_contribution_refs)
    all_refs={r.contribution_ref for r in left.basis_rows}
    assert set(left.selected_contribution_refs)|set(right.selected_contribution_refs)==all_refs
    wrong=hr.identify_selected_subjective_reception_decision(replace(left,decision_ref='',
        selected_contribution_refs=right.selected_contribution_refs))
    altered=hr.identify_selected_subjective_reception_input(replace(selected,input_ref='',decisions=(wrong,right)))
    from cocolon_meaning_experience_engine.emlis_thread_surface import _bind_expression
    reception=plan.response_plan.human_reception_plan
    expressions=tuple(_bind_expression(plan,p.thread.resolver(),replace(projection,selected_reception=altered),m,'FINITE') for m in reception.moves)
    sentence=surface.build_grounded_sentence_plan(plan,p.thread.resolver(),recovery_stage='full')
    clauses=next(l.reception_clause_plans for l in sentence.lines if l.binding.line_role=='human_follow')
    with pytest.raises(hr.GroundedHumanReceptionSurfaceError):
        hr.realize_source_grounded_human_reception(reception,expressions,{n.nucleus_id:n for n in plan.nuclei},
            p.thread.resolver(),plan=plan,recovery_stage='full',clause_plans=clauses,selected_subjective_input=altered)

def advance(req,text):
    e=MeaningExperienceEngine();out=e.generate(req);assert out.artifact and out.question,out.reason_codes
    q,t=out.question,req.emlis_thread;control=t.question_control_context;n=len(t.answers)+1
    a=SupplementalAnswerSource('answer-'+str(n),t.thread_id,q.question_id,n,t.original_source_ref,text,f'2026-09-{10+n:02}T01:00:00Z')
    t=replace(t,answers=(*t.answers,a),current_round=n,prepared_meaning_checkpoint_ref=None,
      question_control_context=replace(control,pending_question=q,asked_target_refs=(*control.asked_target_refs,q.decision.target_ref),issued_count=n,issued_questions=(*control.issued_questions,q)))
    r=replace(req,emlis_thread=t);cp=e.prepare_emlis_update(r)
    return replace(r,emlis_thread=replace(t,prepared_meaning_checkpoint_ref=cp.checkpoint_id))


@continue_assertions
def test_three_distinct_answers_preserve_every_pair_and_end():
    r=begin()
    for count,text in enumerate(['その時は重かった。','その時は怖かった。','その時は苦しかった。'],1):
        r=advance(r,text)
        current=MeaningExperienceEngine().generate(r);retained_assertion(lambda: (current.artifact), 'current.artifact', lambda: (current.reason_codes))
        follow=current.artifact.reception
        duties = ('褒められたのに、嬉しくなかったし、その時は重かった',
                  '誘われたのに、悲しかったし、その時は怖かった',
                  '頼まれたのに、寂しかったし、その時は苦しかった')
        for duty in duties[:count]:
            retained_assertion(lambda: follow.count(duty + 'のですね。') == 1, duty)
        retained_assertion(lambda: follow.count('のですね。') == count + int(count < 3),
                           'answered events have separate sentences and remaining reactions stay grouped')
    out=MeaningExperienceEngine().generate(r);retained_assertion(lambda: (out.artifact), 'out.artifact', lambda: (out.reason_codes))
    retained_assertion(lambda: (all(x in out.artifact.observation for x in ['褒められた','誘われた','頼まれた','重かった','怖かった','苦しかった'])), "all((x in out.artifact.observation for x in ['褒められた', '誘われた', '頼まれた', '重かった', '怖かった', '苦しかった']))")
    retained_assertion(lambda: (out.question is None), 'out.question is None')
    p=prepare_emlis_meaning(r);retained_assertion(lambda: (len(p.checkpoint.accepted_update_refs)==3), 'len(p.checkpoint.accepted_update_refs) == 3')


def test_later_correction_preserves_previous_answer_time_and_subject():
    r=advance(begin(),'今は重い。')
    r=advance(r,'「重い」ではなく「軽い」です。')
    prepared=prepare_emlis_meaning(r);update=prepared.checkpoint.answer_update.updates[0]
    assert update.temporal_binding.about_time=='ANSWER_TIME'
    assert update.temporal_binding.anchor_source_ref==prepared.thread.answers[0].envelope.envelope_id
    out=MeaningExperienceEngine().generate(r);assert out.artifact,out.reason_codes
    assert '先の回答時点' in out.artifact.observation and '軽い' in out.artifact.reception
    assert '重い' not in out.artifact.text
    plan=build_updated_grounded_plan(prepared);index={n.nucleus_id:n for n in plan.nuclei}
    assert any(e.type=='evaluation_about_event' and e.to_nucleus_id==prepared.accepted_nuclei[0].nucleus_id for e in plan.relations)


def test_later_withdrawal_removes_earlier_answer_and_dependencies():
    r=advance(begin(),'その時は重かった。');r=advance(r,'「重かった」は誤りです。')
    p=prepare_emlis_meaning(r);out=MeaningExperienceEngine().generate(r)
    assert out.artifact,out.reason_codes
    assert '重かった' not in out.artifact.text
    assert any(x.startswith('answer:') for x in p.checkpoint.inactive_claim_refs)


def test_independent_pairs_cannot_be_crossed_by_a_surface_edit():
    p=prepare_emlis_meaning(begin());plan=build_updated_grounded_plan(p);resolver=p.thread.resolver()
    out=realize_emlis_thread_body(p);projection=project_thread_meaning(p,plan)
    sp=surface.build_grounded_sentence_plan(plan,resolver,recovery_stage='full')
    edited=out.artifact.text.replace('「嬉しくなかった」','TEMP').replace('「悲しかった」','「嬉しくなかった」').replace('TEMP','「悲しかった」')
    assert not evaluate_grounded_surface_body_inverse(body=edited.encode(),plan=plan,sentence_plan=sp,resolver=resolver,selected_subjective_input=projection.selected_reception).passed


def test_separate_source_fields_keep_pair_identity_in_coordinated_body():
    r=begin('褒められたのに、嬉しくなかった。','誘われたのに、悲しかった。')
    p=prepare_emlis_meaning(r);plan=build_updated_grounded_plan(p)
    sp=surface.build_grounded_sentence_plan(plan,p.thread.resolver(),recovery_stage='full')
    assert len([l for l in sp.lines if l.binding.line_role!='human_follow'])==1
    out=MeaningExperienceEngine().generate(r);assert out.artifact,out.reason_codes
    assert '褒められた' in out.artifact.observation and '誘われた' in out.artifact.observation
    assert {q.evidence.field_path for q in out.artifact.qualified_evidence_refs}>={'memo','memo_action'}


@pytest.mark.parametrize('second,fragment',[
    ('その時は重かった。','その時は重かった'),
    ('その時は私は怖かった。','その時、あなたは怖かった'),
    ('その時は少し怖かった。','その時は少し怖かった'),
    ('その時は怖くなかった。','その時は怖くなかった'),
    ('結果だけで、そこまでの苦労は見てもらえていないと思った。','その時は結果だけで、そこまでの苦労は見てもらえていないと思った'),
    ('次も同じ成果を求められるようで、重かった。','その時は次も同じ成果を求められるようで、重かった'),
])
@continue_assertions
def test_follow_keeps_each_answer_subject_and_its_entire_expression(second,fragment):
    r=advance(advance(begin(),'その時は重かった。'),second)
    out=MeaningExperienceEngine().generate(r);retained_assertion(lambda: (out.artifact), 'out.artifact', lambda: (out.reason_codes))
    follow=out.artifact.reception
    retained_assertion(lambda: '褒められたのに、嬉しくなかったし、その時は重かったのですね。' in follow, "'褒められたのに、嬉しくなかったし、その時は重かったのですね。' in follow")
    retained_assertion(lambda: '誘われたのに、悲しかったし、' + fragment + 'のですね。' in follow, "'誘われたのに、悲しかったし、' + fragment + 'のですね。' in follow")
    retained_assertion(lambda: '頼まれたのに、寂しさを感じたのですね。' in follow, "'頼まれたのに、寂しさを感じたのですね。' in follow")
    retained_assertion(lambda: ('ことへのその時に' not in follow), "'ことへのその時に' not in follow")
    retained_assertion(lambda: follow.count('のですね。') == 3, "follow.count('のですね。') == 3")


@pytest.mark.parametrize('second',['今は怖い。','その時は嬉しかった。','分からない。','その時は怖かった。別のことです。'])
def test_follow_mixed_axes_and_unresolved_parts_keep_existing_availability(second):
    r=advance(advance(begin(),'その時は重かった。'),second)
    out=MeaningExperienceEngine().generate(r)
    if second=='分からない。':
        assert out.artifact is None and out.reason_codes==('reuse_saved_observation_required',)
        assert out.body_state=='UNCHANGED'
        return
    assert out.artifact,out.reason_codes
    assert '重かった' in out.artifact.observation
    if second.startswith('今は'):
        assert '回答した時点' in out.artifact.reception
    assert '別のことです' not in out.artifact.reception


@pytest.mark.parametrize('third,old,new',[
    ('「重かった」ではなく「苦しかった」です。','重かった','苦しかった'),
    ('「重かった」は誤りです。','重かった',None),
])
@continue_assertions
def test_later_correction_or_withdrawal_preserves_other_answer_follow(third,old,new):
    r=advance(advance(advance(begin(),'その時は重かった。'),'その時は怖かった。'),third)
    out=MeaningExperienceEngine().generate(r);retained_assertion(lambda: (out.artifact), 'out.artifact', lambda: (out.reason_codes))
    retained_assertion(lambda: (old not in out.artifact.reception and '重かった' not in out.artifact.observation), "old not in out.artifact.reception and '重かった' not in out.artifact.observation")
    retained_assertion(lambda: '誘われたのに、悲しかったし、その時は怖かったのですね。' in out.artifact.reception, "'誘われたのに、悲しかったし、その時は怖かったのですね。' in out.artifact.reception")
    if new is not None:
        retained_assertion(lambda: '褒められたのに、嬉しくなかったし、その時は' + new + 'のですね。' in out.artifact.reception,
                           'corrected first answer retains its event')
    else:
        retained_assertion(lambda: '褒められたことは、嬉しさにはつながらなかったのですね。' in out.artifact.reception,
                           'original feeling remains after withdrawal')


@pytest.mark.parametrize('second',['その時は重かった。','その時は怖かった。'])
def test_repeated_event_wording_keeps_single_answer_selection_available(second):
    r=advance(advance(begin('褒められたのに、嬉しくなかった。褒められたのに、悲しかった。'),
                      'その時は重かった。'),second)
    p=prepare_emlis_meaning(r);plan=build_updated_grounded_plan(p)
    out=MeaningExperienceEngine().generate(r);assert out.artifact,out.reason_codes
    assert len(plan.response_plan.human_reception_plan.moves[0].target_nucleus_ids)==1


def test_collective_follow_inverse_requires_every_correct_subject_answer_time_pair():
    # The current original reaction retains the existing answer-only route.
    from emlis_ai_grounded_observation_gate import read_source_owned_discourse
    from unittest.mock import patch
    r=advance(advance(begin(MEMO.replace('寂しかった', '今は寂しい')),'その時は重かった。'),'その時は怖かった。')
    p=prepare_emlis_meaning(r);plan=build_updated_grounded_plan(p);resolver=p.thread.resolver()
    out=realize_emlis_thread_body(p);projection=project_thread_meaning(p,plan)
    sp=surface.build_grounded_sentence_plan(plan,resolver,recovery_stage='full')
    body=out.artifact.text;follow=out.artifact.reception;move=plan.response_plan.human_reception_plan.moves[0]
    def body_pairs(text):
        return read_source_owned_discourse(text, move, plan, resolver, projection.selected_reception)
    assert body_pairs(follow)
    mutations=[
        follow.replace('褒められた','TEMP').replace('誘われた','褒められた').replace('TEMP','誘われた'),
        follow.replace('その時は重かったし、','その時は怖かったし、'),
        follow.replace('褒められたことについて、その時は重かったし、',''),
        follow.replace('し、','。'),follow.replace('その時は','回答した時点では',1),
        follow.replace('重かった','重くなかった'),
        follow.replace('褒められたことについて、その時は重かった','「褒められたことについて、その時は重かった」'),
    ]
    for changed in mutations:
        assert changed!=follow
        altered=body.replace(follow,changed)
        # This parser must reject even without consulting the shared author.
        with patch('emlis_ai_grounded_human_reception._author_source_grounded_reception_clauses',side_effect=AssertionError('no replay')):
            assert not body_pairs(changed)
        assert not evaluate_grounded_surface_body_inverse(body=altered.encode(),plan=plan,
            sentence_plan=sp,resolver=resolver,selected_subjective_input=projection.selected_reception).passed


@pytest.mark.parametrize('grammar',['answer-slot:1:PAST_FEELING:answer_time',
                                  'answer-slot:1:BELIEF:original_occasion',
                                  'answer-slot:0:PAST_FEELING:original_occasion'])
def test_collective_follow_ir_checks_later_answer_slot_time_and_grammar(grammar):
    from cocolon_meaning_experience_engine.emlis_thread_surface import _bind_expression
    import emlis_ai_grounded_human_reception as hr
    r=advance(advance(begin(MEMO.replace('寂しかった', '今は寂しい')),'その時は重かった。'),'その時は怖かった。')
    p=prepare_emlis_meaning(r);plan=build_updated_grounded_plan(p);resolver=p.thread.resolver()
    projection=project_thread_meaning(p,plan);reception=plan.response_plan.human_reception_plan
    expression=_bind_expression(plan,resolver,projection,reception.moves[0],'FINITE')
    assert len(expression.nominalization_plan)==3
    changed=hr.identify_source_grounded_reception_expression(replace(expression,expression_ref='',
        nominalization_plan=(*expression.nominalization_plan[:2],grammar)))
    sentence=surface.build_grounded_sentence_plan(plan,resolver,recovery_stage='full')
    clauses=next(line.reception_clause_plans for line in sentence.lines if line.binding.line_role=='human_follow')
    with pytest.raises(hr.GroundedHumanReceptionSurfaceError):
        hr.realize_source_grounded_human_reception(reception,(changed,),{n.nucleus_id:n for n in plan.nuclei},resolver,
            plan=plan,recovery_stage='full',clause_plans=clauses,selected_subjective_input=projection.selected_reception)


@pytest.mark.parametrize('memo,expected',[
    ('褒められたのに、嬉しくなかった。誘われたのに、悲しかった。',
     ('褒められたことは、嬉しさにはつながらず、','誘われたのに、悲しさを感じたのですね。')),
    (MEMO,('褒められたことは、嬉しさにはつながらず、','誘われたのに、悲しさを感じ、','頼まれたのに、寂しさを感じたのですね。')),
    ('褒められたのに、嬉しくなかった。褒められたけど、悲しかった。',
     ('先に書かれた方では、褒められたことは、嬉しさにはつながらず、','後に書かれた方では、褒められたけど、悲しさを感じたのですね。')),
])
@continue_assertions
def test_initial_follow_keeps_all_received_reactions_before_an_answer(memo,expected):
    out=MeaningExperienceEngine().generate(begin(memo));retained_assertion(lambda: (out.artifact), 'out.artifact', lambda: (out.reason_codes))
    follow=out.artifact.reception
    retained_assertion(lambda: (all(part in follow for part in expected)), 'all((part in follow for part in expected))')
    retained_assertion(lambda: ([follow.index(part) for part in expected]==sorted(follow.index(part) for part in expected)), '[follow.index(part) for part in expected] == sorted((follow.index(part) for part in expected))', evaluation_errors=(ValueError,))
    retained_assertion(lambda: follow == ''.join(expected), "follow == ''.join(expected)")
    retained_assertion(lambda: (out.question is not None), 'out.question is not None')


@pytest.mark.parametrize('connector',['のに','けど','けれど','けれども'])
def test_initial_group_preserves_the_source_connective_and_negative_feeling(connector):
    memo=f'断られた{connector}、あまり悲しくなかった。誘われたのに、とても寂しかった。'
    out=MeaningExperienceEngine().generate(begin(memo));assert out.artifact,out.reason_codes
    follow=out.artifact.reception
    assert f'断られた{connector}、あまり悲しくなく、' in follow
    assert '誘われたのに、とても寂しかったのですね。' in follow
    assert '安心' not in follow


@continue_assertions
def test_initial_group_inverse_reads_every_pair_without_forward_replay():
    r=begin('褒められたけど、嬉しくなかった。誘われたのに、悲しかった。')
    prepared=prepare_emlis_meaning(r);plan=build_updated_grounded_plan(prepared);resolver=prepared.thread.resolver()
    projection=project_thread_meaning(prepared,plan);out=realize_emlis_thread_body(prepared)
    sentence=surface.build_grounded_sentence_plan(plan,resolver,recovery_stage='full')
    from emlis_ai_grounded_observation_gate import read_received_discourse
    move=plan.response_plan.human_reception_plan.moves[0]
    def check(follow):
        body=out.artifact.text.replace(out.artifact.reception,follow).encode()
        independent = read_received_discourse(follow, move, plan, resolver, projection.selected_reception)
        result=evaluate_grounded_surface_body_inverse(body=body,plan=plan,sentence_plan=sentence,
            resolver=resolver,selected_subjective_input=projection.selected_reception)
        return independent,result
    original=out.artifact.reception
    retained_assertion(lambda: (check(original)[0] and check(original)[1].passed), 'check(original)[0] and check(original)[1].passed')
    mutations=[original.replace('誘われたのに','誘われたけど'),
        original.replace('嬉しさにはつながらず','嬉しさにつながり'),
        original.replace('悲しさを感じた','悲しさを感じる'),
        original.replace('褒められたことは、嬉しさにはつながらず、',''),
        original.replace('嬉しさ','TMP').replace('悲しさ','嬉しさ').replace('TMP','悲しさ'),
        original.replace('誘われたのに、悲しさを感じた','褒められたことは、嬉しさにはつながらなかった'),
        original.replace('誘われたのに、悲しさを感じた','「誘われたのに、悲しさを感じた」')]
    for changed in mutations:
        independent,inverse=check(changed)
        retained_assertion(lambda: (changed!=original and not independent and not inverse.passed), 'changed != original and (not independent) and (not inverse.passed)')


@continue_assertions
def test_initial_group_allows_existing_answer_update_and_next_question():
    # The answered event and the next question must keep separate owners.
    request=begin();initial_out=MeaningExperienceEngine().generate(request)
    request=advance(request,'その時は重かった。')
    out=MeaningExperienceEngine().generate(request);retained_assertion(lambda: (out.artifact), 'out.artifact', lambda: (out.reason_codes))
    retained_assertion(lambda: ('褒められたのに、嬉しくなかったし、その時は重かったのですね。' in out.artifact.reception), "'褒められたのに、嬉しくなかったし、その時は重かったのですね。' in out.artifact.reception")
    retained_assertion(lambda: (initial_out.artifact.observation!=out.artifact.observation), 'initial_out.artifact.observation != out.artifact.observation')
    retained_assertion(lambda: (out.question is not None), 'out.question is not None')


@pytest.mark.parametrize('answer', ['その時は重かった。', '今は重い。', 'その時は嬉しかった。',
                                  'その時は重かった。どう表したらいいかはまだ分からない。'])
@continue_assertions
def test_answer_follow_retains_unanswered_original_reactions(answer):
    request = advance(begin(), answer)
    out = MeaningExperienceEngine().generate(request)
    retained_assertion(lambda: (out.artifact), 'out.artifact', lambda: (out.reason_codes))
    retained_assertion(lambda: ('誘われたのに、悲しさを感じ、' in out.artifact.reception), "'誘われたのに、悲しさを感じ、' in out.artifact.reception")
    retained_assertion(lambda: ('頼まれたのに、寂しさを感じたのですね。' in out.artifact.reception), "'頼まれたのに、寂しさを感じたのですね。' in out.artifact.reception")
    retained_assertion(lambda: out.artifact.reception.count('誘われたのに、悲しさを感じ、頼まれたのに、寂しさを感じたのですね。') == 1, "out.artifact.reception.count('誘われたのに、悲しさを感じ、頼まれたのに、寂しさを感じたのですね。') == 1")
    prepared = prepare_emlis_meaning(request)
    retained_assertion(lambda: (not prepared.checkpoint.inactive_claim_refs), 'not prepared.checkpoint.inactive_claim_refs')
    if prepared.checkpoint.assessment_status == 'PARTIAL':
        retained_assertion(lambda: (out.body_state == 'PARTIALLY_REFINED' and out.question is None), "out.body_state == 'PARTIALLY_REFINED' and out.question is None")
    else:
        retained_assertion(lambda: (out.question and '誘われた' in out.question.prompt_private), "out.question and '誘われた' in out.question.prompt_private")


@pytest.mark.parametrize('answer,removed,replacement', [
    ('「嬉しくなかった」ではなく「寂しかった」です。', '嬉しくなかった', '褒められた時は、寂しかったのですね。'),
    ('「嬉しくなかった」は誤りです。', '嬉しくなかった', None),
    ('あの時も本当は嬉しかった。書き方を間違えた。', '嬉しくなかった', '褒められたことについて、その時は嬉しかったのですね。'),
])
@continue_assertions
def test_original_correction_keeps_unaffected_reactions_without_reviving_old_meaning(answer, removed, replacement):
    request = advance(begin(), answer)
    prepared = prepare_emlis_meaning(request)
    retained_assertion(lambda: ('nucleus:s1:reaction' in prepared.checkpoint.inactive_claim_refs), "'nucleus:s1:reaction' in prepared.checkpoint.inactive_claim_refs")
    out = realize_emlis_thread_body(prepared)
    retained_assertion(lambda: (removed not in out.artifact.text), 'removed not in out.artifact.text')
    retained_assertion(lambda: ('誘われたのに、悲しさを感じ、' in out.artifact.reception), "'誘われたのに、悲しさを感じ、' in out.artifact.reception")
    retained_assertion(lambda: ('頼まれたのに、寂しさを感じたのですね。' in out.artifact.reception), "'頼まれたのに、寂しさを感じたのですね。' in out.artifact.reception")
    if replacement:
        retained_assertion(lambda: (replacement in out.artifact.reception), 'replacement in out.artifact.reception')


def test_retained_original_and_each_answer_keep_their_own_time_through_three_rounds():
    request = begin()
    for answer in ('その時は重かった。', '今は怖い。', 'その時は苦しかった。'):
        request = advance(request, answer)
    out = MeaningExperienceEngine().generate(request)
    assert out.artifact and not out.question
    follow = out.artifact.reception
    assert follow == ('褒められたのに、嬉しくなかったし、その時は重かったのですね。'
                      '誘われたのに、悲しかったし、回答した時点では怖いのですね。'
                      '頼まれたのに、寂しかったし、その時は苦しかったのですね。')


@continue_assertions
def test_three_mixed_answers_keep_original_burdens_and_the_positive_answer():
    request = begin()
    for answer in ('その時は重かった。', '今は嬉しい。', 'その時は怖かった。'):
        request = advance(request, answer)
    out = MeaningExperienceEngine().generate(request)
    retained_assertion(lambda: (out.artifact and not out.question), 'out.artifact and (not out.question)')
    follow = out.artifact.reception
    retained_assertion(lambda: '褒められたのに、嬉しくなかったし、その時は重かったし、' in follow, "'褒められたのに、嬉しくなかったし、その時は重かったし、' in follow")
    retained_assertion(lambda: '誘われたのに、悲しさを感じたし、頼まれたのに、寂しかったし、その時は怖かったのですね。' in follow, "'誘われたのに、悲しさを感じたし、頼まれたのに、寂しかったし、その時は怖かったのですね。' in follow")
    retained_assertion(lambda: '誘われたことについて、回答した時点では嬉しいのですね。' in follow, "'誘われたことについて、回答した時点では嬉しいのですね。' in follow")


def test_retained_group_inverse_rejects_missing_crossed_quoted_and_retimed_source_without_replay():
    from emlis_ai_grounded_observation_gate import read_received_discourse
    from unittest.mock import patch
    request = advance(advance(begin(), 'その時は重かった。'), '今は怖い。')
    prepared = prepare_emlis_meaning(request)
    plan = build_updated_grounded_plan(prepared)
    resolver = prepared.thread.resolver()
    out = realize_emlis_thread_body(prepared)
    moves = plan.response_plan.human_reception_plan.moves
    selected = project_thread_meaning(prepared, plan).selected_reception
    follow = out.artifact.reception
    def parsed(text):
        clauses = text.removesuffix('。').split('。')
        return len(clauses) == len(moves) and all(
            read_received_discourse(clause + '。', move, plan, resolver, selected) is not None
            for clause, move in zip(clauses, moves, strict=True))
    assert parsed(follow)
    mutations = [
        follow.replace('頼まれたのに、寂しさを感じたのですね。', ''),
        follow.replace('悲しかった', '寂しかった'),
        follow.replace('嬉しくなかった', '嬉しかった'),
        follow.replace('のに', 'から', 1),
        follow.replace('し、その時は重かった', ''),
        follow.replace('その時は重かった', '回答した時点では重かった'),
        follow.replace('回答した時点では怖い', 'その時は怖い'),
        follow.replace('褒められた', '別の出来事があった', 1),
        follow.replace('頼まれたのに、寂しさを感じた', '「頼まれたのに、寂しさを感じた」'),
        follow.replace('褒められた', 'TEMP').replace('誘われた', '褒められた').replace('TEMP', '誘われた'),
    ]
    for mutation in mutations:
        assert mutation != follow
        with patch('emlis_ai_grounded_human_reception._author_source_grounded_reception_clauses', side_effect=AssertionError('no replay')):
            assert not parsed(mutation)


@pytest.mark.parametrize('change', ['time', 'grammar', 'reaction_slot', 'answer_slot'])
def test_retained_group_expression_rechecks_later_slot_ownership_and_time(change):
    from cocolon_meaning_experience_engine.emlis_thread_surface import _bind_expression
    import emlis_ai_grounded_human_reception as hr
    prepared = prepare_emlis_meaning(advance(advance(begin(), 'その時は重かった。'), '今は怖い。'))
    plan = build_updated_grounded_plan(prepared)
    resolver = prepared.thread.resolver()
    projection = project_thread_meaning(prepared, plan)
    reception = plan.response_plan.human_reception_plan
    # Each event now owns a finite clause. Keep the full set of valid
    # expressions and change only the second clause's local binding.
    sentence = surface.build_grounded_sentence_plan(plan, resolver, recovery_stage='full')
    clauses = next(line.reception_clause_plans for line in sentence.lines if line.binding.line_role == 'human_follow')
    assert tuple(c.move_ids for c in clauses) == tuple((m.move_id,) for m in reception.moves)
    expressions = tuple(_bind_expression(plan, resolver, projection, move, 'FINITE') for move in reception.moves)
    expression = expressions[1]
    codes = list(expression.nominalization_plan)
    original = codes[1]
    pieces = original.split(':')
    assert pieces == ['thread-received-slot', '0', '1', 'noni', '2', 'FINITE', 'answer_time']
    if change == 'time': pieces[-1] = 'original_occasion'
    elif change == 'grammar': pieces[-2] = 'PAST_FEELING'
    elif change == 'reaction_slot': pieces[2] = pieces[4]
    else: pieces[4] = pieces[2]
    codes[1] = ':'.join(pieces)
    assert codes[1] != original
    changed = hr.identify_source_grounded_reception_expression(replace(expression, expression_ref='', nominalization_plan=tuple(codes)))
    def realize(rows):
        return hr.realize_source_grounded_human_reception(reception, rows, {n.nucleus_id:n for n in plan.nuclei}, resolver,
            plan=plan, recovery_stage='full', clause_plans=clauses, selected_subjective_input=projection.selected_reception)
    assert realize(expressions).text == realize_emlis_thread_body(prepared).artifact.reception
    with pytest.raises(hr.GroundedHumanReceptionSurfaceError):
        realize((expressions[0], changed, *expressions[2:]))


@pytest.mark.parametrize('answer,answer_phrase', [
    ('その時は嬉しかった。', '褒められたことについて、その時は嬉しかったのですね。'),
    ('今は嬉しい。', '回答した時点では嬉しいのですね。'),
    ('その時は嬉しかった。どう表したらいいかはまだ分からない。',
     '褒められたことについて、その時は嬉しかったのですね。'),
])
@pytest.mark.parametrize('q3', [False, True])
@continue_assertions
def test_single_event_positive_add_keeps_both_independent_meanings(answer, answer_phrase, q3):
    from test_cmee_emlis_q1_thread import answered
    req = begin('褒められたのに、嬉しくなかった。') if q3 else initial()
    req = advance(req, answer) if q3 else answered(answer, req)
    prepared = prepare_emlis_meaning(req)
    retained_assertion(lambda: (not prepared.checkpoint.inactive_claim_refs), 'not prepared.checkpoint.inactive_claim_refs')
    plan = build_updated_grounded_plan(prepared)
    projection = project_thread_meaning(prepared, plan)
    result = realize_emlis_thread_body(prepared)
    follow = result.artifact.reception
    original = '褒められたことは、あなたにとって嬉しさを伴わない経験だったのですね。'
    retained_assertion(lambda: follow.startswith(original), 'the original reaction stays negative')
    retained_assertion(lambda: follow == original + answer_phrase, 'the positive answer retains its own time')
    decisions = projection.selected_reception.decisions
    retained_assertion(lambda: (len(decisions) == 2 and all(d.branch == 'NORMAL' for d in decisions)), "len(decisions) == 2 and all((d.branch == 'NORMAL' for d in decisions))")
    retained_assertion(lambda: (len({d.projected_claim_ref for d in decisions}) == 2), 'len({d.projected_claim_ref for d in decisions}) == 2')
    retained_assertion(lambda: (not set(decisions[0].selected_contribution_refs) & set(decisions[1].selected_contribution_refs)), 'not set(decisions[0].selected_contribution_refs) & set(decisions[1].selected_contribution_refs)')
    retained_assertion(lambda: ({d.reception_act for d in decisions} == {'stay_with_current_burden', 'recognize_lived_change'}), "{d.reception_act for d in decisions} == {'stay_with_current_burden', 'recognize_lived_change'}")
    if '分からない' in answer:
        retained_assertion(lambda: (prepared.checkpoint.assessment_status == 'PARTIAL'), "prepared.checkpoint.assessment_status == 'PARTIAL'")


@continue_assertions
def test_single_event_positive_add_inverse_rejects_lost_or_retimed_original_and_answer():
    from test_cmee_emlis_q1_thread import answered
    prepared = prepare_emlis_meaning(answered('今は嬉しい。'))
    plan = build_updated_grounded_plan(prepared)
    resolver = prepared.thread.resolver()
    projection = project_thread_meaning(prepared, plan)
    result = realize_emlis_thread_body(prepared)
    sentence = surface.build_grounded_sentence_plan(plan, resolver, recovery_stage='full')
    def valid(follow):
        return evaluate_grounded_surface_body_inverse(
            body=result.artifact.text.replace(result.artifact.reception, follow).encode(),
            plan=plan, sentence_plan=sentence, resolver=resolver,
            selected_subjective_input=projection.selected_reception).passed
    follow = result.artifact.reception
    retained_assertion(lambda: (valid(follow)), 'valid(follow)')
    mutations = [
        follow.split('。', 1)[1], follow.split('。', 1)[0] + '。',
        follow.replace('嬉しさを伴わない', '嬉しさを伴う'),
        follow.replace('経験だった', '経験である'),
        follow.replace('回答した時点では', 'その時は'),
        follow.replace('褒められたことは', '誘われたことは'),
        follow.replace('褒められたことは、あなたにとって嬉しさを伴わない経験', '「褒められたことは、あなたにとって嬉しさを伴わない経験」'),
    ]
    for changed in mutations:
        retained_assertion(lambda: (changed != follow and not valid(changed)), 'changed != follow and (not valid(changed))')


@pytest.mark.parametrize('answer,phrase', [
    ('その時は重かった。', 'その時は重かった'),
    ('今は怖い。', '回答した時点では怖い'),
    ('今は怖くない。', '回答した時点では怖くない'),
    ('その時は重かった。どう表したらいいかはまだ分からない。', 'その時は重かった'),
])
@pytest.mark.parametrize('q3', [False, True])
@continue_assertions
def test_single_event_negative_add_preserves_original_and_answer_in_body_and_selection(answer, phrase, q3):
    from test_cmee_emlis_q1_thread import answered
    req = advance(begin('褒められたのに、嬉しくなかった。'), answer) if q3 else answered(answer)
    prepared = prepare_emlis_meaning(req)
    plan = build_updated_grounded_plan(prepared)
    projection = project_thread_meaning(prepared, plan)
    result = realize_emlis_thread_body(prepared)
    retained_assertion(lambda: (not prepared.checkpoint.inactive_claim_refs), 'not prepared.checkpoint.inactive_claim_refs')
    retained_assertion(lambda: ('嬉しくなかった' in result.artifact.observation), "'嬉しくなかった' in result.artifact.observation")
    retained_assertion(lambda: ('褒められたのに、嬉しくなかったし、' in result.artifact.reception), "'褒められたのに、嬉しくなかったし、' in result.artifact.reception")
    retained_assertion(lambda: result.artifact.reception == '褒められたのに、嬉しくなかったし、' + phrase + 'のですね。', "result.artifact.reception == '褒められたのに、嬉しくなかったし、' + phrase + 'のですね。'")
    move, = plan.response_plan.human_reception_plan.moves
    retained_assertion(lambda: (move.target_nucleus_ids == ('nucleus:s1:event',)), "move.target_nucleus_ids == ('nucleus:s1:event',)")
    retained_assertion(lambda: (move.support_nucleus_ids == ('nucleus:s1:reaction', prepared.accepted_nuclei[0].nucleus_id)), "move.support_nucleus_ids == ('nucleus:s1:reaction', prepared.accepted_nuclei[0].nucleus_id)")
    decision, = projection.selected_reception.decisions
    retained_assertion(lambda: (decision.branch == 'NORMAL'), "decision.branch == 'NORMAL'")
    retained_assertion(lambda: (len(decision.selected_contribution_refs) == 2), 'len(decision.selected_contribution_refs) == 2')
    retained_assertion(lambda: (set(decision.selected_contribution_refs) == set(decision.subjective_proposition.target_contribution_refs)), 'set(decision.selected_contribution_refs) == set(decision.subjective_proposition.target_contribution_refs)')
    if '分からない' in answer:
        retained_assertion(lambda: (prepared.checkpoint.assessment_status == 'PARTIAL'), "prepared.checkpoint.assessment_status == 'PARTIAL'")


@pytest.mark.parametrize('answer,phrase,retimed', [
    ('その時は重かった。', 'その時は重かった', '回答した時点では重かった'),
    ('今は怖い。', '回答した時点では怖い', 'その時は怖い'),
    ('今はまだよく分からない。', '回答した時点ではまだよく分からない', 'その時はまだよく分からない'),
])
@continue_assertions
def test_single_negative_add_inverse_rejects_lost_swapped_or_retimed_meanings(answer, phrase, retimed):
    from test_cmee_emlis_q1_thread import answered
    from emlis_ai_grounded_observation_gate import _body_inverse_thread_received_group
    from unittest.mock import patch
    prepared = prepare_emlis_meaning(answered(answer))
    plan = build_updated_grounded_plan(prepared)
    resolver = prepared.thread.resolver()
    projection = project_thread_meaning(prepared, plan)
    result = realize_emlis_thread_body(prepared)
    sentence = surface.build_grounded_sentence_plan(plan, resolver, recovery_stage='full')
    follow = result.artifact.reception
    def valid(changed):
        return evaluate_grounded_surface_body_inverse(
            body=result.artifact.text.replace(follow, changed).encode(), plan=plan,
            sentence_plan=sentence, resolver=resolver,
            selected_subjective_input=projection.selected_reception).passed
    retained_assertion(lambda: (valid(follow)), 'valid(follow)')
    move, = plan.response_plan.human_reception_plan.moves
    def parsed(changed):
        raw = result.artifact.text.replace(follow, changed).encode()
        witness = surface.parse_grounded_surface_body_bytes(raw)
        return tuple(_body_inverse_thread_received_group(raw, witness, row, move, plan, resolver)
                     for row in witness.sentences if row.section == 'reception')
    with patch('emlis_ai_grounded_human_reception._author_source_grounded_reception_clauses', side_effect=AssertionError('no replay')):
        retained_assertion(lambda: (any(row is not None for row in parsed(follow))), 'any((row is not None for row in parsed(follow)))')
    original = '褒められたのに、嬉しくなかった'
    mutations = [
        follow.replace(original + 'し、', ''), follow.replace('し、' + phrase, ''),
        follow.replace(original, '褒められたのに、嬉しかった'),
        follow.replace(original, '褒められたのに、嬉しくない'),
        follow.replace(phrase, retimed), follow.replace('褒められた', '誘われた'),
        follow.replace(original, '「' + original + '」'),
    ]
    if 'まだよく分からない' in follow:
        mutations.extend(follow.replace('まだよく分からない', changed)
                         for changed in ('もう分かった', 'まだよく分からなかった', '彼はまだよく分からない'))
    for changed in mutations:
        retained_assertion(lambda: (changed != follow and not valid(changed)), 'changed != follow and (not valid(changed))')
        with patch('emlis_ai_grounded_human_reception._author_source_grounded_reception_clauses', side_effect=AssertionError('no replay')):
            retained_assertion(lambda: (all(row is None for row in parsed(changed))), 'all((row is None for row in parsed(changed)))')


@pytest.mark.parametrize('answer,fragment', [
    ('今はまだよく分からない。', 'まだよく分からない'),
    ('現在は分からない。', '分からない'),
])
@pytest.mark.parametrize('q3', [False, True])
@continue_assertions
def test_current_unknown_answer_keeps_original_reaction_without_becoming_a_feeling(answer, fragment, q3):
    from test_cmee_emlis_q1_thread import answered
    req = advance(begin('褒められたのに、嬉しくなかった。'), answer) if q3 else answered(answer)
    prepared = prepare_emlis_meaning(req)
    retained_assertion(lambda: (prepared.checkpoint.assessment_status == 'RESOLVED'), "prepared.checkpoint.assessment_status == 'RESOLVED'")
    retained_assertion(lambda: (not prepared.checkpoint.inactive_claim_refs), 'not prepared.checkpoint.inactive_claim_refs')
    n, = prepared.accepted_nuclei
    retained_assertion(lambda: ((n.kind, n.semantic_frame.predicate_kind, n.semantic_frame.modality) == ('state', 'state', 'uncertain')), "(n.kind, n.semantic_frame.predicate_kind, n.semantic_frame.modality) == ('state', 'state', 'uncertain')")
    retained_assertion(lambda: (n.semantic_frame.time_scope == 'present'), "n.semantic_frame.time_scope == 'present'")
    plan = build_updated_grounded_plan(prepared)
    move, = plan.response_plan.human_reception_plan.moves
    retained_assertion(lambda: (move.target_nucleus_ids == ('nucleus:s1:event',)), "move.target_nucleus_ids == ('nucleus:s1:event',)")
    retained_assertion(lambda: (move.support_nucleus_ids == ('nucleus:s1:reaction', n.nucleus_id)), "move.support_nucleus_ids == ('nucleus:s1:reaction', n.nucleus_id)")
    result = realize_emlis_thread_body(prepared)
    retained_assertion(lambda: ('嬉しくなかった' in result.artifact.observation), "'嬉しくなかった' in result.artifact.observation")
    retained_assertion(lambda: ('褒められたのに、嬉しくなかったし、' in result.artifact.reception), "'褒められたのに、嬉しくなかったし、' in result.artifact.reception")
    retained_assertion(lambda: result.artifact.reception == '褒められたのに、嬉しくなかったし、回答した時点では' + fragment + 'のですね。', "result.artifact.reception == '褒められたのに、嬉しくなかったし、回答した時点では' + fragment + 'のですね。'")
    retained_assertion(lambda: ('反映できていない' not in result.artifact.text), "'反映できていない' not in result.artifact.text")


@pytest.mark.parametrize('q3', [False, True])
def test_unsupported_qualified_current_unknown_is_not_promoted_by_reception(q3):
    from test_cmee_emlis_q1_thread import answered
    answer = '今ははっきりわからない。'
    req = advance(begin('褒められたのに、嬉しくなかった。'), answer) if q3 else answered(answer)
    prepared = prepare_emlis_meaning(req)
    assert prepared.checkpoint.assessment_status == 'UNRESOLVED'
    assert not prepared.checkpoint.inactive_claim_refs
    assert not prepared.accepted_nuclei


@pytest.mark.parametrize('memo', [
    '今はまだよく分からない。', '現在は分からない。', '現在もまだはっきりわからない。',
    '分からない。', 'わからない。', 'まだ分からない。', 'まだよくわからない。',
])
@pytest.mark.parametrize('q3', [False, True])
def test_initial_epistemic_unknown_reaches_actual_body_without_becoming_resolved(memo, q3):
    from cocolon_meaning_experience_engine import contracts as c
    req = begin(memo) if q3 else initial(memo)
    prepared = prepare_emlis_meaning(req)
    plan = build_updated_grounded_plan(prepared)
    projection = project_thread_meaning(prepared, plan)
    unknown, = (d for d in projection.graph.owner_dispositions if d.target_unknown_ref)
    carrier = c.source_explicit_epistemic_unknown_object_ref(projection.premeaning, unknown)
    assert carrier and projection.premeaning.material_unknown_refs
    assert unknown.source_owner_disposition is c.SourceOwnerDisposition.UNKNOWN_PRESERVED_LIMITED
    assert unknown.visible_authority is c.VisibleAuthority.NONE
    assert projection.meaning_plan.subjective_claim_rows
    assert all(d.user_fact_effect == 0 for d in projection.meaning_plan.subjective_claim_rows)
    engine = MeaningExperienceEngine()
    checkpoint = engine.prepare_emlis_update(req)
    req = replace(req, emlis_thread=replace(req.emlis_thread, prepared_meaning_checkpoint_ref=checkpoint.checkpoint_id))
    result = engine.generate(req)
    assert result.body_state == 'FINAL' and result.artifact and result.question is None
    assert memo.rstrip('。') in result.artifact.observation
    assert '結論を急がずに、' + memo.rstrip('。') + 'ことを小さくせずに受け止めています。' == result.artifact.reception
    source, = (n for n in plan.nuclei if n.source_fields == ('memo',))
    assert source.semantic_frame.time_scope == ('present' if memo.startswith(('今', '現在')) else 'current_input')
    assert source.kind == source.semantic_frame.predicate_kind == 'uncertainty'
    assert source.grounding_kind == 'explicit' and source.retention == 'required'
    resolver = prepared.thread.resolver()
    sentence = surface.build_grounded_sentence_plan(plan, resolver, recovery_stage='full')
    def valid(body):
        return evaluate_grounded_surface_body_inverse(body=body.encode(), plan=plan,
            sentence_plan=sentence, resolver=resolver, selected_subjective_input=projection.selected_reception).passed
    assert valid(result.artifact.text)
    for changed in ('もう分かったことを受け止めています。', 'まだ分からなかったことを受け止めています。',
                    'まだ分からないことを小さくせずに受け止めています。'):
        assert not valid(result.artifact.text.replace(result.artifact.reception, changed))
    # The whole grammatical object must match. Matching its source as a
    # substring would incorrectly admit an added subject, time, or degree.
    from unittest.mock import patch
    nominal = memo.rstrip('。') + 'こと'
    mutations = [
        'まだ' + nominal, 'よく' + nominal, '今は' + nominal, '彼は' + nominal,
        nominal.replace('分からない', '分からなかった').replace('わからない', 'わからなかった'),
        nominal.replace('分からない', '分かった').replace('わからない', 'わかった'),
        '「' + nominal + '」', '『' + nominal + '』', nominal + 'と、' + nominal,
        '今ここに置かれた言葉',
        nominal.replace('現在も', '現在は').replace('まだ', '').replace('よく', '').replace('はっきり', ''),
    ]
    from types import SimpleNamespace
    def independent(follow):
        # Bypass only the existing writer replay equality. The body parser,
        # source/meaning checks and new whole-object matcher must still reject
        # each mutation independently of the writer's expected text.
        with patch('emlis_ai_grounded_observation_gate.replay_source_grounded_human_reception_from_plan',
                   return_value=SimpleNamespace(text=follow)), patch(
                   'emlis_ai_grounded_human_reception._author_source_grounded_reception_clauses',
                   side_effect=AssertionError('no author replay')):
            return valid(result.artifact.text.replace(result.artifact.reception, follow))
    assert independent(result.artifact.reception)
    for changed in mutations:
        if changed != nominal:
            follow = result.artifact.reception.replace(nominal, changed)
            assert not valid(result.artifact.text.replace(result.artifact.reception, follow)), changed
            assert not independent(follow), changed
    assert not independent(result.artifact.reception + memo)
    assert not independent(result.artifact.reception.replace('ことを', 'ことに'))


@pytest.mark.parametrize('memo', ['分からない。', '今はまだよく分からない。', '現在もまだはっきりわからない。'])
@pytest.mark.parametrize('q3', [False, True])
def test_current_unknown_and_separate_action_keep_both_objects(memo, q3):
    from types import SimpleNamespace
    from unittest.mock import patch
    req = (begin if q3 else initial)(memo, 'メモを書いた。')
    prepared = prepare_emlis_meaning(req)
    plan = build_updated_grounded_plan(prepared)
    projection = project_thread_meaning(prepared, plan)
    result = realize_emlis_thread_body(prepared)
    assert result.artifact, result.reason_codes
    follow = result.artifact.reception
    nominal = memo.rstrip('。') + 'こと'
    assert follow == (nominal + 'を小さくせずに受け止めています。'
                      'メモを書いたことを大切に思っています。')
    # Exercise the actual Q1 engine as well as the modern thread projector.
    # Their initial contribution shapes differ before the shared partition.
    engine = MeaningExperienceEngine()
    checkpoint = engine.prepare_emlis_update(req)
    current = replace(req, emlis_thread=replace(req.emlis_thread,
        prepared_meaning_checkpoint_ref=checkpoint.checkpoint_id))
    actual = engine.generate(current)
    assert actual.artifact, actual.reason_codes
    assert actual.body_state == 'FINAL' and actual.question is None
    assert actual.artifact.reception == follow
    assert memo.rstrip('。') in actual.artifact.observation
    moves = plan.response_plan.human_reception_plan.moves
    assert [m.reception_act for m in moves] == ['stay_with_current_burden', 'honor_concrete_effort']
    assert all(m.required and not m.support_nucleus_ids for m in moves)
    assert not set(moves[0].source_evidence_span_ids) & set(moves[1].source_evidence_span_ids)
    left, right = projection.selected_reception.decisions
    if left.projected_claim_ref == right.projected_claim_ref:
        assert left.subjective_proposition == right.subjective_proposition
        assert not set(left.selected_contribution_refs) & set(right.selected_contribution_refs)
        assert set(left.selected_contribution_refs + right.selected_contribution_refs) == set(
            left.subjective_proposition.target_contribution_refs)
        from cocolon_meaning_experience_engine.emlis_stage1_response import (
            _partition_shared_reception_move_contributions, CMEEStage1ContractError)
        def partition(rows):
            return _partition_shared_reception_move_contributions(
                rows, plan.response_plan.human_reception_plan, projection.binding)
        assigned = [left, right]
        assert partition(assigned) is assigned
        complete = left.subjective_proposition.target_contribution_refs
        full = [replace(row, selected_contribution_refs=complete) for row in assigned]
        assert [r.selected_contribution_refs for r in partition(full)] == [
            r.selected_contribution_refs for r in assigned]
        for invalid in [
            [full[0], right],
            [replace(left, selected_contribution_refs=()), right],
            [replace(left, selected_contribution_refs=right.selected_contribution_refs),
             replace(right, selected_contribution_refs=left.selected_contribution_refs)],
            [replace(left, selected_contribution_refs=(*left.selected_contribution_refs, 'foreign')), right],
            [replace(left, basis_rows=left.basis_rows[:-1]), right],
        ]:
            with pytest.raises(CMEEStage1ContractError, match='CAUSAL_TRACE_GAP'):
                partition(invalid)
    resolver = prepared.thread.resolver()
    sentence = surface.build_grounded_sentence_plan(plan, resolver, recovery_stage='full')
    def independent(changed):
        with patch('emlis_ai_grounded_observation_gate.replay_source_grounded_human_reception_from_plan',
                   return_value=SimpleNamespace(text=changed)), patch(
                   'emlis_ai_grounded_human_reception._author_source_grounded_reception_clauses',
                   side_effect=AssertionError('no author replay')):
            return evaluate_grounded_surface_body_inverse(
                body=result.artifact.text.replace(follow, changed).encode(), plan=plan,
                sentence_plan=sentence, resolver=resolver,
                selected_subjective_input=projection.selected_reception).passed
    assert independent(follow)
    for altered in ['まだ' + nominal, '今は' + nominal, '彼は' + nominal,
                    nominal.replace('ない', 'なかった'), '「' + nominal + '」',
                    nominal + 'と、' + nominal]:
        assert not independent(follow.replace(nominal, altered)), altered
    assert not independent(follow.split('。', 1)[1])
    assert not independent(follow.split('。', 1)[0] + '。')
    assert not independent(follow.replace('メモを書いた', 'メモを書かなかった'))


def test_independent_material_does_not_override_explicit_action_focus():
    import emlis_ai_grounded_observation_plan as gp
    from emlis_ai_safety_triage import classify_emlis_safety_triage_text
    prepared = prepare_emlis_meaning(begin('分からない。', 'メモを書いた。'))
    original = prepared.original_plan
    action, = (n for n in original.nuclei if n.source_fields == ('memo_action',))
    response, *_ = gp._build_response_and_policies(
        nuclei=original.nuclei, relations=original.relations,
        safety_decision=classify_emlis_safety_triage_text('分からない。 メモを書いた。'),
        complexity=original.input_profile.semantic_complexity,
        material_quality=original.input_profile.material_quality,
        include_reception_relation_support=True, final_source_fidelity=True,
        primary_focus_nucleus_ids=(action.nucleus_id,))
    assert response.human_follow_target_ids == (action.nucleus_id,)


@pytest.mark.parametrize('memo', [
    '彼は分からない。', '「分からない」と言われた。', '分からないと思った。',
    '分からない。寂しかった。', 'まだ分からない？',
])
def test_current_cognition_whole_field_witness_does_not_cover_other_source_forms(memo):
    plan = prepare_emlis_meaning(begin(memo, 'メモを書いた。')).original_plan
    for nucleus in plan.nuclei:
        if nucleus.kind == 'uncertainty':
            assert 'lexical:source_bounded_expression' not in nucleus.semantic_frame.attribute_codes


def test_initial_epistemic_unknown_requires_affected_source_and_complete_evidence():
    prepared = prepare_emlis_meaning(begin('今はまだよく分からない。'))
    boundary, = (b for b in prepared.original_plan.unknown_boundaries if b.dimension == 'source_explicit_epistemic_limit')
    for changed in (replace(boundary, evidence_span_ids=()),
                    replace(boundary, affected_nucleus_ids=()),
                    replace(boundary, affected_nucleus_ids=('nucleus:foreign',)),
                    replace(boundary, surface_policy='do_not_claim')):
        modified = replace(prepared, original_plan=replace(prepared.original_plan, unknown_boundaries=tuple(
            changed if b == boundary else b for b in prepared.original_plan.unknown_boundaries)))
        with pytest.raises(ValueError, match='emlis_thread_epistemic_unknown_source_unbound'):
            project_thread_meaning(modified, build_updated_grounded_plan(modified))


@pytest.mark.parametrize('memo', [
    '今はまだよく分からない。', '現在は分からない。', '現在もまだはっきりわからない。',
    '分からない。', 'わからない。', 'まだ分からない。', 'まだよくわからない。',
])
@pytest.mark.parametrize('q3', [False, True])
def test_current_cognition_observation_preserves_source_without_added_feeling_or_time(memo, q3):
    prepared = prepare_emlis_meaning(begin(memo) if q3 else initial(memo))
    plan = build_updated_grounded_plan(prepared)
    projection = project_thread_meaning(prepared, plan)
    result = realize_emlis_thread_body(prepared)
    observation = result.artifact.observation
    clause = memo.rstrip('。')
    assert observation == clause + 'のですね。'
    assert '感覚' not in observation and '気持ち' not in observation
    sentence = surface.build_grounded_sentence_plan(plan, prepared.thread.resolver(), recovery_stage='full')
    def valid(text):
        return evaluate_grounded_surface_body_inverse(body=text.encode(), plan=plan,
            sentence_plan=sentence, resolver=prepared.thread.resolver(),
            selected_subjective_input=projection.selected_reception).passed
    assert valid(result.artifact.text)
    mutations = [
        '今は、' + observation,
        '彼は' + observation,
        observation.replace('分からない', '分かった').replace('わからない', 'わかった'),
        observation.replace('分からない', '分からなかった').replace('わからない', 'わからなかった'),
        clause + 'という感覚が前に出ています。',
        clause + 'のですか？',
        '「' + clause + '」という感覚が前に出ています。',
        '「' + clause + '」のですね。',
        observation + observation,
        observation.replace('現在も', '現在は').replace('まだ', '').replace('はっきり', '').replace('よく', ''),
    ]
    for changed in mutations:
        if changed != observation:
            assert not valid(result.artifact.text.replace(observation, changed)), changed


@pytest.mark.parametrize('q3', [False, True])
def test_bare_unknown_without_unfinished_source_proof_is_not_promoted_by_binding(q3):
    prepared = prepare_emlis_meaning(begin('分からない。') if q3 else initial('分からない。'))
    # The real bare source now has a final-OP proof. Remove that proof to keep
    # this negative test's original purpose: binding must not invent it.
    added = {'semantic_role:limiting_unknown', 'lexical:preserve_source_predicate',
             'lexical:no_new_sensation_family'}
    plan = prepared.original_plan
    prepared = replace(prepared, original_plan=replace(plan, nuclei=tuple(
        replace(n, kind='state', semantic_frame=replace(n.semantic_frame, predicate_kind='state',
            attribute_codes=tuple(code for code in n.semantic_frame.attribute_codes if code not in added)))
        if n.source_fields == ('memo',) else n for n in plan.nuclei)))
    with pytest.raises(ValueError, match='LIMITED_RECEPTION_CAPABILITY_GAP_STOP'):
        project_thread_meaning(prepared, build_updated_grounded_plan(prepared))


@pytest.mark.parametrize('clause', ['分からない', 'わからない'])
def test_bare_cognition_proof_requires_whole_source_and_keeps_legacy_low_information(clause):
    import emlis_ai_grounded_observation_plan as gp
    prepared = prepare_emlis_meaning(begin(clause + '。'))
    original = prepared.original_plan
    nucleus, = (n for n in original.nuclei if n.source_fields == ('memo',))
    raw = dict(memo=clause + '。', memo_action='', category=['仕事'], emotions=['不安'],
               emotion_details=[dict(type='不安', strength='medium')])
    legacy = gp.build_grounded_observation_plan(raw)
    labels = tuple(n for n in original.nuclei if n.allowed_claim_scope == 'selected_label_only')
    legacy_labels = tuple(n for n in legacy.nuclei if n.allowed_claim_scope == 'selected_label_only')
    assert labels and all(n.retention == 'required' for n in legacy_labels)
    assert labels == tuple(replace(n, retention='optional') for n in legacy_labels)
    assert original.input_profile.material_quality == legacy.input_profile.material_quality
    assert original.coverage_requirements.required_nucleus_ids == (nucleus.nucleus_id,)
    span = prepared.thread.resolver().resolve(nucleus.source_span_ids[0])
    # I5 still treats these short texts as limited; only final OP may prove
    # their complete source-owned finite predicate before meaning selection.
    assert not gp._is_substantive_text_span(span)
    added = {'semantic_role:limiting_unknown', 'lexical:preserve_source_predicate',
             'lexical:no_new_sensation_family'}
    before = replace(nucleus, kind='state', semantic_frame=replace(nucleus.semantic_frame,
        predicate_kind='state', attribute_codes=tuple(c for c in nucleus.semantic_frame.attribute_codes if c not in added)))
    def projected(source, evidence=span, owner=before):
        plan = replace(original, nuclei=(owner,))
        nuclei, _ = gp._final_stage1_typed_nuclei(plan, (evidence,), normalized_input={'memo': source})
        result, = nuclei
        return result
    proven = projected(clause + '。')
    assert proven == replace(before, kind='uncertainty', semantic_frame=replace(before.semantic_frame,
        predicate_kind='uncertainty', attribute_codes=before.semantic_frame.attribute_codes + (
            'semantic_role:limiting_unknown', 'lexical:preserve_source_predicate', 'lexical:no_new_sensation_family')))
    for source in (clause + '？', clause + 'なら待つ。', clause + '。続きがある。',
                   clause + '。。', '彼は' + clause + '。', '「' + clause + '。」'):
        start = source.index(clause)
        changed = replace(span, start_index=start, end_index=start + len(clause))
        assert projected(source, changed).kind == 'state', source
    for changed in (replace(span, start_index=1), replace(span, end_index=len(clause) - 1),
                    replace(span, raw_text=clause + '。'), replace(span, source_field='answer_text_private')):
        assert projected(clause + '。', changed).kind == 'state'
    for changed in (replace(before, retention='optional'), replace(before, grounding_kind='inferred'),
                    replace(before, allowed_claim_scope='selected_label_only'),
                    replace(before, semantic_frame=replace(before.semantic_frame, actor='other')),
                    replace(before, semantic_frame=replace(before.semantic_frame, time_scope='past'))):
        assert projected(clause + '。', owner=changed).kind == 'state'
    # The original low-information label obligations stay required when the
    # whole-field proof is absent or another text owner is present.
    legacy_text, = (n for n in legacy.nuclei if n.source_fields == ('memo',))
    for source in (clause + '？', '「' + clause + '。」'):
        start = source.index(clause)
        evidence = replace(span, start_index=start, end_index=start + len(clause))
        result, _ = gp._final_stage1_typed_nuclei(legacy, (evidence,), normalized_input={'memo': source})
        assert tuple(n for n in result if n.allowed_claim_scope == 'selected_label_only') == legacy_labels
    additional = replace(legacy_text, nucleus_id='other:text', source_span_ids=('other:span',), source_fields=('memo_action',))
    result, _ = gp._final_stage1_typed_nuclei(replace(legacy, nuclei=legacy.nuclei + (additional,)),
        (span,), normalized_input={'memo': clause + '。', 'memo_action': '待つ。'})
    assert tuple(n for n in result if n.allowed_claim_scope == 'selected_label_only') == legacy_labels


def test_initial_epistemic_unknown_view_independently_rejects_lost_or_rebound_unknown():
    from cocolon_meaning_experience_engine import contracts as c
    from cocolon_meaning_experience_engine.emlis_input_specific_meaning import (
        derive_grounded_situation_view, validate_grounded_situation_view)
    prepared = prepare_emlis_meaning(begin('今はまだよく分からない。'))
    projection = project_thread_meaning(prepared, build_updated_grounded_plan(prepared))
    pre, graph = projection.premeaning, projection.graph
    view = derive_grounded_situation_view(pre)
    validate_grounded_situation_view(view, pre, graph)
    basis, = (r for r in view.basis_rows if r.material_unknown_refs)
    compatibility, = (r for r in view.compatibility_rows if r.material_unknown_refs)
    unknown, = (d for d in graph.owner_dispositions if d.target_unknown_ref)
    bookkeeping = f'node:{unknown.target_unknown_ref}@{c.CMEE_GROUNDED_GRAPH_SCHEMA_VERSION}'
    assert basis.scope_object_refs == basis.source_object_refs == (compatibility.scope_object_ref,)
    assert bookkeeping not in basis.scope_object_refs
    mutations = [replace(view, basis_rows=tuple(r for r in view.basis_rows if r != basis))]
    for altered in (replace(basis, scope_object_refs=(bookkeeping,)),
                    replace(basis, source_object_refs=(bookkeeping,)),
                    replace(basis, layer1_required_object_refs=(bookkeeping,)),
                    replace(basis, required_retention_duty_refs=('foreign:duty',)),
                    replace(basis, source_connected_relation_refs=('foreign:relation',)),
                    replace(basis, required_qualifier_refs=('actor:other',)),
                    replace(basis, source_evidence_refs=()), replace(basis, material_unknown_refs=())):
        mutations.append(replace(view, basis_rows=tuple(altered if r == basis else r for r in view.basis_rows)))
    mutations.append(replace(view, compatibility_rows=tuple(
        replace(r, material_unknown_refs=()) if r == compatibility else r for r in view.compatibility_rows)))
    for changed in mutations:
        with pytest.raises(c.CMEEStage1ContractError, match='unknown_'):
            validate_grounded_situation_view(changed, pre, graph)
    with pytest.raises(c.CMEEStage1ContractError):
        validate_grounded_situation_view(view, replace(pre, material_unknown_refs=()), graph)


def test_initial_epistemic_unknown_binding_does_not_accept_conflicting_or_missing_source_proof():
    from cocolon_meaning_experience_engine import contracts as c
    prepared = prepare_emlis_meaning(begin('今はまだよく分からない。'))
    projection = project_thread_meaning(prepared, build_updated_grounded_plan(prepared))
    pre = projection.premeaning
    unknown, = (d for d in pre.grounded_graph.owner_dispositions if d.target_unknown_ref)
    ref = c.source_explicit_epistemic_unknown_object_ref(pre, unknown)
    qualifier, = (q for q in pre.source_qualifier_rows if q.node_ref == ref)
    mutations = [replace(pre, material_unknown_refs=()),
                 replace(pre, grounded_graph=replace(pre.grounded_graph, required_owner_refs=()))]
    for extra in ('actor:other', 'time_scope:past', 'modality:asserted', 'polarity:positive', 'actor:current_user'):
        changed = replace(qualifier, qualifier_refs=qualifier.qualifier_refs + (extra,))
        mutations.append(replace(pre, source_qualifier_rows=tuple(
            changed if q == qualifier else q for q in pre.source_qualifier_rows)))
    for changed in mutations:
        assert c.source_explicit_epistemic_unknown_object_ref(changed, unknown) is None


@pytest.mark.parametrize('event_count', [1, 2, 3])
@pytest.mark.parametrize('q3', [False, True])
@continue_assertions
def test_event_withdrawal_keeps_independent_original_reaction_and_untouched_pairs(event_count, q3):
    from test_cmee_emlis_q1_thread import answered
    memo = '。'.join(MEMO.split('。')[:event_count]) + '。'
    request = begin(memo) if q3 else initial(memo)
    request = advance(request, '「褒められた」は誤りです。') if q3 else answered('「褒められた」は誤りです。', request)
    prepared = prepare_emlis_meaning(request)
    plan = build_updated_grounded_plan(prepared)
    result = realize_emlis_thread_body(prepared)
    retained_assertion(lambda: ('nucleus:s1:event' in prepared.checkpoint.inactive_claim_refs), "'nucleus:s1:event' in prepared.checkpoint.inactive_claim_refs")
    retained_assertion(lambda: ('nucleus:s1:reaction' not in prepared.checkpoint.inactive_claim_refs), "'nucleus:s1:reaction' not in prepared.checkpoint.inactive_claim_refs")
    retained_assertion(lambda: ('褒められた' not in result.artifact.text), "'褒められた' not in result.artifact.text")
    retained_assertion(lambda: ('その時は嬉しくなかったのですね。' in result.artifact.reception), "'その時は嬉しくなかったのですね。' in result.artifact.reception")
    retained_assertion(lambda: ('最初の記録からは、当時の「嬉しくなかった」という気持ちが読み取れます。' in result.artifact.observation), "'最初の記録からは、当時の「嬉しくなかった」という気持ちが読み取れます。' in result.artifact.observation")
    remaining = ('', '誘われたのに、悲しさを感じたのですね。',
                 '誘われたのに、悲しさを感じ、頼まれたのに、寂しさを感じたのですね。')
    retained_assertion(lambda: result.artifact.reception == 'その時は嬉しくなかったのですね。' + remaining[event_count-1],
                       'each remaining event keeps its original feeling')
    retained_assertion(lambda: (not any('nucleus:s1:event' in (r.from_nucleus_id, r.to_nucleus_id) for r in plan.relations)), "not any(('nucleus:s1:event' in (r.from_nucleus_id, r.to_nucleus_id) for r in plan.relations))")
    retained_assertion(lambda: (any(m.target_nucleus_ids == ('nucleus:s1:reaction',) and not m.support_nucleus_ids
               for m in plan.response_plan.human_reception_plan.moves)), "any((m.target_nucleus_ids == ('nucleus:s1:reaction',) and (not m.support_nucleus_ids) for m in plan.response_plan.human_reception_plan.moves))")


@pytest.mark.parametrize('answers,phrase', [
    (('その時は重かった。',), 'その時は重かった'),
    (('今は嬉しい。',), '回答した時点では嬉しい'),
    (('その時は重かった。', '今は怖い。'), 'その時は重かった'),
])
@continue_assertions
def test_event_withdrawal_preserves_orphan_answer_time_and_other_event_answers(answers, phrase):
    request = begin()
    for answer in (*answers, '「褒められた」は誤りです。'):
        request = advance(request, answer)
    prepared = prepare_emlis_meaning(request)
    plan = build_updated_grounded_plan(prepared)
    result = realize_emlis_thread_body(prepared)
    retained_assertion(lambda: ('褒められた' not in result.artifact.text), "'褒められた' not in result.artifact.text")
    follow = result.artifact.reception
    retained_assertion(lambda: follow.startswith('その時は嬉しくなかった') and phrase in follow,
                       'independent original and answer with their own times')
    retained_assertion(lambda: '頼まれたのに、寂しさを感じたのですね。' in follow, 'last original pair')
    if len(answers) == 2:
        retained_assertion(lambda: '誘われたのに悲しかったことと、回答した時点で怖いこと' in follow,
                           'the later answer retains the invitation')
        retained_assertion(lambda: 'その時の「嬉しくなかった」と、その時の「重かった」という気持ち' in result.artifact.observation,
                           'the two independent feelings keep their times')
    else:
        retained_assertion(lambda: '誘われたのに、悲しさを感じ、' in follow, 'unanswered invitation')
    answer_nucleus = next(n for n in plan.nuclei if n.source_fields == ('answer_text_private',))
    retained_assertion(lambda: (not any(answer_nucleus.nucleus_id in (r.from_nucleus_id, r.to_nucleus_id) for r in plan.relations)), 'not any((answer_nucleus.nucleus_id in (r.from_nucleus_id, r.to_nucleus_id) for r in plan.relations))')
    selected = project_thread_meaning(prepared, plan).selected_reception
    retained_assertion(lambda: (len(selected.decisions) == 3), 'len(selected.decisions) == 3')
    sets = [set(d.selected_contribution_refs) for d in selected.decisions]
    retained_assertion(lambda: (sum(map(len, sets)) == len(set().union(*sets))), 'sum(map(len, sets)) == len(set().union(*sets))')
    retained_assertion(lambda: (set().union(*sets) == set(selected.decisions[0].subjective_proposition.target_contribution_refs)), 'set().union(*sets) == set(selected.decisions[0].subjective_proposition.target_contribution_refs)')


@pytest.mark.parametrize('prior,old,new', [
    ((), '嬉しくなかった', '苦しかった'),
    (('その時は重かった。',), '重かった', '苦しかった'),
])
@continue_assertions
def test_revising_a_detached_claim_keeps_withdrawal_and_other_source_meanings(prior, old, new):
    request = begin()
    for answer in (*prior, '「褒められた」は誤りです。', f'「{old}」ではなく「{new}」です。'):
        request = advance(request, answer)
    prepared = prepare_emlis_meaning(request)
    result = realize_emlis_thread_body(prepared)
    retained_assertion(lambda: ('褒められた' not in result.artifact.text and old not in result.artifact.text), "'褒められた' not in result.artifact.text and old not in result.artifact.text")
    retained_assertion(lambda: ('その時は苦しかったのですね。' in result.artifact.reception), "'その時は苦しかったのですね。' in result.artifact.reception")
    retained_assertion(lambda: ('誘われたのに、悲しさを感じ、' in result.artifact.reception), "'誘われたのに、悲しさを感じ、' in result.artifact.reception")
    retained_assertion(lambda: ('頼まれたのに、寂しさを感じたのですね。' in result.artifact.reception), "'頼まれたのに、寂しさを感じたのですね。' in result.artifact.reception")
    retained_assertion(lambda: ('nucleus:s1:event' in prepared.checkpoint.inactive_claim_refs), "'nucleus:s1:event' in prepared.checkpoint.inactive_claim_refs")


def test_withdrawal_duties_over_capacity_keep_checkpoint_without_partial_body():
    request = begin()
    for answer in ('その時は重かった。', '今は嬉しい。', '「褒められた」は誤りです。'):
        request = advance(request, answer)
    outcome = MeaningExperienceEngine().generate(request)
    assert outcome.meaning_checkpoint and 'nucleus:s1:event' in outcome.meaning_checkpoint.inactive_claim_refs
    # The detached pair now shares a sentence, so all duties fit in three.
    assert outcome.body_state == 'REFINED' and outcome.artifact is not None
    assert '褒められた' not in outcome.artifact.text
    assert outcome.artifact.reception == (
        'その時は嬉しくなかったし、その時は重かったのですね。'
        '誘われたのに、悲しさを感じ、頼まれたのに、寂しさを感じたのですね。'
        '誘われたことについて、回答した時点では嬉しいのですね。')
    # Exercise the real over-budget check with a two-sentence allowance.
    from unittest.mock import patch
    with patch('emlis_ai_grounded_observation_gate.reception_effective_sentence_budget', return_value=(1, 2)):
        limited = MeaningExperienceEngine().generate(request)
    assert limited.meaning_checkpoint == outcome.meaning_checkpoint
    assert limited.body_state == 'MEANING_UPDATED_BODY_UNAVAILABLE' and limited.artifact is None


@pytest.mark.parametrize('answer,phrase', [
    ('その時は重かった。', 'その時は重かった'),
    ('今は嬉しい。', '回答した時点では嬉しい'),
])
@continue_assertions
def test_event_withdrawal_inverse_rejects_lost_retimed_or_rebound_independent_meaning(answer, phrase):
    from unittest.mock import patch
    from emlis_ai_grounded_observation_gate import read_received_discourse
    prepared = prepare_emlis_meaning(advance(advance(begin(), answer), '「褒められた」は誤りです。'))
    plan = build_updated_grounded_plan(prepared)
    resolver = prepared.thread.resolver()
    selected = project_thread_meaning(prepared, plan).selected_reception
    result = realize_emlis_thread_body(prepared)
    sentence_plan = surface.build_grounded_sentence_plan(plan, resolver, recovery_stage='full')
    follow = result.artifact.reception
    def valid(follow):
        return evaluate_grounded_surface_body_inverse(
            body=result.artifact.text.replace(result.artifact.reception, follow).encode(),
            plan=plan, sentence_plan=sentence_plan, resolver=resolver, selected_subjective_input=selected).passed
    retained_assertion(lambda: (valid(follow)), 'valid(follow)')
    for changed in (
        follow.replace('その時は嬉しくなかった', 'その時は嬉しかった'),
        follow.replace('その時は嬉しくなかった', 'その時は嬉しくない'),
        follow.replace('その時は嬉しくなかった', '「その時は嬉しくなかった」'),
        follow.replace('その時は嬉しくなかった', '褒められたのに、嬉しくなかった'),
        follow.replace(phrase, ''),
        follow.replace(phrase, '回答した時点では重かった' if phrase == 'その時は重かった' else 'その時は嬉しい'),
        follow.replace('誘われたのに、悲しさを感じ', '誘われたのに、嬉しくなかった'),
    ):
        retained_assertion(lambda: (changed != follow and not valid(changed)), 'changed != follow and (not valid(changed))')
    group = next(m for m in plan.response_plan.human_reception_plan.moves if m.support_nucleus_ids)
    def parsed(text):
        return any(read_received_discourse(clause + '。', group, plan, resolver, selected) is not None
                   for clause in text.removesuffix('。').split('。'))
    shortened = follow.replace('悲しさを感じ、頼まれたのに、寂しさを感じた', '悲しさを感じた')
    assert shortened != follow and not valid(shortened)
    with patch('emlis_ai_grounded_human_reception._author_source_grounded_reception_clauses', side_effect=AssertionError('no replay')):
        retained_assertion(lambda: parsed(follow), 'parsed(follow)')
        retained_assertion(lambda: not parsed(shortened), 'omitted final event and reaction')


@pytest.mark.parametrize('memo,experience', [
    ('何となく寂しい。なぜそう感じるのかは分からない。', '何となく寂しくて'),
    ('私は少し怖い。その理由はまだよく分からない。', 'あなたは少し怖くて'),
    ('僕はとても寂しい。その理由は分からない。', 'あなたはとても寂しくて'),
    ('人が近くにいても、自分だけ離れている感じがする。どうしてそう感じるのかがわからない。', '人が近くにいても、自分だけ離れている感じがして'),
])
@pytest.mark.parametrize('q3', [False, True])
@continue_assertions
def test_current_feeling_and_its_reason_unknown_remain_one_reception_duty(memo, experience, q3):
    req = (begin if q3 else initial)(memo, 'お茶を飲んだ。')
    prepared = prepare_emlis_meaning(req)
    plan = build_updated_grounded_plan(prepared)
    projection = project_thread_meaning(prepared, plan)
    result = realize_emlis_thread_body(prepared)
    retained_assertion(lambda: (result.artifact), 'result.artifact', lambda: (result.reason_codes))
    feeling, unknown = memo.rstrip('。').split('。')
    expected = experience + '、' + unknown + 'のですね。お茶を飲んだことを大切に思っています。'
    retained_assertion(lambda: (result.artifact.reception == expected), 'result.artifact.reception == expected')
    retained_assertion(lambda: (unknown + 'のですね。' in result.artifact.observation), "unknown + 'のですね。' in result.artifact.observation")
    engine = MeaningExperienceEngine()
    checkpoint = engine.prepare_emlis_update(req)
    current = replace(req, emlis_thread=replace(req.emlis_thread, prepared_meaning_checkpoint_ref=checkpoint.checkpoint_id))
    actual = engine.generate(current)
    assert actual.artifact, actual.reason_codes
    if q3 and unknown.startswith('その理由は'):
        assert actual.body_state == 'PRE_QUESTION' and actual.question is not None
        assert actual.question.prompt_private == f'「{feeling}」と書かれていますが、そう感じたきっかけに心当たりはありますか？'
        assert actual.question.decision.affected_meaning_refs == ('nucleus:s1',)
        assert actual.question.decision.missing_dimension == 'personal_experience_reason'
    else:
        assert actual.body_state == 'FINAL' and actual.question is None
    retained_assertion(lambda: (actual.artifact.reception == expected), 'actual.artifact.reception == expected')
    moves = plan.response_plan.human_reception_plan.moves
    retained_assertion(lambda: ([(m.reception_act, m.target_nucleus_ids, m.support_nucleus_ids) for m in moves] == [
        ('stay_with_current_burden', ('nucleus:s1',), ('nucleus:s2',)),
        ('honor_concrete_effort', ('nucleus:s3',), ())]), "[(m.reception_act, m.target_nucleus_ids, m.support_nucleus_ids) for m in moves] == [('stay_with_current_burden', ('nucleus:s1',), ('nucleus:s2',)), ('honor_concrete_effort', ('nucleus:s3',), ())]")
    retained_assertion(lambda: (all(r.retention != 'required' and r.type == 'uncertain_connection' for r in plan.relations)), "all((r.retention != 'required' and r.type == 'uncertain_connection' for r in plan.relations))")
    left, right = projection.selected_reception.decisions
    if left.projected_claim_ref == right.projected_claim_ref:
        from cocolon_meaning_experience_engine.emlis_stage1_response import _partition_shared_reception_move_contributions, CMEEStage1ContractError
        assigned = [left, right]
        def partition(rows):
            return _partition_shared_reception_move_contributions(rows, plan.response_plan.human_reception_plan, projection.binding)
        retained_assertion(lambda: (partition(assigned) is assigned), 'partition(assigned) is assigned')
        complete = left.subjective_proposition.target_contribution_refs
        retained_assertion(lambda: (not set(left.selected_contribution_refs) & set(right.selected_contribution_refs)), 'not set(left.selected_contribution_refs) & set(right.selected_contribution_refs)')
        retained_assertion(lambda: (set(left.selected_contribution_refs + right.selected_contribution_refs) == set(complete)), 'set(left.selected_contribution_refs + right.selected_contribution_refs) == set(complete)')
        full = [replace(r, selected_contribution_refs=complete) for r in assigned]
        retained_assertion(lambda: ([r.selected_contribution_refs for r in partition(full)] == [r.selected_contribution_refs for r in assigned]), '[r.selected_contribution_refs for r in partition(full)] == [r.selected_contribution_refs for r in assigned]')
        for bad in ([full[0], right], [replace(left, selected_contribution_refs=()), right],
                    [replace(left, selected_contribution_refs=right.selected_contribution_refs), replace(right, selected_contribution_refs=left.selected_contribution_refs)]):
            with pytest.raises(CMEEStage1ContractError, match='CAUSAL_TRACE_GAP'):
                partition(bad)


@pytest.mark.parametrize('memo', [
    '友達がつらい。その理由は分からない。',
    '私も少し怖い。その理由は分からない。',
    '私だけ少し怖い。その理由は分からない。',
    '私が一緒にいる友達は寂しい。その理由は分からない。',
    '私は仕事中だが彼女は寂しい。その理由は分からない。',
    '彼女は悲しい。なぜそう感じるのかは分からない。',
    '私は不安だ。その理由は分からない。',
    '「私は寂しい」と言われた。その理由は分からない。',
    '何となく寂しい？なぜそう感じるのかは分からない。',
    '何となく寂しかった。なぜそう感じるのかは分からない。',
    '何となく寂しい。その理由は分からなかった。',
    '何となく寂しい。彼がなぜそう感じるのかは分からない。',
    '何となく寂しい。少し怖い。その理由は分からない。',
])
def test_feeling_reason_group_requires_unique_current_self_owned_finite_host(memo):
    import emlis_ai_grounded_observation_plan as gp
    plan = prepare_emlis_meaning(begin(memo, 'お茶を飲んだ。')).original_plan
    assert not gp._source_feeling_reason_group(plan.nuclei, plan.relations)


@pytest.mark.parametrize('memo,experience', [
    ('何となく寂しい。なぜそう感じるのかは分からない。', '何となく寂しくて'),
    ('私は少し怖い。その理由はまだよく分からない。', 'あなたは少し怖くて'),
    ('僕はとても寂しい。その理由は分からない。', 'あなたはとても寂しくて'),
    ('人が近くにいても、自分だけ離れている感じがする。どうしてそう感じるのかがわからない。',
     '人が近くにいても、自分だけ離れている感じがして'),
])
@pytest.mark.parametrize('q3', [False, True])
def test_feeling_reason_discourse_keeps_present_experience_and_open_reason(memo, experience, q3):
    from test_cmee_emlis_received_discourse import actual, inverse
    ctx = actual(request=(begin if q3 else initial)(memo, 'お茶を飲んだ。'))
    result, plan, _, _, _ = ctx
    follow = result.artifact.reception
    unknown = memo.rstrip('。').split('。')[1]
    assert experience + '、' + unknown + 'のですね。' in follow
    assert 'ことと、' not in follow and '小さくせずに' not in follow
    assert 'お茶を飲んだことを大切に思っています。' in follow
    moves = plan.response_plan.human_reception_plan.moves
    assert [(m.target_nucleus_ids, m.support_nucleus_ids) for m in moves] == [
        (('nucleus:s1',), ('nucleus:s2',)), (('nucleus:s3',), ())]
    assert inverse(ctx, follow, without_author=True).passed


@pytest.mark.parametrize('old,new', [
    ('あなたは', '私は'), ('あなたは', '彼女は'), ('あなたは', ''),
    ('少し怖くて', 'とても怖くて'), ('少し怖くて', '少し寂しくて'),
    ('少し怖くて', '少し怖かったため'), ('少し怖くて', '少し怖くなくて'),
    ('怖くて、', '怖いから、'), ('怖くて、', '怖いのに、'),
    ('その理由', '行動の理由'), ('まだよく', ''),
    ('分からない', '分かった'), ('分からない', '分からなかった'),
    ('あなたは少し怖くて、', ''), ('その理由はまだよく分からない', ''),
    ('お茶を飲んだ', 'お茶を飲まなかった'),
])
def test_feeling_reason_discourse_rejects_actual_semantic_mutations(old, new):
    from test_cmee_emlis_received_discourse import actual, inverse
    ctx = actual(request=begin('私は少し怖い。その理由はまだよく分からない。', 'お茶を飲んだ。'))
    follow = ctx[0].artifact.reception
    changed = follow.replace(old, new)
    assert changed != follow
    assert not inverse(ctx, changed, without_author=True).passed


@pytest.mark.parametrize('ending', ['のです。', 'のだと受け取りました。'])
def test_feeling_reason_discourse_accepts_equivalent_acknowledgement(ending):
    from test_cmee_emlis_received_discourse import actual, inverse
    ctx = actual(request=begin('何となく寂しい。なぜそう感じるのかは分からない。'))
    follow = ctx[0].artifact.reception.replace('のですね。', ending)
    assert inverse(ctx, follow, without_author=True).passed


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_feeling_reason_discourse_saved_body_survives_author_free_restart(qdb, qcase, monkeypatch, tier):
    from test_emlis_q2_application import run
    user, parent, service = qcase
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    qdb.query('update public.emotions set memo=$1,memo_action=$2 where id=$3',
              ['私は少し怖い。その理由はまだよく分からない。', 'お茶を飲んだ。', parent])
    dto = run(service.start(user, parent))
    assert dto['current_observation'] is not None
    assert 'あなたは少し怖くて、その理由はまだよく分からないのですね。' in dto['current_observation']['text']
    assert 'お茶を飲んだことを大切に思っています。' in dto['current_observation']['text']
    questions = [e for e in dto['timeline'] if e['kind'] == 'QUESTION']
    if tier == 'free':
        assert (dto['state'], dto['body_state'], dto['issued_count']) == ('COMPLETED', 'FINAL', 0)
        assert dto['pending_question'] is None and not questions
    else:
        assert (dto['state'], dto['body_state'], dto['issued_count']) == ('AWAITING_ANSWER', 'PRE_QUESTION', 1)
        assert questions == [dto['pending_question']]
        assert questions[0]['text'] == '「私は少し怖い」と書かれていますが、そう感じたきっかけに心当たりはありますか？'
    monkeypatch.setattr(service.engine, 'generate', lambda *_: pytest.fail('saved text regenerated'))
    assert run(service.get(user, parent)) == dto
    assert run(service.start(user, parent)) == dto


@continue_assertions
def test_feeling_reason_body_inverse_rejects_loss_rebinding_or_closed_reason_without_author_replay():
    from types import SimpleNamespace
    from unittest.mock import patch
    memo = '私は少し怖い。その理由はまだよく分からない。'
    prepared = prepare_emlis_meaning(begin(memo, 'お茶を飲んだ。'))
    plan = build_updated_grounded_plan(prepared)
    selected = project_thread_meaning(prepared, plan).selected_reception
    result = realize_emlis_thread_body(prepared)
    retained_assertion(lambda: (result.artifact), 'result.artifact')
    resolver = prepared.thread.resolver()
    sentence_plan = surface.build_grounded_sentence_plan(plan, resolver, recovery_stage='full')
    follow = result.artifact.reception
    def independent(changed):
        with patch('emlis_ai_grounded_observation_gate.replay_source_grounded_human_reception_from_plan', return_value=SimpleNamespace(text=changed)), patch(
            'emlis_ai_grounded_human_reception._author_source_grounded_reception_clauses', side_effect=AssertionError('no author replay')):
            return evaluate_grounded_surface_body_inverse(body=result.artifact.text.replace(follow, changed).encode(),
                plan=plan, sentence_plan=sentence_plan, resolver=resolver, selected_subjective_input=selected).passed
    retained_assertion(lambda: (independent(follow)), 'independent(follow)')
    for changed in (
        follow.replace('あなたは少し怖くて、', ''), follow.replace('その理由はまだよく分からない', ''),
        follow.replace('あなたは', '私は'), follow.replace('まだよく', ''), follow.replace('分からない', '分かった'),
        follow.replace('分からない', '分からなかった'), follow.replace('その理由', '行動の理由'),
        follow.replace('怖くて、', '怖いから、'), follow.replace('あなたは少し怖くて', '私は少し怖いこと'),
        follow.replace('あなたは', '彼女は'), follow.replace('あなたは少し怖くて', '「あなたは少し怖くて」'),
        follow.replace('お茶を飲んだこと', 'お茶を飲まなかったこと'),
    ):
        retained_assertion(lambda: (changed != follow and not independent(changed)), 'changed != follow and (not independent(changed))', lambda: (changed))


@pytest.mark.parametrize('q3', [False, True])
@continue_assertions
def test_feeling_reason_group_keeps_explicit_objects_without_a_supplementary_action(q3):
    req = (begin if q3 else initial)('何となく寂しい。なぜそう感じるのかは分からない。')
    prepared = prepare_emlis_meaning(req)
    result = realize_emlis_thread_body(prepared)
    engine = MeaningExperienceEngine()
    checkpoint = engine.prepare_emlis_update(req)
    actual = engine.generate(replace(req, emlis_thread=replace(req.emlis_thread, prepared_meaning_checkpoint_ref=checkpoint.checkpoint_id)))
    retained_assertion(lambda: (result.artifact and actual.artifact), 'result.artifact and actual.artifact')
    expected = '何となく寂しくて、なぜそう感じるのかは分からないのですね。'
    retained_assertion(lambda: (result.artifact.reception == actual.artifact.reception == expected), 'result.artifact.reception == actual.artifact.reception == expected')


@pytest.mark.parametrize('memo', [
    '何となく寂しい。なぜそう感じるのかは分からない。',
    '私は少し怖い。その理由はまだよく分からない。',
    '僕はとても寂しい。その理由は分からない。',
])
@pytest.mark.parametrize('recovery_stage', surface.GROUND_RECOVERY_STAGES)
def test_limited_observation_keeps_finite_unknown_separate_from_neighboring_content(memo, recovery_stage):
    # The same admitted meaning can be rendered under limited observation.
    # Exercise every recovery stage; the existing minimal-stage rejection
    # must not collapse these three source duties into one.
    prepared = prepare_emlis_meaning(begin(memo, 'お茶を飲んだ。'))
    original = build_updated_grounded_plan(prepared)
    plan = replace(original, input_profile=replace(original.input_profile, material_quality='limited_grounding'))
    resolver = prepared.thread.resolver()
    if recovery_stage == 'minimal_grounded':
        from emlis_ai_grounded_human_reception import GroundedHumanReceptionSurfaceError
        with pytest.raises(GroundedHumanReceptionSurfaceError, match='human_reception_minimal_grounded_not_allowed'):
            surface.build_grounded_sentence_plan(plan, resolver, recovery_stage=recovery_stage)
        return
    sentence = surface.build_grounded_sentence_plan(plan, resolver, recovery_stage=recovery_stage)
    observation_lines = [line for line in sentence.lines if line.binding.line_role != 'human_follow']
    assert [line.binding.nucleus_ids for line in observation_lines] == [
        ('nucleus:s1',), ('nucleus:s2',), ('nucleus:s3',)]
    assert sentence.covered_required_nucleus_ids == original.coverage_requirements.required_nucleus_ids
    assert sentence.covered_required_relation_ids == original.coverage_requirements.required_relation_ids
    assert [line.binding.sentence_id for line in sentence.lines] == [
        f'sentence:{i}' for i in range(1, len(sentence.lines) + 1)]
    ni = {n.nucleus_id: n for n in plan.nuclei}
    ri = {r.relation_id: r for r in plan.relations}
    texts = [surface._render_final_stage1_limited_scope(line.binding, ni, ri, resolver) for line in observation_lines]
    unknown = memo.rstrip('。').split('。')[1]
    assert texts[1] == unknown + 'のですね。'
    assert all(unknown not in text for text in (texts[0], texts[2]))
    assert 'お茶を飲んだ' not in texts[0] and 'お茶を飲んだ' in texts[2]
    assert sum(text.count('今の入力では、') for text in texts) == 1
    assert texts[2] == '「お茶を飲んだ」という行動も見えます。'
    # Existing Q3 body uses the same independent source duty for this nucleus.
    actual = realize_emlis_thread_body(prepared)
    assert actual.artifact and unknown + 'のですね。' in actual.artifact.observation
    if recovery_stage == 'full':
        from types import SimpleNamespace
        from unittest.mock import patch
        # Exercise the actual initial path, including its outer core guard.
        # This does not replace that guard or reception with a test double.
        req = initial(memo, 'お茶を飲んだ。')
        engine = MeaningExperienceEngine()
        checkpoint = engine.prepare_emlis_update(req)
        outcome = engine.generate(replace(req, emlis_thread=replace(req.emlis_thread,
            prepared_meaning_checkpoint_ref=checkpoint.checkpoint_id)))
        assert outcome.artifact and outcome.body_state == 'FINAL' and outcome.question is None
        assert unknown + 'のですね。' in outcome.artifact.observation
        assert 'お茶を飲んだ' in outcome.artifact.observation
        selected = project_thread_meaning(prepared, original).selected_reception
        body = actual.artifact.text.replace(actual.artifact.observation, '\n'.join(texts))
        def valid(changed):
            # Keep the already-tested reception while isolating this changed
            # observation profile. Its selected meaning was not recomputed.
            with patch('emlis_ai_grounded_observation_gate.replay_source_grounded_human_reception_from_plan',
                       return_value=SimpleNamespace(text=actual.artifact.reception)), patch(
                    'emlis_ai_grounded_sentence_surface._source_bound_current_cognition', side_effect=AssertionError('no author replay')):
                return evaluate_grounded_surface_body_inverse(body=changed.encode(), plan=plan,
                    sentence_plan=sentence, resolver=resolver, selected_subjective_input=selected).passed
        assert valid(body)
        for changed in (
            body.replace(texts[1], ''),
            body.replace(texts[1], texts[1] + texts[1]),
            body.replace(texts[1], texts[1].replace('分からない', '分かった')),
            body.replace(texts[1], texts[1].replace('分からない', '分からなかった')),
            body.replace(texts[1], '「' + unknown + '」という、まだ分からない範囲があります。'),
            body.replace('\n'.join(texts), '\n'.join((texts[1], texts[0], texts[2]))),
        ):
            assert changed != body and not valid(changed)


def test_limited_observation_retains_unsplit_group_without_finite_unknown_proof():
    prepared = prepare_emlis_meaning(begin('何となく寂しい。なぜそう感じるのかは分からない。', 'お茶を飲んだ。'))
    original = build_updated_grounded_plan(prepared)
    plan = replace(original, input_profile=replace(original.input_profile, material_quality='limited_grounding'),
        nuclei=tuple(replace(n, semantic_frame=replace(n.semantic_frame,
            attribute_codes=tuple(code for code in n.semantic_frame.attribute_codes
                if code != 'lexical:preserve_source_predicate'))) if n.nucleus_id == 'nucleus:s2' else n
            for n in original.nuclei))
    sentence = surface.build_grounded_sentence_plan(plan, prepared.thread.resolver())
    observations = [line for line in sentence.lines if line.binding.line_role != 'human_follow']
    assert len(observations) == 1
    assert observations[0].binding.nucleus_ids == ('nucleus:s1', 'nucleus:s2', 'nucleus:s3')


@pytest.mark.parametrize('memo', [
    '嬉しい感じと怖い感じが同時にある。対象は一つではない気がする。',
    '理由はうまく説明できないけれど、嬉しい感じと緊張する感じが同時にある。対象も一つではない気がする。',
    'わけをはっきり説明できないけど、怖い感じと安心した感じがどちらもある。対象は一つではない気がする。',
])
@pytest.mark.parametrize('q3', [False, True])
def test_coexisting_current_material_keeps_both_feelings_and_tentative_target(memo, q3):
    import emlis_ai_grounded_observation_plan as gp
    request = (begin if q3 else initial)(memo, 'お茶を飲んだ。')
    prepared = prepare_emlis_meaning(request)
    plan = build_updated_grounded_plan(prepared)
    group = gp._source_current_material_group(plan.nuclei, plan.relations)
    assert len(group) == 3
    assert group[0].kind == 'reaction' and group[0].semantic_frame.polarity == 'mixed'
    assert group[1].semantic_frame.modality == 'uncertain'
    assert group[1].kind != 'uncertainty'  # An impression is not inability to know.
    assert not any(u.dimension == 'source_explicit_epistemic_limit'
                   and group[1].nucleus_id in u.affected_nucleus_ids for u in plan.unknown_boundaries)
    assert not any(r.retention == 'required' for r in plan.relations)
    result = realize_emlis_thread_body(prepared)
    assert result.artifact, result.reason_codes
    first, second = memo.rstrip('。').split('。')
    assert first.endswith('ある')
    expected = first.removesuffix('ある') + 'あり、' + second + 'のですね。'
    assert result.artifact.reception == expected + 'お茶を飲んだことを大切に思っています。'
    assert 'という制約' not in result.artifact.observation
    assert '対象は一つです' not in result.artifact.text
    engine = MeaningExperienceEngine()
    checkpoint = engine.prepare_emlis_update(request)
    actual = engine.generate(replace(request, emlis_thread=replace(request.emlis_thread,
        prepared_meaning_checkpoint_ref=checkpoint.checkpoint_id)))
    if not q3 and memo.startswith('わけを'):
        # The unchanged legacy first-person admission rejects this carrier.
        # Q3 and the common body above are independent of that older gate;
        # do not widen admission to make this capability test generate.
        assert actual.artifact is None and actual.body_state == 'UNAVAILABLE'
        assert actual.reason_codes == ('current_experiencer_or_time_scope_unsupported',)
    else:
        assert actual.artifact and actual.body_state == 'FINAL' and actual.question is None
        assert actual.artifact.reception == result.artifact.reception
    projection = project_thread_meaning(prepared, plan)
    decisions = projection.selected_reception.decisions
    assert len(decisions) == 2
    assigned = [set(d.selected_contribution_refs) for d in decisions]
    assert assigned[0] and assigned[1] and not assigned[0] & assigned[1]


@pytest.mark.parametrize('memo', [
    '友達が嬉しい感じと怖い感じが同時にある。対象は一つではない気がする。',
    '彼には嬉しい感じと怖い感じが同時にある。対象は一つではない気がする。',
    '昨日は嬉しい感じと怖い感じが同時にあった。対象は一つではない気がする。',
    '嬉しい感じと怖い感じが同時にある。対象は一つではない気がした。',
    '「嬉しい感じと怖い感じが同時にある」と言われた。対象は一つではない気がする。',
    '嬉しい感じと怖い感じが同時にあるか分からない。対象は一つではない気がする。',
    '嬉しい感じと怖い感じが同時にない。対象は一つではない気がする。',
    '嬉しい感じと怖い感じが同時にある。対象は一つではない。',
    '嬉しい感じと怖い感じが同時にある。対象は一つではない気がするが…',
    '嬉しい感じと怖い感じが同時にある。対象は一つではない気がする。まだ何かある。',
    '嬉しい感じと怖い感じと寂しい感じが同時にある。対象は一つではない気がする。',
    '嬉しい感じと怖い感じが同時にある。その理由も一つではない気がする。',
])
def test_current_material_does_not_borrow_unproved_owner_time_or_target(memo):
    import emlis_ai_grounded_observation_plan as gp
    plan = prepare_emlis_meaning(begin(memo, 'お茶を飲んだ。')).original_plan
    assert not gp._source_current_material_group(plan.nuclei, plan.relations)


def test_current_material_inverse_reads_both_objects_without_author_replay():
    from types import SimpleNamespace
    from unittest.mock import patch
    memo = '理由はうまく説明できないけれど、嬉しい感じと緊張する感じが同時にある。対象も一つではない気がする。'
    prepared = prepare_emlis_meaning(begin(memo, 'お茶を飲んだ。'))
    plan = build_updated_grounded_plan(prepared)
    result = realize_emlis_thread_body(prepared)
    assert result.artifact, result.reason_codes
    selected = project_thread_meaning(prepared, plan).selected_reception
    resolver = prepared.thread.resolver()
    sentence = surface.build_grounded_sentence_plan(plan, resolver)
    follow = result.artifact.reception
    def independent(changed):
        with patch('emlis_ai_grounded_observation_gate.replay_source_grounded_human_reception_from_plan',
                   return_value=SimpleNamespace(text=changed)), patch(
                   'emlis_ai_grounded_human_reception._author_source_grounded_reception_clauses',
                   side_effect=AssertionError('no author replay')):
            return evaluate_grounded_surface_body_inverse(body=result.artifact.text.replace(follow, changed).encode(),
                plan=plan, sentence_plan=sentence, resolver=resolver, selected_subjective_input=selected).passed
    assert independent(follow)
    for changed in (
        follow.replace('嬉しい感じと', ''), follow.replace('緊張する感じ', '寂しい感じ'),
        follow.replace('嬉しい感じと緊張する感じ', '緊張する感じと嬉しい感じ'),
        follow.replace('説明できない', '説明できる'), follow.replace('同時にあり', '同時にあった'),
        follow.replace('一つではない気がする', '一つではない'),
        follow.replace('対象も', '理由も'), follow.replace('気がする', '気がした'),
        follow.replace('あり、対象', 'あるため、対象'),
        follow.replace('あり、対象も一つではない気がする', 'ある'),
        follow.replace('お茶を飲んだこと', 'お茶を飲まなかったこと'),
    ):
        assert changed != follow and not independent(changed), changed


@pytest.mark.parametrize('focus_slot', [0, 1, 2])
def test_current_material_preserves_explicit_focus(focus_slot):
    import emlis_ai_grounded_observation_plan as gp
    from emlis_ai_safety_triage import classify_emlis_safety_triage_text
    memo = '理由はうまく説明できないけれど、嬉しい感じと緊張する感じが同時にある。対象も一つではない気がする。'
    original = prepare_emlis_meaning(begin(memo, 'お茶を飲んだ。')).original_plan
    group = gp._source_current_material_group(original.nuclei, original.relations)
    assert len(group) == 3
    focused = group[focus_slot]
    response, *_ = gp._build_response_and_policies(
        nuclei=original.nuclei, relations=original.relations,
        safety_decision=classify_emlis_safety_triage_text(memo + 'お茶を飲んだ。'),
        complexity=original.input_profile.semantic_complexity,
        material_quality=original.input_profile.material_quality,
        include_reception_relation_support=True, final_source_fidelity=True,
        primary_focus_nucleus_ids=(focused.nucleus_id,))
    assert response.human_follow_target_ids == (focused.nucleus_id,)
    assert focused.nucleus_id in response.human_reception_plan.moves[0].target_nucleus_ids


@pytest.mark.parametrize('q3', [False, True])
def test_current_material_without_action_keeps_both_explicit_objects(q3):
    memo = '嬉しい感じと怖い感じが同時にある。対象は一つではない気がする。'
    req = (begin if q3 else initial)(memo)
    prepared = prepare_emlis_meaning(req)
    out = realize_emlis_thread_body(prepared)
    expected = '嬉しい感じと怖い感じが同時にあり、対象は一つではない気がするのですね。'
    assert out.artifact and out.artifact.reception == expected
    engine = MeaningExperienceEngine()
    checkpoint = engine.prepare_emlis_update(req)
    actual = engine.generate(replace(req, emlis_thread=replace(req.emlis_thread,
        prepared_meaning_checkpoint_ref=checkpoint.checkpoint_id)))
    assert actual.artifact and actual.artifact.reception == expected and actual.question is None


def _current_material_with_requested_focus(monkeypatch, memo, action, q3, slot):
    """Exercise the existing internal focus contract before checkpoint sealing.

    There is no new public focus control. Only the selected focus is supplied;
    source recognition, meaning, sole body author, inverse and engine run live.
    """
    import emlis_ai_grounded_observation_plan as gp
    original = gp._build_response_and_policies
    def requested(**kwargs):
        group = gp._source_current_material_group(kwargs['nuclei'], kwargs['relations'])
        if group:
            kwargs['primary_focus_nucleus_ids'] = (group[slot].nucleus_id,)
        return original(**kwargs)
    monkeypatch.setattr(gp, '_build_response_and_policies', requested)
    return (begin if q3 else initial)(memo, action)


@pytest.mark.parametrize('q3', [False, True])
@pytest.mark.parametrize('action', ['', 'お茶を飲んだ。'])
@pytest.mark.parametrize('memo', [
    '嬉しい感じと怖い感じが同時にある。対象は一つではない気がする。',
    '理由はうまく説明できないけれど、嬉しい感じと緊張する感じが同時にある。対象も一つではない気がする。',
])
def test_current_material_qualification_focus_reaches_both_layers(monkeypatch, q3, action, memo):
    req = _current_material_with_requested_focus(monkeypatch, memo, action, q3, 1)
    prepared = prepare_emlis_meaning(req)
    plan = build_updated_grounded_plan(prepared)
    move = plan.response_plan.human_reception_plan.moves[0]
    index = {n.nucleus_id:n for n in plan.nuclei}
    assert plan.response_plan.human_follow_target_ids == move.target_nucleus_ids == ('nucleus:s2',)
    assert move.support_nucleus_ids == ('nucleus:s1',)
    target, support = index['nucleus:s2'], index['nucleus:s1']
    assert (target.semantic_frame.modality,target.semantic_frame.polarity) == ('uncertain','negative')
    assert (support.semantic_frame.modality,support.semantic_frame.polarity) == ('feeling','mixed')
    out = realize_emlis_thread_body(prepared)
    first, second = memo.rstrip('。').split('。')
    assert second.endswith('気がする')
    expected = second.removesuffix('気がする') + '気がして、' + first + 'のですね。'
    if action:
        expected += 'お茶を飲んだことを大切に思っています。'
    assert out.artifact and out.artifact.reception == expected
    assert first in out.artifact.observation and second in out.artifact.observation
    assert bool('お茶を飲んだこと' in out.artifact.reception) == bool(action)
    engine=MeaningExperienceEngine()
    checkpoint=engine.prepare_emlis_update(req)
    actual=engine.generate(replace(req,emlis_thread=replace(req.emlis_thread,
        prepared_meaning_checkpoint_ref=checkpoint.checkpoint_id)))
    assert actual.artifact and actual.artifact.reception == out.artifact.reception
    assert actual.question is None


def test_current_material_qualification_inverse_rejects_changes_without_author_replay(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import patch
    memo='嬉しい感じと怖い感じが同時にある。対象は一つではない気がする。'
    req=_current_material_with_requested_focus(monkeypatch,memo,'お茶を飲んだ。',True,1)
    prepared=prepare_emlis_meaning(req);plan=build_updated_grounded_plan(prepared)
    out=realize_emlis_thread_body(prepared);follow=out.artifact.reception
    selected=project_thread_meaning(prepared,plan).selected_reception
    resolver=prepared.thread.resolver();sentence=surface.build_grounded_sentence_plan(plan,resolver)
    def independent(changed):
        with patch('emlis_ai_grounded_observation_gate.replay_source_grounded_human_reception_from_plan',
                   return_value=SimpleNamespace(text=changed)),patch(
                   'emlis_ai_grounded_human_reception._author_source_grounded_reception_clauses',
                   side_effect=AssertionError('no author replay')):
            return evaluate_grounded_surface_body_inverse(body=out.artifact.text.replace(follow,changed).encode(),
                plan=plan,sentence_plan=sentence,resolver=resolver,selected_subjective_input=selected).passed
    assert independent(follow)
    for changed in (
        follow.replace('一つではない気がして、','一つではなく、'),
        follow.replace('気がして、','気がしたけれど、'),
        follow.replace('対象は','理由は'),
        follow.replace('嬉しい感じと',''),
        follow.replace('怖い感じ','寂しい感じ'),
        follow.replace('同時にある','同時にあった'),
        follow.replace('気がして、嬉しい感じと怖い感じが同時にある','気がする'),
        follow.replace('対象は一つではない気がして、',''),
        follow.replace('気がして、嬉しい','気がするから、嬉しい'),
        follow.replace('お茶を飲んだこと','お茶を飲まなかったこと'),
    ):
        assert changed != follow and not independent(changed)


def test_current_material_focus_ir_cannot_swap_roles_or_status(monkeypatch):
    import emlis_ai_grounded_human_reception as hr
    memo='嬉しい感じと怖い感じが同時にある。対象は一つではない気がする。'
    req=_current_material_with_requested_focus(monkeypatch,memo,'お茶を飲んだ。',True,1)
    prepared=prepare_emlis_meaning(req);plan=build_updated_grounded_plan(prepared)
    reception=plan.response_plan.human_reception_plan;move=reception.moves[0]
    ir=hr._project_source_grounded_reception_move_realization(reception,move,
        {n.nucleus_id:n for n in plan.nuclei},prepared.thread.resolver(),
        plan=plan,recovery_stage='full',clause_form='FINITE')
    assert hr._source_current_material_group_ir_text(ir)
    for bad in (
        replace(ir,modality='feeling',polarity='mixed'),
        replace(ir,nominalization_plan=(*ir.nominalization_plan[:-1],'source-current-material:0:1')),
        replace(ir,semantic_profiles=tuple(reversed(ir.semantic_profiles))),
        replace(ir,semantic_fragments=tuple(reversed(ir.semantic_fragments))),
        replace(ir,context_slots=()),
    ):
        with pytest.raises(hr.GroundedHumanReceptionSurfaceError):
            hr._source_current_material_group_ir_text(bad)


def test_nominal_constraint_inverse_preserves_source_and_unfinished_tail_without_author_replay():
    from types import SimpleNamespace
    from unittest.mock import patch
    memo = '全部、ちょっと無理。どこからかというとまだ…'
    prepared = prepare_emlis_meaning(begin(memo, 'お茶を飲んだ。'))
    plan = build_updated_grounded_plan(prepared)
    result = realize_emlis_thread_body(prepared)
    assert result.artifact, result.reason_codes
    follow = result.artifact.reception
    assert '全部、ちょっと無理という言葉を小さくせずに受け止めています。' in follow
    assert 'どこからかというとまだ…' in result.artifact.observation
    assert 'どこから' not in follow
    selected = project_thread_meaning(prepared, plan).selected_reception
    resolver = prepared.thread.resolver()
    sentence = surface.build_grounded_sentence_plan(plan, resolver)

    def independent(changed_follow, changed_observation=None):
        body = result.artifact.text.replace(follow, changed_follow)
        if changed_observation is not None:
            body = body.replace(result.artifact.observation, changed_observation)
        with patch('emlis_ai_grounded_observation_gate.replay_source_grounded_human_reception_from_plan',
                   return_value=SimpleNamespace(text=changed_follow)), patch(
                   'emlis_ai_grounded_human_reception._author_source_grounded_reception_clauses',
                   side_effect=AssertionError('no author replay')):
            return evaluate_grounded_surface_body_inverse(body=body.encode(), plan=plan,
                sentence_plan=sentence, resolver=resolver, selected_subjective_input=selected).passed

    assert independent(follow)
    mutations = {
        'degree': follow.replace('ちょっと', 'とても'),
        'constraint_cancellation': follow.replace('無理という', '無理ではないという'),
        'foreign_owner': follow.replace('全部、ちょっと無理', '弟には全部、ちょっと無理'),
        'source_omission': follow.replace('全部、', ''),
        'unfinished_completion': follow.replace('という言葉を', 'という言葉と、どこからかはまだ分からないことを'),
        'new_cause': follow.replace('全部、ちょっと無理', 'お茶を飲んだことが原因で、全部、ちょっと無理'),
        'action_negation': follow.replace('お茶を飲んだこと', 'お茶を飲まなかったこと'),
    }
    for name, changed in mutations.items():
        assert changed != follow and not independent(changed), name
    completed = result.artifact.observation.replace('どこからかというとまだ…', 'どこからかはまだ分からない')
    assert completed != result.artifact.observation and not independent(follow, completed)


@pytest.mark.parametrize('memo', [
    '弟には全部、ちょっと無理。',
    '弟が全部、ちょっと無理と言った。',
    '「全部、ちょっと無理」と言われた。',
    '全部、ちょっと無理だった。',
    '全部、ちょっと無理ではない。',
    '全部、ちょっと無理かもしれない。',
    '無理の予定を見た。',
    '全部、ちょっと無理？',
    '全部、ちょっと無理…',
    '全部、ちょっと無理。と弟が言ったけど…',
    '全部、ちょっと無理。それは嘘だけど…',
    '全部、ちょっと無理。というのはまだ…',
    '全部、ちょっと無理。昨日はまだ…',
    '全部、ちょっと無理。彼には…',
    '全部、ちょっと無理。どこがつらいかはまだ…',
    '全部、ちょっと無理。どこからかというとまだ分からない。',
    '全部、ちょっと無理。どこからかというとまだ…？',
])
def test_nominal_constraint_source_proof_rejects_changed_scope_or_completion(memo):
    prepared = prepare_emlis_meaning(begin(memo, 'お茶を飲んだ。'))
    plan = build_updated_grounded_plan(prepared)
    assert not any('lexical:source_nominal_constraint_clause' in n.semantic_frame.attribute_codes
                   or 'lexical:source_unfinished_utterance_clause' in n.semantic_frame.attribute_codes
                   for n in plan.nuclei)


def _assert_nominal_constraint_actual_contract(first, with_tail, action, q3, plan, direct, actual):
    tail_text = 'どこからかというとまだ…'
    assert direct.artifact is not None, direct.reason_codes
    expected = first + 'という言葉を小さくせずに受け止めています。'
    if action:
        expected += 'お茶を飲んだことを大切に思っています。'
    assert direct.artifact.reception == expected
    assert actual.question is None
    if not q3 and first == 'どれも、もう限界':
        # The unchanged legacy Q1 first-person admission rejects this carrier.
        # Common body and Q3 coverage do not mean Q1 admission was widened.
        assert actual.artifact is None and actual.body_state == 'UNAVAILABLE'
        assert actual.reason_codes == ('current_experiencer_or_time_scope_unsupported',)
    else:
        assert actual.artifact is not None, actual.reason_codes
        assert actual.body_state == 'FINAL'
        assert actual.artifact.reception == direct.artifact.reception

    # Q1 may use its existing limited observation. Check both observations for
    # the complete source parts; do not require identical recovery-stage prose.
    artifacts = (direct.artifact,) + ((actual.artifact,) if actual.artifact else ())
    for artifact in artifacts:
        assert first in artifact.observation
        assert bool('お茶を飲んだ' in artifact.observation) == bool(action)
        assert bool('お茶を飲んだ' in artifact.reception) == bool(action)
        assert bool(tail_text in artifact.observation) == with_tail
        assert tail_text not in artifact.reception
        assert all(x not in artifact.text for x in (
            'どこからか分からない', '理由が分からない', 'まだ説明できない'))

    first_move = plan.response_plan.human_reception_plan.moves[0]
    first_nucleus = next(n for n in plan.nuclei
        if 'lexical:source_nominal_constraint_clause' in n.semantic_frame.attribute_codes)
    assert plan.response_plan.human_follow_target_ids == first_move.target_nucleus_ids == (first_nucleus.nucleus_id,)
    assert first_move.reception_act == 'stay_with_current_burden'
    assert not first_move.support_nucleus_ids
    assert len(plan.response_plan.human_reception_plan.moves) == 1 + bool(action)
    assert first_nucleus.kind == first_nucleus.semantic_frame.predicate_kind == 'constraint'
    assert (first_nucleus.semantic_frame.actor, first_nucleus.semantic_frame.modality,
            first_nucleus.semantic_frame.polarity, first_nucleus.semantic_frame.time_scope) == (
                'current_user', 'possibility', 'negative', 'current_input')
    tails = [n for n in plan.nuclei
        if 'lexical:source_unfinished_utterance_clause' in n.semantic_frame.attribute_codes]
    assert len(tails) == int(with_tail)
    if tails:
        tail = tails[0]
        assert tail.nucleus_id not in first_move.target_nucleus_ids + first_move.support_nucleus_ids
        assert tail.retention == 'required' and tail.grounding_kind == 'explicit'
        assert tail.kind != 'uncertainty'


@pytest.mark.parametrize('q3', [False, True])
@pytest.mark.parametrize('action', ['', 'お茶を飲んだ。'])
@pytest.mark.parametrize('with_tail', [False, True])
@pytest.mark.parametrize('first', ['全部、ちょっと無理', 'どれも、もう限界'])
def test_nominal_constraint_actual_body_keeps_complete_clause_and_unfinished_tail(first, with_tail, action, q3):
    memo = first + '。' + ('どこからかというとまだ…' if with_tail else '')
    req = (begin if q3 else initial)(memo, action)
    prepared = prepare_emlis_meaning(req)
    plan = build_updated_grounded_plan(prepared)
    direct = realize_emlis_thread_body(prepared)
    engine = MeaningExperienceEngine()
    checkpoint = engine.prepare_emlis_update(req)
    actual = engine.generate(replace(req, emlis_thread=replace(req.emlis_thread,
        prepared_meaning_checkpoint_ref=checkpoint.checkpoint_id)))
    _assert_nominal_constraint_actual_contract(first, with_tail, action, q3, plan, direct, actual)


# Public compositional grammar examples, independent of private product cases.
TEMPORAL_MEMOS = (
    '今の原因が同じかはわからない。現在は横になると軽くなり、なお疲れも残っている。',
    '現在は少し楽になり、今も緊張が残っています。今日のきっかけが同じかもまだ分からない。',
    '以前に疲れがあった時を思い出したけど、今の原因が同じかはわからない。現在は横になると軽くなり、なお疲れも残っている。',
)


@pytest.mark.parametrize('memo', TEMPORAL_MEMOS)
@pytest.mark.parametrize('q3', [False, True])
@pytest.mark.parametrize('action', ['', 'お茶を飲んだ。'])
def test_temporal_material_keeps_current_unknown_and_relief_residue(memo, q3, action):
    import emlis_ai_grounded_observation_plan as gp
    req = (begin if q3 else initial)(memo, action)
    prepared = prepare_emlis_meaning(req)
    plan = build_updated_grounded_plan(prepared)
    group = gp._source_current_material_group(plan.nuclei, plan.relations)
    assert len(group) == 2 + bool(action)
    current, unknown = group[:2]
    assert (current.kind, current.semantic_frame.modality, current.semantic_frame.polarity) == ('change', 'fact', 'mixed')
    assert (unknown.kind, unknown.semantic_frame.modality, unknown.semantic_frame.polarity) == ('uncertainty', 'uncertain', 'negative')
    assert not any(u.dimension == 'source_explicit_epistemic_limit'
                   and current.nucleus_id in u.affected_nucleus_ids for u in plan.unknown_boundaries)
    assert all(r.type == 'uncertain_connection' and r.retention != 'required' for r in plan.relations)
    out = realize_emlis_thread_body(prepared)
    assert out.artifact, out.reason_codes
    resolver = prepared.thread.resolver()
    first, second = memo.rstrip('。').split('。')
    current_text, unknown_text = (first, second) if first.startswith('現在は') else (second, first)
    assert [resolver.resolve(n.source_span_ids[0]).raw_text for n in group[:2]] == [current_text, unknown_text]
    assert current_text.endswith(('残っています', '残っている'))
    assert unknown_text.endswith(('わからない', '分からない'))
    # The pair alone starts with the first source. Beside an independent
    # action the mixed change leads, with uncertainty still in its own scope.
    unknown_first = not action and first == unknown_text
    target, support = (unknown, current) if unknown_first else (current, unknown)
    move = plan.response_plan.human_reception_plan.moves[0]
    assert move.target_nucleus_ids == (target.nucleus_id,) and move.support_nucleus_ids == (support.nucleus_id,)
    change = current_text.replace('残っています', '残っている')
    if unknown_first:
        expected = unknown_text.removesuffix('ない') + 'ず、' + change + 'のですね。'
    else:
        expected = change.removesuffix('いる') + 'いて、' + unknown_text + 'のですね。'
    if action:
        expected += 'お茶を飲んだことを大切に思っています。'
    assert out.artifact.reception == expected
    assert 'いますこと' not in out.artifact.reception
    assert unknown_text + 'のですね。' in out.artifact.observation
    assert 'という感覚' not in out.artifact.observation
    assert bool('お茶を飲んだこと' in out.artifact.reception) == bool(action)
    selected = project_thread_meaning(prepared, plan).selected_reception
    assigned = [set(d.selected_contribution_refs) for d in selected.decisions]
    assert len(assigned) == 1 + bool(action) and all(assigned)
    if action:
        assert not assigned[0] & assigned[1]
    engine = MeaningExperienceEngine()
    checkpoint = engine.prepare_emlis_update(req)
    actual = engine.generate(replace(req, emlis_thread=replace(req.emlis_thread,
        prepared_meaning_checkpoint_ref=checkpoint.checkpoint_id)))
    if not q3 and memo != TEMPORAL_MEMOS[1]:
        # Preserve the existing first-person admission boundary. The common
        # body and Q3 capability do not bypass legacy Q1 source admission.
        assert actual.artifact is None and actual.body_state == 'UNAVAILABLE'
        assert actual.reason_codes == ('current_experiencer_or_time_scope_unsupported',)
    else:
        assert actual.artifact and actual.artifact.reception == out.artifact.reception
        assert actual.question is None and actual.body_state == 'FINAL'


@pytest.mark.parametrize('memo', [
    '友達は今の原因が同じかはわからない。現在は横になると軽くなり、なお疲れも残っている。',
    '今の原因が同じかはわからない。彼女は現在は横になると軽くなり、なお疲れも残っている。',
    '「今の原因が同じかはわからない」と言われた。現在は横になると軽くなり、なお疲れも残っている。',
    '今の原因が同じかはわかる。現在は横になると軽くなり、なお疲れも残っている。',
    '昨日の原因が同じかはわからなかった。現在は横になると軽くなり、なお疲れも残っている。',
    '今の原因が同じかはわからない。昨日は横になると軽くなり、なお疲れも残っていた。',
    '今の原因が同じかはわからない。現在は横になると軽くなり、なお疲れも残っていない。',
    '今の原因が同じかはわからない。現在は横になると軽くなり、なお疲れも残っているか分からない。',
    '今の原因が同じかはわからない。現在は横になると軽くなり、なお疲れも残っている。まだ続きがある。',
    '今の原因が同じかはわからない。現在は横になると軽くなり、なお疲れも残っているが…',
    '今の原因が同じかはわからない。',
    '現在は横になると軽くなり、なお疲れも残っている。',
])
def test_temporal_material_requires_complete_pair_and_explicit_scope(memo):
    import emlis_ai_grounded_observation_plan as gp
    plan = prepare_emlis_meaning(begin(memo, 'お茶を飲んだ。')).original_plan
    assert not gp._source_temporal_material_group(plan.nuclei, plan.relations)
    assert not any(c.startswith('lexical:source_temporal_') for n in plan.nuclei
                   for c in n.semantic_frame.attribute_codes)


@pytest.mark.parametrize('slot', [1, 2])
def test_temporal_material_respects_existing_requested_focus(monkeypatch, slot):
    req = _current_material_with_requested_focus(monkeypatch, TEMPORAL_MEMOS[0], 'お茶を飲んだ。', True, slot)
    prepared = prepare_emlis_meaning(req)
    plan = build_updated_grounded_plan(prepared)
    first = plan.response_plan.human_reception_plan.moves[0]
    assert first.target_nucleus_ids == (('nucleus:s1',) if slot == 1 else ('nucleus:s3',))
    out = realize_emlis_thread_body(prepared)
    assert out.artifact, out.reason_codes
    if slot == 1:
        expected = ('今の原因が同じかはわからず、現在は横になると軽くなり、なお疲れも残っているのですね。'
                    'お茶を飲んだことを大切に思っています。')
    else:
        expected = ('お茶を飲んだことを見過ごさず、大切に受け止めています。'
                    '現在は横になると軽くなり、なお疲れも残っていて、今の原因が同じかはわからないのですね。')
    assert out.artifact.reception == expected


@pytest.mark.parametrize('unknown_focus', [False, True])
def test_temporal_material_inverse_rejects_scope_changes_without_author_replay(monkeypatch, unknown_focus):
    from types import SimpleNamespace
    from unittest.mock import patch
    memo = TEMPORAL_MEMOS[2]
    req = (_current_material_with_requested_focus(monkeypatch, memo, 'お茶を飲んだ。', True, 1)
           if unknown_focus else begin(memo, 'お茶を飲んだ。'))
    prepared = prepare_emlis_meaning(req)
    plan = build_updated_grounded_plan(prepared)
    out = realize_emlis_thread_body(prepared)
    assert out.artifact, out.reason_codes
    selected = project_thread_meaning(prepared, plan).selected_reception
    resolver = prepared.thread.resolver()
    sentence = surface.build_grounded_sentence_plan(plan, resolver)
    def independent(body):
        follow = body.split('Emlisから：', 1)[1].strip()
        with patch('emlis_ai_grounded_observation_gate.replay_source_grounded_human_reception_from_plan',
                   return_value=SimpleNamespace(text=follow)), patch(
                   'emlis_ai_grounded_human_reception._author_source_grounded_reception_clauses',
                   side_effect=AssertionError('no author replay')):
            return evaluate_grounded_surface_body_inverse(body=body.encode(), plan=plan,
                sentence_plan=sentence, resolver=resolver, selected_subjective_input=selected).passed
    assert independent(out.artifact.text)
    for old, new in (
        ('以前に疲れがあった時', '現在も疲れている時'),
        ('思い出した', '想像した'), ('今の原因が同じかはわからない', '今の原因は分からない'),
        ('わからない', 'わかる'), ('横になると', '横になったから'),
        ('軽くなり', '軽くならず'), ('なお疲れも残っている', '疲れはもうない'),
        ('わからず、', 'わからないので、') if unknown_focus else ('残っていて、', '残っているため、'),
        ('お茶を飲んだ', 'お茶を飲まなかった'),
    ):
        changed = out.artifact.text.replace(old, new)
        assert changed != out.artifact.text and not independent(changed), (old, new)
    # Mutate just the finite reception, leaving the observation untouched.
    follow = out.artifact.reception
    for old, new in (
        ('わからず、', 'わかり、') if unknown_focus else ('わからない', 'わかる'),
        ('今の原因が同じかは', '今の原因は'),
        ('なお疲れも残ってい', 'もう疲れは消えてい'),
    ):
        changed = follow.replace(old, new, 1)
        assert changed != follow and not independent(out.artifact.text.replace(follow, changed)), (old, new)


def test_temporal_material_polite_attributive_is_checked_without_author_replay():
    from types import SimpleNamespace
    from unittest.mock import patch
    prepared = prepare_emlis_meaning(begin(TEMPORAL_MEMOS[1]))
    plan = build_updated_grounded_plan(prepared)
    out = realize_emlis_thread_body(prepared)
    assert out.artifact and '今も緊張が残っていて、今日のきっかけが同じかもまだ分からないのですね。' in out.artifact.reception
    resolver = prepared.thread.resolver()
    sentence = surface.build_grounded_sentence_plan(plan, resolver)
    selected = project_thread_meaning(prepared, plan).selected_reception
    def independent(follow):
        with patch('emlis_ai_grounded_observation_gate.replay_source_grounded_human_reception_from_plan',
                   return_value=SimpleNamespace(text=follow)), patch(
                   'emlis_ai_grounded_human_reception._author_source_grounded_reception_clauses',
                   side_effect=AssertionError('no author replay')):
            return evaluate_grounded_surface_body_inverse(
                body=out.artifact.text.replace(out.artifact.reception, follow).encode(),
                plan=plan, sentence_plan=sentence, resolver=resolver, selected_subjective_input=selected).passed
    assert independent(out.artifact.reception)
    for ending in ('残っていますこと', '残っていた', '残っていなくて'):
        changed = out.artifact.reception.replace('残っていて', ending)
        assert changed != out.artifact.reception and not independent(changed)


# A tentative comparison and the negative degree of asserting a conclusion
# have different hosts. Neither permits recovery certainty or a new unknown.
PROVISIONAL_DEGREE_MEMOS = (
    '以前より軽くなった気がするけれど、まだ平気と言えるほどではない。',
    'さっきより楽になった気もするけど、すっかり回復したと言えるほどではない。',
    '昨日より楽になった気はしますけれど、もう元気と言えるほどではありません。',
    'さっきより軽くなった気がするけど、もう大丈夫と言い切れるほどではない。',
)


@pytest.mark.parametrize('memo', PROVISIONAL_DEGREE_MEMOS)
@pytest.mark.parametrize('action', ['', 'お茶を飲んだ。'])
@pytest.mark.parametrize('q3', [False, True])
def test_provisional_degree_actual_body_keeps_both_hosts_before_separate_action(memo, action, q3):
    import re
    req = (begin if q3 else initial)(memo, action)
    prepared = prepare_emlis_meaning(req)
    plan = build_updated_grounded_plan(prepared)
    direct = realize_emlis_thread_body(prepared)
    engine = MeaningExperienceEngine()
    checkpoint = engine.prepare_emlis_update(req)
    actual = engine.generate(replace(req, emlis_thread=replace(req.emlis_thread,
        prepared_meaning_checkpoint_ref=checkpoint.checkpoint_id)))
    assert direct.artifact and actual.artifact, (direct.reason_codes, actual.reason_codes)
    assert actual.question is None and actual.body_state == 'FINAL'
    raw = memo.rstrip('。')
    finite = re.sub(r'(気[がはも])します', r'\1する', raw)
    finite = re.sub(r'ありません$', 'ない', finite)
    expected = raw + 'という言葉を小さくせずに受け止めています。'
    if action:
        expected += 'お茶を飲んだことを大切に思っています。'
    for artifact in (direct.artifact, actual.artifact):
        assert artifact.reception == expected
        assert finite + 'のですね。' in artifact.observation
        assert bool('お茶を飲んだ' in artifact.observation) == bool(action)
        assert all(value not in artifact.text for value in (
            'という感覚', 'という変化', '理由が分からない', 'もう大丈夫です', '回復しました'))
    target = next(n for n in plan.nuclei if 'memo' in n.source_fields)
    frame = target.semantic_frame
    assert (target.kind, target.grounding_kind, target.retention) == ('change', 'explicit', 'required')
    assert (frame.actor, frame.modality, frame.polarity, frame.time_scope) == (
        'current_user', 'fact', 'mixed', 'current_input')
    assert not any(n.kind == 'uncertainty' and 'memo' in n.source_fields for n in plan.nuclei)
    moves = plan.response_plan.human_reception_plan.moves
    assert len(moves) == 1 + bool(action)
    assert moves[0].target_nucleus_ids == (target.nucleus_id,)
    assert moves[0].reception_act == 'stay_with_current_burden'
    assert not any(move.support_nucleus_ids for move in moves)
    if action:
        action_target = next(n for n in plan.nuclei if 'memo_action' in n.source_fields)
        assert moves[1].target_nucleus_ids == (action_target.nucleus_id,)
        assert not any(r.retention == 'required' and r.type != 'uncertain_connection'
                       and {r.from_nucleus_id, r.to_nucleus_id} == {target.nucleus_id, action_target.nucleus_id}
                       for r in plan.relations)


@pytest.mark.parametrize('memo', [
    '私は以前より静かになった気がするけれど、もう安心だと言えるほどではない。',
    '弟は以前より軽くなった気がするけど、もう平気と言えるほどではない。',
    '「以前より軽くなった気がするけど、もう平気と言えるほどではない」と言われた。',
    '以前より軽くなった気がしたけど、もう平気と言えるほどではない。',
    '以前より軽くなったけど、もう平気と言えるほどではない。',
    '以前より軽くなった気がするけど、もう平気と言える。',
    '以前より軽くなった気がするけど、もう平気と言えるほどではなかった。',
    '以前より軽くなった気がするけど、もう平気と言えるほどではないかもしれない。',
    '以前より軽くなった気がするけど、もう平気と言えるほどではない？',
    '以前より軽くなった気がするけど、もう平気と言えるほどではない…',
    '以前より軽くなった気がするけど、もう平気と言えるほどではない。と弟が言った。',
    '以前より軽くなった気がするけど、もう平気と言えるほどではない。どこからかはまだ…',
    '前より楽な気はするけど、まだ重さが残っている。',
    '明日は以前より軽くなった気がするけど、もう平気と言えるほどではない。',
])
def test_provisional_degree_requires_complete_current_user_and_host_scopes(memo):
    plan = build_updated_grounded_plan(prepare_emlis_meaning(begin(memo, 'お茶を飲んだ。')))
    assert not any('lexical:source_provisional_degree' in n.semantic_frame.attribute_codes for n in plan.nuclei)


@pytest.mark.parametrize('memo', [PROVISIONAL_DEGREE_MEMOS[2], PROVISIONAL_DEGREE_MEMOS[3]])
def test_provisional_degree_inverse_rejects_host_changes_without_author_replay(memo):
    from types import SimpleNamespace
    from unittest.mock import patch
    prepared = prepare_emlis_meaning(begin(memo, 'お茶を飲んだ。'))
    plan = build_updated_grounded_plan(prepared)
    out = realize_emlis_thread_body(prepared)
    assert out.artifact, out.reason_codes
    resolver = prepared.thread.resolver()
    sentence = surface.build_grounded_sentence_plan(plan, resolver)
    selected = project_thread_meaning(prepared, plan).selected_reception
    def independent(body):
        with patch('emlis_ai_grounded_observation_gate.replay_source_grounded_human_reception_from_plan',
                   return_value=SimpleNamespace(text=out.artifact.reception)), patch(
                   'emlis_ai_grounded_human_reception._author_source_grounded_reception_clauses',
                   side_effect=AssertionError('no author replay')):
            return evaluate_grounded_surface_body_inverse(body=body.encode(), plan=plan,
                sentence_plan=sentence, resolver=resolver, selected_subjective_input=selected).passed
    assert independent(out.artifact.text)
    # Mutate either observation or reception independently; the other layer
    # cannot compensate for a missing hedge, negation, owner or comparison.
    for section in ('observation', 'reception'):
        original = getattr(out.artifact, section)
        for old, new in (
            ('より', 'と同じくらい'), ('気がする', ''), ('気はする', ''), ('気はします', ''),
            ('ではない', 'です'), ('ではありません', 'です'),
            ('気がする', '気がした'), ('気はする', '気はした'),
            ('気はします', '気はしました'), ('という言葉', 'という確かな事実'),
            ('お茶を飲んだ', 'お茶を飲まなかった'),
        ):
            if old in original:
                changed = out.artifact.text.replace(original, original.replace(old, new))
                assert not independent(changed), (section, old, new)
        changed = out.artifact.text.replace(original, '弟は' + original)
        assert not independent(changed), section


def test_provisional_degree_does_not_exempt_assurances_outside_negative_source(monkeypatch):
    import cocolon_meaning_experience_engine.emlis_thread_surface as thread_surface
    import emlis_ai_grounded_observation_gate as gate
    captured = {}
    original_gate = thread_surface.evaluate_grounded_observation_gate
    def capture(**kwargs):
        captured.update(kwargs)
        return original_gate(**kwargs)
    monkeypatch.setattr(thread_surface, 'evaluate_grounded_observation_gate', capture)
    out = realize_emlis_thread_body(prepare_emlis_meaning(begin(PROVISIONAL_DEGREE_MEMOS[3])))
    assert out.artifact and original_gate(**captured).public_observation_status == 'passed'
    for assurance in ('もう大丈夫です。', '安全です。'):
        raw = captured['surface_result']
        changed = replace(raw, text=raw.text + assurance)
        result = gate.evaluate_grounded_observation_gate(**{**captured, 'surface_result': changed})
        assert result.public_observation_status == 'rejected'
        assert 'reception_safety_or_resolution_guarantee_added' in result.rejection_reasons


# A tentative target appraisal and an explicit evaluation of an alternative
# retain their contrast. Neither is a new unknown or a performed action.
APPRAISAL_CONTRAST_MEMOS = (
    '説明が長かったかもしれない。でも省くのも違う。',
    '判断が厳しかったかも知れない。でも引き下がるのは違う。',
)


@pytest.mark.parametrize('memo', APPRAISAL_CONTRAST_MEMOS)
@pytest.mark.parametrize('action', ['', 'お茶を飲んだ。'])
@pytest.mark.parametrize('q3', [False, True])
def test_appraisal_contrast_preserves_two_evaluations_and_independent_action(memo, action, q3):
    import emlis_ai_grounded_observation_plan as gp
    req = (begin if q3 else initial)(memo, action)
    prepared = prepare_emlis_meaning(req)
    plan = build_updated_grounded_plan(prepared)
    group = gp._source_appraisal_contrast_group(plan.nuclei, plan.relations)
    assert len(group) == 2 + bool(action)
    assert (group[0].semantic_frame.modality, group[1].semantic_frame.modality) == ('uncertain', 'fact')
    moves = plan.response_plan.human_reception_plan.moves
    assert len(moves) == 1 + bool(action)
    assert (moves[0].target_nucleus_ids, moves[0].support_nucleus_ids) == (
        (group[0].nucleus_id,), (group[1].nucleus_id,))
    contrast = next(r for r in plan.relations if r.type == 'contrast')
    assert contrast.retention == 'required' and contrast.grounding_kind == 'user_stated_relation'
    assert contrast.relation_id in plan.coverage_requirements.required_relation_ids
    if action:
        assert moves[1].target_nucleus_ids == (group[2].nucleus_id,)
        assert not moves[1].support_nucleus_ids
    direct = realize_emlis_thread_body(prepared)
    engine = MeaningExperienceEngine()
    checkpoint = engine.prepare_emlis_update(req)
    actual = engine.generate(replace(req, emlis_thread=replace(req.emlis_thread,
        prepared_meaning_checkpoint_ref=checkpoint.checkpoint_id)))
    assert direct.artifact and actual.artifact, (direct.reason_codes, actual.reason_codes)
    assert actual.question is None
    first, second = memo.rstrip('。').split('。でも')
    for artifact in (direct.artifact, actual.artifact):
        assert all(part in section for part in (first, second)
                   for section in (artifact.observation, artifact.reception))
        assert bool('お茶を飲んだ' in artifact.reception) == bool(action)
        assert not any(x in artifact.reception for x in ('結論を急がず', '分からない', 'あなたの説明', 'あなたの判断'))


@pytest.mark.parametrize('q3', [False, True])
@pytest.mark.parametrize('focus', [0, 1, 2])
def test_appraisal_contrast_respects_existing_explicit_focus(monkeypatch, q3, focus):
    req = _current_material_with_requested_focus(monkeypatch, APPRAISAL_CONTRAST_MEMOS[0], 'お茶を飲んだ。', q3, focus)
    prepared = prepare_emlis_meaning(req)
    plan = build_updated_grounded_plan(prepared)
    expected = ('nucleus:s1', 'nucleus:s3', 'nucleus:s4')[focus]
    assert plan.response_plan.human_follow_target_ids == (expected,)
    assert plan.response_plan.human_reception_plan.moves[0].target_nucleus_ids == (expected,)
    direct = realize_emlis_thread_body(prepared)
    engine = MeaningExperienceEngine()
    checkpoint = engine.prepare_emlis_update(req)
    actual = engine.generate(replace(req, emlis_thread=replace(req.emlis_thread,
        prepared_meaning_checkpoint_ref=checkpoint.checkpoint_id)))
    assert direct.artifact and actual.artifact, (direct.reason_codes, actual.reason_codes)
    for part in ('説明が長かったかもしれない', '省くのも違う', 'お茶を飲んだ'):
        assert part in direct.artifact.reception and part in actual.artifact.reception


@pytest.mark.parametrize('memo', [
    '弟の説明が長かったかもしれない。でも省くのも違う。',
    '「説明が長かったかもしれない。でも省くのも違う」と聞いた。',
    '説明が長かったかもしれないと思った。でも省くのも違う。',
    '説明が長かった。でも省くのも違う。',
    '説明が長かったかもしれない。でも省くのも違うかもしれない。',
    '説明が長かったかもしれない。でも省くのも違った。',
    '説明が長かったかもしれない。でも省くのも…',
    '説明が長かったかもしれない。でも省くのも違う。転居の時期も迷う。',
    '説明が長かったかもしれない。でも省くのも違うと弟は言った。',
    '説明が長かったかもしれない。でも弟は省くのも違うと思う。',
    '声が高かったかもしれない。でも友人が断るのも違う。',
    '声が高かったかもしれない。でも彼が受け入れるのも違う。',
    '声が高かったかもしれない。でも聞かれたら帰るのも違う。',
    '彼の声が高かったかもしれない。でも黙って受け入れるのも違う。',
])
def test_appraisal_contrast_does_not_promote_other_hosts_or_incomplete_material(memo):
    plan = build_updated_grounded_plan(prepare_emlis_meaning(begin(memo, 'お茶を飲んだ。')))
    assert not any('lexical:source_appraisal_tentative' in n.semantic_frame.attribute_codes for n in plan.nuclei)


@pytest.mark.parametrize('memo', APPRAISAL_CONTRAST_MEMOS)
def test_appraisal_contrast_inverse_rejects_changed_evaluation_relation_and_action(memo):
    from types import SimpleNamespace
    from unittest.mock import patch
    prepared = prepare_emlis_meaning(begin(memo, 'お茶を飲んだ。'))
    plan = build_updated_grounded_plan(prepared)
    out = realize_emlis_thread_body(prepared)
    assert out.artifact, out.reason_codes
    resolver = prepared.thread.resolver()
    sentence = surface.build_grounded_sentence_plan(plan, resolver)
    selected = project_thread_meaning(prepared, plan).selected_reception
    def independent(body):
        with patch('emlis_ai_grounded_observation_gate.replay_source_grounded_human_reception_from_plan',
                   return_value=SimpleNamespace(text=out.artifact.reception)), patch(
                   'emlis_ai_grounded_human_reception._author_source_grounded_reception_clauses',
                   side_effect=AssertionError('no author replay')):
            return evaluate_grounded_surface_body_inverse(body=body.encode(), plan=plan,
                sentence_plan=sentence, resolver=resolver, selected_subjective_input=selected).passed
    assert independent(out.artifact.text)
    for section in ('observation', 'reception'):
        original = getattr(out.artifact, section)
        for old, new in (('かもしれない', ''), ('かも知れない', ''), ('違う', '同じだ'),
                         ('違う', '違った'), ('違う', '違わない'), ('との違い', 'が原因'),
                         ('お茶を飲んだ', 'お茶を飲まなかった')):
            if old in original:
                assert not independent(out.artifact.text.replace(original, original.replace(old, new))), (section, old)
        second = memo.rstrip('。').split('。でも')[1]
        assert not independent(out.artifact.text.replace(original, original.replace(second, '')))


# An unresolved choice and an independently unresolved time for starting
# consideration keep their nested objects. Neither proposal is performed.
INDEPENDENT_DECISION_MEMOS = (
    '今の教材を使うか迷っている。それとは別に、通う時間を変えることを考え始める時期も決められない。',
    '今の講座を続けるか迷っています。それとは別に、読む資料を替えることを考え始める時期は決められません。',
)


@pytest.mark.parametrize('memo', INDEPENDENT_DECISION_MEMOS)
@pytest.mark.parametrize('focus', [0, 1, 2])
def test_independent_decision_discourse_keeps_complete_hosts_and_focus(monkeypatch, memo, focus):
    from test_cmee_emlis_received_discourse import actual, inverse
    req = _current_material_with_requested_focus(monkeypatch, memo, 'お茶を飲んだ。', True, focus)
    ctx = actual(request=req)
    out, plan, _, resolver, selected = ctx
    follow = out.artifact.reception
    first, second = memo.rstrip('。').replace('迷っています', '迷っている').replace(
        '決められません', '決められない').split('。')
    second = second.removeprefix('それとは別に、')
    left, right = (second, first) if focus == 1 else (first, second)
    assert left + 'こととは別に、' + right + 'のですね。' in follow
    assert follow.count(first) == follow.count(second) == 1
    assert 'ことと、' not in follow and '小さくせずに' not in follow
    assert 'お茶を飲んだ' in follow and len(plan.response_plan.human_reception_plan.moves) == 2
    assert plan.response_plan.human_follow_target_ids == (
        plan.response_plan.human_reception_plan.moves[0].target_nucleus_ids[0],)
    assert MeaningExperienceEngine().generate(req).question is None
    assert inverse(ctx, follow, without_author=True).passed


@pytest.mark.parametrize('old,new', [
    ('こととは別に、', 'ことが原因で、'), ('こととは別に、', 'ことと、'),
    ('こととは別に、', ''), ('か迷っている', 'ことに決めた'),
    ('迷っている', '迷っていた'), ('今の教材', '弟が今の教材'),
    ('今の教材', '昨日、今の教材'), ('決められない', '決められる'),
    ('決められない', '決められなかった'), ('通う時間', '読む資料'),
    ('考え始める時期', '変える時期'), ('考え始める', '考え始めた'),
    ('時期も', '時期は'), ('お茶を飲んだ', 'お茶を飲まなかった'),
])
def test_independent_decision_discourse_rejects_actual_semantic_mutation(old, new):
    from test_cmee_emlis_received_discourse import actual, inverse
    ctx = actual(request=begin(INDEPENDENT_DECISION_MEMOS[0], 'お茶を飲んだ。'))
    follow = ctx[0].artifact.reception
    changed = follow.replace(old, new)
    assert changed != follow
    assert inverse(ctx, follow, without_author=True).passed
    assert not inverse(ctx, changed, without_author=True).passed


@pytest.mark.parametrize('ending', ['のです。', 'のだと受け取りました。'])
def test_independent_decision_discourse_accepts_equivalent_reading(ending):
    from test_cmee_emlis_received_discourse import actual, inverse
    ctx = actual(request=begin(INDEPENDENT_DECISION_MEMOS[0]))
    changed = ctx[0].artifact.reception.replace('のですね。', ending)
    assert inverse(ctx, changed).passed


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_independent_decision_discourse_saved_body_survives_author_free_restart(qdb, qcase, monkeypatch, tier):
    from test_emlis_q2_application import run
    user, parent, service = qcase
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    qdb.query('update public.emotions set memo=$1,memo_action=$2 where id=$3',
              [INDEPENDENT_DECISION_MEMOS[0], 'お茶を飲んだ。', parent])
    dto = run(service.start(user, parent))
    assert dto['current_observation'] is not None
    assert 'こととは別に、通う時間を変えることを考え始める時期も決められないのですね。' in dto['current_observation']['text']
    assert dto['pending_question'] is None
    assert run(service.get(user, parent)) == dto
    monkeypatch.setattr(service.engine, 'generate', lambda *_: pytest.fail('saved text regenerated'))
    assert run(service.start(user, parent)) == dto


@pytest.mark.parametrize('memo', INDEPENDENT_DECISION_MEMOS)
@pytest.mark.parametrize('action', ['', 'お茶を飲んだ。'])
@pytest.mark.parametrize('q3', [False, True])
@continue_assertions
def test_independent_decision_preserves_two_unknown_objects_and_separate_action(memo, action, q3):
    import emlis_ai_grounded_observation_plan as gp
    req = (begin if q3 else initial)(memo, action)
    prepared = prepare_emlis_meaning(req)
    plan = build_updated_grounded_plan(prepared)
    group = gp._source_independent_decision_group(plan.nuclei, plan.relations)
    retained_assertion(lambda: (len(group) == 2 + bool(action)), 'len(group) == 2 + bool(action)')
    retained_assertion(lambda: ([n.kind for n in group[:2]] == ['uncertainty', 'uncertainty']), "[n.kind for n in group[:2]] == ['uncertainty', 'uncertainty']")
    retained_assertion(lambda: ([n.semantic_frame.modality for n in group[:2]] == ['uncertain', 'uncertain']), "[n.semantic_frame.modality for n in group[:2]] == ['uncertain', 'uncertain']")
    retained_assertion(lambda: ([n.semantic_frame.polarity for n in group[:2]] == ['neutral', 'negative']), "[n.semantic_frame.polarity for n in group[:2]] == ['neutral', 'negative']")
    limits = [u for u in plan.unknown_boundaries if u.dimension == 'source_explicit_epistemic_limit']
    retained_assertion(lambda: (len(limits) == 2), 'len(limits) == 2')
    retained_assertion(lambda: ({(u.affected_nucleus_ids, u.evidence_span_ids, u.surface_policy) for u in limits} == {
        ((n.nucleus_id,), n.source_span_ids, 'hedge_only') for n in group[:2]}), "{(u.affected_nucleus_ids, u.evidence_span_ids, u.surface_policy) for u in limits} == {((n.nucleus_id,), n.source_span_ids, 'hedge_only') for n in group[:2]}")
    retained_assertion(lambda: (not plan.coverage_requirements.required_relation_ids), 'not plan.coverage_requirements.required_relation_ids')
    moves = plan.response_plan.human_reception_plan.moves
    retained_assertion(lambda: (len(moves) == 1 + bool(action)), 'len(moves) == 1 + bool(action)')
    retained_assertion(lambda: ((moves[0].target_nucleus_ids, moves[0].support_nucleus_ids) == (
        (group[0].nucleus_id,), (group[1].nucleus_id,))), '(moves[0].target_nucleus_ids, moves[0].support_nucleus_ids) == ((group[0].nucleus_id,), (group[1].nucleus_id,))')
    if action:
        retained_assertion(lambda: (moves[1].target_nucleus_ids == (group[2].nucleus_id,)), 'moves[1].target_nucleus_ids == (group[2].nucleus_id,)')
        retained_assertion(lambda: (not moves[1].support_nucleus_ids), 'not moves[1].support_nucleus_ids')
    direct = realize_emlis_thread_body(prepared)
    engine = MeaningExperienceEngine()
    checkpoint = engine.prepare_emlis_update(req)
    actual = engine.generate(replace(req, emlis_thread=replace(req.emlis_thread,
        prepared_meaning_checkpoint_ref=checkpoint.checkpoint_id)))
    retained_assertion(lambda: (direct.artifact and actual.artifact), 'direct.artifact and actual.artifact', lambda: ((direct.reason_codes, actual.reason_codes)))
    retained_assertion(lambda: (actual.question is None), 'actual.question is None')
    first, second = memo.rstrip('。').replace('迷っています', '迷っている').replace(
        '決められません', '決められない').split('。それとは別に、')
    for artifact in (direct.artifact, actual.artifact):
        observation = first + 'のですね。\nそれとは別に、' + second + 'のですね。'
        reception = first + 'こととは別に、' + second + 'のですね。'
        retained_assertion(lambda: artifact.observation.startswith(observation), 'independent observation clauses')
        retained_assertion(lambda: artifact.reception.startswith(reception), 'independent reception predicates')
        for section in (artifact.observation, artifact.reception):
            retained_assertion(lambda: section.count(first) == section.count(second) == 1,
                               'each undecided object appears once', lambda: section)
            retained_assertion(lambda: section.count('お茶を飲んだ') == int(bool(action)),
                               'performed action remains separate when supplied', lambda: section)
        if action:
            retained_assertion(lambda: artifact.reception == reception + 'お茶を飲んだことを大切に思っています。',
                               'a separate action receives a separate sentence', lambda: artifact.reception)
        retained_assertion(lambda: (not any(x in artifact.text for x in ('迷っていますこと', '決められませんこと', '使いました', '続けました', '変える時期', '替える時期'))), "not any((x in artifact.text for x in ('迷っていますこと', '決められませんこと', '使いました', '続けました', '変える時期', '替える時期')))")


@pytest.mark.parametrize('q3', [False, True])
@pytest.mark.parametrize('focus', [0, 1, 2])
@continue_assertions
def test_independent_decision_keeps_explicit_focus_and_independence(monkeypatch, q3, focus):
    import emlis_ai_grounded_observation_plan as gp
    req = _current_material_with_requested_focus(monkeypatch, INDEPENDENT_DECISION_MEMOS[1], 'お茶を飲んだ。', q3, focus)
    prepared = prepare_emlis_meaning(req)
    plan = build_updated_grounded_plan(prepared)
    group = gp._source_independent_decision_group(plan.nuclei, plan.relations)
    expected = group[focus].nucleus_id
    retained_assertion(lambda: (plan.response_plan.human_follow_target_ids == (expected,)), 'plan.response_plan.human_follow_target_ids == (expected,)')
    retained_assertion(lambda: (plan.response_plan.human_reception_plan.moves[0].target_nucleus_ids == (expected,)), 'plan.response_plan.human_reception_plan.moves[0].target_nucleus_ids == (expected,)')
    direct = realize_emlis_thread_body(prepared)
    engine = MeaningExperienceEngine()
    checkpoint = engine.prepare_emlis_update(req)
    actual = engine.generate(replace(req, emlis_thread=replace(req.emlis_thread,
        prepared_meaning_checkpoint_ref=checkpoint.checkpoint_id)))
    retained_assertion(lambda: (direct.artifact and actual.artifact), 'direct.artifact and actual.artifact', lambda: ((direct.reason_codes, actual.reason_codes)))
    for artifact in (direct.artifact, actual.artifact):
        follow = artifact.reception
        first = '今の講座を続けるか迷っている'
        second = '読む資料を替えることを考え始める時期は決められない'
        retained_assertion(lambda: (all(part in follow for part in (first, second, 'お茶を飲んだ'))), "all((part in follow for part in (first, second, 'お茶を飲んだ')))")
        left, right = (second, first) if focus == 1 else (first, second)
        expected = left + 'こととは別に、' + right + 'のですね。'
        retained_assertion(lambda: expected in follow, 'focus determines the order of the two intact objects')
        retained_assertion(lambda: follow.count(first) == follow.count(second) == 1, 'no repeated decision')
        retained_assertion(lambda: follow.startswith('お茶を飲んだ') == (focus == 2), 'action follows requested focus')


@pytest.mark.parametrize('memo', [
    '弟が教材を使うか迷っている。それとは別に、通う時間を変えることを考え始める時期も決められない。',
    '弟の教材を使うか迷っている。それとは別に、弟が通う時間を変えることを考え始める時期も決められない。',
    '「今の教材を使うか迷っている。それとは別に、通う時間を変えることを考え始める時期も決められない」と聞いた。',
    '今の教材を使うか迷っていると思った。それとは別に、通う時間を変えることを考え始める時期も決められない。',
    '今の教材を使うか迷っていた。それとは別に、通う時間を変えることを考え始める時期も決められない。',
    '今の教材を使うことにした。それとは別に、通う時間を変えることを考え始める時期も決められない。',
    '今の教材を使うか迷っている。それとは別に、通う時間を変える時期も決められない。',
    '今の教材を使うか迷っている。それとは別に、通う時間を変えることを考え始めた時期も決められない。',
    '今の教材を使うか迷っている。それとは別に、通う時間を変えることを考え始める時期も決められなかった。',
    '今の教材を使うか迷っている。それとは別に、通う時間を変えることを考え始める時期も決められないと弟は言った。',
    '今の教材を使うか迷っている。それとは別に、聞かれたら帰ることを考え始める時期も決められない。',
    '今の教材を使うか迷っている。それとは別に、通う時間を変えることを考え始める時期も…',
    '今の教材を使うか迷っている。それとは別に、通う時間を変えることを考え始める時期も決められない。昼寝した。',
    '今の教材を使うか迷っている。だから通う時間を変えることを考え始める時期も決められない。',
])
def test_independent_decision_does_not_promote_other_owners_hosts_or_timing(memo):
    plan = build_updated_grounded_plan(prepare_emlis_meaning(begin(memo, 'お茶を飲んだ。')))
    assert not any('lexical:source_independent_decision_choice' in n.semantic_frame.attribute_codes for n in plan.nuclei)


@pytest.mark.parametrize('memo', INDEPENDENT_DECISION_MEMOS)
@continue_assertions
def test_independent_decision_inverse_rejects_changed_host_nested_scope_and_action(memo):
    from types import SimpleNamespace
    from unittest.mock import patch
    prepared = prepare_emlis_meaning(begin(memo, 'お茶を飲んだ。'))
    plan = build_updated_grounded_plan(prepared)
    out = realize_emlis_thread_body(prepared)
    retained_assertion(lambda: (out.artifact), 'out.artifact', lambda: (out.reason_codes))
    resolver = prepared.thread.resolver()
    sentence = surface.build_grounded_sentence_plan(plan, resolver)
    selected = project_thread_meaning(prepared, plan).selected_reception
    def independent(body, follow):
        with patch('emlis_ai_grounded_observation_gate.replay_source_grounded_human_reception_from_plan',
                   return_value=SimpleNamespace(text=follow)), patch(
                   'emlis_ai_grounded_human_reception._author_source_grounded_reception_clauses',
                   side_effect=AssertionError('no author replay')):
            return evaluate_grounded_surface_body_inverse(body=body.encode(), plan=plan,
                sentence_plan=sentence, resolver=resolver, selected_subjective_input=selected).passed
    retained_assertion(lambda: (independent(out.artifact.text, out.artifact.reception)), 'independent(out.artifact.text, out.artifact.reception)')
    for section in ('observation', 'reception'):
        original = getattr(out.artifact, section)
        binding = 'それとは別に、' if section == 'observation' else 'こととは別に、'
        for old, new in (('か迷っている', 'ことに決めた'), ('迷っている', '迷っていた'),
                         ('決められない', '決められる'), ('決められない', '決められなかった'),
                         ('ことを考え始める時期', '時期'), ('考え始める', '考え始めた'),
                         (binding, 'そのため、'), (binding, ''),
                         ('お茶を飲んだ', 'お茶を飲まなかった')):
            changed = original.replace(old, new)
            assert changed != original, (section, old)
            follow = changed if section == 'reception' else out.artifact.reception
            body = out.artifact.text.replace(original, changed)
            retained_assertion(lambda: not independent(body, follow), 'independent inverse rejects mutation',
                               lambda: (section, old, new))


@pytest.mark.parametrize('memo', INDEPENDENT_DECISION_MEMOS)
def test_independent_decision_neutral_unknown_carrier_requires_complete_host_and_owner(memo):
    from cocolon_meaning_experience_engine import contracts as c
    prepared = prepare_emlis_meaning(begin(memo))
    pre = project_thread_meaning(prepared, build_updated_grounded_plan(prepared)).premeaning
    unknowns = [d for d in pre.grounded_graph.owner_dispositions if d.target_unknown_ref]
    assert len(unknowns) == 2
    for unknown in unknowns:
        ref = c.source_explicit_epistemic_unknown_object_ref(pre, unknown)
        assert ref is not None
        qualifier, = (q for q in pre.source_qualifier_rows if q.node_ref == ref)
        for extra in ('actor:other', 'time_scope:past', 'modality:asserted', 'polarity:positive'):
            changed = replace(qualifier, qualifier_refs=qualifier.qualifier_refs + (extra,))
            assert c.source_explicit_epistemic_unknown_object_ref(replace(pre, source_qualifier_rows=tuple(
                changed if q == qualifier else q for q in pre.source_qualifier_rows)), unknown) is None
        if 'polarity:neutral' in qualifier.qualifier_refs:
            node, = (n for n in pre.grounded_graph.nodes if c._graph_object_ref(n) == ref)
            for value in ('迷っている', node.value.replace('迷っている', '決めた').replace('迷っています', '決めました'),
                          '弟が' + node.value):
                graph = replace(pre.grounded_graph, nodes=tuple(
                    replace(n, value=value) if n == node else n for n in pre.grounded_graph.nodes))
                assert c.source_explicit_epistemic_unknown_object_ref(replace(pre, grounded_graph=graph), unknown) is None


@pytest.mark.parametrize('focus', [0, 1])
def test_independent_decision_ir_cannot_swap_roles_or_promote_proposed_actions(monkeypatch, focus):
    import emlis_ai_grounded_human_reception as hr
    req = _current_material_with_requested_focus(monkeypatch, INDEPENDENT_DECISION_MEMOS[1], '', True, focus)
    prepared = prepare_emlis_meaning(req)
    plan = build_updated_grounded_plan(prepared)
    reception = plan.response_plan.human_reception_plan
    ir = hr._project_source_grounded_reception_move_realization(reception, reception.moves[0],
        {n.nucleus_id: n for n in plan.nuclei}, prepared.thread.resolver(),
        plan=plan, recovery_stage='full', clause_form='FINITE')
    assert hr._source_current_material_group_ir_text(ir)
    mutations = [replace(ir, modality='fact'), replace(ir, polarity='mixed'),
        replace(ir, context_slots=()), replace(ir, semantic_fragments=tuple(reversed(ir.semantic_fragments))),
        replace(ir, nominalization_plan=(*ir.nominalization_plan[:-1], 'source-independent-decision:' + ('1:0' if focus == 0 else '0:1')))]
    for slot, profile in enumerate(ir.semantic_profiles):
        for changes in ({'actor_kind': 'OTHER'}, {'performed_action': True}, {'future_action': True},
                        {'quoted_boundary': True}, {'modality': 'fact'}):
            mutations.append(replace(ir, semantic_profiles=tuple(
                replace(p, **changes) if i == slot else p for i, p in enumerate(ir.semantic_profiles))))
    for bad in mutations:
        with pytest.raises(hr.GroundedHumanReceptionSurfaceError):
            hr._source_current_material_group_ir_text(bad)


ACTION_CHANGE_CONTRAST_MEMO = (
    '窓辺の鉢を棚へ移したら、机の上が広くなってうれしかった。'
    '一方で、いつも見ていた葉が遠くなり、手元に緑がない寂しさも残っている。'
)


@pytest.mark.parametrize('q3', [False, True])
@pytest.mark.parametrize('action', ['', 'お茶を飲んだ。'])
@pytest.mark.parametrize('unfinished', ['', 'まだ配置は見つかっていない。'])
@continue_assertions
def test_action_change_contrast_receives_both_duties_in_actual_body(q3, action, unfinished):
    import emlis_ai_grounded_observation_plan as gp
    req = (begin if q3 else initial)(ACTION_CHANGE_CONTRAST_MEMO + unfinished, action)
    prepared = prepare_emlis_meaning(req)
    plan = build_updated_grounded_plan(prepared)
    group = gp._source_action_change_contrast(plan.nuclei, plan.relations)
    retained_assertion(lambda: (len(group) == 3), 'len(group) == 3')
    moves = plan.response_plan.human_reception_plan.moves
    duties = [
        ('honor_concrete_effort', (group[0],), (group[1],)),
        ('stay_with_current_burden', (group[2],), ()),
    ]
    if unfinished:
        remaining, = (n for n in plan.nuclei if 'semantic_role:present_unfinished' in n.semantic_frame.attribute_codes)
        duties.append(('stay_with_current_burden', (remaining.nucleus_id,), ()))
    assert [(m.reception_act, m.target_nucleus_ids, m.support_nucleus_ids) for m in moves] == duties
    output = MeaningExperienceEngine().generate(req)
    retained_assertion(lambda: (output.artifact), 'output.artifact', lambda: (output.reason_codes))
    if output.artifact is not None:
        first, contrast, *_ = output.artifact.reception.split('。')
        action_source = '窓辺の鉢を棚へ移した'
        change = '机の上が広くなってうれしかった'
        assert first in (
            action_source + 'ら、' + change + 'のですね',
            action_source + 'ことが支えている、' + change + 'という変化に目が留まり、それを大切に思っています',
            action_source + 'ことが支えている、' + change + 'という変化を見過ごさず、大切に思っています',
        )
        assert contrast.startswith(change + ('一方で、' if unfinished else 'ことと'))
        assert output.artifact.observation.count('お茶を飲んだ') == int(bool(action))
        assert 'お茶を飲んだ' not in first + contrast
        retained_assertion(lambda: ('いつも見ていた葉が遠くなり、手元に緑がない寂しさも残っていること' in output.artifact.reception), "'いつも見ていた葉が遠くなり、手元に緑がない寂しさも残っていること' in output.artifact.reception")
        retained_assertion(lambda: ('とで、' not in output.artifact.reception), "'とで、' not in output.artifact.reception")
    if unfinished:
        if output.artifact is not None:
            retained_assertion(lambda: (unfinished[:-1] in output.artifact.observation), 'unfinished[:-1] in output.artifact.observation')
        retained_assertion(lambda: ((remaining.kind, remaining.semantic_frame.modality, remaining.semantic_frame.polarity) == ('event', 'fact', 'negative')), "(remaining.kind, remaining.semantic_frame.modality, remaining.semantic_frame.polarity) == ('event', 'fact', 'negative')")
        retained_assertion(lambda: (remaining.nucleus_id in plan.coverage_requirements.required_nucleus_ids), 'remaining.nucleus_id in plan.coverage_requirements.required_nucleus_ids')
        retained_assertion(lambda: (all(remaining.nucleus_id not in u.affected_nucleus_ids for u in plan.unknown_boundaries
                   if u.dimension == 'source_explicit_epistemic_limit')), "all((remaining.nucleus_id not in u.affected_nucleus_ids for u in plan.unknown_boundaries if u.dimension == 'source_explicit_epistemic_limit'))")


@pytest.mark.parametrize('q3', [False, True])
def test_action_change_contrast_whole_contribution_partition_cannot_be_swapped(q3):
    import emlis_ai_grounded_human_reception as hr
    from cocolon_meaning_experience_engine.emlis_thread_surface import _bind_expression
    prepared = prepare_emlis_meaning((begin if q3 else initial)(ACTION_CHANGE_CONTRAST_MEMO))
    plan = build_updated_grounded_plan(prepared)
    projection = project_thread_meaning(prepared, plan)
    selected = projection.selected_reception
    left, right = selected.decisions
    assert left.projected_claim_ref == right.projected_claim_ref
    assert set(left.selected_contribution_refs).isdisjoint(right.selected_contribution_refs)
    assert set(left.selected_contribution_refs) | set(right.selected_contribution_refs) == set(left.subjective_proposition.target_contribution_refs)
    wrong = hr.identify_selected_subjective_reception_decision(replace(left, decision_ref='',
        selected_contribution_refs=right.selected_contribution_refs))
    altered = hr.identify_selected_subjective_reception_input(replace(selected, input_ref='', decisions=(wrong, right)))
    resolver = prepared.thread.resolver()
    reception = plan.response_plan.human_reception_plan
    expressions = tuple(_bind_expression(plan, resolver, replace(projection, selected_reception=altered), m, 'FINITE') for m in reception.moves)
    sentence = surface.build_grounded_sentence_plan(plan, resolver)
    clauses = next(l.reception_clause_plans for l in sentence.lines if l.binding.line_role == 'human_follow')
    with pytest.raises(hr.GroundedHumanReceptionSurfaceError):
        hr.realize_source_grounded_human_reception(reception, expressions, {n.nucleus_id: n for n in plan.nuclei},
            resolver, plan=plan, recovery_stage='full', clause_plans=clauses, selected_subjective_input=altered)


@pytest.mark.parametrize('change', ['actor', 'polarity', 'modality', 'retention', 'relation_grounding', 'relation_retention'])
def test_action_change_contrast_requires_the_complete_explicit_source_graph(change):
    import emlis_ai_grounded_observation_plan as gp
    plan = build_updated_grounded_plan(prepare_emlis_meaning(begin(ACTION_CHANGE_CONTRAST_MEMO)))
    group = gp._source_action_change_contrast(plan.nuclei, plan.relations)
    assert group
    nuclei, relations = plan.nuclei, plan.relations
    burden = next(n for n in nuclei if n.nucleus_id == group[2])
    if change in {'actor', 'polarity', 'modality', 'retention'}:
        if change == 'retention':
            changed = replace(burden, retention='should')
        else:
            changed = replace(burden, semantic_frame=replace(burden.semantic_frame,
                **{change: {'actor': 'other_person', 'polarity': 'positive', 'modality': 'possibility'}[change]}))
        nuclei = tuple(changed if n == burden else n for n in nuclei)
    else:
        relations = tuple(replace(r, **({'grounding_kind': 'bounded_structural_inference'}
            if change == 'relation_grounding' else {'retention': 'should'}))
            if r.type == 'contrast' else r for r in relations)
    assert not gp._source_action_change_contrast(nuclei, relations)


@pytest.mark.parametrize('suffix', [
    '友人の話では、まだ配置は見つかっていない。',
    '伝聞では、まだ方法は決まっていない。',
    'まだ配置は見つかっていないと言われた。',
    'まだ配置は見つかっていないかもしれない。',
    'もしまだ配置は見つかっていないなら。',
    'まだ配置は見つかっていないわけではない。',
    '「まだ配置は見つかっていない」。',
    'まだ配置は見つかっていなかった。',
])
def test_unfinished_result_duty_does_not_promote_other_finite_hosts(suffix):
    plan = build_updated_grounded_plan(prepare_emlis_meaning(begin(ACTION_CHANGE_CONTRAST_MEMO + suffix)))
    assert not any('semantic_role:present_unfinished' in n.semantic_frame.attribute_codes for n in plan.nuclei)


def test_action_change_contrast_inverse_rejects_missing_or_changed_source_without_author_replay():
    from types import SimpleNamespace
    from unittest.mock import patch
    prepared = prepare_emlis_meaning(begin(ACTION_CHANGE_CONTRAST_MEMO))
    plan = build_updated_grounded_plan(prepared)
    output = realize_emlis_thread_body(prepared)
    assert output.artifact, output.reason_codes
    resolver = prepared.thread.resolver()
    selected = project_thread_meaning(prepared, plan).selected_reception
    sentence = surface.build_grounded_sentence_plan(plan, resolver)
    follow = output.artifact.reception
    def passes(changed):
        with patch('emlis_ai_grounded_observation_gate.replay_source_grounded_human_reception_from_plan',
                   return_value=SimpleNamespace(text=changed)), patch(
                   'emlis_ai_grounded_human_reception._author_source_grounded_reception_clauses',
                   side_effect=AssertionError('no author replay')):
            return evaluate_grounded_surface_body_inverse(body=output.artifact.text.replace(follow, changed).encode(),
                plan=plan, sentence_plan=sentence, resolver=resolver, selected_subjective_input=selected).passed
    assert passes(follow)
    for changed in (follow.split('。')[0] + '。', follow.split('。', 1)[1],
                    follow.replace('いつも見ていた葉が遠くなり、', ''),
                    follow.replace('寂しさも残っている', '寂しさも残っていた'),
                    follow.replace('寂しさも残っている', '寂しさは残っていない'),
                    follow.replace('うれしかった', 'うれしくなかった'),
                    follow.replace('窓辺の鉢を棚へ移した', '弟が窓辺の鉢を棚へ移した')):
        assert changed != follow and not passes(changed)


@pytest.mark.parametrize('change', ['field', 'offset', 'prefix'])
def test_split_contrast_clause_requires_adjacent_original_connector(monkeypatch, change):
    import emlis_ai_grounded_human_reception as hr
    import emlis_ai_grounded_observation_plan as gp
    prepared = prepare_emlis_meaning(begin(ACTION_CHANGE_CONTRAST_MEMO))
    plan = build_updated_grounded_plan(prepared)
    group = gp._source_action_change_contrast(plan.nuclei, plan.relations)
    burden = next(n for n in plan.nuclei if n.nucleus_id == group[2])
    resolver = prepared.thread.resolver()
    assert hr._source_grounded_split_contrast_fragment(burden, resolver).startswith('いつも見ていた葉')
    original = resolver.resolve_many
    def changed(ids):
        return tuple(replace(s, **({'source_field': 'memo_action'} if change == 'field' else
                                  {'end_index': s.end_index - 1} if change == 'offset' else {'raw_text': '一緒'}))
                     if s.raw_text == '一方' else s for s in original(ids))
    monkeypatch.setattr(resolver, 'resolve_many', changed)
    assert hr._source_grounded_split_contrast_fragment(burden, resolver) is None


@pytest.mark.parametrize('q3', [False, True])
@pytest.mark.parametrize('ending', ['まだ配置は見つかっていない。', 'まだ配置は見つかっていません。'])
def test_mixed_unfinished_fact_survives_actual_reception_as_a_separate_duty(q3, ending):
    import emlis_ai_grounded_observation_plan as gp
    req = (begin if q3 else initial)(ACTION_CHANGE_CONTRAST_MEMO + ending)
    prepared = prepare_emlis_meaning(req)
    plan = build_updated_grounded_plan(prepared)
    unfinished = gp._source_action_change_contrast_unfinished(plan.nuclei, plan.relations)
    assert len(unfinished) == 1
    group = gp._source_action_change_contrast(plan.nuclei, plan.relations)
    moves = plan.response_plan.human_reception_plan.moves
    assert [(m.move_role, m.reception_act, m.target_nucleus_ids, m.support_nucleus_ids) for m in moves] == [
        ('attention', 'honor_concrete_effort', (group[0],), (group[1],)),
        ('attention', 'stay_with_current_burden', (group[2],), ()),
        ('felt_response', 'stay_with_current_burden', unfinished, ()),
    ]
    result = MeaningExperienceEngine().generate(req)
    assert result.artifact, result.reason_codes
    assert ending[:-1] in result.artifact.observation
    nominal = ending[:-1] + ('という言葉' if ending.endswith('ません。') else 'こと')
    assert nominal + 'を小さくせずに受け止めています。' in result.artifact.reception
    assert result.artifact.reception.count(ending[:-1]) == 1
    assert '手元に緑がない寂しさも残っている' in result.artifact.reception
    assert '机の上が広くなってうれしかった' in result.artifact.reception
    assert result.artifact.reception.endswith(nominal + 'を小さくせずに受け止めています。')


@pytest.mark.parametrize('support', [False, True])
@pytest.mark.parametrize('complexity', ['multi', 'long_arc'])
def test_mixed_unfinished_selection_keeps_all_source_duties_across_existing_adapters(support, complexity):
    import emlis_ai_grounded_observation_plan as gp
    prepared = prepare_emlis_meaning(begin(ACTION_CHANGE_CONTRAST_MEMO + 'まだ配置は見つかっていない。', 'お茶を飲んだ。'))
    plan = build_updated_grounded_plan(prepared)
    rp = plan.response_plan
    reception = gp.build_grounded_human_reception_plan(required=True,
        human_follow_target_ids=rp.human_follow_target_ids, primary_nucleus_ids=rp.primary_nucleus_ids,
        supporting_nucleus_ids=rp.supporting_nucleus_ids, required_nucleus_ids=rp.required_nucleus_ids,
        fact_boundary_nucleus_ids=rp.fact_boundary_nucleus_ids, nuclei=plan.nuclei, relations=plan.relations,
        safety_kind=plan.safety_policy.safety_kind, material_quality='grounded', semantic_complexity=complexity,
        include_relation_support=support, final_source_fidelity=True)
    assert reception.moves == rp.human_reception_plan.moves
    assert reception.depth_policy.selected_move_count == reception.depth_policy.min_realized_moves == 3


@pytest.mark.parametrize('mutation', ['actor', 'time', 'polarity', 'modality', 'retention', 'scope', 'fragment', 'required_relation', 'duplicate'])
def test_mixed_unfinished_fact_requires_one_independent_current_source_witness(mutation):
    import emlis_ai_grounded_observation_plan as gp
    plan = build_updated_grounded_plan(prepare_emlis_meaning(begin(ACTION_CHANGE_CONTRAST_MEMO + 'まだ配置は見つかっていない。')))
    unfinished, = gp._source_action_change_contrast_unfinished(plan.nuclei, plan.relations)
    nucleus = next(n for n in plan.nuclei if n.nucleus_id == unfinished)
    nuclei, relations = plan.nuclei, plan.relations
    if mutation in {'actor', 'time', 'polarity', 'modality'}:
        change = {'actor': {'actor': 'other_person'}, 'time': {'time_scope': 'past'},
                  'polarity': {'polarity': 'positive'}, 'modality': {'modality': 'uncertain'}}[mutation]
        altered = replace(nucleus, semantic_frame=replace(nucleus.semantic_frame, **change))
    elif mutation == 'retention':
        altered = replace(nucleus, retention='should')
    elif mutation == 'scope':
        altered = replace(nucleus, allowed_claim_scope='explicit_supplemental_answer')
    elif mutation == 'fragment':
        altered = replace(nucleus, semantic_frame=replace(nucleus.semantic_frame,
            attribute_codes=(*nucleus.semantic_frame.attribute_codes, 'source_fragment_start:1')))
    elif mutation == 'duplicate':
        nuclei = (*nuclei, replace(nucleus, nucleus_id='duplicate_unfinished'))
        altered = nucleus
    else:
        relations = (*relations, replace(relations[0], relation_id='unfinished_required',
            type='uncertain_connection', retention='required', from_nucleus_id=unfinished))
        altered = nucleus
    nuclei = tuple(altered if n == nucleus else n for n in nuclei)
    assert not gp._source_action_change_contrast_unfinished(nuclei, relations)


@pytest.mark.parametrize('q3', [False, True])
def test_mixed_unfinished_whole_claim_partition_rejects_partial_or_cross_duty_consumption(q3):
    import emlis_ai_grounded_human_reception as hr
    from cocolon_meaning_experience_engine import emlis_stage1_response as owner
    prepared = prepare_emlis_meaning((begin if q3 else initial)(ACTION_CHANGE_CONTRAST_MEMO + 'まだ配置は見つかっていない。'))
    plan = build_updated_grounded_plan(prepared)
    projection = project_thread_meaning(prepared, plan)
    rows = projection.selected_reception.decisions
    assert len(rows) == 3 and len({r.projected_claim_ref for r in rows}) == 1
    complete = rows[0].subjective_proposition.target_contribution_refs
    assert sum(len(r.selected_contribution_refs) for r in rows) == len(complete)
    assert {c for r in rows for c in r.selected_contribution_refs} == set(complete)
    assert owner._partition_shared_reception_move_contributions(rows, plan.response_plan.human_reception_plan, projection.binding) == list(rows)
    for index, selected in ((0, complete), (1, rows[2].selected_contribution_refs), (2, ())):
        altered = hr.identify_selected_subjective_reception_decision(replace(rows[index], decision_ref='', selected_contribution_refs=selected))
        changed = tuple(altered if i == index else row for i, row in enumerate(rows))
        with pytest.raises(owner.CMEEStage1ContractError):
            owner._partition_shared_reception_move_contributions(changed, plan.response_plan.human_reception_plan, projection.binding)


@pytest.mark.parametrize('ending', ['まだ配置は見つかっていない。', 'まだ配置は見つかっていません。'])
def test_mixed_unfinished_inverse_reads_complete_fact_without_author_replay(ending):
    from types import SimpleNamespace
    from unittest.mock import patch
    prepared = prepare_emlis_meaning(begin(ACTION_CHANGE_CONTRAST_MEMO + ending))
    plan = build_updated_grounded_plan(prepared)
    output = realize_emlis_thread_body(prepared)
    resolver = prepared.thread.resolver()
    selected = project_thread_meaning(prepared, plan).selected_reception
    sentence = surface.build_grounded_sentence_plan(plan, resolver)
    follow = output.artifact.reception
    def passes(changed):
        with patch('emlis_ai_grounded_observation_gate.replay_source_grounded_human_reception_from_plan', return_value=SimpleNamespace(text=changed)), patch(
            'emlis_ai_grounded_human_reception._author_source_grounded_reception_clauses', side_effect=AssertionError('no author replay')):
            return evaluate_grounded_surface_body_inverse(body=output.artifact.text.replace(follow, changed).encode(),
                plan=plan, sentence_plan=sentence, resolver=resolver, selected_subjective_input=selected).passed
    assert passes(follow)
    source = ending[:-1]
    for changed in ('弟が' + source, '以前は' + source, 'そのため、' + source,
                    'まだ配置は見つかっていなかった', '配置は見つかった', '配置を探している',
                    '「' + source + '」', ''):
        assert not passes(follow.replace(source, changed)), changed


@pytest.mark.parametrize('recovery_stage', ['full', 'integrated', 'hedged'])
@pytest.mark.parametrize('separate_material', [False, True])
def test_mixed_unfinished_observation_does_not_name_the_fact_as_a_future_action(recovery_stage, separate_material):
    prepared = prepare_emlis_meaning(begin(ACTION_CHANGE_CONTRAST_MEMO + 'まだ配置は見つかっていない。', '明日、棚を動かす。'))
    original = build_updated_grounded_plan(prepared)
    plan = replace(original, input_profile=replace(original.input_profile, material_quality='limited_grounding'))
    resolver = prepared.thread.resolver()
    sentence = surface.build_grounded_sentence_plan(plan, resolver, recovery_stage=recovery_stage)
    ni, ri = {n.nucleus_id: n for n in plan.nuclei}, {r.relation_id: r for r in plan.relations}
    bindings = [line.binding for line in sentence.lines if line.binding.line_role == 'limited_scope']
    if separate_material:
        bindings = [replace(binding, relation_ids=(), functional_atom_ids=(*binding.functional_atom_ids, 'limited_scope:additional_material')) for binding in bindings]
    texts = [surface._render_final_stage1_limited_scope(binding, ni, ri, resolver) for binding in bindings]
    text = ' '.join(texts)
    fact_sentence, = (part for part in text.split('。') if 'まだ配置は見つかっていない' in part)
    assert '明日、棚を動かす' not in fact_sentence and 'これからの行動' not in fact_sentence
    assert '明日、棚を動かす' in text and 'これからの行動' in text


@pytest.mark.parametrize('q3', [False, True])
@pytest.mark.parametrize('unfinished', ['', 'まだ配置は見つかっていない。', 'まだ配置は見つかっていません。'])
@continue_assertions
def test_completed_relation_attention_governs_one_object_in_actual_reception(q3, unfinished):
    request = (begin if q3 else initial)(ACTION_CHANGE_CONTRAST_MEMO + unfinished)
    plan = build_updated_grounded_plan(prepare_emlis_meaning(request))
    output = MeaningExperienceEngine().generate(request)
    retained_assertion(lambda: (output.artifact), 'output.artifact', lambda: (output.reason_codes))
    follow = output.artifact.reception
    clauses = follow.rstrip('。').split('。')
    moves = plan.response_plan.human_reception_plan.moves
    retained_assertion(lambda: (len(clauses) == len(moves) == (3 if unfinished else 2)), 'len(clauses) == len(moves) == (3 if unfinished else 2)')
    # One object can be received as a complete episode or as an explicit
    # support relation. Only the ni-case attention verb resumes it with wo.
    episode = '窓辺の鉢を棚へ移したら、机の上が広くなってうれしかったのですね'
    support = '窓辺の鉢を棚へ移したことが支えている、机の上が広くなってうれしかったという変化'
    assert clauses[0] in (episode, support + 'を見過ごさず、大切に思っています',
                          support + 'に目が留まり、それを大切に思っています')
    assert moves[0].move_role == 'attention'
    assert clauses[0].count('窓辺の鉢を棚へ移した') == clauses[0].count('机の上が広くなってうれしかった') == 1
    if unfinished:
        retained_assertion(lambda: (clauses[1] == '机の上が広くなってうれしかった一方で、いつも見ていた葉が遠くなり、手元に緑がない寂しさも残っていることを見過ごさず、小さくせずに受け止めています'), "clauses[1] == '机の上が広くなってうれしかった一方で、いつも見ていた葉が遠くなり、手元に緑がない寂しさも残っていることを見過ごさず、小さくせずに受け止めています'")
    else:
        retained_assertion(lambda: ('机の上が広くなってうれしかったことといつも見ていた葉が遠くなり、手元に緑がない寂しさも残っていること' in clauses[1]), "'机の上が広くなってうれしかったことといつも見ていた葉が遠くなり、手元に緑がない寂しさも残っていること' in clauses[1]")
        retained_assertion(lambda: ('違い' in clauses[1]), "'違い' in clauses[1]")
    for move, clause in zip(moves[1:], clauses[1:]):
        if move.move_role == 'attention':
            retained_assertion(lambda: (clause.count('を見過ごさず、') == 1 and 'それを' not in clause), "clause.count('を見過ごさず、') == 1 and 'それを' not in clause")
        else:
            retained_assertion(lambda: ('見過ごさず' not in clause), "'見過ごさず' not in clause")
    if unfinished:
        nominal = unfinished[:-1] + ('という言葉' if unfinished.endswith('ません。') else 'こと')
        retained_assertion(lambda: (clauses[-1] == nominal + 'を小さくせずに受け止めています'), "clauses[-1] == nominal + 'を小さくせずに受け止めています'")


@pytest.mark.parametrize('q3', [False, True])
@pytest.mark.parametrize('source_attention_word', [False, True])
@continue_assertions
def test_completed_relation_attention_inverse_rejects_changed_grammar_without_author_replay(q3, source_attention_word):
    from types import SimpleNamespace
    from unittest.mock import patch
    memo = ACTION_CHANGE_CONTRAST_MEMO
    if source_attention_word:
        memo = memo.replace('窓辺の鉢', '見過ごしていた窓辺の鉢')
    prepared = prepare_emlis_meaning((begin if q3 else initial)(memo + 'まだ配置は見つかっていない。'))
    plan = build_updated_grounded_plan(prepared)
    output = realize_emlis_thread_body(prepared)
    retained_assertion(lambda: (output.artifact), 'output.artifact', lambda: (output.reason_codes))
    resolver = prepared.thread.resolver()
    selected = project_thread_meaning(prepared, plan).selected_reception
    sentence = surface.build_grounded_sentence_plan(plan, resolver)
    follow = output.artifact.reception
    def passes(changed):
        with patch('emlis_ai_grounded_observation_gate.replay_source_grounded_human_reception_from_plan', return_value=SimpleNamespace(text=changed)), patch(
            'emlis_ai_grounded_human_reception._author_source_grounded_reception_clauses', side_effect=AssertionError('no author replay')):
            return evaluate_grounded_surface_body_inverse(body=output.artifact.text.replace(follow, changed).encode(),
                plan=plan, sentence_plan=sentence, resolver=resolver, selected_subjective_input=selected).passed
    retained_assertion(lambda: (passes(follow)), 'passes(follow)')
    clauses = follow.rstrip('。').split('。')
    action = ('見過ごしていた' if source_attention_word else '') + '窓辺の鉢を棚へ移した'
    change = '机の上が広くなってうれしかった'
    assert clauses[0] == action + 'ら、' + change + 'のですね'
    support = action + 'ことが支えている、' + change + 'という変化を見過ごさず、大切に思っています'
    explicit = '。'.join([support, *clauses[1:]]) + '。'
    assert passes(explicit)

    def reject(candidate, old, new):
        changed = candidate.replace(old, new, 1)
        assert changed != candidate, (old, new)
        retained_assertion(lambda: not passes(changed), 'independent inverse rejects a changed object or act',
                           lambda: (old, new, changed))

    # The explicit action and the second clause each require their own
    # attention predicate, regardless of an attention word in the source.
    for candidate in (explicit, follow):
        for old, new in [('を見過ごさず、', 'を'), ('を見過ごさず、', 'を見過ごして、'),
                         ('を見過ごさず、', 'に見過ごさず、'), ('を見過ごさず、', 'を見過ごさず、それを'),
                         ('ています', 'ていません')]:
            reject(candidate, old, new)
    reject(explicit, 'ことが支えている、', 'ことが支えていない、')
    reject(explicit, '大切に思っています', '小さくせずに受け止めています')
    for old, new in [('移したら、', '移さなかったら、'), ('移したら、', '移したので、'),
                     ('のですね。', 'わけではないのですね。'), ('一方で、', 'ので、'),
                     ('寂しさも残っている', '寂しさも残っていた'), ('うれしかった', 'うれしくなかった'),
                     ('小さくせずに受け止めています', '大切に思っています'),
                     ('窓辺の鉢を棚へ移した', '弟が窓辺の鉢を棚へ移した')]:
        reject(follow, old, new)


@pytest.mark.parametrize('q3', [False, True])
def test_finite_contrast_inverse_binds_complete_ordered_objects_and_left_edge(q3):
    from types import SimpleNamespace
    from unittest.mock import patch
    prepared = prepare_emlis_meaning((begin if q3 else initial)(ACTION_CHANGE_CONTRAST_MEMO + 'まだ配置は見つかっていない。'))
    plan = build_updated_grounded_plan(prepared)
    output = realize_emlis_thread_body(prepared)
    resolver = prepared.thread.resolver()
    selected = project_thread_meaning(prepared, plan).selected_reception
    sentence = surface.build_grounded_sentence_plan(plan, resolver)
    clauses = output.artifact.reception.rstrip('。').split('。')
    left = '机の上が広くなってうれしかった'
    right = 'いつも見ていた葉が遠くなり、手元に緑がない寂しさも残っていること'
    tail = 'を見過ごさず、小さくせずに受け止めています'
    assert clauses[1] == left + '一方で、' + right + tail
    def passes(middle):
        changed = '。'.join((clauses[0], middle, clauses[2])) + '。'
        with patch('emlis_ai_grounded_observation_gate.replay_source_grounded_human_reception_from_plan', return_value=SimpleNamespace(text=changed)), patch(
            'emlis_ai_grounded_human_reception._author_source_grounded_reception_clauses', side_effect=AssertionError('no author replay')):
            return evaluate_grounded_surface_body_inverse(body=output.artifact.text.replace(output.artifact.reception, changed).encode(),
                plan=plan, sentence_plan=sentence, resolver=resolver, selected_subjective_input=selected).passed
    assert passes(clauses[1])
    for changed in (
        *(prefix + clauses[1] for prefix in ('弟が', '以前は', '今も、', 'そのため、')),
        *(left + link + right + tail for link in ('ので、', 'そして、', 'ことと', '一方で、さらに、')),
        right[:-2] + '一方で、' + left + 'こと' + tail,
        right + tail, left + '一方で、' + tail,
        left + 'こと一方で、' + right + tail,
        left + '一方で、' + right + right + tail,
        left + '一方で、それ' + tail,
        left + '一方で、' + right.replace('、', '') + tail,
        left + '一方で、' + right + 'との違い' + tail,
    ):
        assert changed != clauses[1] and not passes(changed), changed


NOMINAL_COGNITION_FEELING = '課題を終えるように急がなくても、もう一度話せると思えたことがうれしい'


@pytest.mark.parametrize('q3', [False, True])
@pytest.mark.parametrize('memo', [NOMINAL_COGNITION_FEELING,
    '片付けが終わった。背伸びをしなくても、少しずつ取り組めると思えたことが嬉しい'])
def test_nominal_cognition_feeling_keeps_background_and_potential_as_one_response_object(q3, memo):
    from emlis_ai_grounded_observation_plan import is_grounded_positive_feeling
    prepared = prepare_emlis_meaning((begin if q3 else initial)(memo + '。', '机を拭いた。'))
    plan = build_updated_grounded_plan(prepared)
    resolver = prepared.thread.resolver()
    positives = [n for n in plan.nuclei if is_grounded_positive_feeling(n)]
    assert len(positives) == 1
    feeling = positives[0]
    host = memo.split('。')[-1]
    assert resolver.resolve(feeling.source_span_ids[0]).raw_text == host
    assert feeling.source_fields == ('memo',) and feeling.retention == 'required'
    assert 'operator:negation' in feeling.semantic_frame.attribute_codes
    assert 'operator:performed_action' not in feeling.semantic_frame.attribute_codes
    selected = project_thread_meaning(prepared, plan).selected_reception
    duties = plan.response_plan.human_reception_plan.moves
    assert {m.reception_act for m in duties} == {'honor_concrete_effort', 'recognize_lived_change'}
    assert all(not m.support_nucleus_ids for m in duties)
    assert all(r.type == 'uncertain_connection' and r.retention != 'required'
               for r in plan.relations if feeling.nucleus_id in (r.from_nucleus_id, r.to_nucleus_id))
    consumed = [ref for d in selected.decisions for ref in d.selected_contribution_refs]
    assert len(consumed) == len(set(consumed))
    out = realize_emlis_thread_body(prepared)
    assert out.artifact, out.reason_codes
    assert host + 'という気持ちを受け止めています。' in out.artifact.reception
    assert '机を拭いたことを見過ごさず、大切に受け止めています。' in out.artifact.reception
    assert 'を背景に' not in out.artifact.reception and 'を支えている' not in out.artifact.reception


@pytest.mark.parametrize('memo', [
    '弟は' + NOMINAL_COGNITION_FEELING,
    '友人によると、' + NOMINAL_COGNITION_FEELING,
    '友人の感想です。' + NOMINAL_COGNITION_FEELING,
    '友人はこう言った。' + NOMINAL_COGNITION_FEELING,
    '同僚の記録です。' + NOMINAL_COGNITION_FEELING,
    '友人の気持ちです。' + NOMINAL_COGNITION_FEELING,
    '「' + NOMINAL_COGNITION_FEELING + '」',
    '「' + NOMINAL_COGNITION_FEELING,
    NOMINAL_COGNITION_FEELING + 'と友人は言った',
    NOMINAL_COGNITION_FEELING + 'とは限らない',
    NOMINAL_COGNITION_FEELING + 'わけではない',
    NOMINAL_COGNITION_FEELING.replace('うれしい', 'うれしくない'),
    NOMINAL_COGNITION_FEELING.replace('うれしい', 'うれしいかもしれない'),
    NOMINAL_COGNITION_FEELING.replace('うれしい', 'うれしかったら'),
    NOMINAL_COGNITION_FEELING + '？',
    '明日は' + NOMINAL_COGNITION_FEELING,
    NOMINAL_COGNITION_FEELING.replace('もう一度話せる', '弟がもう一度話せる'),
])
def test_nominal_cognition_scope_does_not_promote_foreign_report_or_nonaffirmative_host(memo):
    plan = build_updated_grounded_plan(prepare_emlis_meaning(initial(memo + '。')))
    assert not any('lexical:source_nominal_cognition_feeling' in n.semantic_frame.attribute_codes
                   for n in plan.nuclei)


@pytest.mark.parametrize('q3', [False, True])
def test_nominal_cognition_inverse_requires_whole_feeling_object_without_author_replay(q3):
    from types import SimpleNamespace
    from unittest.mock import patch
    prepared = prepare_emlis_meaning((begin if q3 else initial)(NOMINAL_COGNITION_FEELING + '。', '机を拭いた。'))
    plan = build_updated_grounded_plan(prepared)
    out = realize_emlis_thread_body(prepared)
    assert out.artifact, out.reason_codes
    resolver = prepared.thread.resolver()
    selected = project_thread_meaning(prepared, plan).selected_reception
    sentence = surface.build_grounded_sentence_plan(plan, resolver)
    follow = out.artifact.reception
    def passes(changed):
        with patch('emlis_ai_grounded_observation_gate.replay_source_grounded_human_reception_from_plan', return_value=SimpleNamespace(text=changed)), patch(
            'emlis_ai_grounded_human_reception._author_source_grounded_reception_clauses', side_effect=AssertionError('no author replay')):
            return evaluate_grounded_surface_body_inverse(body=out.artifact.text.replace(follow, changed).encode(),
                plan=plan, sentence_plan=sentence, resolver=resolver, selected_subjective_input=selected).passed
    assert passes(follow)
    for old, new in [
        ('課題を終えるように急がなくても、', ''),
        ('もう一度話せると思えたことが', ''),
        ('話せると思えた', '話した'),
        ('うれしい', 'うれしくない'),
        ('という気持ち', 'という変化'),
        ('という気持ち', 'という弟の気持ち'),
        ('課題を終える', '弟が課題を終える'),
        ('受け止めています', '受け止めていません'),
        (NOMINAL_COGNITION_FEELING + 'という気持ち', 'その気持ち'),
    ]:
        changed = follow.replace(old, new)
        assert changed != follow and not passes(changed), (old, new)


RECEIVED_PAST_FEELING = '連絡できなかったけれど、訪ねたときに急かさず待ってもらえて安心した'


@pytest.mark.parametrize('q3', [False, True])
@pytest.mark.parametrize('past', [RECEIVED_PAST_FEELING,
    '話したときに否定せず受け入れてくれて嬉しかった',
    '私は話を聞いてもらえて少し落ち着いた'])
@continue_assertions
def test_received_past_feeling_and_current_cognition_keep_independent_duties(q3, past):
    from emlis_ai_grounded_observation_plan import is_grounded_positive_feeling
    prepared = prepare_emlis_meaning((begin if q3 else initial)(
        past + '。' + NOMINAL_COGNITION_FEELING + '。', '机を拭いた。'))
    plan = build_updated_grounded_plan(prepared)
    resolver = prepared.thread.resolver()
    feelings = [n for n in plan.nuclei if is_grounded_positive_feeling(n)]
    retained_assertion(lambda: (len(feelings) == 2), 'len(feelings) == 2')
    retained_assertion(lambda: ([resolver.resolve(n.source_span_ids[0]).raw_text for n in feelings] == [past, NOMINAL_COGNITION_FEELING]), '[resolver.resolve(n.source_span_ids[0]).raw_text for n in feelings] == [past, NOMINAL_COGNITION_FEELING]')
    retained_assertion(lambda: ([n.semantic_frame.time_scope for n in feelings] == ['past', 'current_input']), "[n.semantic_frame.time_scope for n in feelings] == ['past', 'current_input']")
    moves = plan.response_plan.human_reception_plan.moves
    retained_assertion(lambda: ([m.reception_act for m in moves] == ['recognize_lived_change', 'recognize_lived_change', 'honor_concrete_effort']), "[m.reception_act for m in moves] == ['recognize_lived_change', 'recognize_lived_change', 'honor_concrete_effort']")
    retained_assertion(lambda: (all(not m.support_nucleus_ids for m in moves)), 'all((not m.support_nucleus_ids for m in moves))')
    retained_assertion(lambda: ([m.target_nucleus_ids for m in moves[:2]] == [(n.nucleus_id,) for n in feelings]), '[m.target_nucleus_ids for m in moves[:2]] == [(n.nucleus_id,) for n in feelings]')
    selected = project_thread_meaning(prepared, plan).selected_reception
    consumed = [ref for d in selected.decisions for ref in d.selected_contribution_refs]
    retained_assertion(lambda: (len(consumed) == len(set(consumed)) and all(d.selected_contribution_refs for d in selected.decisions)), 'len(consumed) == len(set(consumed)) and all((d.selected_contribution_refs for d in selected.decisions))')
    out = realize_emlis_thread_body(prepared)
    retained_assertion(lambda: (out.artifact), 'out.artifact', lambda: (out.reason_codes))
    follow = out.artifact.reception
    first = past + 'という気持ちも、'
    second = NOMINAL_COGNITION_FEELING + 'という気持ちも、'
    retained_assertion(lambda: follow.count(first) == follow.count(second) == 1,
                       'the complete past feeling and current cognition each occur once')
    retained_assertion(lambda: follow.startswith(first + second + '見過ごさず、受け止めています。'),
                       'both feelings share the reception without losing either object')
    retained_assertion(lambda: ('机を拭いたことを大切に思っています。' in out.artifact.reception), "'机を拭いたことを大切に思っています。' in out.artifact.reception")
    retained_assertion(lambda: (out.artifact.reception.index(past) < out.artifact.reception.index(NOMINAL_COGNITION_FEELING) < out.artifact.reception.index('机を拭いた')), "out.artifact.reception.index(past) < out.artifact.reception.index(NOMINAL_COGNITION_FEELING) < out.artifact.reception.index('机を拭いた')")
    retained_assertion(lambda: ('一つの状態' not in out.artifact.observation), "'一つの状態' not in out.artifact.observation")
    retained_assertion(lambda: ('を背景に' not in out.artifact.reception and 'を支えている' not in out.artifact.reception), "'を背景に' not in out.artifact.reception and 'を支えている' not in out.artifact.reception")


@pytest.mark.parametrize('memo', [
    '弟は' + RECEIVED_PAST_FEELING,
    '友人によると、' + RECEIVED_PAST_FEELING,
    '友人の感想です。' + RECEIVED_PAST_FEELING,
    '「' + RECEIVED_PAST_FEELING + '」',
    '「' + RECEIVED_PAST_FEELING,
    RECEIVED_PAST_FEELING + 'と友人は言った',
    RECEIVED_PAST_FEELING + 'とは限らない',
    RECEIVED_PAST_FEELING + 'わけではない',
    RECEIVED_PAST_FEELING.replace('安心した', '安心しなかった'),
    RECEIVED_PAST_FEELING.replace('安心した', '安心したかもしれない'),
    RECEIVED_PAST_FEELING.replace('安心した', '安心したら'),
    RECEIVED_PAST_FEELING.replace('安心した', '安心している'),
    RECEIVED_PAST_FEELING + '？',
    '明日は' + RECEIVED_PAST_FEELING,
])
def test_received_past_feeling_does_not_promote_foreign_report_or_nonaffirmative_host(memo):
    plan = build_updated_grounded_plan(prepare_emlis_meaning(initial(memo + '。')))
    assert not any('lexical:source_received_past_feeling' in n.semantic_frame.attribute_codes for n in plan.nuclei)


@pytest.mark.parametrize('q3', [False, True])
@continue_assertions
def test_received_past_pair_inverse_requires_each_complete_object_without_author_replay(q3):
    from types import SimpleNamespace
    from unittest.mock import patch
    prepared = prepare_emlis_meaning((begin if q3 else initial)(
        RECEIVED_PAST_FEELING + '。' + NOMINAL_COGNITION_FEELING + '。', '机を拭いた。'))
    plan = build_updated_grounded_plan(prepared)
    out = realize_emlis_thread_body(prepared)
    retained_assertion(lambda: (out.artifact), 'out.artifact', lambda: (out.reason_codes))
    resolver = prepared.thread.resolver()
    selected = project_thread_meaning(prepared, plan).selected_reception
    sentence = surface.build_grounded_sentence_plan(plan, resolver)
    follow = out.artifact.reception
    def passes(changed):
        with patch('emlis_ai_grounded_observation_gate.replay_source_grounded_human_reception_from_plan', return_value=SimpleNamespace(text=changed)), patch(
            'emlis_ai_grounded_human_reception._author_source_grounded_reception_clauses', side_effect=AssertionError('no author replay')):
            return evaluate_grounded_surface_body_inverse(body=out.artifact.text.replace(follow, changed).encode(),
                plan=plan, sentence_plan=sentence, resolver=resolver, selected_subjective_input=selected).passed
    retained_assertion(lambda: (passes(follow)), 'passes(follow)')
    for old, new in [
        ('連絡できなかったけれど、', ''),
        ('急かさず', '急かして'),
        ('安心した', '安心している'),
        ('安心した', '安心しなかった'),
        (RECEIVED_PAST_FEELING + 'という気持ち', 'その気持ち'),
        (RECEIVED_PAST_FEELING, '弟が' + RECEIVED_PAST_FEELING),
        ('話せると思えた', '話した'),
        (RECEIVED_PAST_FEELING + 'という気持ちも、', ''),
        (NOMINAL_COGNITION_FEELING + 'という気持ちも、', ''),
        ('見過ごさず、受け止めています。', ''),
        ('受け止めています', '受け止めていません'),
        ('ことがうれしい', 'ことがうれしくない'),
        (RECEIVED_PAST_FEELING + 'という気持ちも、' + NOMINAL_COGNITION_FEELING,
         NOMINAL_COGNITION_FEELING + 'という気持ちも、' + RECEIVED_PAST_FEELING),
        ('机を拭いた', '机を拭かなかった'),
        ('机を拭いた', '兄が机を拭いた'),
        ('机を拭いたことを大切に思っています。', ''),
    ]:
        changed = follow.replace(old, new)
        retained_assertion(lambda: (changed != follow and not passes(changed)), 'changed != follow and (not passes(changed))', lambda: ((old, new)))


@pytest.mark.parametrize('action', ['', '机を拭いた。'])
def test_received_past_single_observation_does_not_promote_time_to_now(action):
    out = realize_emlis_thread_body(prepare_emlis_meaning(initial(RECEIVED_PAST_FEELING + '。', action)))
    assert out.artifact, out.reason_codes
    assert RECEIVED_PAST_FEELING in out.artifact.observation
    assert '今は' not in out.artifact.observation


@pytest.mark.parametrize('action', ['', '机を拭いた。'])
def test_received_past_pair_direct_projection_consumes_each_duty_once(action):
    from test_cmee_final_stage1_generic_move_projection import _full_surface_artifacts
    result = _full_surface_artifacts({'case_id': 'synthetic-independent-positive-pair', 'input': {
        'thought_text': RECEIVED_PAST_FEELING + '。' + NOMINAL_COGNITION_FEELING + '。',
        'action_text': action, 'categories': ['仕事'], 'emotions': [{'type': '不安', 'strength': 'medium'}]}})
    assert result.inverse.passed and result.gate.passed
    assert len(result.selected_subjective_input.decisions) == (3 if action else 2)
    refs = [ref for d in result.selected_subjective_input.decisions for ref in d.selected_contribution_refs]
    assert len(refs) == len(set(refs))
    assert RECEIVED_PAST_FEELING + 'という気持ち' in result.surface.text
    assert NOMINAL_COGNITION_FEELING + 'という気持ち' in result.surface.text


DENIED_RESOLUTION_COGNITION = '不安が消えたわけではないけれど、別の方法もありそうだと思えた'


@pytest.mark.parametrize('q3', [False, True])
@pytest.mark.parametrize('clause', [DENIED_RESOLUTION_COGNITION,
    '緊張がなくなったわけではありませんが、他の手順もありそうだと思いました',
    '痛みが取れたわけじゃないけど、休む以外の過ごし方もありそうだと思えました'])
def test_denied_resolution_keeps_each_host_and_prior_context(q3, clause):
    import re
    request = (begin if q3 else initial)(
        '昨日は会議だった。' + clause + '。', '机を拭いた。')
    prepared = prepare_emlis_meaning(request)
    plan = build_updated_grounded_plan(prepared)
    target = next(n for n in plan.nuclei if 'lexical:source_denied_resolution' in n.semantic_frame.attribute_codes)
    frame = target.semantic_frame
    assert (frame.predicate_kind, frame.modality, frame.polarity, frame.time_scope) == ('change', 'fact', 'mixed', 'current_input')
    codes = frame.attribute_codes
    assert 'operator:positive_change' not in codes and 'operator:performed_action' not in codes
    assert any(c.endswith(':under_present_denial') for c in codes)
    assert any(c.endswith(':under_past_cognition') for c in codes)
    assert prepared.thread.resolver().resolve(target.source_span_ids[0]).raw_text == clause
    moves = plan.response_plan.human_reception_plan.moves
    assert moves[0].target_nucleus_ids == (target.nucleus_id,)
    assert all(not m.support_nucleus_ids for m in moves)
    out = realize_emlis_thread_body(prepared)
    assert out.artifact, out.reason_codes
    engine = MeaningExperienceEngine()
    checkpoint = engine.prepare_emlis_update(request)
    actual = engine.generate(replace(request, emlis_thread=replace(
        request.emlis_thread, prepared_meaning_checkpoint_ref=checkpoint.checkpoint_id)))
    assert actual.artifact, actual.reason_codes
    assert actual.question is None and actual.body_state == 'FINAL'
    finite = re.sub(r'思いました$', '思った', clause)
    finite = re.sub(r'思えました$', '思えた', finite)
    for artifact in (out.artifact, actual.artifact):
        assert finite + 'のですね。' in artifact.observation
        assert '昨日は会議だった' in artifact.observation
        assert clause + 'という言葉' in artifact.reception
        assert artifact.reception.index(clause) < artifact.reception.index('机を拭いた')
        assert '実際の行動' not in artifact.reception and 'という変化' not in artifact.observation
        assert '思いましたのですね' not in artifact.observation
        assert '思えましたのですね' not in artifact.observation


@pytest.mark.parametrize('memo', [
    '弟は' + DENIED_RESOLUTION_COGNITION,
    '友人によると、' + DENIED_RESOLUTION_COGNITION,
    '友人の感想です。' + DENIED_RESOLUTION_COGNITION,
    '友人の説明です。' + DENIED_RESOLUTION_COGNITION,
    '弟が説明した。' + DENIED_RESOLUTION_COGNITION,
    '昨日の自分の気持ちです。' + DENIED_RESOLUTION_COGNITION,
    '同僚が答えました。' + DENIED_RESOLUTION_COGNITION,
    '以前の自分の感想でした。' + DENIED_RESOLUTION_COGNITION,
    '父が自分の意見を述べた。' + DENIED_RESOLUTION_COGNITION,
    '父の要望を伝えた。' + DENIED_RESOLUTION_COGNITION,
    '私は次のように話した。' + DENIED_RESOLUTION_COGNITION,
    '自分の意見をこう伝えた。' + DENIED_RESOLUTION_COGNITION,
    '兄こそ自分の意見を述べた。' + DENIED_RESOLUTION_COGNITION,
    '兄自身、自分の意見を述べた。' + DENIED_RESOLUTION_COGNITION,
    '兄本人、自分の意見を述べた。' + DENIED_RESOLUTION_COGNITION,
    '兄まで自分の意見を述べた。' + DENIED_RESOLUTION_COGNITION,
    '兄だって自分の意見を述べた。' + DENIED_RESOLUTION_COGNITION,
    '「' + DENIED_RESOLUTION_COGNITION + '」',
    '「' + DENIED_RESOLUTION_COGNITION,
    DENIED_RESOLUTION_COGNITION + 'と弟が言った',
    DENIED_RESOLUTION_COGNITION.replace('わけではない', 'わけではなかった'),
    DENIED_RESOLUTION_COGNITION.replace('消えた', '消えない'),
    DENIED_RESOLUTION_COGNITION.replace('わけではない', 'わけではないかもしれない'),
    DENIED_RESOLUTION_COGNITION.replace('思えた', '思えなかった'),
    DENIED_RESOLUTION_COGNITION.replace('思えた', '思えれば'),
    DENIED_RESOLUTION_COGNITION.replace('ありそうだと思えた', 'あった'),
    DENIED_RESOLUTION_COGNITION + '？',
    '明日は' + DENIED_RESOLUTION_COGNITION,
])
def test_denied_resolution_does_not_borrow_foreign_or_nonfinite_hosts(memo):
    plan = build_updated_grounded_plan(prepare_emlis_meaning(initial(memo + '。')))
    assert not any('lexical:source_denied_resolution' in n.semantic_frame.attribute_codes for n in plan.nuclei)


@pytest.mark.parametrize('q3', [False, True])
def test_denied_resolution_inverse_retains_both_scopes_without_author_replay(q3):
    from types import SimpleNamespace
    from unittest.mock import patch
    prepared = prepare_emlis_meaning((begin if q3 else initial)(
        '昨日は会議だった。' + DENIED_RESOLUTION_COGNITION + '。', '机を拭いた。'))
    plan = build_updated_grounded_plan(prepared)
    out = realize_emlis_thread_body(prepared)
    assert out.artifact, out.reason_codes
    resolver = prepared.thread.resolver()
    selected = project_thread_meaning(prepared, plan).selected_reception
    sentence = surface.build_grounded_sentence_plan(plan, resolver)
    def passes(observation, reception):
        body = out.artifact.text.replace(out.artifact.observation, observation).replace(out.artifact.reception, reception)
        with patch('emlis_ai_grounded_observation_gate.replay_source_grounded_human_reception_from_plan', return_value=SimpleNamespace(text=reception)), patch(
            'emlis_ai_grounded_human_reception._author_source_grounded_reception_clauses', side_effect=AssertionError('no author replay')):
            return evaluate_grounded_surface_body_inverse(body=body.encode(), plan=plan,
                sentence_plan=sentence, resolver=resolver, selected_subjective_input=selected).passed
    assert passes(out.artifact.observation, out.artifact.reception)
    for old, new in [
        ('わけではない', ''), ('わけではない', 'わけではなかった'),
        ('消えた', '消えない'), ('ありそうだと思えた', 'あった'),
        ('思えた', '思えなかった'), ('不安が', '弟の不安が'),
        ('不安が消えたわけではないけれど、', ''),
        ('別の方法もありそうだと思えた', ''),
    ]:
        observation = out.artifact.observation.replace(old, new)
        reception = out.artifact.reception.replace(old, new)
        assert observation != out.artifact.observation and reception != out.artifact.reception
        assert not passes(observation, out.artifact.reception), (old, new, 'observation')
        assert not passes(out.artifact.observation, reception), (old, new, 'reception')
    assert not passes(out.artifact.observation, out.artifact.reception + 'もう大丈夫です。')


@pytest.mark.parametrize('action', ['', '机を拭いた。'])
def test_denied_resolution_direct_projection_preserves_context_and_unique_duties(action):
    from test_cmee_final_stage1_generic_move_projection import _full_surface_artifacts
    result = _full_surface_artifacts({'case_id': 'synthetic-scoped-denial', 'input': {
        'thought_text': '昨日は会議だった。' + DENIED_RESOLUTION_COGNITION + '。',
        'action_text': action, 'categories': ['仕事'], 'emotions': [{'type': '不安', 'strength': 'medium'}]}})
    assert result.inverse.passed and result.gate.passed
    assert DENIED_RESOLUTION_COGNITION + 'という言葉' in result.surface.text
    refs = [ref for d in result.selected_subjective_input.decisions for ref in d.selected_contribution_refs]
    assert len(refs) == len(set(refs))


@pytest.mark.parametrize('scope_case', ['no_resolver', 'missing_scope', 'forged_scope', 'unbound_source'])
def test_denied_resolution_outer_requires_complete_source_scope_proof(scope_case):
    from cocolon_meaning_experience_engine import emlis_v1a
    prepared = prepare_emlis_meaning(initial(DENIED_RESOLUTION_COGNITION + '。'))
    plan = build_updated_grounded_plan(prepared)
    resolver = prepared.thread.resolver()
    target = next(n for n in plan.nuclei if 'lexical:source_denied_resolution' in n.semantic_frame.attribute_codes)
    kwargs = {'stage1_response_schema_version': emlis_v1a.CMEE_STAGE1_RESPONSE_SCHEMA_VERSION_V2,
              'resolver': resolver}
    check = emlis_v1a._cmee_assert_current_first_person_scope_supported
    check(DENIED_RESOLUTION_COGNITION + '。', plan, **kwargs)
    value = DENIED_RESOLUTION_COGNITION + '。'
    if scope_case == 'no_resolver':
        kwargs['resolver'] = None
    elif scope_case in {'missing_scope', 'forged_scope'}:
        codes = tuple(c for c in target.semantic_frame.attribute_codes
                      if not c.startswith('source_clause_scope:assertion:'))
        if scope_case == 'forged_scope':
            codes += ('source_clause_scope:assertion:999:1000:under_present_denial',)
        changed = replace(target, semantic_frame=replace(target.semantic_frame, attribute_codes=codes))
        plan = replace(plan, nuclei=tuple(changed if n.nucleus_id == target.nucleus_id else n for n in plan.nuclei))
    else:
        value = '不安が消えた。'
    with pytest.raises(emlis_v1a.CMEEVerticalError, match='current_experiencer_or_time_scope_unsupported'):
        check(value, plan, **kwargs)


@pytest.mark.parametrize('other_sentence', [
    '不安が消えた。',
    '弟は不安を感じている。',
    '昨日は不安だった。',
])
@pytest.mark.parametrize('before', [False, True])
def test_denied_resolution_outer_exemption_does_not_cover_other_sentences(other_sentence, before):
    from cocolon_meaning_experience_engine import emlis_v1a
    prepared = prepare_emlis_meaning(initial(DENIED_RESOLUTION_COGNITION + '。'))
    plan = build_updated_grounded_plan(prepared)
    resolver = prepared.thread.resolver()
    kwargs = {'stage1_response_schema_version': emlis_v1a.CMEE_STAGE1_RESPONSE_SCHEMA_VERSION_V2,
              'resolver': resolver}
    check = emlis_v1a._cmee_assert_current_first_person_scope_supported
    original = DENIED_RESOLUTION_COGNITION + '。'
    check(original, plan, **kwargs)
    value = other_sentence + original if before else original + other_sentence
    with pytest.raises(emlis_v1a.CMEEVerticalError, match='current_experiencer_or_time_scope_unsupported'):
        check(value, plan, **kwargs)


@pytest.mark.parametrize('prefix', [
    '私の要望を伝えた。', '面談では、自分の意見を述べた。', '父には自分の意見を伝えた。',
])
def test_denied_resolution_does_not_treat_completed_self_expression_as_report(prefix):
    prepared = prepare_emlis_meaning(initial(prefix + DENIED_RESOLUTION_COGNITION + '。', '机を拭いた。'))
    plan = build_updated_grounded_plan(prepared)
    assert any('lexical:source_denied_resolution' in n.semantic_frame.attribute_codes for n in plan.nuclei)
    out = realize_emlis_thread_body(prepared)
    assert out.artifact, out.reason_codes
    assert prefix.rstrip('。') in out.artifact.observation
    assert DENIED_RESOLUTION_COGNITION + 'という言葉' in out.artifact.reception


@pytest.mark.parametrize('action', ['', '机を拭いた。'])
def test_denied_resolution_outer_negative_reception_requires_owned_whole_source(action):
    from unittest.mock import patch
    from cocolon_meaning_experience_engine import emlis_v1a
    source_clause = '痛みが取れたわけじゃないけど、休む以外の過ごし方もありそうだと思えました'
    request = initial(source_clause + '。', action)
    engine = MeaningExperienceEngine()
    checkpoint = engine.prepare_emlis_update(request)
    check = emlis_v1a._validate_reception_semantic_compatibility
    captured = []
    def capture(source, lines, projection):
        captured.append((source, lines, projection))
        return check(source, lines, projection)
    with patch.object(emlis_v1a, '_validate_reception_semantic_compatibility', side_effect=capture):
        actual = engine.generate(replace(request, emlis_thread=replace(
            request.emlis_thread, prepared_meaning_checkpoint_ref=checkpoint.checkpoint_id)))
    assert actual.artifact and captured, actual.reason_codes
    source, lines, projection = captured[-1]
    target = next(line for line in lines if line.binding.line_role == 'human_follow')
    for extra in ('そのつらさも受け止めています。', 'ほかの痛みも受け止めています。'):
        changed = replace(target, text=target.text + extra)
        with pytest.raises(emlis_v1a.CMEEVerticalError, match='reception_negative_meaning_promotion'):
            check(source, tuple(changed if line is target else line for line in lines), projection)


def test_denied_resolution_keeps_independent_finite_line_beside_required_relation():
    prepared = prepare_emlis_meaning(initial(
        '昨日は会議だった。でも午後は休憩だった。' + DENIED_RESOLUTION_COGNITION + '。', '机を拭いた。'))
    plan = build_updated_grounded_plan(prepared)
    assert plan.coverage_requirements.required_relation_ids
    out = realize_emlis_thread_body(prepared)
    assert out.artifact, out.reason_codes
    assert '昨日は会議だった' in out.artifact.observation and '午後は休憩だった' in out.artifact.observation
    assert DENIED_RESOLUTION_COGNITION + 'のですね。' in out.artifact.observation
    assert 'という変化' not in out.artifact.observation


NOMINAL_PAST_JOY = '話した後も、説明を聞いてもらえたことが嬉しかった'
NOMINAL_PAST_RELIEF = '十分伝わったとは思わないけど、相談できたことで安心した'


@pytest.mark.parametrize('q3', [False, True])
@pytest.mark.parametrize('action', ['', '机を拭いた。'])
@pytest.mark.parametrize('joy', [NOMINAL_PAST_JOY, '相談を聞いてくれたことがうれしかった'])
@continue_assertions
def test_nominal_past_pair_keeps_both_feelings_with_their_whole_objects(q3, action, joy):
    from emlis_ai_grounded_observation_plan import is_grounded_positive_feeling
    prepared = prepare_emlis_meaning((begin if q3 else initial)(
        joy + '。' + NOMINAL_PAST_RELIEF + '。', action))
    plan = build_updated_grounded_plan(prepared)
    feelings = [n for n in plan.nuclei if is_grounded_positive_feeling(n)]
    retained_assertion(lambda: (len(feelings) == 2), 'len(feelings) == 2')
    retained_assertion(lambda: (all(n.semantic_frame.time_scope == 'past' for n in feelings)), "all((n.semantic_frame.time_scope == 'past' for n in feelings))")
    retained_assertion(lambda: (all('lexical:source_nominal_past_feeling' in n.semantic_frame.attribute_codes for n in feelings)), "all(('lexical:source_nominal_past_feeling' in n.semantic_frame.attribute_codes for n in feelings))")
    retained_assertion(lambda: (not any(r.retention == 'required' or r.type != 'uncertain_connection' for r in plan.relations)), "not any((r.retention == 'required' or r.type != 'uncertain_connection' for r in plan.relations))")
    moves = plan.response_plan.human_reception_plan.moves
    retained_assertion(lambda: ([m.reception_act for m in moves] == ['recognize_lived_change'] * 2 + (['honor_concrete_effort'] if action else [])), "[m.reception_act for m in moves] == ['recognize_lived_change'] * 2 + (['honor_concrete_effort'] if action else [])")
    retained_assertion(lambda: (all(not m.support_nucleus_ids for m in moves)), 'all((not m.support_nucleus_ids for m in moves))')
    out = realize_emlis_thread_body(prepared)
    retained_assertion(lambda: (out.artifact), 'out.artifact', lambda: (out.reason_codes))
    follow = out.artifact.reception
    first = joy + 'という気持ち'
    second = NOMINAL_PAST_RELIEF + 'という気持ち'
    retained_assertion(lambda: follow.count(first) == follow.count(second) == 1,
                       'both past feelings retain their complete objects once')
    if action:
        expected = first + 'も、' + second + 'も、見過ごさず、受け止めています。机を拭いたことを大切に思っています。'
    else:
        expected = first + 'を見過ごさず、受け止めています。' + second + 'を受け止めています。'
    retained_assertion(lambda: follow == expected, 'the action has its own reception after both feelings',
                       lambda: (expected, follow))
    retained_assertion(lambda: (follow.index(joy) < follow.index(NOMINAL_PAST_RELIEF)), 'follow.index(joy) < follow.index(NOMINAL_PAST_RELIEF)')
    retained_assertion(lambda: ('今は' not in out.artifact.observation and '一つの状態' not in out.artifact.observation), "'今は' not in out.artifact.observation and '一つの状態' not in out.artifact.observation")
    retained_assertion(lambda: ('を背景に' not in follow and 'を支えている' not in follow), "'を背景に' not in follow and 'を支えている' not in follow")
    if action:
        retained_assertion(lambda: (follow.index(NOMINAL_PAST_RELIEF) < follow.index('机を拭いた')), "follow.index(NOMINAL_PAST_RELIEF) < follow.index('机を拭いた')")


@pytest.mark.parametrize('memo', [
    '弟は' + NOMINAL_PAST_RELIEF,
    '弟だけ、相談できたことで安心した',
    '弟のみ、相談できたことで安心した',
    '弟って、相談できたことで安心した',
    '弟自身、相談できたことで安心した',
    '弟が話した後、相談できたことで安心した',
    '友人によると、' + NOMINAL_PAST_RELIEF,
    '友人の感想。' + NOMINAL_PAST_RELIEF,
    '友人の感想です。' + NOMINAL_PAST_RELIEF,
    '友人は話した。' + NOMINAL_PAST_RELIEF,
    '「' + NOMINAL_PAST_RELIEF + '」',
    '「' + NOMINAL_PAST_RELIEF,
    NOMINAL_PAST_RELIEF + 'と友人は言った',
    NOMINAL_PAST_RELIEF + 'とは限らない',
    NOMINAL_PAST_RELIEF + 'わけではない',
    NOMINAL_PAST_RELIEF.replace('安心した', '安心しなかった'),
    NOMINAL_PAST_RELIEF.replace('安心した', '安心したかもしれない'),
    NOMINAL_PAST_RELIEF.replace('安心した', '安心したら'),
    NOMINAL_PAST_RELIEF.replace('安心した', '安心している'),
    NOMINAL_PAST_RELIEF + '？',
    '明日は' + NOMINAL_PAST_RELIEF,
])
def test_nominal_past_feeling_requires_affirmative_current_user_host(memo):
    plan = build_updated_grounded_plan(prepare_emlis_meaning(initial(memo + '。')))
    assert not any('lexical:source_nominal_past_feeling' in n.semantic_frame.attribute_codes for n in plan.nuclei)


@pytest.mark.parametrize('q3', [False, True])
@continue_assertions
def test_nominal_past_pair_inverse_preserves_each_object_without_author_replay(q3):
    from types import SimpleNamespace
    from unittest.mock import patch
    prepared = prepare_emlis_meaning((begin if q3 else initial)(
        NOMINAL_PAST_JOY + '。' + NOMINAL_PAST_RELIEF + '。', '机を拭いた。'))
    plan = build_updated_grounded_plan(prepared)
    out = realize_emlis_thread_body(prepared)
    retained_assertion(lambda: (out.artifact), 'out.artifact', lambda: (out.reason_codes))
    resolver = prepared.thread.resolver()
    selected = project_thread_meaning(prepared, plan).selected_reception
    sentence = surface.build_grounded_sentence_plan(plan, resolver)
    follow = out.artifact.reception
    def passes(changed):
        with patch('emlis_ai_grounded_observation_gate.replay_source_grounded_human_reception_from_plan', return_value=SimpleNamespace(text=changed)), patch(
            'emlis_ai_grounded_human_reception._author_source_grounded_reception_clauses', side_effect=AssertionError('no author replay')):
            return evaluate_grounded_surface_body_inverse(body=out.artifact.text.replace(follow, changed).encode(),
                plan=plan, sentence_plan=sentence, resolver=resolver, selected_subjective_input=selected).passed
    retained_assertion(lambda: (passes(follow)), 'passes(follow)')
    for old, new in [
        ('話した後も、', ''), ('十分伝わったとは思わないけど、', ''),
        ('相談できた', '相談した'), ('安心した', '安心している'),
        ('嬉しかった', '嬉しくなかった'),
        (NOMINAL_PAST_RELIEF, '弟が' + NOMINAL_PAST_RELIEF),
        ('という気持ち', 'という変化'), ('受け止めています', '受け止めていません'),
        (NOMINAL_PAST_JOY + 'という気持ちも、', ''),
        (NOMINAL_PAST_RELIEF + 'という気持ちも、', ''),
        ('見過ごさず、受け止めています。', ''),
        ('安心した', '安心しなかった'),
        (NOMINAL_PAST_JOY + 'という気持ちも、' + NOMINAL_PAST_RELIEF,
         NOMINAL_PAST_RELIEF + 'という気持ちも、' + NOMINAL_PAST_JOY),
        ('机を拭いた', '机を拭かなかった'),
        ('机を拭いた', '兄が机を拭いた'),
        ('机を拭いたことを大切に思っています。', ''),
    ]:
        changed = follow.replace(old, new)
        retained_assertion(lambda: (changed != follow and not passes(changed)), 'changed != follow and (not passes(changed))', lambda: ((old, new)))


@pytest.mark.parametrize('action', ['', '机を拭いた。'])
def test_nominal_past_pair_direct_compile_consumes_each_feeling_once(action):
    from test_cmee_final_stage1_generic_move_projection import _full_surface_artifacts
    result = _full_surface_artifacts({'case_id': 'synthetic-nominal-past-pair', 'input': {
        'thought_text': NOMINAL_PAST_JOY + '。' + NOMINAL_PAST_RELIEF + '。',
        'action_text': action, 'categories': ['仕事'], 'emotions': [{'type': '不安', 'strength': 'medium'}]}})
    assert result.inverse.passed and result.gate.passed
    decisions = result.selected_subjective_input.decisions
    assert len(decisions) == (3 if action else 2)
    refs = [ref for d in decisions for ref in d.selected_contribution_refs]
    assert len(refs) == len(set(refs)) and all(d.selected_contribution_refs for d in decisions)
    assert NOMINAL_PAST_JOY + 'という気持ち' in result.surface.text
    assert NOMINAL_PAST_RELIEF + 'という気持ち' in result.surface.text


@pytest.mark.parametrize('action', ['', '机を拭いた。'])
def test_nominal_past_single_keeps_finite_past_in_observation(action):
    out = realize_emlis_thread_body(prepare_emlis_meaning(initial(NOMINAL_PAST_RELIEF + '。', action)))
    assert out.artifact, out.reason_codes
    assert NOMINAL_PAST_RELIEF in out.artifact.observation
    assert '今は' not in out.artifact.observation
    assert NOMINAL_PAST_RELIEF + 'という気持ち' in out.artifact.reception


@pytest.mark.parametrize('action', ['話したかった内容を伝えた。', '書きたかった気持ちを書いた。'])
def test_nominal_past_pair_outer_scope_keeps_desire_inside_communicated_object(action):
    import test_cmee_nls_v3_batch001_unified_stage1_bridge as bridge
    row = {'case_id': 'synthetic-nominal-past-outer', 'input': {
        'thought_text': NOMINAL_PAST_JOY + '。' + NOMINAL_PAST_RELIEF + '。',
        'action_text': action, 'categories': ['仕事'], 'emotions': [{'type': '平穏', 'strength': 'medium'}]}}
    out = MeaningExperienceEngine().generate(bridge._request_from_canonical_row(row))
    assert out.artifact, out.reason_codes
    assert NOMINAL_PAST_JOY in out.artifact.reception and NOMINAL_PAST_RELIEF in out.artifact.reception
    assert action.rstrip('。') in out.artifact.reception


@pytest.mark.parametrize('unbound', ['話したかった。', '話したかった内容を伝えたい。',
    '話したかった内容を伝えたかもしれない。', '話したかった内容を伝えなかった。'])
def test_nominal_past_scope_exemption_requires_matching_completed_source(unbound):
    from cocolon_meaning_experience_engine import emlis_v1a as v
    memo = NOMINAL_PAST_JOY + '。' + NOMINAL_PAST_RELIEF + '。'
    action = '話したかった内容を伝えた。'
    prepared = prepare_emlis_meaning(initial(memo, action))
    plan = build_updated_grounded_plan(prepared)
    kwargs = dict(stage1_response_schema_version=v.CMEE_STAGE1_RESPONSE_SCHEMA_VERSION_V2,
                  resolver=prepared.thread.resolver())
    v._cmee_assert_current_first_person_scope_supported(memo + action, plan, **kwargs)
    with pytest.raises(v.CMEEVerticalError, match='current_experiencer_or_time_scope_unsupported'):
        v._cmee_assert_current_first_person_scope_supported(memo + unbound, plan, **kwargs)


@pytest.mark.parametrize('invalid', ['no_resolver', 'not_performed', 'different_field', 'two_desires', 'prior_cognition'])
def test_nominal_past_communicated_object_requires_complete_action_proof(invalid):
    from cocolon_meaning_experience_engine import emlis_v1a as v
    memo = NOMINAL_PAST_JOY + '。' + NOMINAL_PAST_RELIEF + '。'
    action = ('帰りたかったが、質問したかった内容を伝えた。' if invalid == 'two_desires'
              else '帰りたいと思ったが、質問したかった内容を伝えた。' if invalid == 'prior_cognition'
              else '質問したかった内容を伝えた。')
    prepared = prepare_emlis_meaning(initial(memo, action))
    # Isolate the object proof from the pre-existing directional-relation
    # allowance; no relation is offered as alternative time-scope evidence.
    plan = replace(build_updated_grounded_plan(prepared), relations=())
    kwargs = dict(stage1_response_schema_version=v.CMEE_STAGE1_RESPONSE_SCHEMA_VERSION_V2,
                  resolver=prepared.thread.resolver())
    if invalid not in {'two_desires', 'prior_cognition'}:
        v._cmee_assert_current_first_person_scope_supported(memo + action, plan, **kwargs)
    if invalid == 'no_resolver':
        kwargs['resolver'] = None
    elif invalid in {'not_performed', 'different_field'}:
        target = next(n for n in plan.nuclei if n.source_fields == ('memo_action',))
        changed = (replace(target, semantic_frame=replace(target.semantic_frame,
            attribute_codes=tuple(c for c in target.semantic_frame.attribute_codes if c != 'operator:performed_action')))
            if invalid == 'not_performed' else replace(target, source_fields=('memo',)))
        plan = replace(plan, nuclei=tuple(changed if n == target else n for n in plan.nuclei))
    with pytest.raises(v.CMEEVerticalError, match='current_experiencer_or_time_scope_unsupported'):
        v._cmee_assert_current_first_person_scope_supported(memo + action, plan, **kwargs)


NOMINAL_BACKGROUND_JOY = '会議が済んだ後、考えが合わないままでも相談できたことが嬉しかった'


@pytest.mark.parametrize('q3', [False, True])
@pytest.mark.parametrize('action', ['', '机を拭いた。'])
@pytest.mark.parametrize('feeling', [
    NOMINAL_BACKGROUND_JOY,
    'それでも' + NOMINAL_BACKGROUND_JOY,
    'でも、私が議論が終わった時、結論が決まらないままで話せたことに安心した',
])
def test_nominal_background_initial_keeps_time_state_and_outer_feeling(q3, action, feeling):
    import emlis_ai_grounded_observation_plan as gp
    prepared = prepare_emlis_meaning((begin if q3 else initial)(feeling + '。', action))
    plan = build_updated_grounded_plan(prepared)
    feelings = [n for n in plan.nuclei if 'lexical:source_nominal_past_feeling' in n.semantic_frame.attribute_codes]
    assert len(feelings) == 1 and gp.is_grounded_positive_feeling(feelings[0])
    assert feelings[0].semantic_frame.time_scope == 'past'
    assert feelings[0].grounding_kind == 'explicit'
    out = realize_emlis_thread_body(prepared)
    assert out.artifact, out.reason_codes
    assert feeling + 'という気持ち' in out.artifact.reception
    assert '今は' not in out.artifact.observation
    if action:
        assert '机を拭いたこと' in out.artifact.reception


@pytest.mark.parametrize('memo', [
    '弟は落ち込んだ。それでも' + NOMINAL_BACKGROUND_JOY,
    '妹が悩んでいた。でも、' + NOMINAL_BACKGROUND_JOY,
    'それでも弟が' + NOMINAL_BACKGROUND_JOY,
    'それでも友人によると、' + NOMINAL_BACKGROUND_JOY,
    'それでも会議が済んだ後、弟が違うままでも相談できたことで安心した',
    'それでも会議が済んだ後、妹だけ相談できたことで安心した',
    'それでも会議が済んだら、相談できたことで安心した',
    '明日、それでも' + NOMINAL_BACKGROUND_JOY,
    '「それでも' + NOMINAL_BACKGROUND_JOY + '」',
    'それでも' + NOMINAL_BACKGROUND_JOY + 'と弟は言った',
    'それでも' + NOMINAL_BACKGROUND_JOY + 'わけではない',
    'それでも' + NOMINAL_BACKGROUND_JOY.replace('嬉しかった', '嬉しくなかった'),
])
def test_nominal_background_rejects_foreign_hypothetical_reported_and_denied_hosts(memo):
    plan = build_updated_grounded_plan(prepare_emlis_meaning(initial(memo + '。')))
    assert not any('lexical:source_nominal_past_feeling' in n.semantic_frame.attribute_codes for n in plan.nuclei)


def test_nominal_background_explicit_self_resets_preceding_foreign_topic():
    memo = '弟は落ち込んだ。それでも私は' + NOMINAL_BACKGROUND_JOY + '。'
    plan = build_updated_grounded_plan(prepare_emlis_meaning(initial(memo)))
    feelings = [n for n in plan.nuclei if 'lexical:source_nominal_past_feeling' in n.semantic_frame.attribute_codes]
    assert len(feelings) == 1 and feelings[0].semantic_frame.actor == 'current_user'


def test_nominal_background_inverse_checks_complete_source_without_author_replay():
    from types import SimpleNamespace
    from unittest.mock import patch
    feeling = 'それでも' + NOMINAL_BACKGROUND_JOY
    prepared = prepare_emlis_meaning(begin(feeling + '。', '机を拭いた。'))
    plan = build_updated_grounded_plan(prepared)
    out = realize_emlis_thread_body(prepared)
    assert out.artifact
    selected = project_thread_meaning(prepared, plan).selected_reception
    sentence = surface.build_grounded_sentence_plan(plan, prepared.thread.resolver())
    follow = out.artifact.reception
    def passes(changed):
        with patch('emlis_ai_grounded_observation_gate.replay_source_grounded_human_reception_from_plan', return_value=SimpleNamespace(text=changed)), patch(
            'emlis_ai_grounded_human_reception._author_source_grounded_reception_clauses', side_effect=AssertionError('no author replay')):
            return evaluate_grounded_surface_body_inverse(body=out.artifact.text.replace(follow, changed).encode(),
                plan=plan, sentence_plan=sentence, resolver=prepared.thread.resolver(), selected_subjective_input=selected).passed
    assert passes(follow)
    for old, new in [('それでも', ''), ('会議が済んだ後、', ''), ('考えが合わないままでも', ''),
                     ('相談できた', '相談した'), ('嬉しかった', '嬉しい'), ('嬉しかった', '嬉しくなかった'),
                     ('という気持ち', 'という変化'), ('受け止めています', '受け止めていません')]:
        changed = follow.replace(old, new)
        assert changed != follow and not passes(changed), (old, new)


@pytest.mark.parametrize('q3', [False, True])
@pytest.mark.parametrize('action', ['', '机を拭いた。'])
@pytest.mark.parametrize('two_events', [False, True])
@continue_assertions
def test_nominal_background_answer_keeps_original_feelings_and_action(q3, action, two_events):
    memo = '誘われたのに、悲しかった。' + ('頼まれたのに、寂しかった。' if two_events else '') + NOMINAL_BACKGROUND_JOY + '。'
    request = (begin if q3 else initial)(memo, action)
    before = MeaningExperienceEngine().generate(request)
    retained_assertion(lambda: (before.artifact and before.question), 'before.artifact and before.question', lambda: (before.reason_codes))
    assert_invitation_reception(before.artifact.reception, two_events=two_events)
    retained_assertion(lambda: (NOMINAL_BACKGROUND_JOY + 'という気持ち' in before.artifact.reception), "NOMINAL_BACKGROUND_JOY + 'という気持ち' in before.artifact.reception")
    request = advance(request, 'その時は重かった。')
    after = MeaningExperienceEngine().generate(request)
    retained_assertion(lambda: (after.artifact), 'after.artifact', lambda: (after.reason_codes))
    assert_invitation_reception(after.artifact.reception, two_events=two_events, answer='その時の重さ')
    retained_assertion(lambda: (NOMINAL_BACKGROUND_JOY + 'という気持ち' in after.artifact.reception), "NOMINAL_BACKGROUND_JOY + 'という気持ち' in after.artifact.reception")
    if action:
        retained_assertion(lambda: ('机を拭いたこと' in before.artifact.reception and '机を拭いたこと' in after.artifact.reception), "'机を拭いたこと' in before.artifact.reception and '机を拭いたこと' in after.artifact.reception")


@pytest.mark.parametrize('memo', [
    '弟だけ落ち込んだ。それでも' + NOMINAL_BACKGROUND_JOY,
    '昨日、弟は落ち込んだ。それでも' + NOMINAL_BACKGROUND_JOY,
])
def test_nominal_background_prior_focus_and_temporal_topic_stays_unresolved(memo):
    plan = build_updated_grounded_plan(prepare_emlis_meaning(initial(memo + '。')))
    assert not any('lexical:source_nominal_past_feeling' in n.semantic_frame.attribute_codes for n in plan.nuclei)


def test_nominal_background_contrast_inverse_keeps_event_and_feeling_without_replay():
    from types import SimpleNamespace
    from unittest.mock import patch
    from test_cmee_final_stage1_generic_move_projection import _full_surface_artifacts
    event = 'すぐに話はまとまらず、少し待った'
    feeling = 'それでも' + NOMINAL_BACKGROUND_JOY
    row = {'case_id': 'synthetic-nominal-background-contrast', 'input': {
        'thought_text': event + '。' + feeling + '。', 'action_text': '机を拭いた。',
        'categories': ['仕事'], 'emotions': [{'type': '不安', 'strength': 'medium'}]}}
    result = _full_surface_artifacts(row)
    assert result.sentence_plan.recovery_stage == 'full'
    assert result.inverse.passed
    assert any(r.type == 'contrast' and r.retention == 'required' for r in result.plan.relations)
    follow = result.surface.text.split('Emlisから：\n')[1]
    assert event + 'ことと' + feeling + 'という気持ち' in follow
    assert 'その違いも含めて受け止めています。' in follow
    def passes(changed):
        with patch('emlis_ai_grounded_observation_gate.replay_source_grounded_human_reception_from_plan', return_value=SimpleNamespace(text=changed)), patch(
            'emlis_ai_grounded_human_reception._author_source_grounded_reception_clauses', side_effect=AssertionError('no author replay')):
            return evaluate_grounded_surface_body_inverse(body=result.surface.text.replace(follow, changed).encode(),
                plan=result.plan, sentence_plan=result.sentence_plan, resolver=result.resolver,
                selected_subjective_input=result.selected_subjective_input).passed
    assert passes(follow)
    for old, new in [(event + 'ことと', ''), ('それでも', ''), ('考えが合わないままでも', ''),
                     ('嬉しかった', '嬉しくなかった'), ('その違いも含めて', 'その結果として'),
                     (event, '弟が' + event), (feeling, '弟が' + feeling)]:
        changed = follow.replace(old, new)
        assert changed != follow and not passes(changed), (old, new)


@pytest.mark.parametrize('invalid', ['no_resolver', 'different_source'])
def test_nominal_background_outer_scope_requires_source_bound_feeling_ranges(invalid):
    from cocolon_meaning_experience_engine.emlis_v1a import _cmee_assert_current_first_person_scope_supported
    from cocolon_meaning_experience_engine.contracts import CMEE_STAGE1_RESPONSE_SCHEMA_VERSION_V2
    memo = '誘われたのに、悲しかった。' + NOMINAL_BACKGROUND_JOY + '。'
    prepared = prepare_emlis_meaning(initial(memo))
    plan = build_updated_grounded_plan(prepared)
    resolver = prepared.thread.resolver()
    _cmee_assert_current_first_person_scope_supported(memo, plan,
        stage1_response_schema_version=CMEE_STAGE1_RESPONSE_SCHEMA_VERSION_V2, resolver=resolver)
    if invalid == 'no_resolver':
        resolver = None
    else:
        memo = memo.replace('誘われた', '弟は誘われた')
    with pytest.raises(Exception, match='current_experiencer_or_time_scope_unsupported'):
        _cmee_assert_current_first_person_scope_supported(memo, plan,
            stage1_response_schema_version=CMEE_STAGE1_RESPONSE_SCHEMA_VERSION_V2, resolver=resolver)


# A separate action cannot displace a complete, explicit original feeling.
# The same source duty remains distinct from a received event and its answer.
@pytest.mark.parametrize('q3', [False, True])
@pytest.mark.parametrize('action', ['机を拭いた。', '今夜は机を拭くことにした。'])
def test_original_burden_survives_separate_action_without_inferred_background(q3, action):
    memo = '発表が怖い。'
    req = (begin if q3 else initial)(memo, action)
    prepared = prepare_emlis_meaning(req)
    plan = build_updated_grounded_plan(prepared)
    out = realize_emlis_thread_body(prepared)
    assert out.artifact, out.reason_codes
    follow = out.artifact.reception
    assert '発表が怖い' in follow
    assert '背景に' not in follow
    moves = plan.response_plan.human_reception_plan.moves
    assert len(moves) == 2 and all(not m.support_nucleus_ids for m in moves)
    assert {m.reception_act for m in moves} == {'stay_with_current_burden', 'honor_concrete_effort'}
    engine = MeaningExperienceEngine()
    cp = engine.prepare_emlis_update(req)
    actual = engine.generate(replace(req, emlis_thread=replace(req.emlis_thread,
        prepared_meaning_checkpoint_ref=cp.checkpoint_id)))
    assert actual.artifact and actual.question is None, actual.reason_codes
    assert '発表が怖い' in actual.artifact.reception and '背景に' not in actual.artifact.reception


@pytest.mark.parametrize('q3', [False, True])
@pytest.mark.parametrize('action', ['', '机を拭いた。'])
@pytest.mark.parametrize('two_events', [False, True])
@continue_assertions
def test_original_burden_is_retained_beside_received_events_and_answer(q3, action, two_events):
    memo = '誘われたのに、悲しかった。' + ('頼まれたのに、寂しかった。' if two_events else '') + '今は怖い。'
    req = (begin if q3 else initial)(memo, action)
    for current in (req, advance(req, 'その時は重かった。')):
        prepared = prepare_emlis_meaning(current)
        out = realize_emlis_thread_body(prepared)
        retained_assertion(lambda: (out.artifact), 'out.artifact', lambda: (out.reason_codes))
        follow = out.artifact.reception
        retained_assertion(lambda: '今は怖い' in follow, "'今は怖い' in follow")
        assert_invitation_reception(follow, two_events=two_events, prefix='' if action else _CURRENT_FEAR,
                                    answer='その時の重さ' if current is not req else None)
        retained_assertion(lambda: (('机を拭いたこと' in follow) == bool(action)), "('机を拭いたこと' in follow) == bool(action)")
        retained_assertion(lambda: ('背景に' not in follow), "'背景に' not in follow")
        plan = build_updated_grounded_plan(prepared)
        retained_assertion(lambda: (len(plan.response_plan.human_reception_plan.moves) == 2 + bool(action)), 'len(plan.response_plan.human_reception_plan.moves) == 2 + bool(action)')


@pytest.mark.parametrize('replacement', [
    '「重かった」ではなく「苦しかった」です。', '「重かった」は誤りです。',
])
@pytest.mark.parametrize('action', ['', '机を拭いた。'])
@continue_assertions
def test_original_burden_survives_answer_correction_and_withdrawal(replacement, action):
    memo = '誘われたのに、悲しかった。頼まれたのに、寂しかった。今は怖い。'
    req = advance(advance(begin(memo, action), 'その時は重かった。'), replacement)
    out = MeaningExperienceEngine().generate(req)
    retained_assertion(lambda: (out.artifact), 'out.artifact', lambda: (out.reason_codes))
    follow = out.artifact.reception
    retained_assertion(lambda: '今は怖い' in follow, "'今は怖い' in follow")
    retained_assertion(lambda: (('机を拭いたこと' in follow) == bool(action)), "('机を拭いたこと' in follow) == bool(action)")
    assert_invitation_reception(follow, two_events=True, prefix='' if action else _CURRENT_FEAR,
                                answer='その時の苦しさ' if 'ではなく' in replacement else None)


@pytest.mark.parametrize('memo', [
    '友人は怖いと言った。', '「怖い」と友人から聞いた。',
    'もし怖いなら休む。', '発表は怖くない。',
])
def test_original_burden_does_not_promote_foreign_reported_conditional_or_denied_feeling(memo):
    import emlis_ai_grounded_observation_plan as gp
    plan = build_updated_grounded_plan(prepare_emlis_meaning(initial(memo, '机を拭いた。')))
    assert not any(gp._source_explicit_original_feeling(n) for n in plan.nuclei)


@pytest.mark.parametrize('q3', [False, True])
@continue_assertions
def test_original_burden_inverse_keeps_each_source_duty_without_author_replay(q3):
    from types import SimpleNamespace
    from unittest.mock import patch
    req = advance((begin if q3 else initial)('誘われたのに、悲しかった。今は怖い。', '机を拭いた。'), 'その時は重かった。')
    prepared = prepare_emlis_meaning(req)
    plan = build_updated_grounded_plan(prepared)
    out = realize_emlis_thread_body(prepared)
    retained_assertion(lambda: (out.artifact), 'out.artifact')
    selected = project_thread_meaning(prepared, plan).selected_reception
    sentence = surface.build_grounded_sentence_plan(plan, prepared.thread.resolver())
    follow = out.artifact.reception
    def passes(changed):
        with patch('emlis_ai_grounded_observation_gate.replay_source_grounded_human_reception_from_plan', return_value=SimpleNamespace(text=changed)), patch(
            'emlis_ai_grounded_human_reception._author_source_grounded_reception_clauses', side_effect=AssertionError('no author replay')):
            return evaluate_grounded_surface_body_inverse(body=out.artifact.text.replace(follow, changed).encode(),
                plan=plan, sentence_plan=sentence, resolver=prepared.thread.resolver(), selected_subjective_input=selected).passed
    retained_assertion(lambda: (passes(follow)), 'passes(follow)')
    for old, new in [('今は怖い', '今は怖くない'), ('今は怖い', '以前は怖かった'),
                     ('今は怖い', '友人は怖い'), ('その時は重かった', '今は重い'),
                     ('悲しかったし', '悲しいし'), ('机を拭いたこと', '机を拭く予定')]:
        changed = follow.replace(old, new)
        retained_assertion(lambda: (changed != follow and not passes(changed)), 'changed != follow and (not passes(changed))', lambda: ((old, new)))


@pytest.mark.parametrize('q3', [False, True])
@pytest.mark.parametrize('action', ['机を拭いた。', '今夜は机を拭くことにした。'])
@pytest.mark.parametrize('memo', [
    '次を考えると怖い。',
    'それでも次を考えると怖いし、また失敗する可能性も否定できない。',
])
def test_original_burden_preserves_cognitive_context_and_unresolved_prediction(q3, action, memo):
    req = (begin if q3 else initial)(memo, action)
    engine = MeaningExperienceEngine()
    cp = engine.prepare_emlis_update(req)
    actual = engine.generate(replace(req, emlis_thread=replace(req.emlis_thread,
        prepared_meaning_checkpoint_ref=cp.checkpoint_id)))
    assert actual.artifact and actual.question is None, actual.reason_codes
    assert memo.rstrip('。') in actual.artifact.reception
    assert '背景に' not in actual.artifact.reception
    assert action.rstrip('。') in actual.artifact.reception
    assert ('これからの行動' in actual.artifact.reception) == ('今夜' in action)


@pytest.mark.parametrize('q3', [False, True])
@continue_assertions
def test_original_burden_positive_answer_keeps_current_and_original_past_feelings(q3):
    req = advance((begin if q3 else initial)('誘われたのに、悲しかった。今は怖い。'), 'その時は嬉しかった。')
    out = MeaningExperienceEngine().generate(req)
    retained_assertion(lambda: (out.artifact), 'out.artifact', lambda: (out.reason_codes))
    follow = out.artifact.reception
    original = '誘われたのに、悲しさを感じたのですね。'
    added = '誘われたことについて、その時は嬉しかったのですね。'
    retained_assertion(lambda: follow == _CURRENT_FEAR + original + added,
                       'current fear stays separate from the original sadness and the positive answer to the invitation')
    retained_assertion(lambda: (len(build_updated_grounded_plan(prepare_emlis_meaning(req)).response_plan.human_reception_plan.moves) == 3), 'len(build_updated_grounded_plan(prepare_emlis_meaning(req)).response_plan.human_reception_plan.moves) == 3')


@pytest.mark.parametrize('memo', ['明日は怖い。', '友人は不安だ。それでも怖い。',
    '友人だけ不安だ。それでも怖い。', '先週、友人は不安だった。それでも怖い。'])
def test_original_burden_rejects_future_host_and_unreset_foreign_topic(memo):
    import emlis_ai_grounded_observation_plan as gp
    plan = build_updated_grounded_plan(prepare_emlis_meaning(initial(memo, '机を拭いた。')))
    assert not any(gp._source_explicit_original_feeling(n) for n in plan.nuclei)


@pytest.mark.parametrize('invalid', ['no_resolver', 'different_source', 'no_source_witness'])
def test_original_burden_nonperson_scope_requires_exact_source_proof(invalid):
    from types import SimpleNamespace
    from cocolon_meaning_experience_engine.emlis_v1a import _cmee_assert_current_first_person_scope_supported, CMEEVerticalError
    from cocolon_meaning_experience_engine.contracts import CMEE_STAGE1_RESPONSE_SCHEMA_VERSION_V2
    prepared = prepare_emlis_meaning(initial('発表が怖い。', '机を拭いた。'))
    plan = build_updated_grounded_plan(prepared)
    resolver = prepared.thread.resolver()
    if invalid == 'no_resolver':
        resolver = None
    elif invalid == 'different_source':
        resolver = SimpleNamespace(resolve=lambda sid: SimpleNamespace(source_field='memo', raw_text='面接が怖い'))
    else:
        plan = replace(plan, nuclei=tuple(replace(n, semantic_frame=replace(n.semantic_frame,
            attribute_codes=tuple(c for c in n.semantic_frame.attribute_codes if c != 'lexical:source_explicit_original_feeling'))) for n in plan.nuclei))
    with pytest.raises(CMEEVerticalError, match='current_experiencer_or_time_scope_unsupported'):
        _cmee_assert_current_first_person_scope_supported('発表が怖い。', plan,
            stage1_response_schema_version=CMEE_STAGE1_RESPONSE_SCHEMA_VERSION_V2, resolver=resolver)


@pytest.mark.parametrize('action', ['机を拭いた。', '今夜は机を拭くことにした。'])
def test_original_burden_with_contrast_keeps_complete_claim_context(action):
    from test_cmee_final_stage1_generic_move_projection import _full_surface_artifacts
    row = {'case_id': 'synthetic-original-burden-contrast', 'input': {
        'thought_text': '資料をまとめた。それでも発表が怖い。', 'action_text': action,
        'categories': ['仕事'], 'emotions': [{'type': '不安', 'strength': 'medium'}]}}
    out = _full_surface_artifacts(row)
    assert out.inverse.passed and out.gate.passed
    follow = out.surface.text.split('Emlisから：\n')[1]
    assert '資料をまとめたこととそれでも発表が怖い' in follow
    assert '違い' in follow and '背景に' not in follow
    assert action.rstrip('。') in follow
    assert ('これからの行動' in follow) == ('今夜' in action)


# Component checks use an independently public synthetic source. They exercise
# the selected felt-response grammar, not a claim that every outer route has
# already selected that act. Outer admission is checked separately.
@lru_cache(maxsize=1)
def _finite_past_context_component():
    from unittest.mock import patch
    import emlis_ai_grounded_human_reception as hr
    from test_cmee_final_stage1_generic_move_projection import _full_surface_artifacts
    captured = []
    original = hr._source_grounded_argument_surface
    def observe(move, **kwargs):
        if move.relations and move.reference_mode != 'ANAPHORIC':
            captured.append((move, dict(kwargs)))
        return original(move, **kwargs)
    with patch.object(hr, '_source_grounded_argument_surface', side_effect=observe):
        result = _full_surface_artifacts({'case_id': 'public-finite-past-context-component', 'input': {
            'thought_text': '予定は一度では決まらなかった。それでも私は相談できたことがうれしかった。',
            'action_text': '机を拭いた。', 'categories': ['仕事'],
            'emotions': [{'type': '不安', 'strength': 'medium'}]}})
    assert result.inverse.passed and result.gate.passed
    move, kwargs = next((m, k) for m, k in captured if m.time_scope == 'past'
        and len(m.context_slots) == 1 and k['target_nominal'].endswith('という気持ち'))
    # This is the existing single material-appraisal grammar component. The
    # attention form with two primary objects is deliberately not replaced.
    kwargs.update(material_pair_object=False, material_contrast_object=True)
    return hr, move, kwargs


def test_finite_past_context_component_retains_both_complete_sources_and_relation():
    hr, move, kwargs = _finite_past_context_component()
    text, slots, relations = hr._source_grounded_argument_surface(move, **kwargs)
    left, right = move.relations[0].endpoint_slots
    assert text == move.semantic_fragments[left] + 'けれど、' + move.semantic_fragments[right] + 'という気持ち'
    assert all(text.count(fragment) == 1 for fragment in move.semantic_fragments)
    assert slots == (0, 1) and relations == (0,)
    assert 'との違い' not in text and 'ことと' not in text


@pytest.mark.parametrize('boundary', [
    'unselected_material', 'two_primary_objects', 'anaphoric', 'current_time',
    'negative_target', 'ongoing_aspect', 'foreign_actor', 'quoted_boundary',
    'performed_context', 'future_context', 'not_event_context', 'uncertain_context',
    'not_feeling_target', 'no_context', 'source_question', 'source_quote',
    'source_without_finite_end', 'partial_target',
])
def test_finite_past_context_component_does_not_extend_unsupported_boundaries(boundary):
    hr, move, kwargs = _finite_past_context_component()
    kwargs = dict(kwargs)
    left, right = move.relations[0].endpoint_slots
    original = move.semantic_fragments
    expected = original[left] + 'けれど、' + original[right] + 'という気持ち'
    if boundary == 'unselected_material': kwargs['material_contrast_object'] = False
    elif boundary == 'two_primary_objects': kwargs['material_pair_object'] = True
    elif boundary == 'anaphoric': move = replace(move, reference_mode='ANAPHORIC')
    elif boundary == 'current_time': move = replace(move, time_scope='current_input')
    elif boundary == 'negative_target': move = replace(move, polarity='negative')
    elif boundary == 'ongoing_aspect': move = replace(move, aspect='continuing')
    elif boundary == 'no_context': move = replace(move, context_slots=())
    elif boundary == 'partial_target': kwargs['target_nominal'] = 'うれしかったという気持ち'
    elif boundary.startswith('source_'):
        fragments = list(original)
        fragments[left] = (original[left] + '？' if boundary == 'source_question' else
            '「' + original[left] + '」' if boundary == 'source_quote' else '予定について')
        move = replace(move, semantic_fragments=tuple(fragments))
    else:
        profiles = list(move.semantic_profiles)
        slot = right if boundary == 'not_feeling_target' else left
        changes = {
            'foreign_actor': {'actor_kind': 'OTHER'}, 'quoted_boundary': {'quoted_boundary': True},
            'performed_context': {'performed_action': True}, 'future_context': {'future_action': True},
            'not_event_context': {'nucleus_kind': 'change'}, 'uncertain_context': {'modality': 'uncertain'},
            'not_feeling_target': {'predicate_kind': 'reaction'},
        }[boundary]
        profiles[slot] = replace(profiles[slot], **changes)
        move = replace(move, semantic_profiles=tuple(profiles))
    try:
        text, _, _ = hr._source_grounded_argument_surface(move, **kwargs)
    except hr.GroundedHumanReceptionSurfaceError:
        return
    assert text != expected and not text.startswith(move.semantic_fragments[left] + 'けれど、')


# Discourse priority follows the selected meaning without rewriting action roles.
@pytest.mark.parametrize('q3', [False, True])
@pytest.mark.parametrize('action', ['資料を並べた。', '今夜は資料を並べることにした。'])
def test_selected_burden_priority_actual_body_keeps_primary_before_action(q3, action):
    import emlis_ai_grounded_human_reception as hr
    memo = '次を考えると怖いし、また失敗する可能性も否定できない。'
    prepared = prepare_emlis_meaning((begin if q3 else initial)(memo, action))
    plan = build_updated_grounded_plan(prepared)
    out = realize_emlis_thread_body(prepared)
    assert out.artifact, out.reason_codes
    rp = plan.response_plan.human_reception_plan
    assert rp.primary_reception_act == 'stay_with_current_burden'
    assert len(rp.moves) == 2 and all(m.required for m in rp.moves)
    assert [m.reception_act for m in rp.moves] == ['stay_with_current_burden', 'honor_concrete_effort']
    assert [m.move_role for m in rp.moves] == ['felt_response', 'attention']
    assert 'selection:primary_burden_first' in rp.depth_policy.selection_reason_codes
    follow = out.artifact.reception
    assert follow.startswith(memo.rstrip('。'))
    assert follow.index(memo.rstrip('。')) < follow.index(action.rstrip('。'))
    assert ('これからの行動' in follow) == ('今夜' in action)
    assert action.rstrip('。') in out.artifact.observation
    for recovery in ('full', 'optional_removed', 'integrated', 'hedged'):
        active = hr.reception_active_moves(rp, recovery)
        assert active[0] == rp.moves[0]
        assert {m.move_id for m in active} == {m.move_id for m in rp.moves}
    # Without this final-plan ordering choice, the inherited role sort remains.
    legacy = replace(rp, depth_policy=replace(rp.depth_policy,
        selection_reason_codes=tuple(c for c in rp.depth_policy.selection_reason_codes
                                     if c != 'selection:primary_burden_first')))
    assert hr.reception_active_moves(legacy, 'full')[0] == rp.moves[1]
    assert legacy.moves == rp.moves


@pytest.mark.parametrize('response', [None, 'その時は重かった。'])
@pytest.mark.parametrize('q3', [False, True])
@continue_assertions
def test_selected_burden_priority_keeps_original_and_answer_duties(response, q3):
    req = (begin if q3 else initial)('誘われたのに、悲しかった。今は怖い。', '机を拭いた。')
    if response is not None:
        req = advance(req, response)
    prepared = prepare_emlis_meaning(req)
    out = realize_emlis_thread_body(prepared)
    retained_assertion(lambda: (out.artifact), 'out.artifact', lambda: (out.reason_codes))
    follow = out.artifact.reception
    retained_assertion(lambda: '今は怖い' in follow, "'今は怖い' in follow")
    retained_assertion(lambda: ('机を拭いたこと' in follow), "'机を拭いたこと' in follow")
    retained_assertion(lambda: (follow.index('今は怖い') < follow.index('机を拭いたこと')), "follow.index('今は怖い') < follow.index('机を拭いたこと')")
    assert_invitation_reception(follow, answer='その時の重さ' if response is not None else None)
    retained_assertion(lambda: ('背景に' not in follow), "'背景に' not in follow")


@pytest.mark.parametrize('replacement', ['「重かった」ではなく「苦しかった」です。', '「重かった」は誤りです。'])
@continue_assertions
def test_selected_burden_priority_correction_and_withdrawal_preserve_other_meanings(replacement):
    req = begin('誘われたのに、悲しかった。頼まれたのに、寂しかった。今は怖い。', '机を拭いた。')
    req = advance(advance(req, 'その時は重かった。'), replacement)
    out = MeaningExperienceEngine().generate(req)
    retained_assertion(lambda: (out.artifact), 'out.artifact', lambda: (out.reason_codes))
    follow = out.artifact.reception
    retained_assertion(lambda: '今は怖い' in follow, "'今は怖い' in follow")
    retained_assertion(lambda: '机を拭いたこと' in follow, "'机を拭いたこと' in follow")
    retained_assertion(lambda: (follow.index('今は怖い') < follow.index('机を拭いたこと')), "follow.index('今は怖い') < follow.index('机を拭いたこと')")
    assert_invitation_reception(follow, two_events=True, answer='その時の苦しさ' if 'ではなく' in replacement else None)


@pytest.mark.parametrize('q3', [False, True])
def test_selected_burden_priority_does_not_expand_four_duty_capacity(q3):
    from emlis_ai_grounded_observation_plan import GroundedObservationPlanError
    req = advance((begin if q3 else initial)('誘われたのに、悲しかった。今は怖い。', '机を拭いた。'), 'その時は嬉しかった。')
    # Original occasion, current feeling, positive answer and action remain
    # four independent duties. This ordering repair does not raise the limit.
    with pytest.raises(GroundedObservationPlanError, match='human_reception_opportunity_missing'):
        build_updated_grounded_plan(prepare_emlis_meaning(req))


def test_selected_burden_priority_inverse_rejects_object_mutations_without_author_replay():
    from types import SimpleNamespace
    from unittest.mock import patch
    memo = '次を考えると怖いし、また失敗する可能性も否定できない。'
    prepared = prepare_emlis_meaning(initial(memo, '資料を並べた。'))
    plan = build_updated_grounded_plan(prepared)
    out = realize_emlis_thread_body(prepared)
    assert out.artifact
    selected = project_thread_meaning(prepared, plan).selected_reception
    sentence = surface.build_grounded_sentence_plan(plan, prepared.thread.resolver())
    follow = out.artifact.reception
    def passes(text):
        with patch('emlis_ai_grounded_observation_gate.replay_source_grounded_human_reception_from_plan', return_value=SimpleNamespace(text=text)), patch(
            'emlis_ai_grounded_human_reception._author_source_grounded_reception_clauses', side_effect=AssertionError('no author replay')):
            return evaluate_grounded_surface_body_inverse(body=out.artifact.text.replace(follow, text).encode(),
                plan=plan, sentence_plan=sentence, resolver=prepared.thread.resolver(), selected_subjective_input=selected).passed
    assert passes(follow)
    for old, new in [(memo.rstrip('。'), '怖い'), ('怖い', '怖くない'),
                     ('否定できない', '否定できる'), ('資料を並べたこと', '資料を並べる予定'),
                     ('次を考えると', '友人が次を考えると')]:
        changed = follow.replace(old, new)
        assert changed != follow and not passes(changed), (old, new)
    first, second, trailing = follow.split('。')
    assert first and second and not trailing
    assert not passes(second + '。' + first + '。')


# Public synthetic regression: keep the complete conditional feeling as one
# original duty, without asserting the antecedent or changing its experiencer.
@pytest.mark.parametrize("memo", [
    "会議の予定を何度も聞かれると、少しつらい。",
    "名前を突然呼ばれると、少し怖い。",
    "返事を求められると、とても苦しい。",
])
@pytest.mark.parametrize("action", ["机を拭いた。", "今夜は机を拭くことにした。"])
@pytest.mark.parametrize("q3", [False, True])
def test_received_condition_original_feeling_retained_with_action(memo, action, q3):
    request = (begin if q3 else initial)(memo, action)
    prepared = prepare_emlis_meaning(request)
    plan = build_updated_grounded_plan(prepared)
    result = MeaningExperienceEngine().generate(request)
    assert result.artifact, result.reason_codes
    reception = result.artifact.reception
    assert memo.rstrip("。") + "という言葉" in reception
    assert memo.rstrip("。") in result.artifact.observation
    assert action.rstrip("。") in result.artifact.observation
    rp = plan.response_plan.human_reception_plan
    assert any(m.reception_act == "stay_with_current_burden" for m in rp.moves)
    assert any(m.reception_act == "honor_concrete_effort" for m in rp.moves)
    assert len(rp.moves) == 2 and all(m.required for m in rp.moves)
    assert reception.index(memo.rstrip("。")) < reception.index(action.rstrip("。"))
    assert ("これからの行動" in reception) == ("今夜" in action)
    assert result.question is None


@pytest.mark.parametrize("text", [
    "友人は名前を呼ばれると、怖い", "彼が名前を呼ばれると、怖い",
    "名前を呼ばれると、友人は怖い", "友人によると名前を呼ばれると、怖い",
    "名前を呼ばれると、怖いと友人は言う", "「名前を呼ばれると、怖い」",
    "もし名前を呼ばれると、怖い", "仮に名前を呼ばれると、怖い",
    "明日名前を呼ばれると、怖い", "昔名前を呼ばれると、怖い",
    "名前を呼ばれると、怖くない", "名前を呼ばれると、怖いかもしれない",
    "名前を呼ばれないと、怖い", "名前を呼ばれたら、怖い",
    "名前を呼ばれると、怖かった", "名前を呼ばれるから、怖い",
    "名前を呼ばれると、怖い？", "名前を呼ばれると、怖いという話",
])
def test_received_condition_recognition_does_not_extend_scope(text):
    import emlis_ai_grounded_observation_plan as owner
    assert not owner._source_explicit_original_feeling_is_bound(text)


@pytest.mark.parametrize("memo", [
    "友人は名前を突然呼ばれると、少し怖い。",
    "友人は話した。名前を突然呼ばれると、少し怖い。",
    "友人は「名前を突然呼ばれると、少し怖い」と話した。",
    "名前を突然呼ばれると、少し怖いかもしれない。",
])
def test_received_condition_final_source_cannot_borrow_ownership(memo):
    import emlis_ai_grounded_observation_plan as owner
    from unittest.mock import patch
    req = initial(memo, "机を拭いた。")
    old = owner._source_explicit_original_feeling_is_bound
    def previous(fragment, **scope):
        # Only remove this new received-conditional syntax, not old coverage.
        return False if "れると、" in fragment else old(fragment, **scope)
    with patch.object(owner, "_source_explicit_original_feeling_is_bound", side_effect=previous):
        before = prepare_emlis_meaning(req).original_plan
    after = prepare_emlis_meaning(req).original_plan
    assert after == before
    assert not any("lexical:source_explicit_original_feeling" in n.semantic_frame.attribute_codes
                   for n in after.nuclei)


@pytest.mark.parametrize("q3", [False, True])
@continue_assertions
def test_received_condition_survives_answer_as_unrelated_original_duty(q3):
    memo = "誘われたのに、悲しかった。名前を突然呼ばれると、少し怖い。"
    req = (begin if q3 else initial)(memo, "机を拭いた。")
    first = MeaningExperienceEngine().generate(req)
    retained_assertion(lambda: (first.artifact and first.question), 'first.artifact and first.question')
    req = advance(req, "その時は重かった。")
    result = MeaningExperienceEngine().generate(req)
    retained_assertion(lambda: (result.artifact), 'result.artifact', lambda: (result.reason_codes))
    assert_invitation_reception(result.artifact.reception, answer='その時の重さ')
    for part in ("名前を突然呼ばれると、少し怖いという言葉", "机を拭いたこと"):
        retained_assertion(lambda: (part in result.artifact.reception), 'part in result.artifact.reception')
    retained_assertion(lambda: (req.emlis_thread.current_round == 1), 'req.emlis_thread.current_round == 1')
    retained_assertion(lambda: (req.emlis_thread.question_control_context.question_limit == (3 if q3 else 1)), 'req.emlis_thread.question_control_context.question_limit == (3 if q3 else 1)')


@pytest.mark.parametrize("replacement", ["「重かった」ではなく「苦しかった」です。", "「重かった」は誤りです。"])
@continue_assertions
def test_received_condition_survives_correction_and_withdrawal(replacement):
    req = begin("誘われたのに、悲しかった。頼まれたのに、寂しかった。名前を突然呼ばれると、少し怖い。", "机を拭いた。")
    req = advance(advance(req, "その時は重かった。"), replacement)
    result = MeaningExperienceEngine().generate(req)
    retained_assertion(lambda: (result.artifact), 'result.artifact', lambda: (result.reason_codes))
    follow = result.artifact.reception
    for part in ("名前を突然呼ばれると、少し怖いという言葉", "机を拭いたこと"):
        retained_assertion(lambda: (part in follow), 'part in follow')
    assert_invitation_reception(follow, two_events=True, answer='その時の苦しさ' if 'ではなく' in replacement else None)
    retained_assertion(lambda: (req.emlis_thread.question_control_context.question_limit == 3), 'req.emlis_thread.question_control_context.question_limit == 3')
    retained_assertion(lambda: (req.emlis_thread.current_round == 2), 'req.emlis_thread.current_round == 2')


def test_received_condition_inverse_rejects_missing_or_reinterpreted_condition():
    from types import SimpleNamespace
    from unittest.mock import patch
    memo = "会議の予定を何度も聞かれると、少しつらい。"
    prepared = prepare_emlis_meaning(initial(memo, "机を拭いた。"))
    plan = build_updated_grounded_plan(prepared)
    result = realize_emlis_thread_body(prepared)
    assert result.artifact
    selected = project_thread_meaning(prepared, plan).selected_reception
    sentence = surface.build_grounded_sentence_plan(plan, prepared.thread.resolver())
    follow = result.artifact.reception
    def passes(text):
        # Neutralize the inherited replay-equality precheck so only the actual
        # body/source inverse can reject these mutations; the author is disabled.
        with patch("emlis_ai_grounded_observation_gate.replay_source_grounded_human_reception_from_plan", return_value=SimpleNamespace(text=text)), patch(
            "emlis_ai_grounded_human_reception._author_source_grounded_reception_clauses", side_effect=AssertionError("no author replay")):
            return evaluate_grounded_surface_body_inverse(
                body=result.artifact.text.replace(follow, text).encode(), plan=plan,
                sentence_plan=sentence, resolver=prepared.thread.resolver(),
                selected_subjective_input=selected).passed
    assert passes(follow)
    mutations = [
        (memo.rstrip("。"), "少しつらい"), ("と、", "ので、"),
        ("聞かれると、", "聞かれたので、"), ("少しつらい", "とてもつらい"),
        ("少しつらい", "少しつらかった"), ("少しつらい", "つらくない"),
        ("会議の予定", "友人が会議の予定"), ("会議の予定", "明日の会議の予定"),
        ("何度も", "一度だけ"), ("机を拭いたこと", "机を拭く予定"),
    ]
    for old, new in mutations:
        changed = follow.replace(old, new)
        assert changed != follow and not passes(changed), (old, new)


@pytest.mark.parametrize('q3', [False, True])
@pytest.mark.parametrize('memo', ['話を遮られて、不安がまだ残っている。', '今も不安が残っている。'])
@pytest.mark.parametrize('action', ['資料を並べた。', '今夜は資料を並べることにした。'])
def test_independent_material_future_action_keeps_both_complete_objects(q3, memo, action):
    import emlis_ai_grounded_observation_plan as gp
    req = (begin if q3 else initial)(memo, action)
    prepared = prepare_emlis_meaning(req)
    plan = build_updated_grounded_plan(prepared)
    out = MeaningExperienceEngine().generate(req)
    assert out.artifact is not None, out.reason_codes
    assert out.question is None
    follow = out.artifact.reception
    assert memo.rstrip('。') in follow and action.rstrip('。') in follow
    assert follow.index(memo.rstrip('。')) < follow.index(action.rstrip('。'))
    assert '背景に' not in follow and '重なる中で' not in follow
    assert ('これからの行動' in follow) == ('今夜' in action)
    rp = plan.response_plan.human_reception_plan
    assert [m.reception_act for m in rp.moves] == ['stay_with_current_burden', 'honor_concrete_effort']
    assert all(m.required and len(m.target_nucleus_ids) == 1 and not m.support_nucleus_ids for m in rp.moves)
    action_nucleus = next(n for n in plan.nuclei if n.source_fields == ('memo_action',))
    assert gp.source_proven_future_action_status(action_nucleus) == ('今夜' in action)
    assert gp.source_proven_performed_action_status(action_nucleus) == ('今夜' not in action)
    # Relation evidence remains in the plan; it is not promoted into a context.
    assert any(r.type == 'uncertain_connection' for r in plan.relations)
    projected = project_thread_meaning(prepared, plan)
    decisions = projected.selected_reception.decisions
    first, second = (set(d.selected_contribution_refs) for d in decisions)
    assert first and second and not first & second
    assert first | second == set(decisions[0].subjective_proposition.target_contribution_refs)


@pytest.mark.parametrize('memo', ['話を遮られて、不安がまだ残っている。', '今も不安が残っている。'])
def test_independent_material_future_action_inverse_reads_whole_source_without_author(memo):
    from unittest.mock import patch
    from types import SimpleNamespace
    action = '今夜は資料を並べることにした。'
    prepared = prepare_emlis_meaning(begin(memo, action))
    plan = build_updated_grounded_plan(prepared)
    out = realize_emlis_thread_body(prepared)
    resolver = prepared.thread.resolver()
    projected = project_thread_meaning(prepared, plan)
    sentence = surface.build_grounded_sentence_plan(plan, resolver)
    follow = out.artifact.reception
    def passes(text):
        # A replay echo cannot certify mutations. The source/body inverse must.
        with patch('emlis_ai_grounded_observation_gate.replay_source_grounded_human_reception_from_plan', return_value=SimpleNamespace(text=text)), patch(
            'emlis_ai_grounded_human_reception._author_source_grounded_reception_clauses', side_effect=AssertionError('no author replay')):
            return evaluate_grounded_surface_body_inverse(body=out.artifact.text.replace(follow, text).encode(),
                plan=plan, sentence_plan=sentence, resolver=resolver,
                selected_subjective_input=projected.selected_reception).passed
    assert passes(follow)
    mutations = [follow.replace(memo.rstrip('。'), '不安'),
        follow.replace('不安', '安心'), follow.replace('残っている', '残っていない'),
        follow.replace(memo.rstrip('。'), '友人は' + memo.rstrip('。')),
        follow.replace(memo.rstrip('。'), '昨日は' + memo.rstrip('。')),
        follow.replace('これからの行動', '実際の行動'),
        follow.replace(action.rstrip('。'), '資料を並べた'),
        follow.replace(action.rstrip('。'), '友人は' + action.rstrip('。')),
        follow.replace('。', '。そのため、', 1),
        follow.split('。', 1)[1], follow.split('。', 1)[0] + '。']
    for text in mutations:
        assert text != follow and not passes(text), text


@pytest.mark.parametrize('memo', ['友人は不安が残っていると言った。', '私は「不安が残っている」と聞いた。'])
def test_independent_material_future_action_does_not_promote_reported_feeling(memo):
    import emlis_ai_grounded_observation_plan as gp
    plan = build_updated_grounded_plan(prepare_emlis_meaning(begin(memo, '今夜は資料を並べることにした。')))
    assert not any(gp._is_independent_source_material(n, safety_kind=gp.TRIAGE_SAFE_OBSERVATION) for n in plan.nuclei)
    assert not any(m.reception_act == 'stay_with_current_burden' and m.target_nucleus_ids == ('nucleus:s1',)
                   and not m.support_nucleus_ids for m in plan.response_plan.human_reception_plan.moves)


@pytest.mark.parametrize('action', ['今夜は資料を並べたい。', '資料を並べるつもりはない。', '資料を並べるかもしれない。'])
def test_independent_material_future_action_keeps_other_action_families_outside_repair(action):
    import emlis_ai_grounded_observation_plan as gp
    plan = build_updated_grounded_plan(prepare_emlis_meaning(begin('今も不安が残っている。', action)))
    act = next(n for n in plan.nuclei if n.source_fields == ('memo_action',))
    families = gp._reception_opportunity_families_for_nucleus(act, safety_kind=gp.TRIAGE_SAFE_OBSERVATION,
                                                           final_source_fidelity=True)
    assert not (gp.source_proven_future_action_status(act) and families == ('concrete_effort',))
    if families != ('concrete_effort',):
        assert not any(m.reception_act == 'honor_concrete_effort' for m in plan.response_plan.human_reception_plan.moves)


def test_independent_material_future_action_requires_existing_source_proof():
    from unittest.mock import patch
    import emlis_ai_grounded_observation_plan as gp
    req = begin('今も不安が残っている。', '今夜は資料を並べることにした。')
    plan = build_updated_grounded_plan(prepare_emlis_meaning(req))
    assert len(plan.response_plan.human_reception_plan.moves) == 2
    with patch.object(gp, 'source_proven_future_action_status', return_value=False):
        unproven = build_updated_grounded_plan(prepare_emlis_meaning(req))
    assert unproven.response_plan.human_reception_plan != plan.response_plan.human_reception_plan
    assert unproven.nuclei == plan.nuclei and unproven.relations == plan.relations


@pytest.mark.parametrize('action', ['作業台を片づけた。', '今夜は作業台を片づけることにした。'])
def test_independent_material_future_action_keeps_bound_time_and_recovery_references(action):
    from unittest.mock import patch
    import test_cmee_final_stage1_generic_move_projection as helpers
    import emlis_ai_grounded_human_reception as author
    memo = '作業が続いて少し疲れているけれど、次の約束まで時間はある。'
    row = {'case_id': 'public-independent-material-recovery-time', 'input': {
        'thought_text': memo, 'action_text': action, 'categories': ['仕事'],
        'emotions': [{'type': '不安', 'strength': 'medium'}]}}
    a = helpers._full_surface_artifacts(row)
    assert a.gate.passed and a.inverse.passed
    assert '今も、' + memo.rstrip('。') + 'という言葉' in a.surface.text
    assert '背景に' not in a.surface.text
    for recovery in ('full', 'optional_removed', 'integrated', 'hedged'):
        sp = a.sentence_plan if recovery == 'full' else surface.build_reception_recovery_sentence_plan(
            a.sentence_plan, a.plan, a.resolver, recovery_stage=recovery)
        body = helpers._recovery_surface(a, sp).text
        # Existing bound anaphoric reference is not an omitted source object.
        # The raw-source object check must not demand an explicit noun there.
        with patch.object(author, 'realize_source_grounded_human_reception',
                          side_effect=AssertionError('author replay is not independent evidence')):
            inverse = evaluate_grounded_surface_body_inverse(body=body.encode(), plan=a.plan,
                sentence_plan=sp, resolver=a.resolver, selected_subjective_input=a.selected_subjective_input)
        assert inverse.passed, (recovery, inverse.failure_codes)
        if recovery in ('full', 'optional_removed'):
            for prefix in ('昨日は、', '友人は、', 'そのため、'):
                changed = body.replace('今も、' + memo.rstrip('。'), prefix + memo.rstrip('。'))
                assert changed != body
                inverse = evaluate_grounded_surface_body_inverse(body=changed.encode(), plan=a.plan,
                    sentence_plan=sp, resolver=a.resolver, selected_subjective_input=a.selected_subjective_input)
                assert not inverse.passed


@pytest.mark.parametrize("action", ["作業台を片づけた。", "今夜は作業台を片づけることにした。"])
def test_independent_material_past_quotative_prefix_keeps_complete_object(action):
    from types import SimpleNamespace
    from unittest.mock import patch
    import test_cmee_final_stage1_generic_move_projection as helpers
    memo = "昨日は悔しかったです。"
    row = helpers.CMEEFinalIndependentFeelingSelectionTest.row(memo)
    row["input"]["action_text"] = action
    a = helpers._full_surface_artifacts(row)
    assert a.gate.passed and a.inverse.passed
    assert a.sentence_plan.recovery_stage == "full"
    for recovery in ("full", "optional_removed"):
        sp = a.sentence_plan if recovery == "full" else surface.build_reception_recovery_sentence_plan(
            a.sentence_plan, a.plan, a.resolver, recovery_stage=recovery)
        body = helpers._recovery_surface(a, sp).text
        follow = helpers._reception_text(body)
        expected = "これまで、" + memo.rstrip("。") + "という言葉"
        assert expected in follow and action.rstrip("。") in follow
        def passes(text):
            with patch("emlis_ai_grounded_observation_gate.replay_source_grounded_human_reception_from_plan",
                       return_value=SimpleNamespace(text=helpers._reception_text(text).strip())), patch(
                "emlis_ai_grounded_human_reception._author_source_grounded_reception_clauses",
                side_effect=AssertionError("no author replay")):
                return evaluate_grounded_surface_body_inverse(body=text.encode(), plan=a.plan,
                    sentence_plan=sp, resolver=a.resolver,
                    selected_subjective_input=a.selected_subjective_input).passed
        assert passes(body)
        for old, new in ((expected, "今も、" + memo.rstrip("。") + "という言葉"),
                         (expected, "これから、" + memo.rstrip("。") + "という言葉"),
                         (expected, "これまで、友人は" + memo.rstrip("。") + "という言葉"),
                         (expected, "これまで、悔しかったという言葉"),
                         (expected, "これまで、" + memo.rstrip("。") + "こと")):
            changed = helpers._tamper_reception(body, old, new)
            assert not passes(changed), (recovery, old, new)


@pytest.mark.parametrize('feeling,when',[
    ('つらかった。','past'), ('不安だった。','past'),
    ('怖かったです。','past'), ('嬉しくなかった。','past'),
    ('悲しい。','current_input'), ('私は怖くない。','current_input'),
    ('今は不安です。','present'), ('落ち着いていた。','past'),
    ('嬉しかった。','past'),
])
@continue_assertions
def test_field_finite_feeling_owns_meaning_not_action_label(feeling,when):
    req=begin('頼まれたのに、寂しかった。',feeling)
    prepared=prepare_emlis_meaning(req);plan=build_updated_grounded_plan(prepared)
    owned=[n for n in plan.nuclei if n.source_fields==('memo_action',)]
    retained_assertion(lambda: (len(owned)==1), 'len(owned) == 1')
    nucleus=owned[0];frame=nucleus.semantic_frame
    retained_assertion(lambda: ((nucleus.kind,frame.predicate_kind,frame.modality,frame.time_scope)==('reaction','feeling','feeling',when)), "(nucleus.kind, frame.predicate_kind, frame.modality, frame.time_scope) == ('reaction', 'feeling', 'feeling', when)")
    retained_assertion(lambda: ('operator:action' not in frame.attribute_codes and 'operator:performed_action' not in frame.attribute_codes), "'operator:action' not in frame.attribute_codes and 'operator:performed_action' not in frame.attribute_codes")
    retained_assertion(lambda: (prepared.thread.resolver().resolve(nucleus.source_span_ids[0]).source_field=='memo_action'), "prepared.thread.resolver().resolve(nucleus.source_span_ids[0]).source_field == 'memo_action'")
    out=MeaningExperienceEngine().generate(req);retained_assertion(lambda: (out.artifact), 'out.artifact', lambda: (out.reason_codes))
    retained_assertion(lambda: (feeling.rstrip('。') in out.artifact.observation and feeling.rstrip('。') in out.artifact.reception), "feeling.rstrip('。') in out.artifact.observation and feeling.rstrip('。') in out.artifact.reception")
    follow = out.artifact.reception
    retained_assertion(lambda: follow.count('頼まれたのに、寂しさを感じたのですね。') == 1,
                       'the original loneliness remains bound to the request')
    retained_assertion(lambda: follow.count(feeling.rstrip('。')) == 1,
                       'the action-field feeling occurs once independently of the request')
    retained_assertion(lambda: ('行動に移しています' not in out.artifact.observation), "'行動に移しています' not in out.artifact.observation")
    retained_assertion(lambda: (all(m.reception_act!='honor_concrete_effort' for m in plan.response_plan.human_reception_plan.moves)), "all((m.reception_act != 'honor_concrete_effort' for m in plan.response_plan.human_reception_plan.moves))")
    retained_assertion(lambda: (not any(nucleus.nucleus_id in (r.from_nucleus_id,r.to_nucleus_id)
                   and r.retention=='required' for r in plan.relations)), "not any((nucleus.nucleus_id in (r.from_nucleus_id, r.to_nucleus_id) and r.retention == 'required' for r in plan.relations))")


@pytest.mark.parametrize('text',[
    '友人は怖かった。','妹が悲しかった。','「不安だった」と言われた。',
    '不安だったかもしれない。','不安だった？','不安だったのなら。',
    '悲しみ。','重い荷物を運んだ。','不安な友人を訪ねた。',
    '明日は怖い。','怖いと言う予定だ。',
])
def test_field_finite_feeling_does_not_promote_unproved_owner_or_host(text):
    prepared=prepare_emlis_meaning(begin('頼まれたのに、寂しかった。',text))
    plan=build_updated_grounded_plan(prepared)
    assert not any('lexical:source_finite_feeling' in n.semantic_frame.attribute_codes
                   for n in plan.nuclei if n.source_fields==('memo_action',))


@pytest.mark.parametrize('feeling',['つらかった。','不安だった。','嬉しくなかった。','私は怖くない。'])
@continue_assertions
def test_field_finite_feeling_survives_other_answer_correction_withdrawal(feeling):
    req=begin(memo_action=feeling)
    for answer,active,removed in [
        (None, None, ()),
        ('その時は重かった。', '重かった', ()),
        ('「重かった」ではなく「苦しかった」です。', '苦しかった', ('重かった','重さ')),
        ('「苦しかった」は誤りです。', None, ('重かった','重さ','苦しかった','苦しさ')),
    ]:
        if answer is not None:req=advance(req,answer)
        out=MeaningExperienceEngine().generate(req);retained_assertion(lambda: (out.artifact), 'out.artifact', lambda: (out.reason_codes))
        follow = out.artifact.reception
        # The field may repeat the exact negation in the first event. Check its own clause.
        field = feeling.rstrip('。') + 'という言葉を見過ごさず、小さくせずに受け止めています。'
        retained_assertion(lambda: follow.count(field) == 1, 'independent field feeling survives every edit')
        if active:
            praise = f'褒められたのに、嬉しくなかったし、その時は{active}し、'
            invitation = '誘われたのに、悲しさを感じたし、'
        else:
            praise = '褒められたことは、嬉しさにはつながらず、'
            invitation = '誘われたのに、悲しさを感じ、'
        request = '頼まれたのに、寂しさを感じたのですね。'
        retained_assertion(lambda: follow == field + praise + invitation + request,
                           'only the praise gains the active answer, and withdrawal restores the original three pairs')
        retained_assertion(lambda: (not any(t in out.artifact.text for t in removed)), 'not any((t in out.artifact.text for t in removed))')
        retained_assertion(lambda: ('支える動きとして' not in out.artifact.observation), "'支える動きとして' not in out.artifact.observation")
        retained_assertion(lambda: ('その背景には' not in out.artifact.observation), "'その背景には' not in out.artifact.observation")


@pytest.mark.parametrize('mutation',['omit_feeling','change_time','reverse_negation','invent_action','invent_relation','omit_other'])
def test_field_finite_feeling_inverse_keeps_both_source_duties(mutation,monkeypatch):
    import emlis_ai_grounded_human_reception as hr
    req=begin('頼まれたのに、寂しかった。','私は怖くなかった。')
    prepared=prepare_emlis_meaning(req);plan=build_updated_grounded_plan(prepared)
    resolver=prepared.thread.resolver();projection=project_thread_meaning(prepared,plan)
    result=realize_emlis_thread_body(prepared);assert result.artifact
    sp=surface.build_grounded_sentence_plan(plan,resolver,recovery_stage='full')
    body=result.artifact.text;follow=result.artifact.reception
    def passes(text):
        return evaluate_grounded_surface_body_inverse(body=text.encode(),plan=plan,sentence_plan=sp,
            resolver=resolver,selected_subjective_input=projection.selected_reception).passed
    assert passes(body)
    sentences=tuple(s+'。' for s in follow.split('。') if s)
    changed={
        'omit_feeling':''.join(s for s in sentences if '怖くなかった' not in s),
        'change_time':follow.replace('怖くなかった','怖くない'),
        'reverse_negation':follow.replace('怖くなかった','怖かった'),
        'invent_action':follow.replace('怖くなかったという言葉','怖くなかったという行動'),
        'invent_relation':follow.replace('私は怖くなかった','頼まれたから私は怖くなかった'),
        'omit_other':''.join(s for s in sentences if '頼まれた' not in s),
    }[mutation]
    assert changed!=follow
    def no_author(*args,**kwargs):raise AssertionError('inverse must not ask the author to judge its own text')
    monkeypatch.setattr(hr,'realize_source_grounded_human_reception',no_author)
    assert not passes(body.replace(follow,changed))


# Complete self-appraisals are subjective source material, not proved facts
# about the person or a reason to erase their separately recorded action.
@pytest.mark.parametrize('memo,time_scope', [
    ('準備を忘れた自分が情けない。', 'current_input'),
    ('予定を守れない自分がふがいない。', 'current_input'),
    ('私が頼りない。', 'current_input'),
    ('返事をしなかった自分が恥ずかしいです。', 'current_input'),
    ('昨日は準備を忘れた自分が情けなかった。', 'past'),
    ('自分が不甲斐なかったです。', 'past'),
])
def test_source_self_appraisal_is_received_before_independent_action(memo, time_scope):
    from emlis_ai_grounded_observation_plan import _source_self_appraisal
    request = begin(memo, '机を拭いた。')
    prepared = prepare_emlis_meaning(request)
    plan = build_updated_grounded_plan(prepared)
    appraisals = tuple(n for n in plan.nuclei if _source_self_appraisal(n))
    assert len(appraisals) == 1
    appraisal = appraisals[0]
    assert appraisal.semantic_frame.time_scope == time_scope
    assert appraisal.semantic_frame.modality == 'feeling'
    assert not {'operator:action', 'operator:performed_action'} & set(appraisal.semantic_frame.attribute_codes)
    result = MeaningExperienceEngine().generate(request)
    assert result.artifact, result.reason_codes
    follow = result.artifact.reception
    assert memo.rstrip('。') in follow and '机を拭いた' in follow
    assert follow.index(memo.rstrip('。')) < follow.index('机を拭いた')
    received = {s for m in plan.response_plan.human_reception_plan.moves if m.required
                for s in m.source_evidence_span_ids}
    assert set(appraisal.source_span_ids) <= received
    assert request.emlis_thread.current_round == 0


@pytest.mark.parametrize('memo', [
    '友人が情けない。',
    '準備を忘れた友人が情けない。',
    '友人は準備を忘れた自分が情けない。',
    '友人によると、準備を忘れた自分が情けない。',
    '友人の感想です。準備を忘れた自分が情けない。',
    '友人は困った。準備を忘れた自分が情けない。',
    '「準備を忘れた自分が情けない」と友人が言った。',
    '準備を忘れた自分が情けないと言われた。',
    '準備を忘れた自分が情けない？',
    '準備を忘れた自分が情けなくない。',
    '準備を忘れた自分が情けないとは思わない。',
    '準備を忘れた自分が情けないかもしれない。',
    'もし自分が情けないなら、休む。',
    '明日は自分が情けない。',
    '自分が情けなくなる予定です。',
    '準備を忘れた自分が情けないのが怖い。',
])
def test_source_self_appraisal_cannot_borrow_denied_or_foreign_host(memo):
    from emlis_ai_grounded_observation_plan import _source_self_appraisal
    plan = build_updated_grounded_plan(prepare_emlis_meaning(begin(memo, '机を拭いた。')))
    assert not any(_source_self_appraisal(n) for n in plan.nuclei)


@pytest.mark.parametrize('operation,new', [
    ('「重かった」ではなく「苦しかった」です。', 'その時の苦しさ'),
    ('「重かった」は誤りです。', None),
])
@continue_assertions
def test_source_self_appraisal_survives_other_answer_correction(operation, new):
    memo = '誘われたのに、悲しかった。頼まれたのに、寂しかった。準備を忘れた自分が情けない。'
    request = begin(memo, '机を拭いた。')
    original = request.current_input_bundle
    request = advance(advance(request, 'その時は重かった。'), operation)
    result = MeaningExperienceEngine().generate(request)
    retained_assertion(lambda: (result.artifact), 'result.artifact', lambda: (result.reason_codes))
    follow = result.artifact.reception
    retained_assertion(lambda: ('準備を忘れた自分が情けない' in follow), "'準備を忘れた自分が情けない' in follow")
    retained_assertion(lambda: '机を拭いたこと' in follow, "'机を拭いたこと' in follow")
    assert_invitation_reception(follow, two_events=True, answer=new)
    retained_assertion(lambda: (request.current_input_bundle == original), 'request.current_input_bundle == original')


@pytest.mark.parametrize('answered', [False, True])
def test_source_self_appraisal_independent_inverse_rejects_deleted_or_changed_meaning(monkeypatch, answered):
    from types import SimpleNamespace
    import emlis_ai_grounded_human_reception as reception
    import emlis_ai_grounded_observation_gate as gate
    memo = '準備を忘れた自分が情けない。'
    request = begin(('誘われたのに、悲しかった。' if answered else '') + memo, '机を拭いた。')
    if answered:
        request = advance(request, 'その時は重かった。')
    prepared = prepare_emlis_meaning(request)
    plan = build_updated_grounded_plan(prepared)
    resolver = prepared.thread.resolver()
    projection = project_thread_meaning(prepared, plan)
    result = realize_emlis_thread_body(prepared)
    assert result.artifact, result.reason_codes
    sentence = surface.build_grounded_sentence_plan(plan, resolver, recovery_stage='full')
    def forbidden(*args, **kwargs):
        raise AssertionError('Independent inverse must not call the author')
    monkeypatch.setattr(reception, '_author_source_grounded_reception_clauses', forbidden)
    def passed(follow):
        monkeypatch.setattr(gate, 'replay_source_grounded_human_reception_from_plan',
                            lambda *a, **kw: SimpleNamespace(text=follow))
        return gate.evaluate_grounded_surface_body_inverse(
            body=result.artifact.text.replace(result.artifact.reception, follow).encode(),
            plan=plan, sentence_plan=sentence, resolver=resolver,
            selected_subjective_input=projection.selected_reception).passed
    follow = result.artifact.reception
    assert passed(follow)
    for changed in [follow.replace(memo.rstrip('。'), ''),
                    follow.replace('自分が情けない', '友人が情けない'),
                    follow.replace('情けない', '情けなかった'),
                    follow.replace('情けない', '情けなくない'),
                    follow.replace('準備を忘れた', '準備を忘れていない')]:
        assert changed != follow
        assert not passed(changed)

@pytest.mark.parametrize('action', [
    'それでも今日は十分だけ作業した。',
    '今日は少しだけ模写した。',
    'それでも午後は音読した。',
    'まだ仕上げていない。',
])
@pytest.mark.parametrize('memo', ['約束を忘れた自分が情けない。', '自分が不甲斐なかった。'])
def test_source_self_appraisal_keeps_separate_word_reception_without_action_promotion(memo, action, monkeypatch):
    import emlis_ai_grounded_human_reception as hr
    from emlis_ai_grounded_observation_plan import _source_self_appraisal, source_proven_performed_action_status
    request = begin(memo, action)
    prepared = prepare_emlis_meaning(request)
    plan = build_updated_grounded_plan(prepared)
    appraisal = next(n for n in plan.nuclei if _source_self_appraisal(n))
    other = next(n for n in plan.nuclei if n.source_fields == ('memo_action',))
    assert not source_proven_performed_action_status(other)
    moves = plan.response_plan.human_reception_plan.moves
    assert len(moves) == 2 and all(m.reception_act == 'stay_with_current_burden' for m in moves)
    assert all(not m.support_nucleus_ids for m in moves)
    assert {m.target_nucleus_ids for m in moves} == {(appraisal.nucleus_id,), (other.nucleus_id,)}
    result = realize_emlis_thread_body(prepared)
    follow = result.artifact.reception
    assert memo.rstrip('。') in follow and action.rstrip('。') in follow
    assert follow.index(memo.rstrip('。')) < follow.index(action.rstrip('。'))
    assert '背景に' not in follow and '支えて' not in follow and '努力' not in follow
    resolver = prepared.thread.resolver()
    sentence = surface.build_grounded_sentence_plan(plan, resolver, recovery_stage='full')
    projection = project_thread_meaning(prepared, plan)
    def no_author(*args, **kwargs):
        raise AssertionError('body inverse must not use the author')
    monkeypatch.setattr(hr, 'realize_source_grounded_human_reception', no_author)
    for source in (memo.rstrip('。'), action.rstrip('。')):
        changed = result.artifact.text.replace(follow, follow.replace(source, ''))
        assert not evaluate_grounded_surface_body_inverse(body=changed.encode(), plan=plan,
            sentence_plan=sentence, resolver=resolver,
            selected_subjective_input=projection.selected_reception).passed


# Removing an independent source duty must not remove the still-active
# event/reaction pairs or the separately proved performed action.
@pytest.mark.parametrize('appraisal', [
    '準備を忘れた自分が情けない。',
    '自分が不甲斐なかった。',
])
@pytest.mark.parametrize('pairs', [
    '誘われたのに、悲しかった。',
    '誘われたのに、悲しかった。頼まれたのに、寂しかった。',
])
@pytest.mark.parametrize('appraisal_first', [False, True])
@continue_assertions
def test_withdraw_independent_appraisal_keeps_active_contrasts_and_action(appraisal, pairs, appraisal_first):
    memo = appraisal + pairs if appraisal_first else pairs + appraisal
    request = begin(memo, '机を拭いた。')
    original = request.current_input_bundle
    request = advance(request, '「' + appraisal.rstrip('。') + '」は誤りです。')
    prepared = prepare_emlis_meaning(request)
    plan = build_updated_grounded_plan(prepared)
    result = realize_emlis_thread_body(prepared)
    retained_assertion(lambda: (result.artifact), 'result.artifact', lambda: (result.reason_codes))
    follow = result.artifact.reception
    retained_assertion(lambda: (appraisal.rstrip('。') not in result.artifact.text), "appraisal.rstrip('。') not in result.artifact.text")
    assert_invitation_reception(follow, two_events='頼まれた' in pairs)
    retained_assertion(lambda: ('机を拭いた' in follow), "'机を拭いた' in follow")
    retained_assertion(lambda: (request.current_input_bundle == original), 'request.current_input_bundle == original')
    retained_assertion(lambda: (prepared.checkpoint.answer_update.updates[0].operation == 'WITHDRAW'), "prepared.checkpoint.answer_update.updates[0].operation == 'WITHDRAW'")
    moves = plan.response_plan.human_reception_plan.moves
    retained_assertion(lambda: ({m.reception_act for m in moves} == {'stay_with_current_burden', 'honor_concrete_effort'}), "{m.reception_act for m in moves} == {'stay_with_current_burden', 'honor_concrete_effort'}")
    retained_assertion(lambda: (len(moves) == 2), 'len(moves) == 2')
    active_required = {n.nucleus_id for n in plan.nuclei
                      if n.retention == 'required' and n.source_fields in {('memo',), ('memo_action',)}}
    received = {nid for m in moves for nid in (*m.target_nucleus_ids, *m.support_nucleus_ids)}
    retained_assertion(lambda: (active_required <= received), 'active_required <= received')
    # Withdrawal is not an answer assigning a new feeling to either event.
    retained_assertion(lambda: (not any(r.type == 'evaluation_about_event' for r in plan.relations)), "not any((r.type == 'evaluation_about_event' for r in plan.relations))")
    retained_assertion(lambda: (not any('thread_subject:withdrawn_source_event' in n.semantic_frame.attribute_codes
                   for n in plan.nuclei)), "not any(('thread_subject:withdrawn_source_event' in n.semantic_frame.attribute_codes for n in plan.nuclei))")


@pytest.mark.parametrize('answer,required', [
    ('その時は重かった。', 'その時の重さ'),
])
@continue_assertions
def test_withdraw_independent_appraisal_after_answer_keeps_answer_and_original_duties(answer, required):
    appraisal = '準備を忘れた自分が情けない。'
    request = begin('誘われたのに、悲しかった。頼まれたのに、寂しかった。' + appraisal, '机を拭いた。')
    original = request.current_input_bundle
    request = advance(request, answer)
    request = advance(request, '「' + appraisal.rstrip('。') + '」は誤りです。')
    result = MeaningExperienceEngine().generate(request)
    retained_assertion(lambda: (result.artifact), 'result.artifact', lambda: (result.reason_codes))
    follow = result.artifact.reception
    retained_assertion(lambda: '机を拭いたこと' in follow, "'机を拭いたこと' in follow")
    assert_invitation_reception(follow, two_events=True, answer=required)
    retained_assertion(lambda: (appraisal.rstrip('。') not in result.artifact.text), "appraisal.rstrip('。') not in result.artifact.text")
    retained_assertion(lambda: (request.current_input_bundle == original), 'request.current_input_bundle == original')


@pytest.mark.parametrize('mutation', ['first_feeling', 'second_feeling', 'action', 'owner', 'time', 'revive'])
@continue_assertions
def test_withdraw_independent_appraisal_inverse_keeps_each_surviving_duty(monkeypatch, mutation):
    from types import SimpleNamespace
    import emlis_ai_grounded_human_reception as reception
    import emlis_ai_grounded_observation_gate as gate
    appraisal = '準備を忘れた自分が情けない。'
    request = advance(begin('誘われたのに、悲しかった。頼まれたのに、寂しかった。' + appraisal,
                            '机を拭いた。'), '「' + appraisal.rstrip('。') + '」は誤りです。')
    prepared = prepare_emlis_meaning(request)
    plan = build_updated_grounded_plan(prepared)
    resolver = prepared.thread.resolver()
    projection = project_thread_meaning(prepared, plan)
    result = realize_emlis_thread_body(prepared)
    retained_assertion(lambda: (result.artifact), 'result.artifact', lambda: (result.reason_codes))
    sentence = surface.build_grounded_sentence_plan(plan, resolver, recovery_stage='full')
    follow = result.artifact.reception
    changes = {
        'first_feeling': follow.replace('誘われたのに、悲しさを感じ、', ''),
        'second_feeling': follow.replace('、頼まれたのに、寂しさを感じた', 'た'),
        'action': follow.replace('机を拭いたこと', ''),
        'owner': follow.replace('誘われたのに、悲しさ', '友人が誘われたのに、悲しさ'),
        'time': follow.replace('悲しさを感じ、', '今は悲しくて、'),
        'revive': appraisal + follow,
    }
    changed = changes[mutation]
    retained_assertion(lambda: (changed != follow), 'changed != follow')
    def forbidden(*args, **kwargs):
        raise AssertionError('Independent inverse must not call the author')
    monkeypatch.setattr(reception, '_author_source_grounded_reception_clauses', forbidden)
    def passed(text):
        monkeypatch.setattr(gate, 'replay_source_grounded_human_reception_from_plan',
                            lambda *a, **kw: SimpleNamespace(text=text))
        return gate.evaluate_grounded_surface_body_inverse(
            body=result.artifact.text.replace(follow, text).encode(), plan=plan,
            sentence_plan=sentence, resolver=resolver,
            selected_subjective_input=projection.selected_reception).passed
    retained_assertion(lambda: (passed(follow)), 'passed(follow)')
    retained_assertion(lambda: (not passed(changed)), 'not passed(changed)')


# Updating an independently recorded self-appraisal cannot erase the other
# received events/reactions, or attach the replacement to a question event.
@pytest.mark.parametrize("replacement,visible", [
    ("不安です", "その時の不安"),
    ("不安でした", "その時の不安"),
    ("苦しかった", "その時の苦しさ"),
    ("嬉しかった", "その時に嬉しかった"),
])
@pytest.mark.parametrize("pairs", [1, 2])
@continue_assertions
def test_independent_source_replacement_keeps_untouched_pairs(replacement, visible, pairs):
    clauses = ("誘われたのに、悲しかった。", "頼まれたのに、寂しかった。")[:pairs]
    appraisal = "準備を忘れた自分が情けない"
    request = begin("".join(clauses) + appraisal + "。", "机を拭いた。")
    original = request.current_input_bundle
    request = advance(request, f'「{appraisal}」ではなく「{replacement}」。')
    prepared = prepare_emlis_meaning(request)
    plan = build_updated_grounded_plan(prepared)
    answer = next(n for n in plan.nuclei if n.source_fields == ("answer_text_private",))
    retained_assertion(lambda: ("thread_subject:independent_source_replacement" in answer.semantic_frame.attribute_codes), "'thread_subject:independent_source_replacement' in answer.semantic_frame.attribute_codes")
    retained_assertion(lambda: (not any(answer.nucleus_id in (r.from_nucleus_id, r.to_nucleus_id) for r in plan.relations)), 'not any((answer.nucleus_id in (r.from_nucleus_id, r.to_nucleus_id) for r in plan.relations))')
    result = MeaningExperienceEngine().generate(request)
    retained_assertion(lambda: (result.artifact), 'result.artifact', lambda: (result.reason_codes))
    follow = result.artifact.reception
    retained_assertion(lambda: (appraisal not in follow and visible in follow and "机を拭いた" in follow), "appraisal not in follow and visible in follow and ('机を拭いた' in follow)")
    # The replacement has its own time and sentence, separate from both events.
    events = ('誘われたのに、悲しさを感じたのですね。' if pairs == 1
              else '誘われたのに、悲しさを感じ、頼まれたのに、寂しさを感じたのですね。')
    retained_assertion(lambda: follow.startswith(events + visible), 'events precede the independent correction')
    retained_assertion(lambda: follow.count(visible) == 1 and follow.count('誘われた') == 1
                       and follow.count('頼まれた') == pairs - 1, 'each surviving event and appraisal occurs once')
    retained_assertion(lambda: ("ですこと" not in follow and "でしたこと" not in follow and "これまで、" not in follow), "'ですこと' not in follow and 'でしたこと' not in follow and ('これまで、' not in follow)")
    retained_assertion(lambda: (request.current_input_bundle == original), 'request.current_input_bundle == original')
    retained_assertion(lambda: (len(plan.response_plan.human_reception_plan.moves) == 3), 'len(plan.response_plan.human_reception_plan.moves) == 3')


@pytest.mark.parametrize("appraisal", ["準備を忘れた自分が情けない", "自分が不甲斐なかった"])
@pytest.mark.parametrize("pairs", [1, 2, 3])
@continue_assertions
def test_independent_source_withdrawal_preserves_other_reactions_and_action(appraisal, pairs):
    clauses = ("誘われたのに、悲しかった。", "頼まれたのに、寂しかった。",
               "褒められたのに、嬉しくなかった。")[:pairs]
    request = begin("".join(clauses) + appraisal + "。", "机を拭いた。")
    original = request.current_input_bundle
    request = advance(request, f'「{appraisal}」は誤りです。')
    result = MeaningExperienceEngine().generate(request)
    retained_assertion(lambda: (result.artifact), 'result.artifact', lambda: (result.reason_codes))
    follow = result.artifact.reception
    retained_assertion(lambda: (appraisal not in follow and "机を拭いた" in follow), "appraisal not in follow and '机を拭いた' in follow")
    if pairs == 3:
        events = ('誘われたのに、悲しさを感じ、頼まれたのに、寂しさを感じ、'
                  '褒められたことは、嬉しさにはつながらなかったのですね。')
        retained_assertion(lambda: follow.startswith(events), 'third feeling retains the negation and its own event')
        retained_assertion(lambda: all(follow.count(event) == 1 for event in ('誘われた', '頼まれた', '褒められた')),
                           'each surviving event occurs once')
    else:
        assert_invitation_reception(follow, two_events=pairs == 2)
    retained_assertion(lambda: (request.current_input_bundle == original), 'request.current_input_bundle == original')
    retained_assertion(lambda: (not any("independent_source_replacement" in c for n in
        build_updated_grounded_plan(prepare_emlis_meaning(request)).nuclei
        for c in n.semantic_frame.attribute_codes)), "not any(('independent_source_replacement' in c for n in build_updated_grounded_plan(prepare_emlis_meaning(request)).nuclei for c in n.semantic_frame.attribute_codes))")


@pytest.mark.parametrize("second,visible", [
    ('「不安です」ではなく「苦しかった」です。', "その時の苦しさ"),
    ('「不安です」は誤りです。', None),
])
@continue_assertions
def test_revising_or_withdrawing_replacement_never_revives_superseded_appraisal(second, visible):
    appraisal = "準備を忘れた自分が情けない"
    request = begin("誘われたのに、悲しかった。頼まれたのに、寂しかった。" + appraisal + "。", "机を拭いた。")
    original = request.current_input_bundle
    request = advance(advance(request, f'「{appraisal}」ではなく「不安です」。'), second)
    result = MeaningExperienceEngine().generate(request)
    retained_assertion(lambda: (result.artifact), 'result.artifact', lambda: (result.reason_codes))
    follow = result.artifact.reception
    events = '誘われたのに、悲しさを感じ、頼まれたのに、寂しさを感じたのですね。'
    retained_assertion(lambda: follow.startswith(events + (visible or "机を拭いた")), 'two events precede the remaining duties')
    retained_assertion(lambda: follow.count("机を拭いた") == 1, 'the action remains separate')
    retained_assertion(lambda: appraisal not in follow and "不安" not in follow, 'no superseded appraisal')
    retained_assertion(lambda: follow.count("その時の苦しさ") == int(visible is not None),
                       'the new feeling appears once only if still active')
    retained_assertion(lambda: (request.current_input_bundle == original), 'request.current_input_bundle == original')


@pytest.mark.parametrize("with_action", [False, True])
@continue_assertions
def test_retained_original_pairs_do_not_depend_on_a_third_feeling(with_action):
    request = begin("誘われたのに、悲しかった。頼まれたのに、寂しかった。", "机を拭いた。" if with_action else "")
    result = MeaningExperienceEngine().generate(request)
    retained_assertion(lambda: (result.artifact), 'result.artifact', lambda: (result.reason_codes))
    assert_invitation_reception(result.artifact.reception, two_events=True)
    retained_assertion(lambda: result.artifact.reception.count("机を拭いた") == int(with_action),
                       'the independent action appears only when written')


@pytest.mark.parametrize("replacement", ["不安です", "不安でした"])
@continue_assertions
def test_independent_replacement_inverse_rejects_lost_meaning_without_author(monkeypatch, replacement):
    from types import SimpleNamespace
    import emlis_ai_grounded_human_reception as hr
    import emlis_ai_grounded_observation_gate as gate
    request = begin("誘われたのに、悲しかった。頼まれたのに、寂しかった。準備を忘れた自分が情けない。", "机を拭いた。")
    request = advance(request, f'「準備を忘れた自分が情けない」ではなく「{replacement}」。')
    prepared = prepare_emlis_meaning(request)
    plan = build_updated_grounded_plan(prepared)
    projection = project_thread_meaning(prepared, plan)
    resolver = prepared.thread.resolver()
    result = realize_emlis_thread_body(prepared)
    sentence = surface.build_grounded_sentence_plan(plan, resolver, recovery_stage="full")
    def forbidden(*a, **k):
        raise AssertionError("Independent body inverse cannot ask the author")
    monkeypatch.setattr(hr, "_author_source_grounded_reception_clauses", forbidden)
    def passes(follow):
        monkeypatch.setattr(gate, "replay_source_grounded_human_reception_from_plan", lambda *a, **k: SimpleNamespace(text=follow))
        return gate.evaluate_grounded_surface_body_inverse(
            body=result.artifact.text.replace(result.artifact.reception, follow).encode(),
            plan=plan, sentence_plan=sentence, resolver=resolver,
            selected_subjective_input=projection.selected_reception).passed
    follow = result.artifact.reception
    retained_assertion(lambda: (passes(follow)), 'passes(follow)')
    for old, new in [("その時の不安", ""), ("その時の不安", "回答した時点の不安"),
                     ("その時の不安", "その時の安心"), ("その時の不安", "友人の不安"),
                     ("悲しさを感じ、", "悲しさを感じず、"),
                     ("、頼まれたのに、寂しさを感じた", "た"),
                     ("机を拭いた", "机を拭く")]:
        retained_assertion(lambda: follow.count(old) == 1, 'one independent mutation target', lambda: (old, follow))
        changed = follow.replace(old, new, 1)
        retained_assertion(lambda: (changed != follow), 'changed != follow')
        retained_assertion(lambda: (not passes(changed)), 'not passes(changed)', lambda: ((old, new)))


@pytest.mark.parametrize("fragment", ["友人は不安です", "不安ではないです", "不安かもしれません", "不安だそうです", "不安ですか", "少し不安です"])
def test_polite_answer_nominal_does_not_remove_owner_negation_or_degree(fragment):
    from emlis_ai_grounded_human_reception import _thread_answer_nominal_morphology
    assert _thread_answer_nominal_morphology(fragment) is None


@pytest.mark.parametrize("when", ["original_occasion", "answer_time", "prior_answer_time"])
@pytest.mark.parametrize("fragment", ["不安です", "不安でした"])
def test_polite_feeling_nominal_independently_restores_full_source_and_time(fragment, when):
    from emlis_ai_grounded_human_reception import _thread_answer_nominal_morphology, _thread_answer_timed_nominal, restore_thread_answer_nominal
    grammar, nominal = _thread_answer_nominal_morphology(fragment)
    rendered = _thread_answer_timed_nominal(nominal, grammar, when)
    assert restore_thread_answer_nominal(rendered, grammar, when) == fragment
    assert restore_thread_answer_nominal(rendered.replace("不安", "友人の不安"), grammar, when) is None


@pytest.mark.parametrize("memo", ["今は自分がもどかしい。", "自分が少しだけ情けないです。"])
@pytest.mark.parametrize("answered", [False, True])
def test_integrated_predecessor_appraisal_variants_keep_complete_original_duty(memo, answered):
    from emlis_ai_grounded_observation_plan import _source_self_appraisal
    request = begin(("誘われたのに、悲しかった。" if answered else "") + memo, "机を拭いた。")
    if answered:
        request = advance(request, "その時は重かった。")
    plan = build_updated_grounded_plan(prepare_emlis_meaning(request))
    assert len([n for n in plan.nuclei if _source_self_appraisal(n)]) == 1
    result = MeaningExperienceEngine().generate(request)
    assert result.artifact, result.reason_codes
    follow = result.artifact.reception
    assert memo.rstrip("。") in follow and "机を拭いた" in follow
    assert follow.index(memo.rstrip("。")) < follow.index("机を拭いた")


@pytest.mark.parametrize("memo", [
    "友人は自分がもどかしい。", "自分がもどかしくない。", "もし自分がもどかしいなら、休む。",
    "自分が少しだけ情けないとは思わない。", "自分が少しだけ情けないかもしれない。",
])
def test_integrated_predecessor_variants_keep_foreign_negation_hypothesis_boundary(memo):
    from emlis_ai_grounded_observation_plan import _source_self_appraisal
    plan = build_updated_grounded_plan(prepare_emlis_meaning(begin(memo, "机を拭いた。")))
    assert not any(_source_self_appraisal(n) for n in plan.nuclei)


@pytest.mark.parametrize('replacement,nominal', [('嬉しいです', '嬉しさ'), ('うれしいです', 'うれしさ')])
@pytest.mark.parametrize('repeated', [False, True])
@continue_assertions
def test_independent_positive_polite_replacement_has_one_original_time_owner(replacement, nominal, repeated):
    request = begin('誘われたのに、悲しかった。頼まれたのに、寂しかった。準備を忘れた自分が情けない。', '机を拭いた。')
    original = request.current_input_bundle
    target = '準備を忘れた自分が情けない'
    if repeated:
        request = advance(request, f'「{target}」ではなく「不安です」。')
        target = '不安です'
    request = advance(request, f'「{target}」ではなく「{replacement}」。')
    result = MeaningExperienceEngine().generate(request)
    retained_assertion(lambda: (result.artifact), 'result.artifact', lambda: (result.reason_codes))
    follow = result.artifact.reception
    retained_assertion(lambda: (f'その時の{nominal}という気持ち' in follow), "f'その時の{nominal}という気持ち' in follow")
    assert_invitation_reception(follow, two_events=True)
    retained_assertion(lambda: follow.count(f'その時の{nominal}') == 1 and follow.count('机を拭いた') == 1,
                       'one independent positive replacement and one completed action')
    retained_assertion(lambda: ('これまで' not in follow and '今は' not in follow and '不安' not in follow and '情けない' not in follow), "'これまで' not in follow and '今は' not in follow and ('不安' not in follow) and ('情けない' not in follow)")
    retained_assertion(lambda: (request.current_input_bundle == original), 'request.current_input_bundle == original')


@pytest.mark.parametrize('mutation', ['time', 'foreign_owner', 'valence', 'revive', 'drop_feeling', 'drop_action'])
def test_independent_positive_polite_nominal_inverse_rejects_source_drift(monkeypatch, mutation):
    from types import SimpleNamespace
    import emlis_ai_grounded_human_reception as reception
    import emlis_ai_grounded_observation_gate as gate
    request = advance(begin('誘われたのに、悲しかった。頼まれたのに、寂しかった。準備を忘れた自分が情けない。', '机を拭いた。'),
                      '「準備を忘れた自分が情けない」ではなく「嬉しいです」。')
    prepared = prepare_emlis_meaning(request)
    plan = build_updated_grounded_plan(prepared)
    resolver = prepared.thread.resolver()
    projection = project_thread_meaning(prepared, plan)
    result = realize_emlis_thread_body(prepared)
    assert result.artifact, result.reason_codes
    sentence = surface.build_grounded_sentence_plan(plan, resolver, recovery_stage='full')
    follow = result.artifact.reception
    altered = {
        'time': follow.replace('その時の嬉しさ', '今の嬉しさ'),
        'foreign_owner': follow.replace('その時の嬉しさ', '友人のその時の嬉しさ'),
        'valence': follow.replace('嬉しさ', '悲しさ'),
        'revive': '自分が情けない。' + follow,
        'drop_feeling': follow.replace('その時の嬉しさという気持ち', ''),
        'drop_action': follow.replace('机を拭いたこと', ''),
    }[mutation]
    assert altered != follow
    def forbidden(*a, **kw):
        raise AssertionError('The inverse cannot invoke the author')
    monkeypatch.setattr(reception, '_author_source_grounded_reception_clauses', forbidden)
    def passes(text):
        monkeypatch.setattr(gate, 'replay_source_grounded_human_reception_from_plan', lambda *a, **kw: SimpleNamespace(text=text))
        return gate.evaluate_grounded_surface_body_inverse(
            body=result.artifact.text.replace(follow, text).encode(), plan=plan,
            sentence_plan=sentence, resolver=resolver,
            selected_subjective_input=projection.selected_reception).passed
    assert passes(follow)
    assert not passes(altered)


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo,expected', [
    ('少し怖い。その理由は自分でもまだ分からない。',
     '少し怖くて、その理由はご自身でもまだ分からないのですね。'),
    ('少し怖い。なぜそう感じるのか、私にもよく分からない。',
     '少し怖くて、なぜそう感じるのか、あなたにもよく分からないのですね。'),
])
def test_feeling_reason_self_saved_body_survives_restart(qdb, qcase, monkeypatch, tier, memo, expected):
    from test_emlis_q2_application import run
    from emlis_thread_service import EmlisThreadService, Q3_PROFILE
    user, parent, service = qcase
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    qdb.query('update public.emotions set memo=$1,memo_action=$2 where id=$3', [memo, '', parent])
    dto = run(service.start(user, parent))
    assert expected in dto['current_observation']['text']
    questions = [e for e in dto['timeline'] if e['kind'] == 'QUESTION']
    # A paid clarification is available for the explicit "その理由" link.
    # The present-tense "なぜそう感じるのか" is outside that question scope.
    if tier != 'free' and 'その理由は' in memo:
        assert (dto['state'], dto['body_state'], dto['issued_count']) == ('AWAITING_ANSWER', 'PRE_QUESTION', 1)
        assert questions == [dto['pending_question']]
        assert questions[0]['text'] == '「少し怖い」と書かれていますが、そう感じたきっかけに心当たりはありますか？'
    else:
        assert (dto['state'], dto['body_state'], dto['issued_count']) == ('COMPLETED', 'FINAL', 0)
        assert dto['pending_question'] is None and not questions
    class NoAuthor:
        def __getattr__(self, name):
            pytest.fail('saved reason body regenerated: ' + name)
    restarted = EmlisThreadService(runtime_profile=Q3_PROFILE, engine=NoAuthor())
    assert run(restarted.get(user, parent)) == dto
    assert run(restarted.start(user, parent)) == dto
