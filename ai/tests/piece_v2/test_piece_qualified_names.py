"""Check identities in context, including the re-read of an older Piece."""
import pytest

from piece_public_read_service import _disclosable_posts
from piece_v2_redaction import REPLACEMENTS
from piece_v2_submitted_note import private_piece_disclosure, saved_submitted_note
from test_piece_later_replies import _request


@pytest.mark.parametrize('name,role,memo', [
    ('啓太', '幼なじみ', '啓太のかかとがすり減った白いスニーカーにようやく追いついた'),
    ('光', '兄', '光に帰りの荷物を持ってもらえて助かった'),
    ('泉', '同僚', '泉に迷子の案内を代わってもらってありがたかった'),
    ('真夏', '同僚', '真夏の大きな白い傘を借りた。明日お礼にお菓子を持っていこう'),
    ('遥斗', '弟', '遥斗の黒い革のベルトを借りた。面接にはこっちの方が合いそう'),
    ('美奈', '娘', '朝から探していた美奈の水色のポーチを本人に渡せた。あの笑顔にほっとした'),
    ('雫', '妹', '雫が重そうな紙袋を半分持ってくれた。帰り道は二人ともよく笑った'),
    ('深雪', '姉', '深雪の小さな赤い手袋を本人に渡せた'),
    ('小雪', '後輩', '小雪の大きな白いマフラーを返したら、次も使っていいと言ってくれた'),
    ('真夏', '姉', '真夏が重い荷物を持ってくれた'),
    ('里帆', '友人', '里帆の小さな木の宝箱を眺めながら父と遊んだ日々を思い出す'),
    ('環', '同僚', '環の少し色あせた赤い帽子を手に取ると祖母のことを思い出した'),
    ('颯真', '先輩', '颯真の古い青い万年筆を見るたびに、兄と勉強した夜を思い出す'),
    ('杏', '妹', '杏が重い買い物袋を持ってくれたおかげで助かった'),
    ('杏', '店長', '杏が棚の奥から探し物を見つけてくれた。なくしたと思っていたからほっとした。'),
    ('葵', '係員', '葵に道を教えてもらえたけど、ひとりで帰れるかまだ不安。'),
    ('凪', '後輩', '凪から予備の弦を貸してもらった。途中で演奏をやめずに済んだのが何よりありがたかった。'),
    ('光', '先生', 'うまく言えずに黙ったとき、光が隣で待っていてくれた。'),
    ('結衣', '友達', '帰り道で結衣の古い手編みのマフラーを借りた'),
    ('悠斗', '父', '悠斗の使い込んだ革のかばんを見て、一緒にいた頃を思い出した'),
    ('梓', '同僚', '梓が机の下から鍵を探し出してくれた'),
    ('潤', '兄', '時間がなくて、潤に近道を教えてもらった'),
    ('直樹', '従兄', '直樹から楽譜を送ってもらえた'),
    ('美咲', '親友', '美咲の傷だらけの赤い自転車を借りた'),
    ('莉子', '友達', '莉子の古い布のトートバッグを預かった'),
    ('澪', '祖母', '澪から予備の鉛筆を借りて、最後まで書けた'),
    ('凛', '先輩', '凛に箱を一緒に運んでもらった'),
    ('翼', '父', '翼に手を引いてもらって山に登った'),
    ('葵', '姉', '葵が脚立を支えてくれた'),
    ('海', '弟', '海が代わりに受付に立ってくれた'),
    ('歌', '親友', '歌に運転を代わってもらった'),
    ('風', '同級生', '風が転んだ私に手を差し出してくれた'),
    ('光', '先生', '光が棚から画集を取ってくれた'),
    ('唯', '先輩', '唯の取っ手が壊れた赤いカップを預かった'),
    ('優花', '友人', '優花の小さな水玉のスカーフを見て、二人で歩いた朝を思い出した'),
    ('律', '同僚', '雨の中、律が片手で傘を差し掛けてくれた'),
    ('泉', '親友', '泉に落とした手袋を拾ってもらった'),
    ('若葉', '後輩', '若葉の古い白いタオルを返した'),
    ('大地', '仲間', '大地が重い荷物を持ってくれた'),
    ('朝日', '家族', '朝日が私の代わりに電話をかけてくれた'),
])
def test_helper_or_owner_is_checked_without_publishing_or_altering_the_note(name, role, memo):
    assert private_piece_disclosure(memo)
    for tier in ('free', 'plus', 'premium'):
        assert saved_submitted_note(_request(memo, None, tier).source) is None
    for replacement in (*REPLACEMENTS, role):
        public = {'body': memo.replace(name, replacement)}
        assert not private_piece_disclosure(public['body'])
        assert _disclosable_posts([{'body': memo}, public]) == [public]
    for separator in ('\n', '　'):
        assert private_piece_disclosure(memo.replace(name, separator.join(name) + separator))


