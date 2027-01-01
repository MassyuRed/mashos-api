"""A completed action and a possible next step need separate grounds."""
from dataclasses import replace

import pytest

from cocolon_meaning_experience_engine.diary_attribution import review
from test_emlis_diary_attribution import _request


@pytest.mark.parametrize('level', ['weak', 'medium', 'strong'])
@pytest.mark.parametrize('reaction,event,mood,opening,wrong', [
    ('三時間かかったけど、自分で机を直せてすごく嬉しい。', '明日からやっとまた使えそう。',
     '喜び', '自分で机を直せてすごく嬉しい', '明日から机が使えるようになるのが楽しみですね。'),
    ('時間がかかったけど、最後まで弾けて本当にうれしい。', '来週は舞台に出られそう。',
     '喜び', '最後まで弾けて本当にうれしい', '来週、舞台に出られる喜びが伝わってきます。'),
    ('一人で準備ができて安心した。これなら来月も参加できそう。', '当番を終えた。',
     '平穏', '準備ができて安心した', 'これならまた参加できるという確信にほっとされましたね。'),
    ('壊れたところが目立たなくなってほっとした。明日には乾きそう', '飾りを貼り直した。',
     '平穏', '目立たなくなってほっとした', '明日には乾きそうで安心されたのですね。'),
    ('いつもの倍くらい時間かかったけど、一人でタイヤ替えられてめっちゃうれしい。腕はちょっとだるい笑',
     '自転車、明日からまた乗れそう。', '喜び', '一人でタイヤを替えられた', '時間がかかった分だけ喜びも大きいのですね。'),
    ('二日かかったけれど、自分で編めてとってもうれしかった。', '手袋を渡した。',
     '喜び', '自分で編めた', '時間をかけたからこそ大きな達成感があったのですね。'),
])
def test_current_result_not_replaced_by_expectation(level, reaction, event, mood, opening, wrong):
    req = _request(reaction, event, mood, degree=level)
    reply = review(req, wrong)
    assert reply and opening in reply and '楽しみ' not in reply and 'からこそ' not in reply
    assert review(req, reply) is None
    assert review(replace(req, eius_reread=True), wrong) is None
    assert review(replace(req, recipient_display_name_call='ましゅさん'), wrong) is None
    for field in ('past_user_records', 'current_answers', 'prior_answers', 'interpretation_corrections',
                  'kokoro_comparison', 'watashi_map_reception'):
        assert review(_request(reaction, event, mood, degree=level, **{field: [{'text':'別の説明です'}]}), wrong) is None


@pytest.mark.parametrize('note,event', [
    ('予約できてうれしい。また会えるのが楽しみ。', '来週会えそう。'),
    ('選ばれてうれしい。わくわくする', '週末から練習に出られそう。'),
    ('続けられて嬉しい。', '来週の試合が楽しみ。'),
    ('続けられて嬉しい。', '来週の試合には出られそうにない。'),
    ('「続けられてうれしい」って言われた。', '来週は行けそう。'),
    ('妹が続けられてうれしい。', '来週は行けそう。'),
    ('続けられてうれしいわけじゃない。', '明日は行けそう。'),
    ('続けられてうれしい。だけど正直不安。', '明日は行けそう。'),
    ('少しだけうれしい。', '明日には戻れそう。'),
])
def test_do_not_reinterpret_qualified_or_other_peoples_accounts(note, event):
    assert review(_request(note, event), '来週も楽しみですね。') is None


def test_completed_and_possible_can_both_stay_and_supported_opening_survives():
    req = _request('道を覚えられて本当に嬉しい！', '明日からは一人で通えそう。')
    first = '道を覚えられて本当に嬉しいんですね。'
    assert review(req, first + '明日からは一人で通えそうなんですね。') is None
    assert review(req, first + '明日も楽しみですね。') == first
    assert review(req, first + '明日も楽しみですか？') is None
    assert review(req, first + 'Emlisも明日が楽しみです。') is None


