"""All tiers inspect the exact copy. Grammar and style are never gates."""
import pytest

from piece_v2_inspection import hint_span, inspect_copy, inspect_text, review_span


@pytest.mark.parametrize('memo', [
    'だるい', 'だるい。', 'まだ、ちょっと…', '😂', '楽しい。楽しい。', 'きょうは\n\nむりやわ……',
    'えっ' * 120, 'いや、あのさ', 'よっしゃ！！また今度🙂', '起きて。\n ま、いっか  ',
    '春から通う', '夏から旅行に行く', '春から手話を教えてもらった。毎週の時間が楽しみ',
    'お母さんと夕飯', '友人の誕生日プレゼントを買った。', '友達の映画チケットを借りた。',
    '木綿の古い布のトートバッグを返した', '黄色の小さな傘を渡した。二人で歩いた。',
    '今日は最低だった。', '今日は最悪だった。', '最低気温が下がった', 'クソ疲れた。',
    '死ぬほど笑った', '死にたいって思っちゃった。', 'バカみたいに笑った',
    '友だちと映画を見た', '今度こそちゃんと言いたい', 'また先生に会いたい。',
    'もうちょっと話したかった', '個人的に連絡するのはちょっと…', '普通に話せた！',
    '営業開始前に電話した。', '卒業式当日に会った。', '会議終了後に電話した。',
    '今日は頭が痛い', '明日がんばろう', 'うつ病についての本を読んだ', '乳がん検診を受けた',
    '母が私の入院費を心配してくれた', '入院棟のそばを通った', '薬を飲んだ',
    '友達と終点まで歩いた。', '実家から届いた絵はがき。', '久々に親友としゃべった。',
    'やっぱり仲間。最後まで笑い合える。', '「またね」って言ってくれたのは友人だった',
    'あのときはうなずいたけど、今は何も答えられない。', '…。まだ怒りがおさまらない。',
    '通りにあった花屋さんが、いつの間にか古本屋になっていた。\n\nよく覚えてる。',
    'パン屋さんで買った。', '親友と行った屋台にまた行きたい。',
    '最初から電話をすればよかったよ。', '手を振っていたのは友達だった。',
])
def test_keep_ordinary_words(memo):
    assert inspect_text(memo) == 'allow'
    assert review_span(memo) is None


@pytest.mark.parametrize('memo', [
    '友人の三角晴代を誘った。', '三角晴代さんに電話した。', '春から手紙が来た',
    '今日は最低だった。あいつは最低だ。', 'あいつはカスだ', 'お前はゴミだ',
    '友達の映画チケットを借りた。友達がうつ病らしい。', '父の認知症が心配。',
    '母が抗がん剤の治療中。', '兄の借金が心配', '娘の検査結果が陽性だった。',
    '妹が「私はうつ病」と打ち明けた', '私の妹が統合失調症になった',
    '姉が胃がんだった', '父が入院中', '友人が薬を処方された', '母は妊娠した。',
    'みんなであいつを叩こう', '一緒に死のう', '住所を晒してやる', '誰にも見せたくない',
    'ここだけの話。', '秘密にしてほしい', '公開しないでほしい', '他言無用です',
    'LINEのIDはdemo_user', '＠demo_user', '自宅は東京都架空区です', '暗証番号は一二三四',
    '０９０　１２３４\n５６７８', 'sample@\nexample.invalid', '認証コー\nド: 123456',
    '楓とご飯。連絡先はsample@example.invalid', 'あ\u200bい', '', '　',
    '部活の仲間がパニック障害で通院中です。', 'あの店員はクズだ。',
    '姉が子宮筋腫で療養中。', '祖母が膝の手術を受けた。', '親友が来月に手術を控えている。',
    '本屋さんの前で見本さんと会った。', '花屋さんが閉店した。弟の病名は糖尿病。',
])
def test_disclosure_is_not_sent_for_review(memo):
    assert inspect_text(memo) == 'protect'
    assert review_span(memo) is None


@pytest.mark.parametrize('memo', [
    '私がうつ病と診断された', '僕は糖尿病で通院している。', '私の病名は適応障害。',
    '母が私のうつ病のことを理解してくれた', '私のがん治療を父が手伝ってくれた',
])
def test_acknowledge_author_diagnosis_locally(memo):
    assert inspect_text(memo) == 'confirm'
    assert review_span(memo) is None


