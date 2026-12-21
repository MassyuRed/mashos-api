"""Today's work or tomorrow's? A preparation is neither a decision nor its reason."""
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
    ('洗濯を今夜するか、明日の朝にするか決めきれない。', '天気予報を見た。', '生活', '不安', 'medium',
     ('天気が気になります。', '外に干したいです。', '乾きやすさです。'),
     ('洗濯を今夜するか、明日の朝にするか', '決めきれない', '天気予報を見た', '不安'),
     ('天気が気に', '外に干したい', '乾きやすさ'), '洗濯をいつするか'),
    ('今からレポートを書くか、明日に回すかで迷い中。', '締め切りを確認した。', '仕事', '不安', 'strong',
     ('締め切りが心配です。', '落ち着いて書きたいです。', '正確さです。'),
     ('今からレポートを書くか、明日に回すか', '迷ってい', '締め切りを確認した', 'とても不安'),
     ('締め切りが心配', '落ち着いて書きたい', '正確さ'), 'レポートをいつ書くか'),
    ('宿題を今日のうちに済ませるか明日にするか、まだ決めていません。', '残りのページ数を見た。', '学習', '平穏', 'weak',
     ('明日の予定です。', '早く終わらせたいです。', '睡眠時間です。'),
     ('宿題を今日のうちに済ませるか、明日にするか', 'まだ決めていない', '残りのページ数を見た', '少し穏やか'),
     ('明日の予定', '早く終わらせたい', '睡眠時間'), '宿題をいつ済ませるか'),
    ('予定表を見た。掃除を今やるか明日に回すか迷ってる。', '', '生活', '不安', 'weak',
     ('疲れです。', '少しずつ進めたいです。', '無理をしないことです。'),
     ('掃除を今やるか、明日に回すか', '迷ってい', '予定表を見た', '少し不安'),
     ('疲れ', '少しずつ進めたい', '無理をしないこと'), '掃除をいつするか'),
    ('朝食は自炊か外食か、まだ決まってない。', '食材を確認した。', '生活', '平穏', 'medium',
     ('準備の時間です。', 'おいしいものを食べたいです。', '栄養です。'),
     ('朝食は自炊か、外食か', 'まだ決まっていない', '食材を確認した', '穏やか'),
     ('準備の時間', 'おいしいものを食べたい', '栄養'), 'どちらにするか'),
    ('職場までバスで行くか歩くか、決め切れません。', 'バスの時間を調べた。', '仕事', '不安', 'medium',
     ('到着時間が気になる。', '早く着きたいです。', '交通費です。'),
     ('職場までバスで行くか、歩くか', '決めきれない', 'バスの時間を調べた', '不安'),
     ('到着時間', '早く着きたい', '交通費'), '移動手段'),
]


@pytest.mark.parametrize('tier,limit', [('free', 0), ('plus', 1), ('premium', 3)])
@pytest.mark.parametrize('memo,action,category,emotion,degree,answers,facts,details,focus', CASES)
def test_actual_question_order_and_saved_response(natural_questions, qdb, monkeypatch, tier, limit, memo, action,
                                                category, emotion, degree, answers, facts, details, focus):
    user, key = _input(natural_questions, qdb, tier, memo, action, [category], emotion, degree)
    calls = []
    owner = _replay(monkeypatch, '明日に決めたのですね。どうしてですか？', calls)
    dto = run(owner.start(user, key))
    for i, words in enumerate(answers[:limit]):
        _question_only(dto)
        assert dto == run(owner.get(user, key)) and not calls
        prompt = dto['pending_question']['text']
        assert prompt.count('？') == 1 and (facts[0], details[0], details[1])[i] in prompt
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
    assert not any(word in text for word in ('決めた', '終えた', '明日に回した', '？', '中程度', '交通費を大切に'))
    assert [e['text'] for e in dto['timeline'] if e['kind'] == 'ANSWER'] == list(answers[:limit])


