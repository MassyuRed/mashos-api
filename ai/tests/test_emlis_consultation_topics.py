"""An explicit consultation topic, the listener's decision and their reasons stay separate."""
from dataclasses import replace

import pytest

from cocolon_meaning_experience_engine.emlis_question import completed_reply, decision_step
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_natural_reply_application import _use_archived_question_wording
from test_emlis_premium_question_completion import _awaiting_next, _decision_owner
from test_emlis_q2_application import answer, run
from test_emlis_question_wording import bind, choose
from test_emlis_unsaid_questions import start


MEMO = '昨日、後輩から転職について相談された。'
ACTION = '自分の意見は言わずに、話を最後まで聞いた。'
ROUNDS = (
    ('昨日、後輩から転職について相談を受けたとき、自分の意見は言わずに、話を最後まで聞いたのはどうしてですか？',
     '後輩はただ話を聞いてほしかったのではないかなと思ったからです。'),
    ('「ただ話を聞いてほしかったのではないかな」と思ったのは、後輩のどんな言葉や様子からですか？',
     '解決策を一度も尋ねてこなかったからです。'),
    ('転職について相談を受けたとき、後輩が何を求めているかを考えたのは、どうしてですか？',
     '本人が自分で決める余地を残したかったからです。'),
)


@pytest.mark.parametrize('memo,action,topic,choice', [
    ('昨日、後輩から転職について相談された。', '自分の意見は言わずに、話を最後まで聞いた。', '転職', '話を最後まで聞いた'),
    ('同僚から異動のことで相談を受けました。', '私はアドバイスを控えることにしました。', '異動', '控えることにした'),
    ('友達に進学のことで相談されて、口を挟まずに最後まで話を聞いた。', '', '進学', '口を挟まずに'),
    ('姉から子育てについて相談を受けました。', 'アドバイスはしないことにしました。', '子育て', 'アドバイスはしないことにした'),
    ('先日、部下が仕事について相談してきた。', 'まず本人の話をじっくり聞いた。', '仕事', '本人の話をじっくり聞いた'),
    ('仕事について同期から相談を受けた。', '具体的な助言を控えた。', '仕事', '具体的な助言を控えた'),
    ('先輩に退職について相談されて、話を遮らずに聞きました。', '', '退職', '遮らずに聞いた'),
    ('弟から就職の相談を受けた。', '僕は助言を控えることにした。', '就職', '助言を控えることにした'),
    ('後輩から進路についての相談を受けた。', '質問はせずに、話を聞いた。', '進路', '質問はせずに'),
    ('友人から職場の人間関係について相談された。', '相づちを打ちながら話を聞いた。', '職場の人間関係', '相づちを打ちながら'),
    ('友人が転職のことで相談してきた。', '助言をせず、最後まで話を聴いた。', '転職', '助言をせず'),
    ('今朝、同僚から介護について相談を受けました。', '私は、ただ話を聞くことにしました。', '介護', 'ただ話を聞くことにした'),
    ('妹から部活のことで相談された。話の途中で口を挟まないようにした。', '', '部活', '口を挟まないようにした'),
    ('昨日、後輩から人間関係の相談を受けて、意見を言うのはやめて話を聞いた。', '', '人間関係', '意見を言うのはやめて'),
    ('同級生に進路のことで相談された。', '私は、アドバイスをするのを控えた。', '進路', 'アドバイスを控えた'),
    ('姉から転職の相談を受けた。', 'そのときは、聞き役に徹した。', '転職', '聞き役に徹した'),
    ('友人から介護の相談をされた。', '解決策を提案せずに話を聞くことにした。', '介護', '提案せずに話を聞くことにした'),
    ('今朝、先輩から転職の相談を受けた。', '黙って相手の話を聞いた。', '転職', '黙って相手の話を聞いた'),
    ('同僚から子育てについての相談を受けた。', 'まずはその人の話を聞くことにした。', '子育て', 'その人の話を聞くことにした'),
    ('同級生に部活について相談された。', '話を最後まで聞いてから、自分の意見を伝えることにした。', '部活', '聞いてから、自分の意見を伝えることにした'),
    ('同期から上司との関係について相談を受けました。', '口をはさまずに話を聴きました。', '上司との関係', '口をはさまずに'),
    ('同僚から転職の相談を受けた。', '今日はアドバイスをしなかった。', '転職', '今日はアドバイスをしなかった'),
    ('母から介護の相談を受けました。', '私は自分の意見を言うのを控えました。', '介護', '意見を言うのを控えた'),
    ('先週、後輩から将来についての相談を受けた。', '相槌を打ちながら最後まで話を聞いた。', '将来', '相槌を打ちながら'),
    ('友人に引っ越しについて相談された。', '口を挟まず話を聞いた。', '引っ越し', '口を挟まず話を聞いた'),
    ('上司から職場の配置転換について相談を受けた。', '助言は控えた。', '職場の配置転換', '助言を控えた'),
    ('姉から父の介護について相談された。', '私は、聞き役に徹した。', '父の介護', '聞き役に徹した'),
    ('高校の同級生から仕事のことで相談された。', '今回はアドバイスはしなかった。', '仕事', '今回はアドバイスをしなかった'),
    ('友だちから留学のことで相談された。', '最後まで話を聞くことにした。', '留学', '最後まで話を聞くことにした'),
    ('親友から結婚について相談を受けた。', 'まず相手の話を聞いた。', '結婚', 'まず相手の話を聞いた'),
    ('兄に家計のことで相談されて、最後まで話を聞いた。', '', '家計', '最後まで話を聞いた'),
    ('今朝、同期から研修について相談された。', 'アドバイスをせず、じっくり話を聞いた。', '研修', 'アドバイスをせず'),
    ('先週、先輩が復職について相談してきた。', '提案を控えた。', '復職', '提案を控えた'),
    ('叔父から実家の片付けについて相談された。', '話を聞くだけにした。', '実家の片付け', '聞くだけにした'),
    ('母から旅行のことで相談を受けた。', 'あいづちを打ちながら話を聞いた。', '旅行', 'あいづちを打ちながら'),
    ('祖母から近所付き合いについて相談された。', '静かに話を聴いた。', '近所付き合い', '静かに話を聴いた'),
    ('弟にアルバイトのことで相談された。', 'とりあえず本人の話を聞いた。', 'アルバイト', '本人の話を聞いた'),
    ('先生から発表会について相談された。', '私は意見を言うのを控えた。', '発表会', '意見を言うのを控えた'),
    ('家族から進路について相談された。', 'アドバイスをしないことにした。', '進路', 'アドバイスをしないことにした'),
    ('後輩が仕事の締切について相談してきた。', '助言を控えることにした。', '仕事の締切', '助言を控えることにした'),
    ('昨夜、同僚にチームの体制について相談されました。', '自分の意見を言わずに話を聴きました。', 'チームの体制', '自分の意見を言わずに'),
    ('パートナーから家事の分担について相談された。', '話を最後まで聞いた。', '家事の分担', '話を最後まで聞いた'),
    ('部下から業務の引き継ぎについて相談を受けた。', '今回は提案を控えた。', '業務の引き継ぎ', '今回は提案を控えた'),
    ('同級生に将来のことで相談された。', '相づちを打ちながら相手の話を聞いた。', '将来', '相づちを打ちながら'),
    ('彼女から結婚について相談された。', '私は聞き役に徹した。', '結婚', '聞き役に徹した'),
    ('いとこから受験について相談された。', '提案を控えた。', '受験', '提案を控えた'),
    ('同僚に新居の契約について相談された。', '私は話を聞くだけにした。', '新居の契約', '話を聞くだけにした'),
    ('親友から結婚式の準備について相談を受けて、アドバイスは控えた。', '', '結婚式の準備', 'アドバイスを控えた'),
    ('同級生から卒業後の生活について相談された。', 'まず本人の話を聞いた。', '卒業後の生活', 'まず本人の話を聞いた'),
    ('祖父に老後の暮らしについて相談されました。', '話を遮らずに聴きました。', '老後の暮らし', '話を遮らずに聴いた'),
    ('異動先のことについて、先輩から相談された。', '自分の意見は言わずに話を聞いた。', '異動先', '自分の意見は言わずに'),
    ('姉から転居について相談されました。', '意見は言わずに、最後まで話を聴きました。', '転居', '意見は言わずに'),
    ('後輩から試合の結果について相談を受けました。', '質問せずに話を聞きました。', '試合の結果', '質問せずに'),
    ('部長から来期の予算について相談を受けた。', '具体的な提案は控えた。', '来期の予算', '具体的な提案を控えた'),
    ('昨夜、妹から部屋の模様替えのことで相談されて、提案しないことにした。', '', '部屋の模様替え', '提案しないことにした'),
    ('友達に将来の夢のことで相談された。', 'まずは相手の話を聞くことにした。', '将来の夢', '相手の話を聞くことにした'),
])
def test_consultation_prompt_preserves_subject_and_chosen_response(memo, action, topic, choice):
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        thread, plan, question = choose(memo, action, tier=tier, categories=('人間関係',))
        assert topic in question.prompt_private and choice in question.prompt_private
        assert question.prompt_private.endswith('のはどうしてですか？')
        assert '私は' not in question.prompt_private and question.prompt_private.count('？') == 1
        assert len(question.decision.supporting_evidence_refs) == (memo + action).count('。')
        bind(thread, plan, question)
        assert not choose(memo, action, tier=tier, emotion='自己理解')[2]


