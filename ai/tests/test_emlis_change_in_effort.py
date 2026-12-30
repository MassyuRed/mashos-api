"""The user's reported reason can outweigh the quantity without rewriting it."""
import pytest

from cocolon_meaning_experience_engine import personal_progress as progress
from test_emlis_personal_progress import entry
from test_emlis_receiving_news import _start, answer, run
from test_emlis_receiving_news import natural_questions as natural_questions, qdb as qdb


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('focus,kept,not_present', [
    ('前よりもラクに走れた', '前より楽に走れた', '区切り'),
    ('自分で区切れた', '区切り', '前より楽'),
])
def test_explicit_focus_controls_both_the_number_and_the_follow_up(
        qdb, natural_questions, monkeypatch, tier, focus, kept, not_present):
    current = entry(f'少し残念だけど、{focus}のが嬉しい。',
                    '友達の目標は11キロ。私の目標は8キロ。今日は5キロ走れた。')
    user, key, owner, dto = _start(qdb, natural_questions, monkeypatch, tier, current)
    assert dto['state'] == 'COMPLETED' and not dto['pending_question']
    assert dto == run(owner.get(user, key))
    body = dto['current_observation']['text']
    assert all(w in body for w in ('5キロ', '8キロ', '少し残念', 'とてもうれしい', kept))
    assert all(w not in body for w in (not_present, '11キロ', '達成', '残念ん', '残念ですが', '次は', '届かなかったのは'))
    assert body.count('。') <= 2


@pytest.mark.parametrize('tier', ['plus', 'premium'])
def test_self_selected_limit_closes_instead_of_suggesting_a_longer_run(
        qdb, natural_questions, monkeypatch, tier):
    user, key, owner, dto = _start(qdb, natural_questions, monkeypatch, tier, entry())
    assert 'うれしかった' in dto['pending_question']['text']
    dto = run(answer(owner, user, dto, '自分でここまでと決められたことです。', 'own-stop'))
    assert dto == run(owner.get(user, key))
    assert dto['state'] == 'COMPLETED' and not dto['can_continue']
    body = dto['current_observation']['text']
    assert 'ここまで' in body and 'ご自身' in body
    assert '5キロ' in body and '3キロ' in body and '次' not in body


@pytest.mark.parametrize('reply', [
    '以前より楽に走れたことです。', '前よりも楽に走れたことです。', '前よりラクに走れたところ', '前より楽に走れたのがうれしかった',
    '今日は前よりもらくに走れたのが嬉しいです。',
])
def test_equivalent_answers_keep_the_same_change(reply):
    scene = progress.experience('少し悔しいけど嬉しい', '今日は3キロ走った。目標は5キロ')
    rows = progress.rows(scene, [reply])
    assert rows and rows[0]['point'] == '前より楽に走れた'
    assert '前より楽に走れた' in progress.prompt(scene, rows)[1]


@pytest.mark.parametrize('answer_text', [
    '母が前よりも楽に走れたこと', '「前よりラクに走れた」と言われた', '楽に走れたわけではない',
    '自分で区切れたのが嬉しかったわけではない', '自分でここまでと決められなかった',
    'もう少しで前より楽に走れた', '明日は前より楽に走りたい', '前よりも楽に読めたこと',
])
def test_never_promote_a_substring_to_a_personal_success(answer_text):
    scene = progress.experience('少し悔しいけど嬉しい', '今日は3キロ走った。目標は5キロ')
    assert not progress.rows(scene, [answer_text])


def test_no_inferred_exertion_or_new_goal_and_no_wrong_time():
    source = {'current': entry()}
    assert '前より楽' not in progress.receive(source, '')
    scene = progress.experience('少し悔しいけど嬉しい', '昨日は3キロ走った。目標は5キロ')
    assert not progress.rows(scene, ['今日は前よりも楽に走れたこと'])
    assert not progress.read(entry('少し悔しいけど前より楽に読めたのが嬉しい。'))
    assert not progress.read(entry('少し悔しいけど前より楽に走れたのが少しうれしい。'))


def test_first_decision_and_not_just_a_distance():
    scene = progress.experience('少し悔しいけど嬉しい', '今日は3キロ走った。目標は5キロ')
    rows = progress.rows(scene, ['初めて自分で止め時を決められたことです。'])
    assert rows and rows[0]['point'].startswith('初めて')
    assert not progress.prompt(scene, rows)
    assert progress.rows(scene, ['前より楽に続けられたこと'])


def test_only_a_new_negative_verdict_on_a_supported_pair_is_replaced():
    from cocolon_meaning_experience_engine.mixed_relief import _separate_outcomes
    memo = '発表の時、原稿を一度も見なかった！ 先生に聞き返されもしなかったし、すごく嬉しい。時間配分は少し残念。'
    source = {'current': entry(memo, '教室で発表の練習をした。')}
    wrong = 'その「失敗」がかえって嬉しかったんですね。'
    result = _separate_outcomes(source, wrong)
    assert all(w in result for w in ('発表', '原稿', '先生', '時間配分のことは少し残念', '一緒に'))
    assert '失敗' not in result
    assert not _separate_outcomes(source, '原稿を見ずに発表できてうれしかったんですね。')
    for name in ('current_answers', 'past_user_records', 'interpretation_corrections', 'watashi_map_reception'):
        assert not _separate_outcomes({**source, name: [{}]}, wrong)
    for altered in ('友達は' + memo, '「' + memo + '」', memo + 'というのは嘘です。',
                    memo.replace('嬉しい', '嬉しくない'), memo.replace('少し残念', 'とても残念')):
        assert not _separate_outcomes({'current': entry(altered)}, wrong)
    assert not _separate_outcomes({'current': entry(memo, '今日は失敗した。')}, wrong)
