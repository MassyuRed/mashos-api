"""A direct remark, an unexplained reaction and a regretted choice need different questions."""
import json

import pytest

from cocolon_meaning_experience_engine.natural_reply import NaturalReply
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import _active_application_owner
from test_emlis_q2_application import answer, run


@pytest.mark.parametrize('memo,action,expected', [
    ('展示会で初めて案内役を頼まれました。', '', '「案内役」と聞いて、どんなことをイメージしましたか？'),
    ('写真部で部長に指名された。', '', '「部長」と聞いて、どんなことをイメージしましたか？'),
    ('自治会で会計係を任されました。', '', '「会計係」と聞いて、どんなことをイメージしましたか？'),
    ('研究会の発表者に指名されました。', '', '「発表者」と聞いて、どんなことをイメージしましたか？'),
    ('次の面接が心配でたまらない。', '', '「次の面接」について、どんなことが心配ですか？'),
    ('新しい職場のことを考えると不安になる。', '', '「新しい職場」について、どんなことが不安ですか？'),
    ('明日の発表会、なんだか不安です。', '', '「明日の発表会」について、どんなことが不安ですか？'),
    ('来週の試験が不安でしょうがない。', '', '「来週の試験」について、どんなことが不安ですか？'),
    ('来週の当番を引き受けるか断るか迷っている。', '',
     '「来週の当番を引き受ける」か「断る」かを決めるとき、何を大事にしたいですか？'),
    ('週末に実家に帰るか家で休むか迷っています。', '',
     '「週末に実家に帰る」か「家で休む」かを決めるとき、何を大事にしたいですか？'),
    ('友達と旅行に行くかやめるか迷っています。', '',
     '「友達と旅行に行く」か「やめる」かを決めるとき、何を大事にしたいですか？'),
    ('転職するか今の仕事を続けるか悩んでいます。', '',
     '「転職する」か「今の仕事を続ける」かを決めるとき、何を大事にしたいですか？'),
    ('友人に電話するかメールするか迷っている。', '',
     '「友人に電話する」か「メールする」かを決めるとき、何を大事にしたいですか？'),
    ('転職しようか迷っています。', '', '転職しようかどうか、決めるうえで何が気になっていますか？'),
    ('帰りに映画を観に行こうか迷っている。', '', '帰りに映画を観に行こうかどうか、決めるうえで何が気になっていますか？'),
    ('友達に本当の気持ちを伝えようか悩んでいます。', '', '友達に本当の気持ちを伝えようかどうか、決めるうえで何が気になっていますか？'),
    ('明日の練習を休むかどうか、まだ決められません。', '', '「明日の練習を休む」かどうか、決めるうえで何が気になっていますか？'),
    ('明日の部活を休もうか迷っています。', '', '明日の部活を休もうかどうか、決めるうえで何が気になっていますか？'),
    ('隣の駅まで歩こうか迷ってる。', '', '隣の駅まで歩こうかどうか、決めるうえで何が気になっていますか？'),
    ('週末に実家に帰ろうか迷っています。', '', '週末に実家に帰ろうかどうか、決めるうえで何が気になっていますか？'),
    ('家で仕事をするか、会社に行くか迷っています。', '', '「家で仕事をする」か「会社に行く」かを決めるとき、何を大事にしたいですか？'),
    ('退職するか、今の仕事を続けるかで悩んでいる。', '', '「退職する」か「今の仕事を続ける」かを決めるとき、何を大事にしたいですか？'),
    ('職場で残業を頼まれると、なかなか断れません。', '', '断れないと感じるのは、仕事の頼まれごとだからですか？'),
    ('友達に誘われると、つい断れなくなります。', '', '断れないと感じるのは、友達からのお誘いだからですか？'),
    ('家族から頼まれると、断りづらいです。', '', '断りづらいと感じるのは、家族からの頼まれごとだからですか？'),
    ('上司から急な仕事を頼まれると、断りにくい。', '', '断りにくいと感じるのは、仕事の頼まれごとだからですか？'),
    ('引き受けるんじゃなかった。', '', '「引き受けるんじゃなかった」と思ったのは、どんな理由からですか？'),
    ('地域のお祭りの受付を引き受けるんじゃなかった。', '', '「地域のお祭りの受付を引き受けるんじゃなかった」と思ったのは、どんな理由からですか？'),
    ('友達の誘いを断るんじゃなかった。', '', '「友達の誘いを断るんじゃなかった」と思ったのは、どんな理由からですか？'),
    ('あの仕事を引き受けなきゃよかった。', '', '「あの仕事を引き受けなきゃよかった」と思ったのは、どんな理由からですか？'),
    ('発表会の出演を断らなければよかった。', '', '「発表会の出演を断らなければよかった」と思ったのは、どんな理由からですか？'),
    ('引き受けたことを少し後悔しています。', '', '「引き受けたこと」を後悔しているのは、どんな理由からですか？'),
    ('断ったことを後悔してる。', '', '「断ったこと」を後悔しているのは、どんな理由からですか？'),
    ('予定を確認してから返事をすればよかった。', '', '返事をしたとき、予定のことは頭にありましたか？'),
    ('週末の予定を見てから返事をすればよかったです。', '', '返事をしたとき、週末の予定のことは頭にありましたか？'),
    ('予定を確認せずに即答してしまったことを後悔しています。', '', '返事をしたとき、予定のことは頭にありましたか？'),
    ('仕事を引き受けたこと自体はよかった。でも、予定を確認せずに返事をしたことを後悔しています。', '',
     '返事をしたとき、仕事と予定のどちらを優先するか考えていましたか？'),
    ('予定を確認してから返事をすればよかった。', '土曜日の当番を引き受けた。', '返事をしたとき、予定のことは頭にありましたか？'),
    ('そのとき、胸が高鳴りました。', '合奏会で指揮者を任されました。',
     '「指揮者」と聞いて、どんなことをイメージしましたか？'),
    ('その瞬間、手が震えた。', 'バレー部の主将に指名された。',
     '「主将」と聞いて、どんなことをイメージしましたか？'),
    ('そのとき、少し不安でした。', '新入生歓迎会で幹事を頼まれました。',
     '新入生歓迎会で幹事を頼まれたとき、どんなことが心に残りましたか？'),
    ('その直後、何となく寂しかった。', '後輩から「助かりました」と言われた。',
     '「助かりました」という言葉を、どう受け取りましたか？'),
    ('そのとき、なぜか引っかかりました。', '同僚に「もう大丈夫」と言われた。',
     '「もう大丈夫」という言葉を、どう受け取りましたか？'),
    ('その言葉がまだ引っかかっています。', 'コーチから「次は任せた」と言われた。',
     '「次は任せた」という言葉を、どう受け取りましたか？'),
    ('そのとき、複雑でした。', 'お茶会に誘われた。', 'お茶会に誘われたとき、どんなことが心に残りましたか？'),
    ('そのとき、少し戸惑いました。', '先輩から試合に誘われました。',
     '先輩から試合に誘われたとき、どんなことが心に残りましたか？'),
    ('ダンスの発表会に出ようか迷っています。', '', 'ダンスの発表会に出ようかどうか、決めるうえで何が気になっていますか？'),
    ('テニス部を辞めようか悩んでいます。', '', 'テニス部を辞めようかどうか、決めるうえで何が気になっていますか？'),
    ('修学旅行の係を引き受けるかどうかで迷っている。', '', '「修学旅行の係を引き受ける」かどうか、決めるうえで何が気になっていますか？'),
    ('異動先の人間関係が心配です。', '', '「異動先の人間関係」について、どんなことが心配ですか？'),
    ('今の職場の雰囲気が気になっています。', '', '「今の職場の雰囲気」について、どんなことが気になっていますか？'),
    ('転校先のクラスが心配です。', '', '「転校先のクラス」について、どんなことが心配ですか？'),
    ('新しい職場のことを考えると不安です。', '', '「新しい職場」について、どんなことが不安ですか？'),
    ('明日の面接が不安です。', '', '「明日の面接」について、どんなことが不安ですか？'),
    ('職場で仕事を頼まれると、つい断れなくなってしまいます。', '', '断れないと感じるのは、仕事の頼まれごとだからですか？'),
    ('頼まれると断ることができない。', '', '断れないと感じるのは、仕事の頼まれごとだからですか？'),
    ('会議で進行役を頼まれました。そのとき、胸が高鳴りました。', '',
     '「進行役」と聞いて、どんなことをイメージしましたか？'),
    ('授業で発表者に指名された。その瞬間、心臓がドキドキした。', '',
     '「発表者」と聞いて、どんなことをイメージしましたか？'),
    ('講演会で書記を任されました。その直後、手が震えました。', '水筒を棚に戻しました。',
     '「書記」と聞いて、どんなことをイメージしましたか？'),
    ('初めて実行委員に指名されたとき、心臓がバクバクした。', '',
     '「実行委員」と聞いて、どんなことをイメージしましたか？'),
    ('仕事で頼まれると断れません。', '', '断れないと感じるのは、仕事の頼まれごとだからですか？'),
    ('職場で仕事を頼まれると、断れない。', '', '断れないと感じるのは、仕事の頼まれごとだからですか？'),
    ('頼まれたら引き受けるものだと思っていました。', '', '「引き受けるものだ」と思ったのは、仕事の頼まれごとだからですか？'),
    ('頼まれるとつい引き受けてしまいます。', '', '引き受けてしまうのは、仕事の頼まれごとだからですか？'),
    ('週末の当番を引き受けるか迷っています。', '', '「週末の当番を引き受ける」かどうか、決めるうえで何が気になっていますか？'),
    ('次の発表会に参加するかどうか迷っています。', '', '「次の発表会に参加する」かどうか、決めるうえで何が気になっていますか？'),
    ('誘いを断るか悩んでいます。', '', '「誘いを断る」かどうか、決めるうえで何が気になっていますか？'),
    ('私が発表を引き受けるかどうか、まだ決められません。', '', '「発表を引き受ける」かどうか、決めるうえで何が気になっていますか？'),
    ('同僚に頼まれると、なぜか断れない。', '', '断れないと感じるのは、仕事の頼まれごとだからですか？'),
    ('職場では、頼まれたら引き受けないといけないと思っています。', '', '「引き受けないといけない」と思うのは、仕事の頼まれごとだからですか？'),
    ('上司に「任せるよ」と言われて、少し不安でした。', '', '「任せるよ」という言葉を、どう受け取りましたか？'),
    ('友達から「大丈夫だよ」って言われたけど、なぜか寂しかった。', '', '「大丈夫だよ」という言葉を、どう受け取りましたか？'),
    ('同僚に「手伝うよ」と言われました。なんとなく引っかかっています。', '', '「手伝うよ」という言葉を、どう受け取りましたか？'),
    ('今日、友人に誘われて少し戸惑いました。', '', '今日、友人に誘われたとき、どんなことが心に残りましたか？'),
    ('先輩に手伝いを頼まれて、少し不安でした。', '水筒を棚に戻しました。', '先輩に手伝いを頼まれたとき、どんなことが心に残りましたか？'),
    ('後輩に相談されました。少しモヤモヤしました。', '', '後輩に相談されたとき、どんなことが心に残りましたか？'),
    ('今日、仕事を頼まれました。少し気が重いです。', '', '今日、仕事を頼まれたとき、どんなことが心に残りましたか？'),
    ('週末の当番を引き受けたことを後悔しています。', '', '「週末の当番を引き受けたこと」を後悔しているのは、どんな理由からですか？'),
    ('予定を確認せずに返事をしてしまったことを後悔しています。', '', '返事をしたとき、予定のことは頭にありましたか？'),
    ('仕事の依頼を引き受けなければよかったと思っています。', '', '「仕事の依頼を引き受けなければよかった」と思ったのは、どんな理由からですか？'),
    ('昨日、久しぶりに友達に会ったけど、なんだか寂しかったです。', '',
     '「なんだか寂しかったです」という気持ちについて、何か思い当たることはありますか？'),
    ('試験に受かりました。なぜか嬉しくありません。', '',
     '「なぜか嬉しくありません」という気持ちについて、何か思い当たることはありますか？'),
    ('私が仕事を頼まれました。少し不安です。', '', '「私が仕事を頼まれた」という場面で、どんなことが心に残りましたか？'),
    ('先輩にも仕事を頼まれました。少し不安です。', '', '先輩にも仕事を頼まれたとき、どんなことが心に残りましたか？'),
    ('私が当番を断ったことを後悔しています。', '', '「私が当番を断ったこと」を後悔しているのは、どんな理由からですか？'),
])
@pytest.mark.parametrize('operation', ('answer', 'skip', 'free'))
def test_open_interpretation_uses_the_actual_occasion(natural_questions, qdb, monkeypatch, memo, action, expected, operation):
    user, entry, _, _ = natural_questions(tier='free' if operation == 'free' else 'plus', memo=memo)
    assert 'code' not in qdb.query('update public.emotions set memo_action=$2 where id=$1', [entry, action])
    calls = []

    async def provider(request):
        body = json.loads(request.material_json)
        calls.append(body)
        text = 'そのときのことを聞かせてくださったんですね。'
        if body.get('current_answers'):
            text = '自分で決める時間がほしかったのですね。'
        return NaturalReply(text, 'synthetic-single-provider', request.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    start = run(owner.start(user, entry))
    assert run(owner.get(user, entry)) == start
    if operation == 'free':
        assert start['issued_count'] == 0 and start['pending_question'] is None
        return
    assert start['issued_count'] == 1
    question = start['pending_question']
    assert question['text'] == expected
    if operation == 'answer':
        authored = '自分で決める時間がほしかったからです。'
        final = run(answer(owner, user, start, authored))
        item, = [item for item in final['timeline'] if item['kind'] == 'ANSWER']
        assert (item['question_id'], item['text']) == (question['question_id'], authored)
        assert '自分で決める時間' in final['current_observation']['text']
    else:
        final = run(owner.action(user, start['thread_id'], action='skip', expected_revision=start['revision'],
                                 idempotency_key='skip-meaning', question_id=question['question_id']))
        assert not any(item['kind'] == 'ANSWER' for item in final['timeline'])
        assert not calls[-1].get('current_answers')
    assert (final['issued_count'], final['state'], final['pending_question']) == (1, 'COMPLETED', None)
    assert run(owner.get(user, entry)) == final and len(calls) == 2


@pytest.mark.parametrize('memo,action', [
    ('展示会で初めて案内役を頼まれました。', '受付で全員に道を説明する役だと思いました。'),
    ('同僚が展示会で初めて案内役を頼まれました。', ''),
    ('妹の話では、会計係を任されました。', ''),
    ('もし自治会で会計係を任されたらどうしよう。', ''),
    ('写真部で部長に指名されなかった。', ''),
    ('研究会の発表者に指名されました。うまく話せるか不安です。', ''),
    ('次の面接が心配でたまらない。', '質問に答えられるか不安だからです。'),
    ('来週の試験が不安でしょうがない。範囲が広いからです。', ''),
    ('父は明日の発表会が心配でたまらない。', ''),
    ('友人が「今度の会議が不安」と言いました。', ''),
    ('週末の大会が心配でしたが、今は大丈夫です。', ''),
    ('妹が転職するか今の仕事を続けるか悩んでいます。', ''),
    ('来週の当番を引き受けるか断るか迷っている。', '仕事と重なるからです。'),
    ('今年の当番を断るか断るか迷っている。', ''),
    ('週末に実家に帰るか家で休むか迷っていました。今は決めました。', ''),
    ('通勤に時間がかかるので、転職しようか迷っています。', ''),
    ('妹が週末に実家に帰ろうか迷っています。', ''),
    ('誘われると必ず断ります。', ''),
    ('会社まで歩こうか迷っています。', '運動不足を解消したいからです。'),
    ('母から頼まれたので、夕食を作ろうか迷っている。', ''),
    ('祖父が仕事を続けるか、退職するか迷っている。', ''),
    ('もし転職するなら、東京に行こうか迷っています。', ''),
    ('転職しようか迷っていません。', ''),
    ('転職しようか迷っています。通勤が大変だからです。', ''),
    ('転職しようか迷っていました。今は残ることに決めました。', ''),
    ('やっぱり転職すると決めた。', ''),
    ('明日誘われたら断ろうか迷っています。', ''),
    ('友人が誘われると断れない。', ''),
    ('職場で残業を頼まれると、なかなか断れません。', '上司を困らせたくないからです。'),
    ('手伝いを頼まれると断りづらいです。家族だからです。', ''),
    ('会社に行くか、会社に行くか迷っています。', ''),
    ('週末の約束をどうするか悩んでいます。', ''),
    ('誰に話そうか悩んでいます。', ''),
    ('明日何時に行こうか迷っています。', ''),
    ('どっちを買うか迷っている。', ''),
    ('練習時間が足りないから、伴奏を引き受けるんじゃなかった。', ''),
    ('どうせ忙しくなるから引き受けなきゃよかった。', ''),
    ('練習に間に合わなくなるので仕事を引き受けなきゃよかった。', ''),
    ('友達との約束を守れなかったから当番を引き受けなきゃよかった。', ''),
    ('引き受けるんじゃなかった。翌日も仕事だからです。', ''),
    ('引き受けるんじゃなかった。', '理由は体調が悪かったからです。'),
    ('引き受けるんじゃなかったとは思いません。', ''),
    ('引き受けたことを後悔していません。', ''),
    ('「当番を引き受けるんじゃなかった」と弟が言った。', ''),
    ('妹が引き受けたことを後悔しています。', ''),
    ('佐藤が当番を引き受けるんじゃなかった。', ''),
    ('もし頼まれていたら断らなきゃよかった。', ''),
    ('予定を確認してから返事をすればよかった。', '予定のことは考えず仕事を優先した。'),
    ('予定を確認してから返事をすればよかった。返事をしたときは予定のことを忘れていた。', ''),
    ('仕事を引き受けたこと自体はよかった。でも、予定を確認してから返事をすればよかった。', '仕事を優先すると決めていた。'),
    ('仕事を引き受けたこと自体はよかった。でも、予定を確認してから返事をすればよかったそうです。', ''),
    ('妹は仕事を引き受けたこと自体はよかった。でも、予定を確認せずに返事をしたことを後悔しています。', ''),
    ('そのとき、胸が高鳴りました。', '妹が合奏会で指揮者を任されました。'),
    ('そのとき、胸が高鳴りました。', '合奏会で指揮者を任されるかもしれません。'),
    ('そのとき、手が震えた。', 'バレー部の主将に指名された。みんなをまとめる役だと思った。'),
    ('そのとき、胸が高鳴りました。全員の音をまとめる役だと思いました。', '合奏会で指揮者を任されました。'),
    ('そのとき、妹の手が震えた。', 'バレー部の主将に指名された。'),
    ('そのとき、少し不安でした。', 'もし合奏会で指揮者を頼まれたらどうしよう。'),
    ('そのとき、少し不安でした。', '学校で佐藤が指揮者を頼まれました。'),
    ('その言葉がまだ引っかかっています。', 'コーチから練習に誘われた。'),
    ('その言葉がまだ引っかかっています。', 'コーチから「次は任せた」と言われた。部長にも「任せた」と言われた。'),
    ('その言葉がまだ引っかかっています。', '妹はコーチから「次は任せた」と言われた。'),
    ('帰宅してから、少し戸惑いました。', '顧問に「また来てね」と言われた。'),
    ('少し戸惑いました。', '顧問に「また来てね」と言われた。'),
    ('そのとき、寂しかったのはもう会えないからです。', '後輩から「助かりました」と言われた。'),
    ('異動先の人間関係が心配です。', '先輩とうまく話せないからです。'),
    ('今の職場の雰囲気が気になっています。誰も挨拶をしないからです。', ''),
    ('妹は転校先のクラスが心配です。', ''),
    ('明日の面接が不安でしたが、今は落ち着きました。', ''),
    ('テニス部を辞めようか悩んでいます。', '練習と勉強を両立できないからです。'),
    ('友人がダンスの発表会に出ようか迷っています。', ''),
    ('頼まれると断ることができない。', '仕事だからです。'),
    ('妹が会議で進行役を頼まれました。そのとき、胸が高鳴りました。', ''),
    ('会議で進行役を頼まれました。そのとき、妹の手が震えました。', ''),
    ('講演会で書記を任されました。夜になって手が震えました。', ''),
    ('講演会で書記を任されました。その直後、手が震えました。', '全員の意見を漏れなく書く役だと思いました。'),
    ('講演会で書記を任されました。その直後、手が震えました。自分には難しい仕事だと思いました。', ''),
    ('家族に「書記を任されました。そのとき手が震えました」と聞いた。', ''),
    ('もし大会で審査員を頼まれたら胸が高鳴ると思う。', ''),
    ('仕事だから断れないと思いました。', ''),
    ('仕事では頼まれると断れません。プライベートでは内容によって断ります。', ''),
    ('母が頼まれると断れない。', ''),
    ('友人は頼まれたら引き受けるものだと思っていました。', ''),
    ('友人が当番を引き受けるか迷っています。', ''),
    ('職場で頼まれると断れません。', '同僚に迷惑をかけたくないからです。'),
    ('引き受けるかどうか迷っています。', ''),
    ('妹の話では、発表会に参加するか迷っています。', ''),
    ('資料作りを断るか迷っています。自分で引き受けると決めました。', ''),
    ('委員を引き受けるか悩んでいます。', '日程の重なりが気になっているからです。'),
    ('上司に「任せるよ」と言われて、少し不安でした。初めてだったからです。', ''),
    ('上司に「任せるよ」と言われて、少し不安でした。', 'その理由は、期限が明日だからです。'),
    ('上司に「任せるよ」と言われて、少し不安でした。', '不安を消すために予定を立てました。'),
    ('上司に「任せるよ」と言われて嬉しかったです。', ''),
    ('母が「大丈夫だよ」と言われて少し不安でした。', ''),
    ('家族から「少し不安でした」と言われました。', ''),
    ('妹は「手伝うよ」と言われて少し戸惑ったそうです。', ''),
    ('妹が仕事を断ったことを後悔しています。', ''),
    ('いとこが当番を断ったことを後悔しています。', ''),
    ('佐藤が当番を断ったことを後悔しています。', ''),
    ('伯父は仕事を頼まれました。少し不安です。', ''),
    ('週末の当番を引き受けたことを後悔しています。家族との予定があったからです。', ''),
    ('来週の発表会に誘われたら不安になりそうです。', ''),
    ('「任せるよ」と言われた友人が少し不安でした。', ''),
    ('先輩に相談されました。別の出来事で気が重いです。', ''),
    ('仕事の依頼を引き受けなければよかったと思っていません。', ''),
    ('試験に受かりました。とてもうれしかったです。', ''),
    ('試験に受かりました。なぜか寂しかったです。', '友人と離れるからです。'),
    ('妹が試験に受かりました。なぜか寂しかったです。', ''),
])
def test_does_not_infer_an_open_meaning_from_a_known_cause_or_someone_else(natural_questions, monkeypatch, qdb, memo, action):
    user, entry, _, _ = natural_questions(tier='plus', memo=memo)
    assert 'code' not in qdb.query('update public.emotions set memo_action=$2 where id=$1', [entry, action])

    async def provider(request):
        return NaturalReply('お話しくださったことを受け取りました。', 'synthetic-single-provider', request.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    result = run(owner.start(user, entry))
    assert result['issued_count'] == 0 and result['pending_question'] is None
    assert run(owner.get(user, entry)) == result


@pytest.mark.parametrize('memo,pattern,expected,authored', [
    ('明日何時に行こうか迷っています。', '_PENDING_CHOICE',
     '明日何時に行こうかどうか、決めるうえで何が気になっていますか？', '通勤時間と重なるのが気になります。'),
    ('友人に電話するかメールするか迷っている。', '_UNSPLIT_DECISION',
     '「友人に電話するかメールする」かどうか、決めるうえで何が気になっていますか？', '友人の仕事中に邪魔しないか気になります。'),
])
def test_an_already_issued_choice_still_accepts_an_answer(
        natural_questions, monkeypatch, memo, pattern, expected, authored):
    from cocolon_meaning_experience_engine import emlis_question

    user, entry, _, _ = natural_questions(tier='plus', memo=memo)

    async def provider(request):
        return NaturalReply('お話しくださったことを受け止めました。', 'synthetic-single-provider', request.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    with monkeypatch.context() as old:
        old.setattr(emlis_question, '_pending_decision', lambda text, **_: getattr(emlis_question, pattern).fullmatch(text))
        start = run(owner.start(user, entry))
        assert start['issued_count'] == 1
        assert start['pending_question']['text'] == expected
    assert run(owner.get(user, entry)) == start
    final = run(answer(owner, user, start, authored))
    assert final['state'] == 'COMPLETED' and final['issued_count'] == 1
    assert run(owner.get(user, entry)) == final


@pytest.mark.parametrize(('memo', 'expected'), [
    ('友人に誘われました、少し不安でした。', '友人に誘われて、少し不安だったのですね。'),
    ('友人に誘われたけど、なぜか寂しかったんです。', '友人に誘われたけど、なぜか寂しかったのですね。'),
    ('上司に「任せるよ」と言われて、少し不安でした。', '上司に「任せるよ」と言われて、少し不安だったのですね。'),
    ('友達から「大丈夫だよ」って言われたけど、なぜか寂しかった。', '友達から「大丈夫だよ」って言われたけど、なぜか寂しかったのですね。'),
    ('同僚に「手伝うよ」と言われました。なんとなく引っかかっています。', '同僚に「手伝うよ」と言われて、なんとなく引っかかっているのですね。'),
    ('今日、友人に誘われて少し戸惑いました。', '今日、友人に誘われて少し戸惑ったのですね。'),
    ('先輩に手伝いを頼まれて、少し不安でした。', '先輩に手伝いを頼まれて、少し不安だったのですね。'),
    ('後輩に相談されました。少しモヤモヤしました。', '後輩に相談されて、少しモヤモヤしたのですね。'),
    ('今日、仕事を頼まれました。少し気が重いです。', '今日、仕事を頼まれて、少し気が重いのですね。'),
    ('週末の当番を引き受けたことを少し後悔しています。', '「週末の当番を引き受けたこと」を少し後悔しているのですね。'),
    ('予定を確認せずに返事をしてしまったことを後悔しています。', '「予定を確認せずに返事をしてしまったこと」を後悔しているのですね。'),
    ('仕事の依頼を引き受けなければよかったと思っています。', '「仕事の依頼を引き受けなければよかった」と思っているのですね。'),
    ('昨日、久しぶりに友達に会ったけど、なんだか寂しかったです。', '昨日、久しぶりに友達に会ったけど、なんだか寂しかったのですね。'),
    ('試験に受かりました。なぜか嬉しくありません。', '試験に受かりましたね。なぜか嬉しくないという気持ちを、Emlisは受け取りました。'),
])
def test_pre_question_never_fills_in_the_missing_interpretation(memo, expected):
    from cocolon_meaning_experience_engine.natural_reply import (
        NaturalReplyInput, QWEN_9B_NATURAL_ALIAS, SOURCE_CONTEXT_VERSION, preserve_plus_initial_separate_action,
    )

    def response(stage, draft):
        writer = {'records': [{'scope': 'CURRENT_INPUT'}], 'source_context_version': SOURCE_CONTEXT_VERSION,
                  'response_purpose': {'stage': stage}}
        request = NaturalReplyInput('source', json.dumps({'current': {'memo': memo}}),
                                    writer_material_json=json.dumps(writer))
        reply = NaturalReply(draft, QWEN_9B_NATURAL_ALIAS, 'source')
        return preserve_plus_initial_separate_action(reply, request).text

    draft = '伝えてくださったのですね。責任や期待を背負っていた証拠ですね。'
    assert response('PRE_QUESTION', draft) == expected
    assert response('PRE_QUESTION', expected) == expected
    assert response('REFINED', draft) == draft


@pytest.mark.parametrize('tier,memo,feeling,strength,issued,draft,expected', [
    ('plus', '隣の駅まで歩こうか迷ってる。', '平穏', 'medium', 1,
     '隣駅の駅まで歩くかどうか、その選択に揺れているのを感じました。',
     '隣の駅まで歩こうか迷っていて、穏やかな気持ちもあるのですね。'),
    ('plus', '通勤に時間がかかるので、転職しようか迷っています。', '不安', 'medium', 0,
     '今の状況が心身の負担になっていることが伝わってきます。',
     '通勤に時間がかかるので、転職しようか迷っているのですね。不安な気持ちも、Emlisは受け止めています。'),
    ('plus', '妹が週末に実家に帰ろうか迷っています。', '不安', 'medium', 0,
     '妹が心を揺らし、決断に伴う不安があなたにもあるのですね。',
     '妹さんは、週末に実家に帰ろうか迷っているのですね。あなたが不安な気持ちでいることも、Emlisに伝わりました。'),
    ('free', '友達に本当の気持ちを伝えようか悩んでいます。', '不安', 'strong', 0,
     'その不安が強いのは、とても大切なことを伝えようとしているからでしょう。',
     '友達に本当の気持ちを伝えようか悩んでいるのですね。とても不安な気持ちも、Emlisは受け止めています。'),
    ('free', '職場で残業を頼まれると、なかなか断れません。', '不安', 'strong', 0,
     '残業を頼まれた時の葛藤が、今も残っているのですね。',
     '職場で残業を頼まれると、なかなか断れないのですね。とても不安な気持ちも、Emlisは受け止めています。'),
])
def test_decision_preserves_person_reason_and_selection(
        natural_questions, qdb, monkeypatch, tier, memo, feeling, strength, issued, draft, expected):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, entry, _, _ = natural_questions(tier=tier, memo=memo)
    details = json.dumps([dict(type=feeling, strength=strength)])
    assert 'code' not in qdb.query(
        'update public.emotions set emotions=$2, emotion_details=$3 where id=$1', [entry, [feeling], details])

    async def provider(request):
        return NaturalReply(draft, provider.model, request.source_prefix_ref)

    provider.model = QWEN_9B_NATURAL_ALIAS
    owner = _active_application_owner(monkeypatch, provider, 'paid')
    result = run(owner.start(user, entry))
    assert result['current_observation']['text'] == expected
    assert result['issued_count'] == issued
    assert run(owner.get(user, entry)) == result


@pytest.mark.parametrize('memo,action,feeling,authored,draft,refined,skipped', [
    ('来週の当番を引き受けるか断るか迷っている。', '', '不安', '家族と過ごす時間を大事にしたいです。',
     '家族を優先した決断に、あなたの大切な気持ちが表れています。',
     '来週の当番を引き受けるか、断るか迷っているのですね。家族と過ごす時間を大事にしたいというお気持ちが、Emlisにも伝わりました。',
     '来週の当番を引き受けるか、断るか迷っているのですね。不安な気持ちも、Emlisは受け止めています。'),
    ('次の面接が心配でたまらない。', '', '不安', '知らない質問に答えられるかが心配です。',
     'その恐怖が一番重く、中程度の不安を感じているのですね。',
     '次の面接のことで、知らない質問に答えられるか、心配なのですね。Emlisは、その不安が少しでも和らぐことを願っています。',
     '次の面接が心配なのですね。Emlisは、その不安が少しでも和らぐといいなと思っています。'),
    ('新しい職場のことを考えると不安になる。', '', '不安', '先輩に相談できるかが不安です。',
     'まだ始まったばかりの新しい環境に対して、中程度の不安を抱えているのですね。',
     '新しい職場のことで、先輩に相談できるか、不安なのですね。Emlisは、その不安が少しでも和らぐことを願っています。',
     '新しい職場のことを考えると、不安なのですね。Emlisは、その不安が少しでも和らぐといいなと思っています。'),
    ('転職しようか迷っています。', '', '不安', '今の職場の人たちと離れるのが寂しいからです。',
     '迷いの重さに、あなたの本音を感じました。',
     '今の職場の人たちと離れるのが寂しいから、転職しようか迷っているのですね。Emlisにお話しくださってありがとうございます。',
     '転職しようか迷っているのですね。不安な気持ちも、Emlisは受け止めています。'),
    ('家で仕事をするか、会社に行くか迷っています。', '', '不安', '家だと集中できるけど、会社だとすぐに相談できるからです。',
     'そのバランスに悩み、重要な課題を抱えているのですね。',
     '家だと集中できるけど、会社だとすぐに相談できるのですね。どちらにしようか迷っている理由が、Emlisにも伝わりました。',
     '家で仕事をするか、会社に行くか迷っているのですね。不安な気持ちも、Emlisは受け止めています。'),
    ('職場で残業を頼まれると、なかなか断れません。', '', '不安', '仕事だからというより、上司に頼まれると断れません。',
     '断れない葛藤が、人間関係や自分自身への期待と深く結びついているのですね。',
     '仕事だからというより、上司に頼まれると断れないのですね。その違いを教えてくださって、ありがとうございます。',
     '職場で残業を頼まれると、なかなか断れないのですね。不安な気持ちも、Emlisは受け止めています。'),
    ('引き受けるんじゃなかった。', '', '悲しみ', '週末に家族と過ごせなくなったからです。',
     'もしも引き受けなかったらと、深い悲しみを抱えているのですね。',
     '「引き受けるんじゃなかった」と思ったのは、週末に家族と過ごせなくなったからなのですね。悲しいお気持ちも、Emlisに伝わりました。',
     '引き受けたことを悔やんでいて、悲しいのですね。'),
    ('仕事を引き受けたこと自体はよかった。でも、予定を確認せずに返事をしたことを後悔しています。',
     '', '悲しみ', 'そのときは予定のことを考えていませんでした。',
     '仕事を引き受けた喜びと、予定の確認を忘れたことで後悔しているのですね。',
     '返事をしたときは、予定のことを考えていなかったのですね。仕事を引き受けてよかったという思いも、Emlisは心に留めています。',
     '仕事を引き受けたこと自体はよかったけれど、予定を確認せずに返事をしたことは後悔しているのですね。'),
    ('予定を確認してから返事をすればよかった。', '土曜日の当番を引き受けた。', '不安',
     '予定のことは頭にありましたが、当番を優先しました。',
     '当番への責任から返事を遅らせてしまったことで、不安を感じたのですね。',
     '予定は頭にあって、当番を優先したのですね。返事の前に予定を確かめておきたかったというお気持ちも、Emlisに伝わりました。',
     '返事をする前に予定を確認しておけばよかったと思っているのですね。不安な気持ちも、Emlisに伝わりました。'),
])
@pytest.mark.parametrize('skip', (False, True))
def test_decision_followup_preserves_the_answer_or_leaves_the_reason_open(
        natural_questions, qdb, monkeypatch, memo, action, feeling, authored, draft, refined, skipped, skip):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, entry, _, _ = natural_questions(tier='plus', memo=memo)
    details = json.dumps([dict(type=feeling, strength='medium')])
    assert 'code' not in qdb.query(
        'update public.emotions set memo_action=$2, emotions=$3, emotion_details=$4 where id=$1',
        [entry, action, [feeling], details])
    calls = []

    async def provider(request):
        calls.append(json.loads(request.material_json))
        return NaturalReply(draft, provider.model, request.source_prefix_ref)

    provider.model = QWEN_9B_NATURAL_ALIAS
    owner = _active_application_owner(monkeypatch, provider, 'paid')
    start = run(owner.start(user, entry))
    assert start['issued_count'] == 1 and run(owner.get(user, entry)) == start
    if skip:
        final = run(owner.action(user, start['thread_id'], action='skip', expected_revision=start['revision'],
                                 idempotency_key='skip-regret', question_id=start['pending_question']['question_id']))
    else:
        final = run(answer(owner, user, start, authored))
    assert [row['text'] for row in calls[-1]['current_answers']] == ([] if skip else [authored])
    assert final['current_observation']['text'] == (skipped if skip else refined)
    assert final['state'] == 'COMPLETED' and final['issued_count'] == 1 and final['pending_question'] is None
    assert run(owner.get(user, entry)) == final and len(calls) == 2


@pytest.mark.parametrize('feelings,issued', [
    (['不安'], 1), (['喜び', '不安'], 1), (['不安', '喜び'], 1), (['喜び'], 0), (['平穏'], 0),
])
def test_role_image_uses_selected_uncertainty_without_requiring_a_physical_reaction(
        natural_questions, qdb, monkeypatch, feelings, issued):
    user, entry, _, _ = natural_questions(tier='plus', memo='自治会で初めて会計係を任されました。')
    details = json.dumps([dict(type=feeling, strength='weak' if feeling == '不安' else 'strong')
                          for feeling in feelings])
    assert 'code' not in qdb.query(
        'update public.emotions set emotions=$2, emotion_details=$3 where id=$1', [entry, feelings, details])

    async def provider(request):
        return NaturalReply('初めて会計係を任されたのですね。', 'synthetic-single-provider',
                            request.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    start = run(owner.start(user, entry))
    assert start['issued_count'] == issued
    assert run(owner.get(user, entry)) == start
    if not issued:
        assert start['pending_question'] is None
        return
    question = start['pending_question']
    assert question['text'] == '「会計係」と聞いて、どんなことをイメージしましたか？'
    authored = '会費を一人で管理する役だと思いました。'
    completed = run(answer(owner, user, start, authored))
    assert completed['state'] == 'COMPLETED' and completed['pending_question'] is None
    assert run(owner.get(user, entry)) == completed
    item, = [item for item in completed['timeline'] if item['kind'] == 'ANSWER']
    assert (item['question_id'], item['text']) == (question['question_id'], authored)