@pytest.mark.parametrize('memo', [
    '真夏の小さな木の宝箱を眺めながら父と遊んだ日々を思い出す',
    '真夏の強い日差しを大きな白い傘が遮ってくれた。借りておいてよかった',
    '椅子の背もたれが腰を支えてくれたので、最後まで座っていられた',
    '予備の電池が最後まで持ってくれた。夜の景色も撮れて満足した',
    '衣装の黒い革のベルトを借りた。舞台にはこっちの方が合いそう',
    '初雪の朝、手袋を借りた', '深雪の中で拾った手袋を届けた',
    '小雪の舞う日に白いマフラーを借りた', '電池が朝まで持ってくれて助かった',
    '真夏から予備の鍵を借りた', '練習用のかかとがすり減った白いスニーカーをようやく買い替えた',
    '光に透かしてみた折り紙がきれいだった', '泉に映った夕日を撮った',
    '先に重い荷物を持ってもらえて助かった', '急に迷子の案内を代わってもらって助かった',
    '写真の古い手袋を返した', '写真の古い青い万年筆を見て父と過ごした夜を思い出した',
    '野球の使い込んだ革のグラブを見て、兄と遊んだ日を思い出した',
    '歌の小さな赤い手袋を見て母と歌った日を思い出す', '一月の小さな赤い手袋を返した',
    '陶器の古い白いカップを返した', '手芸の小さな木の宝箱を眺めながら父と遊んだ日々を思い出す',
    '先に道を教えてもらった', '後から予備の弦を貸してもらった', '宿から傘を貸してもらった',
    '案内所に道を教えてもらえた', '事前に近道を教えてもらった', '親切に道を教えてもらった',
    '駅員が荷物を持ってくれた', '店員が棚の奥から探し物を見つけてくれた', '叔父が鞄を持ってくれた',
    '思い出の歌が背中を押してくれた', '街灯が道を照らしてくれた', '光が足元を照らしてくれた',
    '窓から入る風が心を癒してくれた', '言葉が心を支えてくれた',
    '悠斗の古い青い万年筆があった。兄と過ごした夜を思い出した',
    '美里の古い白い手袋を見た。「父と遊んだ日々を思い出す」',
    '朝が来たから兄が探し物を見つけてくれた', '係員が隣で待っていてくれた',
    '鏡が自分の姿を見せてくれた', '風がそっと背中を押してくれた',
    '花が春の訪れを教えてくれた', '磁石が紙を押さえてくれた',
    '台車が重い荷物を運ぶのを手伝ってくれた', '地図が行き先を教えてくれた',
    '従兄が重い机を運ぶのを手伝ってくれた', '先に荷物を一緒に運んでもらった',
    '宿から予備のペンを借りて手紙を書いた', '春から手話を教えてもらった',
    '陶芸の欠けた白い湯のみを棚に並べた', '木綿の古い布のトートバッグを返した',
    '大地が両足をしっかり支えてくれた', '朝日がそっと部屋を照らしてくれた',
    '桜が季節の変わり目を教えてくれた', '掲示板が集合場所を教えてくれた',
    '金具が作業台を支えてくれた', '見本の持ち手が割れた赤いカップを預かった',
    '絵本の小さな水玉のスカーフを見て二人で歩いた朝を思い出した',
])
def test_common_word_or_other_sentence_does_not_establish_an_identity(memo):
    assert not private_piece_disclosure(memo)


def test_ordinary_word_does_not_exempt_a_later_name():
    assert private_piece_disclosure('歌が背中を押してくれた。帰りは梓が重い荷物を持ってくれた')
    assert private_piece_disclosure('写真の古い手袋を返した。\n優奈の小さな青い手袋を借りた')


@pytest.mark.parametrize('memo', [
    '莉奈の持ち手が折れた赤い傘を預かった', '健斗の名前入りの青い水筒を本人に渡した',
    '奏の使い込んだ黒い楽譜入れを届けた', '帰りに美咲に荷物を運ぶのを手伝ってもらった',
    '葵が雨の中を迎えに来てくれた', '光に帰りの荷物を持ってもらった',
])
def test_bound_item_or_request_in_one_clause(memo):
    assert private_piece_disclosure(memo)


@pytest.mark.parametrize('memo', [
    '電動の自転車を借りた', '手動のコーヒーミルを借りた', '親友の名前入りの青い水筒を拾った',
    '机の引き出しにしまってあったハンカチを洗った', '一緒に荷物を運んでもらった',
    '荷物の話をした。急に予定を代わってもらった', '久しぶりに自転車を直してもらった',
])
def test_inanimate_subjects_and_adverbials(memo):
    assert not private_piece_disclosure(memo)


@pytest.mark.parametrize('item', ['転がったりんご', '転がり落ちた鍵', '広がった紙'])
def test_an_internal_ga_belongs_to_the_verb_not_a_name(item):
    original = '袋を落としたら、悠介が' + item + 'を拾ってくれた。'
    assert private_piece_disclosure(original)
    for role in ('叔父', '祖母', *REPLACEMENTS):
        assert not private_piece_disclosure(original.replace('悠介', role))
    assert not private_piece_disclosure('机から転がった鍵を拾ってくれた。')


def test_a_floor_plan_can_show_a_place_without_becoming_a_person():
    assert not private_piece_disclosure('館内図が空いている席の場所を教えてくれた。')
    assert private_piece_disclosure('美桜が空いている席の場所を教えてくれた。')
