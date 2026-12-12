"""Keep the authored center of a short Free reply and a grounded Emlis follow."""

import json

import pytest

from cocolon_meaning_experience_engine.natural_reply import NaturalReplyInput, _compact_free_reception


@pytest.mark.parametrize(('memo', 'action', 'emotion', 'draft', 'expected'), [
    ('注文していた古い地図を古書店が見つけてくれてうれしかったです。', 'カップをしまいました。', '喜び',
     '古書店で古い地図を見つけ、注文したものが届くことを願っていたその喜びを、Emlis も感じました。',
     '注文していた古い地図を古書店が見つけてくれてうれしかったのですね。見つけてもらえたと聞いて、Emlisもうれしいです。'),
    ('注文していた古い地図を古書店が見つけてくれてうれしかったです。', 'カップをしまいました。', '喜び',
     '古書店で古い地図を見つけたことがうれしかったのですね。\nEmlisも、地図がお手元に届くといいなと思いました。',
     '注文していた古い地図を古書店が見つけてくれてうれしかったのですね。\nEmlisも、地図がお手元に届くといいなと思いました。'),
    ('注文していた地図が届くことを願っていて、知らせが来てうれしかったです。', 'カップをしまいました。', '喜び',
     '注文していた地図が届くことを願っていて、知らせが来てうれしかったのですね。\nEmlisもうれしいです。',
     '注文していた地図が届くことを願っていて、知らせが来てうれしかったのですね。\nEmlisもうれしいです。'),
    ('水槽の草から新芽が出てうれしかったです。', '本棚のねじを締め直しました。', '喜び',
     '新芽が出たことと、本棚のねじを直したことを、喜びを感じながら記録しました。',
     '水槽の草から新芽が出てうれしかったのですね。'),
    ('ギターの曲を最後まで弾けてうれしかったです。', '店で傘を買いました。', '喜び',
     '曲を最後まで弾けたこと、そして傘を買ったこと、Emlis はその喜びを共有しています。',
     'ギターの曲を最後まで弾けてうれしかったのですね。Emlis はその喜びを共有しています。'),
    ('庭で育てたミントを友人がシロップにしてくれてうれしかったです。', '書類を並べました。', '喜び',
     '友人にシロップにしていただいたミントを、庭で育てていてうれしかったです。',
     '庭で育てたミントを友人がシロップにしてくれてうれしかったのですね。'),
    ('明日の木版で細い線をきれいに彫れるか少し不安です。', '帰り道に便箋を買いました。', '不安',
     '細い線をきれいに彫れるか不安なのですね。Emlis は、便箋を買ったその瞬間に少し心が軽くなりました。',
     '明日の木版で細い線をきれいに彫れるか、少し不安なのですね。'),
    ('新しい会場に着いて受付の机をすぐに見つけられるか少し不安です。', '鉛筆を箱に戻しました。', '不安',
     '新しい会場に着いて、受付の机をすぐに見つけられるか少し不安ですね。'
     'Emlis は、その不安な気持ちを受け止めながら、あなたが鉛筆を箱に戻したその一瞬を静かに見守っています。',
     '新しい会場に着いて受付の机をすぐに見つけられるか、少し不安なのですね。'),
    ('新しい会場に着いて受付の机をすぐに見つけられるか少し不安です。', '鉛筆を箱に戻しました。', '不安',
     '新しい会場に着いて受付の机をすぐに見つけられるか、少し不安なのですね。',
     '新しい会場に着いて受付の机をすぐに見つけられるか、少し不安なのですね。'),
    ('新しい会場に着いて受付の机をすぐに見つけられるか少し不安です。', '鉛筆を箱に戻しました。', '不安',
     '新しい会場に着いて受付の机をすぐに見つけられるか、少し不安なのですね。\n'
     'Emlisは、当日は受付の机が見つけやすいといいなと思いました。',
     '新しい会場に着いて受付の机をすぐに見つけられるか、少し不安なのですね。\n'
     'Emlisは、当日は受付の机が見つけやすいといいなと思いました。'),
    ('曲を最後まで弾けてうれしかったです。', '店で傘を買いました。', '喜び',
     '曲を最後まで弾けてうれしかったのですね。\nEmlisは、弾けたと聞いてうれしくなりました。',
     '曲を最後まで弾けてうれしかったのですね。\nEmlisは、弾けたと聞いてうれしくなりました。'),
])
def test_compact_reception_preserves_author_and_emlis_roles(memo, action, emotion, draft, expected):
    fields = [{'field_path': 'memo', 'text': memo}, {'field_path': 'memo_action', 'text': action}]
    material = {'records': [{'active_fields': fields, 'metadata': {'emotions': [emotion]}}]}
    request = NaturalReplyInput('test-source', '{}', writer_material_json=json.dumps(material))
    assert _compact_free_reception(draft, request) == expected