def test_keep_the_declared_reason_when_removing_a_separate_prediction():
    req = _request('練習したからこそ選ばれたのがうれしい。', '今度は先頭で踊れそう。')
    first = '練習が実を結び、選ばれた喜びが伝わってきます。'
    assert review(req, first + '次は先頭で踊れるのも楽しみですね。') == first
    assert review(req, first) is None


def test_the_other_person_is_looking_forward_to_it():
    req = _request('「週末が楽しみ」って言ってたのは友達。私は予定通りに着けるか不安なほうが大きい',
                   '日帰りで出かける予定。', '不安')
    first = '友達は楽しみで、予定通りに着けるか不安な気持ちのほうが大きいんですね。'
    assert review(req, first + '週末を心待ちにしながらも、落ち着かないのかもしれません。') == first
    assert review(req, first + '友達が心待ちにしながら準備しているんですね。') is None
    assert review(req, first) is None


def test_concern_for_an_arrangement_is_not_a_reason_to_ascribe_a_motive():
    req = _request('妹はすごく楽しみにしてる。私は送迎の予定が立たなくて心配だ。', '来週は本番。', '不安')
    wrong = '妹さんを思うからこそ、楽しみな気持ちと送迎への心配があるんですね。'
    fixed = review(req, wrong)
    assert fixed and '妹さんはすごく楽しみ' in fixed and '送迎の予定が立たなくて心配' in fixed
    assert 'からこそ' not in fixed and review(req, fixed) is None


def test_a_written_reason_is_supported_but_a_prediction_can_still_be_wrong():
    req = _request('練習した分だけ上達してうれしい。', '来週の予定。')
    assert review(req, '練習した分だけ上達して、嬉しかったですね。') is None
    fixed = review(req, '来週も楽しみですね。')
    assert '練習した分だけ上達してうれしい' in fixed and '楽しみ' not in fixed


@pytest.mark.parametrize('plan', ['明日は一本織ってみる', '来週は別の色も使ってみよう', '今度は人前で弾いてみる'])
def test_planning_to_try_something_does_not_mean_excitement(plan):
    opening = '初めて自分で完成させられたのですね。すっごくうれしい気持ちが伝わります。'
    memo = '初めて自分で完成させられたことがすっごくうれしい。' + plan + '。'
    req = _request(memo, '練習した。', degree='strong')
    end = plan + 'という、次への楽しみも感じられますね。'
    assert review(req, opening + end) == opening
    assert review(req, opening) is None
    assert review(req, opening + plan + 'のですね。') is None
    assert review(req, opening.replace('すっごく', '') + end) is None
    assert review(_request(memo, '次も楽しみ。', degree='strong'), opening + end) is None
    assert review(_request(memo + 'それが楽しみ。', '練習した。', degree='strong'), opening + end) is None


def test_completed_act_keeps_ability_and_intensity():
    req = _request('初めて自分の手で糸を張れたことがすっごくうれしい。明日は試しに一本織ってみる。',
                   '織り機を借りた。', degree='strong')
    opening = '初めて自分の手で糸を張ることができたのですね。すっごくうれしい気持ちが伝わります。'
    tail = '明日は試しに一本織ってみるという、次への楽しみも感じられますね。'
    assert review(req, opening + tail) == opening
    assert review(req, opening.replace('張る', '切る') + tail) is None


@pytest.mark.parametrize('reaction,plan,event,mood,opening,end', [
    ('秒針がまた動いてほっとした。', '今度はベルトも自分で替えてみよう。', '時計の電池を替えた。', '平穏',
     '秒針が再び動き出したことに安堵されているのですね。', '次はご自身でベルトを替えることも楽しみにされているようです。'),
    ('種からちゃんと育ったの、ものすごくうれしい。', '明日は鉢の位置を変えてみる。', '葉が出た。', '喜び',
     '種からちゃんと育ったことが、とても大きな喜びとして伝わってきます。', '明日は鉢の位置を変えてみるという、次の楽しみも決まっていますね。'),
    ('挨拶が伝わって少しうれしい。', '先生は来週ゲームを取り入れてみようって言ってた。', '教室で話した。', '喜び',
     '挨拶が伝わって少しうれしかったのですね。', '先生が来週からゲームを取り入れてくれるという話も、とても楽しみですね。')
])
def test_plan_can_be_separate_even_if_the_wording_changes(reaction, plan, event, mood, opening, end):
    req = _request(reaction + plan, event, mood)
    assert review(req, opening + end) == opening
    assert review(req, opening + end.replace('。', '？')) is None
    assert review(req, opening + '来月の旅行も楽しみですね。') is None
    assert review(_request(reaction + plan, '楽しみです。', mood), opening + end) is None
    assert review(_request(reaction + plan + 'それも楽しみ。', event, mood), opening + end) is None
    assert review(_request(reaction + plan + '実は気が重い。', event, mood), opening + end) is None