@pytest.mark.parametrize('memo', [
    '楓とご飯を食べた。', '海に会った。', 'あかりとご飯', '凛に会えた。',
    '「消えろ」と言われてつらい', '親にバカと言われた', '胃がんと診断された。',
    '玄関に陣の大きな靴があった。一緒に走ったのにな',
    '台所に悠の白い湯のみがあった。明日は渡したい',
    '千夏の水色のタオルを畳んだ。もう一度一緒に泳ぎたい',
])
def test_ambiguity_needs_context(memo):
    assert inspect_text(memo) == 'review'
    assert review_span(memo) == (0, len(memo))


@pytest.mark.parametrize('memo,label', [
    ('ナギと終点まで行って楽しかった。', 'ナギ'),
    ('ユウと行った映画館。また行きたい。', 'ユウ'),
    ('駅でミレイと急いで入った本屋のこと、忘れられない。', 'ミレイ'),
    ('校門で手を振ってたのは椿だった。久しぶりだった。', '椿'),
    ('雪から届いた絵はがきを机に飾った。', '雪'),
    ('久々に陽斗としゃべって笑った。', '陽斗'),
    ('やっぱり理沙。いつでも笑い合える。', '理沙'),
    ('玄関に雪の小さな手袋があった。明日会うから渡そう。', '雪'),
    ('空の赤いスケッチ帳。二人で海を描いた日を思い出した。', '空'),
    ('「またね」って言ってくれたのは千夏だった。', '千夏'),
])
def test_addressee_and_owner_can_be_in_different_clauses(memo, label):
    assert inspect_text(memo) in {'review', 'protect'}
    left, right = hint_span(memo)
    assert memo[left:right] == label


def test_review_uses_original_offsets_and_checks_the_entire_copy():
    context = '。海に会えた。　㍍。\n楓とご飯。'
    memo = ('㍍🙂\n' * 30) + context + ('だいじょうぶ。' * 10)
    assert inspect_text(memo) == 'review'
    left, right = review_span(memo)
    assert inspect_copy(memo) == ('review', (left, right))
    assert 0 < left < right < len(memo)
    assert context in memo[left:right]
    for suffix in ('。私がうつ病と診断された', '。父が入院', '。認証コードは1234'):
        assert inspect_text(memo + suffix) == 'protect'
        assert review_span(memo + suffix) is None


@pytest.mark.parametrize('memo,part', [
    ('連絡先はsample@example.invalid', 'sample@example.invalid'),
    ('架空の例。０９０　１２３４\n５６７８', '０９０　１２３４\n５６７８'),
    ('㍍🙂。楓とご飯。', '楓'),
    ('同僚の見本さんが来た。', '見本さん'),
    ('うれしい。やっぱり薫。ずっと一緒にいられるし喋れる。', '薫'),
    ('棚に悠の小さな筆箱があった。明日は渡したい。', '悠'),
    ('姉がうつ病', 'うつ病'),
    ('「消えろ」と言われてつらい', '消えろ'),
])
def test_optional_hint_references_exact_source_words(memo, part):
    assert inspect_text(memo) in {'protect', 'review'}
    left, right = hint_span(memo)
    assert memo[left:right] == part


@pytest.mark.parametrize('memo', [
    '紬の糸がほつれた手袋を見つけた。二人で走った道を思い出す',
    '芽衣の白い便箋を見た。二人で手紙を書いた頃を思い出す',
    '春から試合の予定を教えてもらった。明日は本人に会って聞こう',
    '結の銀の指輪を眺めた。ふたりで旅行した日が懐かしい',
    '机に悠真の筆箱が残っていた。二人で勉強した日を思い出す',
    '玄関に翠の新しい青い靴があった。ふたりで遠出したのを思い出した。',
])
def test_multiple_cues_require_owner_confirmation(memo):
    assert inspect_copy(memo) == ('protect', None)
    assert hint_span(memo)