@pytest.mark.parametrize(('draft', 'expected'), [
    ('最初から最後まで練習していたギターを弾けてうれしかったですね。\n'
     'Emlis は、その達成感と、駅前の店で傘を買ったという新しい出来事を知って、あなたの今日を温かく感じています。',
     '練習していたギターの曲を最初から最後まで弾けてうれしかったのですね。'
     '最初から最後まで弾けたと聞いて、Emlisもうれしいです。'),
    ('最初から最後まで練習していたギターの曲を弾けてうれしかったですね。\n'
     'Emlisは、弾けたと聞いてうれしいです。',
     '練習していたギターの曲を最初から最後まで弾けてうれしかったのですね。\n'
     'Emlisは、弾けたと聞いてうれしいです。'),
    ('練習していたギターの曲を最初から最後まで弾けてうれしかったのですね。\n'
     'Emlis は、その達成感と、傘を買ったという日々の出来事をお聞きして、穏やかな気持ちになりました。',
     '練習していたギターの曲を最初から最後まで弾けてうれしかったのですね。\n'
     'Emlis は、その達成感と、傘を買ったという日々の出来事をお聞きして、穏やかな気持ちになりました。'),
    ('練習していたギターの曲を最初から最後まで弾けてうれしかったのですね。\n'
     'Emlisも、またその曲を弾けたらいいなと思いました。',
     '練習していたギターの曲を最初から最後まで弾けてうれしかったのですね。\n'
     'Emlisも、またその曲を弾けたらいいなと思いました。'),
])
def test_compact_free_keeps_the_extent_of_playing_and_a_grounded_emlis_follow(draft, expected):
    fields = [
        {'field_path': 'memo', 'text': '練習していたギターの曲を最初から最後まで弾けてうれしかったです。'},
        {'field_path': 'memo_action', 'text': '駅前の店で傘を買いました。'},
    ]
    material = {'records': [{'active_fields': fields, 'metadata': {'emotions': ['喜び']}}]}
    request = NaturalReplyInput('test-source', '{}', writer_material_json=json.dumps(material))
    assert _compact_free_reception(draft, request) == expected


@pytest.mark.parametrize('memo,observation,follow', [
    ('次の乗り換えに間に合うか少し不安です。', '次の乗り換えに間に合うか、少し不安なのですね。',
     'Emlisも、無事に乗り換えられるといいなと思っています。'),
    ('会場で入口をすぐに見つけられるか不安です。', '会場で入口をすぐに見つけられるか、不安なのですね。',
     'Emlisも、すぐに見つかるといいなと思っています。'),
    ('昨日の乗り換えに間に合うか不安でした。', '昨日の乗り換えに間に合うか、不安だったのですね。', ''),
    ('妹が乗り換えに間に合うか不安です。', '妹が乗り換えに間に合うか、不安なのですね。', ''),
    ('当番を務められるか不安です。', '当番を務められるか、不安なのですね。', ''),
])
def test_compact_free_worry_keeps_the_emotion_with_the_writer(memo, observation, follow):
    fields = [{'field_path': 'memo', 'text': memo}, {'field_path': 'memo_action', 'text': '机を拭きました。'}]
    material = {'records': [{'active_fields': fields, 'metadata': {'emotions': ['不安']}}]}
    request = NaturalReplyInput('test-source', '{}', writer_material_json=json.dumps(material))
    draft = observation + '\nEmlis は、その不安を共有しています。'
    assert _compact_free_reception(draft, request) == observation + follow
    assert _compact_free_reception(observation + follow, request) == observation + follow
