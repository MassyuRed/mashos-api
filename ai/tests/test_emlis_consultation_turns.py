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


# Each focus is either a named participant or an explicit return to a topic.
SHARED_OR_RETURNED = [
    ('先輩から試食会の予算について相談された。私は意見を押しつけたくなかったので、提案を控えた。', 'その後、後輩からも試食会の予算について相談された。私は黙って話を聞いた。', '試食会の予算', '後輩', 4),
    ('妹から祖父の通院について相談された。私は本人に決めてほしかったので、助言を控えた。次に兄から薬の受取について相談された。私は相手の気持ちを大切にしたかったので、提案を控えた。', '祖父の通院の話に戻った。私は口を挟まずに話を聞いた。', '祖父の通院', '祖父の通院の話に戻ったとき', 6),
    ('姉から蔵書の整理について相談を受けた。私は聞き役に徹した。', '続いて弟からも同じ件で相談された。私は自分で考えてほしかったので、助言を控えた。', '蔵書の整理', 'お姉さん', 2),
    ('初めは叔父から荷物の配達について相談された。私は最後まで話を聞いた。', 'そのあと、叔母から荷物の配達について相談を受けた。私は提案を控えた。', '荷物の配達', '叔母', 4),
    ('父から空き家の管理について相談された。私は本人に決めてほしかったので、提案を控えた。', '次に母から空き家の管理について相談されて、話を遮らずに聞いた。', '空き家の管理', 'お母さん', 3),
    ('私が同僚に展示場所について相談した。次に同僚から会場費について相談された。私は助言を控えた。', 'その後、先輩から会場費について相談された。私は自分で決めてほしかったので、助言を控えた。', '会場費', '同僚', 3),
    ('親友から衣装の色について相談された。私は提案を控えた。次に妹から靴のサイズについて相談された。私は黙って話を聞いた。', '衣装の色の話に戻ると、助言を控えた。', '衣装の色', '衣装の色の話に戻ったとき', 5),
    ('同僚から作業場所について相談された。私は提案を控えた。後輩からも同じことについて相談された。私は助言を控えた。', '再び同僚から作業場所について相談された。私は話を最後まで聞いた。', '作業場所', '再び同僚', 6),
    ('友人から仕事の相談を受けて、口を挟まずに話を聞いた。', '次に兄から仕事について相談された。私は助言を控えた。', '仕事', 'お兄さん', 3),
    ('先輩が私に駐車場について相談してきた。私は最後まで話を聞いた。', '次に後輩が私に駐車場について相談してきた。私は助言を控えた。', '駐車場', '後輩', 4),
    ('息子から昼食代について相談された。私は黙って話を聞いた。次に娘から旅行の費用について相談された。私は聞き役に徹した。', 'その後、昼食代の件に戻って、私は提案を控えた。', '昼食代', '昼食代の話に戻ったとき', 5),
    ('姉から宿の予約について相談された。私は助言を控えた。私は姉に交通手段について相談した。', '最後に宿の予約の話に戻り、私は話を最後まで聞いた。', '宿の予約', '宿の予約の話に戻ったとき', 4),
    ('先輩から開場時間について相談された。私は提案を控えた。', '続いて同僚からも開場時間について相談を受けて、まず話を聞いた。', '開場時間', '同僚', 3),
    ('弟から朝食の時間について相談された。私は助言を控えた。父から昼食の時間について相談された。私は聞き役に徹した。', '朝食の時間の話題に戻ったとき、私は意見を言わずに話を聞いた。', '朝食の時間', '朝食の時間の話に戻ったとき', 5),
    ('先輩と後輩から講演会の準備について相談された。', '先輩には本人に決めてほしかったので、提案を控えた。後輩には最後まで話を聞いた。', '講演会の準備', '後輩', 3),
    ('姉と妹から祖母の介護について相談を受けた。', '妹のときは助言を控えた。姉のときは意見を押しつけたくなかったので、提案を控えた。', '祖母の介護', '妹さん', 2),
    ('同僚と上司から予算についてそれぞれ相談を受けた。', '私は上司には提案を控えた。同僚には助言を控えた。', '予算', '同僚', 3),
    ('両親と兄から家の売却について相談された。', '兄には助言を控えた。両親には自分で決めてほしかったので、提案を控えた。', '家の売却', 'お兄さん', 2),
    ('弟と姉から法事について相談された。', '弟のときは、私は提案を控えた。姉のときは、私は口を挟まずに話を聞いた。', '法事', 'お姉さん', 3),
    ('友人から浴衣の柄について相談された。私は自分で決めてほしかったので、提案を控えた。妹から会場の場所について相談された。私は本人に決めてほしかったので、助言を控えた。', '最初の話に戻ると、黙って話を聞いた。', '浴衣の柄', '浴衣の柄の話に戻ったとき', 5),
    ('友人から浴衣の柄について相談された。私は自分で決めてほしかったので、提案を控えた。妹から会場の場所について相談された。私は本人に決めてほしかったので、助言を控えた。', '再び浴衣の柄について相談された。私は提案を控えた。', '浴衣の柄', '浴衣の柄について再び相談を受けたとき', 6),
    ('友人から浴衣の柄について相談された。私は自分で決めてほしかったので、提案を控えた。妹から会場の場所について相談された。私は本人に決めてほしかったので、助言を控えた。', '最後に浴衣の柄の話に戻って、また相談された。私は助言を控えた。', '浴衣の柄', '浴衣の柄の話に戻って相談を受けたとき', 6),
    ('先輩から調理当番について相談された。私は提案を控えた。次に私は先輩に給食費について相談した。', 'もう一度調理当番について相談を受けて、私は最後まで話を聞いた。', '調理当番', '調理当番について再び相談を受けたとき', 4),
    ('先輩から調理当番について相談された。私は提案を控えた。次に私は先輩に給食費について相談した。', 'その後、初めの話に戻った。私は聞き役に徹した。', '調理当番', '調理当番の話に戻ったとき', 5),
    ('先輩から調理当番について相談された。私は提案を控えた。次に私は先輩に給食費について相談した。', '最後に調理当番の話に戻り、相談されて、私は助言を控えた。', '調理当番', '調理当番の話に戻って相談を受けたとき', 4),
]


@pytest.mark.parametrize('memo,action,subject,focus,number', SHARED_OR_RETURNED)
def test_shared_subject_does_not_merge_distinct_choices(memo, action, subject, focus, number):
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        thread, plan, question = choose(memo, action, tier=tier, categories=('人間関係',))
        bind(thread, plan, question)
        prompt = question.prompt_private
        assert subject in prompt and prompt.startswith(focus)
        assert 'とき、ご自身が' in prompt and prompt.count('？') == 1
        selected, = [n for n in plan.nuclei if n.nucleus_id in question.decision.affected_meaning_refs]
        assert selected.source_span_ids == (f's{number}',)
        assert len(question.decision.supporting_evidence_refs) == (memo + action).count('。')


@pytest.mark.parametrize('memo,action', [
    ('先輩から試食会の予算について相談された。私は意見を押しつけたくなかったので、提案を控えた。', '後輩からも試食会の予算について相談された。私は本人に決めてほしかったので、助言を控えた。'),
    ('先輩から試食会の予算について相談された。私は助言を控えた。', 'その後、後輩からも試食会の予算について相談された。後輩は黙って話を聞いた。'),
    ('先輩から試食会の予算について相談された。私は助言を控えた。', 'その後、後輩から試食会の予算について相談されたら、私は黙って話を聞きたい。'),
    ('妹から蔵書の整理について相談された。私は聞き役に徹した。', 'その後、同じ件で相談された。私は提案を控えた。'),
    ('妹から蔵書の整理について相談された。私は聞き役に徹した。', 'その後、弟が姉に蔵書の整理について相談してきた。私は提案を控えた。'),
    ('先輩から講習費について相談された。私は提案を控えた。次に後輩から講習費について相談された。私は助言を控えた。', '講習費の話に戻った。私は話を最後まで聞いた。'),
    ('姉から宿の予約について相談された。私は助言を控えた。私は姉に交通手段について相談した。', '最後に駐車料金の話に戻って、私は聞き役に徹した。'),
    ('息子から昼食代について相談された。私は黙って話を聞いた。次に娘から旅行の費用について相談された。私は聞き役に徹した。', '元の話に戻った。娘は黙って話を聞いた。'),
    ('弟から朝食の時間について相談された。私は助言を控えた。父から昼食の時間について相談された。私は聞き役に徹した。', '朝食の時間の話に戻ったら、私は意見を言わずに話を聞くつもりだ。'),
    ('友人から原稿の修正について相談された。私は助言を控えた。母から夕食について相談された。私は提案を控えた。', '原稿の修正の話に戻った。母は最後まで話を聞いた。'),
    ('友人から衣装の色について相談された。私は自分で決めてほしかったので、助言を控えた。妹から靴のサイズについて相談された。私は本人に決めてほしかったので、提案を控えた。', '衣装の色の話に戻った。私は相手の気持ちを大切にしたかったので、黙って話を聞いた。'),
    ('姉から宿の予約について相談された。私は助言を控えた。私は姉に交通手段について相談した。', '最後にあの話に戻り、私は話を最後まで聞いた。'),
    ('叔母から庭の管理について相談された。私は提案を控えた。次に叔父からも同じ件で相談された。', '私は提案を控えなかった。'),
    ('私が母に宿泊費について相談した。弟から旅行先について相談された。私は助言を控えた。', '宿泊費の話に戻り、最後まで話を聞いた。'),
    ('先輩と後輩から講演会の準備について相談された。', '先輩には意見を押しつけたくなかったので、提案を控えた。上司には最後まで話を聞いた。'),
    ('先輩と後輩から講演会の準備について相談された。', '先輩には提案を控えた。先輩には最後まで話を聞いた。'),
    ('姉と妹から祖母の介護について相談を受けた。', '私は提案を控えた。妹は話を聞いた。'),
    ('姉と妹から祖母の介護について相談を受けた。', '妹のときは助言を控えた。姉のときは兄が提案を控えた。'),
    ('姉と妹から祖母の介護について相談を受けた。', '姉のときは本人に決めてほしかったので、提案を控えた。妹のときは自分で考えてほしかったので、助言を控えた。'),
    ('先輩と後輩から講演会の準備について相談された。', '先輩には提案を控えた。後輩には提案を控えたい。'),
    ('友人から浴衣の柄について相談された。私は自分で決めてほしかったので、提案を控えた。妹から会場の場所について相談された。私は本人に決めてほしかったので、助言を控えた。', '何の話に戻ったか忘れた。私は提案を控えた。'),
    ('友人から浴衣の柄について相談された。私は自分で決めてほしかったので、提案を控えた。妹から会場の場所について相談された。私は本人に決めてほしかったので、助言を控えた。', '再び浴衣の柄について相談した。私は黙って話を聞いた。'),
    ('先輩から調理当番について相談された。私は提案を控えた。次に私は先輩に給食費について相談した。', '最後にもう一度給食費について相談された。私は提案を控えた。'),
    ('先輩から調理当番について相談された。私は提案を控えた。次に私は先輩に給食費について相談した。', 'もう一度調理当番について相談されたら、意見を伝えるつもりだ。'),
    ('妹から帰省について相談された。私は助言を控えた。続いて兄から帰省について相談された。私は提案を控えた。次に姉から連休について相談された。私は聞き役に徹した。', '再び帰省について相談された。私は助言を控えた。'),
    ('妹から帰省について相談された。私は助言を控えた。続いて兄から帰省について相談された。私は提案を控えた。次に姉から連休について相談された。私は聞き役に徹した。', '最初の話に戻って、私は助言を控えた。'),
    ('友人から浴衣の柄について相談された。私は自分で決めてほしかったので、提案を控えた。妹から会場の場所について相談された。私は本人に決めてほしかったので、助言を控えた。', '最初の話に戻った。私は自分で決めてほしかったので、提案を控えた。'),
    ('友人から浴衣の柄について相談された。私は自分で決めてほしかったので、提案を控えた。妹から会場の場所について相談された。私は本人に決めてほしかったので、助言を控えた。', '再び浴衣の柄について相談された。私は自分で決めてほしかったので、提案を控えた。'),
    ('姉から宿の予約について相談された。私は助言を控えた。弟から旅費について相談された。私は提案を控えた。', 'その後、兄からも同じ件で相談された。私は黙って話を聞いた。'),
])
def test_unbound_or_closed_consultations_are_not_asked_again(memo, action):
    assert not completed_reply(memo, action)
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        assert not choose(memo, action, tier=tier, categories=('人間関係',))[2]


SAME_BUDGET = (
    ('後輩から試食会の予算について相談を受けたとき、ご自身が黙って話を聞いたのはどうしてですか？',
     '後輩は話を聞いてほしいのかなと思ったからです。'),
    ('試食会の予算について相談を受けたとき、「話を聞いてほしいのかな」と思ったのは、後輩のどんな言葉や様子からですか？',
     '何度も同じことを話していたからです。'),
    ('試食会の予算について相談を受けたとき、後輩が何を求めているかを考えたのは、どうしてですか？',
     '本人が自分で決める余地を残したかったからです。'),
)
RETURN_VISIT = (
    ('祖父の通院の話に戻ったとき、ご自身が口を挟まずに話を聞いたのはどうしてですか？',
     '相手は話を聞いてほしいと思ったからです。'),
    ('祖父の通院の話に戻ったとき、「話を聞いてほしい」と相手が話したのですか、それともご自身がそう受け取ったのですか？',
     '私がそう受け取りました。'),
    ('祖父の通院の話に戻ったとき、相手のどんな言葉や様子から、「話を聞いてほしい」と受け取ったのですか？',
     '相手が解決策を一度も尋ねてこなかったからです。'),
)


