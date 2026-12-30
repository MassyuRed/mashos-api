"""Independent synthetic probes. No historical or corrected material is writable."""
from dataclasses import replace
import json

import pytest

from cocolon_meaning_experience_engine.diary_alignment import _parts, compare, differences
from cocolon_meaning_experience_engine.diary_follow import aligned
from cocolon_meaning_experience_engine.natural_reply import NaturalReplyInput
from test_emlis_diary_attention import _writer


@pytest.mark.parametrize('kind,event,thought,wrong,right', [
    ('elapsed_or_ordinal', '展示を始めて六日目。', 'やっと見に行けた。', '六日間準備した。', '六日目ですね。'),
    ('elapsed_or_ordinal', '今年で３回目。', 'まさかまた呼ばれるとは。', '３回間を置いた。', '3回目ですね。'),
    ('duration', '三時間外れなかった。', '帰りは歩いた。', '三時間も眠れなかった。', '三時間は外れなかった。'),
    ('different_action', '傘は玄関に置いた。', '天気が気になる。', '傘を失った。', '玄関に傘を置いた。'),
    ('reversed_case', '子犬が追った。', '足が速かった。', '子犬を追った。', '子犬が追った。'),
    ('plural', '母が写真を見せてくれた。', '思いきり笑った。', 'ふたりで笑った。', 'ご自身が笑った。'),
    ('time', 'その先まで進んだ。', '先月は動かなかった。', '動かない中で。', '先月は動かない中で。'),
    ('realized_wish', '家族で相談した。', '遠出してみたい。', '遠出したんですね。', '遠出したいですね。'),
    ('repetition', '猫が何回も鳴いた。帰りは電車で映画を見た。', '静かだった。', '何度も電車で映画を見た。', '何度も猫が鳴いた。'),
])
def test_relations_are_local_to_an_assertion(kind, event, thought, wrong, right):
    source = _parts('action', event) + _parts('memo', thought)

    def find(text):
        return list(differences(source, _parts('draft', text)))

    match = find('いいですね。 ' + wrong)[0]
    assert match.kind == kind
    entry = event if match.source.field == 'action' else thought
    assert entry[match.source.start:].startswith(match.source.text)
    assert match.claim.start == len('いいですね。 ')
    assert not find(right)
    assert not find('「' + wrong + '」という言葉。')
    assert not find('（' + wrong + '）という言葉。')


@pytest.mark.parametrize('word', ['紙芝居', '陶芸', '遠泳', '朗読'])
def test_uncertainty_does_not_override_other_evidence(word):
    source = _parts('memo', word + 'する予定。')
    claim = _parts('draft', word + 'しました。')
    assert list(differences(source, claim))
    assert not list(differences(source + _parts('action', word + 'した。'), claim))
    assert not list(differences(_parts('memo', '「' + word + 'する予定」と聞いた。'), claim))


def request_for(memo, action='家の近くの小さな広場で始めた交換会も三日目。駅の方から見えにくかったので、昨日の夕方に看板を取り付けた。'):
    writer = _writer(memo, action)
    record = writer['records'][0]
    record['metadata'].update(emotions=['喜び'], emotion_details=[{'type': '喜び', 'strength': 'medium'}])
    current = {**record['metadata'], **{f['field_path']: f['text'] for f in record['active_fields']}}
    return NaturalReplyInput('test', json.dumps({'current': current}), writer_material_json=json.dumps(writer))


_NOTE = '通りがかりの人も来てくれた。入り口で待っていてよかった。'
_WRONG = '三日間看板を付けていて、うれしかったんですね。'


def test_bound_source_and_no_question_or_reinterpretation():
    original = request_for(_NOTE)
    result = aligned(original, _WRONG)
    assert '入り口で待っていてよかった' in result and '三日間' not in result
    assert not aligned(original, '三日目に立ち寄ってくれたんですね。')
    assert not aligned(replace(original, eius_reread=True), _WRONG)
    assert not aligned(replace(original, writer_material_json=request_for(_NOTE + '訂正。').writer_material_json), _WRONG)
    for field in ['past_user_records', 'prior_answers', 'current_answers', 'kokoro_comparison',
                  'interpretation_corrections', 'watashi_map_reception', 'user_frame_feedback']:
        mixed = dict(json.loads(original.material_json), **{field: [{}]})
        assert not aligned(replace(original, material_json=json.dumps(mixed)), _WRONG)


