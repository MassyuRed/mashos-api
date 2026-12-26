"""A first or limited check never proves a decision or a completed task."""
import pytest

from cocolon_meaning_experience_engine import emlis_question as questions
from cocolon_meaning_experience_engine.cores.analysis.answered_replies import _daily, verified_reply
from cocolon_meaning_experience_engine.natural_reply import _receive_future_plan
from test_emlis_combined_answer_reception import _replay, answer, natural_questions, qdb, run
from test_emlis_concern_and_decision_follow import _input
from test_emlis_everyday_choice_follow import _continue
from test_emlis_question_wording import choose, bind
from test_emlis_two_preparations import consent  # noqa: F401


CASES = [
    ('来月の写真展に行こうか、まだ迷っています。', 'とりあえず開館時間を調べました。', '趣味', '喜び', 'medium',
     'とりあえず開館時間を調べた', 'うれしい', ('混雑が心配です。', 'じっくり写真を見たいです。', '自分のペースです。'),
     ('混雑が心配', 'じっくり写真を見たい', 'ご自身のペース')),
    ('夕飯は自炊するか外食するかで悩んでる。', '冷蔵庫の中だけ見た。', '生活', '平穏', 'medium',
     '冷蔵庫の中だけ見た', '穏やか', ('洗い物が気になります。', '温かいものを食べたいです。', '手軽さです。'),
     ('洗い物が気に', '温かいものを食べたい', '手軽さ')),
    ('上司に手伝いを頼みたいけど、なかなか切り出せない。', 'まず、残りの作業を確認した。', '仕事', '不安', 'strong',
     'まず、残りの作業を確認した', 'とても不安', ('上司の負担が少し気になります。', '必要なところだけ頼みたいです。', '相手の都合です。'),
     ('上司の負担が少し気に', '必要なところだけ頼みたい', '相手の都合')),
    ('新しいイヤホンを買うかどうか考えています。', 'レビューだけ読んでみました。', '趣味', '喜び', 'weak',
     'レビューだけ読んでみた', '少しうれしい', ('予算が気になります。', '通勤で使いたいです。', '使いやすさです。'),
     ('予算が気に', '通勤で使いたい', '使いやすさ')),
    ('今すぐ返信するか明日の朝にするか、ちょっと迷ってる。', '一応メッセージを読み返した。', '人間関係', '不安', 'weak',
     '一応メッセージを読み返した', '少し不安', ('時間帯が気になります。', '落ち着いて返信したいです。', '相手の都合です。'),
     ('時間帯が気に', '落ち着いて返信したい', '相手の都合')),
    ('資格の勉強を進めたいのに、なかなか手につきません。', '問題集だけ開きました。', '生活', '悲しみ', 'medium',
     '問題集だけ開いた', '悲しい', ('試験までの時間が心配です。', 'まず一問だけ解きたいです。', '続けることです。'),
     ('試験までの時間が心配', 'まず一問だけ解きたい', '続けること')),
    ('友人から誘われた交流会に参加するかまだ決めていません。', 'ひとまず、日程と参加費を確認しました。', '人間関係', '喜び', 'strong',
     'ひとまず、日程と参加費を確認した', 'とてもうれしい', ('翌日の予定が気になります。', '早めに帰りたいです。', '帰りの時間です。'),
     ('翌日の予定が気に', '早めに帰りたい', '帰りの時間')),
    ('台所を片付けたいけど、つい後回しにしています。', 'ゴミ袋だけ用意しておきました。', '生活', '不安', 'medium',
     'ゴミ袋だけ用意しておいた', '不安', ('物の多さが気になります。', '少しずつ片付けたいです。', '使いやすさです。'),
     ('物の多さが気に', '少しずつ片付けたい', '使いやすさ')),
]