@pytest.mark.parametrize('tier,count,finish', [
    ('free', 0, 'complete'), ('plus', 1, 'skip'), ('plus', 1, 'answer'),
    ('premium', 1, 'stop'), ('premium', 2, 'skip'), ('premium', 2, 'stop'),
    ('premium', 3, 'skip'), ('premium', 3, 'answer'),
])
@pytest.mark.parametrize('index,rounds', [(0, SAME_BUDGET), (1, RETURN_VISIT)])
def test_named_and_omitted_speakers_survive_reloading(natural_questions, qdb, monkeypatch, tier, count,
                                                       finish, index, rounds):
    text = play(natural_questions, qdb, monkeypatch, tier, SHARED_OR_RETURNED[index], rounds[:count], finish)
    answered = count - int(finish == 'skip')
    assert ('話を聞いてほしい' in text) == (answered >= 1)
    if index == 0:
        assert text.count('試食会の予算') == 1
        assert text.index('先輩のとき') < text.index('意見を押しつけたくなかった') < text.rindex('後輩')
        assert ('後輩が何度も同じことを話していた' in text) == (answered >= 2)
        assert ('本人が自分で決める余地を残したかった' in text) == (answered == 3)
    else:
        before, returned = text.split('祖父の通院の話に戻ったとき、')
        assert (before.index('妹さん') < before.index('本人に決めてほしかった')
                < before.index('お兄さん') < before.index('相手の気持ちを大切にしたかった'))
        assert '口を挟まずに話を聞いた' in returned and '薬の受取' not in returned
        assert not any(w in returned for w in ('妹', '兄', '回目'))
        assert ('受け取った' in returned) == (answered >= 2)
        assert ('解決策を一度も尋ねてこなかった' in returned) == (answered == 3)


def test_same_matter_keeps_reasons_with_the_correct_siblings(natural_questions, qdb, monkeypatch):
    rounds = [('お姉さんから蔵書の整理について相談を受けたとき、ご自身が聞き役に徹したのはどうしてですか？',
               '自分の意見を押しつけたくなかったからです。')]
    text = play(natural_questions, qdb, monkeypatch, 'plus', SHARED_OR_RETURNED[2], rounds, 'answer')
    assert text.count('蔵書の整理') == 1
    assert (text.index('お姉さんのとき') < text.index('自分の意見を押しつけたくなかった')
            < text.index('弟さんのとき') < text.index('自分で考えてほしかった'))


def test_shared_subject_matches_explicit_labels_not_order(natural_questions, qdb, monkeypatch):
    rounds = [('妹さんから祖母の介護について相談を受けたとき、ご自身が助言を控えたのはどうしてですか？',
               '本人が自分で決める余地を残したかったからです。')]
    text = play(natural_questions, qdb, monkeypatch, 'premium', SHARED_OR_RETURNED[15], rounds, 'answer')
    assert (text.index('妹さんのとき') < text.index('本人が自分で決める余地を残したかった')
            < text.index('お姉さんのとき') < text.index('意見を押しつけたくなかった'))


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_known_reasons_end_without_a_question(natural_questions, qdb, monkeypatch, tier):
    scene = ('姉と妹から祖母の介護について相談を受けた。',
             '姉のときは本人に決めてほしかったので、提案を控えた。妹のときは自分で考えてほしかったので、助言を控えた。',
             '祖母の介護', 'お姉さん')
    text = play(natural_questions, qdb, monkeypatch, tier, scene, (), 'complete')
    assert (text.index('お姉さんのとき') < text.index('本人に決めてほしかった')
            < text.index('妹さんのとき') < text.index('自分で考えてほしかった'))


def test_reply_about_the_other_speaker_does_not_suggest_a_motive(natural_questions, qdb, monkeypatch):
    rounds = [(SAME_BUDGET[0][0], '先輩は話を聞いてほしいのかなと思ったからです。')]
    text = play(natural_questions, qdb, monkeypatch, 'premium', SHARED_OR_RETURNED[0], rounds, 'answer')
    assert '後輩が話を聞いてほしい' not in text and '黙って話を聞いたのは、' not in text


@pytest.mark.parametrize('index', [19, 20, 21, 22, 23, 24])
def test_anonymous_return_keeps_the_topic_and_never_invents_a_participant(natural_questions, qdb,
                                                                           monkeypatch, index):
    scene = SHARED_OR_RETURNED[index]
    _, _, question = choose(*scene[:2], tier='Q3_PLUS', categories=('人間関係',))
    rounds = [(question.prompt_private, '自分の意見を押しつけたくなかったからです。')]
    text = play(natural_questions, qdb, monkeypatch, 'plus', scene, rounds, 'answer')
    _, returned = text.split(scene[3] + '、')
    assert '自分の意見を押しつけたくなかった' in returned
    assert not any(word in returned for word in ('友人', '妹', '先輩', '回目'))


def test_chronological_marker_does_not_repeat_topic_particle(natural_questions, qdb, monkeypatch):
    text = play(natural_questions, qdb, monkeypatch, 'free', SHARED_OR_RETURNED[3], (), 'complete')
    assert '初めは叔父の相談で、最後まで話を聞いたと伺いました。' in text
    assert 'そのあと、叔母のときは、提案を控えたのですね。' in text


REVISED_OR_QUOTED = [
    ('私は同僚に読書会の司会について相談した。私は断ることにした。もう一度同僚に読書会の司会について相談した。', '先ほどの判断を訂正して、引き受けることにした。', '読書会の司会', '同僚', 4),
    ('先輩と後輩から試写会の日程について相談された。「後輩：開始時間が気になる。先輩：出席者が少なくて不安。後輩：交通費も気になる。」', '先輩のときは本人に決めてほしかったので、提案を控えた。後輩のときは黙って話を聞いた。', '試写会の日程', '後輩', 7),
    ('兄と姉から展示の手順について相談を受けた。「姉：名札が足りない。兄：席の配置が心配。」', '姉のときは助言を控えた。兄のときは意見を押しつけたくなかったので、提案を控えた。', '展示の手順', 'お姉さん', 5),
    ('最初に私は母に研修旅行について相談した。参加すると決めた。再び母に研修旅行について相談した。', '前の判断を訂正して、参加を見送ることにした。', '研修旅行', 'お母さん', 4),
    ('私は姉に夜勤について相談した。引き受けることにした。再度私は姉に夜勤について相談した。', '判断を訂正し、断ると決めた。', '夜勤', 'お姉さん', 4),
    ('先輩に委員長について相談した。私は引き受けないことにした。もう一度先輩に同じ件で相談した。', '考え直して、引き受けることにした。', '委員長', '先輩', 4),
    ('私が父に合宿について相談した。参加しないと決めた。もう一度私が父に合宿について相談した。', '先の判断を訂正し、参加すると決めた。', '合宿', 'お父さん', 4),
    ('上司に新入社員の指導について相談した。引き受けることにした。再び上司に新入社員の指導について相談した。', '訂正して、今回は断ることにした。', '新入社員の指導', '上司', 4),
    ('私は友人に合奏の練習について相談した。欠席すると決めた。次に私は友人に合奏の練習について相談した。', '前の判断を訂正して、出席することにした。', '合奏の練習', 'ご友人', 4),
    ('一度目は同僚に広報の担当について相談した。断ることにした。二度目も同僚に広報の担当について相談した。引き受けることにした。', '三度目も同僚に広報の担当について相談した。直前の判断を訂正して、断ることにした。', '広報の担当', '同僚', 6),
    ('弟と妹から食事の準備について相談された。「弟：買い物の時間が足りない。妹：台所が狭い」', '弟には本人に決めてほしかったので、提案を控えた。妹には助言を控えた。', '食事の準備', '妹さん', 5),
    ('同僚と上司から引越の準備について相談された。「上司:業者は決まった。同僚:荷物は多い。」', '同僚のときは最後まで話を聞いた。上司のときは提案を控えた。', '引越の準備', '上司', 6),
    ('母と父から居間の改装について相談された。「父：床の傷が気になる。母：壁の色を変えたい。父：費用も心配。」', '父のときは最後まで話を聞いた。母のときは相手の気持ちを大切にしたかったので、提案を控えた。', '居間の改装', 'お父さん', 6),
    ('先生と先輩から楽器の購入について相談された。「先生：見積書が必要。先輩：音を試したい。」', '先輩の相談では私は助言を控えた。先生の相談では私は聞き役に徹した。', '楽器の購入', '先生', 6),
    ('「兄：作業が遅れている。姉：日程が合わない。」', '兄と姉から写真の整理について相談された。兄のときは提案を控えた。姉のときは私は最後まで話を聞いた。', '写真の整理', 'お姉さん', 6),
    ('姉と友人から会議室の予約について相談された。', '「姉：時間が足りない。友人：人数が未定。」友人には助言を控えた。姉には自分で考えてほしかったので、提案を控えた。', '会議室の予約', 'ご友人', 4),
    ('最初に上司に研修会の受付について相談した。私は断ることにした。二度目も上司に同じ件で相談した。私は引き受けることに訂正した。', '三度目も上司に研修会の受付について相談した。私は判断を変えなかった。', '研修会の受付', '上司', 4),
    ('一度目は先輩に展示会について相談した。参加することにした。二度目も先輩に展示会について相談した。参加を見送ると訂正した。', '再び先輩に同じ件で相談した。判断は変えなかった。', '展示会', '先輩', 4),
    ('先輩に企画の担当について相談した。時間が取れなかったので、断ると決めた。二度目も先輩に同じ件で相談した。', '前の判断を訂正して、引き受けることにした。', '企画の担当', '先輩', 4),
    ('父と母から親戚の集まりについて相談された。「母：話を聞いてほしい。父：人数が少ない。」', '母のときは黙って話を聞いた。父のときは助言を控えた。', '親戚の集まり', 'お父さん', 6),
    ('妹と弟から生活費について相談された。「弟：電気代が高い。妹：ただ話を聞いてほしい。」', '弟のときは提案を控えた。妹のときは最後まで話を聞いた。', '生活費', '弟さん', 5),
]


@pytest.mark.parametrize('memo,action,subject,person,number', REVISED_OR_QUOTED)
def test_focus_after_correction_or_speaker_change(memo, action, subject, person, number):
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        thread, plan, question = choose(memo, action, tier=tier, categories=('人間関係',))
        bind(thread, plan, question)
        prompt = question.prompt_private
        assert subject in prompt and prompt.startswith(person) and prompt.count('？') == 1
        selected, = [n for n in plan.nuclei if n.nucleus_id in question.decision.affected_meaning_refs]
        assert selected.source_span_ids == (f's{number}',)
        resolver = thread.resolver()
        written = [sid for sid in resolver.span_ids if resolver.resolve(sid).source_field in ('memo', 'memo_action')]
        assert len(question.decision.supporting_evidence_refs) == len(written)
        if '「' in memo + action:
            assert '相談を受けたとき、ご自身が' in prompt
        else:
            assert f'{number // 2}回目の相談をしたあと、' in prompt


