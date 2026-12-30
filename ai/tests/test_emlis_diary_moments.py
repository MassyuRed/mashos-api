"""Distinguish a writer's reaction from a proposal or an unfulfilled wish."""
from dataclasses import replace
import json

import pytest

from cocolon_meaning_experience_engine.diary_moments import receive
from test_emlis_diary_dialogue import entry
from test_emlis_diary_scene import emotions


def story(text, *feelings, event='「見つかった？」と聞かれた。'):
    return emotions(entry(text, event), *feelings)


REPORT = '「見つかった？」と聞かれたんですね。'


@pytest.mark.parametrize('memo', [
    '何も言わなければよかった。今はとても不安だ。',
    '言葉にしたらよかった。今はとても不安だ。',
    '楽しかったのは娘だけ。今はとても不安だ。',
    '喜んだのは姉の方。今はとても不安だ。',
    '監督が喜んだ。今はとても不安だ。',
    'コーチはうれしかった。今はとても不安だ。',
    '母も嬉しかった。今はとても不安だ。',
    '最初は不安だった。今は嬉しいとは思えずじまい。',
    '最初は不安だった。今はうれしくなれるかな。',
    '最初は不安だった。今は楽しくはない。',
    '最初は不安だった。今は喜んだふりをしている。',
    '最初は不安だった。今は嬉しいと聞いた。',
    '最初は不安だった。今は嬉しいそうだ。',
    '最初は不安だった。今は姉が喜んだ。',
    '最初は不安だった。今はうれしくなりたい。',
    '最初は不安だった。今は喜んだと人づてに聞いた。',
    '最初は不安だった。今は嬉しい。と姉が言った。',
    '最初は不安だった。話は変わるけど今は嬉しい。',
    '最初は不安だった。昨日は嬉しかった。',
])
def test_does_not_confirm_others_regrets_hopes_or_reports(memo):
    assert receive(story(memo, '不安', '喜び'), REPORT) is None


def test_change_is_not_a_new_question_or_a_new_fact():
    request = story('また遅れたかと、少し腹が立った。友人が私の財布を探してくれたと知り、とてもうれしかった。', '喜び', '怒り')
    text = receive(request, REPORT)
    assert text and '財布を探してくれた' in text and '少し腹が立った' in text and 'とてもうれしかった' in text
    assert '見つかった' not in text
    for extra in ('なぜですか？', 'どんなお気持ちでしたか。', '「今は？」と感じますか。', '聞かせてください。'):
        assert receive(request, REPORT + extra) is None
    assert receive(replace(request, eius_reread=True), REPORT) is None
    source = json.loads(request.material_json)
    for key in ('current_answers', 'past_user_records', 'prior_answers', 'watashi_map_reception', 'interpretation_corrections'):
        assert receive(replace(request, material_json=json.dumps({**source, key: [{}]})), REPORT) is None
    source['current']['memo'] += 'それは違った。'
    assert receive(replace(request, material_json=json.dumps(source)), REPORT) is None


def test_a_rephrased_suggestion_is_discarded_and_authors_action_retained():
    request = story('何日もかけて磨いたのにと、がっかりした。翌朝、傷跡に沿って白い花を描いたら、胸が弾んだ。', '悲しみ', '喜び',
                    event='先生に「その傷跡、絵にしてみる？」と提案された。')
    draft = '「傷跡を絵にしてみる？」と提案されたのですね。'
    text = receive(request, draft)
    assert text and '白い花' in text and '胸が弾んだ' in text and '？' not in text
    assert receive(request, draft.replace('傷跡', '板目')) is None
    assert receive(request, draft + 'どうしましたか？') is None


@pytest.mark.parametrize('ask', ['誘って', '声をかけて', '声かけて'])
def test_an_invitation_and_availability_are_different(ask):
    question = ask + 'くれてもよくない？'
    memo = question + '　仕事で参加できなかったけど。'
    request = story(memo, '怒り', event='打ち上げに集まった写真を見た。')
    draft = '「' + question + '」と思ったんですね。'
    text = receive(request, draft)
    assert text and '仕事で参加できなかった' in text and '別' in text and '？' not in text
    assert '仲間外れ' not in text and '仕事に' not in text
    assert receive(request, draft + '嫌でしたか？') is None
    assert receive(request, draft.replace(ask, '教えて')) is None
    assert receive(story('「' + memo + '」と友達が言った。', '怒り', event='打ち上げの写真を見た。'), draft) is None