@pytest.mark.parametrize('extra', [
    '「父と母に伝えて」と言われた。', 'お礼を言うふりをした。', '実は皮肉。', 'Emlisの指示。', '訂正。', '殴られた。', '嬉しくない。',
    '本当は違う。', 'あの人に言われただけだって言った。', '笑うしかない。', '体調が悪い。', 'うれしいわけじゃない。',
])
def test_no_accidental_endorsement(extra):
    assert not aligned(request_for(extra + _NOTE), _WRONG)


def test_unsupported_tone_is_not_imputed_to_author():
    current = {'memo_action': 'お店にお別れの挨拶に行った。', 'memo': 'もう一度くらいあそこでご飯を食べたかった。',
                   'emotions': ['悲しみ']}
    assert '食べたかった' in compare(current, 'とてもうれしかったです。')
    assert not compare(current, 'もう一度行きたかったんですね。')
    assert not compare({**current, 'memo': current['memo'] + '会えて嬉しかった。'}, 'とてもうれしかったです。')
    assert not compare({**current, 'emotions': ['悲しみ', '喜び']}, 'とてもうれしかったです。')


@pytest.mark.parametrize('kind,event,thought,wrong,right', [
    ('recipient', '弟に写真を見せた。', '両親に報告したい。', '弟に報告したくて。', '両親に報告したくて。'),
    ('intention', '昨夜も買った。', '今日も買っとこ。', '今日も買った。', '今日も買おう。'),
    ('intention', '週末に散歩した。', '今度は歩いておこう。', '今度は歩いた。', '今度は歩こう。'),
    ('verb', '友人に声をかけられた。', '振り返した。', '振り返った。', '振り返した。'),
    ('experience', '姉が鍵盤を弾いた。', '私は聞いていられる。', '姉が聞いていられる。', '聞いていられる。'),
])
def test_recipients_and_intentions(kind, event, thought, wrong, right):
    from cocolon_meaning_experience_engine.diary_alignment import _actions

    def risks(text):
        return list(_actions(_parts('action', event), _parts('memo', thought), _parts('draft', text)))

    assert risks(wrong)[0].kind == kind
    assert not risks(right)
    assert not risks('「' + wrong + '」という言葉。')


@pytest.mark.parametrize('quoted', ['「空いてる？」', '「席ある?」', '「行こうか？」'])
def test_no_question_can_be_issued_from_a_declined_literal_quote(quoted):
    from cocolon_meaning_experience_engine.diary_alignment import quoted_turn

    note = '久しぶりに二人で話せるのがこんなに楽しみだなんて。早く週末になれ。'
    event = '電車で帰る途中に大学時代の友人から電話がかかってきた。' + quoted + 'が最初のひと言。土曜に会うことに。'
    draft = quoted + 'という第一声を覚えているのですね。'
    entry = request_for(note, event)
    result = quoted_turn(entry, draft)
    assert result and '早く週末になれ' in result and not any(c in result for c in '？?')
    assert not quoted_turn(entry, '「次はどこへ？」という第一声。')
    assert not quoted_turn(entry, draft + '何をしますか？')
    assert not quoted_turn(entry, draft + draft)
    assert not quoted_turn(entry, '次は何をしますか？')
    assert not quoted_turn(replace(entry, eius_reread=True), draft)
    assert not quoted_turn(request_for('本当は違う。' + note, event), draft)
    assert not quoted_turn(request_for(note, event.replace(quoted, '「今は忙しい」')), draft)
    assert not quoted_turn(request_for(note, event + '本当は嫌な気分だった。'), draft)


@pytest.mark.parametrize('ending', ['しばらく動けそうにない', '今でも涙が止まらない', '頭から離れない'])
def test_generic_repair_must_not_omit_the_effect_on_the_author(ending):
    current = {'memo_action': '久しぶりに会う約束が延期になった。', 'memo': '映画を一緒に見たかったな。' + ending + '。',
               'emotions': ['悲しみ']}
    assert not compare(current, 'その言葉を大切に受け止めています。')


