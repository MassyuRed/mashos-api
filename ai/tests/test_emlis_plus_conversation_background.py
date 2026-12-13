"""A direct remark, an unexplained reaction and a regretted choice need different questions."""
import json

import pytest

from cocolon_meaning_experience_engine.natural_reply import NaturalReply
from cocolon_meaning_experience_engine.emlis_question import legacy_question_prompt
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import _active_application_owner
from test_emlis_natural_reply_application import _pre_rollout_application_owner, _archived_text
from test_emlis_q2_application import answer, run


@pytest.mark.parametrize('memo,action,expected', [
    ('そのとき、なぜか寂しかった。', '古い写真を見た。',
     '古い写真を見たときの「なぜか寂しかった」という気持ちについて、何か思い当たることはありますか？'),
    ('そのとき、なんとなくモヤモヤしました。', '日記を書きました。',
     '日記を書いたときの「なんとなくモヤモヤしました」という気持ちについて、何か思い当たることはありますか？'),
    ('その後、なぜか不安になった。', '資料を提出した。',
     '資料を提出した後の「なぜか不安になった」という気持ちについて、何か思い当たることはありますか？'),
    ('そのあと、なぜか悲しかった。', '後輩にメールを送った。',
     '後輩にメールを送ったあとの「なぜか悲しかった」という気持ちについて、何か思い当たることはありますか？'),
    ('なんだか落ち着かない。', '靴を磨いた。',
     '「なんだか落ち着かない」という気持ちについて、何か思い当たることはありますか？'),
    ('なぜか寂しかった。', '手帳を開いた。',
     '「なぜか寂しかった」という気持ちについて、何か思い当たることはありますか？'),
    ('なぜか気が重かった。', '日記を書いた。',
     '「なぜか気が重かった」という気持ちについて、何か思い当たることはありますか？'),
    ('なんとなくモヤモヤしています。', '部屋を掃除した。',
     '「なんとなくモヤモヤしています」という気持ちについて、何か思い当たることはありますか？'),
    ('友人に手紙を書いたとき、なぜか不安になった。', '',
     '友人に手紙を書いたときの「なぜか不安になった」という気持ちについて、何か思い当たることはありますか？'),
    ('資料を提出したあと、なんだかすっきりしない。', '',
     '資料を提出したあとの「なんだかすっきりしない」という気持ちについて、何か思い当たることはありますか？'),
    ('古い日記を読んだとき、なぜか悲しかった。', '',
     '古い日記を読んだときの「なぜか悲しかった」という気持ちについて、何か思い当たることはありますか？'),
    ('駅まで歩いたあと、なんとなく落ち着かなかった。', '',
     '駅まで歩いたあとの「なんとなく落ち着かなかった」という気持ちについて、何か思い当たることはありますか？'),
    ('その直後、なぜか心配になりました。', '先生にメールを送りました。',
     '先生にメールを送った直後の「なぜか心配になりました」という気持ちについて、何か思い当たることはありますか？'),
    ('そのあと、なんとなく寂しくなった。', '机を片付けた。',
     '机を片付けたあとの「なんとなく寂しくなった」という気持ちについて、何か思い当たることはありますか？'),
    ('なんとなく不安です。', '洗濯物を畳んだ。',
     '「なんとなく不安です」という気持ちについて、何か思い当たることはありますか？'),
    ('コーヒーを飲んだあと、なんとなく気が重かった。', '',
     'コーヒーを飲んだあとの「なんとなく気が重かった」という気持ちについて、何か思い当たることはありますか？'),
    ('試合に勝ったのに、なんだかすっきりしない。', '',
     '「なんだかすっきりしない」という気持ちについて、何か思い当たることはありますか？'),
    ('試験に合格したのに、なんだか気が晴れません。', '',
     '「なんだか気が晴れません」という気持ちについて、何か思い当たることはありますか？'),
    ('会議で提案したのに、なぜか落ち着かなかった。', '',
     '「なぜか落ち着かなかった」という気持ちについて、何か思い当たることはありますか？'),
    ('発表が終わったのに、なんだかそわそわしています。', '',
     '「なんだかそわそわしています」という気持ちについて、何か思い当たることはありますか？'),
    ('引っ越しを終えました。なぜだか落ち着きません。', '',
     '「なぜだか落ち着きません」という気持ちについて、何か思い当たることはありますか？'),
    ('同僚に「今度話そうね」と言われて、なぜか落ち着かない。', '',
     '「今度話そうね」という言葉を、どう受け取りましたか？'),
    ('先輩に「前よりいいね」と言われて、なんとなくモヤモヤする。', '',
     '「前よりいいね」という言葉を、どう受け取りましたか？'),
    ('上司に「手伝うよ」と言われて、安心できなかった。', '', '「手伝うよ」という言葉を、どう受け取りましたか？'),
    ('友達に「また会おうね」と言われて、なんだか気が晴れない。', '', '「また会おうね」という言葉を、どう受け取りましたか？'),
    ('友達に「大丈夫だよ」と言われたけど、少しざわざわする。', '', '「大丈夫だよ」という言葉を、どう受け取りましたか？'),
    ('先生に「一緒にやろう」と言われた。なぜかそわそわする。', '', '「一緒にやろう」という言葉を、どう受け取りましたか？'),
    ('母に連絡するかしないか迷っている。', '', '母に連絡するかどうかを決めるとき、何を大事にしたいですか？'),
    ('夏の大会に出るか出ないか悩んでいる。', '', '夏の大会に出るかどうかを決めるとき、何を大事にしたいですか？'),
    ('週末の朗読会に参加するかしないか迷っています。', '',
     '週末の朗読会に参加するかどうかを決めるとき、何を大事にしたいですか？'),
    ('上司に相談するか、しないか迷っています。', '', '上司に相談するかどうかを決めるとき、何を大事にしたいですか？'),
    ('同窓会に行くか行かないかまだ決められません。', '', '同窓会に行くかどうかを決めるとき、何を大事にしたいですか？'),
    ('説明会の資料を送るか送らないか迷っている。', '', '説明会の資料を送るかどうかを決めるとき、何を大事にしたいですか？'),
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
    ('応募を見送ったのに、なぜか安心しました。', '', '「なぜか安心しました」という気持ちについて、何か思い当たることはありますか？'),
    ('そのとき、なぜか嬉しかった。', '練習風景の写真を見た。', '練習風景の写真を見たときの「なぜか嬉しかった」という気持ちについて、何か思い当たることはありますか？'),
    ('先生に「無理しないで」と言われて、なぜか嬉しかった。', '', '「無理しないで」という言葉を、どう受け取りましたか？'),
    ('予定を確認してから返事をすればよかった。', '休日出勤を引き受けました。', '返事をしたとき、予定のことは頭にありましたか？'),
    ('予定を確認してから返事をすればよかった。', '残業を引き受けました。', '返事をしたとき、予定のことは頭にありましたか？'),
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
    assert start['current_observation'] is None and not calls
    question = start['pending_question']
    assert legacy_question_prompt(question['text']) == expected
    assert 'どんなことが心に残りましたか' not in question['text']
    assert 'という気持ちについて、何か思い当たること' not in question['text']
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
    assert run(owner.get(user, entry)) == final and len(calls) == 1


@pytest.mark.parametrize('memo,action', [
    ('明日手紙を書いたとき、なぜか寂しかった。', ''),
    ('友人に手紙を書こうとしたとき、なぜか悲しかった。', ''),
    ('寂しくて写真を見たとき、なぜか悲しかった。', ''),
    ('疲れているから机を片付けたあと、なぜか悲しかった。', ''),
    ('そのとき、なぜか寂しかった。', '姉が古い写真を見た。'),
    ('なんだか落ち着かない。', '友人からの連絡を待っているからです。'),
    ('資料を提出したあと、なんだかすっきりしない。宛先が違っていたからだ。', ''),
    ('そのとき、なぜか寂しかった。', '来週、古い写真を見る予定です。'),
    ('そのとき、なぜか寂しかった。', '古い写真を見たかった。'),
    ('そのとき、なぜか寂しかった。', '古い写真を見なかった。'),
    ('そのとき、なぜか寂しかった。', '日記を書いた。写真も見た。'),
    ('そのとき、なぜか寂しかった。', '久しぶりだったから写真を見た。'),
    ('そのとき、なぜか寂しかった。今は平気です。', '写真を見た。'),
    ('そのとき、姉はなぜか寂しかった。', '写真を見た。'),
    ('なぜか寂しかった。', '父が日記を書いた。'),
    ('なんだか気が重い。', '家族に「仕事を休む」と言われた。'),
    ('なぜか悲しかった。', '来年引っ越しをしたい。'),
    ('なんだか落ち着かない。', '母は昨日、靴を磨いた。'),
    ('なんとなくモヤモヤしています。', '今日は食器を洗うつもりです。'),
    ('友達が手紙を書いたとき、なぜか不安になった。', ''),
    ('「写真を見たとき、なぜか寂しかった」と母が話した。', ''),
    ('試験に落ちたので手紙を書いたとき、なぜか寂しかった。', ''),
    ('写真を見たあと、なぜか悲しかった。', '昔が懐かしいからです。'),
    ('写真を見たとき、なぜか悲しかった。今は落ち着いた。', ''),
    ('家を出たとき、嬉しかった。', ''),
    ('もし手紙を書いたとき、なぜか悲しかった。', ''),
    ('試合に勝ったのに、なんだかすっきりしない。', '最後のミスが心に残っているからです。'),
    ('試験に合格したのに、なんだか気が晴れません。合格後の費用が心配だからです。', ''),
    ('妹が大会で入賞したのに、なぜか喜べなかった。', ''),
    ('試合に勝ったのに、なんだかすっきりしないと友人が言った。', ''),
    ('優勝したのに、なぜか安心できなかった。今は落ち着いた。', ''),
    ('試合に勝って、やっとすっきりした。', ''),
    ('同僚に「今度話そうね」と言われて、なぜか落ち着かない。', '仕事のミスを指摘されると思いました。'),
    ('「試験に受かったのに、なんだか落ち着かない」と妹に言われた。', ''),
    ('母が「まだだよ」と言われて、なぜか落ち着かない。', ''),
    ('先輩に「任せるよ」と言われて安心した。', ''),
    ('引っ越しを終えました。なぜだか落ち着きません。', 'まだ片付けが残っているからです。'),
    ('姉が母に連絡するかしないか迷っている。', ''),
    ('母に連絡するかしないか迷っている。', '寝ていたら起こしてしまうからです。'),
    ('母に連絡するか出ないか迷っています。', ''),
    ('行くか行かないか迷っている。', ''),
    ('母に連絡しないか迷っている。', ''),
    ('母に連絡するかしないか、もう決めました。', ''),
    ('雨が降るか降らないかで悩んでいる。', ''),
    ('体調が悪いので明日の会議に行くか行かないか迷っている。', ''),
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
    ('無事に帰れたので安心しました。', ''),
    ('練習風景の写真を見たとき、嬉しかった。', ''),
    ('妹はなぜか安心した。', ''),
    ('予定を確認してから返事をすればよかった。', '上司に休日出勤を頼まれた。'),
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

    owner = _pre_rollout_application_owner(monkeypatch, provider, 'paid')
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
    owner = _pre_rollout_application_owner(monkeypatch, provider, 'paid')
    result = run(owner.start(user, entry))
    assert _archived_text(owner, user, entry, result) == expected
    assert result['issued_count'] == issued
    assert run(owner.get(user, entry)) == result


@pytest.mark.parametrize('memo,action,feeling,authored,draft,refined,skipped', [
    ('そのとき、なぜか寂しかった。', '古い写真を見た。', '悲しみ', '一緒に写っている友達と長く会えていないからです。',
     '昔の懐かしさや後悔もあったのですね。',
     '古い写真を見たときに寂しかったのは、一緒に写っている友達と長く会えていないからなのですね。'
     '悲しいお気持ちも聞かせてくださって、ありがとうございます。',
     '古い写真を見たとき、なぜか寂しかったのですね。悲しいお気持ちも、Emlisは受け止めています。'),
    ('なんだか落ち着かない。', '靴を磨いた。', '不安', '友人からの連絡を待っているからです。',
     '靴を磨いたその瞬間、落ち着かなかったのですね。',
     '落ち着かないのは、友人からの連絡を待っているからなのですね。靴を磨いたというお話も、不安なお気持ちも、Emlisに伝わりました。',
     '靴を磨いたのですね。「なんだか落ち着かない」という言葉も、不安なお気持ちも、Emlisは受け止めています。'),
    ('友人に手紙を書いたとき、なぜか不安になった。', '', '不安', '宛先を間違えた気がしたからです。',
     '宛先を間違えたことがきっかけで強い不安を感じたのですね。',
     '友人に手紙を書いたときに不安になったのは、宛先を間違えた気がしたからなのですね。'
     'そのときのことを、理由まで聞かせてくださってありがとうございます。',
     '友人に手紙を書いたとき、なぜか不安になったのですね。不安なお気持ちも、Emlisは受け止めています。'),
    ('試合に勝ったのに、なんだかすっきりしない。', '', '不安', '最後のミスが心に残っているからです。',
     '勝った喜びよりも大きな悔しさがあるのですね。',
     '試合に勝ったのに、なんだかすっきりしないのは、最後のミスが心に残っているからなのですね。'
     '不安なお気持ちも一緒に聞かせてくださって、ありがとうございます。',
     '試合に勝ったのに、なんだかすっきりしないのですね。不安な気持ちも、Emlisは受け止めています。'),
    ('同僚に「今度話そうね」と言われて、なぜか落ち着かない。', '', '不安', '仕事のミスを指摘されると思いました。',
     'その言葉がご自身への評価として重く響いてしまったのかもしれません。',
     '同僚に「今度話そうね」と言われて、仕事のミスを指摘されると思ったのですね。'
     '「なぜか落ち着かない」という言葉も、不安な気持ちも、Emlisに伝わりました。',
     '同僚に「今度話そうね」と言われて、なぜか落ち着かないのですね。不安な気持ちも、Emlisは受け止めています。'),
    ('母に連絡するかしないか迷っている。', '', '不安', '母がゆっくり休める時間を大切にしたいです。',
     'お母さんの休息を最優先に、連絡しないことを決めたのですね。その迷いの重さが伝わってきました。',
     'お母さんに連絡するかどうか迷っているのですね。「母がゆっくり休める時間を大切にしたい」という思いが、Emlisにも伝わりました。',
     'お母さんに連絡するかどうか迷っているのですね。不安な気持ちも、Emlisは受け止めています。'),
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
    assert start['current_observation'] is None and not calls
    if skip:
        final = run(owner.action(user, start['thread_id'], action='skip', expected_revision=start['revision'],
                                 idempotency_key='skip-regret', question_id=start['pending_question']['question_id']))
    else:
        final = run(answer(owner, user, start, authored))
    assert [row['text'] for row in calls[-1]['current_answers']] == ([] if skip else [authored])
    assert final['current_observation']['text'] == (skipped if skip else refined)
    assert final['state'] == 'COMPLETED' and final['issued_count'] == 1 and final['pending_question'] is None
    assert run(owner.get(user, entry)) == final and len(calls) == 1


@pytest.mark.parametrize('plan,memo,action,draft,expected', [
    ('plus', 'なんだか落ち着かない。', '友人からの連絡を待っているからです。',
     '心待ちにしていた連絡が来なくて寂しいのですね。',
     '落ち着かないのは、友人からの連絡を待っているからなのですね。少し不安なお気持ちも聞かせてくださって、ありがとうございます。'),
    ('plus', '資料を提出したあと、なんだかすっきりしない。宛先が違っていたからだ。', '',
     '資料を提出したその瞬間に、疲れがどっと出たのですね。',
     '資料を提出したあとにすっきりしないのは、宛先が違っていたからなのですね。少し不安なお気持ちも聞かせてくださって、ありがとうございます。'),
    ('free', 'そのあと、なぜか気が重かった。', '古い日記を読んだ。',
     '古い日記を読んだその瞬間、懐かしさがあふれたのですね。',
     '古い日記を読んだあと、なぜか気が重かったのですね。少し不安なお気持ちも、Emlisは受け止めています。'),
    ('plus', '試合に勝ったのに、なんだかすっきりしない。', '最後のミスが心に残っているからです。',
     '勝てた喜びよりも、その瞬間の悔しさが消えないままなのですね。',
     '試合に勝ったのに、なんだかすっきりしないのは、最後のミスが心に残っているからなのですね。'
     '少し不安なお気持ちも一緒に聞かせてくださって、ありがとうございます。'),
    ('plus', '同僚に「今度話そうね」と言われて、なぜか落ち着かない。', '仕事のミスを指摘されると思いました。',
     '同僚の言葉にふれ、体が緊張してしまったのですね。',
     '同僚に「今度話そうね」と言われて、仕事のミスを指摘されると思ったのですね。'
     '「なぜか落ち着かない」という言葉も、少し不安な気持ちも、Emlisに伝わりました。'),
    ('free', '週末の朗読会に参加するかしないか迷っています。', '',
     '朗読会への不安は弱めですが、それでも心に残っているのですね。',
     '週末の朗読会に参加するかどうか迷っているのですね。少し不安な気持ちも、Emlisは受け止めています。'),
])
def test_written_explanation_or_free_decision_requires_no_question(
        natural_questions, qdb, monkeypatch, plan, memo, action, draft, expected):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, entry, _, _ = natural_questions(tier=plan, memo=memo)
    assert 'code' not in qdb.query(
        'update public.emotions set memo_action=$2, emotions=$3, emotion_details=$4 where id=$1',
        [entry, action, ['不安'], json.dumps([dict(type='不安', strength='weak')])])

    async def provider(request):
        return NaturalReply(draft, provider.model, request.source_prefix_ref)

    provider.model = QWEN_9B_NATURAL_ALIAS
    owner = _active_application_owner(monkeypatch, provider, 'paid')
    start = run(owner.start(user, entry))
    assert start['issued_count'] == 0 and start['pending_question'] is None
    assert start['current_observation']['text'] == expected
    assert run(owner.get(user, entry)) == start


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


@pytest.mark.parametrize('memo,fields', [
    ('そのとき、なぜか気が重かった。', ('memo_action', 'memo')),
    ('なぜか気が重かった。', ('memo',)),
])
def test_action_can_locate_a_reaction_but_is_not_the_target_of_its_reason(
        natural_questions, qdb, monkeypatch, memo, fields):
    from cocolon_meaning_experience_engine.emlis_answer_update import (
        build_updated_grounded_plan, prepare_emlis_meaning,
    )
    from emlis_thread_service import _request

    user, entry, _, _ = natural_questions(tier='plus', memo=memo)
    assert 'code' not in qdb.query('update public.emotions set memo_action=$2 where id=$1', [entry, '手帳を開いた。'])

    async def provider(request):
        return NaturalReply('お話を聞かせてくださったのですね。', 'synthetic-single-provider', request.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    start = run(owner.start(user, entry))
    final = run(answer(owner, user, start, '来週の締め切りが気になったからです。'))
    assert final['meaning_updated'] and run(owner.get(user, entry)) == final
    snapshot = run(owner.store.read(user, input_id=entry))
    checkpoint, = [event['payload'] for event in snapshot['events'] if event['kind'] == 'MEANING_UPDATE']
    prepared = prepare_emlis_meaning(_request(snapshot, checkpoint_ref=checkpoint['checkpoint_id']))
    decision = prepared.thread.control.question_control_context.pending_question.decision
    sources = prepared.thread.resolver()
    original = {n.source_fields[0]: n for n in prepared.original_plan.nuclei}
    assert decision.supporting_evidence_refs == tuple(
        sources.qualified_ref(original[field].source_span_ids[0]).evidence.evidence_id for field in fields)
    assert decision.affected_meaning_refs == (original['memo'].nucleus_id,)
    relation, = [r for r in build_updated_grounded_plan(prepared).relations if r.type == 'user_stated_cause']
    assert relation.from_nucleus_id == prepared.accepted_nuclei[0].nucleus_id
    assert relation.to_nucleus_id == original['memo'].nucleus_id


@pytest.mark.parametrize('tier,generated,accepted', [
    ('plus', '手帳を開いたその瞬間、なぜか寂しさを感じていたんですね。\n'
     'その「なぜか」という、理由がまだ見えないままの寂しさを、Emlis は確かに受け取りました。\n'
     '手帳という何らかの記録や未来への約束を前にした時、ふと立ち止まるような、静かな孤独感だったのでしょうか。\n'
     '今はその気持ちのままで構いません。', True),
    ('plus', '寂しかったのですね。何か気になりましたか？お話しくださってありがとうございます。', True),
    ('plus', '何か気になりましたか？寂しかったのですね。', False),
    ('plus', '寂しかったのですね。何か気になりましたか？何がありましたか。お話を聞きました。', False),
    ('plus', '寂しかったのですね。「何がありましたか？」と聞きたいです。', False),
    ('plus', '「何がありましたか？」と聞いたのですね。寂しかったのですか？お話を聞きました。', False),
    ('plus', '寂しかったのですね。何がありましたか？「話してくださってありがとうございます。', False),
    ('plus', '寂しかったのですね。何がありましたか？まだ途中の', False),
    ('plus', '寂しかったのですね。何がありましたか？\x01聞かせていただきました。', False),
    ('free', '寂しかったのですね。何か気になりましたか？お話しくださってありがとうございます。', False),
])
def test_only_a_complete_plus_opening_survives_a_model_question_and_closing(
        natural_questions, qdb, monkeypatch, tier, generated, accepted):
    import httpx
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    user, entry, _, _ = natural_questions(tier=tier, memo='なぜか寂しかった。')
    assert 'code' not in qdb.query(
        "update public.emotions set memo_action='手帳を開いた。', emotions=array['悲しみ'], emotion_details=$2 where id=$1",
        [entry, json.dumps([dict(type='悲しみ', strength='weak')])])
    calls = []

    def complete(request):
        calls.append(request)
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': generated}}]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(complete))
    owner = _pre_rollout_application_owner(monkeypatch, source, 'paid')
    start = run(owner.start(user, entry))
    snapshot = run(owner.store.read(user, input_id=entry))
    receipts = [event['payload']['reply']['text'] for event in snapshot['events']
                if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    assert len(calls) == 1
    if not accepted:
        assert start['state'] == 'RESPONSE_FAILED' and start['issued_count'] == 0 and not receipts
        return
    assert start['state'] == 'AWAITING_ANSWER' and start['issued_count'] == 1
    assert start['pending_question']['text'] == '「なぜか寂しかった」という気持ちについて、何か思い当たることはありますか？'
    # The existing chronology check must still repair an unsupported time link.
    opening = ('手帳を開いたというお話も、少し悲しいお気持ちも、Emlisに伝わりました。'
               if '手帳' in generated else '寂しかったのですね。')
    assert receipts == [opening] and _archived_text(owner, user, entry, start) == opening
    assert run(owner.get(user, entry)) == start and len(calls) == 1


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo,action,event,authored,reason', [
    ('上司に休日出勤を頼まれて、引き受けました。', '', '休日出勤を引き受けた', '仕事だから。', '仕事だ'),
    ('迷った末に、仕事を引き受けた。', '', '仕事を引き受けた', '上司に頼まれたので。', '上司に頼まれた'),
    ('同僚に残業を頼まれた。', '断りました。', '残業を断った', '先に予定があったから', '先に予定があった'),
    ('当番を引き受けました。', '', '当番を引き受けた', '後輩が休みやすくなると思ったからです。', '後輩が休みやすくなると思った'),
    ('会議の進行役を断りました。', '', '会議の進行役を断った', None, None),
    ('先輩が休日出勤を引き受けました。', '', None, None, None),
    ('仕事そのものに興味があったので、私は休日出勤を引き受けました。', '', None, None, None),
    ('部下として上司の力になりたくて、私は休日出勤を引き受けました。', '', None, None, None),
])
def test_grounded_decision_keeps_the_owner_and_asks_only_for_a_missing_reason(
        natural_questions, qdb, monkeypatch, tier, memo, action, event, authored, reason):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, entry, _, _ = natural_questions(tier=tier, memo=memo)
    details = json.dumps([dict(type='不安', strength='strong')])
    assert 'code' not in qdb.query(
        'update public.emotions set memo_action=$2, emotions=$3, emotion_details=$4 where id=$1',
        [entry, action, ['不安'], details])

    async def provider(request):
        return NaturalReply('責任感が強くて断れず、結局あなたが引き受けたのですね。',
                            provider.model, request.source_prefix_ref)

    provider.model = QWEN_9B_NATURAL_ALIAS
    owner = _active_application_owner(monkeypatch, provider, 'paid')
    start = run(owner.start(user, entry))
    assert run(owner.get(user, entry)) == start
    if not event or tier == 'free':
        text = start['current_observation']['text']
        assert '責任感' not in text and '断れず' not in text and 'とても不安' in text
        assert start['issued_count'] == 0 and start['state'] == 'COMPLETED'
        if not event:
            assert memo.split('、')[0][:5] in text
        return
    assert start['issued_count'] == 1 and start['pending_question']['text'] == f'{event}とき、何が決め手になりましたか？'
    assert start['current_observation'] is None
    if authored:
        final = run(answer(owner, user, start, authored))
        assert final['meaning_updated']
        if final['state'] == 'AWAITING_CONTINUE':
            assert tier == 'premium' and final['current_observation'] is None
            assert run(owner.get(user, entry)) == final
            final = run(owner.action(user, final['thread_id'], action='stop', expected_revision=final['revision'],
                                     idempotency_key='stop-choice'))
        assert final['state'] == 'COMPLETED'
        received = final['current_observation']['text']
        assert event in received and f'{reason}から' in received
        assert [item['text'] for item in final['timeline'] if item['kind'] == 'ANSWER'] == [authored]
    else:
        final = run(owner.action(user, start['thread_id'], action='skip', expected_revision=start['revision'],
                                 idempotency_key='skip-choice', question_id=start['pending_question']['question_id']))
    assert '責任感' not in final['current_observation']['text']
    assert run(owner.get(user, entry)) == final


@pytest.mark.parametrize('text', ['今思えば仕事だったからです。', '後から気づいたから', '分からないから', '仕事かもしれないから。',
                                  'そう言われたら断れないから', '前からやりたかった。', '上司に頼まれたから？'])
def test_decision_does_not_invent_an_explanation_from_an_ambiguous_response(text):
    from cocolon_meaning_experience_engine.emlis_question import authored_decision_reason

    assert authored_decision_reason(text) is None


def test_mixed_feelings_and_a_later_reflection_keep_separate_times():
    from types import SimpleNamespace
    from cocolon_meaning_experience_engine.emlis_question import completed_reply, PERSONAL_EXPERIENCE_REASON
    from cocolon_meaning_experience_engine.natural_reply import _decision_reception, _choice_after_question

    memo = '同僚に残業を頼まれた。'
    action = '断りました。'
    original = dict(memo=memo, memo_action=action, emotions=['喜び', '不安'],
                    emotion_details=[dict(type='不安', strength='strong'), dict(type='喜び', strength='weak')])
    first = _decision_reception(original, memo, action)
    assert all(part in first for part in ('同僚から残業を頼まれて、断った', '少しうれしい', 'とても不安'))
    question = SimpleNamespace(decision=SimpleNamespace(target_kind=PERSONAL_EXPERIENCE_REASON),
                               prompt_private=completed_reply(memo, action)[1])
    received = _choice_after_question(original, question, '責任感から断ったのですね。', '今思えば、自分の時間もほしかったです。')
    assert '今振り返って、自分の時間もほしかった' in received and 'から' not in received and '責任感' not in received
