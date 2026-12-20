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


SWITCHES = [
    ('最初は私が友人に休憩場所について相談した。友人は具体的な提案をした。次に友人から出店料について相談された。', '私は助言を控えた。最後は私が友人に片付けの時間について相談した。', '出店料', '休憩場所', 4),
    ('同僚から新人の配置について相談された。私は意見を押しつけたくなかったので、提案を控えた。次に私が同僚に昼食会について相談した。', 'その後、同僚から残業時間について相談された。私は黙って話を聞いた。', '残業時間', '新人の配置', 5),
    ('姉から食費について相談を受けた。私は口を挟まずに話を聞いた。今度は私が姉に家具の処分について相談した。', 'そのあと、姉から光熱費について相談された。私は本人に決めてほしかったので、助言を控えた。', '食費', '光熱費', 2),
    ('私が後輩に宿泊費について相談した。続いて後輩から集合時間について相談された。私は最後まで話を聴いた。', '最後に私が後輩に参加人数について相談した。後輩は具体的な助言をした。', '集合時間', '宿泊費', 3),
    ('私が妹に野菜の保存について相談した。今度は妹から食器の収納について相談された。私は聞き役に徹した。その後、私が妹に献立について相談した。', '', '食器の収納', '野菜の保存', 3),
    ('私が先輩に募集人数について相談した。次に先輩から印刷費について相談された。私は意見を押しつけたくなかったから、助言を控えた。', 'その後、私は先輩に会費について相談した。最後に先輩から広告費について相談された。私は助言を控えた。', '広告費', '印刷費', 6),
    ('母から花壇について相談された。私は自分で考えてほしかったので、提案を控えた。今度は私が母に朝食について相談した。', '再び母から野菜の栽培について相談された。私は提案を控えた。', '野菜の栽培', '花壇', 5),
    ('僕が兄に電車の運賃について相談した。次は兄から自転車の修理について相談を受けて、最後まで話を聞いた。', '最後は僕が兄に駐輪場について相談した。', '自転車の修理', '電車の運賃', 2),
    ('私は同級生に受付時間について相談した。今度は同級生が私に来場者の人数について相談してきた。私は提案を控えた。', 'それから、私が同級生に打ち上げについて相談した。', '来場者の人数', '打ち上げ', 3),
    ('弟から住宅費について相談された。私は話を最後まで聞いた。次に私が弟に家の売却について相談した。弟は提案をした。', '最後に弟から家具の修理について相談された。私は助言を控えたのは、自分で決めてほしかったからです。', '住宅費', '家具の修理', 2),
    ('同僚から共同作業について相談された。私は助言を控えた。次に私は同僚に試用期間について相談した。', '続いて同僚から共同作業について相談された。私は自分で決めてほしかったので、助言を控えた。', '共同作業', '試用期間', 2),
    ('私が親友に原稿料について相談した。親友は話を聞いてくれた。', '次に親友から挿絵について相談された。私は意見を言わずに話を聞いた。その後、私は親友に書名について相談した。', '挿絵', '書名', 4),
    ('初めに友人から出張について相談された。私は助言を控えた。今度は私が友人に介護について相談した。', '再び友人から出張について相談を受けた。私は最後まで話を聞いた。', '出張', '介護', 5),
    ('私が同僚に帰省について相談したあと、同僚から繁忙期について相談された。', '私は話を最後まで聞いた。最後は私が同僚に展示について相談した。', '繁忙期', '帰省', 2),
    ('初めは先輩に遠征について相談し、今度は先輩から合宿について相談された。', '私は提案を控えた後、私が先輩に入会費について相談した。', '合宿', '入会費', 2),
    ('友人から価格について相談された。私は本人に決めてほしかったので、助言を控えた。次に私が友人に送料について相談した。再び友人から価格について相談された。', '私は助言を控えた。続いて私が友人に納期について相談した。最後に友人から価格について相談された。私は意見を押しつけたくなかったので、助言を控えた。', '価格', '送料', 5),
]


@pytest.mark.parametrize('memo,action,topic,own,number', SCENES + SWITCHES)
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
    ('最初は私が友人に休憩場所について相談した。次に友人から出店料について相談された。', '私は相手に自分で決めてほしかったので、助言を控えた。最後は私が友人に片付けの時間について相談した。'),
    ('最初は私が友人に休憩場所について相談した。次に友人から出店料について相談された。', '友人は提案を控えた。最後は私が友人に片付けの時間について相談した。'),
    ('最初は私が友人に休憩場所について相談した。次に妹から出店料について相談された。', '私は提案を控えた。最後は私が友人に片付けの時間について相談した。'),
    ('最初は私が友人に休憩場所について相談した。次に友人から出店料について相談された。', '私は提案を控えるつもりだ。最後は私が友人に片付けの時間について相談した。'),
    ('最初は私が友人に休憩場所について相談した。次に出店料について相談された。', '私は助言を控えた。最後は私が友人に片付けの時間について相談した。'),
    ('父から家賃について相談された。私が父に転職について相談した。父から節約について相談された。', '私は自分で決めてほしかったので、提案を控えた。'),
    ('先輩から休暇について相談された。私は提案を控えた。次に私が後輩に仕事の進捗について相談した。', '同僚から習い事について相談された。私は助言を控えた。'),
    ('私は弟に資格について相談した。次に弟から転職について相談された。私は話を聞いた。', '私は弟に交通費について相談した。'),
    ('妹から進学について相談された。私が妹に保険について相談した。再び妹から転職について相談された。', '私は話を聞いてほしいと頼まれたので、提案を控えた。'),
    ('私が先輩に会場について相談した。次に先輩から予算について相談された。', '私は助言しなかった。先輩から飲み物について相談された。'),
    ('私が先輩に会場について相談した。次に先輩から予算について相談された。', '私は助言しなかった。最後は私が先輩に仕入れについて相談した。どの話か覚えていない。'),
    ('私は友人に休憩時間について相談した。友人が同僚に食費について相談してきた。', '私は提案を控えた。最後は私が友人に交通費について相談した。'),
    ('初めは姉に寝具について相談したあと、姉から食費について相談された。', '私は助言を控えた後、今度は私が弟に旅費について相談した。'),
    ('私が先輩に練習場所について相談したあと、先輩から展示会について相談された。', '私は提案を控えたらよかった。最後は私が先輩に送迎について相談した。'),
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


