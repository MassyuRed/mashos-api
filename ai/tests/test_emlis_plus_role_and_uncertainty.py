"""Ask about the author's own unresolved experience, including a separate action."""
import pytest

from cocolon_meaning_experience_engine.natural_reply import NaturalReply
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import _active_application_owner
from test_emlis_natural_reply_application import _pre_rollout_application_owner, _archived_text
from test_emlis_q2_application import answer, run


@pytest.mark.parametrize('tier,memo,action,focus', [
    ('plus', '商店街で受付係を頼まれたとき、胸がドキドキしました。', '', '受付係'),
    ('plus', '今日、研究会で司会を任された直後、心臓がどきどきした。', '', '司会'),
    ('plus', '地域の集まりで会計係を依頼された瞬間、胸が高鳴った。', '', '会計係'),
    ('plus', '研究会で記録係に指名されたとき、手が震えました。', '', '記録係'),
    ('plus', '読書会で司会を頼まれて胸が高鳴った。', '水筒を棚に戻しました。', '司会'),
    ('plus', '読書会で司会を頼まれて胸が高鳴った。', '人前で話すのが好きだからです。', None),
    ('plus', '読書会で司会を頼まれて胸が高鳴った。', '緊張を抑えるために水筒を棚に戻しました。', None),
    ('plus', '妹は研修で受付係を頼まれたとき、胸がドキドキしました。', '', None),
    ('plus', '研究会で記録係に指名されたとき、手が震えました。役割が重いと思ったからです。', '', None),
    ('plus', '研修で記録係に指名されたら、胸が高鳴ると思います。', '', None),
    ('free', '商店街で受付係を頼まれたとき、胸がドキドキしました。', '', None),
    ('plus', '奥の席を選びました。なぜそうしたのか、自分でもまだ分かりません。', '', '奥の席を選びました'),
    ('plus', '奥の席を選びました。どうしてなのか、よくわからない。', '', '奥の席を選びました'),
    ('plus', '図書室で窓を開けました。窓側の机で前より落ち着いて読めました。どうしてそう感じたのか、まだ分かりません。',
     '', '窓側の机で前より落ち着いて読めました'),
    ('plus', '空気が変わったので、窓側の机で落ち着いて読めました。どうしてそう感じたのか、まだ分かりません。', '', None),
    ('plus', '妹が窓側の机で落ち着いて読めました。なぜそう感じたのか、まだ分かりません。', '', None),
    ('plus', '今日、図書室で同僚は落ち着いて読めました。どうしてそう感じたのか、まだ分かりません。', '', None),
    ('plus', '図書室で友人も落ち着いて読めました。その理由は分かりません。', '', None),
    ('plus', '私は窓側の机で前より落ち着いて読めました。なぜそう感じたのか、まだ分かりません。',
     '', '私は窓側の机で前より落ち着いて読めました'),
    ('plus', '私は窓が開いて前より落ち着いて読めました。その理由がまだ分かりません。',
     '', '私は窓が開いて前より落ち着いて読めました'),
    ('plus', '教室で何度練習しても不安でした。その理由がまだ分かりません。', '', '教室で何度練習しても不安でした'),
    ('free', '窓側の机で前より落ち着いて読めました。どうしてそう感じたのか、まだ分かりません。', '', None),
    ('plus', '奥の席を選びました。なぜそう感じたのか、まだ分かりません。', '', None),
    ('plus', '妹が奥の席を選びました。なぜそうしたのか、自分でもまだ分かりません。', '', None),
    ('plus', '静かだったから奥の席を選びました。なぜそうしたのか、まだ分かりません。', '', None),
])
def test_plus_asks_only_for_a_missing_first_person_interpretation(
        natural_questions, qdb, monkeypatch, tier, memo, action, focus):
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    assert 'code' not in qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, action])

    async def provider(material):
        return NaturalReply('お話しくださったことを受け取りました。', 'synthetic-single-provider',
                            material.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    started = run(owner.start(user, parent))
    assert run(owner.get(user, parent)) == started
    assert started['issued_count'] == int(focus is not None)
    if focus is None:
        assert started['state'] == 'COMPLETED' and started['pending_question'] is None
        return
    question = started['pending_question']
    reason = focus + '。' in memo
    trigger = 'そうした' if '選びました' in focus else 'そう感じた'
    assert question['text'] == (f'「{focus}」と書かれていますが、{trigger}きっかけに心当たりはありますか？' if reason
                                else f'「{focus}」と聞いて、どんなことをイメージしましたか？')
    authored = '静かな場所で集中したかったからです。' if reason else '皆の前に立つ場面を想像しました。'
    completed = run(answer(owner, user, started, authored))
    assert (completed['state'], completed['issued_count'], completed['pending_question']) == ('COMPLETED', 1, None)
    assert run(owner.get(user, parent)) == completed
    assert any(event['kind'] == 'ANSWER' and event['question_id'] == question['question_id']
               and event['text'] == authored for event in completed['timeline'])


@pytest.mark.parametrize('tier,memo,action,topic', [
    ('plus', '新しい職場が不安です。', '', '新しい職場'),
    ('plus', '来月からの新しい環境について、少し不安です。', '', '来月からの新しい環境'),
    ('plus', '私は今の職場の人間関係がとても不安です。', '', '今の職場の人間関係'),
    ('plus', '学校の雰囲気が不安です。', '', '学校の雰囲気'),
    ('plus', '新しい職場が不安です。', '朝の会議に間に合うかが不安です。', None),
    ('plus', '新しい職場が不安です。先輩と話せるか心配です。', '', None),
    ('plus', '通勤に時間がかかるので新しい職場が不安です。', '', None),
    ('plus', '妹の新しい職場が不安です。', '', None),
    ('plus', '妹は「新しい職場が不安です」と言いました。', '', None),
    ('plus', '新しい職場が不安だと思っていましたが、今は平気です。', '', None),
    ('free', '新しい職場が不安です。', '', None),
])
def test_ask_which_part_of_the_setting_is_uncertain(natural_questions, qdb, monkeypatch,
                                                     tier, memo, action, topic):
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    assert 'code' not in qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, action])

    async def provider(material):
        return NaturalReply('不安な気持ちを聞かせてくださったんですね。', 'synthetic-single-provider',
                            material.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    started = run(owner.start(user, parent))
    assert run(owner.get(user, parent)) == started
    assert started['issued_count'] == int(topic is not None)
    if topic is not None:
        question = started['pending_question']
        assert question['text'] == f'「{topic}」について、どんなことが不安ですか？'
        completed = run(answer(owner, user, started, '初対面の人に話しかけられるかが心配です。'))
        assert completed['state'] == 'COMPLETED' and completed['issued_count'] == 1
        assert completed['pending_question'] is None and run(owner.get(user, parent)) == completed


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo,action,focus', [
    ('職場の会議で、初めて進行役を頼まれて胸が高鳴った。', '', '進行役'),
    ('委員会で、初めて書記を任されました。', '', '書記'),
    ('昨日、読書会で、司会を任されました。', '', '司会'),
    ('そのとき、胸が高鳴りました。', '職場の会議で、初めて進行役を頼まれた。', '進行役'),
    ('新しい職場に少し不安を感じています。', '', '新しい職場'),
    ('来月からの職場でうまくやれるか心配です。', '', '来月からの職場'),
    ('来週の司会が不安です。', '', '来週の司会'),
    ('明日の会議の進行役が不安です。', '', '明日の会議の進行役'),
    ('来月の異動について、少し心配です。', '', '来月の異動'),
    ('これからの仕事が不安です。', '', 'これからの仕事'),
    ('時間が足りないので司会が不安です。', '', None),
    ('妹の来週の司会が不安です。', '', None),
    ('妹が委員会で、初めて書記を任されました。', '', None),
    ('来月の異動が不安です。', '先輩に相談できるかが不安です。', None),
    ('妹が来週の会議で司会をすることになりました。', '', None),
    ('来週の会議で司会をすることになったら、胸が高鳴ると思う。', '', None),
    ('委員会で書記を担当することになった。', '話し合いを記録する役だと思いました。', None),
    ('通勤に時間がかかるので、新しい職場で働くことが不安です。', '', None),
    ('新しい職場で働くことになって不安です。', '先輩に相談できるかが不安です。', None),
    ('弟が新しい部署に異動することが心配です。', '', None),
    ('新しい部署に異動することが心配でしたが、今は安心です。', '', None),
    ('来月から別の会社に通うことになり、少し心配です。', '', '来月から別の会社に通うこと'),
    ('来週から新しい職場で働くのが少し不安です。', '', '来週から新しい職場で働く'),
    ('新しい学校に通うのが心配です。', '', '新しい学校に通う'),
    ('朝礼で初めて司会をすることになって、とても不安です。', '', '朝礼で初めて司会をすること'),
    ('委員会で書記を務めるのが不安です。', '', '委員会で書記を務める'),
    ('妹が新しい会社で働くのが心配です。', '', None),
    ('委員会で書記を務めるのが不安です。話を聞き取れるか心配だからです。', '', None),
    ('新しい学校に通うことになったら、不安かもしれない。', '', None),
    ('司会をしたいけれど、今は引き受けられない。', '', None),
    ('来週の発表会で案内役をすることになった。', '', '案内役'),
    ('読書会の記録係を担当することになりました。', '', '記録係'),
    ('仮に職場の会議で、初めて進行役を頼まれて胸が高鳴った。', '', None),
])
def test_concrete_first_question_tracks_the_authors_own_missing_detail(
        natural_questions, qdb, monkeypatch, tier, memo, action, focus):
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    assert 'code' not in qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, action])

    async def provider(material):
        return NaturalReply('お話を聞かせてくださったのですね。', 'synthetic-single-provider',
                            material.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    started = run(owner.start(user, parent))
    assert run(owner.get(user, parent)) == started
    ask = focus is not None and tier != 'free'
    assert started['issued_count'] == int(ask)
    if ask:
        question = started['pending_question']
        assert f'「{focus}」' in question['text']
        reason = ('皆の前に立つ場面を想像しました。' if 'イメージ' in question['text']
                  else '先輩に相談できるかが不安です。')
        answered = run(answer(owner, user, started, reason))
        assert answered['issued_count'] == 1 and run(owner.get(user, parent)) == answered
        assert any(e['kind'] == 'ANSWER' and e['text'] == reason for e in answered['timeline'])


@pytest.mark.parametrize('tier', ['plus', 'premium'])
@pytest.mark.parametrize('memo,opening,clarification,draft,expected,unsupported', [
    ('来月からの職場でうまくやれるか心配です。', '失敗を恐れているのですね。',
     '先輩に相談できるかが心配です。', '先輩への相談が不安の根底にあるのですね。',
     '先輩に相談できるかという点', '根底'),
    ('職場の会議で、初めて進行役を頼まれて胸が高鳴った。',
     '初めての重みと期待を感じます。', '意見を聞いて順番を決める役だと思いました。',
     'Emlisも、その高鳴りに心から喜びを感じています。', '意見を聞いて順番を決める役だと思った', '喜び'),
    ('新しい職場に少し不安を感じています。', 'その弱くても確かな不安を感じます。',
     '職場で一人にならないかが不安です。', '誰かに認められたいという切実な願いがあるのですね。',
     '新しい職場で一人にならないか', '認められ'),
])
def test_first_clarification_preserves_selected_anxiety_without_assigning_a_motive(
        natural_questions, qdb, monkeypatch, tier, memo, opening, clarification, draft, expected, unsupported):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    replies = iter((draft,))

    async def provider(material):
        return NaturalReply(next(replies), QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    started = run(owner.start(user, parent))
    assert started['issued_count'] == 1
    assert started['current_observation'] is None
    assert run(owner.get(user, parent)) == started
    result = run(answer(owner, user, started, clarification))
    assert result['state'] == 'COMPLETED' and run(owner.get(user, parent)) == result
    text = result['current_observation']['text']
    assert expected in text and ('心配' if '心配' in memo else '不安') in text and unsupported not in text
    assert any(e['kind'] == 'ANSWER' and e['text'] == clarification for e in result['timeline'])


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo,focus,fragment', [
    ('来週の会議で、初めて司会をすることになりました。', '司会', '司会をすることにな'),
    ('来週の会議で進行役を務めることになって、胸が高鳴りました。', '進行役', '胸が高鳴'),
    ('来月から新しい職場で働くことになって、少し不安です。', '来月から新しい職場で働くこと', '少し不安'),
    ('新しい部署に異動することが心配です。', '新しい部署に異動すること', '心配'),
])
def test_upcoming_change_is_not_a_success_or_an_inferred_motive(
        natural_questions, monkeypatch, tier, memo, focus, fragment):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, _, _ = natural_questions(tier=tier, memo=memo)

    async def provider(material):
        return NaturalReply('新しい挑戦を引き受けた喜びや、失敗への恐れがありますね。', QWEN_9B_NATURAL_ALIAS,
                            material.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    started = run(owner.start(user, parent))
    assert run(owner.get(user, parent)) == started
    assert started['issued_count'] == int(tier != 'free')
    if tier == 'free':
        text = started['current_observation']['text']
        assert fragment in text and all(x not in text for x in ('喜び', '引き受け', '失敗', 'なりた'))
        assert started['pending_question'] is None
        return
    question = started['pending_question']
    assert started['current_observation'] is None
    assert f'「{focus}」' in question['text']
    skipped = run(owner.action(user, started['thread_id'], action='skip', expected_revision=started['revision'],
                               idempotency_key='skip-change', question_id=question['question_id']))
    assert skipped['state'] == 'COMPLETED' and run(owner.get(user, parent)) == skipped
    text = skipped['current_observation']['text']
    assert fragment in text and all(x not in text for x in ('喜び', '引き受け', '失敗', 'なりた'))


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo,draft,expected,removed', [
    ('妹が来週の会議で司会をすることになりました。',
     '妹の成功を願っているからこその不安ですね。', '妹さんが来週の会議で司会をする', '成功'),
    ('通勤に時間がかかるので、新しい職場で働くことが不安です。',
     '新しい職場への期待と緊張が入り交じっていますね。', '通勤に時間がかかる', '期待'),
])
def test_change_keeps_the_other_person_and_an_explained_concern(
        natural_questions, monkeypatch, tier, memo, draft, expected, removed):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, _, _ = natural_questions(tier=tier, memo=memo)

    async def provider(material):
        return NaturalReply(draft, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    result = run(owner.start(user, parent))
    assert result['issued_count'] == 0 and result['state'] == 'COMPLETED'
    assert run(owner.get(user, parent)) == result
    text = result['current_observation']['text']
    assert expected in text and '不安' in text and removed not in text


@pytest.mark.parametrize('tier', ['plus', 'premium'])
@pytest.mark.parametrize('written,legacy', [
    ('職場で一人にならないかが不安です。', True),
    ('先輩に相談できるかが心配です。', True),
    ('「職場で一人にならないかが不安です」と友達が言いました。', False),
    ('先輩に相談できるかが心配ですか？', False),
    ('もし転職するなら、職場で一人にならないかが不安です。', False),
    ('妹が先輩に相談できるかが心配です。', False),
])
def test_setting_answer_does_not_rewrite_an_old_checkpoint_or_assume_a_speaker(
        natural_questions, monkeypatch, tier, written, legacy):
    from cocolon_meaning_experience_engine import emlis_answer_update, setting_concern
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS
    from emlis_thread_service import _json, _request

    user, parent, _, _ = natural_questions(tier=tier, memo='新しい職場が不安です。')

    async def provider(material):
        return NaturalReply('新しい職場のことをお話しくださったのですね。',
                            QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    started = run(owner.start(user, parent))
    with monkeypatch.context() as prior:
        if legacy:
            prior.setattr(emlis_answer_update, 'setting_concern_detail', lambda *_: None)
            prior.setattr(setting_concern, 'setting_concern_detail', lambda *_: None)
        completed = run(answer(owner, user, started, written))
    assert completed['answer_saved'] and not completed['meaning_updated']
    saved = run(owner.store.read(user, input_id=parent))
    checkpoint, = [e['payload'] for e in saved['events'] if e['kind'] == 'MEANING_UPDATE']
    restored = emlis_answer_update.prepare_emlis_meaning(_request(saved, checkpoint_ref=checkpoint['checkpoint_id']))
    assert _json(restored.checkpoint) == checkpoint and not restored.accepted_nuclei
    assert run(owner.get(user, parent)) == completed


@pytest.mark.parametrize('tier', ['plus', 'premium'])
@pytest.mark.parametrize('memo,earlier,old,new', [
    ('来週の会議で、初めて司会をすることになりました。', '前回の会議で司会をしました。',
     '司会をした', '初めて司会をすることになって、とても不安'),
    ('新しい部署に異動することが心配です。', '前に別の部署に異動したとき、少し不安でした。',
     '別の部署に異動したときは少し不安', '新しい部署に異動することがとても心配'),
])
def test_history_before_transition_question_keeps_two_occasions_separate(
        natural_questions, qdb, monkeypatch, tier, memo, earlier, old, new):
    import json
    from test_emlis_natural_reply_application import insert_past
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    history = insert_past(qdb, user, earlier, days=2)
    for entry, strength in ((parent, 'strong'), (history, 'weak')):
        assert 'code' not in qdb.query('update public.emotions set emotions=$2,emotion_details=$3 where id=$1',
            [entry, ['不安'], json.dumps([dict(type='不安', strength=strength)])])

    async def provider(material):
        return NaturalReply('10日前の成功体験が不安につながったのでしょう。', QWEN_9B_NATURAL_ALIAS,
                            material.source_prefix_ref)

    owner = _pre_rollout_application_owner(monkeypatch, provider, 'paid')
    started = run(owner.start(user, parent))
    assert started['issued_count'] == 1 and run(owner.get(user, parent)) == started
    text = _archived_text(owner, user, parent, started)
    assert old in text and new in text and '成功体験' not in text and '10日前' not in text


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo,emotion,draft,kept,removed', [
    ('市民講座で司会を任されました。', '喜び', '司会を引き受けたことで、大きな不安を感じているのですね。',
     ('司会', '任され', 'とてもうれしい'), ('不安', '引き受け')),
    ('音楽会で受付係を頼まれた。', '不安', '受付係を頼まれて、うれしかったのですね。',
     ('受付係', '頼まれ', '不安'), ('うれし', '引き受け')),
    ('休日出勤を引き受けるか、断るか迷っている。', '不安', '休日出勤を引き受けて、うれしかったのですね。',
     ('迷って', '不安'), ('うれしい', '引き受けて')),
    ('休日出勤を引き受けるか迷っています。', '不安', '休日出勤を引き受けたのですね。',
     ('迷って', '不安'), ('引き受けた',)),
    ('応募を見送ったのに、なぜか安心しました。', '平穏', '期待していた結果とは違っても、安心したのですね。',
     ('応募を見送った', '安心した'), ('期待', '結果')),
    ('先生に「無理しないで」と言われて、なぜか嬉しかった。', '喜び', '先生の温かい気遣いに、救われたのですね。',
     ('無理しないで', '嬉しかった'), ('気遣い', '救われ')),
])
def test_shared_reception_keeps_the_selected_feeling_and_an_open_choice(
        natural_questions, qdb, monkeypatch, tier, memo, emotion, draft, kept, removed):
    import json
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    assert 'code' not in qdb.query('update public.emotions set emotions=$2::text[],emotion_details=$3 where id=$1',
        [parent, [emotion], json.dumps([dict(type=emotion, strength='strong')])])

    async def provider(material):
        return NaturalReply(draft, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    owner = _pre_rollout_application_owner(monkeypatch, provider, 'paid')
    result = run(owner.start(user, parent))
    assert run(owner.get(user, parent)) == result
    text = _archived_text(owner, user, parent, result)
    assert all(fragment in text for fragment in kept) and not any(fragment in text for fragment in removed), text
    assert result['issued_count'] == int(tier != 'free' and (emotion == '不安' or 'なぜか' in memo))