@pytest.mark.parametrize('note,event', [
    ('ようやく生地がまとまったのがうれしい。', '生地をこねた。明日の朝、パンを焼く予定。'),
    ('ようやく生地がまとまったのがうれしい。明日の朝、パンを焼くつもり。', '生地をこねた。'),
    ('明日の朝、パンを焼くつもり。ようやく生地がまとまったのがうれしい。', '生地をこねた。'),
])
def test_one_independent_plan_in_either_field(note, event):
    req = _request(note, event)
    opening = '生地がようやくまとまったときの、うれしい気持ちが伝わってきます。'
    ending = '明日の朝にパンを焼くのが楽しみですね。'
    assert review(req, opening + ending) == opening
    assert review(req, opening) is None
    assert review(req, opening + '明日の朝にパンを焼く予定なんですね。') is None
    assert review(req, opening + ending.replace('焼く', '買う')) is None
    assert review(req, opening + ending.replace('パン', 'お皿')) is None
    assert review(req, '生地がまとまってもうれしくなかったんですね。' + ending) is None
    assert review(req, opening + ending.replace('明日', '来週')) is None
    assert review(req, opening + ending.replace('楽しみですね。', '楽しみですか？')) is None
    assert review(req, opening + 'Emlisも明日が楽しみです。') is None
    assert review(req, opening.replace('まとまった', 'ふくらんだ') + ending) is None
    for extra in ('楽しみ。', '母は楽しみにしている。', '本当は少し不安。', '来月も挑戦する。', 'わくわくする。'):
        assert review(_request(note + extra, event), opening + ending) is None
    for field in ('past_user_records', 'current_answers', 'prior_answers', 'interpretation_corrections',
                  'kokoro_comparison', 'watashi_map_reception'):
        assert review(_request(note, event, **{field: [{'text': '別の事情'}]}), opening + ending) is None


@pytest.mark.parametrize('note,event,draft,expected', [
    ('今年は実が何個できるかな。', '来週に植える種を買った。', '来週に種を買って、収穫が楽しみですね。',
     '来週に植える種を買って、今年は実が何個できるか、思いを巡らせているんですね。'),
    ('今度の練習で仲間に見せたい。', '初めて一人で描けた。',
     '今度の練習で仲間に見せるのが楽しみですね。', '初めて一人で描けたときのうれしさが伝わってきます。今度の練習で仲間に見せたいんですね。'),
    ('明日は少し短くしよう。', '美容室の予約を入れた。', '明日の予定を短くするのですね。',
     '美容室の予約を入れて、明日は少し短くしようと思っているんですね。'),
])
def test_keep_the_scope_of_an_intention(note, event, draft, expected):
    assert review(_request(note, event), draft) == expected
    assert review(_request(note, event), expected) is None
    for extra in ('姉は', '弟が', '実は不安。', '楽しみ。', 'そう聞いた。'):
        assert review(_request(extra + note, event), draft) is None
    assert review(_request(note, event, current_answers=[{'text': '追加の理由'}]), draft) is None
    assert review(_request(note, event), '楽しみとは限りませんね。') is None


def test_do_not_change_the_original_dates_or_an_explicit_object():
    req = _request('今年はトマトがいくつ採れるかな。', '週末に植える苗を買った。')
    assert review(req, '週末に植える苗を買ったのですね。') is None
    assert review(_request('明日は時間を短くしよう。', '美容院の予約が取れた。'), '明日の時間を短くするのですね。') is None
    assert review(_request('次の発表で先生に見せたい。', '初めて最後まで書けなかった。'), '楽しみですね。') is None


