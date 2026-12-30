"""The final word can be short even when the entry describes an entire sequence."""
from dataclasses import replace
import json

import pytest

from cocolon_meaning_experience_engine.diary_alignment import separate_follow
from cocolon_meaning_experience_engine.natural_reply import NaturalReply, QWEN_9B_NATURAL_ALIAS, validate_reply
from test_emlis_diary_alignment import request_for


_EVENT = '展示会で「私もやっています」と話したら、版画の先生が「ぜひ続けて」と笑ってくれた。'
_NOTE = 'まさかあの人とこんな話ができる日が来るとは。帰って引き出しの奥から版画出した。腕が疲れた。'
_VERSION = 'bound_field_and_answer_context.v29'


def _entry(event=_EVENT, note=_NOTE, feeling='楽しい'):
    excerpt = feeling + '。'
    req = request_for(note + excerpt, event)
    writer = json.loads(req.writer_material_json)
    writer.update(source_context_version=_VERSION,
                  initial_observation_follow={'kind': '気持ち', 'excerpt': excerpt, 'feeling': feeling, 'anchor': None})
    draft = '「' + excerpt + '」\n\n' + feeling + 'という気持ち、よくわかります。'
    return replace(req, writer_material_json=json.dumps(writer)), writer, draft


@pytest.mark.parametrize('event,note,feeling,expect', [
    (_EVENT, _NOTE, '楽しい', 'あの人と話せたあと、帰って引き出しの奥から版画を出した'),
    ('旅先で地図について先輩と話した。', 'やっと先輩と話せた。その後、地図を広げた。', '楽しかった', '先輩と話せたあと、地図を広げた'),
    ('短歌のことで先輩と話した。', '家に帰って短歌を書いた。', 'とても楽しい', '先輩と話せたあと、家に帰って短歌を書いた'),
    ('写真について佐藤さんと話した。', '佐藤さんと話せた。帰宅して写真を眺めた。', 'うれしい', '佐藤さんと話せたあと、帰宅して写真を眺めた'),
    ('絵本について友人と話せた。', '友人と話ができた。戻って絵本を読んだ。手が冷たい。', 'たのしい', 'お話しできたあと、戻って絵本を読んだ'),
])
def test_temporal_link_without_an_inferred_motive(event, note, feeling, expect):
    request, writer, draft = _entry(event, note, feeling)
    for repeated in (draft, draft.split('\n\n')[0] + '\n\nその「' + feeling + '」が伝わってきます。'):
        result = separate_follow(request, writer, repeated)
        assert result and expect in result and result.count(feeling) == 1
        assert 'おかげ' not in result and 'ので' not in result and 'よくわかります' not in result
        reply = NaturalReply(result, QWEN_9B_NATURAL_ALIAS, request.source_prefix_ref)
        assert validate_reply(reply, request, check_pre_question=True).text == result


@pytest.mark.parametrize('note', [
    _NOTE.replace('あの人', '鈴木さん'), _NOTE.replace('帰って', '帰って妹が'), _NOTE.replace('帰って', '明日'), _NOTE.replace('版画出した', '版画を出したい'),
    _NOTE.replace('出した。', '出さなかった。'), _NOTE.replace('版画', '画材'), _NOTE.replace('腕が疲れた', '夕飯を食べた'),
    _NOTE.replace('引き出しの奥から', '誰かが来てから'), _NOTE.replace('腕が疲れた', '友人が疲れた'), _NOTE.replace('腕が疲れた', '訂正'), _NOTE.replace('こんな話ができる', '会える'),
    _NOTE.replace('帰って', '帰ったら'), _NOTE.replace('帰って', '帰ってから彼が'), _NOTE + '楽しい。', '「' + _NOTE + '」',
])
def test_action_requires_the_same_person_time_and_object(note):
    assert not separate_follow(*_entry(note=note))


@pytest.mark.parametrize('event', [
    _EVENT.replace('版画', '木版画'), _EVENT.replace('版画', '美術').replace('私も', '版画を'),
    _EVENT.replace('「私', '弟が「私'), _EVENT.replace('続けて', '続けて？'),
    _EVENT.replace('続けて', '教えて'), _EVENT.replace('続けて', '続けてください'),
    _EVENT.replace('くれた', 'くれたら'), _EVENT + '嘘です。', '事故で版画が壊れた。', '版画を見た。',
])
def test_an_overlap_or_quoted_speech_alone_is_insufficient(event):
    assert not separate_follow(*_entry(event=event))


def test_only_a_rejected_echo_of_the_exact_bound_focus_is_eligible():
    request, writer, draft = _entry()
    assert not separate_follow(request, writer, draft.split('\n\n')[0] + '\n\nお話しできたんですね。')
    assert not separate_follow(request, writer, draft + 'よかったですか？')
    assert not separate_follow(request, writer, draft.replace('楽しい。', '嬉しい。'))
    assert not separate_follow(replace(request, eius_reread=True), writer, draft)
    assert not separate_follow(replace(request, material_json=_entry(note='別の話。')[0].material_json), writer, draft)
    for field in ('current_answers', 'prior_answers', 'past_user_records', 'interpretation_corrections'):
        material = {**json.loads(request.material_json), field: [{}]}
        assert not separate_follow(replace(request, material_json=json.dumps(material)), writer, draft)
    for key, wrong in [('source_context_version', 'bound_field_and_answer_context.v28'),
                       ('initial_observation_follow', {**writer['initial_observation_follow'], 'anchor': '版画'})]:
        modified = {**writer, key: wrong}
        assert not separate_follow(request, modified, draft)
        assert not separate_follow(replace(request, writer_material_json=json.dumps(modified)), modified, draft)


def test_selected_mood_and_active_record_must_agree():
    request, writer, draft = _entry()
    source = json.loads(request.material_json)
    record = writer['records'][0]
    for metadata in (source['current'], record['metadata']):
        metadata.update(emotions=['不安'], emotion_details=[{'type': '不安', 'strength': 'strong'}])
        changed = replace(request, material_json=json.dumps(source), writer_material_json=json.dumps(writer))
        assert not separate_follow(changed, writer, draft)
