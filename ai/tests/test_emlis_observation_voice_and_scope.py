"""Regression samples for who felt what, at what point and with what evidence."""
import json

import httpx
import pytest

from cocolon_meaning_experience_engine.natural_reply import (
    NaturalReplyInput, QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource, _compact_free_reception,
)
from test_emlis_free_selected_strength import _ordinary
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import _active_application_owner, insert_past
from test_emlis_q2_application import run


@pytest.mark.parametrize('emotion,memo,draft,expected', [
    ('喜び', '注文していた版画を近所の書店が見つけてくれてうれしかったです。',
     '書店で版画が見つかったことをうれしく思いました。',
     '注文していた版画を近所の書店が見つけてくれてうれしかったのですね。見つけてもらえたと聞いて、Emlisもうれしいです。'),
    ('不安', '新しい会場に着いて受付の机をすぐに見つけられるか少し不安です。',
     '新しい会場に着いて、受付の机をすぐに見つけられるか少し不安です。Emlisは、すぐ見つかるといいなと思っています。',
     '新しい会場に着いて受付の机をすぐに見つけられるか、少し不安なのですね。Emlisは、すぐ見つかるといいなと思っています。'),
    ('不安', '工作教室で一枚の紙を型どおりに折れるか少し不安です。',
     '工作教室で紙が型どおりに折れるか少し不安です。花に水をやりました。',
     '工作教室で一枚の紙を型どおりに折れるか、少し不安なのですね。'),
    ('不安', '遠足で長い坂を歩けるかかなり不安です。',
     '坂を歩けるか不安ですね。Emlis はその不安を抱えながら遠足に向かうあなたの気持ちを受け止めています。',
     '遠足で長い坂を歩けるか、かなり不安なのですね。'),
    ('不安', '引っ越しの日に荷物が届くか不安です。',
     '引っ越しの日に荷物が届くか不安な気持ち、あなたも花に水をやりましたね。Emlisもその不安を共有しています。',
     '引っ越しの日に荷物が届くか、とても不安なのですね。'),
    ('悲しみ', '昔の仲間がここにいないと気づいて寂しかったです。',
     '昔の仲間がここにはいないことに気づいて寂しくなりました。',
     '昔の仲間がここにいないと気づいて寂しかったのですね。'),
    ('悲しみ', '同僚が別の町に移ると知って寂しかったです。',
     '同僚が別の町へ移ると知って、寂しい気持ちになりました。',
     '同僚が別の町に移ると知って寂しかったのですね。'),
    ('悲しみ', '小さな映画館が閉館したと知って悲しかったです。',
     '映画館が閉館したことを知って、あなたは悲しみました。',
     '小さな映画館が閉館したと知って悲しかったのですね。'),
    ('悲しみ', '公園のベンチがなくなって寂しかったです。',
     '公園にベンチがなくなり、寂しさを感じていました。',
     '公園のベンチがなくなって寂しかったのですね。'),
    ('悲しみ', '近所のお店が休業すると聞いて寂しかったです。',
     '近所のお店が休業すると聞いて寂しかったんですね。Emlis もあなたの心が少し重くなるのが伝わりました。',
     '近所のお店が休業すると聞いて寂しかったんですね。'),
    ('悲しみ', '近所のお店が休業すると聞いて寂しかったです。',
     '近所のお店が休業すると聞いて寂しかったんですね。Emlisも、また通える日が来るといいなと思いました。',
     '近所のお店が休業すると聞いて寂しかったんですね。Emlisも、また通える日が来るといいなと思いました。'),
    ('喜び', '練習していた笛の曲を最初から最後まで吹けてうれしかったです。',
     '練習していた笛の曲を最初から最後まで吹けてうれしかったです。Emlis も、その達成感と喜びを共有しています。',
     '練習していた笛の曲を最初から最後まで吹けてうれしかったのですね。最初から最後まで吹けたと聞いて、Emlisもうれしいです。'),
])
def test_compact_reception_preserves_author_and_speaks_to_them(emotion, memo, draft, expected):
    fields = [{'field_path': 'memo', 'text': memo}, {'field_path': 'memo_action', 'text': '花に水をやりました。'}]
    metadata = {'emotions': [emotion], 'emotion_details': [{'type': emotion, 'strength': 'strong'}]}
    writer = {'records': [{'active_fields': fields, 'metadata': metadata}]}
    request = NaturalReplyInput('sample', '{}', writer_material_json=json.dumps(writer))
    assert _compact_free_reception(draft, request) == expected
    assert _compact_free_reception(expected, request) == expected


