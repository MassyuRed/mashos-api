"""An imagined outcome, a preparation and an actual commitment must stay distinct."""
from dataclasses import replace

import pytest

from cocolon_meaning_experience_engine import emlis_question as questions
from test_emlis_combined_answer_reception import _replay
from test_emlis_concern_and_decision_follow import _input
from test_emlis_everyday_choice_follow import _continue
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_q2_application import answer, run
from test_emlis_question_wording import bind, choose


CASES = [
    ('先輩に相談するか自分で進めるか、まだ決めかねている。', '資料を読み返した。', '仕事', '不安', 'strong',
     ('先輩の負担です。', '進め方を確認したいです。', '相手の時間です。'),
     ('先輩に相談するか、自分で進めるか', 'まだ決めかねてい', '資料を読み返した', 'とても不安'),
     ('先輩の負担', '進め方を確認したい', '相手の時間'), '先輩に相談するかどうか'),
    ('自分で考えるか姉に相談するか迷ってる。', '相談したいことをメモした。', '人間関係', '不安', 'weak',
     ('姉の都合が気になります。', '話を聞いてほしいです。', '自分の気持ちです。'),
     ('自分で考えるか、姉に相談するか', '迷ってい', '相談したいことをメモした', '少し不安'),
     ('姉の都合', '話を聞いてほしい', 'ご自身の気持ち'), '姉に相談するかどうか'),
    ('週末の写真展に行こうかどうか、迷い中。', '開館時間を調べた。', '趣味', '喜び', 'medium',
     ('混雑です。', 'ゆっくり作品を見たいです。', '自分のペースです。'),
     ('週末の写真展に行くかどうか', '迷ってい', '開館時間を調べた', 'うれしい'),
     ('混雑', 'ゆっくり作品を見たい', 'ご自身のペース'), '週末の写真展に行くかどうか'),
    ('予定表を見た。来月の同窓会に参加するかどうか考えています。', '', '人間関係', '不安', 'medium',
     ('帰りの時間が心配です。', '久しぶりに友達と話したいです。', '翌日の予定です。'),
     ('来月の同窓会に参加するかどうか', '考えてい', '予定表を見た', '不安'),
     ('帰りの時間が心配', '久しぶりに友達と話したい', '翌日の予定'), '来月の同窓会に参加するかどうか'),
    ('陶芸教室に申し込むか、今回は見送るかで悩んでいる。', '受講料を確認した。', '趣味', '不安', 'medium',
     ('費用が気になります。', '新しいことに挑戦したいです。', '予算です。'),
     ('陶芸教室に申し込むか、今回は見送るか', '悩んでい', '受講料を確認した', '不安'),
     ('費用', '新しいことに挑戦したい', '予算'), '陶芸教室に申し込むかどうか'),
    ('今度の講習会に申し込もうかどうか決めきれない。', '案内を読んだ。', '学習', '平穏', 'weak',
     ('日程です。', '仕事に活かしたいです。', '学べる内容です。'),
     ('今度の講習会に申し込むかどうか', '決めきれない', '案内を読んだ', '少し穏やか'),
     ('日程', '仕事に活かしたい', '学べる内容'), '今度の講習会に申し込むかどうか'),
]


@pytest.mark.parametrize('tier,limit', [('free', 0), ('plus', 1), ('premium', 3)])
@pytest.mark.parametrize('memo,action,category,emotion,degree,answers,facts,details,focus', CASES)
def test_actual_question_order_and_saved_response(natural_questions, qdb, monkeypatch, tier, limit, memo, action,
                                                category, emotion, degree, answers, facts, details, focus):
    user, key = _input(natural_questions, qdb, tier, memo, action, [category], emotion, degree)
    calls = []
    owner = _replay(monkeypatch, 'もう相談して参加を決めたのですね。どうでしたか？', calls)
    dto = run(owner.start(user, key))
    for i, words in enumerate(answers[:limit]):
        _question_only(dto)
        assert dto == run(owner.get(user, key)) and not calls
        prompt = dto['pending_question']['text']
        assert prompt.count('？') == 1 and (facts[0], details[0], details[1])[i] in prompt
        if i == 1 and '相談' not in focus:
            assert 'もし' in prompt
        if i == 2:
            assert focus in prompt and '何を大切に' in prompt
        dto = run(answer(owner, user, dto, words, f'answer-{i}'))
        assert dto['answer_assessment'] == 'RESOLVED'
        if i + 1 < limit:
            dto = _continue(owner, user, dto)
    assert dto == run(owner.get(user, key)) and len(calls) == 1
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == limit and not dto['can_continue']
    text = dto['current_observation']['text']
    assert all(term in text for term in (*facts, *details[:limit])), text
    assert not any(term in text for term in details[limit:])
    assert text.count('と伺いました') <= 1
    assert not any(word in text for word in ('決めた', '相談したの', '参加した', '申し込んだ', '見送った', '？'))
    if limit == 3 and '相談' not in focus:
        assert 'もし' in text
    assert [e['text'] for e in dto['timeline'] if e['kind'] == 'ANSWER'] == list(answers[:limit])