@pytest.mark.parametrize('memo,action', [
    ('私は同僚に読書会の司会について相談した。私は断ることにした。もう一度同僚に読書会の司会について相談した。', '先ほどの判断を訂正して、時間ができたので引き受けることにした。'),
    ('私は同僚に読書会の司会について相談した。私は断ることにした。もう一度同僚に読書会の司会について相談した。', '先ほどの判断を訂正して、引き受けることにした。皆の役に立ちたかったからです。'),
    ('私は同僚に読書会の司会について相談した。私は断ることにした。もう一度同僚に読書会の司会について相談した。', '先ほどの判断を訂正して、引き受けるかどうか迷った。'),
    ('私は同僚に読書会の司会について相談した。私は断ることにした。もう一度同僚に読書会の司会について相談した。', '先ほどの判断を訂正して、同僚は引き受けることにした。'),
    ('私は同僚に読書会の司会について相談した。私は断ることにした。もう一度同僚に読書会の司会について相談した。', '先ほどの判断を訂正した。'),
    ('私は同僚に読書会の司会について相談した。私は断ることにした。もう一度友人に読書会の司会について相談した。', '先ほどの判断を訂正して、引き受けることにした。'),
    ('私は同僚に読書会の司会について相談した。私は断ることにした。もう一度同僚に会場の予約について相談した。', '先ほどの判断を訂正して、引き受けることにした。'),
    ('私は同僚に読書会の司会について相談した。私は断ることにした。もう一度同僚に読書会の司会について相談した。', '先ほどの判断を訂正して、断ることにした。'),
    ('私は同僚に読書会の司会について相談した。私は断ることにした。もう一度同僚に読書会の司会について相談した。', '先ほどの判断を訂正して、引き受けることにしたと聞いた。'),
    ('一度目は同僚に広報の担当について相談した。断ることにした。二度目も同僚に広報の担当について相談した。引き受けることにした。', '三度目も同僚に広報の担当について相談した。一度目の判断を訂正して、断ることにした。'),
    ('兄と姉から展示の手順について相談を受けた。「妹：名札が足りない。兄：席の配置が心配。」', '姉のときは助言を控えた。兄のときは意見を押しつけたくなかったので、提案を控えた。'),
    ('兄と姉から展示の手順について相談を受けた。「姉：名札が足りない。姉：席の配置が心配。」', '姉のときは助言を控えた。兄のときは意見を押しつけたくなかったので、提案を控えた。'),
    ('兄と姉から展示の手順について相談を受けた。「姉：名札が足りない。席の配置が心配。」', '姉のときは助言を控えた。兄のときは意見を押しつけたくなかったので、提案を控えた。'),
    ('兄と姉から展示の手順について相談を受けた。「姉：名札が足りない。私：席の配置が心配。」', '姉のときは助言を控えた。兄のときは意見を押しつけたくなかったので、提案を控えた。'),
    ('兄と姉から展示の手順について相談を受けた。「姉：話を聞いてほしい。兄：席の配置が心配。」', '姉のときは助言を控えた。兄のときは意見を押しつけたくなかったので、提案を控えた。'),
    ('兄と姉から展示の手順について相談を受けた。「姉：名札が足りない。兄：席の配置が心配。」', '姉のときは自分で決めてほしかったので、助言を控えた。兄のときは意見を押しつけたくなかったので、提案を控えた。'),
    ('兄と姉から展示の手順について相談を受けた。「姉：名札が足りない。兄：席の配置が心配。」', '姉のときは父が助言を控えた。兄のときは意見を押しつけたくなかったので、提案を控えた。'),
    ('先輩と後輩から試写会の日程について相談された。「後輩：開始時間が気になる。先輩：出席者が少なくて不安。交通費も気になる。」', '先輩のときは本人に決めてほしかったので、提案を控えた。後輩のときは黙って話を聞いた。'),
    ('私は同僚に読書会の司会について相談した。私は断ることにした。もう一度同僚に読書会の司会について相談した。', '判断を訂正して、引き受けないことにした。'),
    ('私は同僚に読書会の司会について相談した。私は断ることにした。もう一度同僚に読書会の司会について相談した。', '判断を訂正して、参加することにした。'),
    ('私は同僚に読書会の司会について相談した。私は断ることにした。もう一度同僚に読書会の司会について相談した。', '断ることにした。'),
    ('私は同僚に読書会の司会について相談した。私は断ることにした。もう一度同僚に読書会の司会について相談した。', '判断を訂正して、引き受けることにした。上司に催促されたからです。'),
    ('最初に上司に研修会の受付について相談した。私は断ることにした。二度目も上司に同じ件で相談した。私は引き受けることに訂正した。', '四度目も上司に研修会の受付について相談した。私は判断を変えなかった。'),
    ('最初に上司に研修会の受付について相談した。私は断ることにした。二度目も上司に同じ件で相談した。私は引き受けることに訂正した。', '三度目も姉に研修会の受付について相談した。私は判断を変えなかった。'),
    ('最初に上司に研修会の受付について相談した。私は断ることにした。二度目も上司に同じ件で相談した。私は引き受けることに訂正した。', '三度目も上司に研修会の受付について相談した。本人の言葉を思い出した。'),
    ('父と母から親戚の集まりについて相談された。「母：話を聞いてほしい。父：提案してほしい。」', '母のときは黙って話を聞いた。父のときは助言を控えた。'),
    ('父と母から親戚の集まりについて相談された。「母：話を聞いてほしい。父：人数が少ない。」', '母のときは黙って話を聞いた。父のときは本人に決めてほしかったので、助言を控えた。'),
])
def test_no_revival_of_old_judgment_or_unbound_quotation(memo, action):
    assert not completed_reply(memo, action)
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        assert not choose(memo, action, tier=tier, categories=('人間関係',))[2]


QUOTED_BUDGET = (
    ('後輩から試写会の日程について相談を受けたとき、ご自身が黙って話を聞いたのはどうしてですか？',
     '後輩は話を聞いてほしいのかなと思ったからです。'),
    ('試写会の日程について相談を受けたとき、「話を聞いてほしいのかな」と思ったのは、後輩のどんな言葉や様子からですか？',
     '解決策を一度も尋ねてこなかったからです。'),
    ('試写会の日程について相談を受けたとき、後輩が何を求めているかを考えたのは、どうしてですか？',
     '本人が自分で決める余地を残したかったからです。'),
)
QUOTED_EXHIBIT = (
    ('お姉さんから展示の手順について相談を受けたとき、ご自身が助言を控えたのはどうしてですか？',
     '姉は話を聞いてほしいと思ったからです。'),
    ('展示の手順について相談を受けたとき、「話を聞いてほしい」とお姉さんが話したのですか、それともご自身がそう受け取ったのですか？',
     '私がそう受け取りました。'),
    ('展示の手順について相談を受けたとき、お姉さんのどんな言葉や様子から、「話を聞いてほしい」と受け取ったのですか？',
     '姉が何度も同じことを話していたからです。'),
)


@pytest.mark.parametrize('tier,count,finish', [
    ('free', 0, 'complete'), ('plus', 1, 'skip'), ('plus', 1, 'answer'),
    ('premium', 1, 'stop'), ('premium', 2, 'skip'), ('premium', 2, 'stop'),
    ('premium', 3, 'skip'), ('premium', 3, 'answer'),
])
@pytest.mark.parametrize('index,rounds', [(1, QUOTED_BUDGET), (2, QUOTED_EXHIBIT)])
def test_quoted_speakers_survive_answer_replay(natural_questions, qdb, monkeypatch, tier, count,
                                                finish, index, rounds):
    scene = REVISED_OR_QUOTED[index]
    text = play(natural_questions, qdb, monkeypatch, tier, scene, rounds[:count], finish)
    answered = count - int(finish == 'skip')
    assert ('話を聞いてほしい' in text) == (answered >= 1)
    if index == 1:
        assert (text.index('後輩は「開始時間が気になる」') < text.index('先輩は「出席者が少なくて不安」')
                < text.index('後輩は「交通費も気になる」') < text.index('先輩のときは、本人に決めてほしかった'))
        assert ('後輩が解決策を一度も尋ねてこなかった' in text) == (answered >= 2)
        assert ('本人が自分で決める余地を残したかった' in text) == (answered == 3)
    else:
        assert (text.index('お姉さんは「名札が足りない」') < text.index('お兄さんは「席の配置が心配」')
                < text.index('助言を控えた') < text.index('お兄さんのときは、意見を押しつけたくなかった'))
        assert ('受け取った' in text) == (answered >= 2)
        assert ('お姉さんが何度も同じことを話していた' in text) == (answered == 3)


@pytest.mark.parametrize('tier,count,finish', [
    ('free', 0, 'complete'), ('plus', 1, 'skip'), ('plus', 1, 'answer'), ('premium', 1, 'answer'),
])
def test_revised_decision_only_and_no_extra_question(natural_questions, qdb, monkeypatch, tier, count, finish):
    rounds = [('同僚に読書会の司会について2回目の相談をしたあと、引き受けることにしたのはどうしてですか？',
               '準備の時間が取れるようになったからです。')]
    text = play(natural_questions, qdb, monkeypatch, tier, REVISED_OR_QUOTED[0], rounds[:count], finish)
    assert '引き受けることにした' in text and '断る' not in text
    assert ('準備の時間が取れるようになった' in text) == (finish == 'answer')


def test_third_consultation_kept_second_decision(natural_questions, qdb, monkeypatch):
    rounds = [('上司に研修会の受付について2回目の相談をしたあと、引き受けることにしたのはどうしてですか？',
               '皆の役に立ちたかったからです。')]
    text = play(natural_questions, qdb, monkeypatch, 'premium', REVISED_OR_QUOTED[16], rounds, 'answer')
    assert '断る' not in text
    assert text.index('引き受けることにした') < text.index('皆の役に立ちたかった') < text.index('判断は変えなかった')


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('ending', ['先ほどの判断を訂正して、時間ができたので引き受けることにした。',
                                     '先ほどの判断を訂正して、引き受けることにした。時間ができたからです。'])
def test_explained_revision_is_not_asked_again(natural_questions, qdb, monkeypatch, tier, ending):
    scene = (REVISED_OR_QUOTED[0][0], ending, '読書会の司会', '同僚')
    text = play(natural_questions, qdb, monkeypatch, tier, scene, (), 'complete')
    assert '引き受けることにしたのは、時間ができたから' in text and '断る' not in text


@pytest.mark.parametrize('tier', ['Q3_PLUS', 'Q3_PREMIUM'])
@pytest.mark.parametrize('dialogue', [
    '「母：私は魚がいい。父：私は肉がいい」と言われた。',
    '「母: 私は魚がいい。父: 私は肉がいい」と言われた。',
    '「母：私は魚がいい、父：私は肉がいい」と言われて悲しかった。',
    '『母：私は魚がいい。父：私は肉がいい』と言われた。',
])
def test_no_question_from_one_fragment_of_a_shared_quote(tier, dialogue):
    for memo, action in [(dialogue, ''),
                         ('公園の近くで買い物をした。私は家族と夕食について話した。' + dialogue
                          + '私は野菜を焼いた。夕方になると通りに明かりがつき始めた。', '紙袋をたたんで引き出しに入れた。')]:
        assert not choose(memo, action, tier=tier, emotion='平穏', categories=('生活',))[2]
    # A complete utterance followed by the writer's own reaction still qualifies.
    thread, plan, question = choose('「手伝って」と言われた。悲しかった。', tier=tier)
    bind(thread, plan, question)
    assert '「手伝って」と言われたとき' in question.prompt_private


def test_formerly_issued_fragment_remains_readable_only_on_exact_replay():
    from cocolon_meaning_experience_engine.emlis_question import identity, question_candidate

    memo = '私は家族と夕食について話した。「母：私は魚がいい。父：私は肉がいい」と言われた。私は野菜を焼いた。'
    thread, plan, new = choose(memo, tier='Q3_PLUS', emotion='平穏', categories=('生活',))
    assert not new
    original, = [n for n in plan.nuclei if n.source_span_ids == ('s3',)]
    target = identity('emlis-target', thread.original.envelope.envelope_id, original.nucleus_id, 'personal_received_meaning')
    _, prior = question_candidate(thread, plan, parent_request_id='question-source',
                                  respect_control=False, replay_received_target=target)
    assert prior.prompt_private.startswith('父：私は肉がいいと言われたとき、')
    bind(thread, plan, prior)


REPEATED_AND_UNLABELLED = [
    ('私は同僚に朗読劇の音響について相談した。私は引き受けることにした。もう一度同僚に同じ件で相談した。私は判断を訂正して、断ることにした。',
     '私はもう一度判断を訂正して、引き受けることにした。', '朗読劇の音響', '引き受けることにした', 5),
    ('先輩と後輩から楽譜の印刷について相談された。「後輩：部数が足りない。先輩：紙が薄い。後輩：部数が足りない。後輩：部数が足りない。」',
     '先輩のときは本人に決めてほしかったので、提案を控えた。後輩のときは黙って話を聞いた。', '楽譜の印刷', '後輩', 8),
    ('私は姉と弟と陶芸教室について話し合った。「姉：日曜がいい。私は土曜がいい。どちらも難しい。」',
     '私は参加を見送ることにした。', '陶芸教室', '参加を見送ることにした', 6),
    ('最初に先輩に学級委員について相談した。断ることにした。もう一度先輩に同じ件で相談した。判断を訂正して、引き受けることにした。',
     '三度目も先輩に同じ件で相談した。再度判断を訂正し、断ることにした。', '学級委員', '断ることにした', 6),
    ('私は上司に商談の同席について相談した。私は欠席することにした。判断を訂正し、出席することにした。',
     'さらに判断を訂正して、欠席することにした。', '商談の同席', '欠席することにした', 4),
    ('私は親友に講演会について相談した。参加すると決めた。再び親友に同じ件で相談した。判断を訂正して、参加を見送ることにした。',
     '私は判断を再訂正して、参加することにした。', '講演会', '参加することにした', 5),
    ('兄と妹から本棚の購入について相談を受けた。「兄：大きいね。兄：大きいね。妹：色が気になる。」',
     '兄のときは提案を控えた。妹のときは本人に決めてほしかったので、助言を控えた。', '本棚の購入', 'お兄さん', 6),
    ('私は兄と姉と清掃活動について話した。「明日は暑い。集合が早い。」',
     '私は参加することにした。', '清掃活動', '参加することにした', 5),
    ('私は先輩と同僚と夜間の当番について相談した。「交代してもいい。移動は大変。」',
     '私は引き受けないことにした。', '夜間の当番', '引き受けないことにした', 5),
    ('私は弟と妹と餅つき大会について話し合った。「参加したい」「家で休みたい」',
     '私は参加を見送ることにした。', '餅つき大会', '参加を見送ることにした', 3),
    ('上司と同僚と研修の司会について話し合った。「同僚：朝が早いね。私は気にしない。」',
     '私は引き受けることにした。', '研修の司会', '引き受けることにした', 5),
    ('友人と先輩と送別会について話した。「私は出る」「私も」',
     '僕は欠席すると決めた。', '送別会', '欠席することにした', 3),
    ('母と父から車庫の整理について相談された。「父：時間がかかる。母：棚がない。父：時間がかかる。」',
     '父のときは助言を控えた。母のときは最後まで話を聞いた。', '車庫の整理', 'お母さん', 7),
    ('姉と弟から水泳の練習について相談を受けた。「姉：寒い。弟：寒い。姉：寒い。」',
     '姉には助言を控えた。弟には提案を控えた。', '水泳の練習', '弟さん', 7),
    ('姉から資格試験について相談された。姉は「時間がない」と言った。姉は「時間がない」と言った。',
     '私は助言を控えた。', '資格試験', 'お姉さん', 4),
    ('私は先輩から配達の順番について相談された。先輩は「道が狭い」と話した。先輩は「道が狭い」と言った。先輩は「道が狭い」と言った。',
     '私は黙って話を聞いた。', '配達の順番', '先輩', 5),
    ('先輩と後輩から発表会について相談された。「先輩：声が小さい」「後輩：場所が遠い」「先輩：声が小さい」',
     '後輩のときは意見を押しつけたくなかったので、提案を控えた。先輩には助言を控えた。', '発表会', '先輩', 4),
    ('叔母と叔父から商店街の清掃について相談された。「叔父：毎朝は難しい」。「叔母：月曜ならできる」。「叔父：毎朝は難しい」。',
     '叔母には助言を控えた。叔父には最後まで話を聞いた。', '商店街の清掃', '叔父', 6),
    ('私は友人に運動会について相談した。参加することにした。判断を訂正して、欠席することにした。判断を再訂正し、出席することにした。',
     'さらに判断を訂正して、参加を見送ることにした。', '運動会', '参加を見送ることにした', 5),
    ('私は上司に部長の代役について相談した。引き受けることにした。判断を訂正して、断ることにした。',
     '判断を再訂正して、引き受けることにした。もう一度上司に同じ件で相談した。私は判断を変えなかった。', '部長の代役', '引き受けることにした', 4),
    ('友人に体験教室について相談した。欠席すると決めた。判断を訂正し、日程が空いたので参加することにした。',
     'さらに判断を訂正して、欠席することにした。', '体験教室', '欠席することにした', 4),
]