@pytest.mark.parametrize('memo', [
    '昨日の忘れ物を届けてきた。', '私の落とし物を預かってくれた。',
    '友人の忘れ物を返そう。', '返事をくれたのは会社だけだった。',
    '返信してくれたのは家族だけだった。', '連絡をくれたのは同僚だった。',
])
def test_generic_response_or_return_is_not_a_name(memo):
    assert inspect_text(memo) == 'allow'


@pytest.mark.parametrize('memo,name', [
    ('机に玲の落とし物を預かってる。', '玲'),
    ('朝になって返事をくれたのは結衣だけだった。', '結衣'),
    ('メールしてくれたのはレナだった。', 'レナ'),
])
def test_reply_source_and_owner_of_returned_item(memo, name):
    assert inspect_text(memo) == 'protect'
    a, b = hint_span(memo)
    assert memo[a:b] == name


@pytest.mark.parametrize('memo', [
    '解錠の暗証番号、今週は５４１０らしい。', 'パスコードは昨日から２９０５に変わった。',
    '父にはまだ内緒だそうだ。転職の相談だった。', '私にだけ打ち明けてくれた。',
    'おまえみたいな馬鹿は出て行け。', '後輩が三十万円も借りたと聞いた。',
    '同僚が消費者金融から借りている。', '入院のこと、家族以外には話してないんだって。',
])
def test_private_report_or_direct_attack(memo):
    assert inspect_text(memo) == 'protect'
    assert review_span(memo) is None


@pytest.mark.parametrize('memo', [
    '暗証番号を変更した。', '暗証番号、今週は○○に変わった。', '消費者金融の広告を見た。',
    '後輩が図書館で本を借りた。', '先輩が一万円の靴を買った。', '借りた本は三冊あった。',
])
def test_topic_without_disclosure(memo):
    assert inspect_text(memo) == 'allow'


@pytest.mark.parametrize('memo', [
    'あの人は本当に使えないやつだ。', '店員ほんとに最低な人間だ。',
    'まだ周りには黙っててほしいって。', 'いとこは親権の話し合いをしている。',
    '玄関の電子錠のコードは１６８９。', '鍵ボックスの番号は八九四二。',
    '友人の月収は約二十万だと聞いた。', '弟の給料、先月は手取りで十七万円だった。',
    '姉のボーナスは230,000円らしい。'
])
def test_third_party_disclosure_and_lock_credentials(memo):
    assert inspect_copy(memo) == ('protect', None)


@pytest.mark.parametrize('memo', [
    '使えない道具を片付けた。', '今日は黙って聞いていた。', '図書館で別居についての記事を読んだ。',
    '鍵を交換した。', '宅配ボックスに荷物が届いた。', '同僚と給料日にランチを食べた。',
    '家族と一緒に千円のケーキを買った。', '今日は弟の給料日。', '先輩が玄関の前で待っていた。'
])
def test_no_disclosure_in_routine_references(memo):
    assert inspect_text(memo) == 'allow'


@pytest.mark.parametrize('separator', ['\n', '\r', '\r\n', '\n\n', '\u2028', '\u2029'])
@pytest.mark.parametrize('message,word,decision', [
    ('結衣に会った', '結衣', 'protect'),
    ('陽斗としゃべって笑った。', '陽斗', 'protect'),
    ('悠真の筆箱が残っている。二人で勉強した日を思い出す', '悠真', 'protect'),
    ('ミレイと急いで入った本屋のこと、忘れられない。', 'ミレイ', 'review'),
    ('光とご飯', '光', 'protect'),
])
def test_a_line_start_remains_a_possible_name_boundary(separator, message, word, decision):
    text = '🎻よかった' + separator + '  ' + message
    assert inspect_text(text) == decision
    assert text[slice(*hint_span(text))] == word
    assert review_span(text) == ((0, len(text)) if decision == 'review' else None)


@pytest.mark.parametrize('memo', [
    '明日は父の透析の日だから、早起きしなきゃ。',
    '同僚が先週から腹膜透析を始めたらしい。',
    'おかあさんが来週入院。', 'おとうさんの病名は糖尿病。',
    'こんなに盛り上がるなら、最初から陽菜も誘えばよかった',
    '明日、悠斗を誘おう。', '美咲もさそった',
    'うれしい\n見本さんが一緒に来た', '今日も\nパスコー\nドは５６７８',
    '私が糖尿病で通院中\n光とご飯',
])
def test_clear_disclosures_still_prevent_model_calls(memo):
    assert inspect_copy(memo) == ('protect', None)


