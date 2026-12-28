"""A result and a hope about the result carry different questions and follow-up."""
from copy import deepcopy

import pytest
from cocolon_meaning_experience_engine import everyday_moment as moment
from test_emlis_everyday_moment import fields
from test_emlis_receiving_news import _continue, _input, _replay, answer, run
from test_emlis_receiving_news import natural_questions as natural_questions  # noqa: PLC0414
from test_emlis_receiving_news import qdb as qdb  # noqa: PLC0414

# The first pair has exactly the same initial observation. It is the
# answer that should decide whether to ask about a revision or a group.
CASES = [
    ('自分の案が選ばれた。', '選考結果を見た。', '仕事', '喜び', 'strong',
     ('何度も練り直した案だったからです。', '初めて使う人への説明です。', '使い方がすぐにわかるようにしたかったです。')),
    ('自分の案が選ばれた。', '選考結果を見た。', '仕事', '喜び', 'strong',
     ('みんなで考えた案だったからです。', 'お互いの意見を聞けたことです。', '次も一緒に考えたいです。')),
    ('自分の案が選ばれた。', '選考結果を見た。', '趣味', '喜び', 'strong',
     ('ずっと演奏したかった曲だからです。', '学生の頃から好きな曲です。', '仲間と一緒に演奏したいです。')),
    ('自分の案が選ばれたらうれしい。', '企画案を出した。', '仕事', '喜び', 'medium',
     ('初めて自分から提案したからです。', '新人向けの研修です。', '安心して質問できる場にしたいです。')),
    ('同僚の案が選ばれた。', '選考結果を見た。', '仕事', '喜び', 'medium',
     ('相談に乗っていたからです。', '伝え方を一緒に考えました。', 'お祝いの言葉を伝えたいです。')),
    ('同僚の案が選ばれた。', '選考結果を見た。', '仕事', '悲しみ', 'medium',
     ('私の案も見てほしかったです。', '資料を何度も作り直したからです。', '次は自分で説明したいです。')),
    ('自分の案は選ばれなかった。', '選考結果を見た。', '学習', '悲しみ', 'strong',
     ('初めて自分から提案したからです。', '授業で読む本のことです。', '別の機会に紹介したいです。')),
    ('自分の案が選ばれた。', '選考結果を見た。', '仕事', '不安', 'weak',
     ('実現できるか心配です。', '準備期間が短いからです。', '必要な日数を相談したいです。')),
    ('私が撮った写真が選ばれた。', '展示作品の発表を見た。', '趣味', '喜び', 'medium',
     ('ずっと撮りたかった景色だからです。', '夜明けの海です。', '今度は夕暮れの海を撮りたいです。')),
    ('妹が撮った写真が選ばれた。', '展示作品の発表を見た。', '趣味', '喜び', 'strong',
     ('一緒に撮影に行ったからです。', '初めて二人で遠出したことです。', '一緒に展示を見に行きたいです。')),
]

# Neither results nor answers can leak into an earlier turn.
DETAILS = [
    (('お仕事', '何度も練り直した', '初めて使う人', '使い方'), ('うれしかった', '練り直した', '伝えたかった')),
    (('お仕事', 'みんなで考えた', 'お互いの意見', '次も一緒に'), ('うれしかった', '一緒に考える', '次は')),
    (('趣味', 'ずっと演奏', '学生の頃', '仲間と一緒に'), ('うれしかった', '思い入れ', '演奏')),
    (('選ばれたら', '初めてご自身', '新人向け', '質問できる場'), ('選ばれたら', '提案', '実現したら')),
    (('選ばれ', '相談に乗', '伝え方', 'お祝いの言葉'), ('同僚', '相談', '伝えたい')),
    (('同僚', '案も見てほしかった', '資料を何度も', 'ご自身で説明'), ('悲しさ', '見てほしい', '次に')),
    (('選ばれな', '初めてご自身', '授業で読む本', '別の機会'), ('選ばれなかった', '提案', '次は')),
    (('少し不安', '実現できるか', '準備期間', '必要な日数'), ('気がかり', '実現できるか', '今')),
    (('展示作品', 'ずっと撮りたかった', '夜明け', '夕暮れ'), ('撮った写真', '景色', 'これから')),
    (('妹さん', '一緒に撮影', '二人で遠出', '展示を見に'), ('妹さん', '一緒に過ごした', '妹さん')),
]


