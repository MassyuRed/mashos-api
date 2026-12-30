"""An everyday question remains a question in a private saved Piece."""

import pytest
import test_b05_diary_meeting as meeting
from piece_v2_submitted_note import saved_submitted_note
from test_b05_diary_meeting import _finish_saved_request, _request, _saved
from test_piece_daily_sequence import _reject_resealed_edit

consent = meeting.consent
saved_piece_db = meeting.saved_piece_db
saved_piece_visual_db = meeting.saved_piece_visual_db

_MENU = '夕飯、何にしようかな？'
_RAIN = '雨やまないかな？'
_FLOWERS = '桜が咲いた🌸！'
_TIME = '寝る前のこの時間が好き。'
_WALK = '朝から雨かあ。\n散歩したかったな。'
_ACTION = '今日はカレーを食べた。連絡先は sample@example.invalid。'


_WAITS = (
    '返事を待ってる。そわそわする。', 'いつ返事が来るかな？そわそわする。',
    '返事待ち。\nそわそわする。', '返事が来なくて不安。何度もスマホを見てしまう。',
    '早く返事が来るといいな。ちょっと不安。', '返信が遅い。心配になる。',
    '今日は先に寝よう。明日また考える。', 'だるい。\nいや、眠いだけかも。',
    '不安。というか、緊張してるだけかも。', '返事が来た。うれしい。いや、安心した。',
    '昨日メッセージを送った。\n返事が来ない。\nもう少し待とう。',
    '1時間待った。まだ返信がない。', 'もう眠い。続きは明日考えよう。',
)


_THOUGHTS = (
    'え、私だけ', 'ぼくだけかな', 'もしかして自分だけなの', 'あれ、俺だけ', 'わたしだけですか',
    '初めてできた', 'はじめて出来ました', '久しぶりにうまくいった', 'ようやくできたよ', '初めてできなかった',
    '明日なに着ようかな', '何しよっかな', '明日の服、どうしよ', '明日どこ行こ',
    '明日は散歩しよっかな', 'なにを履いていこうかな', '今日は何食べようかな', '今日の晩ご飯どうしよう',
    '明日は何を着ようかな', '今日は何を着ていこうかな', '今日の服、どうしよう', 'どの服にしようかな',
    '何を履いていこうかな', '今度はどこへ行こうかな', '週末はどこに行こうかな', '次はどこに行こう',
    '休みの日、何しようかな', 'お休みの日は何をしようかな', '休日は何をしよう',
    '久しぶりに散歩しようかな', 'やっぱり散歩に行こうかな', 'どうしよう。迷う',
    'どうしよう。まだ迷ってる', '明日のことは明日考えよう', 'お腹すいた。何食べようかな',
    '散歩しようかな。やっぱりやめた', '嬉しい。というより、安心した', '寂しい。いや、会いたいだけ',
)


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('thought', _THOUGHTS)
@pytest.mark.parametrize('end', ('', '。', '？', '！'))
def test_a_complete_choice_does_not_depend_on_the_final_mark(tier, thought, end):
    memo = thought + end
    note = saved_submitted_note(_request(memo, None, tier).source)
    assert note is not None
    assert note.body_blocks == (memo,) and note.piece_text == memo


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo', _WAITS)
@pytest.mark.parametrize('divider', ['。', '\n', '　'])
def test_waiting_words_keep_their_own_ending_when_layouts_overlap(tier, memo, divider):
    original = memo.replace('。\n', '。').rstrip('。').replace('。', divider)
    note = saved_submitted_note(_request(original, None, tier).source)
    assert note is not None
    assert note.body_blocks == tuple(original.splitlines())
    assert note.piece_text == '\n\n'.join(original.splitlines())


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo', [
    *_WAITS, _MENU, _RAIN, _FLOWERS, _TIME, _WALK,
    '今日は早く寝よう！', 'もう少しだけ休もう？', 'ひと休みしよう！', '話せてよかった？', '会えてよかった！', '聞けてよかった?',
    'いつもありがとう！', 'やることが多い！', 'ゆっくりしたい！', '早く寝たい！',
    '何からやろう？', 'どれから手をつけよう？', 'ちょっと休憩しよう！', 'もう眠れそう！',
    '朝からずっと眠い！', 'もう寝られそう？', 'ひとまず休もう！', 'そろそろ起きよう！',
    'もう起きなきゃ！', 'とりあえず横になる！', '今日は何をしよう？', 'どれをやろう？',
    '今夜はどれをやろうかな？', 'なにをしよ？', 'なんかだるい！', 'まだ頑張れる！', 'やっと一息つける！',
    'この時間が好き。', 'こんな日もあっていいよね。', 'こんな日もあっていいよね？',
    'この時間が好き',
    '昼ごはんはうどんにしよう。',
    '今晩何作ろっかな？',
    '明日のお弁当はどうしよう？',
    '寒い。\nあったかいコーヒーでも飲もうかな。',
    '星が見える。きれい。',
    '雨上がりの空。きれいだな。',
    '雪、降るかなあ？',
    '雨が降ってる☔️！',
    '明日晴れるかな☀️。',
    '雨が降らないといいな？',
    '明日傘いるかな？',
    '雨が降りそうだから、傘を持っていこう。',
    '雨が降りそう。だから傘を持っていこう。',
    '寒いからあったかいコーヒーでも飲もうかな？',
    'お腹すいたから何か食べようかな？',
    '晴れてる！気持ちいい！',
    '桜、まだ咲いてるかな？',
    'そろそろ梅雨明けかな？',
    '雨の後の匂い、好き。',
    'ひとりの時間がやっぱり好き。',
    'もうこんな時間！？早いなぁ。',
    'お風呂上がりのアイス最高！',
    'わあ！きれい！',
])
def test_saved_question_and_its_punctuation_stay_together(tier, memo):
    note = saved_submitted_note(_request(memo, None, tier).source)
    assert note is not None
    assert note.body_blocks == tuple(memo.splitlines())
    assert note.piece_text == '\n\n'.join(memo.splitlines())