SCENE = '友人から転職について相談された。'
LISTEN = '話を最後まで聞いた。'


@pytest.mark.parametrize('memo,action', [
    ('姉が友人から転職について相談された。', LISTEN),
    ('友人から転職について相談されたら、話を最後まで聞くことにした。', ''),
    ('友人が私に転職のことで相談したいらしい。', LISTEN),
    ('父に留学について相談した。', '意見は聞かなかった。'),
    ('同僚が親友から留学について相談を受けた。', LISTEN),
    ('姉から父の介護について相談されていない。', LISTEN),
    ('姉に介護について相談されたと聞いた。', LISTEN),
    ('姉が進学について相談された。', LISTEN),
    ('職場のことは母から聞いた。', LISTEN),
    ('転職について友人から進路の相談を受けた。', LISTEN),
    ('友人から何について相談された。', LISTEN),
    ('友人から誰の仕事について相談された。', LISTEN),
    ('後輩から仕事のことで相談された。', '話を聞いた。'),
    ('昨日、同僚に仕事について相談された。', '今日はアドバイスをしなかった。'),
    ('後輩から仕事のことで相談されたので、話を最後まで聞いた。', ''),
    (SCENE, '父が聞き役に徹した。'),
    (SCENE, '兄は自分の意見を言わずに話を聞いた。'),
    (SCENE, '助言を控えることにしなかった。'),
    (SCENE, '私は口を挟まず話を聞いたと伝えた。'),
    (SCENE, '自分の意見を言うべきだと思った。'),
    (SCENE, '話を聞いてほしいと言われたので、聞き役に徹した。'),
    (SCENE, '助言を控えることにしたのは、自分で考えてほしかったからだ。'),
    (SCENE, '私は黙って話を聞いてもらった。'),
    (SCENE, '私が口を挟まなければよかった。'),
    (SCENE, 'アドバイスをするか迷っている。'),
    (SCENE, 'アドバイスを控えたかった。'),
    (SCENE, '提案を控えたほうがよかった。'),
    (SCENE, 'アドバイスを控えたかもしれない。'),
    (SCENE, 'アドバイスはしなかったけど、やっぱり意見を言った。'),
    (SCENE, '話を最後まで聞いた。理由は友人を大事に思うから。'),
    (SCENE, LISTEN + '今はこの話をしたくない。'),
    (SCENE, LISTEN + 'それは姉の話だ。'),
])
def test_other_actor_unfinished_or_explained_choice_is_not_open(memo, action):
    assert not completed_reply(memo, action)
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        assert not choose(memo, action, tier=tier, categories=('人間関係',))[2]