@pytest.mark.parametrize('memo,action,subject,target,position', REPEATED_AND_UNLABELLED)
def test_repeated_dialogue_and_final_choice_are_bound_once(memo, action, subject, target, position):
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        thread, plan, question = choose(memo, action, tier=tier, categories=('人間関係',))
        bind(thread, plan, question)
        assert subject in question.prompt_private and target in question.prompt_private
        assert question.prompt_private.count('？') == 1 and '：' not in question.prompt_private
        selected, = [n for n in plan.nuclei if n.nucleus_id in question.decision.affected_meaning_refs]
        assert selected.source_span_ids == (f's{position}',)
        resolver = thread.resolver()
        assert question.decision.supporting_evidence_refs == tuple(
            resolver.qualified_ref(sid).evidence.evidence_id for sid in resolver.span_ids
            if resolver.resolve(sid).source_field in ('memo', 'memo_action'))
        with pytest.raises(ValueError, match='emlis_question_noncanonical'):
            bind(thread, plan, replace(question, prompt_private=question.prompt_private.replace(subject, '別の件')))


@pytest.mark.parametrize('memo,action', [
    (REPEATED_AND_UNLABELLED[0][0], 'もう一度判断を訂正して、日程が空いたので引き受けることにした。'),
    (REPEATED_AND_UNLABELLED[0][0], '私はもう一度判断を訂正して、引き受けることにした。日程が空いたからです。'),
    (REPEATED_AND_UNLABELLED[0][0], 'もう一度判断を訂正して、参加することにした。'),
    (REPEATED_AND_UNLABELLED[0][0], '同僚はもう一度判断を訂正して、引き受けることにした。'),
    (REPEATED_AND_UNLABELLED[0][0], 'もう一度判断を訂正して、断ることにした。'),
    (REPEATED_AND_UNLABELLED[0][0], 'もう一度判断を訂正した。'),
    (REPEATED_AND_UNLABELLED[0][0], '私はもう一度考え直して、引き受けようと思った。'),
    ('私は同僚に朗読劇の音響について相談した。私は引き受けることにした。もう一度上司に同じ件で相談した。私は判断を訂正して、断ることにした。', '私はもう一度判断を訂正して、引き受けることにした。'),
    (REPEATED_AND_UNLABELLED[0][0], '最初の判断を訂正して、引き受けることにした。'),
    ('先輩と後輩から楽譜の印刷について相談された。「後輩：聞いてほしい。先輩：紙が薄い。後輩：聞いてほしい。後輩：聞いてほしい。」', '先輩のときは本人に決めてほしかったので、提案を控えた。後輩のときは黙って話を聞いた。'),
    ('先輩と後輩から楽譜の印刷について相談された。「部数が足りない。先輩：紙が薄い。部数が足りない。部数が足りない。」', '先輩のときは本人に決めてほしかったので、提案を控えた。後輩のときは黙って話を聞いた。'),
    ('先輩と後輩から楽譜の印刷について相談された。「後輩：部数が足りない。後輩：紙が薄い。後輩：部数が足りない。後輩：部数が足りない。」', '先輩のときは本人に決めてほしかったので、提案を控えた。後輩のときは黙って話を聞いた。'),
    (REPEATED_AND_UNLABELLED[2][0], '私は早起きが苦手だったので、参加を見送ることにした。'),
    (REPEATED_AND_UNLABELLED[2][0], '姉は参加を見送ることにした。'),
    (REPEATED_AND_UNLABELLED[2][0], '参加を見送ることにした。'),
    (REPEATED_AND_UNLABELLED[2][0], '私は参加を見送るかどうか迷った。'),
    (REPEATED_AND_UNLABELLED[2][0], '私は参加を見送ることにしたと姉に言われた。'),
    (REPEATED_AND_UNLABELLED[2][0], '私は参加を見送ることにした。私は行きたくなかったからです。'),
    ('私は姉と弟と陶芸教室について話し合った。「先生：日曜がいい。私は土曜がいい。どちらも難しい。」', '私は参加を見送ることにした。'),
    ('私は姉と弟と陶芸教室について話し合った。「私：日曜がいい。私は土曜がいい。どちらも難しい。」', '私は参加を見送ることにした。'),
    ('私は姉と姉と陶芸教室について話し合った。「姉：日曜がいい。私は土曜がいい。どちらも難しい。」', '私は参加を見送ることにした。'),
    ('私は姉と弟と陶芸教室について話し合った。「姉：日曜がいい。私は土曜がいい。どちらも難しい。', '私は参加を見送ることにした。'),
    ('私は姉と弟と陶芸教室について話し合った。「姉：参加を見送ってほしい。私は土曜がいい。どちらも難しい。」', '私は参加を見送ることにした。'),
    ('姉から資格試験について相談された。姉は「ただ話を聞いてほしい」と言った。姉は「ただ話を聞いてほしい」と言った。', '私は助言を控えた。'),
    ('姉から資格試験について相談された。弟は「時間がない」と言った。弟は「時間がない」と言った。', '私は助言を控えた。'),
    (REPEATED_AND_UNLABELLED[14][0], '妹は助言を控えた。'),
    (REPEATED_AND_UNLABELLED[14][0], '私は本人に決めてほしかったので、助言を控えた。'),
    ('姉から資格試験について相談された。「時間がない」と言った。「時間がない」と言った。', '私は助言を控えた。'),
    ('先輩と後輩から発表会について相談された。「声が小さい」「後輩：場所が遠い」「声が小さい」', '後輩のときは意見を押しつけたくなかったので、提案を控えた。先輩には助言を控えた。'),
    ('先輩と後輩から発表会について相談された。「先輩：声が小さい」「先輩：場所が遠い」「先輩：声が小さい」', '後輩のときは意見を押しつけたくなかったので、提案を控えた。先輩には助言を控えた。'),
    (REPEATED_AND_UNLABELLED[18][0], '私は当初の判断を訂正して、欠席することにした。'),
    (REPEATED_AND_UNLABELLED[18][0], '私は判断を訂正して、引き受けることにした。'),
    (REPEATED_AND_UNLABELLED[18][0], '私は判断を訂正して、欠席することにした。判断を訂正して、参加するか考えている。'),
])
def test_no_inferred_speaker_stale_correction_or_duplicate_reason(memo, action):
    assert not completed_reply(memo, action)
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        assert not choose(memo, action, tier=tier, categories=('人間関係',))[2]


PRINTING = (
    ('後輩から楽譜の印刷について相談を受けたとき、ご自身が黙って話を聞いたのはどうしてですか？',
     '後輩は話を聞いてほしいのかなと思ったからです。'),
    ('楽譜の印刷について相談を受けたとき、「話を聞いてほしいのかな」と思ったのは、後輩のどんな言葉や様子からですか？',
     '解決策を一度も尋ねてこなかったからです。'),
    ('楽譜の印刷について相談を受けたとき、後輩が何を求めているかを考えたのは、どうしてですか？',
     '本人が自分で決める余地を残したかったからです。'),
)


@pytest.mark.parametrize('tier,count,finish', [
    ('free', 0, 'complete'), ('plus', 1, 'skip'), ('plus', 1, 'answer'),
    ('premium', 1, 'stop'), ('premium', 2, 'skip'), ('premium', 2, 'stop'),
    ('premium', 3, 'skip'), ('premium', 3, 'answer'),
])
def test_same_words_counted_once_per_speaker(natural_questions, qdb, monkeypatch, tier, count, finish):
    scene = REPEATED_AND_UNLABELLED[1]
    text = play(natural_questions, qdb, monkeypatch, tier, scene, PRINTING[:count], finish)
    assert text.count('部数が足りない') == 1
    assert '後輩は「部数が足りない」と3回、先輩は「紙が薄い」' in text
    answered = count - int(finish == 'skip')
    assert ('話を聞いてほしい' in text) == (answered >= 1)
    assert ('後輩が解決策を一度も尋ねてこなかった' in text) == (answered >= 2)
    assert ('本人が自分で決める余地を残したかった' in text) == (answered == 3)


@pytest.mark.parametrize('tier,count,finish', [
    ('free', 0, 'complete'), ('plus', 1, 'skip'), ('plus', 1, 'answer'), ('premium', 1, 'answer'),
])
@pytest.mark.parametrize('index,prompt,reason,expected,excluded', [
    (0, '同僚に朗読劇の音響について2回目の相談をしたあと、最終的に引き受けることにしたのはどうしてですか？',
     '音響機材を借りられることになった', '同僚に2回相談し、判断を2回見直した', ('断る',)),
    (2, '陶芸教室について、ご自身が参加を見送ることにしたのはどうしてですか？',
     '週末は家で過ごしたかった', 'お姉さんと弟さん', ('日曜', '土曜', 'どちらも難しい')),
    (11, '送別会について、ご自身が欠席することにしたのはどうしてですか？',
     '別の予定が入った', 'ご友人と先輩', ('私は出る', '私も')),
    (14, 'お姉さんから資格試験について相談を受けたとき、ご自身が助言を控えたのはどうしてですか？',
     '本人に決めてほしかった', 'お姉さんは「時間がない」と2回', ('3回',)),
    (18, 'ご友人に運動会について相談したあと、最終的に参加を見送ることにしたのはどうしてですか？',
     '体調が悪かった', '判断を3回見直した', ('出席する', '欠席する', '3回相談')),
])
def test_own_choice_after_repetition_survives_storage(natural_questions, qdb, monkeypatch, tier, count, finish,
                                                     index, prompt, reason, expected, excluded):
    scene = REPEATED_AND_UNLABELLED[index]
    rounds = [(prompt, reason + 'からです。')]
    text = play(natural_questions, qdb, monkeypatch, tier, scene, rounds[:count], finish)
    assert expected in text and all(word not in text for word in excluded)
    assert (reason in text) == (finish == 'answer')


def test_same_sentence_from_two_people_has_separate_counts(natural_questions, qdb, monkeypatch):
    scene = REPEATED_AND_UNLABELLED[13]
    text = play(natural_questions, qdb, monkeypatch, 'free', scene, (), 'complete')
    assert 'お姉さんは「寒い」と2回、弟さんは「寒い」と話していた' in text


@pytest.mark.parametrize('memo,fragment', [
    ('私は父と母に帰省の手段について相談した。「父：車で行こう。電車の方が楽だよ。母：座れるといいね」と言われた。'
     '私は電車で帰ることにした。', '母：座れるといいね'),
    ('「姉：私は窓際がいい。兄：僕は通路側がいい。姉：私は窓際がいい」と言われた。', '姉：私は窓際がいい'),
])
def test_standalone_free_does_not_reissue_a_quote_fragment(memo, fragment):
    from cocolon_meaning_experience_engine.emlis_question import question_candidate

    thread, plan, question = choose(memo, tier='Q3_FREE', emotion='平穏', categories=('生活',))
    assert not question
    _, prior = question_candidate(thread, plan, parent_request_id='question-source', respect_control=False)
    assert prior.prompt_private == f'「{fragment}と言われた」は、あなたにはどんな意味として届きましたか。'
    bind(thread, plan, prior)