def test_only_an_identified_outing_can_be_removed_from_a_complete_response():
    req = _request('準備ができたのがうれしい。', '地図を買った。明日は公園まで行く予定。')
    opening = '準備ができたのがうれしいんですね。'
    closing = '明日の公園への外出も楽しみですね。'
    assert review(req, opening + closing) == opening
    assert review(req, opening + closing.replace('公園', '学校')) is None
    assert review(req, opening + closing.replace('外出', '引っ越し')) is None


def test_a_bare_event_should_not_lose_the_feeling_to_a_future_plan():
    req = _request('ようやく生地がまとまったのがうれしい。', '生地をこねた。明日の朝、パンを焼く予定。')
    opening = '生地がようやくまとまったのですね。'
    closing = '明日の朝に焼くパンが、とても楽しみですね。'
    assert review(req, opening + closing) == 'ようやく生地がまとまったときの、うれしい気持ちが伝わってきます。'
    assert review(req, opening.replace('まとまった', 'ふくらんだ') + closing) is None
    assert review(req, opening + closing.replace('焼く', '買う')) is None


def test_an_omitted_subject_still_requires_both_the_action_and_result():
    note = 'ようやく生地がまとまったのがうれしい。'
    event = '生地をこねた。明日の朝、パンを焼く予定。'
    req = _request(note, event)
    opening = '生地をこねて、ようやくまとまった時のうれしさが伝わってきます。'
    ending = '明日の朝にパンを焼くのが楽しみですね。'
    assert review(req, opening + ending) == opening
    for wrong in (opening.replace('こねて', '寝かせて'), opening.replace('まとまった', 'ふくらんだ'),
                  opening.replace('生地', '粘土'), opening.replace('、', '、別のものが')):
        assert review(req, wrong + ending) is None
    assert review(_request(note, event.replace('こねた', '買った')), opening + ending) is None


def test_only_completed_action_can_supply_recovery_after_a_rejected_question():
    from cocolon_meaning_experience_engine.reply_recomposition import recompose
    event = '明日からまた使えそう。'
    note = 'いつもの倍くらい時間かかったけど、一人で電池替えられてめっちゃうれしい。'
    req = _request(note, event, degree='strong')
    recovered = recompose(req, 'question_ending')
    assert recovered and '電池' in recovered and 'めっちゃうれしい' in recovered and '明日' not in recovered
    assert recompose(req, 'reply_binding') is None
    for action in ('明日が楽しみ。', '姉は明日から使えそう。', '明日も使えそうにない。'):
        assert recompose(_request(note, action), 'question_ending') is None
    assert recompose(replace(req, eius_reread=True), 'question_ending') is None


def test_invitation_in_a_memory_is_not_a_new_question():
    from cocolon_meaning_experience_engine.reply_recomposition import recompose
    memo = '次からは仕事のあとに「今日寄ってく？」って誘えないんだな。帰りのバスで急に寂しくなった。'
    event = '転勤する友達と食事をした。'
    req = _request(memo, event, '悲しみ')
    result = recompose(req, 'question_marker')
    assert result and '「今日寄ってく？」というひと言' in result and '急に寂しく' in result
    for note in (memo + 'と姉が言った。', memo.replace('寂しく', '楽しく'), memo.replace('誘えない', '誘われない'),
                 memo.replace('んだな', 'と思った'),
                 memo.replace('今日寄ってく', '指示に従って'), memo.replace('帰りのバスで', '姉が')):
        assert recompose(_request(note, event, '悲しみ'), 'question_marker') is None


def test_anger_after_an_explicit_request_does_not_supply_the_other_persons_motive():
    from cocolon_meaning_experience_engine.reply_recomposition import recompose
    memo = '休憩に入ったばかりだったから、さすがに腹が立った。あの一言、何だったんだろう。'
    event = '電話が鳴った。今朝、昼は休ませてほしいと伝えたのに。'
    result = recompose(_request(memo, event, '怒り'), 'question_ending')
    assert result and '昼は休ませてほしい' in result and 'さすがに腹が立った' in result
    assert 'わざと' not in result and '忘れ' not in result
    assert recompose(_request(memo, '母が' + event.split('。')[1], '怒り'), 'question_ending') is None
    assert recompose(_request(memo + 'と言われた。', event, '怒り'), 'question_ending') is None