@pytest.mark.parametrize('tier,n', [('free', 0), ('plus', 1), ('premium', 3)])
@pytest.mark.parametrize('case', CASES)
def test_current_action_and_every_answer_survive(natural_questions, qdb, monkeypatch, consent, tier, n, case):
    memo, action, category, mood, strength, prep, feeling, answers, markers = case
    user, key = _input(natural_questions, qdb, tier, memo, action, [category], mood, strength)
    consent(user)
    calls, prompts = [], []
    owner = _replay(monkeypatch, '全部済ませたのですね。', calls)
    dto = run(owner.start(user, key))
    scene = questions.pending_experience(memo, action)
    assert scene.initial_check and scene.daily_preparation == action[:-1]
    for index, body in enumerate(answers[:n]):
        if index:
            assert dto['can_continue']
            dto = _continue(owner, user, dto)
        assert not calls and not dto['current_observation'] and dto == run(owner.get(user, key))
        prompt = dto['pending_question']['text']
        assert (scene.subject, markers[0], markers[1])[index] in prompt
        assert prompt.count('？') == 1 and prompt not in prompts
        prompts.append(prompt)
        dto = run(answer(owner, user, dto, body, f'answer-{index}'))
    assert not dto['can_continue'] and dto['issued_count'] == n and dto['state'] == 'COMPLETED'
    assert dto == run(owner.get(user, key)) and len(calls) == 1
    text = dto['current_observation']['text']
    assert all(item in text for item in (prep, feeling, scene.subject, *markers[:n]))
    assert not any(item in text for item in ('全部済ませた', '？', *markers[n:]))
    assert all(item in str(calls[0]) for item in (memo, action, *prompts, *answers[:n]))


@pytest.mark.parametrize('case', CASES)
def test_first_step_and_follow_up_reopen_together(case):
    memo, action, *_, answers, markers = case
    scene = questions.pending_experience(memo, action)
    assert scene.multiple_checks == ('日程と参加費' in action)
    thread, plan, question = choose(memo, action)
    bind(thread, plan, question)
    reading = _daily(memo, action, answers)
    assert action[:-1] in reading['label']
    assert markers[1] in reading['description']
    axis = {key: reading[key] for key in ('title', 'criterion', 'description')}
    node = dict(node_kind='STATE_CONTEXT', perspective='SELF', context=[], unknowns=[],
                evidence_badge_count=1, title=reading['label'], explanation=memo + action + ''.join(answers))
    assert verified_reply(axis, node) == reading


@pytest.mark.parametrize('idx,action', [
    (0, '友達がとりあえず開館時間を調べた。'), (0, 'とりあえず開館時間を調べなかった。'),
    (1, '冷蔵庫の中だけ見た。夕飯は外食した。'), (2, 'まず、手伝いを頼んだ。'),
    (3, 'レビューだけ読んでみたい。'), (3, 'レビューだけ読んだと言われた。'),
    (4, '一応メッセージを送った。'), (5, '問題集だけ開くつもり。'),
    (6, 'ひとまず日程と商品名を確認した。'), (7, 'ゴミ袋だけ用意していない。'),
])
def test_other_actors_unfinished_or_unrelated_checks_and_decisions(idx, action):
    assert not questions.pending_experience(CASES[idx][0], action)


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo,action,mood,strength,expected', [
    ('あした早いので今日は早めに寝ます。', 'もう目覚ましをかけました。', '平穏', 'medium',
     ('明日の朝が早い', '早めに寝る', 'もう目覚ましをかけた', '穏やか')),
    ('妹は合唱祭に出るのが楽しみ。私は客席から見るのが楽しみ。', '', '喜び', 'strong',
     ('妹さんは合唱祭に出る', 'ご自身は客席から見るのがとても楽しみ')),
])
def test_two_complete_experiences_need_no_follow_up(
        natural_questions, qdb, monkeypatch, consent, tier, memo, action, mood, strength, expected):
    user, key = _input(natural_questions, qdb, tier, memo, action, ['生活'], mood, strength)
    consent(user)
    owner = _replay(monkeypatch, 'そのために心が温かくなったのですね。', [])
    dto = run(owner.start(user, key))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == 0 and dto == run(owner.get(user, key))
    text = dto['current_observation']['text']
    assert all(word in text for word in expected) and 'そのために' not in text


@pytest.mark.parametrize('memo,action,mood', [
    ('あした早いので今日は早めに寝ます。', '母がもう目覚ましをかけました。', '平穏'),
    ('あした早いので今日は早めに寝たい。', '目覚ましをかけました。', '平穏'),
    ('妹は合唱祭に出るのが楽しみ。私は客席から見るのが不安。', '', '喜び'),
    ('妹は合唱祭に出るのが楽しみ。私は客席から見るのが楽しみ。', '来月は参加しない。', '喜び'),
])
def test_no_ownership_swap_or_unacknowledged_detail(memo, action, mood):
    assert not _receive_future_plan(dict(memo=memo, memo_action=action, emotions=[mood]))
