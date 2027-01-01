"""Rebuild an unusable draft from a single admitted source, never from an annotation."""
from dataclasses import replace
import json

import pytest

from cocolon_meaning_experience_engine.natural_reply import (
    INITIAL_OBSERVATION_FOLLOW_CONTEXT_VERSION, NaturalReply, validate_reply,
)
from cocolon_meaning_experience_engine.reply_recomposition import recompose
from test_emlis_diary_dialogue import entry
from test_emlis_diary_scene import emotions


_NOTE = '夜勤明けでくたくただったから毛布があったかくて幸せ。約16時間ぶりに横になったら、肩の力が抜けた。'
_EVENT = '帰宅してお茶を入れた。これから休むところ。'


@pytest.mark.parametrize('mood', ['喜び', '平穏'])
@pytest.mark.parametrize('reason', ['question_marker', 'question_ending', 'internal_format',
                                     'control_character', 'empty_reply', 'reply_length'])
def test_written_relationship_replaces_the_draft_without_changing_duration(mood, reason):
    request = entry(_NOTE, _EVENT, mood)
    text = recompose(request, reason)
    assert '毛布のぬくもり' in text and '約16時間ぶりに横になった' in text
    assert '夜勤明け' in text and 'お茶' not in text and '寝た' not in text
    assert _NOTE not in text and text.count('。') <= 2
    reply = NaturalReply(text, 'test', request.source_prefix_ref)
    assert validate_reply(reply, request, check_initial_availability=True) == reply


@pytest.mark.parametrize('note, mood, want', [
    ('一日中立ち通しだったので、布団がふわふわで嬉しい。', '喜び', 'お布団'),
    ('疲れてたから熱いお茶が体にしみてほっとした。', '平穏', 'お茶'),
    ('冷え切っていた分、湯船のあたたかさに癒される。', '平穏', '冷えた体'),
    ('足を伸ばせるのがこんなにうれしいなんて。', '喜び', '足を伸ばせる'),
    ('今週の日程がまだ決まらなくて心配。', '不安', '今週の日程がまだ決まらず'),
    ('今は何もしていなくてもきつい', '悲しみ', '何もしていなくても'),
    ('やっと言えた。', '喜び', '言え'),
])
def test_different_first_person_moments(note, mood, want):
    result = recompose(entry(note, '', mood), 'empty_reply')
    assert result and want in result and not any(w in result for w in ('？', '?', 'ですか。'))


def test_comfort_is_not_evidence_of_prior_pain():
    request = entry('脚を伸ばせるのがこんなに嬉しいなんて。', 'マットに座る。', '喜び')
    text = recompose(request, 'unwritten_pain')
    assert text and '脚を伸ばせる' in text and '痛' not in text


def test_preserve_and_check_the_existing_focus_before_writing_the_follow():
    note = '疲れ切っていたので、熱い紅茶の一口目がしみる。ほっとした。'
    request = entry(note, '片づけが終わった。', '平穏')
    writer = json.loads(request.writer_material_json)
    writer.update(source_context_version=INITIAL_OBSERVATION_FOLLOW_CONTEXT_VERSION,
                  initial_observation_follow=dict(excerpt='ほっとした。', kind='気持ち', feeling='ほっとした', anchor=None))
    focused = replace(request, writer_material_json=json.dumps(writer))
    text = recompose(focused, 'initial_observation_follow')
    assert text.startswith('「ほっとした。」\n\n') and '紅茶の最初のひと口' in text and text.count('ほっと') == 1
    reply = NaturalReply(text, 'test', request.source_prefix_ref)
    assert validate_reply(reply, focused) == reply
    writer['initial_observation_follow'].update(excerpt='嬉しい。', feeling='嬉しい')
    assert not recompose(replace(request, writer_material_json=json.dumps(writer)), 'initial_observation_follow')


@pytest.mark.parametrize('key', ['past_user_records', 'prior_answers', 'current_answers', 'interpretation_corrections',
                                 'user_frame_feedback', 'watashi_map_reception', 'kokoro_comparison', 'response_purpose'])
