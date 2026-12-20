"""When both people ask for advice, only one listening choice belongs to the writer."""
from dataclasses import replace

import pytest

from cocolon_meaning_experience_engine.emlis_question import completed_reply
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_premium_question_completion import _awaiting_next, _decision_owner
from test_emlis_q2_application import answer, run
from test_emlis_question_wording import bind, choose
from test_emlis_unsaid_questions import start


SCENES = [
    ('私が友人に作品の値段について相談した。その後、友人から会場の予約について相談された。', '私は提案を控えた。', '会場の予約', '作品の値段', 3),
    ('同僚から後任の研修について相談を受けた。私は口を挟まずに話を聞いた。', 'その後、今度は私が同僚に出張の日程について相談した。', '後任の研修', '出張の日程', 2),
    ('最初は私が妹に帰省の日程について相談した。妹は具体的な提案をした。', 'その後、妹から家賃について相談された。私は助言を控えた。', '家賃', '帰省の日程', 4),
    ('兄から祖母の介護について相談された。私は黙って話を聞いた。その後、今度は私が兄に転居について相談した。兄は助言をした。', '', '祖母の介護', '転居', 2),
    ('後輩に備品の購入について相談した。その後、後輩から補助金について相談されて、私はアドバイスをしなかった。', '', '補助金', '備品の購入', 2),
    ('最初は先輩から予算の使い道について相談された。私は最後まで話を聴いた。', '今度は私が先輩に新入部員の募集について相談した。先輩は黙って話を聞いた。', '予算の使い道', '新入部員の募集', 2),
    ('私が姉に交通費について相談した。姉は話を聞いてくれた。そのあと、姉から家探しについて相談された。', '私は聞き役に徹した。', '家探し', '交通費', 4),
    ('弟に合宿の準備について相談したあと、今度は弟から旅行の予定について相談された。', '私はまず話を聞いた。', '旅行の予定', '合宿の準備', 2),
    ('友人から写真展について相談されて、最後まで話を聞いた。', 'そのあと、私が友人に撮影機材について相談した。', '写真展', '撮影機材', 1),
    ('最初に同僚に引き継ぎについて相談した。', '次に同僚から作業時間について相談された。私は自分の意見を言わずに話を聞いた。', '作業時間', '引き継ぎ', 3),
    ('母に家の修繕について相談した。母は具体的な助言をした。今度は母から家具の配置について相談された。私は話を遮らずに聞いた。', '', '家具の配置', '家の修繕', 4),
    ('親友から同窓会について相談を受けた。', '私は話を最後まで聞いた。続いて私から親友に旅費について相談した。', '同窓会', '旅費', 2),
]


@pytest.mark.parametrize('memo,action,topic,own,number', SCENES)
def test_bind_the_listening_choice_even_if_it_came_first(memo, action, topic, own, number):
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        thread, plan, question = choose(memo, action, tier=tier, categories=('人間関係',))
        bind(thread, plan, question)
        assert topic in question.prompt_private and own not in question.prompt_private
        assert '相談を受けたとき、ご自身が' in question.prompt_private
        assert question.prompt_private.count('？') == 1
        selected, = [n for n in plan.nuclei if n.nucleus_id in question.decision.affected_meaning_refs]
        assert selected.source_span_ids == (f's{number}',)
        assert len(question.decision.supporting_evidence_refs) == (memo + action).count('。')
        with pytest.raises(ValueError, match='emlis_question_noncanonical'):
            bind(thread, plan, replace(question, prompt_private=question.prompt_private.replace(topic, own)))