@pytest.mark.parametrize('memo,action', [
    ('同僚が写真展に行くかどうか迷っている。', ''),
    ('陶芸教室に申し込むか見送るかで悩んでいた。', ''),
    ('陶芸教室に申し込むか見送るかで悩んでいる。', '今回は見送ることにした。'),
    ('自分で考えるか姉に相談するか迷ってる。', '今は話したくないです。'),
    ('写真展に行くかどうか迷っている。', '行かないことにした。'),
    ('上司に相談するか自分で進めるか迷ってる。', '上司に相談した。'),
    ('同窓会に参加するかどうか迷っている。', 'もう断った。'),
    ('同窓会に参加するかどうか迷っている。', '費用が気になります。'),
    ('美術館に行こうかどうか考えている。', '友達が開館時間を調べた。'),
    ('講習会に申し込むか迷っている。', '申し込んだ。'),
    ('参加費を確認した。懇親会に参加するか考え中です。', '参加費を確認した。'),
])
def test_no_unfounded_question(memo, action):
    assert not questions.pending_experience(memo, action)
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        assert not choose(memo, action, tier=tier)[2]


@pytest.mark.parametrize('memo,action,expected', [
    ('誰かに相談するか自分で進めるか迷っている。', '資料を見直した。', '誰かに相談するか、自分で進めるか'),
    ('自分で調べるか誰かに相談するか迷い中。', '質問を整理した。', '自分で調べるか、誰かに相談するか'),
    ('図書館に行こうかどうか迷っています。', '休館日を調べた。', '図書館に行くかどうか'),
    ('懇親会に参加するか考え中です。', '予定表を見た。', '懇親会に参加するかどうか'),
    ('来週の市民講座に申し込むか見送るか決めてない。', '日程を確認した。', '来週の市民講座に申し込むか、見送るか'),
])
@pytest.mark.parametrize('layout', ['separate', 'choice_first', 'action_first'])
def test_keep_both_facts(memo, action, expected, layout):
    note, act = {'separate': (memo, action), 'choice_first': (memo + action, ''),
                 'action_first': (action + memo, '')}[layout]
    scene = questions.pending_experience(note, act)
    assert scene.subject == expected and scene.daily_preparation == action[:-1]
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        thread, plan, issued = choose(note, act, tier=tier)
        assert issued and issued.prompt_private.startswith(expected)
        assert len(issued.decision.supporting_evidence_refs) == 2
        bind(thread, plan, issued)
        target, = [n for n in plan.nuclei if n.nucleus_id in issued.decision.affected_meaning_refs]
        assert thread.resolver().resolve(target.source_span_ids[0]).raw_text == memo[:-1]


def test_do_not_transfer_concern_to_another_contact_or_drop_the_writers_degree():
    scene = questions.pending_experience(*CASES[0][:2])
    assert not questions.schedule_prompt(scene, ['後輩の負担です。'])
    assert not questions.schedule_prompt(scene, ['今は答えたくありません。'])
    assert not questions.schedule_prompt(scene, ['特にありません。'])
    words = ['先輩の時間が少し気になります。']
    assert '先輩の時間が少し気になる' in questions.schedule_prompt(scene, words)[1]
    words.append('できれば意見を聞きたいです。')
    assert 'できれば意見を聞きたい' in questions.schedule_prompt(scene, words)[1]
    assert not questions.schedule_prompt(scene, words + ['まだ分かりません。'])


@pytest.mark.parametrize('memo', ['同窓会に行くかどうか迷っている。', '自分で考えるか姉に相談するか迷ってる。'])
def test_previous_issued_choice_prompt_is_still_accepted(memo, monkeypatch):
    with monkeypatch.context() as old:
        old.setattr(questions, '_everyday_choice', lambda *_: None)
        thread, plan, previous = choose(memo)
    assert previous
    bind(thread, plan, previous)
    with pytest.raises(ValueError, match='emlis_question_noncanonical'):
        bind(thread, plan, replace(previous, prompt_private='どちらを選びましたか？'))