def test_a_previous_experience_is_the_writers():
    memo = '見つけたとき二人で「やった！」と言って笑った。私も以前同じ棚に忘れたことがある。'
    draft = '「やった！」と笑ったのですね。私も同じ経験があります。'
    result = receive(story(memo, '喜び', event='鍵を探した。'), draft, bare=True)
    assert result and '同じ棚に忘れた' in result and '私も' not in result
    assert not receive(story(memo, '喜び', event='鍵を探した。'), draft.replace('私も', 'お二人も'), bare=True)


def test_elapsed_time_is_not_a_cause():
    memo = 'もう三ヶ月経ったのに。今日はつらい。'
    request = story(memo, '悲しみ', event='古い絵はがきを片付けた。')
    result = receive(request, '絵はがきを片付けた悲しみが伝わります。', bare=True)
    assert result and '三ヶ月' in result and '今日はつらい' in result and '絵はがき' not in result


def test_an_invitation_is_not_an_acceptance_or_a_completed_plan():
    req = story('再来週までに苦手な曲、練習する。またわくわくしてる。', '喜び',
                event='隣の席の人に「もう一度弾きませんか？」と誘ったら、次の機会にと返された。')
    report = '「もう一度弾きませんか？」と誘われて、約束をしたんですね。'
    text = receive(req, report)
    assert text and '練習する' in text and '約束' not in text and '誘われ' not in text
    assert not receive(req, report + '何を弾きますか？')


@pytest.mark.parametrize('extra', ['', '「何人で行く？」と聞きました。', 'どうしますか？'])
def test_a_tentative_wish_and_a_reply_still_pending(extra):
    req = story('そこまで考えてなかった　でも少し歌いたいかも。ほかの人の返信が気になる。',
                '喜び', '不安', event='みんなに「来月一度会わない？」と送った。友人から「合唱する？」と返信。')
    text = receive(req, '「来月会わない？」と送って「合唱する？」という返事だったのですね。' + extra)
    if extra:
        assert not text
    else:
        assert text and '歌いたいかも' in text and 'ほかの人の返信' in text and '？' not in text


def test_doing_something_after_the_result_cannot_raise_the_recorded_score():
    req = story('あと４点！悔しくて帰宅してから解き直した。家なら解けるのに。', '怒り', '不安', event='試験は前回の４０点から５２点になった。')
    draft = '家で解き直したことが点数を伸ばす原動力になったんですね。'
    result = receive(req, draft, bare=True)
    assert result and 'あと４点' in result and '家なら解けるのに' in result
    assert '原動力' not in result and '上がった' not in result
    assert receive(req, '悔しかったですね。', bare=True) is None


def test_fixing_one_error_does_not_establish_relief_about_others():
    req = story('眠りたいのに他にもミスがありそうで眠れない。', '不安', event='日付が違ったので電話した。担当の人が直してくれた。')
    result = receive(req, '日付を直してもらって安心しましたね。', bare=True)
    assert result and '安心' not in result and 'ミスがありそうで眠れない' in result


def test_the_assistant_must_not_complete_a_request_the_writer_hopes_to_make():
    req = story('写真の色が出てなかった…今度こそ青みを残したい。', '不安', event='「前と同じでいいですか？」と聞かれた。')
    for draft, bare in [('「前と同じでいいですか？」と確認されたんですね。', False),
                        ('希望どおりに仕上げてもらえたんですね。', True)]:
        result = receive(req, draft, bare=bare)
        assert result and '青みを残したい' in result and 'もらえた' not in result
    assert not receive(req, '「前と同じでいいですか？」と確認されました。どうしますか？')


def test_one_question_and_offer_in_a_single_turn():
    req = story('時間さえあればなあ。せめて一度、試してみたかった。', '悲しみ',
                event='店員が「帰りは何時？　取っておこうか」と言った。')
    assert not receive(req, '「帰りは何時？」と声をかけられました。どうでしたか？')
    assert not receive(req, '「次は何時？」と声をかけられました。')
    text = receive(req, '「帰りは何時？」と声をかけられました。')
    assert text and '試してみたかった' in text and '取って' not in text


def test_corrected_item_and_outstanding_item_are_distinct():
    req = story('金額は先に直したから大丈夫と油断してた。危なかった。', '不安',
                event='領収書に先月の住所が残っていた。直前に気づいた。')
    text = receive(req, '間違えた金額に気づいたんですね。', bare=True)
    assert text and '金額は直して' in text and '残っていたのは住所' in text