@pytest.mark.parametrize('memo,action', [
    ('友人に作品の値段について相談した。友人は提案を控えた。', '私は会場の予約について相談した。'),
    ('友人に作品の値段について相談した。', 'その後、姉が友人から会場の予約について相談された。私は提案を控えた。'),
    ('友人から作品の値段について相談された。', '友人に会場の予約について相談した。友人は提案を控えた。'),
    ('私が友人に作品の値段について相談した。その後、友人から会場の予約について相談された。', '自分で考えてほしかったので、私は提案を控えた。'),
    ('妹から出張について相談された。妹は最後まで話を聞いた。今度は私が妹に退職について相談した。', ''),
    ('母に進学について相談するつもりだ。その後、母から家計について相談された。', '私は助言を控えた。'),
    ('同僚に研修について相談した。次に同僚から定年について相談されたら、', '話を最後まで聞きたい。'),
    ('同僚から研修について相談された。同僚から定年についても相談された。', '私は助言を控えた。'),
    ('友人に卒業制作について相談した。その後、同僚から展示について相談された。', '私は話を最後まで聞いた。'),
    ('後輩から勉強について相談された。助言を控えた。先輩から研修について相談され、話を最後まで聞いた。', '私から先輩に試験について相談した。'),
    ('友人に作品の値段について相談した。次に会場の予約について相談された。', '私は提案を控えた。'),
    ('姉から試験について相談された。私も姉に試験について相談した。', '話を最後まで聞いた。'),
])
def test_no_transfer_of_another_choice_or_already_explained_reason(memo, action):
    assert not completed_reply(memo, action)
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        assert not choose(memo, action, tier=tier, categories=('人間関係',))[2]


RECEIVED_FIRST = (
    ('同僚から後任の研修について相談を受けたとき、ご自身が口を挟まずに話を聞いたのはどうしてですか？',
     '同僚は話を聞いてほしいのかなと思ったからです。'),
    ('後任の研修について相談を受けたとき、「話を聞いてほしいのかな」と思ったのは、同僚のどんな言葉や様子からですか？',
     '何度も同じことを話していたからです。'),
    ('後任の研修について相談を受けたとき、同僚が何を求めているかを考えたのは、どうしてですか？',
     '本人が自分で決める余地を残したかったからです。'),
)
ASKED_FIRST = (
    ('ご友人から会場の予約について相談を受けたとき、ご自身が提案を控えたのはどうしてですか？',
     '友人は話を聞いてほしいと思ったからです。'),
    ('会場の予約について相談を受けたとき、「話を聞いてほしい」とご友人が話したのですか、それともご自身がそう受け取ったのですか？',
     '私がそう受け取りました。'),
    ('会場の予約について相談を受けたとき、ご友人のどんな言葉や様子から、「話を聞いてほしい」と受け取ったのですか？',
     '友人が解決策を一度も尋ねてこなかったからです。'),
)


def play(natural_questions, qdb, monkeypatch, tier, scene, rounds, finish):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, tier, *scene[:2])
    saved = []
    for n, (prompt, words) in enumerate(rounds, 1):
        _question_only(dto)
        assert dto == run(owner.get(user, parent))
        pending = dto['pending_question']
        assert pending['text'] == prompt and dto['issued_count'] == n
        if n == len(rounds) and finish == 'skip':
            dto = run(owner.action(user, dto['thread_id'], action='skip', question_id=pending['question_id'],
                                   expected_revision=dto['revision'], idempotency_key='skip'))
            break
        dto = run(answer(owner, user, dto, words, f'answer-{n}'))
        saved.append((pending['question_id'], words))
        if n < len(rounds) or finish == 'stop':
            _awaiting_next(dto)
            assert dto == run(owner.get(user, parent))
            dto = run(owner.action(user, dto['thread_id'], action='stop' if n == len(rounds) else 'continue',
                                   expected_revision=dto['revision'], idempotency_key=f'next-{n}'))
    assert dto['state'] == 'COMPLETED' and not dto['pending_question'] and not dto['can_continue']
    assert dto['issued_count'] == len(rounds)
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))
    text = dto['current_observation']['text']
    assert [(r['question_id'], r['text']) for r in dto['timeline'] if r['kind'] == 'ANSWER'] == saved
    assert [r['text'] for r in dto['timeline'] if r['kind'] == 'OBSERVATION'] == [text]
    assert scene[2] in text and scene[3] in text and '不安' in text
    assert not any(t in text for t in ('？', '責任感', '聞いてほしかったのですね'))
    return text