REWORDING_AND_REVISION = [
    ('私は会報の編集を引き受けることにした。私は会計を断ることにした。私は会報の編集の判断を訂正して、断ることにした。',
     '私は会報の編集の判断を再訂正して、引き受けることにした。', '会報の編集', '引き受けることにした', 4),
    ('後輩から製本の作業について相談された。後輩は「のりが足りない」と言った。後輩は「のりが少ない」と言い換えた。後輩は「のりが足りない」と繰り返した。',
     '私は黙って話を聞いた。', '製本の作業', '後輩', 5),
    ('兄と姉から倉庫の掃除について相談された。「棚が重い」と言ったのは姉だった。「ほこりが気になる」と兄が言った。',
     '姉のときは助言を控えた。兄のときは本人に決めてほしかったので、提案を控えた。', '倉庫の掃除', 'お姉さん', 4),
    ('友人から野菜の販売について相談された。「値段が高い」。そう言ったのは友人だった。',
     '私は提案を控えた。', '野菜の販売', 'ご友人', 4),
    ('私は講習会に参加することにした。私は上映会に出席することにした。講習会の判断を訂正して、参加を見送ることにした。',
     '講習会の判断をもう一度訂正し、参加すると決めた。', '講習会', '参加することにした', 4),
    ('私は通訳を引き受けることにした。私は案内を引き受けることにした。私は案内の判断を訂正して、断ることにした。',
     '私は案内の判断を再訂正し、引き受けることにした。', '案内', '引き受けることにした', 4),
    ('私は見学会に参加しないことにした。見学会の判断を訂正して、参加することにした。私は案内係を引き受けることにした。',
     '見学会の判断を再訂正し、参加しないことにした。', '見学会', '参加しないことにした', 4),
    ('僕は司会を断ることにした。僕は書記を引き受けることにした。僕は司会の判断を訂正して、引き受けることにした。',
     '僕は司会の判断を再訂正して、断ることにした。僕は司会の判断をもう一度訂正して、引き受けることにした。', '司会', '引き受けることにした', 5),
    ('私は会場の整理を断ることにした。私は野外学習に参加すると決めた。野外学習の判断を訂正して、欠席することにした。',
     '野外学習の判断を再訂正し、出席することにした。', '野外学習', '出席することにした', 4),
    ('母から野菜の値段について相談された。母は「高い」と話した。母は「少し高い」と言った。母は「高い」と話した。',
     '私は最後まで話を聞いた。', '野菜の値段', 'お母さん', 5),
    ('先輩から部活の練習について相談された。「夕方は無理」と先輩が言った。「遅いと厳しい」と先輩が言い換えた。「夕方は無理」と先輩が話した。',
     '私は助言を控えた。', '部活の練習', '先輩', 5),
    ('祖母から家の修理について相談された。「窓が重い」と祖母が言った。',
     '私は聞き役に徹した。', '家の修理', 'おばあさん', 3),
    ('父から商店街について相談を受けた。「道が狭い」と話したのは父だった。',
     '私は提案を控えた。', '商店街', 'お父さん', 3),
    ('同僚から新人の採用について相談された。「予算が少ない」と同僚が話しました。',
     '私は助言を控えました。', '新人の採用', '同僚', 3),
    ('妹と弟から水槽の移動について相談された。「水が重い」と言ったのは妹だった。「時間がない」と話したのは弟だった。',
     '妹には助言を控えた。弟には提案を控えた。', '水槽の移動', '弟さん', 5),
    ('先輩と後輩から合奏の人数について相談された。「私は少人数がいい」。そう言ったのは先輩だった。「私は大人数がいい」。そう言ったのは後輩だった。',
     '後輩のときは助言を控えた。先輩のときは最後まで話を聞いた。', '合奏の人数', '先輩', 7),
    ('先輩と後輩から衣装の手配について相談された。「後輩：赤がいい。先輩：黒がいい。後輩：白がいい。後輩：赤がいい。」',
     '先輩のときは助言を控えた。後輩のときは黙って話を聞いた。', '衣装の手配', '後輩', 8),
    ('兄と弟から引越の時期について相談された。「兄：春がいい。兄：夏でもいい。兄：春がいい。弟：秋がいい。」',
     '弟のときは提案を控えた。兄のときは助言を控えた。', '引越の時期', 'お兄さん', 8),
    ('叔父から通勤の経路について相談された。「歩きたい」と叔父が言った。叔父は「徒歩がいい」と言い換えた。「歩きたい」と言ったのは叔父だった。',
     '私は助言を控えた。', '通勤の経路', '叔父', 5),
    ('私は受付を引き受けることにした。私は広報を断ることにした。受付の判断を訂正して、断ることにした。',
     '受付の判断を再訂正し、引き受けることにした。', '受付', '引き受けることにした', 4),
    ('姉から連休の計画について相談された。「海がいい」と姉が言った。「海がいい」と姉が言った。',
     '私は助言を控えた。', '連休の計画', 'お姉さん', 4),
    ('私は出店の準備を断ることにした。私は予定が空いたので、売店の当番を引き受けることにした。出店の準備の判断を訂正して、引き受けることにした。',
     '出店の準備の判断を再訂正して、断ることにした。', '出店の準備', '断ることにした', 4),
    ('私は体験入学への参加を見送ることにした。私は練習会に出席すると決めた。練習会の判断を訂正して、欠席することにした。',
     '練習会の判断をもう一度訂正して、出席することにした。', '練習会', '出席することにした', 4),
    ('私は報告会に参加すると決めた。報告会の判断を訂正して、参加しないことにした。報告会の判断を再訂正して、参加することにした。',
     '私は記録係を引き受けることにした。', '報告会', '参加することにした', 3),
    ('私は準備ができたので、案内係を引き受けることにした。私は説明会に参加しないことにした。案内係の判断を訂正して、断ることにした。',
     '案内係の判断を再訂正して、引き受けることにした。', '案内係', '引き受けることにした', 4),
]


@pytest.mark.parametrize('memo,action,subject,target,position', REWORDING_AND_REVISION)
def test_attributed_speech_or_revised_subject_binds_the_right_choice(memo, action, subject, target, position):
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        thread, plan, question = choose(memo, action, tier=tier, categories=('人間関係',))
        bind(thread, plan, question)
        assert subject in question.prompt_private and target in question.prompt_private
        assert question.prompt_private.count('？') == 1 and '：' not in question.prompt_private
        selected, = [n for n in plan.nuclei if n.nucleus_id in question.decision.affected_meaning_refs]
        assert selected.source_span_ids == (f's{position}',)
        resolver = thread.resolver()
        assert question.decision.supporting_evidence_refs == tuple(
            resolver.qualified_ref(sid).evidence.evidence_id for sid in resolver.span_ids
            if resolver.resolve(sid).source_field in ('memo', 'memo_action'))
        with pytest.raises(ValueError, match='emlis_question_noncanonical'):
            bind(thread, plan, replace(question, prompt_private=question.prompt_private.replace(subject, '別の件')))


@pytest.mark.parametrize('memo,action', [
    (REWORDING_AND_REVISION[0][0], '私は会報の編集の判断を再訂正して、時間が取れたので引き受けることにした。'),
    (REWORDING_AND_REVISION[0][0], '私は会報の編集の判断を再訂正して、引き受けることにした。時間が取れたからです。'),
    (REWORDING_AND_REVISION[0][0], '私は判断を再訂正して、引き受けることにした。'),
    (REWORDING_AND_REVISION[0][0], '私は司会の判断を再訂正して、引き受けることにした。'),
    (REWORDING_AND_REVISION[0][0], '私は会計の判断を再訂正して、引き受けることにした。'),
    (REWORDING_AND_REVISION[0][0], '私は会報の編集の判断を再訂正して、参加することにした。'),
    (REWORDING_AND_REVISION[0][0], '私は会報の編集の判断を再訂正して、断ることにした。'),
    (REWORDING_AND_REVISION[0][0], '先輩は会報の編集の判断を再訂正して、引き受けることにした。'),
    (REWORDING_AND_REVISION[0][0], '私は会報の編集の判断を再訂正した。'),
    (REWORDING_AND_REVISION[0][0], '私は会報の編集の判断を再訂正し、引き受けようか迷った。'),
    ('私は会報の編集を引き受けることにした。私は会報の編集を断ることにした。私は会報の編集の判断を訂正して、断ることにした。', '私は会報の編集の判断を再訂正して、引き受けることにした。'),
    ('私は会報の編集を引き受けることにした。先輩は会計を断ることにした。私は会報の編集の判断を訂正して、断ることにした。', '私は会報の編集の判断を再訂正して、引き受けることにした。'),
    ('後輩から製本の作業について相談された。後輩は「のりが足りない」と言った。後輩は「話を聞いてほしい」と言い換えた。後輩は「のりが足りない」と繰り返した。', '私は黙って話を聞いた。'),
    ('後輩から製本の作業について相談された。後輩は「のりが足りない」と言った。先輩は「のりが少ない」と言い換えた。後輩は「のりが足りない」と繰り返した。', '私は黙って話を聞いた。'),
    ('後輩から製本の作業について相談された。後輩は「のりが足りない」と言った。「のりが少ない」と言い換えた。後輩は「のりが足りない」と繰り返した。', '私は黙って話を聞いた。'),
    (REWORDING_AND_REVISION[1][0], '私は意見を押しつけたくなかったので、黙って話を聞いた。'),
    (REWORDING_AND_REVISION[1][0], '同僚は黙って話を聞いた。'),
    ('兄と姉から倉庫の掃除について相談された。「棚が重い」と言ったのは妹だった。「ほこりが気になる」と兄が言った。', '姉のときは助言を控えた。兄のときは本人に決めてほしかったので、提案を控えた。'),
    ('兄と姉から倉庫の掃除について相談された。「棚が重い」と言ったのは兄だった。「ほこりが気になる」と兄が言った。', '姉のときは助言を控えた。兄のときは本人に決めてほしかったので、提案を控えた。'),
    ('兄と姉から倉庫の掃除について相談された。「棚が重い」と言ったのは私だった。「ほこりが気になる」と兄が言った。', '姉のときは助言を控えた。兄のときは本人に決めてほしかったので、提案を控えた。'),
    ('兄と姉から倉庫の掃除について相談された。「棚が重い」と言ったのは姉かもしれない。「ほこりが気になる」と兄が言った。', '姉のときは助言を控えた。兄のときは本人に決めてほしかったので、提案を控えた。'),
    ('兄と姉から倉庫の掃除について相談された。「棚が重い」と言ったのは姉ではなかった。「ほこりが気になる」と兄が言った。', '姉のときは助言を控えた。兄のときは本人に決めてほしかったので、提案を控えた。'),
    ('兄と姉から倉庫の掃除について相談された。「棚が重い」と言ったのは姉らしい。「ほこりが気になる」と兄が言った。', '姉のときは助言を控えた。兄のときは本人に決めてほしかったので、提案を控えた。'),
    ('兄と姉から倉庫の掃除について相談された。「話を聞いてほしい」と言ったのは姉だった。「ほこりが気になる」と兄が言った。', '姉のときは助言を控えた。兄のときは本人に決めてほしかったので、提案を控えた。'),
    ('兄と姉から倉庫の掃除について相談された。「棚が重い」と言ったのは姉だった。「ほこりが気になる」と言った。', '姉のときは助言を控えた。兄のときは本人に決めてほしかったので、提案を控えた。'),
    ('友人から野菜の販売について相談された。「値段が高い」。そう言ったのは友人だったと思う。', '私は提案を控えた。'),
    ('友人から野菜の販売について相談された。「値段が高い」。そう言ったのは兄だった。', '私は提案を控えた。'),
    ('友人から野菜の販売について相談された。「提案してほしい」。そう言ったのは友人だった。', '私は提案を控えた。'),
    (REWORDING_AND_REVISION[3][0], '私は本人に決めてほしかったので、提案を控えた。'),
    (REWORDING_AND_REVISION[3][0], '私は提案を控えたかった。'),
    (REWORDING_AND_REVISION[21][0], '出店の準備の判断を再訂正して、断ることにした。時間が足りなかったからです。'),
    (REWORDING_AND_REVISION[23][0], '私は記録係を引き受けることにした。経験があったからです。'),
    (REWORDING_AND_REVISION[24][0], '案内係の判断を再訂正して、時間ができたので引き受けることにした。'),
    ('私は同僚は準備ができたので、案内係を引き受けることにした。私は説明会に参加しないことにした。案内係の判断を訂正して、断ることにした。', '案内係の判断を再訂正して、引き受けることにした。'),
    ('先輩から部活の練習について相談された。「夕方は無理」と先輩が言った。「遅いと厳しい」と後輩が言い換えた。「夕方は無理」と先輩が話した。', '私は助言を控えた。'),
    ('母から野菜の値段について相談された。母は「高い」と話した。私は「少し高い」と言った。母は「高い」と話した。', '私は最後まで話を聞いた。'),
])
def test_no_unattributed_speech_or_reassignment_of_prior_decisions(memo, action):
    assert not completed_reply(memo, action)
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        assert not choose(memo, action, tier=tier, categories=('人間関係',))[2]


BINDING_BOOKS = (
    ('後輩から製本の作業について相談を受けたとき、ご自身が黙って話を聞いたのはどうしてですか？',
     '後輩は話を聞いてほしいのかなと思ったからです。'),
    ('製本の作業について相談を受けたとき、「話を聞いてほしいのかな」と思ったのは、後輩のどんな言葉や様子からですか？',
     '解決策を一度も尋ねてこなかったからです。'),
    ('製本の作業について相談を受けたとき、後輩が何を求めているかを考えたのは、どうしてですか？',
     '本人が自分で決める余地を残したかったからです。'),
)
CLEANING = (
    ('お姉さんから倉庫の掃除について相談を受けたとき、ご自身が助言を控えたのはどうしてですか？',
     '姉は話を聞いてほしいと思ったからです。'),
    ('倉庫の掃除について相談を受けたとき、「話を聞いてほしい」とお姉さんが話したのですか、それともご自身がそう受け取ったのですか？',
     '私がそう受け取りました。'),
    ('倉庫の掃除について相談を受けたとき、お姉さんのどんな言葉や様子から、「話を聞いてほしい」と受け取ったのですか？',
     '姉が解決策を一度も尋ねてこなかったからです。'),
)


