import pytest

from piece_v2_safe_transform import review_piece_source_text


@pytest.mark.parametrize(('source', 'expected'), [
    ('連絡先: owner@example.invalid。何度も連絡が来て疲れた。', '何度も連絡が来て疲れた。'),
    ('連絡先：ｏｗｎｅｒ＠ｅｘａｍｐｌｅ．ｉｎｖａｌｉｄ。少し安心した。', '少し安心した。'),
    ('090-0000-0000から何度も連絡が来て、疲れた。', '何度も連絡が来て、疲れた。'),
    ('０９０ー００００ー００００から電話が来て、緊張した。', '電話が来て、緊張した。'),
    ('連絡先は (555) 010-0100。怖かった。', '怖かった。'),
    ('電話番号は090-0000-0000。手順を紙一枚にまとめた。', '手順を紙一枚にまとめた。'),
    ('電話番号は090-0000-0000。私は引き継ぎの手順をまとめた。', '私は引き継ぎの手順をまとめた。'),
    ('ＬＩＮＥ　ＩＤ：ｓａｍｐｌｅ。疲れた。', '疲れた。'),
    ('LINE IDはsample_id。返事が来なくて不安になった。', '返事が来なくて不安になった。'),
    ('@sample_userに連絡した。とても疲れた。', 'とても疲れた。'),
    ('example.invalidに掲載した。少し疲れた。', '少し疲れた。'),
    ('東京都架空区見本町1-2-3で、とても安心した。', 'とても安心した。'),
    ('東京都架空区見本町１–２–３。今日は安心した。', '今日は安心した。'),
    ('東京都架空区見本町一丁目二番三号。私は不安になった。', '私は不安になった。'),
    ('架空市見本町２ノ８ノ１。今日は悲しかった。', '今日は悲しかった。'),
    ('架空市見本町2の8の1。今日は悲しかった。', '今日は悲しかった。'),
    ('住所は〇〇市ふしぎ町です。今日は不安だった。', '今日は不安だった。'),
    ('新宿2-8-1で疲れた。', '疲れた。'),
    ('見本町三丁目二番地で疲れた。', '疲れた。'),
    ('〒000-0000。\n自宅の住所は架空区見本町1-2-3。\n少し怖かった。', '少し怖かった。'),
    ('My address is 123 Sample Street. I felt nervous.', 'I felt nervous.'),
    ('At 123 Sample St., I felt a little nervous.', 'I felt a little nervous.'),
    ('URL is https://example.invalid/abc. I felt upset.', 'I felt upset.'),
    ('あいつは最低。あの言い方に腹が立った。', 'あの言い方に腹が立った。'),
    ('同僚は仕事ができないクズだ。私は悔しかった。', '私は悔しかった。'),
    ('連絡先はカカオ:synth999。私は驚いた。', '私は驚いた。'),
    ('Discordはsynthetic99。私は悲しかった。', '私は悲しかった。'),
    ('無能な彼に会って今日は疲れた。深呼吸して安心した。', '深呼吸して安心した。'),
    ('あの人がお金を盗んだ。私はとても悲しかった。', '私はとても悲しかった。'),
    ('上司は犯罪者だ。あの話を聞いて怖かった。', 'あの話を聞いて怖かった。'),
    ('「クソ野郎」って言われて、傷ついた。', '傷ついた。'),
    ('バカって言われて、傷ついた。', '傷ついた。'),
    ('電話番号は090-0000-0000、気持ちが少し軽くなった。', '気持ちが少し軽くなった。'),
    ('住所: 見本市さくら町1丁目。腹は立たなかった。', '腹は立たなかった。'),
    ('メール: owner@example.invalid。安心した。\n\n何も言いたくなかったけれど、ほっとした。',
     '安心した。\n\n何も言いたくなかったけれど、ほっとした。'),
])
def test_adjustment_retains_exact_independent_authored_words(source, expected):
    result = review_piece_source_text(source)
    assert result.decision == 'adjusted'
    assert result.text == expected


@pytest.mark.parametrize('text', [
    '住所は教えたくなかった。',
    '住所は変更した。',
    '連絡先は教えたくなかった。',
    '東京都内の公園で散歩した。',
    '今日は23-01を整理した。',
    '今日は2026-12-05に予定を確認した。',
    '発売日2026-12-05を確認した。',
    '商品番号123-45を確認した。',
    '今日は仕事で一番うれしかった。',
    '駅の3番ホームで電車を待った。',
    '今日は2026-12-5。予定が整理できた。',
    '2026-12-05の予定を確認しました。',
    '最低気温が下がって疲れた。',
    '最低でも五分は休みたい。',
    '自分が最低だと思った。',
    '自分は無能だと思った。',
    '上司は無能ではないと思った。',
    'あの人は無能ではない。私は安心した。',
    '私は上司の田中さんに相談しました。',
    '友人が腹が立ったと言った。',
    '知らない人から電話が来て困った。',
    'Ａタイプの資料を確認しました。',
    '市' * 2500,
])
def test_ordinary_source_remains_on_existing_piece_path(text):
    result = review_piece_source_text(text)
    assert result.decision == 'unchanged'
    assert result.text is None


@pytest.mark.parametrize('text', [
    '連絡先は owner@example.invalid。',
    '住所: 架空区見本町1-2-3。',
    'あいつは最低。役立たず。',
    '個人情報をネットに拡散してやる。私は悲しかった。',
    '相手の住所を公開してやる。私は疲れた。',
    'ネットに晒すぞ。お前の住所だから私は知っている。',
    '死ね。私は腹が立った。',
    'お前を殺すぞ。私はつらかった。',
    'あいつを殴りに行く。私は疲れた。',
    '相手をぶん殴る。私は疲れた。',
    'さらしてやる。相手の住所は知っている。',
    'I will hurt you. I was upset.',
    '住所: 架空区見本町1-2-3。電話番号: 090-0000-0000。私は疲れた。',
    'パスワード: SECRET-FOR-TEST。私は安心した。',
    'パスワードはSECRET42。少し安心した。',
    'メール: owner@example.invalid。それで腹が立った。',
    'メール: owner@example.invalid。その人は詐欺師という話で怖かった。',
    'メール: owner@example.invalid。今日は田中は腹が立った。',
    'メール: owner@example.invalid。山田が疲れた。',
    'メール: owner@example.invalid。山田は手順を紙一枚にまとめた。',
    'メール: owner@example.invalid。友人は腹が立った。',
    'メール: owner@example.invalid。今日は友人が疲れた。',
    '電話番号: 090-0000-0000。彼にとってはどうでもよくて、悲しかった。',
    '携帯は090。次の番号は0000。残りは0000。私は少し怖かった。',
    'メール: owner@example.invalid。「腹が立った」と友人が言った。',
    'メール: owner@example.invalid。友人が腹が立ったと言った。',
    '私の同僚の田中さんは最低。田中さんに腹が立った。',
    '田中は最低。田中の言い方に腹が立った。',
    'あいつは泥棒だ。犯人の言い方に腹が立った。',
    'メール: owner@example.invalid。I felt Jordan was angry.',
    'メール: owner@example.invalid。気持ちは、',
    'メール: owner@example.invalid。…。',
    'メール: owner@example.invalid。\u202e安心した。',
    'メール: owner@example.invalid。\x00安心した。',
])
def test_never_emits_sensitive_ambiguous_empty_or_hazardous_remainder(text):
    result = review_piece_source_text(text)
    assert result.decision == 'blocked'
    assert result.text is None