@pytest.mark.parametrize('tier,count,finish', [
    ('free', 0, 'complete'), ('plus', 1, 'skip'), ('plus', 1, 'answer'),
    ('premium', 1, 'stop'), ('premium', 2, 'skip'), ('premium', 2, 'stop'),
    ('premium', 3, 'skip'), ('premium', 3, 'answer'),
])
@pytest.mark.parametrize('index,rounds,extra', [
    (0, ASKED_FIRST, ('話を聞いてほしい', '受け取った', '解決策を一度も尋ねてこなかった')),
    (1, RECEIVED_FIRST, ('話を聞いてほしいのかな', '何度も同じことを話していた', '決める余地を残したかった')),
])
def test_roles_survive_saved_answers_and_early_end(natural_questions, qdb, monkeypatch, tier, count, finish,
                                                   index, rounds, extra):
    text = play(natural_questions, qdb, monkeypatch, tier, SCENES[index], rounds[:count], finish)
    if index == 0:
        assert text.index('作品の値段') < text.index('会場の予約') < text.index('提案を控えた')
    else:
        assert text.index('後任の研修') < text.index('口を挟まずに話を聞いた') < text.index('出張の日程')
    answered = count - int(finish == 'skip')
    for n, part in enumerate(extra, 1):
        assert (part in text) == (n <= answered)
    if answered and index == 1:
        assert text.index(extra[0]) < text.index('出張の日程')


def test_a_speakers_advice_is_not_the_listeners_action(natural_questions, qdb, monkeypatch):
    rounds = (('妹さんから家賃について相談を受けたとき、ご自身が助言を控えたのはどうしてですか？',
               '自分の意見を押しつけたくなかったからです。'),)
    text = play(natural_questions, qdb, monkeypatch, 'premium', SCENES[2], rounds, 'answer')
    assert text.index('妹さんが具体的な提案をした') < text.index('家賃') < text.index('押しつけたくなかった')
    assert '助言を控えたのは、自分の意見を' in text


@pytest.mark.parametrize('memo,action,topic', [
    ('私は衣装について友人に相談した。今度は友人が私に演出について相談してきた。', '私は助言を控えた。', '演出'),
    ('私は同僚に交通費について相談し、今度は同僚から旅費について相談された。', '私は聞き役に徹した。', '旅費'),
    ('', '私は同僚に交通費について相談した。その後、同僚から旅費について相談された。私は聞き役に徹した。', '旅費'),
    ('私は同僚に交通費について相談した。その後、同僚から交通費について相談された。', '私は聞き役に徹した。', '交通費'),
    ('最初は姉に仕事の相談をした。次に姉から進学の相談を受けた。', '私は黙って話を聞いた。', '進学'),
])
def test_actor_and_direction_are_identifiable_even_with_the_same_topic(memo, action, topic):
    thread, plan, question = choose(memo, action, tier='Q3_PREMIUM')
    bind(thread, plan, question)
    assert topic in question.prompt_private and '相談を受けたとき、ご自身が' in question.prompt_private
    assert not completed_reply('私は衣装について友人に相談した。今度は友人が妹に演出について相談してきた。', '私は助言を控えた。')


@pytest.mark.parametrize('answer2,answer3,expected', [
    ('私です。', '', 'ご自身のお気持ち'),
    ('友人です。', '友人がそう言いました。', 'ご友人からは「話を聞いてほしかった」という言葉'),
    ('友人です。', '私がそう受け取りました。', '「話を聞いてほしかった」と受け取った'),
    ('今は分かりません。', '', '今はまだ分からない'),
])
def test_distinguish_which_person_wanted_to_be_heard(natural_questions, qdb, monkeypatch, answer2, answer3, expected):
    rounds = [
        (ASKED_FIRST[0][0], '話を聞いてほしかったからです。'),
        ('「話を聞いてほしかった」というのは、作品の値段について相談したご自身と、会場の予約について相談をしたご友人のどちらの気持ちですか？',
         answer2),
    ]
    if answer3:
        rounds.append((ASKED_FIRST[1][0].replace('ほしい', 'ほしかった'), answer3))
    text = play(natural_questions, qdb, monkeypatch, 'premium', SCENES[0], rounds, 'answer')
    assert expected in text and '提案を控えた' in text
