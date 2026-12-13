"""Regression samples for who felt what, at what point and with what evidence."""
import json

import httpx
import pytest

from cocolon_meaning_experience_engine.natural_reply import (
    NaturalReplyInput, QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource, _compact_free_reception,
)
from test_emlis_free_selected_strength import _ordinary
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import (_active_application_owner, insert_past,
    _pre_rollout_application_owner, _archived_text)
from cocolon_meaning_experience_engine.emlis_question import legacy_question_prompt
from test_emlis_q2_application import run


@pytest.mark.parametrize('emotion,memo,draft,expected', [
    ('悲しみ', '毎週通った喫茶店が閉店すると知って寂しかったです。',
     '毎週通った喫茶店が閉店すると知って寂しかった水をやるあなた、その気持ちを受け止めます。',
     '毎週通った喫茶店が閉店すると知って寂しかったのですね。'),
    ('不安', '明日のテストで時間が足りるか不安です。',
     '明日のテストで時間が足りるか不安ですと書かれていますね。Emlisは花に水をやったことを知りました。',
     '明日のテストで時間が足りるか、とても不安なのですね。'),
    ('喜び', '何度も縫い直したバッグを母が今も使ってくれてうれしかったです。',
     '母が何度も縫い直したバッグを今も使ってくれてうれしかったのですね。',
     '何度も縫い直したバッグを、母が今も使ってくれていたのですね。'
     '「今も」というところに、使ってもらえた喜びが感じられて、Emlisもうれしいです。'),
    ('喜び', '育てていたバラに初めて花が咲いてうれしかったです。',
     '育てていたバラに初めて花が咲いてうれしかったんですね。Emlis もその喜びを一緒に感じています。',
     '育てていたバラに、初めての花が咲いたんですね。その『初めて』のお話を聞けて、Emlisもうれしいです。'),
    ('悲しみ', '父が昔くれた腕時計が動かなくなって悲しかったです。',
     '父が昔くれた腕時計が動かなくなって悲しいですね。',
     '父が昔くれた腕時計が動かなくなって悲しかったのですね。'),
    ('不安', '週末の引っ越しで家族にきちんとお礼を言えるか不安です。',
     '週末の引っ越しで家族にきちんとお礼を言えるか不安なあなた、花に水をやったその瞬間、Emlisも受け止めました。',
     '週末の引っ越しで家族にきちんとお礼を言えるか、とても不安なのですね。Emlisも、お礼の気持ちが伝わるといいなと思っています。'),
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
    ('不安', '上司は「発表を楽しみにしている」と言っていました。私は質問に答えられるか不安です。',
     '上司が「発表を楽しみにしている」と話したので、期待の重さから質問に答えられるか不安なのですね。',
     '上司は、発表を楽しみにしていると話していたのですね。ご自身は、質問に答えられるか、とても不安なのですね。'),
    ('不安', '弟夫婦は「二人で行ってみたい」と言っていました。私は待ち合わせ時間に間に合うか不安です。',
     '弟夫婦が「二人で行ってみたい」と言ってくれたのですね。待ち合わせ時間に間に合うか不安でも、'
     '弟夫婦との時間を大切にしたいと願っていることが伝わりました。',
     '弟夫婦は、二人で行ってみたいと話していたのですね。ご自身は、待ち合わせ時間に間に合うか、とても不安なのですね。'),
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
    ('仕事だから断れないと思いました。', '', '',
     '仕事が理由で断れなかったのですね。', ('「仕事だから断れない」と思った', '不安'), ('断れなかった',)),
    ('職場では頼まれると断れません。私生活では内容によって断ります。', '', '',
     '断れない性格で、中程度の不安ですね。', ('職場では', '私生活では内容によっては断る'), ('性格', '中程度')),
    ('職場で担当の変更を知らされたとき、少し寂しかったです。', '', '',
     'その変化に対して抱いた弱々しい悲しみが、あなたの内側で静かに響いていたのですね。',
     ('担当の変更を知らされたときは、少し寂しかった',), ('弱々しい', '響いて')),
    ('残業を断りました。明日の朝、子どもと一緒に学校へ行く約束を守りたかったからです。', '', '',
     '残業を断って、家族との約束を優先する気持ちで平穏を感じていたのですね。',
     ('約束を守りたくて、残業を断った', '約束を果たせるといいな'), ('気持ちで平穏',)),
    ('仕事で書記に指名されました。その直後に、手が震えました。', '', '',
     'そこには責任の重さと期待を感じます。',
     ('仕事で書記に指名された直後に、手が震えて、不安だった',), ('責任', '期待')),
    ('司会を任されたら、胸が高鳴ると思います。', '', '',
     '司会を任されたときは期待と緊張が入り混じっていたのですね。',
     ('任されたら、胸が高鳴ると思っている',), ('期待', '緊張', '任されたとき')),
    ('自治会で幹事を任されました。次の集まりを手配する役だと思いました。', '', '',
     '幹事の責任を感じることが不安の原因なのですね。',
     ('次の集まりを手配する役だと思った', '不安だった'), ('責任', '原因')),
    ('読書会で司会を頼まれて、胸が高鳴りました。意見をまとめられるか少し不安だからです。', '', '',
     '実は期待と緊張が混ざったようですね。',
     ('胸が高鳴った', '意見をまとめられるか、少し不安'), ('期待', '緊張')),
    ('自分で作った楽譜を先生に褒められたのに、嬉しくなかった。',
     'その理由は、初めて弾く人が無理なく演奏できるか確かめたかったからです。',
     '自分で作った楽譜を先生に褒められたのに、悲しかった。',
     '昨日の悲しみも今日の不安も、深く責任を感じていたからこそ生まれたのですね。',
     ('前の記録には「悲しかった」', '嬉しくなかった', '無理なく演奏できるか確かめたかった'), ('責任', 'からこそ')),
    ('自分で作った勤務表を上司に褒められたのに、嬉しくなかった。',
     'その理由は、全員が希望した日に休めるか確かめたかったからです。',
     '自分で作った勤務表を上司に褒められたのに、悲しかった。',
     'あなたの内側にある責任感や、確認できた事実を捉え直したのですね。',
     ('前の記録には「悲しかった」', '嬉しくなかった', '希望した日に休めるか確かめたかった'), ('責任感', '確認できた事実')),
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
    owner = _pre_rollout_application_owner(monkeypatch, source, 'paid', display_name='高原')
    owner.kokoro_comparison_source = None
    saved = run(owner.start(user, parent))
    text = _archived_text(owner, user, parent, saved)
    assert all(term in text for term in required) and not any(term in text for term in forbidden)
    assert run(owner.get(user, parent)) == saved


def test_free_keeps_an_unrelated_purchase_out_of_its_appraisal():
    fields = [
        {'field_path': 'memo', 'text': '練習していたギターの曲を最初から最後まで弾けてうれしかったです。'},
        {'field_path': 'memo_action', 'text': '駅前の店で傘を買いました。'},
    ]
    writer = {'records': [{'active_fields': fields, 'metadata': {'emotions': ['喜び']}}]}
    request = NaturalReplyInput('sample', '{}', writer_material_json=json.dumps(writer))
    first = '練習していたギターの曲を最初から最後まで弾けてうれしかったのですね。'
    draft = first + '\nEmlis は、その達成感と、傘を買って日常を切り拓いたあなたの姿を温かく感じています。'
    expected = first + '最初から最後まで弾けたと聞いて、Emlisもうれしいです。'
    assert _compact_free_reception(draft, request) == expected
    assert _compact_free_reception(expected, request) == expected


def test_free_omits_an_invented_emotional_purpose_for_an_evening_action():
    from cocolon_meaning_experience_engine.natural_reply import (
        NaturalReply, _preserve_free_timed_feelings_and_evening_action,
    )
    current = {
        'memo': '昨日、同期が別の支店に移って寂しかったです。今朝、メールを開いたら、同期から近況が届いてうれしかったです。',
        'memo_action': '夜に引き出しに書類を入れました。',
        'emotions': ['喜び', '悲しみ'],
    }
    draft = '夜に書類を整理する時間を作ったことも、その気持ちを整理する大切な行動だったのでしょう。'
    reply = NaturalReply(draft, 'synthetic-single-provider', 'source')
    result = _preserve_free_timed_feelings_and_evening_action(reply, current, draft)
    assert '昨日は、同期が別の支店に移って寂しかった' in result.text
    assert '今朝、メールを開いたら、同期から近況が届いてうれしかった' in result.text
    assert '書類' not in result.text and '整理' not in result.text


def test_shared_work_free_keeps_both_clauses_without_a_question(natural_questions, qdb, monkeypatch):
    memo = '台本を褒めてもらえて嬉しかったです。でも一緒に書いた同僚の名前は出ませんでした。'
    user, entry, _, _ = natural_questions(tier='free', memo=memo)
    assert 'code' not in qdb.query("update public.emotions set emotions=array['喜び'],emotion_details=$2 where id=$1",
                                    [entry, json.dumps([dict(type='喜び', strength='medium')])])

    def provider(request):
        assert json.loads(request.content)['emlis_batch_eligible']
        draft = '台本を褒めてもらえて嬉しかったのですね。一緒に書いた同僚の名前が出なかったこと、気になりましたか。'
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': draft}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(provider))
    owner = _active_application_owner(monkeypatch, source, 'paid', display_name='八木')
    result = run(owner.start(user, entry))
    assert result['state'] == 'COMPLETED' and result['issued_count'] == 0
    assert result['current_observation']['text'] == (
        '台本を褒めてもらえてうれしかった一方で、同僚の名前は出なかったのですね。'
        '一緒に書いた台本だったことも、Emlisには伝わりました。')
    assert run(owner.get(user, entry)) == result


@pytest.mark.parametrize('tier,memo,action,strengths,draft,expected', [
    ('free', '合唱祭で指揮者を任された瞬間、胸が高鳴りました。', '',
     {'喜び': 'strong', '不安': 'weak'}, '指揮者を任されたとき、少しうれしくて、とても不安だったのですね。',
     '合唱祭で指揮者を任された瞬間、胸が高鳴ったのですね。とてもうれしかったと聞いて、'
     'Emlisもうれしいですし、少し不安だったことも心に留めています。'),
    ('plus', '合唱祭で指揮者を任された瞬間、胸が高鳴りました。', '',
     {'不安': 'strong', '喜び': 'weak'}, '指揮者を任されたとき、とてもうれしくて、少し不安だったのですね。',
     '合唱祭で指揮者を任された瞬間、胸が高鳴って、少しうれしくもあり、とても不安でもあったのですね。'),
    ('plus', 'そのとき、胸が高鳴りました。', '合奏会で指揮者を任されました。',
     {'喜び': 'strong'}, '合奏会で指揮者を任されたとき、期待と緊張があったのですね。',
     '合奏会で指揮者を任されたとき、胸が高鳴って、とてもうれしかったのですね。'),
    ('plus', 'その言葉がまだ引っかかっています。', 'コーチから「次は任せた」と言われた。',
     {'不安': 'medium'}, 'コーチから「次は任せた」と言われたその瞬間、心に残る重さを感じたのですね。',
     'コーチから「次は任せた」と言われて、その言葉がまだ引っかかっているのですね。'),
    ('free', 'その直後、手が震えました。', '部活で主将に指名された。',
     {'不安': 'medium', '喜び': 'strong'}, '主将の責任の重さを感じて、少し不安だったのですね。',
     '部活で主将に指名された直後、手が震えたのですね。とてもうれしかったことも、不安だったことも、Emlisに伝わりました。'),
])
def test_saved_reception_preserves_the_writers_reaction_before_any_question(
        natural_questions, qdb, monkeypatch, tier, memo, action, strengths, draft, expected):
    user, entry, _, _ = natural_questions(tier=tier, memo=memo)
    details = [dict(type=name, strength=degree) for name, degree in strengths.items()]
    assert 'code' not in qdb.query(
        "update public.emotions set emotions=$2::text[],emotion_details=$3,memo_action=$4,category=array['趣味'] where id=$1",
        [entry, list(strengths), json.dumps(details), action])

    def provider(request):
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': draft}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(provider))
    owner = _pre_rollout_application_owner(monkeypatch, source, 'paid', display_name='高原')
    owner.kokoro_comparison_source = None
    result = run(owner.start(user, entry))
    assert _archived_text(owner, user, entry, result) == expected
    assert result['issued_count'] == int(tier == 'plus')
    if tier == 'plus':
        prompt = ('「次は任せた」という言葉を、どう受け取りましたか？' if 'コーチ' in action
                  else '「指揮者」と聞いて、どんなことをイメージしましたか？')
        assert legacy_question_prompt(result['pending_question']['text']) == prompt
    assert run(owner.get(user, entry)) == result


@pytest.mark.parametrize('memo,action,emotion,strength,asking,draft,expected', [
    ('その直後、何となく寂しかった。', '先輩から「ありがとう」と言われました。', '悲しみ', 'medium', True,
     '喜びと安心感の裏側で寂しさを感じたのですね。',
     '先輩から「ありがとう」と言われた直後、何となく寂しかったのですね。'),
    ('そのとき、複雑でした。', '同級生に勉強会に誘われました。', '悲しみ', 'weak', True,
     '弱くても、その複雑さを感じています。', '同級生に勉強会に誘われたとき、複雑な気持ちだったのですね。'),
    ('少し戸惑いました。', '先生に「次も来てね」と言われた。', '不安', 'medium', False,
     '声をかけられた瞬間、温かさもあったのですね。',
     '先生に「次も来てね」と言われたのですね。少し戸惑ったことも、Emlisに伝わりました。'),
    ('来週の試験が心配です。', '', '不安', 'strong', True,
     '試験を大切に思うからこそ準備をしているのですね。', '来週の試験がとても心配なのですね。'),
    ('新しい学校のことを考えると不安です。', '', '不安', 'medium', True,
     'その先が見えないからこそ、中程度の不安を感じているのですね。', '新しい学校のことを考えると、不安なのですね。'),
    ('今の部署の雰囲気が気になっています。', '', '不安', 'medium', True,
     '中程度の不安が揺れているのですね。', '今の部署の雰囲気が気になっているのですね。'),
    ('配属先の人間関係が少し心配です。', '', '不安', 'strong', False,
     '新しい人間関係の準備をしているのですね。ありのままの自分を認めてください。',
     '配属先の人間関係が少し心配なのですね。Emlisは、その不安が少しでも和らぐといいなと思っています。'),
    ('職場で残業を頼まれると、つい断れなくなってしまいます。', '', '不安', 'medium', False,
     '辛かったですね。それでも残業を引き受けたのですね。',
     '職場で残業を頼まれると、つい断れなくなってしまうのですね。不安な気持ちも、Emlisは受け止めています。'),
    ('試合に参加するんじゃなかった。', '', '悲しみ', 'medium', False,
     '中程度の悔しさを感じたのですね。', '「試合に参加するんじゃなかった」と思ったのですね。悲しい気持ちも、Emlisに伝わりました。'),
])
def test_initial_reception_never_supplies_the_answer_or_a_causal_link(
        memo, action, emotion, strength, asking, draft, expected):
    from cocolon_meaning_experience_engine.natural_reply import _receive_open_setting
    current = dict(memo=memo, memo_action=action, emotions=[emotion],
                   emotion_details=[dict(type=emotion, strength=strength)])
    assert _receive_open_setting(current, draft, before_question=asking) == expected
    assert _receive_open_setting(current, expected, before_question=asking) is None


@pytest.mark.parametrize('memo,action,emotions', [
    ('試験が不安です。まだ準備ができていないからです。', '', ['不安']),
    ('試験が心配です。', '参考書を買った。', ['不安']),
    ('試験が不安です。', '', ['不安', '喜び']),
    ('そのとき、なぜか寂しかった。', '弟が先生から「また来てね」と言われた。', ['悲しみ']),
    ('そのとき、少し不安でした。', 'もし委員を頼まれたら。', ['不安']),
    ('友人が「参加するんじゃなかった」と言った。', '', ['悲しみ']),
])
def test_opening_repair_leaves_other_evidence_and_speakers_alone(memo, action, emotions):
    from cocolon_meaning_experience_engine.natural_reply import _receive_open_setting
    current = dict(memo=memo, memo_action=action, emotions=emotions)
    assert _receive_open_setting(current, '準備の重みと安心感を感じました。', before_question=False) is None
