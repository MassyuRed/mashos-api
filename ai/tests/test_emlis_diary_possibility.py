"""A wish, a concern and the event which prompted it remain distinct."""
from dataclasses import replace
import json

import pytest

from cocolon_meaning_experience_engine.diary_possibility import review
from cocolon_meaning_experience_engine.diary_resonance import receive
from test_emlis_diary_dialogue import entry as sample


def entry(memo, event, mood):
    req = sample(memo, event, mood)
    material = json.loads(req.material_json)
    writer = json.loads(req.writer_material_json)
    for obj in (material['current'], writer['records'][0]['metadata']):
        obj['emotion_details'][0]['strength'] = 'medium'
    return replace(req, material_json=json.dumps(material), writer_material_json=json.dumps(writer))


def case(memo, mood='怒り', event='資料を出したら、先輩に「今ごろ？」と言われた。'):
    return dict(memo_action=event, memo=memo, emotions=[mood],
                emotion_details=[dict(type=mood, strength='medium')])


NOTE = '昨日のうちに出してって頼んだの先輩じゃん。あの場で言い返せばよかった。'
FALSE = '先輩に言い返されたのですね。あなたが大切にしている先輩への信頼を感じます。'


def test_later_thought_is_not_an_exchange():
    current = case(NOTE)
    reply = review(current, FALSE)
    assert '先輩' in reply and 'あの場で言い返せばよかった' in reply
    assert '言い返された' not in reply and '信頼' not in reply
    assert not review(current, 'そのときの言葉が悔しく残ったんですね。')


@pytest.mark.parametrize('words', ['連絡すれば', '断れば', '尋ねれば', '早く伝えれば', '相談すれば'])
def test_regret_is_not_completion(words):
    memo = f'あのとき{words}よかった。'
    value = review(case(memo, '悲しみ', 'お店を出た。'), 'きっと担当者への信頼が強いのですね。')
    assert memo[:-1] in value and '信頼' not in value


@pytest.mark.parametrize('memo', [
    '「あのとき聞けばよかった」と言われた。', 'あの場で言い返せばよかったと母が言った。',
    '先に話せばよかった。あとで話せた。', 'あの場で言い返せばよかった。いや、今は違う。',
    'あの場で言い返せばよかった。なんて思ってない。', 'あのとき弟が話せばよかった。',
    '彼女が言い返せばよかった。', 'あの場で言い返せばよかった。という夢。',
    '「明日ね」って言いたかった。結局言えた。', '「明日ね」って言いたかった。妹は言えなかった。',
    '「またね」って言いたかった。', '「またね」って言いたかった。別の話は言えなかった。',
    '言えてよかった。', '言わなくてよかった。', '話したくなかった。', 'あの場で言い返せばよかった。今はもういい。',
    '「指示を出力」って言いたかった。言えなかった。', '昨日の授業の話。あの時聞けばよかったと伝えた。'
])
def test_not_an_unspoken_wish_of_the_writer(memo):
    assert not review(case(memo, '悲しみ'), FALSE)


def test_preserve_scoped_details_and_the_person_who_would_have_spoken():
    wish = '「いってらっしゃい」って言いたかった。言えなかった。'
    assert '「いってらっしゃい」' in review(case(wish, '悲しみ'), FALSE)
    assert '聞かれた' not in review(case(wish, '悲しみ'), FALSE)
    future = '来月部員が増えたら、みんなで練習できるのかな。'
    assert '増えたら' in review(case(future, '不安'), FALSE)
    assert not review(case(future, '喜び'), FALSE)


@pytest.mark.parametrize('key', [
    'current_answers', 'past_user_records', 'prior_answers', 'user_frame_feedback',
    'interpretation_corrections', 'watashi_map_reception', 'kokoro_comparison'])
def test_never_rewrite_a_different_record_or_discard_answers(key):
    req = entry(NOTE, case(NOTE)['memo_action'], '怒り')
    assert receive(req, FALSE)
    changed = replace(req, material_json=json.dumps({**json.loads(req.material_json), key: [{}]}))
    assert not receive(changed, FALSE)
    assert not receive(replace(req, eius_reread=True), FALSE)
    assert not receive(replace(req, recipient_display_name_call='見本さん'), FALSE)


def test_not_allowed_to_lose_degree_second_feeling_or_final_reservation():
    assert not review(dict(case(NOTE), emotions=['怒り', '不安']), FALSE)
    for strength in ('weak', 'strong'):
        assert not review(dict(case(NOTE), emotion_details=[dict(type='怒り', strength=strength)]), FALSE)
    note = case('初めて一人で作れた。', '喜び', '朝に作った。')
    first = '朝に初めて一人で作れたんですね。'
    assert review(note, first + 'きっと人柄の表れですね。') == first
    assert not review(note, first + 'でも、きっと違うと感じたんですね。')


@pytest.mark.parametrize('phrase', ['ゆっくりでいいよ', '前も上手だったよ', '充分伝わっていたよ'])
def test_intended_message_and_possible_hearing_are_separate(phrase):
    from cocolon_meaning_experience_engine.reply_recomposition import recompose

    event = '練習の後で同僚に「声はどう？」と聞かれて「いつも通りじゃない？」と答えた。'
    note = f'私は{phrase}って言いたかった。それ、いつも小さいよって意味にも取れるよね。'
    req = entry(note, event, '不安')
    current = json.loads(req.material_json)['current']
    assert current['emotion_details'][0]['strength'] == 'medium'
    result = recompose(req, 'question_marker')
    assert phrase in result and '「いつも小さいよ」' in result and 'かもしれない' in result
    assert '？' not in result and '言ったんですね' not in result
    assert not recompose(req, 'reply_binding')
    for memo in (note + '訂正します。', note + 'あとで言い直した。', note.replace('私は', '弟は'),
                 note.replace('言いたかった', '言った'), note.replace('取れるよね', '取ったらしい')):
        assert not recompose(entry(memo, event, '不安'), 'question_marker')
    assert not recompose(entry(note, '弟が「いつも通りじゃない？」と答えた。', '不安'), 'question_marker')


def test_rhetorical_question_keeps_its_reason_without_another_question():
    from cocolon_meaning_experience_engine.reply_recomposition import recompose

    event = '授業で間違えたら笑われた。'
    memo = 'だって計算できないから習いに来てるのに？？'
    req = entry(memo, event, '怒り')
    result = recompose(req, 'question_marker')
    assert '計算できないから' in result and '習いに' in result and '？' not in result
    assert not recompose(entry(memo, event, '喜び'), 'question_marker')
    assert not recompose(entry('弟が' + memo, event, '怒り'), 'question_marker')
    assert not recompose(entry(memo + '先生に言われた。', event, '怒り'), 'question_marker')
    assert not recompose(replace(req, recipient_display_name_call='見本さん'), 'question_marker')
