"""Ask about the author's own unresolved experience, including a separate action."""
import pytest

from cocolon_meaning_experience_engine.natural_reply import NaturalReply
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import _active_application_owner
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
    assert question['text'] == (f'「{focus}」という場面で、理由として思い当たることはありますか。' if reason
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
    replies = iter((opening, draft))

    async def provider(material):
        return NaturalReply(next(replies), QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    started = run(owner.start(user, parent))
    assert started['issued_count'] == 1
    assert run(owner.get(user, parent)) == started
    result = run(answer(owner, user, started, clarification))
    assert result['state'] == 'COMPLETED' and run(owner.get(user, parent)) == result
    text = result['current_observation']['text']
    assert expected in text and '不安' in text and unsupported not in text
    assert any(e['kind'] == 'ANSWER' and e['text'] == clarification for e in result['timeline'])
