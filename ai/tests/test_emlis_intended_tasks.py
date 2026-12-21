"""Opening a book is not proof of studying. Wanting to work is not a decision."""
import pytest

from cocolon_meaning_experience_engine import emlis_question as q
from test_emlis_combined_answer_reception import _replay
from test_emlis_concern_and_decision_follow import _input
from test_emlis_everyday_choice_follow import _continue
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_q2_application import answer, run
from test_emlis_question_wording import bind, choose


CASES = [
    ('企画書を書きたいのに、なかなか取りかかれません。', '提出期限を確認した。', '仕事', '不安', 'strong',
     ('締め切りが心配です。', 'まず見出しを書きたいです。', 'わかりやすさです。'),
     '企画書を書く', ('企画書を書きたいのに', 'なかなか取りかかれない', '提出期限を確認した', 'とても不安'),
     ('締め切りが心配', 'まず見出しを書きたい', 'わかりやすさ')),
    ('レポートを書きたいけど、まだ手をつけられない。', '資料を読み返した。', '学習', '不安', 'medium',
     ('書き出しが気になります。', '資料を整理したいです。', '正確さです。'),
     'レポートを書く', ('レポートを書きたい', 'まだ手をつけられない', '資料を読み返した', '不安'),
     ('書き出しが気に', '資料を整理したい', '正確さ')),
    ('部屋を片付けたいのに、どうしても始められない。', '掃除道具を用意した。', '生活', '悲しみ', 'medium',
     ('物の多さです。', '床から片付けたいです。', '動きやすさです。'),
     '部屋を片付ける', ('部屋を片付けたいのに', 'どうしても始められない', '掃除道具を用意した', '悲しい'),
     ('物の多さ', '床から片付けたい', '動きやすさ')),
    ('机の上を片づけたいけど、つい後回しにしている。', '片付ける場所を確認した。', '生活', '不安', 'weak',
     ('片付ける順番です。', '書類を整理したいです。', '使いやすさです。'),
     '机の上を片づける', ('机の上を片づけたい', 'つい後回しにしている', '片付ける場所を確認した', '少し不安'),
     ('片付ける順番', '書類を整理したい', '使いやすさ')),
    ('参考書を開いた。資格の勉強をしたいけど、なかなか手につかない。', '', '学習', '不安', 'medium',
     ('試験までの時間が少し心配です。', '問題を解きたいです。', '理解することです。'),
     '資格の勉強をする', ('資格の勉強をしたい', 'なかなか手につかない', '参考書を開いた', '不安'),
     ('試験までの時間が少し心配', '問題を解きたい', '理解すること')),
    ('英語の勉強をしたいのに、まだ始められていない。', '予定表を見た。', '学習', '悲しみ', 'weak',
     ('続けられるか心配です。', 'できれば毎日少しずつ進めたいです。', '自分のペースです。'),
     '英語の勉強をする', ('英語の勉強をしたい', 'まだ始められていない', '予定表を見た', '少し悲しい'),
     ('続けられるか心配', 'できれば毎日少しずつ進めたい', 'ご自身のペース')),
]


@pytest.mark.parametrize('tier,limit', [('free', 0), ('plus', 1), ('premium', 3)])
@pytest.mark.parametrize('memo,action,category,emotion,strength,answers,task,facts,replies', CASES)
def test_preparing_and_wanting_are_not_progress(natural_questions, qdb, monkeypatch, tier, limit, memo, action,
                                               category, emotion, strength, answers, task, facts, replies):
    user, key = _input(natural_questions, qdb, tier, memo, action, [category], emotion, strength)
    calls = []
    owner = _replay(monkeypatch, 'さっそく始めたのですね。どうしてですか？', calls)
    dto = run(owner.start(user, key))
    for i, words in enumerate(answers[:limit]):
        _question_only(dto)
        assert dto == run(owner.get(user, key)) and not calls
        prompt = dto['pending_question']['text']
        assert prompt.count('？') == 1 and (facts[0], replies[0], replies[1])[i] in prompt
        assert (f'{facts[1]}のですね。今、気になっていること', f'もし{task}としたら', '何を大切に')[i] in prompt
        dto = run(answer(owner, user, dto, words, f'answer-{i}'))
        assert dto['answer_assessment'] == 'RESOLVED'
        if i + 1 < limit:
            dto = _continue(owner, user, dto)
    assert dto == run(owner.get(user, key)) and len(calls) == 1
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == limit and not dto['can_continue']
    text = dto['current_observation']['text']
    assert all(term in text for term in (*facts, *replies[:limit])), text
    assert not any(term in text for term in replies[limit:])
    assert not any(word in text for word in ('始めた', '終わった', 'できた', 'どちら', '伝えるとき', '？'))
    if limit == 3:
        assert f'もし{task}としたら' in text
    assert [e['text'] for e in dto['timeline'] if e['kind'] == 'ANSWER'] == list(answers[:limit])


