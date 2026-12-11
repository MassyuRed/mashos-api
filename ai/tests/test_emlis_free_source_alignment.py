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
    ('曲を最後まで弾けてうれしかったです。', '店で傘を買いました。', '喜び',
     '曲を最後まで弾けてうれしかったのですね。\nEmlisは、弾けたと聞いてうれしくなりました。',
     '曲を最後まで弾けてうれしかったのですね。\nEmlisは、弾けたと聞いてうれしくなりました。'),
])
def test_compact_reception_preserves_author_and_emlis_roles(memo, action, emotion, draft, expected):
    fields = [{'field_path': 'memo', 'text': memo}, {'field_path': 'memo_action', 'text': action}]
    material = {'records': [{'active_fields': fields, 'metadata': {'emotions': [emotion]}}]}
    request = NaturalReplyInput('test-source', '{}', writer_material_json=json.dumps(material))
    assert _compact_free_reception(draft, request) == expected