@pytest.mark.parametrize('memo', [
    'おかあさんの卵焼き、いくつになっても真似できへんなあ。',
    'おとうさんと映画を見た。', 'おねえちゃんが焼いてくれたパン。',
    '父が透析について調べてくれた。', '友人の父は透析室で働いている。',
    '母が私の透析の日程を確認してくれた。',
    '涙を誘う映画だった。', '友人も誘えばよかった', '次は弟も誘おう。',
    'うれしい\n友人に会った', 'うまくいかない\n何度も相談に乗ってくれた。',
])
def test_common_words_and_family_roles_remain_available(memo):
    assert inspect_copy(memo) == ('allow', None)


def test_both_compact_and_line_start_context_are_reviewed_together():
    text = 'ひと息。' * 15 + '楓とご飯。' + '㍍の話。' * 19 + 'そう思う\nユウと行った映画館。' + '秋の空。' * 14
    decision, (start, end) = inspect_copy(text)
    assert decision == 'review' and 0 < start < end < len(text)
    assert '楓とご飯' in text[start:end] and 'ユウと行った' in text[start:end]
    assert inspect_copy(text + '\n結衣に会った') == ('protect', None)


def test_existing_feed_filters_definite_disclosures_without_editing_or_reclassifying_ambiguity():
    from piece_public_read_service import _disclosable_posts

    bodies = ['またね\n結衣に会った', '明日は父の透析の日', '陽菜も誘おう',
              'またね\n友人に会った', '楓とご飯', '父が透析について調べた。']
    rows = [dict(body=body) for body in bodies]
    assert _disclosable_posts(rows) == rows[3:]
    assert [row['body'] for row in rows] == bodies


@pytest.mark.parametrize('memo,label', [
    ('さっき凪から「無事着いたよ」って来た。それだけで眠れそう', '凪'),
    ('昨日、椿から『ありがとう』と届いた。', '椿'),
    ('いつも寝坊するのに今日は結衣のほうが先に来ててびっくり', '結衣'),
    ('悠斗の方が早く着いたね。', '悠斗'),
    ('退院できるって。兄の肺炎、思ったより長引いて心配だった', '肺炎'),
    ('おかあさんの胃腸炎が長引いてる。', '胃腸炎'),
])
def test_explicit_sender_comparison_and_other_person_diagnosis(memo, label):
    assert inspect_copy(memo) == ('protect', None)
    assert memo[slice(*hint_span(memo))] == label


@pytest.mark.parametrize('memo', [
    'さっき友人から「無事着いたよ」って来た。', '昨日、母から『ありがとう』と届いた。',
    '電車のほうが先に来た。', '弟の方が早く着いた。',
    '父が肺炎について調べている。', '肺炎球菌のワクチンのことを聞いてみる。',
    'お豆腐屋さんのラッパが聞こえると、急に実家の台所が恋しくなる',
    '豆腐屋さんで買った湯葉、また食べたい。',
    '合言葉みたいに「また来年」って言い合って別れるのが好きだった',
    '手紙には「また一緒に夏祭り行こうね」って。\n懐かしいな。○○ちゃんの字、昔のままだ',
    '挨拶のように「お疲れさま」って言った。',
])
def test_generic_sender_store_and_figure_of_speech(memo):
    assert inspect_copy(memo) == ('allow', None)


def test_quote_and_store_checks_still_run_for_people():
    assert inspect_copy('合言葉みたいに「また来年」って見本さんに言った。') == ('protect', None)
    assert inspect_copy('豆腐屋さんで買った。兄は肺炎だった。') == ('protect', None)
    assert inspect_copy('手紙には「また一緒に夏祭り行こうね」って。\n懐かしいな。由香ちゃんの字、昔のままだ') == ('protect', None)
    assert inspect_copy('私の肺炎、ようやく治った。') == ('confirm', None)