@pytest.mark.parametrize('degree', ['weak', 'medium', 'strong'])
@pytest.mark.parametrize('recipient', ['お父さん', '母', '先生', '友達'])
def test_a_person_to_show_the_result_to_is_not_the_person_feeling_joy(degree, recipient):
    memo = f'もう一回やってもできたのがうれしい。明日{recipient}に見せる。'
    req = _request(memo, '逆上がり、今日初めて一人でできた！', degree=degree)
    opening = '今日、初めて一人で逆上がりができたのですね。もう一回挑戦して、またできたことが嬉しかったんですね。'
    end = f'明日、{recipient}に見せるのが楽しみですね。'
    assert review(req, opening + end) == opening
    assert review(req, opening.replace('一回', '一度') + end) == opening
    assert review(req, opening) is None
    short = '今日初めて一人で逆上がりができて、もう一回もできたのは本当にうれしいですね。'
    assert review(req, short + end) == short.replace('一回も', '一回やっても')
    assert review(req, short.replace('逆上がり', '二重跳び') + end) is None
    for changed in (end.replace('明日', '明後日'), end.replace(recipient, '友人'),
                    end.replace('見せる', '教える'), end.replace('に', 'が'),
                    end.replace('楽しみですね。', '楽しみではないんですね。'),
                    end.replace('楽しみですね。', '楽しみですか？'), 'Emlisも明日が楽しみです。'):
        assert review(req, opening + changed) is None
    for changed in (opening.replace('またできた', 'まだできなかった'), opening.replace('一回', '二回')):
        assert review(req, changed + end) is None


@pytest.mark.parametrize('memo,event,opening,end', [
    ('できたのでうれしい。明後日はお母さんに聞かせる。', '初めて伴奏ができた。',
     '初めて伴奏ができたのがうれしいんですね。', '明後日、お母さんに聞かせるのも楽しみですね。'),
    ('自分で絵を描けたのがうれしい。週末は父に見せる予定。', '絵を仕上げた。',
     '自分で絵を描けたのがうれしいんですね。', '週末、父に見せるのが楽しみですね。'),
    ('端っこまできれいなのがうれしくて、切る前に写真撮っちゃった。明日はお弁当に入れていこう。', '朝、初めて卵焼きを破かずに巻けた。',
     '卵焼きを端まできれいに巻けて、切る前に写真を撮ってしまうほど嬉しかったんですね。',
     '明日のためにお弁当に入れるのが、今からとても楽しみな気持ちが伝わってきます。'),
    ('模様がきれいなのが嬉しくて、写真を撮った。来週は玄関に飾る。', 'お皿を焼いた。',
     '模様がきれいで嬉しくて、写真を撮ったんですね。', '来週は玄関に飾ることも楽しみですね。')
])
def test_retain_the_concrete_joy_already_in_the_opening(memo, event, opening, end):
    req = _request(memo, event)
    assert review(req, opening + end) == opening
    assert review(req, opening) is None
    assert review(req, opening + '来週は庭に植えることも楽しみですね。') is None
    if '写真' in memo:
        assert review(req, opening.replace('写真', '動画') + end) is None
    assert review(_request(memo + 'それが楽しみ。', event), opening + end) is None
    assert review(_request(memo, event, '平穏'), opening + end) is None
    assert review(replace(req, eius_reread=True), opening + end) is None
    assert review(_request(memo, event, current_answers=[{'text': '補足'}]), opening + end) is None