@pytest.mark.parametrize('item', CASES)
@pytest.mark.parametrize('layout', ['separate', 'task_first', 'action_first', 'two_lines'])
def test_question_stays_on_the_task_with_both_spans(item, layout):
    memo, action, category, emotion, strength = item[:5]
    if not action:
        action, memo = memo.split('。', 1)
        action += '。'
    note, act = {'separate': (memo, action), 'task_first': (memo + action, ''),
                 'action_first': (action + memo, ''), 'two_lines': (memo[:-1] + '\n' + action, '')}[layout]
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        thread, plan, issued = choose(note, act, tier=tier, categories=[category], emotion=emotion, strength=strength)
        assert issued and len(issued.decision.supporting_evidence_refs) == 2
        bind(thread, plan, issued)
        target, = [n for n in plan.nuclei if n.nucleus_id in issued.decision.affected_meaning_refs]
        assert thread.resolver().resolve(target.source_span_ids[0]).raw_text == memo[:-1]


@pytest.mark.parametrize('memo,action', [
    ('妹が部屋を片付けたいけど、始められない。', ''),
    ('「資格の勉強をしたいけど、なかなか手につかない」と言われた。', ''),
    ('部屋を片付けたいのに始められなかった。', ''),
    ('英語の勉強をしたいけど、まだ始められないらしい。', ''),
    ('企画書を書きたいけど、まだ始められない。', 'その後書き始めた。'),
    ('企画書を書きたいけど、まだ始められない。', '先輩が資料を見た。'),
    ('企画書を書きたいけど、まだ始められない。', '提出期限が心配です。'),
    ('企画書を書きたいけど、まだ始められない。', '掃除道具を用意した。'),
    ('レポートを書きたいけど、手につかない。', '返信の下書きを作った。'),
    ('飲み会を断りたいけど、手につかない。', ''),
    ('英語の勉強をしたいけど、声をかけられない。', ''),
    ('宿題をしたいけど、まだ始められない。', '答えたくありません。'),
    ('部屋を片付けたいけど、始められないわけではない。', ''),
])
def test_other_people_known_outcomes_and_other_preparations_do_not_trigger(memo, action):
    assert not q.pending_experience(memo, action)
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        assert not choose(memo, action, tier=tier)[2]


@pytest.mark.parametrize('position', [0, 1, 2])
@pytest.mark.parametrize('ending', ['skip', '分かりません。', '今は話したくありません。', '特にありません。'])
def test_stop_retains_the_task_not_an_invented_conversation(natural_questions, qdb, monkeypatch, position, ending):
    memo, action, category, emotion, strength, answers, _, facts, replies = CASES[4]
    user, key = _input(natural_questions, qdb, 'premium', memo, action, [category], emotion, strength)
    owner = _replay(monkeypatch, 'もう終わったのですね。', [])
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
    assert all(term in text for term in (*facts[:3], *replies[:position])), text
    assert not any(term in text for term in ('終わった', '伝えるとき', 'どう伝えたい', 'どちら', '？'))
    assert not any(term in text for term in replies[position:])


@pytest.mark.parametrize('stem', ['手につ', '手に付'])
def test_polite_form_keeps_the_unfinished_state(stem):
    memo = f'勉強を始めたいのに、まだ{stem}きません。'
    action = '教科書を開きました。'
    scene = q.pending_experience(memo, action)
    assert scene.daily_status == f'勉強を始めたいのに、まだ{stem}かない'
    assert '教科書を開いたと伺いました' in scene.observation
    assert not q.pending_experience(memo.replace('きません', 'かません'), action)
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        thread, plan, issued = choose(memo, action, tier=tier)
        assert issued and len(issued.decision.supporting_evidence_refs) == 2
        bind(thread, plan, issued)


def test_answers_stay_on_the_requested_task_and_tense():
    scene = q.pending_experience(*CASES[1][:2])
    for unrelated in ('片付ける順番です。', '提出期限は気になりません。', '資料が心配でした。', '同僚は書き出しが心配です。'):
        assert not q.schedule_prompt(scene, [unrelated])
    assert not q.schedule_prompt(scene, ['締め切りです。', '床から片付けたいです。'])
    assert not q.schedule_prompt(scene, ['書き出しです。', 'もう書きました。'])