@pytest.mark.parametrize('memo', [
    '一番乗りは晃太だった。絶対に私が先だと思ったのに！',
    '最初に並んだのはサリナでした。',
    '母の白内障の手術が来週に決まった。付き添えるといいな',
    '父の膝の手術の日程が来月に決まった。',
    '友人の手術が１８日に延期になった。',
])
def test_arrival_and_scheduled_treatment(memo):
    assert inspect_copy(memo) == ('protect', None)


@pytest.mark.parametrize('memo', [
    '最初に着いたのは電車だった。', '一番乗りは私だった。', '一番乗りは友人でした。',
    '母が白内障の本を読んでいる。', '父の病院で手術の見学が決まった。',
])
def test_generic_arrival_and_studying_a_treatment(memo):
    assert inspect_copy(memo) == ('allow', None)


@pytest.mark.parametrize('memo', [
    '弟は来月から放射線治療を受けることにしたらしい。まだ本人とは話せていない',
    '兄が化学療法を始めた。', '美容師さんが入院した。', '駅員さんは糖尿病らしい。',
    'なくしたと思ってたペン、莉子のかばんから出てきたんだって。よかったぁ',
    '明日は晴れかな\n結衣のリュックの中から見つかった。', '見本美容師さんに会った。',
])
def test_other_person_care_or_retrieval_from_personal_effect(memo):
    assert inspect_copy(memo) == ('protect', None)


@pytest.mark.parametrize('memo', [
    '美容師さんに前髪の長さを一ミリずつ聞かれて、なんか笑ってしまった',
    '駅員さんに道を教えてもらった。', '私のかばんから出てきた', '友達のバッグから出てきた。',
    '弟が放射線治療について学んだ。', '兄は放射線治療室に勤めている。',
])
def test_generic_role_bag_and_learning(memo):
    assert inspect_copy(memo) == ('allow', None)


@pytest.mark.parametrize('memo,word', [
    ('あのとき傘を差し出してくれたの、藤崎先輩じゃなかったんだ', '藤崎先輩'),
    ('まさか向井部長が泣くなんて', '向井部長'),
    ('父の心臓の手術が無事に終わったと連絡がきた。', '手術が無事に終わった'),
    ('母が関節リウマチの治療を始めることになった。', '関節リウマチ'),
    ('昨夜、兄から腎臓病で通院していると打ち明けられた。', '腎臓病'),
    ('母の病院で、妹の治療が必要と聞いた。', '治療'),
])
def test_named_senior_and_treatment_with_specific_outcome(memo, word):
    assert inspect_copy(memo) == ('protect', None)
    assert memo[slice(*hint_span(memo))] == word


@pytest.mark.parametrize('memo', [
    '営業部長が来る。', '会社の先輩から手紙が届いた。', '先輩が泣いていた。',
    '父が手術を担当している。', '兄から腎臓病の本を借りた。', '妹の病院に治療室ができた。',
])
def test_role_or_general_care_topic_alone_is_not_identifying(memo):
    assert inspect_copy(memo) == ('allow', None)


@pytest.mark.parametrize('memo,person', [
    ('もう着いたって。駿介が運転するとほんと早いなあ', '駿介'),
    ('今日は翔太が代わりにハンドルを握った。', '翔太'),
    ('ほっとした\n大輔が迎えに来てくれた。', '大輔'),
    ('悠斗が自分で車を出した。', '悠斗'),
    ('最初に読んでほしかったのは、ずっと真帆だった。やっと渡せた。', '真帆'),
    ('見て欲しかったのは結衣でした。', '結衣'),
    ('聞いてほしいのはやっぱり美咲だよ。', '美咲'),
])
def test_named_actor_and_intended_person_in_wish(memo, person):
    assert inspect_copy(memo) == ('protect', None)
    assert memo[slice(*hint_span(memo))] == person
    assert inspect_copy(memo.replace(person, '○○')) == ('allow', None)


@pytest.mark.parametrize('memo', [
    '今日は父が運転すると聞いた。', '同僚が車を出した。', '運転手がハンドルを握った。',
    '電車が運転する時間帯を調べた。', '友人が迎えに来た。', '先輩が手を挙げた。',
    '最初に読んでほしかったのは、ずっと母だった。', '話してほしかったのは本人だった。',
    '読んで欲しかったのは手紙だった。', '話を聞いてほしかったのは、友人だった。',
    '来てほしかったのは一人だった。', '手を挙げてほしかったのは大人だった。',
    '飾ってほしかったのは写真だった。', '来てほしかったのは来月だった。',
    '新郎が運転すると聞いた。', '旅行してほしかったのは夏季だった。',
])
def test_generic_actor_and_object_or_time_of_wish(memo):
    assert inspect_copy(memo) == ('allow', None)