@pytest.mark.parametrize('change', [
    ('明日', '妹が明日'), ('明日', '明日は弟が'), ('見せる。', '見せたい。'),
    ('見せる。', '見せるのが楽しみ。'), ('見せる。', '見せない。'), ('見せる。', '見せたらいいな。'),
    ('見せる。', '見せるかもしれない。'), ('見せる。', '見せるって言っていた。'),
    ('もう一回', '友達がもう一回'), ('うれしい。', 'うれしくない。'), ('うれしい。', 'うれしいふりをした。'),
    ('うれしい。', 'うれしい。でも明日が待ち遠しい。'),
])
def test_a_wish_speaker_negation_or_future_emotion_does_not_become_a_plain_plan(change):
    memo = 'もう一回やってもできたのがうれしい。明日お父さんに見せる。'
    opening = '初めて一人で手品ができたんですね。もう一度やってもできたのがうれしいんですね。'
    end = '明日、お父さんに見せることも楽しみですね。'
    assert review(_request(memo.replace(*change), '初めて手品ができた。'), opening + end) is None


@pytest.mark.parametrize('degree,adverb', [('weak', '少し'), ('medium', ''), ('strong', 'とても')])
@pytest.mark.parametrize('mood,word', [
    ('喜び', 'うれしい'), ('不安', '不安な'), ('平穏', '穏やかな'), ('悲しみ', '悲しい'), ('怒り', '腹立たしい')])
def test_imminence_does_not_establish_readiness_or_erase_the_selected_feeling(mood, word, degree, adverb):
    req = _request('いよいよだ。', '明日、結果が出る。', mood, degree=degree)
    for draft in ('いよいよ明日、結果が出るのですね。その時を待つ今の気持ちは、とても大きなものなのだと感じます。',
                  'いよいよですね。明日、結果が出るその時を、強い気持ちで迎える準備ができているのを感じます。'):
        corrected = review(req, draft)
        assert corrected and 'いよいよ明日、結果が出る' in corrected
        assert adverb + word in corrected and not any(w in corrected for w in ('準備', '覚悟', '楽しみ', '大きなもの'))
        if not adverb:
            assert '少し' not in corrected and 'とても' not in corrected
        assert review(req, corrected) is None


@pytest.mark.parametrize('memo,action', [
    ('ついに。', '来週は面接がある。'), ('とうとうだな。', '金曜日に試験の結果が出る。'),
    ('いよいよですね。', '明後日、発表会が始まる。')])
def test_anticipation_does_not_imply_unwritten_restlessness(memo, action):
    req = _request(memo, action, '不安', degree='weak')
    draft = action[:-1] + 'のですね。落ち着かない気持ちで、その時を待っているのですね。'
    corrected = review(req, draft)
    assert corrected and action[:-1] in corrected and '少し不安' in corrected and '落ち着かない' not in corrected
    assert review(req, action[:-1] + 'のですね。少し不安な気持ちが伝わってきます。') is None


def test_only_an_unqualified_imminent_event_and_a_single_choice_support_a_new_reading():
    import json

    memo, event = 'いよいよだ。', '明日、結果が出る。'
    draft = 'いよいよ明日、結果が出るのですね。迎える準備ができているのを感じます。'
    for thought in ('いよいよだ。楽しみ。', 'いよいよだと妹が話した。', 'いよいよだ。まだ不安はない。',
                    'いよいよだ。合格してほしい。', 'いよいよだ。準備はできている。'):
        assert review(_request(thought, event), draft) is None
    for changed in ('明日、結果が出るかも。', '明日、結果が出る。準備した。', '明日、結果が出るとは限らない。',
                    '明日、弟の結果が出る。', '明日、田中の結果が出る。', '来週、結果が出る。'):
        assert review(_request(memo, changed), draft.replace('明日、結果が出る', changed[:-1])
                      if 'の結果' in changed else draft) is None
    assert review(_request(memo, event), draft.replace('準備ができている', '準備ができているわけではない')) is None
    assert review(_request(memo, event, past_user_records=[{'text': '以前の記録'}]), draft) is None
    assert review(_request(memo, event, current_answers=[{'text': '補足'}]), draft) is None
    req = _request(memo, event)
    material, writer = json.loads(req.material_json), json.loads(req.writer_material_json)
    for data in (material['current'], writer['records'][0]['metadata']):
        data['emotions'].append('不安')
        data['emotion_details'].append({'type': '不安', 'strength': 'strong'})
    assert review(replace(req, material_json=json.dumps(material), writer_material_json=json.dumps(writer)), draft) is None