@pytest.mark.parametrize('memo', [
    'え、見本さんだけ？', '私だけが！', '私だけ？誰にも言わないで。', 'え、私だけ？父が入院した。',
    '三角晴代だけ？', '初めてできた！\n連絡はsample@example.invalid。', '初めてできた！共有しないで。',
    '友達のミカが初めてできた！', '初めてできたら！', '初めてできた！！！！！？？', '初めてできた！資料を。',
    '返事待ち。三角晴代と映画を見た。', '返事待ち。母が入院した。',
    '返事が来ない。だから。', '返事待ち。そわそわする。投稿しないで。',
    '不安。いや、見本さんが寂しいだけかも。', 'メールを送った。sample@example.invalid。',
    '返事がない。電話番号は090-0000-0000。', '会いたい。いや、名前だけかも。',
    'この時間が。',
    'この時間が好き。あれも好き。',
    '誰かとのこの時間が好き。',
    '寝る前のこの時間が好き。あれも好き。',
    '明日は何を。', '見本さんに何を着ていこうかな？', '何を着ようかな。三角晴代と会う。',
    'お腹すいた。何を。', '嬉しい。いや、友達が安心した。', '散歩しようかな。やっぱり。',
    '散歩に行こうかな。公開しないで。', '明日どうしよう。そっち。', 'どうしよう。弟が迷ってる。',
    '何を着て。', '見本さん何食べよ？', '三角晴代と何食べよ？', 'なに着よ。共有しないで。',
    '明日なに着ようかな。母が入院した。', '何しよっかな。まだ。', '何しよっかな。連絡先は sample@example.invalid。',
    '夕飯、何に。',
    '今日は雨。だから。',
    '雨が降りそう？だから傘を持っていこう。',
    '三角晴代が言ったから傘を持っていこう。',
    '夕飯、三角晴代に何作ろうかな？',
    '明日は見本さんに傘いるかな？',
    '桜ちゃん、まだ咲いてるかな？',
    'わあ！三角さん、きれい！',
    '雨が降ってる☔️！家族が入院した。',
    '今日も雨☔。連絡先は sample@example.invalid。',
    _RAIN + '誰にも言わないで。',
    _MENU + '投稿しないで。',
    _FLOWERS + '公開しないで。',
    _TIME + '共有しないで。',
    _WALK + '三角さんに連絡した。',
])
def test_daily_question_does_not_license_a_fragment_or_private_detail(memo):
    assert saved_submitted_note(_request(memo, None, 'free').source) is None