def test_prior_prompt_and_new_consultation_prompt_refer_only_to_this_choice():
    thread, plan, question = choose('妹から就職の相談を受けた。', '助言は控えた。')
    assert question.prompt_private == '妹さんから就職の相談を受けた際、助言を控えたのはどうしてですか？'
    old = replace(question, prompt_private='そのとき、助言を控えたのはどうしてですか？')
    bind(thread, plan, question)
    bind(thread, plan, old)
    for wrong in (replace(question, prompt_private=question.prompt_private.replace('妹', '姉')),
                  replace(old, prompt_private=old.prompt_private.replace('控えた', 'した')),
                  replace(old, question_id='other')):
        with pytest.raises(ValueError, match='emlis_question_noncanonical'):
            bind(thread, plan, wrong)


def test_an_old_question_accepts_the_answer_and_rereads(natural_questions, qdb, monkeypatch):
    user, parent, _, _ = natural_questions(tier='premium', memo='友人の進路の相談を聞いて、提案を控えた。')
    owner = _decision_owner(monkeypatch)
    _use_archived_question_wording(monkeypatch, owner)
    dto = run(owner.start(user, parent))
    _question_only(dto)
    assert dto['pending_question']['text'] == 'そのとき、提案を控えたのはどうしてですか？'
    owner = _decision_owner(monkeypatch)
    assert dto == run(owner.get(user, parent))
    dto = run(answer(owner, user, dto, '話を聞いてほしいのかなと思いました。', 'first'))
    _awaiting_next(dto)
    dto = run(owner.action(user, dto['thread_id'], action='stop',
                           expected_revision=dto['revision'], idempotency_key='finish'))
    assert '話を聞いてほしいのかなと思った' in dto['current_observation']['text']
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))