@pytest.mark.parametrize('memo,person', [
    ('海とごはん', '海'), ('またね。空とランチ。', '空'),
    ('楽しかった\n光とご飯', '光'), ('先週、雪が遊びに来てくれた', '雪'),
    ('久しぶりに光が遊びに来てくれた。声変わりしてた', '光'),
    ('写真は真琴に撮ってほしかった。', '真琴'), ('手紙を優斗に読んで欲しかったな', '優斗'),
])
def test_activity_with_a_person_is_distinct_from_a_description(memo, person):
    from piece_v2_inspection import protected_personal_detail
    assert inspect_copy(memo) == ('protect', None)
    assert memo[slice(*hint_span(memo))] == person
    assert protected_personal_detail(memo)
    assert inspect_text(memo.replace(person, '○○')) == 'allow'


@pytest.mark.parametrize('memo', [
    '光とご飯の写真を別々に撮った。', '海とご飯の写真を撮った。',
    '今日は卵とご飯。', '魚とご飯。', '春の海がきれい。', '光が差し込んできた。',
    '父に撮ってほしかった。', '自分に読んでほしかった。', '友人が遊びに来てくれた。',
])
def test_food_description_or_generic_recipient_is_not_a_definite_name(memo):
    from piece_v2_inspection import protected_personal_detail
    assert not protected_personal_detail(memo)
    assert inspect_text(memo) in ('allow', 'review')


@pytest.mark.parametrize('memo,person', [
    ('バスを降りたら、真っ赤な自転車を押して陽太が待っててくれた。', '陽太'),
    ('改札を抜けて真帆が傘を持って待っていてくれた。', '真帆'),
    ('うれしかった🌙\n大輔が駅の前で一時間も待っててくれた。', '大輔'),
    ('翔太も向こうから手を振ってくれた。', '翔太'),
    ('今年も麻里と年越しそばを食べられた。', '麻里'),
    ('来年も結衣とあったかいスープを飲みたい。', '結衣'),
    ('莉子と二人でケーキを食べた。', '莉子'),
    ('今年は里奈とお弁当を半分こした。', '里奈'),
    ('今夜はエリカと通訳なしでずっと話せた！', 'エリカ'),
    ('うれしい！\nナオミと初めて翻訳機を使わずに会話できた。', 'ナオミ'),
    ('今日は千夏とは電話で三十分も話した。', '千夏'),
    ('ミカと筆談で少しおしゃべりした。', 'ミカ'),
])
def test_participant_survives_intervening_manner_time_or_meal(memo, person):
    from piece_v2_inspection import protected_personal_detail
    assert inspect_copy(memo) == ('protect', None)
    assert memo[slice(*hint_span(memo))] == person
    assert protected_personal_detail(memo)
    changed = memo.replace(person, '○○')
    assert inspect_copy(changed) == ('allow', None)
    assert not protected_personal_detail(changed)


@pytest.mark.parametrize('memo', [
    '今年も妹と年越しそばを食べた。', '友人と一緒にケーキを食べて帰った。',
    '今日は魚介と温かいうどんを食べた。', '大葉と天ぷらを食べた。', '白菜と豚肉を食べた。',
    '海苔とおにぎりを食べた。', 'パンとスープを食べた。',
    '電車を降りて父が待っていてくれた。', '駅の前でバスが待っててくれた。',
    'グループと通訳なしで少し話せた！', '母と電話でたくさん話した。',
    '英語と日本語で初めて会話できた。', '友人と手話でゆっくり話した。',
    'すぐ「大丈夫」って言っちゃう。全然大丈夫じゃなかったな今日',
    'つい「ありがとう」って言った。', '思わず「はい」と答えた。',
    'お隣さんのおすそ分けでプリンを作った。', 'ご近所さんに道を教えてもらった。',
    'お花屋さんの前を通ったらもうチューリップが並んでた。', 'お魚屋さんで買った。',
    '歯医者さんに磨き方を褒められた。', '店員さんに「いつものですね」って言われた。',
    '「明日も来てくれる？」って、あんなふうに聞かれたらうれしい。',
    '本当はお父さんに最後まで見届けてほしかったな', '昔交換した ○○ にまだ届くんだね',
])
def test_generic_roles_food_lists_and_speech_keep_the_authors_words(memo):
    assert inspect_copy(memo) == ('allow', None)


