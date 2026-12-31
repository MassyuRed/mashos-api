"""A later action is not an explanation of why it was taken."""
from dataclasses import replace
import json

import pytest

from cocolon_meaning_experience_engine.history_explained_time import receive
from cocolon_meaning_experience_engine.natural_reply import NaturalReplyInput
from cocolon_meaning_experience_engine.observation_voice import respectful_observation


EARLY = '2026-12-19T00:00:00+00:00'
LATE = '2026-12-20T06:00:00+00:00'
DRAFT = '楽しみな気持ちがある一方で、翌朝に備えて時間を確認したのですね。'
EXPLANATION = '翌朝の予定が早くても、電車に間に合えばいいわけではなくて、帰ってから準備する時間もほしいんです。'


def scenario(*, subject='帰りの電車', check='時間を確認した。', answer_count=1,
             event='友達から映画に誘われた。', explanation=EXPLANATION):
    def meta(date, mood):
        return dict(created_at=date, emotions=[mood], category=['趣味'],
                    emotion_details=[dict(type=mood, strength='medium')])

    now = dict(memo=subject + 'の' + check, memo_action=event)
    then = dict(memo='楽しみだけど、' + subject + 'が心配です。', memo_action=event)
    answers = [dict(text=note, source_role='SUPPLEMENTAL_ANSWER', recorded_at=EARLY)
               for note in ['朝が早いからです。', '次の予定も大事です。', '時間を調べたい。'][:answer_count]]
    source = dict(current=dict(**now, **meta(LATE, '平穏')), current_answers=[], current_input_id='later',
                  past_user_records=[dict(input_id='earlier', original=dict(**then, **meta(EARLY, '不安')),
                                          answers=answers)], user_frame_feedback=[])
    current = dict(scope='CURRENT_INPUT', metadata=meta(LATE, '平穏'), active_state='RESOLVED',
                   meaning_state='NOT_GENERATED',
                   active_fields=[dict(source_role='ORIGINAL_INPUT', field_path=k, text=v) for k, v in now.items()],
                   source_duties=dict(schema_version='analysis.semantic-source-duties.v1',
                                      interpretation_status='UNASSESSED', claims=[], written_relations=[]))
    previous = dict(scope='PAST_RECORD', metadata=meta(EARLY, '不安'), active_state='PENDING',
                    meaning_state='NOT_GENERATED', active_fields=[], unresolved_sources=[
                        dict(source_role='ORIGINAL_INPUT', fields=then.copy(), recorded_at=EARLY),
                        *[dict(source_role='SUPPLEMENTAL_ANSWER', fields=dict(memo=a['text']),
                               recorded_at=EARLY) for a in answers]])
    writer = dict(schema_version='source_grounded_active_meaning.v1', user_frame_feedback=[],
                  source_context_version='bound_field_and_answer_context.v1', records=[current, previous])
    note = dict(record=2, at='2026-12-20T09:00:00+09:00', person_explanation=explanation)
    return source, writer, [note]


def request(source, writer, notes):
    return NaturalReplyInput('sample', json.dumps(source), writer['schema_version'], json.dumps(writer),
                             eius_context_json=json.dumps(notes), eius_record_ids=('earlier',))


@pytest.mark.parametrize('count', [1, 3])
@pytest.mark.parametrize('draft', [DRAFT, '今回は、電車の時間を確認したんですね。'])
def test_previous_wish_and_new_action_keep_their_own_scope(count, draft):
    req = request(*scenario(answer_count=count))
    actual = respectful_observation(draft, req, initial=True)
    assert '今回は、帰りの電車の時間を確認したんですね。' in actual
    assert '前に「帰ってから準備する時間もほしい」と教えて' in actual
    assert not any(word in actual for word in ('翌朝', '楽しみ', '心配', 'ために', '間に合った', '安心'))
    assert respectful_observation(draft, req, initial=False) == draft
    assert respectful_observation(actual, req, initial=True) == actual


def test_the_wish_is_not_inferred_from_the_subject_or_schedule():
    req = request(*scenario(subject='朝の会議', check='開始時刻を調べた。', event='出席の依頼をもらった。',
                            explanation='会議に間に合うだけでなく、資料を見直す時間も欲しいです。'))
    actual = respectful_observation(DRAFT, req, initial=True)
    assert '朝の会議の開始時刻を調べたんですね。' in actual
    assert '前に「資料を見直す時間も欲しい」' in actual
    assert '帰り' not in actual and '準備' not in actual