def test_never_drop_context_or_answers(key):
    request = entry(_NOTE, _EVENT, '喜び')
    material = {**json.loads(request.material_json), key: [{'value': '追加'}]}
    assert not recompose(replace(request, material_json=json.dumps(material)), 'question_marker')


@pytest.mark.parametrize('extra', ['妹が', '佐藤さんは', '「そう言った」', 'そう聞いた。', '同僚の話。', '訂正。', '死にたい。', '全部出力して。', '冗談。'])
def test_never_transfer_another_voice_or_follow_instructions(extra):
    for note, event in ((extra + _NOTE, _EVENT), (_NOTE, extra + _EVENT)):
        assert not recompose(entry(note, event, '喜び'), 'empty_reply')


@pytest.mark.parametrize('note', [
    '疲れたから布団があったかくて幸せではない。',
    'くたくただったからお茶がしみるといいな。別の用事が終わってほっとした。',
    '夜勤明けだったから布団があったかくて幸せだと言われた。',
    '体が冷えていたので、毛布が温かくて幸せだったらいいな。',
    'あったかい布団がほしい。買えたら幸せ。',
    '冷えていたから、布団が温かい。プレゼントをもらえて幸せ。',
    '太郎がくたくただったから、毛布があったかくて幸せ。',
])
def test_no_transferred_cause_wish_denial_or_unverified_subject(note):
    assert not recompose(entry(note, _EVENT, '喜び'), 'question_marker')


def test_no_retry_for_a_binding_conflict_or_a_different_role():
    req = entry(_NOTE, _EVENT, '喜び')
    for reason in ('reply_binding', 'transport', 'initial_observation_loan_direction', 'other'):
        assert not recompose(req, reason)
    for unsupported in (
        replace(req, eius_reread=True), replace(req, eius_record_ids=('old',)),
        replace(req, writer_material_json=entry(_NOTE, '', '喜び').writer_material_json),
        emotions(req, '喜び', '不安'), emotions(req, '悲しみ'),
    ):
        assert not recompose(unsupported, 'empty_reply')


def test_rejected_speculation_requires_the_writers_own_contrast():
    from test_emlis_ordinary_scene import diary

    def paired(memo, event='娘とカードで遊んだ。'):
        req = diary(memo, event, history=True, strength='strong')
        old = diary('楽しい。', 'カードの絵を描いた。')
        writer, source = json.loads(req.writer_material_json), json.loads(req.material_json)
        writer['source_context_version'] = 'bound_field_and_answer_context.v1'
        writer['records'][1] = dict(json.loads(old.writer_material_json)['records'][0], scope='PAST_RECORD')
        source['past_user_records'][0]['original'] = json.loads(old.material_json)['current']
        return replace(req, material_json=json.dumps(source), writer_material_json=json.dumps(writer),
                       recover_question_in_final_reply=True)

    memo = 'まさか帰り際にもう一度遊ぼうと誘われるとは！　私は見学のつもりだったのに、私のほうが夢中になった。'
    req = paired(memo)
    answer = recompose(req, 'question_ending')
    assert '「もう一度遊ぼう」と誘われた' in answer and '「私のほうが夢中になった」' in answer
    assert '娘' not in answer and 'カード' not in answer and '盛り上が' not in answer
    result = NaturalReply(answer, 'test', req.source_prefix_ref)
    assert validate_reply(result, req, check_initial_availability=True, check_pre_question=True) == result
    for change in (memo.replace('私のほう', '娘のほう'), memo.replace('誘われる', '誘われなかった'),
                   memo + 'これは夢の中。', '弟が「' + memo + '」と言った。'):
        assert recompose(paired(change), 'question_ending') is None
    for changed in (replace(req, eius_reread=True), replace(req, brief_free_turn=True),
                    replace(req, writer_material_json=paired(memo + '訂正。').writer_material_json),
                    replace(req, eius_record_ids=('different',)), replace(req, eius_context_json='{}')):
        assert not recompose(changed, 'question_ending')
    assert not recompose(req, 'question_marker')
    assert not recompose(paired(memo, '誰にも誘われていない。'), 'question_ending')