@pytest.mark.parametrize(('memo', 'changes'), [
    ('え、私だけ？', ['え、私だけ。']),
    ('初めてできた！', ['できた！']),
    ('初めてできなかった。', ['初めてできた。']),
    ('嬉しい。というより、安心した。', ['嬉しい。']),
    ('散歩しようかな。やっぱりやめた。', ['散歩しようかな。']),
    (_WAITS[0], ['返事が来た。そわそわする。']),
    (_WAITS[7], ['眠いだけかも。']),
    (_WAITS[9], ['返事が来た。うれしい。']),
    ('明日なに着ようかな？', ['明日何着ようかな？']),
    ('何しよっかな。', ['何しようかな。']),
    ('明日どこ行こ？', ['明日どこ行こ。']),
    ('何からやろう？', ['何からやろう。']),
    ('もう眠れそう！', ['もう眠れそう！！']),
    (_MENU, ['夕飯、カレーにしよう。']),
    (_RAIN, ['雨やむかな？']),
    ('雨が降りそうだから、傘を持っていこう。', ['雨が降りそう。傘を持っていこう。']),
    (_RAIN, ['雨やまないかな。']),
    (_WALK, ['朝から雨だから、散歩したかったな。']),
    (_WALK, ['朝から雨かあ。', '散歩した。']),
    (_WALK, [_WALK.splitlines()[0], _ACTION]),
    (_FLOWERS, ['桜が咲いた！🌸']),
    (_TIME, ['この時間が好き。']),
    ('この時間が好き。', [_TIME]),
    ('こんな日もあっていいよね？', ['こんな日もあっていいよね。']),
])
def test_resealed_piece_cannot_invent_an_answer_reason_or_action(memo, changes):
    _reject_resealed_edit(memo, _ACTION, changes)


@pytest.mark.parametrize(('tier', 'memo'), [
    # Even with a model configured, retain the exact text without a rewrite.
    *((tier, memo) for tier in ('free', 'plus', 'premium') for memo in ('え、私だけ？', '初めてできた！')),
    ('free', '明日なに着ようかな？'), ('plus', '明日は散歩しよっかな！'), ('premium', '何しよっかな。'),
    ('free', '今日は何食べようかな。'), ('plus', '明日の服、どうしよ。'), ('premium', '明日どこ行こ？'),
    ('free', '話せてよかった？'), ('plus', '話せてよかった？'), ('premium', '話せてよかった？'),
    ('free', _WAITS[0]), ('plus', _WAITS[3]), ('premium', _WAITS[7]),
    ('free', _WAITS[10]), ('plus', _WAITS[2]), ('premium', _WAITS[9]),
    ('free', '1時間待った。まだ返信がない'), ('plus', '返事が来た。うれしい。いや、安心した'),
    ('premium', '1時間待った\nまだ返信がない'), ('premium', '返事が来た\nうれしい\nいや、安心した'),
    ('plus', '返信が遅い　心配になる'), ('free', '返事が来なくて不安　何度もスマホを見てしまう'),
    ('free', '明日は何を着ようかな？'), ('plus', '今度はどこへ行こうかな。'),
    ('premium', '嬉しい。というより、安心した。'), ('free', '寂しい。いや、会いたいだけ。'),
    ('plus', '散歩しようかな。やっぱりやめた。'), ('premium', 'どうしよう。まだ迷ってる。'),
    ('free', _MENU), ('plus', _FLOWERS), ('premium', _WALK),
    ('free', 'どれから手をつけよう？'), ('plus', 'ちょっと休憩しよう！'), ('premium', '今日は何をしよう？'),
])
def test_save_and_reread_only_the_writers_question(saved_piece_visual_db, monkeypatch, consent, tier, memo):
    db = saved_piece_visual_db
    state = _saved(db, monkeypatch, tier, memo, _ACTION)
    consent(state['owner'])

    def no_model(*args, **kwargs):
        pytest.fail('A complete saved question must remain the writer’s own words')

    monkeypatch.setattr('piece_model_source.application_piece_model_source', no_model)
    monkeypatch.setattr('piece_model_source.call_piece_model_source', no_model)
    result = _finish_saved_request(db, monkeypatch, state, fixed_image_format=True, expected_piece_author_calls=0)
    assert result['original']['memo'] == memo and result['original']['memo_action'] == _ACTION
    assert result['detail']['visibility_scope'] == 'private'
    assert result['preview']['safety_state'] == result['detail']['content_status'] == 'ready'
    assert result['detail']['content_payload']['body_blocks'] == memo.splitlines()
    assert result['preview']['piece_text'] == result['detail']['piece_text'] == '\n\n'.join(memo.splitlines())