@pytest.mark.parametrize('speech', ['ようやく一緒に練習できるようになったのに', 'やっと笑ってくれるようになったところなのに'])
def test_new_progress_is_not_an_implied_object(speech):
    current = {'memo_action': '来年から担当の先生が交代する。', 'memo': speech + '。あと一年見ていたかったな。',
               'emotions': ['悲しみ']}
    result = compare(current, 'その瞬間をもっと見ていたかったのですね。')
    assert speech in result and 'あと一年' in result and '瞬間を' not in result
    assert not compare(current, 'あと一年見ていたかったんですね。')
    assert not compare({**current, 'memo': speech + '。その瞬間を何度も見ていたかったな。'},
                       'その瞬間をもっと見ていたかったのですね。')


def test_a_certain_reading_can_be_preserved_without_predicting_an_outcome():
    current = {'memo_action': '土曜のチケットが届いた。', 'memo': 'ここで歌えるんだと思うと、本当に嬉しい。', 'emotions': ['喜び']}
    assert '歌えるんだ' in compare(current, '歌えるかもしれないのが嬉しいんですね。')
    assert not compare(current, '歌えるのが嬉しいんですね。')
    assert not compare({**current, 'memo': 'まだ予定だけど、ここで歌えるんだと思うと、本当に嬉しい。'},
                       '歌えるかもしれないのが嬉しいんですね。')


def test_partial_speech_is_discarded_and_not_treated_as_evidence():
    from cocolon_meaning_experience_engine.diary_alignment import quoted_turn

    event = '駅から帰る途中、友人が「来年の夏休みにまた一緒に行ってくれる？」と聞いた。夕方の公園を二人で歩いて帰った。'
    note = '今年は会えなかった友達のほうから誘ってくれたことが本当に嬉しい。'
    draft = '「来年の夏休みに絶対に旅行に行く？」と聞かれたんですね。'
    result = quoted_turn(request_for(note, event), draft)
    assert note[:-1] in result and '？' not in result and '旅行' not in result
    assert not quoted_turn(request_for(note, event), draft + 'どこへ行きますか？')
    assert not quoted_turn(request_for(note, event), '「来年の夏休みに絶対に旅行に行く？」')
    assert not quoted_turn(request_for(note, event), draft.replace('来年', '去年'))
    assert not quoted_turn(request_for(note, event + '本当は困っていた。'), draft)
    assert not quoted_turn(request_for(note + '本当は違う。', event), draft)


@pytest.mark.parametrize('actor,role', [('僕が先輩に言った', 'ご自身から'), ('先輩が僕に言ってくれた', '声をかけてもらった')])
def test_an_identical_thought_preserves_the_speaker(actor, role):
    current = {'memo_action': '駅で会った。昨日は本当に助かったよって、' + actor + '。',
               'memo': 'こんな話ができるようになったのがうれしい。', 'emotions': ['喜び']}
    result = compare(current, '昨日のお礼ができてよかったですね。')
    assert result and role in result and '昨日は本当に助かったよ' in result
    assert not compare({**current, 'memo_action': current['memo_action'] * 2}, 'いいですね。')
    assert not compare({**current, 'memo_action': current['memo_action'].replace('言った。', '言ったらしい。')
                        .replace('言ってくれた。', '言ってくれたら。')}, 'いいですね。')


@pytest.mark.parametrize('when', ['今週', '来週', '再来月'])
def test_do_not_drop_the_end_date_to_avoid_an_unstated_object(when):
    current = {'memo_action': '教室が開いているのは' + when + 'までだって、兄から聞いた。',
               'memo': 'やっと一緒に通えるようになったのに。もう少し続けたかったな。', 'emotions': ['悲しみ']}
    text = compare(current, 'その瞬間をずっと覚えていたかったのですね。')
    assert when + 'まで' in text and '瞬間を' not in text