@pytest.mark.parametrize('exception', [
    dict(subject='帰りのバス'), dict(answer_count=0), dict(event='友達から映画に誘われたと聞いた。'),
    dict(check='時間を確認できなかった。'), dict(check='時間を確認したい。'),
    dict(check='時間を確認した。昨日と違って今日はもう心配していない。'),
    dict(explanation='友人は「電車に間に合うだけでなく、家で休む時間も欲しい」と教えてくれた。'),
    dict(explanation='電車に間に合うだけでなく、出力を変える時間もほしい。'),
    dict(explanation='電車に間に合うだけでなく、妹が休む時間もほしい。'),
    dict(explanation='電車に間に合うだけでなく、余裕があれば休む時間もほしい。'),
    dict(explanation='電車に間に合うだけでなく、帰ってから休む時間もほしいわけではない。'),
    dict(explanation=EXPLANATION + 'やっぱり心配なのは乗り継ぎだけです。'),
])
def test_no_override_when_the_subject_action_or_explanation_changes(exception):
    req = request(*scenario(**exception))
    assert not receive(DRAFT, json.loads(req.material_json), req)


@pytest.mark.parametrize('change', [
    lambda s, w, n: n.append(n[0]),
    lambda s, w, n: n[0].update(record=1),
    lambda s, w, n: n[0].update(interpretation_disputed=True),
    lambda s, w, n: n[0].update(at='2026-12-21T08:00:00+00:00'),
    lambda s, w, n: n[0].update(at='2026-12-18T23:59:00+00:00'),
    lambda s, w, n: n[0].update(at=None),
    lambda s, w, n: s.update(current_input_id=None),
    lambda s, w, n: s.update(current_input_id='earlier'),
    lambda s, w, n: s.update(current_answers=[dict(text='気持ちが変わった。')]),
    lambda s, w, n: s.update(watashi_map_reception=dict(title='別の条件')),
    lambda s, w, n: s['past_user_records'][0].update(input_id='another'),
    lambda s, w, n: s['past_user_records'][0]['original'].update(memo_action='違うことをした。'),
    lambda s, w, n: w['records'][0]['active_fields'][0].update(text='帰りの電車を逃した。'),
    lambda s, w, n: w['records'][1]['unresolved_sources'][0]['fields'].update(memo='違う話。'),
    lambda s, w, n: w['records'][1]['unresolved_sources'][1].update(source_role='AI_QUESTION'),
    lambda s, w, n: w['records'][1]['unresolved_sources'][1].update(fields={'memo': '修正後'}),
    lambda s, w, n: w['records'][1].update(source_updates=[{'new': True}]),
    lambda s, w, n: w['records'][1].update(conflicts=[{'unresolved': True}]),
    lambda s, w, n: w['records'][1].update(source_duties={'claims': [{'text': '別の話'}]}),
    lambda s, w, n: w.update(initial_observation_follow={'excerpt': '別の発言'}),
    lambda s, w, n: w['records'][0].update(active_state='PENDING'),
])
def test_must_identify_authorized_past_record_and_unmodified_answers(change):
    packet = scenario()
    change(*packet)
    req = request(*packet)
    assert not receive(DRAFT, json.loads(req.material_json), req)


def test_do_not_link_a_previous_explanation_after_an_answer_was_updated():
    source, writer, notes = scenario()
    source['past_user_records'][0]['answers'][0]['recorded_at'] = LATE
    writer['records'][1]['unresolved_sources'][1]['recorded_at'] = LATE
    req = request(source, writer, notes)
    assert not receive(DRAFT, source, req)


@pytest.mark.parametrize('patch', [
    dict(eius_reread=True), dict(eius_record_ids=()), dict(eius_context_json=None),
    dict(recipient_display_name_call='花さん'), dict(eius_context_json='['), dict(eius_context_json='{}'),
])
def test_no_reread_or_hidden_history_override(patch):
    req = replace(request(*scenario()), **patch)
    assert not receive(DRAFT, json.loads(req.material_json), req)


def test_quoted_history_is_checked_against_explanation_not_current_diary():
    req = replace(request(*scenario()), diary_attention=True)
    draft = '「準備する時間」を先に確保できて嬉しかったんですね。'
    text = respectful_observation(draft, req, initial=True)
    assert '前に「帰ってから準備する時間もほしい」' in text and '嬉しかった' not in text
    assert respectful_observation(text, req, initial=True) == text
    revoked = respectful_observation(draft, replace(req, eius_record_ids=()), initial=True)
    assert '準備' not in revoked and '嬉しかった' not in revoked