@pytest.mark.parametrize('tier,count,finish', [
    ('free', 0, 'complete'), ('plus', 1, 'answer'), ('premium', 2, 'stop'),
    ('premium', 3, 'skip'), ('premium', 3, 'answer'),
])
def test_twice_switched_roles_keep_the_middle_topic(natural_questions, qdb, monkeypatch, tier, count, finish):
    rounds = [(prompt.replace('会場の予約', '出店料').replace('提案を控えた', '助言を控えた'), words)
              for prompt, words in ASKED_FIRST]
    text = play(natural_questions, qdb, monkeypatch, tier, SWITCHES[0], rounds[:count], finish)
    assert (text.index('休憩場所') < text.index('ご友人が具体的な提案をした')
            < text.index('出店料') < text.index('助言を控えた') < text.index('片付けの時間'))
    assert ('話を聞いてほしい' in text) == (count > 0)
    assert ('解決策を一度も尋ねてこなかった' in text) == (count == 3 and finish == 'answer')
    if count > 1:
        assert text.index('助言を控えた') < text.index('受け取った') < text.index('片付けの時間')


def test_last_listener_choice_keeps_earlier_reason(natural_questions, qdb, monkeypatch):
    rounds = [(prompt.replace('後任の研修', '残業時間').replace('口を挟まずに', '黙って'), words)
              for prompt, words in RECEIVED_FIRST]
    text = play(natural_questions, qdb, monkeypatch, 'premium', SWITCHES[1], rounds, 'answer')
    assert (text.index('新人の配置') < text.index('意見を押しつけたくなかった')
            < text.index('昼食会') < text.index('残業時間') < text.index('何度も同じことを話していた')
            < text.index('自分で決める余地を残したかった'))


def test_first_listener_choice_keeps_later_reason(natural_questions, qdb, monkeypatch):
    rounds = [('お姉さんから食費について相談を受けたとき、ご自身が口を挟まずに話を聞いたのはどうしてですか？',
               '自分の意見を押しつけたくなかったからです。')]
    text = play(natural_questions, qdb, monkeypatch, 'plus', SWITCHES[2], rounds, 'answer')
    assert (text.index('食費') < text.index('自分の意見を押しつけたくなかった')
            < text.index('家具の処分') < text.index('光熱費') < text.index('本人に決めてほしかった'))


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_no_open_listening_choice_still_reflects_all_turns(natural_questions, qdb, monkeypatch, tier):
    scene = ('最初は私が友人に休憩場所について相談した。次に友人から出店料について相談された。',
             '私は相手に自分で決めてほしかったので、助言を控えた。最後は私が友人に片付けの時間について相談した。',
             '休憩場所', '片付けの時間')
    text = play(natural_questions, qdb, monkeypatch, tier, scene, (), 'complete')
    assert (text.index('休憩場所') < text.index('出店料') < text.index('助言を控えた')
            < text.index('相手に自分で決めてほしかった') < text.index('片付けの時間'))


def test_identical_listening_choices_ask_only_about_unexplained_occurrence(natural_questions, qdb, monkeypatch):
    rounds = [
        ('2回目にご友人から価格について相談を受けたとき、ご自身が助言を控えたのはどうしてですか？',
         '話を聞いてほしかったからです。'),
        ('2回目に価格について相談を受けたとき、「話を聞いてほしかった」というのは、ご自身とご友人のどちらの気持ちですか？',
         '友人です。'),
        ('2回目に価格について相談を受けたとき、「話を聞いてほしかった」とご友人が話したのですか、それともご自身がそう受け取ったのですか？',
         '私がそう受け取りました。'),
    ]
    text = play(natural_questions, qdb, monkeypatch, 'premium', SWITCHES[-1], rounds, 'answer')
    assert text.count('助言を控えた') == 3
    assert (text.index('本人に決めてほしかった') < text.index('送料') < text.index('「話を聞いてほしかった」と受け取った')
            < text.index('納期') < text.index('意見を押しつけたくなかった'))


def test_same_subject_with_different_wording_and_inline_reason():
    memo = '友人から仕事の相談を受けて、私は本人に決めてほしかったので、提案を控えた。次に私が友人に旅行について相談した。'
    action = '最後に友人から仕事について相談された。私は提案を控えた。'
    thread, plan, question = choose(memo, action, tier='Q3_PREMIUM')
    bind(thread, plan, question)
    assert question.prompt_private == '2回目にご友人から仕事について相談を受けたとき、ご自身が提案を控えたのはどうしてですか？'


def test_two_switches_inside_sentences_preserve_original_spans_and_answers(natural_questions, qdb, monkeypatch):
    rounds = [('先輩から合宿について相談を受けたとき、ご自身が提案を控えたのはどうしてですか？',
               '自分の意見を押しつけたくなかったからです。')]
    text = play(natural_questions, qdb, monkeypatch, 'plus', SWITCHES[-2], rounds, 'answer')
    assert (text.index('遠征') < text.index('合宿') < text.index('自分の意見を押しつけたくなかった')
            < text.index('入会費'))
