"""Keep authored times and roles in ordinary Free replies."""

import json

import pytest

from cocolon_meaning_experience_engine.natural_reply import (
    NaturalReply, NaturalReplyInput, QWEN_9B_NATURAL_ALIAS, preserve_initial_request_and_time,
)


@pytest.mark.parametrize(('memo', 'action', 'emotions', 'draft', 'expected'), [
    ('去年の春、吹奏楽会で曲を最後まで吹けてうれしかったです。今日は練習が休みになり寂しいです。',
     '玄関の傘立てを洗いました。', ['喜び', '悲しみ'],
     '曲を吹けたその達成感が残っている中で、今日は少し寂しいのですね。',
     '去年の春、吹奏楽会で曲を最後まで吹けてうれしかったのですね。今日は練習が休みになり寂しいのですね。'
     'また練習できる日が来るといいなと、Emlisは思いました。'),
    ('受付の人は「来月は広い場所でやってみたい」と話していました。私は器材を一人で持ち運べるか、かなり不安です。',
     '帰りに受付で冊子を取ってきました。', ['不安'],
     '受付の人から「来月は広い場所でやってみたい」というお話を伺って、器材を一人で持ち運べるか不安なのですね。'
     '不安を抱えながら受付で冊子を取ってこられたのですね。',
     '受付の人は、来月は広い場所でやってみたいと話していたのですね。ご自身は、器材を一人で持ち運べるか、かなり不安なのですね。'),
    ('明日の打ち合わせの進行役を引き受けるか迷っています。集合時刻を聞いてから決めたいので、返事はまだしていません。'
     '時刻が分かるまでは少し不安です。', '靴を玄関へ戻しました。', ['不安'],
     'まだ決めていないことが不安なのですね。靴を玄関へ戻したことも、その不安を和らげたのかもしれません。',
     '明日の打ち合わせの進行役を引き受けるか迷っていて、集合時刻を聞いてから決めたいので、まだ返事をしていないのですね。'
     '時刻が分かるまでは少し不安なのですね。集合時刻を聞けるといいなと、Emlisは思いました。'),
    ('係の発表を褒められましたが、そのときはうれしくなかったです。今日、資料の修正が終わったときは、うれしかったです。',
     '玄関で傘の骨を留めました。', ['喜び'],
     '褒められたときはうれしくなかったけれど、資料の修正が終わったときはうれしかったんですね。'
     'Emlisにも、その喜びが伝わりました。\nあと、傘の骨も留めていましたね。'
     '今日は、その「うれしかった」気持ちと、傘の骨を留めたこと、Emlis は受け取りました。',
     '褒められたときはうれしくなかったけれど、資料の修正が終わったときはうれしかったんですね。'
     'Emlisにも、その喜びが伝わりました。'),
])
def test_authored_dated_reception_and_existing_emlis_voice(memo, action, emotions, draft, expected):
    current = {'memo': memo, 'memo_action': action, 'emotions': emotions,
               'emotion_details': [dict(type=emotion, strength='strong') for emotion in emotions]}
    request = NaturalReplyInput('source', json.dumps({'current': current, 'past_user_records': []}))
    reply = NaturalReply(draft, QWEN_9B_NATURAL_ALIAS, request.source_prefix_ref)
    assert preserve_initial_request_and_time(reply, request, free_reception=True).text == expected
    grounded = NaturalReply(expected, QWEN_9B_NATURAL_ALIAS, request.source_prefix_ref)
    assert preserve_initial_request_and_time(grounded, request, free_reception=True) == grounded


def test_written_concern_degree_does_not_expand_pair_admission():
    from cocolon_meaning_experience_engine.natural_reply import standard_free_initial_pair_source

    memo = '担当の方は「外でやってみたい」と話していました。私は機材を運べるか、かなり不安です。'
    original = {'memo': memo, 'memo_action': '', 'emotions': ['不安'],
                'emotion_details': [dict(type='不安', strength='strong')]}
    assert not standard_free_initial_pair_source(original)


