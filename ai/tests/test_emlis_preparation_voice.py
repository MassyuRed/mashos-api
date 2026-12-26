"""Preparations, open choices, and replies informed by what the writer answered."""
import pytest

from cocolon_meaning_experience_engine import emlis_question as questions
from cocolon_meaning_experience_engine.cores.analysis.answered_replies import _daily
from cocolon_meaning_experience_engine.natural_reply import _weighing_response
from test_emlis_combined_answer_reception import _replay, answer, natural_questions, qdb, run
from test_emlis_concern_and_decision_follow import _input
from test_emlis_everyday_choice_follow import _continue
from test_emlis_first_steps import CASES as EARLIER
from test_emlis_two_preparations import consent  # noqa: F401


CASES = [
    ('今夜のうちに報告書を仕上げるか明日の朝にするかで悩んでいます。', '提出期限だけは確認しました。',
     '仕事', '不安', 'strong', '提出期限だけは確認した', 'とても不安',
     ('眠気が気になります。', '集中して仕上げたいです。', '正確さです。'), ('眠気', '集中して仕上げたい', '正確さ')),
    ('帰りは歩くかタクシーにするか迷ってる。', '天気予報だけ先に見た。',
     '生活', '不安', 'weak', '天気予報だけ先に見た', '少し不安',
     ('雨が心配です。', '濡れずに帰りたいです。', '安全に着くことです。'), ('雨が心配', '濡れずに帰りたい', '安全に着くこと')),
    ('英会話教室の体験レッスンに申し込もうか考え中です。', '空き状況だけは調べてみました。',
     '趣味', '喜び', 'strong', '空き状況だけは調べてみた', 'とてもうれしい',
     ('難しさが気になります。', '楽しく学びたいです。', '学べる内容です。'), ('難しさ', '楽しく学びたい', '学べる内容')),
    ('週末の当番を断りたいけど、まだ伝えられない。', '返事の下書きだけ先に作った。',
     '仕事', '不安', 'medium', '返事の下書きだけ先に作った', '不安',
     ('断り方が気になります。', '理由を説明したいです。', '正直さです。'), ('断り方', '理由を説明したい', '正直さ')),
    ('新しいスニーカーを買うかまだ決めきれない。', 'サイズだけは確認しておきました。',
     '趣味', '喜び', 'medium', 'サイズだけは確認しておいた', 'うれしい',
     ('値段が気になります。', '旅行で履きたいです。', '履き心地です。'), ('値段', '旅行で履きたい', '履き心地')),
    ('企画書をまとめたいのに、どうしても手をつけられない。', '資料だけ先に読み返した。',
     '仕事', '悲しみ', 'weak', '資料だけ先に読み返した', '少し悲しい',
     ('構成が気になります。', '見出しを書きたいです。', '読みやすさです。'), ('構成', '見出しを書きたい', '読みやすさ')),
]


@pytest.mark.parametrize('case', CASES)
@pytest.mark.parametrize('tier,count', [('free', 0), ('plus', 1), ('premium', 3)])
def test_limited_check_and_each_answer_survive_reopen(
        natural_questions, qdb, monkeypatch, consent, case, tier, count):
    memo, action, category, mood, strength, prep, feeling, answers, markers = case
    user, key = _input(natural_questions, qdb, tier, memo, action, [category], mood, strength)
    consent(user)
    scene = questions.pending_experience(memo, action)
    assert scene.initial_check and scene.daily_preparation == action[:-1]
    calls, prompts = [], []
    owner = _replay(monkeypatch, 'もう決めましたね。', calls)
    dto = run(owner.start(user, key))
    for i in range(count):
        if i:
            assert dto['can_continue']
            dto = _continue(owner, user, dto)
        assert not calls and not dto['current_observation'] and dto == run(owner.get(user, key))
        prompt = dto['pending_question']['text']
        assert prompt.count('？') == 1 and prompt not in prompts
        assert (scene.subject, markers[0], markers[1])[i] in prompt
        prompts.append(prompt)
        dto = run(answer(owner, user, dto, answers[i], f'answer-{i}'))
    assert dto == run(owner.get(user, key)) and dto['state'] == 'COMPLETED'
    assert not dto['can_continue'] and dto['issued_count'] == count and len(calls) == 1
    text = dto['current_observation']['text']
    assert all(term in text for term in (scene.subject, prep, feeling, *markers[:count]))
    assert not any(term in text for term in ('もう決めました', '慎重な姿勢', '？', *markers[count:]))
    if count == 3:
        reading = _daily(memo, action, answers)
        assert action[:-1] in reading['label']
        assert markers[1] in reading['description']


@pytest.mark.parametrize('i,action', [
    (0, '先輩が提出期限だけは確認しました。'), (0, '提出期限だけは確認するつもりです。'),
    (1, '天気予報だけ先に見なかった。'), (2, '空き状況だけは調べてもらいました。'),
    (3, '返事の下書きだけ先に送った。'), (4, 'サイズだけは確認しておきました。購入しました。'),
    (5, '資料だけ先に読み返したい。'),
])
def test_no_unrelated_action_or_completed_choice(i, action):
    assert not questions.pending_experience(CASES[i][0], action)


@pytest.mark.parametrize('count', [0, 1, 2, 3])
def test_check_is_not_a_fixed_receipt_and_skip_never_invents_later_values(count):
    endings = set()
    for memo, action, _, mood, strength, prep, feeling, answers, markers in EARLIER + CASES:
        scene = questions.pending_experience(memo, action)
        original = dict(emotions=[mood], emotion_details=[dict(type=mood, strength=strength)])
        text = _weighing_response(scene, answers[:count], original)
        assert all(term in text for term in (scene.subject, prep, feeling, *markers[:count]))
        assert not any(term in text for term in markers[count:])
        assert text.count('伺いました') <= 1
        endings.add(text.rstrip('。').split('。')[-1])
    # Distinct worries from these records should not lead to one repeated sign-off.
    assert len(endings) > len(CASES)


@pytest.mark.parametrize('count', [0, 1, 2, 3])
def test_consecutive_choices_do_not_all_repeat_one_confirmation(count):
    # Review an entire set, including the unanswered and stopped branches.
    # A different noun alone must not make every first sentence sound new.
    for group in (EARLIER, CASES):
        first = []
        for memo, action, _, mood, strength, _, _, answers, _ in group:
            scene = questions.pending_experience(memo, action)
            original = dict(emotions=[mood], emotion_details=[dict(type=mood, strength=strength)])
            text = _weighing_response(scene, answers[:count], original)
            first.append(text.split('。', 1)[0])
            assert '少し不安な気持ちが少し' not in text
            assert '気になるのですね。気になる' not in text
        assert sum(line.endswith('ですね') for line in first) <= len(first) - 2
        assert len({line[-5:] for line in first}) >= 3
