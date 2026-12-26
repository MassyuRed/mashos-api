"""Keep the undecided action open, using only the answers the person gave."""
import pytest

from test_emlis_combined_answer_reception import _replay, answer, natural_questions, qdb, run
from test_emlis_concern_and_decision_follow import _input
from test_emlis_everyday_choice_follow import _continue


CHOICES = [
    ('明日は散歩に行くか自宅で休むか、まだ少し迷っています。', '予定を見ました。', ('天気が心配です。', '気分転換をしたいです。', '休む時間です。')),
    ('お昼は外で食べるか、家で作るか悩んでいるんです。', '食材を見た。', ('時間です。', 'すぐに食べたいです。', '栄養です。')),
    ('駅までバスで行くか歩くか、まだちょっと迷ってる。', '地図を確認した。', ('雨のことです。', '濡れずに行きたいんです。', '安全が大切です。')),
    ('新しいイヤホンを買おうか悩んでるんです。', '価格を見ました。', ('予算が心配です。', '長く使いたいです。', '品質です。')),
    ('今日は掃除をするか明日に回すか、まだ少し決めかねています。', '明日の予定を見た。', ('音です。', '静かに済ませたいです。', '静かさです。')),
    ('来週の料理教室に申し込もうか、迷っているんです。', '受講料を調べた。', ('日程が気になります。', '楽しく学びたいです。', '通いやすさです。')),
    ('飲み会を断りたいんだけど、なかなか言い出せない。', '日程を確認した。', ('相手の反応です。', 'お礼を言いたいです。', '誠実さです。')),
    ('友達に相談したいんですが、まだ切り出せません。', '話したいことをメモした。', ('相手の都合です。', '直接話したいです。', '相手の時間です。')),
    ('同僚の力になりたいけれど、声をかけられないんです。', '作業の様子を見た。', ('タイミングです。', 'まず話を聞きたいです。', '本人の意思です。')),
    ('レポートを書きたいんだけど、手につかない。', '資料を読み返した。', ('書き出しです。', '構成を考えたいです。', '読みやすさです。')),
    ('資格の勉強を始めたいのですが、なかなか始められません。', '教科書を開きました。', ('試験日です。', '少しずつ勉強したいです。', '睡眠時間です。')),
    ('部屋を片付けたいのに、つい後回しにしているんです。', 'ごみ袋を用意した。', ('物の多さです。', '床から片付けたいです。', '過ごしやすさです。'))]


VOLITIONAL = [
    ('週末は家でゆっくり休もうか、出かけようか迷っています。', '天気予報を調べた。',
     ('体調のことが気になります。', '少し外の空気を吸いたいなと思っています。', '休む時間が大事です。')),
    ('明日は散歩しようか、それとも自宅で休もうか悩んでる。', 'カレンダーを確認した。',
     ('天気のことが気がかりです。', '外で気分転換をしたいなと思ってます。', '自分のペースが大切です。')),
    ('夕食は自炊しようか外食しようか、ちょっと迷ってる。', '冷蔵庫を見た。',
     ('食費のことが心配です。', '食費を抑えたいなと思います。', '栄養バランスを大切にしたいです。')),
    ('今夜は外で食べようか、家で作ろうか考えています。', 'メニューを見ました。',
     ('洗い物のことが気になります。', 'ゆっくり食べたいなと思っています。', '手軽さが大事です。')),
    ('会社まで歩こうか、電車で行こうか悩んでいます。', '電車の時刻表を確認しました。',
     ('混雑のことが気になります。', '余裕を持って着きたいなと思っています。', '時間に間に合うことが大事です。')),
    ('帰りはタクシーに乗ろうか、それとも歩こうか、まだ迷っています。', '運賃を調べました。',
     ('交通費のことが心配です。', '少し歩きたいなと思います。', '安全が大事です。')),
    ('来週の食事会を断りたいと思ってるけど、言い出せません。', 'カレンダーを見た。',
     ('断り方のことが気になります。', '正直に伝えたいなと思います。', '相手の気持ちが大切です。')),
    ('英語の勉強をしたいと思っているのですが、手につきません。', '問題集を用意した。',
     ('勉強の仕方のことが気になります。', 'まず一問だけ解きたいなと思っています。', '自分のペースが大事です。')),
    ('報告書を仕上げたいと思っていますけれど、なかなか取りかかれません。', '期限を見た。',
     ('構成のことが気になります。', '資料を整理したいなと思っています。', '丁寧さが大事です。')),
    ('同僚に相談したいと思っていますが、まだ話すのをためらっています。', '話したいことをメモした。',
     ('タイミングのことが気になります。', '都合を聞きたいなと思います。', '相手の都合が大事です。')),
]


@pytest.mark.parametrize('memo,action,answers', CHOICES + VOLITIONAL)
@pytest.mark.parametrize('tier,limit', [('free', 0), ('plus', 1), ('premium', 3)])
def test_choice_words_and_follow_up_answers(natural_questions, qdb, monkeypatch, tier, limit, memo, action, answers):
    user, key = _input(natural_questions, qdb, tier, memo, action, ['生活'], '不安', 'medium')
    calls = []
    owner = _replay(monkeypatch, 'すでに決めたのですね。', calls)
    dto = run(owner.start(user, key))
    prompts = []
    for i, reply in enumerate(answers[:limit]):
        if i:
            dto = _continue(owner, user, dto)
        assert not calls and dto['pending_question'] and not dto['current_observation']
        prompt = dto['pending_question']['text']
        assert prompt.endswith('？') and prompt.count('？') == 1 and prompt not in prompts
        prompts.append(prompt)
        dto = run(answer(owner, user, dto, reply, f'step-answer-{i}'))
        assert dto['answer_assessment'] == 'RESOLVED'
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == limit and not dto['can_continue']
    assert len(calls) == 1 and run(owner.get(user, key)) == dto
    assert all(value in str(calls[0]) for value in (memo, action, *prompts, *answers[:limit]))
    text = dto['current_observation']['text']
    assert '不安' in text and 'すでに決めた' not in text and '？' not in text
    if limit == 3 and '駅まで' in memo:
        assert all(value in text for value in ('雨', '濡れずに行きたい', '安全'))


@pytest.mark.parametrize('memo', [
    '母は夕食を自炊しようか外食しようか迷っている。',
    '帰りは電車で行こうか歩こうか迷っています。',
    '家で休もうか、出かけようか、買い物しようか迷っている。',
    '週末は出かけようか家で休もうか迷ったけれど、もう決めた。',
    '来週の食事会を断りたいと思っていたけど、もう伝えた。',
    '報告書を仕上げたいと思っているわけではない。',
])
def test_no_extra_options_or_guessing(memo):
    from cocolon_meaning_experience_engine.emlis_question import _everyday_choice
    assert not _everyday_choice(memo.removesuffix('。'), '')