@pytest.mark.parametrize('claim', (
    '誰かの役に立てるかどうか、あるいはスムーズに回せるかという責任感から、不安が強いのかもしれません。',
    '誰かの役に立てるかどうかを気にしているその心遣い、Emlisは大切に受け止めました。',
))
def test_free_receives_split_locator_without_inventing_a_social_motive(claim):
    memo = ('町内会の準備で、隣の人は「初めての会場だけど楽しみ」と言っていました。'
            '私は入口が分かるか不安です。')
    current = {'memo': memo, 'memo_action': '', 'emotions': ['不安'],
               'emotion_details': [dict(type='不安', strength='strong')]}
    request = NaturalReplyInput('source', json.dumps({'current': current, 'past_user_records': []}))
    draft = ('隣の人から「初めての会場だけど楽しみ」と言われたその言葉を受け止めました。'
             '入口の案内について、あなたが「分かるか不安」と感じているのですね。' + claim)

    reply = NaturalReply(draft, QWEN_9B_NATURAL_ALIAS, request.source_prefix_ref)
    received = preserve_initial_request_and_time(reply, request, free_reception=True)
    assert received.text == ('町内会の準備で、隣の人は、初めての会場だけど楽しみと話していたのですね。'
                             'ご自身は、入口が分かるか、とても不安なのですね。')
    other_target = NaturalReply(draft.replace('入口の案内', '出口の案内'), QWEN_9B_NATURAL_ALIAS,
                                request.source_prefix_ref)
    assert preserve_initial_request_and_time(other_target, request, free_reception=True) == other_target
    grounded = NaturalReply(received.text + '入口が分かりやすいといいなと、Emlisは思いました。',
                            QWEN_9B_NATURAL_ALIAS, request.source_prefix_ref)
    assert preserve_initial_request_and_time(grounded, request, free_reception=True) == grounded


@pytest.mark.parametrize('readout', ('その不安は中程度の強さで感じられていたのですね。',
                                     'その不安は中程度の強さで感じられていたようです。'))
def test_free_receives_a_past_uncertainty_without_reading_out_the_control_value(readout):
    memo = '仕事の共有会で話す順番が来るまで不安でした。内容を伝えられたかはまだ分かりません。'
    current = {'memo': memo, 'memo_action': '', 'emotions': ['不安'],
               'emotion_details': [dict(type='不安', strength='medium')]}
    request = NaturalReplyInput('source', json.dumps({'current': current, 'past_user_records': []}))
    draft = ('共有会で話す順番が来るまで、不安だったんですね。' + readout +
             '内容を伝えられたかどうかはまだ分からないという、その不確かさの中で過ごされた時間、'
             'Emlis は受け止めました。')
    reply = NaturalReply(draft, QWEN_9B_NATURAL_ALIAS, request.source_prefix_ref)
    received = preserve_initial_request_and_time(reply, request, free_reception=True)
    assert received.text == ('仕事の共有会で話す順番が来るまで不安だったのですね。'
                             '内容を伝えられたかは、まだ分からないのですね。')
    grounded = NaturalReply(received.text + '伝わったかどうか聞けるといいなと、Emlisは思いました。',
                            QWEN_9B_NATURAL_ALIAS, request.source_prefix_ref)
    assert preserve_initial_request_and_time(grounded, request, free_reception=True) == grounded
    quoted = NaturalReply(received.text + f'「{readout}」',
                          QWEN_9B_NATURAL_ALIAS, request.source_prefix_ref)
    assert preserve_initial_request_and_time(quoted, request, free_reception=True) == quoted


def test_free_distinguishes_emlis_receiving_the_anxiety_from_the_report_reaching_its_audience():
    memo = '仕事の共有会で話す順番が来るまで不安でした。内容を伝えられたかはまだ分かりません。'
    current = {'memo': memo, 'memo_action': '', 'emotions': ['不安'],
               'emotion_details': [dict(type='不安', strength='medium')]}
    request = NaturalReplyInput('source', json.dumps({'current': current, 'past_user_records': []}))
    main = ('共有会で話す順番が来るまで、不安だったんですね。その不安の強さ、Emlis もよく分かります。\n'
            '内容を伝えられたかどうかはまだ分からないとのことですが、その「まだ分からない」という状態を、'
            'Emlis は受け止めます。\n')
    raw_receipt = '仕事という場面でのその気持ち、Emlis はちゃんと伝わりました。'
    fixed_receipt = '順番を待つ間の不安は、Emlisに伝わりました。'
    wish = ' 共有会での話がどう伝わったか分かる機会があるといいなと、Emlisは思いました。'
    for tail in ('', wish):
        reply = NaturalReply(main + raw_receipt + tail, QWEN_9B_NATURAL_ALIAS, request.source_prefix_ref)
        received = preserve_initial_request_and_time(reply, request, free_reception=True)
        assert received.text == main + fixed_receipt + tail

    for receipt in ('その気持ちは、Emlisには伝わりました。', f'「{raw_receipt}」'):
        grounded = NaturalReply(main + receipt + wish, QWEN_9B_NATURAL_ALIAS, request.source_prefix_ref)
        assert preserve_initial_request_and_time(grounded, request, free_reception=True) == grounded