@pytest.mark.parametrize('tier,count,finish', [
    ('free', 0, 'complete'), ('plus', 1, 'skip'), ('plus', 1, 'answer'),
    ('premium', 1, 'stop'), ('premium', 2, 'skip'), ('premium', 2, 'stop'),
    ('premium', 3, 'skip'), ('premium', 3, 'answer'),
])
@pytest.mark.parametrize('index,rounds', [(1, BINDING_BOOKS), (2, CLEANING)])
def test_rewording_and_late_speakers_survive_readback(natural_questions, qdb, monkeypatch, tier,
                                                    count, finish, index, rounds):
    scene = REWORDING_AND_REVISION[index]
    text = play(natural_questions, qdb, monkeypatch, tier, scene, rounds[:count], finish)
    answered = count - int(finish == 'skip')
    assert ('話を聞いてほしい' in text) == (answered >= 1)
    if index == 1:
        assert '後輩は「のりが足りない」と言い、「のりが少ない」と言い換えたあと、もう一度「のりが足りない」' in text
        assert ('後輩が解決策を一度も尋ねてこなかった' in text) == (answered >= 2)
        assert ('本人が自分で決める余地を残したかった' in text) == (answered == 3)
    else:
        assert 'お姉さんは「棚が重い」、お兄さんは「ほこりが気になる」' in text
        assert 'お兄さんのときは、本人に決めてほしかったので、提案を控えた' in text
        assert ('受け取った' in text) == (answered >= 2)
        assert ('お姉さんが解決策を一度も尋ねてこなかった' in text) == (answered == 3)


@pytest.mark.parametrize('tier,count,finish', [
    ('free', 0, 'complete'), ('plus', 1, 'skip'), ('plus', 1, 'answer'), ('premium', 1, 'answer'),
])
@pytest.mark.parametrize('index,prompt,reason,expected', [
    (0, '会報の編集について、最終的に引き受けることにしたのはどうしてですか？',
     '原稿を読む時間が取れるようになった', '会計を断ることにしたのですね。会報の編集については、判断を2回見直し'),
    (3, 'ご友人から野菜の販売について相談を受けたとき、ご自身が提案を控えたのはどうしてですか？',
     '本人の考えを大切にしたかった', 'ご友人は「値段が高い」'),
    (21, '出店の準備について、最終的に断ることにしたのはどうしてですか？',
     '機材が足りなかった', '売店の当番を引き受けることにしたのは、予定が空いたからなのですね。出店の準備については、判断を2回見直し'),
    (23, '報告会について、最終的に参加することにしたのはどうしてですか？',
     '結果を知りたかった', '記録係を引き受けることにしたのですね。報告会については、判断を2回見直し'),
])
def test_selective_revision_and_individual_attribution_replay(natural_questions, qdb, monkeypatch, tier, count,
                                                             finish, index, prompt, reason, expected):
    scene = REWORDING_AND_REVISION[index]
    rounds = [(prompt, reason + 'からです。')]
    text = play(natural_questions, qdb, monkeypatch, tier, scene, rounds[:count], finish)
    assert expected in text
    assert (reason in text) == (finish == 'answer')
    if finish == 'answer':
        verb = '提案を控えた' if index == 3 else scene[3]
        assert f'{verb}のは、{reason}から' in text


@pytest.mark.parametrize('index,sequence', [
    (16, '後輩は「赤がいい」、先輩は「黒がいい」、後輩は「白がいい」、もう一度「赤がいい」'),
    (17, 'お兄さんは「春がいい」、「夏でもいい」、もう一度「春がいい」、弟さんは「秋がいい」'),
])
def test_shared_rewording_retains_order_and_speaker(natural_questions, qdb, monkeypatch, index, sequence):
    text = play(natural_questions, qdb, monkeypatch, 'free', REWORDING_AND_REVISION[index], (), 'complete')
    assert sequence in text



@pytest.mark.parametrize('last', ['最後に姉は', '姉はもう一度', 'また姉が', '姉は再び、'])
def test_explicit_speaker_still_required_after_transition(last):
    memo = ('姉から手紙の発送について相談された。姉は「今日出したい」と言った。'
            '次に姉は「今夜までに投函したい」と言い直した。' + last + '「今日出したい」と言った。')
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        thread, plan, question = choose(memo, '私は助言を控えた。', tier=tier)
        bind(thread, plan, question)
        assert question.prompt_private == 'お姉さんから手紙の発送について相談を受けたとき、ご自身が助言を控えたのはどうしてですか？'
        for changed in ('最後に妹は', '最後に'):
            assert not choose(memo.replace(last, changed), '私は助言を控えた。', tier=tier)[2]


def test_two_decisions_following_one_consultation(natural_questions, qdb, monkeypatch):
    memo = ('私は同僚に講演会について相談した。私は受付を引き受けることにした。私は司会を断ることにした。'
            '受付の判断を訂正して、断ることにした。')
    action = '受付の判断を再訂正して、引き受けることにした。'
    prompt = '講演会について同僚に相談したあと、最終的に受付を引き受けることにしたのはどうしてですか？'
    text = play(natural_questions, qdb, monkeypatch, 'plus', (memo, action, '講演会', '受付'),
                [(prompt, '朝から会場に行けるようになったからです。')], 'answer')
    assert '司会を断ることにしたのですね。受付については、判断を2回見直した' in text
    assert '引き受けることにしたのは、朝から会場に行けるようになったから' in text


@pytest.mark.parametrize('index,date', [(1, '先週'), (3, '昨日'), (11, '今朝'), (20, '前回')])
def test_dated_quotation_preserves_time_once(index, date):
    from cocolon_meaning_experience_engine.natural_reply import _consultation_text

    memo, action, subject, person, _ = REWORDING_AND_REVISION[index]
    event, prompt, detail = completed_reply(date + '、' + memo, action)
    assert prompt.startswith(date + '、')
    turns = detail['exchange']['turns']
    for text in (_consultation_text(turns), _consultation_text(turns, 0, event + 'のは、理由があったからなのですね。')):
        assert text.startswith(f'{date}、{subject}について相談を受けたとき、{person}は「')
        assert text.count(date) == 1 and text.count(subject) == 1


INTERLEAVED = [
    ('私は受付を引き受けることにした。私は照明を断ることにした。受付の判断を訂正して、断ることにした。照明の判断を訂正して、引き受けることにした。',
     '受付の判断を再訂正して、午前中は動けたので、引き受けることにした。照明の判断を再訂正して、断ることにした。', '照明', '断ることにした', 6),
    ('先輩と後輩から鉢植えの配送について相談された。後輩は「重い」と言った。先輩も「重い」と言った。後輩は「持ち運びが大変」と言い換えた。後輩はもう一度「重い」と言った。',
     '先輩のときは本人に決めてほしかったので、提案を控えた。後輩のときは黙って話を聞いた。', '鉢植えの配送', '後輩', 7),
    ('姉と兄から玄関の修理について相談された。「鍵が固い」と言ったのは兄だった。「出入りが大変」と兄が話した。訂正。「鍵が固い」と言ったのは姉だった。',
     '姉のときは助言を控えた。兄のときは本人に決めてほしかったので、提案を控えた。', '玄関の修理', 'お姉さん', 6),
    ('友人から楽器の練習について相談された。「指が痛い」と言ったのは同僚だった。訂正。「指が痛い」と言ったのは同僚ではなく友人だった。',
     '私は提案を控えた。', '楽器の練習', 'ご友人', 5),
    ('私は受付を引き受けることにした。私は照明を断ることにした。受付の判断を訂正して、断ることにした。照明の判断を訂正して、引き受けることにした。',
     '受付の判断を再訂正して、引き受けることにした。照明の判断を再訂正して、断ることにした。', '照明', '断ることにした', 6),
    ('私は受付を引き受けることにした。私は照明を断ることにした。受付の判断を訂正して、断ることにした。照明の判断を訂正して、引き受けることにした。',
     '受付の判断を再訂正して、引き受けることにした。照明の判断を再訂正して、準備が間に合わなかったので、断ることにした。', '受付', '引き受けることにした', 5),
    ('私は受付を引き受けることにした。私は照明を断ることにした。受付の判断を訂正して、断ることにした。照明の判断を訂正して、引き受けることにした。',
     '受付の判断を再訂正して、引き受けることにした。照明の判断を再訂正して、断ることにした。体調が悪かったからです。', '受付', '引き受けることにした', 5),
    ('私は受付を引き受けることにした。私は照明を断ることにした。受付の判断を訂正して、断ることにした。照明の判断を訂正して、引き受けることにした。',
     '受付の判断を再訂正して、引き受けることにした。照明の判断を再訂正して、断ることにした。受付の判断をもう一度訂正して、断ることにした。', '受付', '断ることにした', 7),
    ('私は配信の担当を引き受けることにした。私は会場の設営を断ることにした。配信の担当の判断を訂正して、断ることにした。会場の設営の判断を訂正して、引き受けることにした。',
     '配信の担当の判断を再訂正して、引き受けることにした。会場の設営の判断を再訂正して、断ることにした。', '会場の設営', '断ることにした', 6),
    ('僕は研究会に参加すると決めた。僕は交流会に欠席することにした。研究会の判断を訂正し、参加しないことにした。交流会の判断を訂正して、出席することにした。',
     '研究会の判断を再訂正し、参加することにした。交流会の判断を再訂正して、欠席することにした。', '交流会', '欠席することにした', 6),
    ('私は添削を引き受けることにした。私は読書会に参加すると決めた。読書会の判断を訂正して、欠席することにした。添削の判断を訂正して、断ることにした。',
     '読書会の判断を再訂正して、出席することにした。添削の判断を再訂正して、引き受けることにした。', '添削', '引き受けることにした', 6),
    ('私は上司に展示会について相談した。私は受付を引き受けることにした。私は照明を断ることにした。受付の判断を訂正して、断ることにした。照明の判断を訂正して、引き受けることにした。',
     '受付の判断を再訂正して、引き受けることにした。照明の判断を再訂正して、断ることにした。', '展示会', '照明', 7),
    ('先輩と後輩から鉢植えの配送について相談された。後輩は「重い」と言った。「重い」と先輩も話した。後輩は「持ち運びが大変」と言い換えた。後輩はもう一度「重い」と言った。',
     '先輩のときは本人に決めてほしかったので、提案を控えた。後輩のときは黙って話を聞いた。', '鉢植えの配送', '後輩', 7),
    ('先輩と後輩から鉢植えの配送について相談された。後輩は「重い」と言った。後輩は「持ち運びが大変」と言い換えた。先輩も「持ち運びが大変」と言った。後輩はもう一度「重い」と言った。',
     '先輩のときは本人に決めてほしかったので、提案を控えた。後輩のときは黙って話を聞いた。', '鉢植えの配送', '後輩', 7),
    ('弟と妹から模様替えについて相談された。「狭い」と妹が話した。「狭い」と弟も言った。妹は「通りにくい」と言い直した。妹は「狭い」と言った。',
     '弟には助言を控えた。妹には提案を控えた。', '模様替え', '妹さん', 7),
    ('父と母から駐車場について相談された。父は「遠い」と言った。父は「歩くと時間がかかる」と言い換えた。母も「遠い」と言った。父は「遠い」と言った。',
     '父のときは黙って話を聞いた。母のときは本人に決めてほしかったので、提案を控えた。', '駐車場', 'お父さん', 6),
    ('姉と兄から玄関の修理について相談された。「鍵が固い」と言ったのは兄だった。「出入りが大変」と兄が話した。訂正：「鍵が固い」と話したのは姉でした。',
     '姉のときは助言を控えた。兄のときは本人に決めてほしかったので、提案を控えた。', '玄関の修理', 'お姉さん', 5),
    ('姉と兄から玄関の修理について相談された。「鍵が固い」と言ったのは兄だった。「出入りが大変」と兄が話した。訂正。最初の発言は兄ではなく姉だった。',
     '姉のときは助言を控えた。兄のときは本人に決めてほしかったので、提案を控えた。', '玄関の修理', 'お姉さん', 6),
    ('姉と兄から玄関の修理について相談された。「鍵が固い」と言ったのは兄だった。「出入りが大変」と兄が話した。「鍵が固い」と言ったのは兄ではなく姉だった。',
     '姉のときは助言を控えた。兄のときは本人に決めてほしかったので、提案を控えた。', '玄関の修理', 'お姉さん', 5),
    ('姉と兄から玄関の修理について相談された。「鍵が固い」と言ったのは兄だった。「出入りが大変」と兄が話した。訂正。一つ目の発言は姉だった。',
     '姉のときは助言を控えた。兄のときは本人に決めてほしかったので、提案を控えた。', '玄関の修理', 'お姉さん', 6),
    ('友人から楽器の練習について相談された。「指が痛い」と言ったのは同僚だった。訂正。最初の発言は友人だった。',
     '私は提案を控えた。', '楽器の練習', 'ご友人', 5),
    ('叔母から裁縫について相談された。「糸が短い」と叔父が話した。訂正して、「糸が短い」と話したのは叔母だった。',
     '私は助言を控えた。', '裁縫', '叔母', 4),
    ('姉と兄から収納の方法について相談された。「箱が重い」と言ったのは姉だった。「棚が足りない」と言ったのは姉だった。訂正。二つ目の発言は姉ではなく兄だった。',
     '姉のときは助言を控えた。兄のときは本人に決めてほしかったので、提案を控えた。', '収納の方法', 'お姉さん', 6),
    ('姉と兄から玄関の修理について相談された。「鍵が固い」と言ったのは兄だった。「鍵が固い」と兄が話した。訂正。最初の発言は兄ではなく姉だった。',
     '姉のときは助言を控えた。兄のときは本人に決めてほしかったので、提案を控えた。', '玄関の修理', 'お姉さん', 6),
    ('先輩と後輩から面接の準備について相談された。「先輩：緊張する。後輩：緊張する。先輩：落ち着かない。後輩：緊張する。」',
     '先輩のときは本人に決めてほしかったので、提案を控えた。後輩のときは黙って話を聞いた。', '面接の準備', '後輩', 8),
    ('姉と兄から玄関の修理について相談された。「鍵が固い」と言ったのは兄だった。「出入りが大変」と兄が話した。',
     '姉のときは助言を控えた。兄のときは本人に決めてほしかったので、提案を控えた。訂正。「鍵が固い」と言ったのは姉だった。', '玄関の修理', 'お姉さん', 4),
    ('友人から楽器の練習について相談された。「指が痛い」と言ったのは同僚だった。',
     '私は提案を控えた。訂正。発言者は同僚ではなく友人でした。', '楽器の練習', 'ご友人', 3),
    ('姉と兄から玄関の修理について相談された。「鍵が固い」と言ったのは兄だった。「出入りが大変」と兄が話した。',
     '姉のときは助言を控えた。兄のときは本人に決めてほしかったので、提案を控えた。「鍵が固い」の発言者は兄ではなく姉だった。', '玄関の修理', 'お姉さん', 4),
    ('姉と兄から玄関の修理について相談された。「鍵が固い」と言ったのは兄だった。「出入りが大変」と兄が話した。訂正。最初の発言は兄ではなく妹だった。',
     '姉のときは助言を控えた。兄のときは本人に決めてほしかったので、提案を控えた。再訂正。最初の発言は妹ではなく姉だった。', '玄関の修理', 'お姉さん', 6),
]