@pytest.mark.parametrize('choice,action,expected', [
    ('今夜は洗濯するか明日に回すか迷っている。', '天気を調べた。', '洗濯をいつするか'),
    ('今から洗濯するか、明日洗濯するか、迷っています。', '洗濯物の量を確認した。', '洗濯をいつするか'),
    ('私は課題を今やるか、明日やるか決められません。', '範囲を調べました。', '課題にいつ取り組むか'),
    ('今日中に原稿を書くか明日の朝に回すか考え中です。', '期限を確認した。', '原稿をいつ書くか'),
    ('片付けを今日やるか明日にするか、悩み中。', '時計を見た。', '片付けをいつするか'),
    ('企画書を今まとめるか明日まとめるか決め切れません。', '資料を見た。', '企画書をいつまとめるか'),
    ('原稿を今仕上げるか明日に回すか迷い中。', '資料を見た。', '原稿をいつ仕上げるか'),
])
@pytest.mark.parametrize('layout', ['separate', 'choice_first', 'action_first'])
def test_only_the_timing_is_open(choice, action, expected, layout):
    memo, act = {'separate': (choice, action), 'choice_first': (choice + action, ''),
                 'action_first': (action + choice, '')}[layout]
    scene = questions.pending_experience(memo, act)
    assert scene.task_timing == expected and scene.daily_preparation == action[:-1]
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        thread, plan, issued = choose(memo, act, tier=tier)
        assert issued and issued.prompt_private == scene.prompt
        assert len(issued.decision.supporting_evidence_refs) == 2
        bind(thread, plan, issued)
        target, = [n for n in plan.nuclei if n.nucleus_id in issued.decision.affected_meaning_refs]
        assert thread.resolver().resolve(target.source_span_ids[0]).raw_text == choice[:-1]


@pytest.mark.parametrize('memo,action', [
    ('今夜洗濯をするか明日に回すか決めました。', ''),
    ('今からレポートを書くか、明日に回すかで迷い中。', '締め切りが明日だからです。'),
    ('掃除を今するか明日に回すか迷っています。', '疲れが心配です。'),
    ('今からレポートを書くか、明日に回すかで迷っている。', '明日やることにした。'),
    ('弟は宿題を今やるか明日にするか迷っている。', ''),
    ('洗濯を今するか明日にするか迷ってた。', ''),
    ('洗濯を今するか明日にするか迷い中らしい。', ''),
    ('レポートを今書くか明日に回すか迷い中。', '天気を確認した。'),
    ('予定表を見た。掃除を今やるか明日に回すか迷ってる。', '予定表を見た。'),
    ('掃除を今するか明日に回すか迷い中。', '兄が時計を見た。'),
    ('今日レポートを書くか明日原稿を書くか迷い中。', ''),
    ('宿題を今日やるか明日にするか決めていません。', '今日は答えたくないです。'),
])
def test_no_unfounded_question(memo, action):
    assert not questions.pending_experience(memo, action)
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        assert not choose(memo, action, tier=tier)[2]


@pytest.mark.parametrize('position', [0, 1, 2])
@pytest.mark.parametrize('ending', ['skip', '今は話したくありません。', 'まだ分かりません。', '特にありません。'])
def test_stop_without_guessing_a_time(natural_questions, qdb, monkeypatch, position, ending):
    memo, action, category, emotion, degree, answers, facts, details, _ = CASES[1]
    user, key = _input(natural_questions, qdb, 'premium', memo, action, [category], emotion, degree)
    owner = _replay(monkeypatch, '明日に決めたのですね。', [])
    dto = run(owner.start(user, key))
    for i, words in enumerate(answers[:position]):
        dto = _continue(owner, user, run(answer(owner, user, dto, words, f'answer-{i}')))
    if ending == 'skip':
        dto = run(owner.action(user, dto['thread_id'], action='skip', question_id=dto['pending_question']['question_id'],
                               expected_revision=dto['revision'], idempotency_key='skip'))
    else:
        dto = run(answer(owner, user, dto, ending, 'last'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == position + 1 and not dto['can_continue']
    assert dto == run(owner.get(user, key))
    text = dto['current_observation']['text']
    assert facts[0] in text and '決めた' not in text and '？' not in text
    assert all(term in text for term in details[:position])
    assert not any(term in text for term in details[position:])


def test_previous_generic_choice_prompt_is_still_accepted(monkeypatch):
    memo = '掃除を今するか、明日するか迷っている。'
    with monkeypatch.context() as old:
        old.setattr(questions, '_everyday_choice', lambda *_: None)
        thread, plan, previous = choose(memo)
    assert previous and '何を大事に' in previous.prompt_private
    bind(thread, plan, previous)
    with pytest.raises(ValueError, match='emlis_question_noncanonical'):
        bind(thread, plan, replace(previous, prompt_private=previous.prompt_private.replace('掃除', '洗濯')))