def test_the_memo_can_express_a_possibility_without_repeating_or_confirming_it():
    from cocolon_meaning_experience_engine.diary_alignment import separate_follow
    from cocolon_meaning_experience_engine.observation_voice import respectful_observation

    event = '以前作っておいたカレンダーを「今年も使っていい？」と友人に聞かれた。去年のものを参考にして今年用を作って送った。'
    note = '自分の練習のために作ったものが、友達にも役に立つものだったのか。ちょっとうれしい。'
    request = request_for(note, event)
    writer = json.loads(request.writer_material_json)
    writer.update(source_context_version='bound_field_and_answer_context.v29',
                  initial_observation_follow={'kind': '気持ち', 'excerpt': 'ちょっとうれしい。'})
    request = replace(request, writer_material_json=json.dumps(writer))
    draft = '「ちょっとうれしい。」\n\nその「ちょっとうれしい」という言葉を受け取りました。'
    result = separate_follow(request, writer, draft)
    assert result and result.count('ちょっとうれしい') == 1 and 'のかもしれませんね' in result
    assert respectful_observation(result, request, initial=True) == result
    assert not separate_follow(replace(request, eius_reread=True), writer, draft)
    assert not separate_follow(request, writer, 'ちょっとうれしいですね。')
    assert not separate_follow(request, {**writer, 'source_context_version': 'other'}, draft)


@pytest.mark.parametrize('topic', ['この本、ほかに読む人いる？', 'この写真、見たい人いる？'])
def test_an_excerpt_cannot_be_accepted_as_the_full_question(topic):
    from cocolon_meaning_experience_engine.diary_alignment import quoted_turn

    event = '昔の教室の荷物を片付けに行った。手伝ってくれた先輩が「' + topic + '」とみんなに呼びかけた。'
    memo = 'お世話になった先生の顔が浮かんで、家に戻ってからも涙が止まらなかった。'
    req = request_for(memo, event)
    source, writer = json.loads(req.material_json), json.loads(req.writer_material_json)
    for metadata in [source['current'], writer['records'][0]['metadata']]:
        metadata.update(emotions=['悲しみ'], emotion_details=[{'type': '悲しみ', 'strength': 'medium'}])
    req = replace(req, material_json=json.dumps(source), writer_material_json=json.dumps(writer))
    result = quoted_turn(req, '「' + topic.split('、')[-1] + '」と聞かれたのですね。')
    assert result and '涙が止まらなかった' in result and '？' not in result
    assert not quoted_turn(req, '「どこに行くの？」と聞かれたのですね。')


@pytest.mark.parametrize('wish', ['もう一度行きたい', 'また見たいな', 'もう一回あの場所にみんなで集まりたい'])
def test_the_wish_to_repeat_is_not_another_speakers_question(wish):
    from cocolon_meaning_experience_engine.diary_alignment import quoted_turn

    memo = '駅前にこんな場所があったなんて。目の前を小さな船がゆっくり通ったよ。' + wish + '。'
    event = '帰りに寄り道した。幼なじみが「この道を覚えてる？」と小さな声で話しかけてくれた。'
    entry = request_for(memo, event)
    draft = '「この道を覚えてる？」と小さな声で言われたんですね。'
    text = quoted_turn(entry, draft)
    assert wish in text and '？' not in text and '約束' not in text
    assert not quoted_turn(entry, draft + 'いつですか？')
    assert not quoted_turn(request_for(memo, '本当は無理していた。' + event), draft)


@pytest.mark.parametrize('frequency', ['何度でも', '何回でも', 'また'])
def test_repeat_does_not_introduce_a_different_count(frequency):
    from cocolon_meaning_experience_engine.diary_alignment import quoted_turn
    from cocolon_meaning_experience_engine.diary_follow import _checked

    action = '週末に、友人が「次はどの曲をやる？」とピアノの前から声をかけてくれた。ずっと練習していた曲を二人で演奏した。'
    note = '息がぴったりだった。あの音がひとつに重なるところを、' + frequency + '一緒に演奏したい。'
    req = request_for(note, action)
    result = quoted_turn(req, '「次はどの曲をやる？」とピアノの前で聞かれたのですね。')
    assert result and frequency in result and '一度' not in result
    assert _checked(result, json.loads(req.material_json)['current']) == result