@pytest.mark.parametrize('memo,action,subject,target,position', INTERLEAVED)
def test_interleaved_choice_binds_correct_evidence(memo, action, subject, target, position):
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        thread, plan, question = choose(memo, action, tier=tier, categories=('人間関係',))
        bind(thread, plan, question)
        assert subject in question.prompt_private and target in question.prompt_private
        assert question.prompt_private.count('？') == 1 and '：' not in question.prompt_private
        selected, = [n for n in plan.nuclei if n.nucleus_id in question.decision.affected_meaning_refs]
        assert selected.source_span_ids == (f's{position}',)
        resolver = thread.resolver()
        assert question.decision.supporting_evidence_refs == tuple(
            resolver.qualified_ref(sid).evidence.evidence_id for sid in resolver.span_ids
            if resolver.resolve(sid).source_field in ('memo', 'memo_action'))
        with pytest.raises(ValueError, match='emlis_question_noncanonical'):
            bind(thread, plan, replace(question, prompt_private=question.prompt_private.replace(subject, '別の件')))


@pytest.mark.parametrize('memo,action', [
    (INTERLEAVED[0][0], '受付の判断を再訂正して、予定が空いたので引き受けることにした。照明の判断を再訂正して、時間が足りなかったので断ることにした。'),
    (INTERLEAVED[0][0], '判断を再訂正して、引き受けることにした。照明の判断を再訂正して、断ることにした。'),
    (INTERLEAVED[0][0], '受付の判断を再訂正して、引き受けることにした。音響の判断を再訂正して、断ることにした。'),
    (INTERLEAVED[0][0], '受付の判断を再訂正して、引き受けることにした。先輩は照明の判断を再訂正して、断ることにした。'),
    (INTERLEAVED[0][0], '受付の判断を再訂正して、引き受けることにした。照明の判断を再訂正して、欠席することにした。'),
    (INTERLEAVED[0][0], '受付の判断を再訂正して、引き受けることにした。照明の判断を再訂正して、引き受けることにした。'),
    (INTERLEAVED[0][0], '受付の判断を再訂正して、引き受けることにした。照明の判断を再訂正して、引き受けるか迷った。'),
    (INTERLEAVED[0][0], '受付の判断を再訂正して、引き受けることにした。照明の判断を再訂正して、断ることにしたらしい。'),
    ('私は受付を引き受けることにした。私は照明を断ることにした。受付の判断を訂正して、断ることにした。照明の判断を再訂正して、引き受けることにした。', '受付の判断を再訂正して、引き受けることにした。照明の判断を再訂正して、断ることにした。'),
    (INTERLEAVED[0][0], '受付の判断を再訂正して、引き受けることにした。照明の判断を再訂正して、断ることにした。もう一度判断を訂正した。'),
    (INTERLEAVED[0][0], '受付の判断を再訂正して、引き受けることにした。照明の判断を再訂正して、断ることにした。受付の判断を訂正して、日時を変えた。'),
    (INTERLEAVED[0][0], '受付の判断を再訂正して、機材が使えたので引き受けることにした。照明の判断を再訂正して、断ることにした。席が足りなかったからです。'),
    ('先輩と後輩から鉢植えの配送について相談された。後輩は「重い」と言った。妹も「重い」と言った。後輩は「持ち運びが大変」と言い換えた。後輩はもう一度「重い」と言った。', '先輩のときは本人に決めてほしかったので、提案を控えた。後輩のときは黙って話を聞いた。'),
    ('先輩と後輩から鉢植えの配送について相談された。後輩は「重い」と言った。「重い」と言った。後輩は「持ち運びが大変」と言い換えた。後輩はもう一度「重い」と言った。', '先輩のときは本人に決めてほしかったので、提案を控えた。後輩のときは黙って話を聞いた。'),
    ('先輩と後輩から鉢植えの配送について相談された。後輩は「重い」と言った。先輩も「違うよ」と言った。後輩は「持ち運びが大変」と言い換えた。後輩はもう一度「重い」と言った。', '先輩のときは本人に決めてほしかったので、提案を控えた。後輩のときは黙って話を聞いた。'),
    ('先輩と後輩から鉢植えの配送について相談された。後輩も「重い」と言った。先輩も「重い」と言った。後輩は「持ち運びが大変」と言い換えた。後輩はもう一度「重い」と言った。', '先輩のときは本人に決めてほしかったので、提案を控えた。後輩のときは黙って話を聞いた。'),
    ('先輩と後輩から鉢植えの配送について相談された。後輩は「重い」と言った。先輩も「重い」と言った。後輩は「ただ話を聞いてほしい」と言い換えた。後輩はもう一度「重い」と言った。', '先輩のときは本人に決めてほしかったので、提案を控えた。後輩のときは黙って話を聞いた。'),
    (INTERLEAVED[1][0], '先輩のときは本人に決めてほしかったので、提案を控えた。後輩のときは意見を押しつけたくなかったので、黙って話を聞いた。'),
    ('姉と兄から玄関の修理について相談された。「鍵が固い」と言ったのは兄だった。「出入りが大変」と兄が話した。訂正。「取っ手が固い」と言ったのは姉だった。', '姉のときは助言を控えた。兄のときは本人に決めてほしかったので、提案を控えた。'),
    ('姉と兄から玄関の修理について相談された。「鍵が固い」と言ったのは兄だった。「出入りが大変」と兄が話した。訂正。「鍵が固い」と言ったのは妹だった。', '姉のときは助言を控えた。兄のときは本人に決めてほしかったので、提案を控えた。'),
    ('姉と兄から玄関の修理について相談された。「鍵が固い」と言ったのは兄だった。「出入りが大変」と兄が話した。訂正。「鍵が固い」と言ったのは姉かもしれない。', '姉のときは助言を控えた。兄のときは本人に決めてほしかったので、提案を控えた。'),
    ('姉と兄から玄関の修理について相談された。「鍵が固い」と言ったのは兄だった。「出入りが大変」と兄が話した。訂正。「鍵が固い」と言ったのは姉ではなかった。', '姉のときは助言を控えた。兄のときは本人に決めてほしかったので、提案を控えた。'),
    ('姉と兄から玄関の修理について相談された。「鍵が固い」と言ったのは兄だった。「出入りが大変」と兄が話した。訂正。「鍵が固い」と言ったのは私だった。', '姉のときは助言を控えた。兄のときは本人に決めてほしかったので、提案を控えた。'),
    ('姉と兄から玄関の修理について相談された。「鍵が固い」と言ったのは兄だった。「出入りが大変」と兄が話した。訂正。「鍵が固い」と言ったのは母ではなく姉だった。', '姉のときは助言を控えた。兄のときは本人に決めてほしかったので、提案を控えた。'),
    ('姉と兄から玄関の修理について相談された。「鍵が固い」と言ったのは兄だった。「出入りが大変」と兄が話した。訂正。三つ目の発言は姉だった。', '姉のときは助言を控えた。兄のときは本人に決めてほしかったので、提案を控えた。'),
    ('姉と兄から玄関の修理について相談された。「鍵が固い」と言ったのは兄だった。「出入りが大変」と兄が話した。訂正。最初の発言は妹ではなく姉だった。', '姉のときは助言を控えた。兄のときは本人に決めてほしかったので、提案を控えた。'),
    ('姉と兄から玄関の修理について相談された。「鍵が固い」と言ったのは兄だった。「出入りが大変」と兄が話した。訂正。発言者は姉だった。', '姉のときは助言を控えた。兄のときは本人に決めてほしかったので、提案を控えた。'),
    ('姉と兄から玄関の修理について相談された。「鍵が固い」と言ったのは兄だった。「鍵が固い」と兄が話した。訂正。「鍵が固い」と言ったのは姉だった。', '姉のときは助言を控えた。兄のときは本人に決めてほしかったので、提案を控えた。'),
    ('姉と兄から玄関の修理について相談された。「聞いてほしい」と言ったのは兄だった。「出入りが大変」と兄が話した。訂正。「聞いてほしい」と言ったのは姉だった。', '姉のときは助言を控えた。兄のときは本人に決めてほしかったので、提案を控えた。'),
    (INTERLEAVED[2][0], '姉のときは本人に決めてほしかったので、助言を控えた。兄のときは本人に決めてほしかったので、提案を控えた。'),
    ('友人から楽器の練習について相談された。「指が痛い」と言ったのは同僚だった。訂正。「指が痛い」と話したのは姉だった。', '私は提案を控えた。'),
    ('友人から楽器の練習について相談された。「指が痛い」と言ったのは同僚だった。訂正。「指が痛い」と話したのは友人だったと思う。', '私は提案を控えた。'),
    ('友人から楽器の練習について相談された。「指が痛い」と言ったのは同僚だった。訂正。「指が痛い」と話したのは友人だった。', '同僚は提案を控えた。'),
    ('友人から楽器の練習について相談された。「指が痛い」と言ったのは同僚だった。訂正。「指が痛い」と話したのは友人だった。', '私は本人の考えを大切にしたかったので、提案を控えた。'),
    (INTERLEAVED[25][0], '姉のときは助言を控えた。兄のときは本人に決めてほしかったので、提案を控えた。訂正。発言者は姉だった。'),
    (INTERLEAVED[25][0], '姉のときは助言を控えた。兄のときは本人に決めてほしかったので、提案を控えた。訂正。最初の発言は姉だった気がする。'),
    (INTERLEAVED[25][0], '姉のときは助言を控えた。兄のときは本人に決めてほしかったので、提案を控えた。訂正。最初の発言は母ではなく姉だった。'),
    (INTERLEAVED[25][0], '姉のときは助言を控えた。兄のときは本人に決めてほしかったので、提案を控えた。訂正。最初の発言は姉だった。再訂正。最初の発言は兄ではなく姉だった。'),
    (INTERLEAVED[26][0], '私は提案を控えた。訂正。発言者は友人かもしれない。'),
    (INTERLEAVED[0][0], '受付の判断を再訂正して、引き受けることにした。照明の判断を再訂正して、断ることにした。受付の準備が間に合ったからです。'),
    (INTERLEAVED[0][0], '受付の判断を再訂正して、引き受けることにした。照明の判断を再訂正して、断ることにした。姉が助けてくれたからです。'),
])
def test_interleaved_ambiguous_or_explained(memo, action):
    assert not completed_reply(memo, action)
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        assert not choose(memo, action, tier=tier, categories=('人間関係',))[2]


PLANT_DELIVERY = (
    ('後輩から鉢植えの配送について相談を受けたとき、ご自身が黙って話を聞いたのはどうしてですか？',
     '後輩は話を聞いてほしいのかなと思ったからです。'),
    ('鉢植えの配送について相談を受けたとき、「話を聞いてほしいのかな」と思ったのは、後輩のどんな言葉や様子からですか？',
     '解決策を一度も尋ねてこなかったからです。'),
    ('鉢植えの配送について相談を受けたとき、後輩が何を求めているかを考えたのは、どうしてですか？',
     '本人が自分で決める余地を残したかったからです。'),
)
ENTRANCE_REPAIR = (
    ('お姉さんから玄関の修理について相談を受けたとき、ご自身が助言を控えたのはどうしてですか？',
     '姉は話を聞いてほしいと思ったからです。'),
    ('玄関の修理について相談を受けたとき、「話を聞いてほしい」とお姉さんが話したのですか、それともご自身がそう受け取ったのですか？',
     '私がそう受け取りました。'),
    ('玄関の修理について相談を受けたとき、お姉さんのどんな言葉や様子から、「話を聞いてほしい」と受け取ったのですか？',
     '姉が解決策を一度も尋ねてこなかったからです。'),
)


