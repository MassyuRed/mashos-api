import pytest
from cocolon_meaning_experience_engine import emlis_question as q
from test_emlis_question_wording import choose, bind
from test_emlis_combined_answer_reception import _replay, natural_questions, qdb, answer, run
from test_emlis_everyday_choice_follow import _continue
from cocolon_meaning_experience_engine.cores.analysis.answered_replies import _daily

cases=[
 ('友達に誘われた週末の料理教室に申し込もうか迷っています。','受講料を確認した。',('費用が気になります。','基礎から学びたいです。','通いやすさを重視したいです。')),
 ('来週の英会話の体験レッスンに申し込むか悩んでいます。','空き状況を調べた。',('仕事との両立が心配です。','楽しく学びたいです。','日程を重視したいです。')),
 ('同僚から誘われた写真教室の体験レッスンに申し込もうか迷っているけど、','持ち物を確認した。',('費用のことが気になります。','体験したいと思ってるんです。','通いやすさを重視したいです。')),
 ('友人に誘われた来月の陶芸教室に申し込むかどうかまだ決めていません。','開催時間を調べた。',('参加費が心配です。','新しいことを学びたいと思っているんです。','自分のペースを重視したいです。')),
 ('お昼はお弁当にするか外食にするか迷っています。','お店を調べた。',('食費のことが気になります。','ゆっくり食べたいと思っているんです。','手軽さを重視したいです。')),
 ('夕食は外食にしようか、自炊にしようかまだ決めていません。','冷蔵庫の中を見た。',('食材が気になっています。','洗い物を減らしたいと思ってるんです。','栄養を重視したいです。')),
 ('駅まで徒歩にするか、バスにするか悩んでいる。','バスの時刻表を見た。',('雨が心配です。','濡れずに行きたいと思ってるんです。','安全を重視したいです。')),
 ('帰りは電車にしようかバスにしようか迷っています。','運賃を比べました。',('交通費が気になります。','早く帰りたいと思っているんです。','時間を重視したいです。')),
 ('友達に誘われた週末の食事会に行こうか迷っています。','日程を確認した。',('帰りの時間が気になります。','友達と話したいと思ってるんです。','体調を重視したいです。')),
 ('同僚から誘われた勉強会に参加しようか悩んでる。','案内を読みました。',('参加費が心配です。','新しいことを学びたいと思っているんです。','自分のペースを重視したいです。')),
 ('新しい自転車を買おうか迷っているけど、','値段を調べた。',('置き場所が気になります。','通勤に使いたいと思っているんです。','軽さを重視したいです。')),
 ('来週のヨガ教室に申し込もうかまだ迷っていますが、','受講料を確認した。',('費用のことが気になります。','体験したいと思ってるんです。','通いやすさを重視したいです。')),
]
@pytest.mark.parametrize("memo,action,answers", cases)
@pytest.mark.parametrize("tier,limit", [("free",0), ("plus",1), ("premium",3)])
def test_personal_choice_and_checked_preparation(natural_questions, qdb, monkeypatch, memo, action, answers, tier, limit):
    import health_consent_guard as guard

    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    assert 'code' not in qdb.query("update public.emotions set memo_action=$2, category=array['生活'] where id=$1", [parent, action])

    async def receipt(name, payload, **kwargs):
        assert name == 'emlis_server_health_consent' and payload == {'p_user_id':user}
        import httpx
        return httpx.Response(200, json=dict(version='test-only', revision=1, granted=True))

    monkeypatch.setattr(guard, 'sb_post_rpc', receipt)
    token = guard.bind_owner(user,'test-only',1)
    try:
        calls = []
        owner = _replay(monkeypatch, '参加すると決めましたね。どちらにしますか？', calls)
        dto = run(owner.start(user,parent))
        prompts = []
        for i, words in enumerate(answers[:limit]):
            if i:
                assert dto['can_continue']
                dto = _continue(owner,user,dto)
            assert dto == run(owner.get(user,parent)) and not calls
            prompt = dto['pending_question']['text']
            assert prompt.count('？') == 1 and prompt not in prompts
            prompts.append(prompt)
            dto = run(answer(owner,user,dto,words,f'answer-{i}'))
        assert dto['state'] == 'COMPLETED' and dto['issued_count'] == limit
        assert not dto['can_continue'] and dto == run(owner.get(user,parent)) and len(calls) == 1
        text = dto['current_observation']['text']
        assert '決めましたね' not in text and '？' not in text
        scene = q.pending_experience(memo,action)
        assert scene.subject in text and scene.daily_preparation == action.rstrip('。')
        assert scene.observation.split('。')[1].removesuffix("と伺いました") in text
        if limit:
            assert dto['answer_assessment'] == 'RESOLVED' and _daily(memo,action,answers[:limit])
            rows = q.weighing_steps(scene,answers)
            assert rows[0]['topic'] in text
            if limit == 3:
                assert rows[1]['wish'] in text
                assert rows[2]['value'].replace('自分の','ご自身の') in text
    finally:
        guard.reset_owner(token)


@pytest.mark.parametrize("memo,action,answers", cases)
def test_no_guessed_user_acts_or_interests(memo,action,answers):
    for tier in ('Q3_PLUS','Q3_PREMIUM'):
        thread, plan, question = choose(memo,action,tier=tier)
        assert question
        bind(thread,plan,question)
    scene = q.pending_experience(memo, action)
    for first, second in (('母は'+memo,action), ('「'+memo+'」と言われた。',action), (memo,'友人が'+action),
                          (memo+'結局、行くことに決めた。',action), (memo,action+'その後、参加した。')):
        assert not q.pending_experience(first,second)
    for i, item in enumerate(answers):
        for rejected in ('母が'+item, '「'+item+'」と聞いた。', item+'それは取り消します。','今は答えたくありません。','わかりません。'):
            assert not q.weighing_steps(scene,answers[:i]+(rejected,))


@pytest.mark.parametrize("memo,action", [
    ('電車にするか電車にするか迷ってる。','運賃を調べた。'),
    ('バスにするか徒歩にするかタクシーにするか悩んでる。','地図を見た。'),
    ('電車にするか徒歩にするか悩んでる。','バスの時刻表を調べた。'),
    ('自炊にするか外食にするかもう迷っていない。','食材を見た。'),
    ('同僚が誘われた勉強会に参加しようか迷っています。','日程を見た。'),
    ('友人に誘われた食事会に行こうか迷ったけど、','参加した。'),
    ('週末の展示会に行こうか迷っているけど、',''),
    ('本を買おうか迷っているけど、','結局買った。'),
])
def test_distinct_options_and_matched_preparation(memo,action):
    assert not q.pending_experience(memo,action)

