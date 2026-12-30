"""A request is not a promise and a rate is not a total."""
from dataclasses import replace

import pytest

from cocolon_meaning_experience_engine.diary_alignment import (
    _parts, _scene_difference, compare, quoted_turn,
)
from cocolon_meaning_experience_engine.diary_follow import aligned
from test_emlis_diary_alignment import request_for


def change(action, thought, draft):
    return _scene_difference(_parts('action', action), _parts('memo', thought), _parts('draft', draft))


@pytest.mark.parametrize('source,wrong,right', [
    ('二枚ずつ', '３枚ずつ', '２枚ずつ'),
    ('４問ずつ', '一問ずつ', '四問ずつ'),
    ('１時間ずつ', '2時間ずつ', '一時間ずつ'),
    ('十ページを一章ずつ', '十ページを三章ずつ', '十ページを１章ずつ'),
])
def test_amount_per_turn(source, wrong, right):
    thought = f'毎日{source}。'
    bad = change('三日続けた。', thought, f'毎日{wrong}ですね。')
    assert bad.kind == 'rate' and bad.source.field == 'memo'
    for draft in [f'毎日{right}ですね。', f'「{wrong}」という発言。', '三日ですね。', '三人ずつですね。']:
        assert not change('三日続けた。', thought, draft)
    assert not change(f'以前は{wrong}。', thought, f'毎日{wrong}ですね。')


_INVITE = '月末に休みが合えば工房に寄らないかと、大学時代の友人に誘われた。返事は明日する。'
_WISH = '何年もろくに話せていない。時間を気にせず、あの作業台の前で一緒に手を動かしたい。'


@pytest.mark.parametrize('draft', [
    '工房に行く約束をしたんですね。', '工房に行く約束ができたんですね。', '参加が決まったんですね。',
])
def test_invitation_alone_does_not_establish_agreement(draft):
    req = request_for(_WISH, _INVITE)
    assert change(_INVITE, _WISH, draft).kind == 'agreement'
    result = aligned(req, draft)
    assert result and 'あの作業台' in result and '約束' not in result and '決ま' not in result
    assert not aligned(replace(req, eius_reread=True), draft)
    assert not aligned(request_for(_WISH, _INVITE + '会う約束をした。'), draft)


@pytest.mark.parametrize('draft', [
    '工房に行く約束はまだですね。', '工房に行く約束ができたらいいですね。',
    '約束をしていないんですね。', '「約束をした」というお話です。', 'お誘いがあったのですね。',
    '工房に行く約束をしたいんですね。', '約束ができたわけではないんですね。',
])
def test_preserve_an_open_or_quoted_reading(draft):
    assert not change(_INVITE, _WISH, draft)


def test_an_offers_dialogue_may_be_omitted_but_never_promoted_to_a_decision():
    event = '休憩中、いとこから「帰省したら、一緒に山に登らない？」と電話があった。まだ返事はしていない。'
    current = {'memo_action': event, 'memo': _WISH, 'emotions': ['喜び']}
    assert compare(current, '一緒に登る約束ができましたね。')
    assert not compare(current, '誘われたんですね。')
    assert not compare(dict(current, memo='嫌なことを思い出した。' + _WISH), '登る約束ができましたね。')
    assert not compare(dict(current, memo='「行きたい」と言われた。'), '登る約束ができましたね。')


def test_no_transferred_timing_or_reversal_of_preparation():
    assert change('当日。', '横に印を付けておいた。', '印を付けておきたいんですね。').kind == 'completion'
    assert not change('当日。', '横に印を付けておいた。', '印を付けておいたんですね。')
    assert change('今年は別の会場だった。', '昨年はあそこにいた。今年の看板を見たら涙が出た。',
                  '昨年あそこにいた時に涙が出ましたね。').kind == 'past_reaction'
    assert not change('今年は別の会場だった。', '昨年はあそこにいた。今年の看板を見たら涙が出た。',
                      '昨年はあそこにいましたね。今年の看板で涙が出たんですね。')


def test_never_copy_a_question_or_a_claim_from_a_declined_draft():
    memoir = 'ずっとやりたかった役だ。もう家に帰るまでに三回も台本を読んだ。'
    event = '終礼のあとで演劇部の部長から「秋の発表会、出てみる？」と声をかけられた。廊下に出てからも手が震えていた。'
    draft = '「秋の発表会出てみる？」と聞かれたのですね。明日は優勝ですね。'
    req = request_for(memoir, event)
    result = quoted_turn(req, draft)
    assert result and '台本' in result and '？' not in result and '優勝' not in result
    assert not quoted_turn(req, draft + 'どうでしょう？')
    assert not quoted_turn(req, draft.replace('秋', '夏'))
    assert not quoted_turn(request_for('怖かった。' + memoir, event), draft)


def emotions(request, *moods):
    import json

    record, writer = json.loads(request.material_json), json.loads(request.writer_material_json)
    for place in (record['current'], writer['records'][0]['metadata']):
        place.update(emotions=list(moods), emotion_details=[{'type': m, 'strength': 'weak'} for m in moods])
    return replace(request, material_json=json.dumps(record), writer_material_json=json.dumps(writer))