@pytest.mark.parametrize('tier,count,finish', [
    ('free', 0, 'complete'), ('plus', 1, 'skip'), ('plus', 1, 'answer'),
    ('premium', 1, 'stop'), ('premium', 2, 'skip'), ('premium', 2, 'stop'),
    ('premium', 3, 'skip'), ('premium', 3, 'answer'),
])
@pytest.mark.parametrize('index,rounds', [(1, PLANT_DELIVERY), (2, ENTRANCE_REPAIR), (25, ENTRANCE_REPAIR)])
def test_interleaved_speakers_survive_readback(natural_questions, qdb, monkeypatch, tier,
                                              count, finish, index, rounds):
    scene = INTERLEAVED[index]
    text = play(natural_questions, qdb, monkeypatch, tier, scene, rounds[:count], finish)
    answered = count - int(finish == 'skip')
    assert ('話を聞いてほしい' in text) == (answered >= 1)
    if index == 1:
        assert '後輩は「重い」と言い、先輩も「重い」と言い、後輩は「持ち運びが大変」と言い換え、もう一度「重い」' in text
        assert ('後輩が解決策を一度も尋ねてこなかった' in text) == (answered >= 2)
        assert ('本人が自分で決める余地を残したかった' in text) == (answered == 3)
    else:
        assert 'お姉さんは「鍵が固い」、お兄さんは「出入りが大変」' in text
        assert 'お兄さんのときは、本人に決めてほしかったので、提案を控えた' in text
        assert ('受け取った' in text) == (answered >= 2)
        assert ('お姉さんが解決策を一度も尋ねてこなかった' in text) == (answered == 3)


@pytest.mark.parametrize('tier,count,finish', [
    ('free', 0, 'complete'), ('plus', 1, 'skip'), ('plus', 1, 'answer'), ('premium', 1, 'answer'),
])
@pytest.mark.parametrize('index,prompt,reason,expected', [
    (0, '照明について、最終的に断ることにしたのはどうしてですか？',
     '夜の調整に立ち会えなかった', '午前中は動けたので、受付を引き受けることにした'),
    (3, 'ご友人から楽器の練習について相談を受けたとき、ご自身が提案を控えたのはどうしてですか？',
     '意見を押しつけたくなかった', 'ご友人は「指が痛い」'),
    (5, '受付について、最終的に引き受けることにしたのはどうしてですか？',
     '午前中なら動けた', '準備が間に合わなかったので、照明を断ることにした'),
    (6, '受付について、最終的に引き受けることにしたのはどうしてですか？',
     '午前中なら動けた', '体調が悪かったので、照明を断ることにした'),
])
def test_interleaved_choice_and_speaker_replay(natural_questions, qdb, monkeypatch, tier, count,
                                              finish, index, prompt, reason, expected):
    scene = INTERLEAVED[index]
    rounds = [(prompt, reason + 'からです。')]
    text = play(natural_questions, qdb, monkeypatch, tier, scene, rounds[:count], finish)
    assert expected in text
    assert (reason in text) == (finish == 'answer')
    if finish == 'answer':
        verb = '提案を控えた' if index == 3 else scene[3]
        assert f'{verb}のは、{reason}から' in text


@pytest.mark.parametrize('index,sequence', [
    (13, '後輩は「重い」と言い、「持ち運びが大変」と言い換え、先輩も「持ち運びが大変」と言い、後輩はもう一度「重い」'),
    (24, '先輩は「緊張する」と言い、後輩も「緊張する」と言い、先輩は「落ち着かない」と言い、後輩は「緊張する」'),
])
def test_interleaved_speaker_order(natural_questions, qdb, monkeypatch, index, sequence):
    text = play(natural_questions, qdb, monkeypatch, 'free', INTERLEAVED[index], (), 'complete')
    assert sequence in text


def test_interleaved_reasons_do_not_follow_a_retracted_choice():
    from cocolon_meaning_experience_engine.natural_reply import _revised_choice_text

    memo, action = INTERLEAVED[4][:2]
    memo = memo.replace('私は受付', '私は予定が空いたので、受付').replace(
        '照明の判断を訂正して、', '照明の判断を訂正して、人手が足りなかったので、')
    _, prompt, detail = completed_reply(memo, action)
    assert prompt == '照明について、最終的に断ることにしたのはどうしてですか？'
    answer = '受付は午前中なら動けたからです。'
    text = _revised_choice_text(detail, {'memo': memo, 'memo_action': action}, (answer,))
    assert '予定が空いた' not in text and '人手が足りなかった' not in text
    assert '照明を断ることにしたのですね。「受付は午前中なら動けたからです」' in text


def test_interleaved_unequal_revision_counts():
    from cocolon_meaning_experience_engine.natural_reply import _revised_choice_text

    memo, action = INTERLEAVED[7][:2]
    _, prompt, detail = completed_reply(memo, action)
    assert prompt.startswith('受付について、')
    text = _revised_choice_text(detail, {'memo': memo, 'memo_action': action}, ('まだ分かりません。',))
    assert text.startswith('照明の判断は2回、受付の判断は3回見直したのですね。')
    assert '受付を断ることにした理由は、今は分からないのですね。' in text


STATION = ('父と母から駅の工事について相談された。「また工事が始まる」と言ったのは父だった。父は「通れない」と言った。',
           '母には助言を控えた。父には自分で決めてほしかったので、提案を控えた。')
CREDIT = '訂正。「また工事が始まる」と言ったのは父ではなく母だった。'
MEETING = ('弟と妹から集合場所について相談された。弟は「また公園がいい」と言った。妹も「また公園がいい」と言った。'
           '弟は「池のそばがいい」と言い換えた。弟は再び「また公園がいい」と言った。',
           '妹には本人に決めてほしかったので、提案を控えた。弟には黙って話を聞いた。')
SLIPS = ('同僚から伝票の整理について相談された。同僚は「また遅れそう」と言った。同僚は「間に合わないかも」と言い直した。',
         '私は最後まで話を聞いた。')
CEREMONY = ('私は式典の司会を引き受けることにした。私は会場の案内を断ることにした。',
            '式典の司会の判断を訂正して、断ることにした。会場の案内の判断を訂正して、引き受けることにした。')


@pytest.mark.parametrize('memo,action,speaker,quoted,position', [
    (*MEETING, '弟さん', 'また公園がいい', 7),
    (STATION[0] + CREDIT, STATION[1], 'お母さん', 'また工事が始まる', 6),
    (STATION[0], STATION[1] + CREDIT, 'お母さん', 'また工事が始まる', 4),
    ('友人から卒業旅行について相談された。「もう一度行きたい」と言ったのは姉だった。訂正。「もう一度行きたい」と言ったのは友人だった。',
     '私は助言を控えた。', 'ご友人', 'もう一度行きたい', 5),
    ('先輩から浴衣の着付けについて相談された。「最後に帯を結ぶ」と先輩が言った。', '私は黙って話を聞いた。', '先輩', '最後に帯を結ぶ', 3),
    ('姉から披露宴について相談された。「再び会いたい」と姉が言った。「来年も会いたい」と姉が言い換えた。',
     '私は黙って話を聞いた。', 'お姉さん', '再び会いたい', 4),
    (*SLIPS, '同僚', 'また遅れそう', 4),
    (SLIPS[0].replace('言い直した', '言い換えました'), SLIPS[1], '同僚', 'また遅れそう', 4),
])
def test_sequence_words_in_quotes_survive_speaker_updates(memo, action, speaker, quoted, position):
    from cocolon_meaning_experience_engine.natural_reply import _consultation_text

    _, prompt, detail = completed_reply(memo, action)
    assert prompt.startswith(speaker + 'から')
    text = _consultation_text(detail['exchange']['turns'])
    assert f'{speaker}は「{quoted}」' in text
    assert text.count(f'「{quoted}」') == (3 if quoted == 'また公園がいい' else 1)
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        thread, plan, question = choose(memo, action, tier=tier, categories=('人間関係',))
        bind(thread, plan, question)
        assert question.prompt_private == prompt
        selected, = [n for n in plan.nuclei if n.nucleus_id in question.decision.affected_meaning_refs]
        assert selected.source_span_ids == (f's{position}',)


@pytest.mark.parametrize('memo,action', [
    (STATION[0] + CREDIT.replace('また工事', '工事'), STATION[1]),
    (MEETING[0].replace('妹も「また公園がいい」', '妹も「公園がいい」'), MEETING[1]),
    (SLIPS[0].replace('同僚は「間に', '「間に'), SLIPS[1]),
    (SLIPS[0].replace('同僚は「間に', '上司は「間に'), SLIPS[1]),
    (SLIPS[0].replace('間に合わないかも', 'もう一度話を聞いてほしい'), SLIPS[1]),
    (SLIPS[0], '私は相手の考えを大切にしたかったので、最後まで話を聞いた。'),
    (CEREMONY[0], CEREMONY[1].replace('断る', '時間が足りなかったので、断る') + '手が空いたからです。'),
    (CEREMONY[0], CEREMONY[1] + '式典の司会は難しかったからです。'),
])
def test_no_new_questions_from_partial_quote_matches_or_explained_choices(memo, action):
    assert not completed_reply(memo, action)
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        assert not choose(memo, action, tier=tier, categories=('人間関係',))[2]


@pytest.mark.parametrize('tier,count,finish', [
    ('free', 0, 'complete'), ('plus', 1, 'answer'), ('premium', 1, 'stop'),
    ('premium', 2, 'skip'), ('premium', 2, 'stop'), ('premium', 3, 'skip'), ('premium', 3, 'answer'),
])
def test_last_correction_bound_before_first_question(natural_questions, qdb, monkeypatch, tier, count, finish):
    scene = (STATION[0], STATION[1] + CREDIT, '駅の工事', 'お母さん')
    rounds = [('お母さんから駅の工事について相談を受けたとき、ご自身が助言を控えたのはどうしてですか？',
               '母は話を聞いてほしいと思ったからです。'),
              ('駅の工事について相談を受けたとき、「話を聞いてほしい」とお母さんが話したのですか、それともご自身がそう受け取ったのですか？',
               '私がそう受け取りました。'),
              ('駅の工事について相談を受けたとき、お母さんのどんな言葉や様子から、「話を聞いてほしい」と受け取ったのですか？',
               '母が解決策を一度も尋ねてこなかったからです。')]
    text = play(natural_questions, qdb, monkeypatch, tier, scene, rounds[:count], finish)
    assert 'お母さんは「また工事が始まる」、お父さんは「通れない」' in text
    assert ('お母さんが解決策を一度も尋ねてこなかった' in text) == (count == 3 and finish == 'answer')


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_two_decisions_once_each_with_one_open_reason(natural_questions, qdb, monkeypatch, tier):
    scene = (CEREMONY[0], CEREMONY[1] + '手が空いたからです。', '式典の司会', '会場の案内')
    rounds = [('式典の司会について、最終的に断ることにしたのはどうしてですか？', '練習の時間がなかったからです。')]
    text = play(natural_questions, qdb, monkeypatch, tier, scene, [] if tier == 'free' else rounds,
                'complete' if tier == 'free' else 'answer')
    assert '手が空いたので、会場の案内を引き受けることにした' in text
    assert ('式典の司会を断ることにしたのは、練習の時間がなかったから' in text) == (tier != 'free')


@pytest.mark.parametrize('memo,action,expected', [
    (REWORDING_AND_REVISION[0][0], '私は会計の判断を訂正して、引き受けることにした。',
     '会計について、最終的に引き受けることにしたのはどうしてですか？'),
    (*CEREMONY, '会場の案内について、最終的に引き受けることにしたのはどうしてですか？'),
])
def test_each_named_choice_can_be_corrected_once(memo, action, expected):
    # Formerly rejected as a change of topic. The second correction names
    # its own target. Only a second correction *of that target* needs 再.
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        thread, plan, question = choose(memo, action, tier=tier, categories=('人間関係',))
        bind(thread, plan, question)
        assert question.prompt_private == expected
        selected, = [n for n in plan.nuclei if n.nucleus_id in question.decision.affected_meaning_refs]
        assert selected.source_span_ids == ('s4',)
        assert len(question.decision.supporting_evidence_refs) == 4


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_two_revisions_keep_the_answer_on_accounting(natural_questions, qdb, monkeypatch, tier):
    scene = (REWORDING_AND_REVISION[0][0], '私は会計の判断を訂正して、引き受けることにした。', '会報の編集', '会計')
    rounds = [('会計について、最終的に引き受けることにしたのはどうしてですか？', '帳簿のつけ方を教えてもらえたからです。')]
    text = play(natural_questions, qdb, monkeypatch, tier, scene, [] if tier == 'free' else rounds,
                'complete' if tier == 'free' else 'answer')
    assert '会報の編集を断ることにしたと伺いました。' in text
    assert ('会計を引き受けることにしたのは、帳簿のつけ方を教えてもらえたから' in text) == (tier != 'free')
    assert '会報の編集を引き受ける' not in text and '会計を断る' not in text


@pytest.mark.parametrize('particle', ['を', 'に'])
@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_absence_wording_and_reason(natural_questions, qdb, monkeypatch, tier, particle):
    memo, action = INTERLEAVED[9][:2]
    scene = (memo.replace('に欠席', particle + '欠席'), action, '研究会', '交流会')
    rounds = [('交流会について、最終的に欠席することにしたのはどうしてですか？', '帰りの電車に間に合わなかったからです。')]
    text = play(natural_questions, qdb, monkeypatch, tier, scene, [] if tier == 'free' else rounds,
                'complete' if tier == 'free' else 'answer')
    assert '研究会に参加することにした' in text and '交流会を欠席することにした' in text
    assert ('交流会を欠席することにしたのは、帰りの電車に間に合わなかったから' in text) == (tier != 'free')