def _start(monkeypatch, db, fixture, i, plan):
    memo, act, category, mood, level, _ = CASES[i]
    user, key = _input(fixture, db, plan, memo, act, [category], mood, level)
    calls = []
    owner = _replay(monkeypatch, 'ご自身が選ばれず、努力が報われなかったんですね。', calls)
    return owner, user, key, calls, run(owner.start(user, key))


@pytest.mark.parametrize('plan,limit', [('free', 0), ('plus', 1), ('premium', 3)])
@pytest.mark.parametrize('i', range(len(CASES)))
def test_grounded_turns_and_final_response(natural_questions, qdb, monkeypatch, i, plan, limit):
    owner, user, key, calls, dto = _start(monkeypatch, qdb, natural_questions, i, plan)
    _, _, _, mood, degree, replies = CASES[i]
    anchors, cues = DETAILS[i]
    prompts = []
    for j, response in enumerate(replies[:limit]):
        if j:
            assert dto['can_continue']
            dto = _continue(owner, user, dto)
        assert not calls and not dto['current_observation'] and dto == run(owner.get(user, key))
        question = dto['pending_question']['text']
        assert question.count('？') == 1 and question not in prompts and cues[j] in question
        prompts.append(question)
        dto = run(answer(owner, user, dto, response, f'choice-{j}'))
    assert dto == run(owner.get(user, key)) and dto['state'] == 'COMPLETED'
    assert dto['issued_count'] == limit and not dto['can_continue'] and len(calls) == 1
    body = dto['current_observation']['text']
    assert all((term in body) == (j <= limit) for j, term in enumerate(anchors))
    assert not any(word in body for word in ('努力が報われ', '中程度', '選ばって', '私も', '？'))
    assert limit or (1 <= body.count('。') <= 2 and len(body) < 80)
    feel = {'喜び': 'うれし', '不安': '不安', '悲しみ': '悲し'}[mood]
    assert {'weak': '少し', 'strong': 'とても', 'medium': ''}[degree] + feel in body
    if i in (0, 1):
        assert ('みんなで' in body) == (i == 1 and limit > 0)
        assert ('練り直した' in body) == (i == 0 and limit > 0)
    if i == 3:
        assert not any(s in body for s in ('選ばれたん', '選ばれて', 'おめでとう', '採用され'))
    if i in (4, 5):
        assert not any(s in body for s in ('ご自身の案が選ばれ', '選ばれな', '落選', '却下'))
    if i in (5, 6, 7):
        assert not any(s in body for s in ('うれしい', 'おめでとう', 'よかった'))
    if i == 9:
        assert '妹さんが撮った' in body and 'ご自身で撮った' not in body
    if limit == 3:
        reply = body.rstrip('。').split('。')[-1]
        links = [('説明', '届く'), ('声を聞き合い', '一緒に'), ('学生の頃', '仲間と'),
                 ('研修', '質問できる場'), ('一緒に考えた', 'お祝いの言葉'), ('次は', 'ご自身で説明'),
                 ('その本', '別の機会'), ('準備に必要な日数', '相談'), ('夜明けの海', '夕暮れの海'),
                 ('撮影', 'お二人で', '展示を見に')]
        assert all(term in reply for term in links[i])


@pytest.mark.parametrize('i', range(len(CASES)))
@pytest.mark.parametrize('turns', [0, 1, 2])
def test_early_stop_replies_only_to_what_was_said(natural_questions, qdb, monkeypatch, i, turns):
    owner, user, key, calls, dto = _start(monkeypatch, qdb, natural_questions, i, 'premium')
    for k in range(turns):
        dto = run(answer(owner, user, dto, CASES[i][5][k], f'next-{k}'))
        dto = _continue(owner, user, dto)
    assert not calls
    dto = run(owner.action(user, dto['thread_id'], action='skip', question_id=dto['pending_question']['question_id'],
                           expected_revision=dto['revision'], idempotency_key=f'skip-{turns}'))
    assert dto == run(owner.get(user, key)) and dto['state'] == 'COMPLETED' and len(calls) == 1
    body = dto['current_observation']['text']
    assert all((term in body) == (j <= turns) for j, term in enumerate(DETAILS[i][0]))