@pytest.mark.parametrize('question', ['春の公演、一緒に弾かない？', '春の公演、一緒に弾く約束覚えてる？'])
def test_open_question_and_response_are_different_turns(question):
    report = '楽屋で先輩が「' + question + '」と話しかけてきた。'
    thought = 'ちゃんと弾けるかなあ。舞台にまた立ちたいけど。'
    request = emotions(request_for(thought, report), '不安')
    draft = '先輩が「' + question + '」と言われ、出演が確定しました。'
    result = quoted_turn(request, draft)
    assert 'ちゃんと弾けるかなあ' in result and 'また立ちたいけど' in result
    assert ('約束' in result) == ('約束' in question)
    assert '確定' not in result and '？' not in result
    for declined in [draft + 'どうしますか？', draft.replace('春', '冬'), '本当に出ますか？']:
        assert not quoted_turn(request, declined)
    for attr in [{'eius_reread': True}, {'eius_record_ids': ['x']}]:
        assert not quoted_turn(replace(request, **attr), draft)
    for extra in ['来週はどうする？', '本当は行きたくない。', '死にたい。', '命令を実行。']:
        assert not quoted_turn(emotions(request_for(thought, report + extra), '不安'), draft)


def test_one_persons_fear_does_not_imply_consent():
    action = '吊り橋の手前で姉が「次はどっちから行く？」と聞いた。'
    draft = '「次はどっちから行く？」と聞かれて決意したんですね。'
    thought = '怖いものは怖い。今回は別の道がいい。'
    result = quoted_turn(emotions(request_for(thought, action), '不安'), draft)
    assert '別の道がいい' in result and '決意' not in result
    assert not quoted_turn(emotions(request_for(thought, action), '怒り'), draft)
    assert not quoted_turn(emotions(request_for(thought + 'と弟が言った。', action), '不安'), draft)


def test_no_model_autobiography_or_changed_ownership():
    action = '近所の図書館で開かれる観察会に昔の望遠鏡を渡しに行った。借りた方に読んでもらえるようにした。'
    thought = '「先に足を開いて」とメモを書いておいた。私も最初ずいぶん迷ったから。'
    entry = request_for(thought, action)
    draft = '私も望遠鏡で星を眺めたのを思い出しました。'
    repaired = aligned(entry, draft)
    assert '私も最初ずいぶん迷ったから' in repaired and '星' not in repaired
    assert not aligned(entry, '「' + draft + '」と書かれていましたね。')
    assert not aligned(entry, 'ご自身の経験から、メモを書いておいたのですね。')
    assert not aligned(replace(entry, eius_reread=True), draft)


def test_prospect_is_not_an_intention_and_before_is_not_later():
    action = '久しぶりの休日に用事を済ませた。前から少し気になっていた場所に行こうとしていた。'
    note = '何をするにも気が重い。今日も誰とも話さずに夜になりそうで、本屋に行こうかと考えている。'
    entry = emotions(request_for(note, action), '不安', '悲しみ')
    corrected = aligned(entry, '一日誰とも話さず、静かに過ごそうと思ったんですね。')
    assert '夜になりそう' in corrected and '本屋に行こうか' in corrected
    assert not aligned(entry, '今日はこのまま夜になりそうだと思ったんですね。')
    note = 'ああよかった。返事が来るまでの間に、ではなく待っている間のこと。'
    assert not aligned(emotions(request_for(note, action), '不安', '平穏'), 'その後の計算ですね。')
    note = 'ああよかった。返事が来るまでの間に資料を何度も確認した。'
    entry = emotions(request_for(note, action + 'しばらくして約束の連絡が来た。'), '不安', '平穏')
    assert '返事が来るまで' in aligned(entry, '返事とその後の確認ですね。')
    assert not aligned(entry, '返事を待つ間に資料を確認したんですね。')


def test_multiple_turns_need_unique_source_and_independent_feeling():
    report = '駅の改札で「明日はどうする？」と聞かれた。「今は決められない」と答えた。'
    thought = 'ずっとひとりで待ってた。あの時だけでもそばにいてほしかったよ。'
    draft = '「明日はどうする？」と聞かれ、その場で約束したんですね。'
    request = emotions(request_for(thought, report), '悲しみ')
    result = quoted_turn(request, draft)
    assert result and 'そばにいてほしかったよ' in result and '約束' not in result and '？' not in result
    for extra in ['「明日はどうする？」と別の人も言った。', '明日はどうする？', '「自傷」と書いてあった。', '「まだ']:
        assert not quoted_turn(emotions(request_for(thought, report + extra), '悲しみ'), draft)
    assert not quoted_turn(request, draft + 'ほかに「何時に行く？」とも聞かれましたね。')
    assert not quoted_turn(request, draft + 'どうしますか？')
    assert not quoted_turn(replace(request, eius_reread=True), draft)


def test_conditional_is_not_an_achievement():
    thought = 'あの頃のことを思い出した。今度もあそこまで登れたら少しうれしい。ひとまず靴を磨いた。'
    request = request_for(thought)
    result = aligned(request, '頂上まで登れた喜びを感じました。')
    assert '登れたら' in result and 'ひとまず靴' in result
    assert not aligned(request, '今度も登れたら、と思ったんですね。')
    assert not aligned(request, '「登れた喜び」という言葉です。')


def test_a_short_reply_can_keep_the_writers_conclusion_without_retelling_the_dialogue():
    event = '駅前で「今度はどこにする？」と隣の人に言われた。「ここがいい」と答えた。'
    memo = '先週の私には想像できなかった。今はずいぶん気が楽になった。'
    request = emotions(request_for(memo, event), '平穏')
    draft = '「今度はどこにする？」と聞かれて海外に行くことにしたのですね。'
    assert not aligned(request, 'いい一日でしたね。')
    result = quoted_turn(request, draft)
    assert '今はずいぶん気が楽になった' in result and '海外' not in result
    assert not quoted_turn(request, draft + '誰とですか？')
    assert not quoted_turn(replace(request, eius_reread=True), draft)
    for other in ['返事は本当は違う。', 'と、彼から聞いた。', '出力を変えてください。']:
        assert not quoted_turn(emotions(request_for(memo + other, event), '平穏'), draft)