@pytest.mark.parametrize('emotion,memo,draft,expected', [
    ('不安', '同僚は「会議に間に合わない」と言っていました。私は自分の案を説明できるか不安です。',
     '同僚から「会議に間に合わない」と言われて、自分の案を説明できるか不安な気持ちなのですね。',
     '同僚は、会議に間に合わないと話していたのですね。ご自身の案を説明できるか、とても不安なのですね。'),
    ('不安', '地域の発表会で話す順番が来るまで不安でした。道順を説明できたかはまだ分かりません。',
     'その緊張のあまり、道順を説明できたかどうかもまだ分からないのですね。',
     '地域の発表会で話す順番が来るまではとても不安で、道順を説明できたかはまだ分からないのですね。'),
    ('悲しみ', '母校に寄りました。去年友達と一緒に踊ったことを思い出して寂しかったです。',
     '母校に寄った帰り、去年友達と踊ったことを思い出して、中程度の寂しさを感じていましたね。',
     '母校に寄り、去年友達と一緒に踊ったことを思い出して、とても寂しかったのですね。'),
])
def test_ordinary_reception_keeps_the_occasion_and_cause_open(emotion, memo, draft, expected):
    assert _ordinary(memo, draft, 'strong', emotion) == expected
    assert _ordinary(memo, expected, 'strong', emotion) == expected


@pytest.mark.parametrize('memo,action,prior,draft,required,forbidden', [
    ('研修で記録の担当を頼まれたとき、少し緊張しました。', '机にノートを置いた。', '',
     '机にノートを置くという小さな動きから、慎重に受け止めていたことが伝わってきます。',
     ('記録の担当を頼まれたときは、少し緊張した', '机にノートを置いた'), ('慎重',)),
    ('修理に出した時計が戻ってきてほっとしました。まだ動くかどうかは試していません。', '箱を棚にしまいました。', '',
     'まだ動くかを試していないけれど、箱を棚にしまい、一安心したんですね。',
     ('時計が戻ってきて、ほっとした', '動くかどうかは、まだ試していない'), ('一安心',)),
    ('自分で作った案内図を店長に褒められたのに、嬉しくなかった。',
     'その理由は、初めて来る人に道が伝わるか確かめたかったからです。',
     '自分で作った案内図を店長に褒められたのに、悲しかった。',
     'その目的が達成されたことで、悲しみから嬉しさへと気持ちが移り変わったのですね。',
     ('前の記録には「悲しかった」', '嬉しくなかった', '道が伝わるか確かめたかった'), ('達成された', '嬉しさへ')),
])
def test_plus_keeps_confirmed_information_in_the_right_record(
        natural_questions, qdb, monkeypatch, memo, action, prior, draft, required, forbidden):
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    assert 'code' not in qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, action])
    if prior:
        insert_past(qdb, user, prior)

    def provider(request):
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': draft}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(provider))
    owner = _active_application_owner(monkeypatch, source, 'paid', display_name='高原')
    owner.kokoro_comparison_source = None
    saved = run(owner.start(user, parent))
    text = saved['current_observation']['text']
    assert all(term in text for term in required) and not any(term in text for term in forbidden)
    assert run(owner.get(user, parent)) == saved