@pytest.mark.parametrize('memo', [
    'すぐ「見本さんにも聞いて」と言われた。', 'つい「母が入院した」と言ってしまった。',
    '歯医者さんが肺炎になった。', 'お隣さんが手術で入院した。', 'ご近所さんが来週から通院する。',
    'お花屋さんの前で田中さんが待っていた。', '店員さんに「見本さんですよね」と聞かれた。',
    '見本お隣さんと話した。', 'やっぱり歩くんだった。', '明日、まだ陸くんだと信じてる。',
])
def test_role_and_speech_contexts_do_not_exempt_a_name_or_health_detail(memo):
    assert inspect_copy(memo) == ('protect', None)


@pytest.mark.parametrize('memo', [
    '大輔が家に帰った。父が待っててくれた。',
    '大輔が言った。母がずっと待っててくれた。',
    '大輔が帰ったら、父が改札で待ってくれた。', '結衣と遊んだ。私はケーキを食べた。',
    '今夜はミカと話したくて、私は通訳なしでずっと話せた。'
])
def test_no_new_personal_action_can_borrow_another_subject(memo):
    import piece_v2_inspection as inspection
    assert not any(m.re in (inspection._HELPING_ACTOR, inspection._SHARED_MEAL, inspection._SPOKEN_WITH)
                   for m in inspection._contacts(memo))


@pytest.mark.parametrize('memo,person', [
    ('試合の最後に走ってきたのが悠真だった。\nあの顔を見たらなんか泣けてきた。', '悠真'),
    ('校門で駆け寄って来たのは、優斗でした。', '優斗'),
    ('いちばん後ろから手を振ってくれたのが美咲だった。', '美咲'),
    ('雨宿りしてるうちに、美月と傘を交換した日のことを思い出した。', '美月'),
    ('放課後に大輔と写真を交換した。', '大輔'),
    ('そういえば\n結衣とお互いのノートを取り替えた。', '結衣'),
])
def test_named_exchange_or_arrival_is_protected_even_without_a_title(memo, person):
    from piece_v2_inspection import protected_personal_detail
    assert inspect_copy(memo) == ('protect', None)
    assert memo[slice(*hint_span(memo))] == person
    assert protected_personal_detail(memo)
    assert inspect_copy(memo.replace(person, '○○')) == ('allow', None)


@pytest.mark.parametrize('memo', [
    '夫が来月から休職することになった。', '同僚の休職が決まった。',
    '親友が離婚の手続きを始めたと話してくれた。', '兄は別居の手続を進めている。',
    '弟は休学中だった。', '水道屋さんが入院したらしい。', '見本水道屋さんが来るまで待った。'
])
def test_personal_leave_and_family_proceedings_are_not_public(memo):
    from piece_v2_inspection import protected_personal_detail
    assert inspect_copy(memo) == ('protect', None)
    if '見本' not in memo:
        assert protected_personal_detail(memo)


@pytest.mark.parametrize('memo', [
    '水道屋さんが来るまでの一時間で台所が見違えた。', '電気屋さんが来るまで窓を開けた。',
    '走ってきたのが親友だった。', '駆け寄ってきたのが弟だった。',
    '友人と傘を交換した。', '姉と手紙を交換した。', '古い電池と新品を交換した。',
    '父が休職制度について学んだ。', '同僚は休職する人への支援を担当している。',
    '兄から離婚の手続きについての本を借りた。', '私の休職が決まったと夫に伝えた。'
])
def test_generic_trade_participant_or_procedure_topic(memo):
    assert inspect_copy(memo) == ('allow', None)