@pytest.mark.parametrize('answer_text', [
    '今は答えたくありません。', 'わかりません。', '違います。', '秘密です。', 'それは姉のことです。',
])
def test_premium_stops_on_refusal_or_correction(natural_questions, qdb, monkeypatch, answer_text):
    owner, user, key, _, dto = _start(monkeypatch, qdb, natural_questions, 0, 'premium')
    dto = run(answer(owner, user, dto, answer_text, 'declined'))
    assert dto == run(owner.get(user, key)) and not dto['can_continue'] and dto['state'] == 'COMPLETED'


@pytest.mark.parametrize('current', [
    fields('自分の案が選ばれたらしい。', '選考結果を見た。'),
    fields('妹が撮った写真が選ばれた。', '妹が発表を見た。'),
    fields('私の企画案が選ばれたらうれしい。', '写真を応募した。'),
    fields('同僚の案が選ばれたらうれしい。', '企画案を提出した。'),
    fields('ご自身の案が選ばれた。', '選考結果を見た。'),
    fields('友人の案が選ばれた。', '展示作品の発表を見た。'),
    fields('私の案は選ばれなかった。', '選考結果を見た。', '不安'),
    fields('私の案が選ばれた。', '選考結果を見た。', '怒り'),
    fields('自分の案が選ばれたらうれしい。', '選考結果を見た。'),
    fields('兄が描いた絵が選ばれた。', '採用案の発表を見た。'),
])
def test_do_not_assume_a_result_actor_or_mood(current):
    assert not moment.read(current)
    assert not moment.receive({'current': current}, 'おめでとうございます。')


@pytest.mark.parametrize('i', range(len(CASES)))
def test_do_not_drop_context_or_answer_a_different_question(i):
    memo, action, category, mood, degree, replies = CASES[i]
    current = dict(fields(memo, action, mood, degree), category=[category])
    source = {'current': current}
    original = deepcopy(source)
    assert moment.messages(source)
    for name in ('past_user_records', 'prior_answers', 'kokoro_comparison', 'watashi_map_reception',
                 'user_frame_feedback', 'interpretation_corrections'):
        assert not moment.messages(dict(source, **{name: [{}]}))
    wrong = {'text': replies[0], 'ai_question_context': 'どのような内容でしたか？'}
    assert not moment.receive(dict(source, current_answers=[wrong]), 'おめでとうございます。')
    assert source == original


def _turns(index, replies):
    memo, action, setting, mood, degree, _ = CASES[index]
    current = dict(fields(memo, action, mood, degree), category=[setting])
    scene = moment.read(current)
    prompt = scene.prompt
    turns = []
    for n, text in enumerate(replies):
        if n:
            prompt = moment.prompt(scene, moment.rows(scene, replies[:n]))[1]
        turns.append({'text': text, 'ai_question_context': prompt})
    return moment.receive({'current': current, 'current_answers': turns}, '選ばれてよかったですね。')


@pytest.mark.parametrize('index,replies,joined', [
    (8, ('前から撮りたかった風景だからです。', '春の山です。', '次は秋の山を撮りたいです。'),
     ('前から撮りたかった春の山', '今度は秋の山')),
    (7, ('完成できるかどうかが不安です。', '制作の時間が少ないからです。', '必要な時間を相談したいです。'),
     ('制作に必要な時間', '相談')),
    (2, ('前から歌いたかった曲だからです。', '子どもの頃から好きな曲です。', '家族と歌いたいです。'),
     ('子どもの頃から好きな曲', '家族と歌える')),
])
def test_closing_links_concrete_details_from_different_turns(index, replies, joined):
    body = _turns(index, replies)
    last = body.rstrip('。').split('。')[-1]
    assert all(piece in last for piece in joined)


@pytest.mark.parametrize('index,replies', [
    (0, ('妹が何度も練り直した案だったからです。',)),
    (0, ('実現できるか不安です。',)),
    (5, ('私の写真も見てほしかったです。',)),
    (7, ('妹が実現できるか心配です。',)),
    (7, ('実現できるか心配です。', '同僚が反対したからです。')),
    (8, ('前から撮りたかった景色だからです。', '別の企画です。')),
    (9, ('一緒に撮影に行ったからです。', '弟が遊びに来たことです。')),
])
def test_no_transfer_to_other_people_objects_or_feelings(index, replies):
    assert not _turns(index, replies)


def test_unrelated_time_estimates_must_not_be_joined():
    body = _turns(7, ('完成できるか心配です。', '準備期間が短いからです。', '練習に必要な時間を相談したいです。'))
    assert '準備に必要な時間' not in body and '練習に必要な時間' in body