@pytest.mark.parametrize('tier,count,end', [
    ('free', 0, 'none'), ('plus', 1, 'answer'), ('plus', 1, 'skip'),
    ('premium', 1, 'stop'), ('premium', 2, 'skip'), ('premium', 2, 'stop'),
    ('premium', 3, 'skip'), ('premium', 3, 'answer'),
])
def test_save_one_response_after_the_last_authorised_round(natural_questions, qdb, monkeypatch, tier, count, end):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, tier, MEMO, ACTION)
    saved = []
    for n, (prompt, words) in enumerate(ROUNDS[:count], 1):
        _question_only(dto)
        assert dto == run(owner.get(user, parent))
        pending = dto['pending_question']
        assert pending['text'] == prompt and dto['issued_count'] == n
        if n == count and end == 'skip':
            dto = run(owner.action(user, dto['thread_id'], action='skip', question_id=pending['question_id'],
                                   expected_revision=dto['revision'], idempotency_key='skip'))
            break
        dto = run(answer(owner, user, dto, words, f'answer-{n}'))
        saved.append((pending['question_id'], words))
        if tier == 'premium' and n < 3:
            _awaiting_next(dto)
            assert dto == run(owner.get(user, parent))
            dto = run(owner.action(user, dto['thread_id'], action='stop' if n == count else 'continue',
                                   expected_revision=dto['revision'], idempotency_key=f'next-{n}'))
    assert dto['state'] == 'COMPLETED' and not dto['pending_question'] and not dto['can_continue']
    assert dto['issued_count'] == count and len(set(q for q, _ in saved)) == len(saved)
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))
    text = dto['current_observation']['text']
    assert [r['text'] for r in dto['timeline'] if r['kind'] == 'OBSERVATION'] == [text]
    assert [(r['question_id'], r['text']) for r in dto['timeline'] if r['kind'] == 'ANSWER'] == saved
    assert '話を最後まで聞いた' in text and '不安' in text
    assert not any(word in text for word in ('？', '責任感', '聞いてほしかったのですね'))
    for n, phrase in enumerate(('聞いてほしかったのではないかな', '一度も尋ねてこなかった', '自分で決める余地'), 1):
        assert (phrase in text) == (n <= len(saved))


@pytest.mark.parametrize('reply', [
    '今は分かりません。', '答えたくありません。', '姉が話を聞いてほしかったのかなと思ったからです。',
    '後輩は話を聞いてほしいと言いました。', '自分が話を聞いてほしかったからです。',
])
def test_never_substitute_the_listener_or_a_different_speaker(reply):
    event = completed_reply(MEMO, ACTION)
    assert not decision_step(event, [reply], False)
    assert not decision_step(event, [ROUNDS[0][1], reply], False)
    assert not decision_step(event, [ROUNDS[0][1], '友人は解決策を一度も尋ねてこなかった。'], False)
    assert not decision_step(event, [words for _, words in ROUNDS], False)