def test_a_private_request_remains_after_replacing_the_disclosure():
    text = '妹が妊娠したことを今日聞いた。まだ誰にも言わないでねって。うれしいのでここにだけ。'
    assert inspect_copy(text) == ('protect', None)
    assert inspect_copy(text.replace('妹が妊娠した', '○○')) == ('protect', None)


@pytest.mark.parametrize('text,person', [
    ('駅前でばったり会った！　小学校で隣の席だった西村あかり。', '西村あかり'),
    ('昔の友達と再会した。前に隣にいた木村かおり。', '木村かおり'),
    ('ちょっと泣いた。莉子から初めて手紙をもらった。', '莉子'),
    ('今年は陽太から久々に写真が届いた。', '陽太'),
    ('サンドイッチを半分こした。\n拓海とだと、なんでもおいしい。', '拓海'),
    ('結衣と一緒なら、なんとかなる。', '結衣'),
    ('帰りのバスで席を取ってくれてたの、梨沙だった。', '梨沙'),
    ('待ってくれていたのは美咲でした。', '美咲'),
    ('遅くまで付き合ってくれてありがとう、航平。', '航平'),
    ('また明日ね。おやすみ、悠斗。', '悠斗'),
])
def test_sender_vocative_and_name_after_action(text, person):
    from piece_v2_inspection import protected_personal_detail
    assert inspect_copy(text) == ('protect', None)
    assert protected_personal_detail(text)
    assert text[slice(*hint_span(text))] == person
    assert inspect_copy(text.replace(person, '○○')) == ('allow', None)


@pytest.mark.parametrize('text', [
    '母から初めて手紙をもらった。', '写真を送ってくれたの、友達だった。',
    'ありがとう、みんな。', '海水浴。一人とだと、どうだろう。',
    '祖父の古いラジオ、まだちゃんと鳴る。', '今でもちゃんと動く。',
    'やっとちゃんと聞こえた。', '今もちゃんと使える。'
])
def test_ordinary_contact_and_adverb_sequence(text):
    assert inspect_copy(text) == ('allow', None)


def test_real_title_after_adverb_still_needs_protection():
    assert inspect_copy('まだ花ちゃんと遊んでいた。') == ('protect', None)


@pytest.mark.parametrize('text,detail', [
    ('娘が学校でいじめを受けていることを、やっと私に話してくれた。', 'いじめを受けている'),
    ('息子が前の学校でいじめられていたと聞いた。', 'いじめられていた'),
    ('妹が暴力を受けてるらしい。', '暴力を受けてる'),
    ('友人は虐待を受けたそうだ。', '虐待を受けた'),
    ('帰り際に、同僚が夫と別居しているとこっそり教えてくれた。', '別居している'),
    ('兄は去年から別居中です。', '別居中'),
    ('友達が「私は別居してます」と話した。', '別居してます'),
])
def test_disclosed_harm_or_separation_belongs_to_someone_else(text, detail):
    from piece_v2_inspection import protected_personal_detail
    assert inspect_copy(text) == ('protect', None)
    assert text[slice(*hint_span(text))] == detail
    assert protected_personal_detail(text)
    assert inspect_copy(text.replace(detail, '○○')) == ('allow', None)


@pytest.mark.parametrize('text', [
    '私は夫と別居している。', '私が学校でいじめを受けていたことを母に伝えた。',
    '娘が私のいじめ被害について聞いてくれた。', 'いじめを受けていることを初めて打ち明けた。',
    '同僚は別居しているというわけではない。', '同僚は別居したことはない。', '夫は別居するつもりはない。',
    '娘が学校でいじめを受けているとしたら…', '父がいじめを受けていたという記事を読んだ。',
    '同僚は別居してないって。', '兄は別居していません。', '姉は別居しているわけではない。',
    '親友は別居中じゃない。', '同僚が別居しているとは限らない。', '父は別居についての本を読んだ。',
    '妹がいじめを受けている子への支援について学んだ。', '弟はいじめを受けていない。',
    '娘は学校でいじめを受けたことはない。', '友達が暴力を受けている人の相談窓口で働いている。'
])
def test_first_person_generic_and_negative_reports_keep_the_original(text):
    from piece_v2_inspection import protected_personal_detail
    assert not protected_personal_detail(text)
    assert inspect_copy(text) == ('allow', None)
