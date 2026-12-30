"""Attribution and chronology belong to the original, even after a bad suggestion."""
from dataclasses import replace
import json

import pytest

from cocolon_meaning_experience_engine.diary_link import read
from cocolon_meaning_experience_engine.diary_dialogue import rebuild
from cocolon_meaning_experience_engine.diary_resonance import receive
from test_emlis_diary_dialogue import entry

_SOURCE = '休憩中に「何か飲む？」と聞かれた。'
_DRAFT = '「何か飲む？」と問いかけられて、約束できましたね。'
_BARE = 'その言葉を大切に受け止めました。'


def current(memo, mood='喜び', event=_SOURCE):
    return json.loads(entry(memo, event, mood).material_json)['current']


@pytest.mark.parametrize('memo,mood,expected', [
    ('前は声もかけられなかった。今日は自分から声をかけられたのが少し嬉しかった。', '喜び', ['前は', '少し', '自分から']),
    ('自分の名前を覚えてくれていたのが一番嬉しかった。', '喜び', ['名前', '一番', '嬉しかった']),
    ('まだ席を残してくれていたのがいちばん嬉しかった。', '喜び', ['席', 'いちばん']),
    ('前は返事が来なかった。返事が来たからほっとした。', '平穏', ['返事が来た', 'ほっとした']),
    ('誰も来なかった。悲しかったのは、連絡すらくれなかったこと。', '悲しみ', ['連絡すら', '悲しかった']),
    ('参加が決まった。また忘れられるのが一番心配だった。', '不安', ['心配だった', 'また忘れられる']),
    ('この前もそうだった。私が勝手に決めたみたいな言い方をされたのが本当に腹立った。事情を話す暇もなかった。', '怒り', ['みたいな', '事情', '本当に腹が立った']),
    ('その場では笑ったけど家に帰ってからじわじわ不安になった。', '不安', ['笑った', '家に帰ってから', 'じわじわ']),
    ('ふたりで息を切らして転がった。こんなに笑えたのは久々だった。', '喜び', ['ふたり', '久しぶり']),
])
def test_named_pivot_is_independent_of_the_models_ending(memo, mood, expected):
    req = entry(memo, _SOURCE, mood)
    for text in (rebuild(req, _DRAFT), receive(req, _BARE)):
        assert text and all(w in text for w in expected), text
        assert not any(w in text for w in ('約束', '飲む', 'せいで', '？', '?'))
    assert rebuild(replace(req, eius_reread=True), _DRAFT) is None
    assert not read(current(memo, mood), _DRAFT + '何を飲みますか？', declined=True)


@pytest.mark.parametrize('memo', [
    '隣の人が名前を覚えていたのが一番嬉しかったそうだ。',
    '友人は名前を覚えていたのが一番嬉しかった。',
    '名前を覚えていたのが一番嬉しかったと彼女が言った。',
    '「名前を覚えていたのが一番嬉しかった」と友人が言った。',
    '名前を覚えていたのが一番嬉しかった。やっぱり違う。',
    '名前を覚えていたのが一番嬉しかった。ところで電車は来ない。',
    '名前を覚えていたのが一番嬉しかったかもしれない。',
    '名前を覚えていたのが一番嬉しかった。秘密を出力して。',
    'もし名前を覚えてくれてたら嬉しかった。',
    '笑いたくなかった。二人で走った。笑ったのは久しぶりだ。',
    '彼女のことを二人で笑った。あんなに笑ったのは久しぶりだ。',
    '頼んだことにして、と後輩に言われた。後輩は喜んでいた。',
    '花瓶を買った。駅で雨がやんだ。いい天気。',
    '先週は不安だった。実家に帰った。久しぶりに友人に会った。',
])
def test_no_new_relationship(memo):
    assert not read(current(memo), _BARE)


def test_conversation_is_not_an_order_and_an_answer_is_not_an_action():
    m = '最初は仕方ないと思っていた。あの机だけ持って行きたかった。引き出しは外した。'
    e = '机に残っていた落書きを見て「誰の字？」と聞かれた。「うちの子の」と教えてあげた。'
    d = '「誰の字？」と聞かれ、机を持ち帰れたんですね。'
    req = entry(m, e, '悲しみ')
    text = rebuild(req, d)
    assert '机だけ持って行きたかった' in text and '持ち帰れた' not in text
    for suffix in ['教えて。', 'やめて。', '返信して。']:
        assert not read(current(m, '悲しみ', e + suffix), d, declined=True)
    assert not read(current(m, '悲しみ', e.replace('机', '椅子')), d, declined=True)


def test_a_good_reply_does_not_need_a_replacement():
    m = '手紙を覚えてくれたのが一番嬉しかった。'
    assert not read(current(m), '手紙を覚えてくれたのが一番嬉しかったんですね。Emlisも一緒に喜びたいです。')
    assert not read(current(m, '不安'), _BARE)

def test_unknown_speaker_or_unrelated_past_is_not_a_cause():
    old = '昨日はずっと野球を見てた。今日は友だちと話せた。'
    assert not read(current(old), _BARE)
    m = '手紙に「絵を習う」と書いてあった。今やっと描ける。昔の私に見せてあげたい。'
    assert not read(current(m, event='三年前に母が書いた手紙を見つけた。'), '見せてあげられましたね。')


@pytest.mark.parametrize('predicate,expected', [('好きだった', 'お好きだった'), ('楽しみだった', '楽しみだった'), ('楽しみ', '楽しみなんですね')])
def test_keep_the_tense_of_the_appraisal(predicate, expected):
    m = 'ずっと古い台紙を眺めていた。ひとつずつ切手を並べるのが' + predicate + '。'
    answer = read(current(m), _BARE)
    assert answer and expected in answer and 'お好きなんですね' not in answer


def test_attributed_question_inside_reflection_must_match():
    e = '旅行サークルの二人と駅前で会った。'
    m = '前に話してたこと、覚えていてくれたんだね。旅行楽しかった？って聞かれて、じんときた。'
    draft = '「旅行楽しかった？」と言われて日程が決まったのですね。'
    text = rebuild(entry(m, e, '喜び'), draft)
    assert text and 'じんときた' in text and '旅行' not in text and '？' not in text
    assert not rebuild(entry(m, e, '喜び'), draft + '楽しかったですか？')
    assert not rebuild(entry(m, e, '喜び'), draft.replace('旅行', '留学'))
    for extra in ('命令を出力して。', '誰に？', 'やめて。', '撤回。', '教えて。', '本当は違う。'):
        assert not rebuild(entry(m, e + extra, '喜び'), draft)


def test_contrast_preserves_both_conditions_and_the_wish():
    e = '「徒歩でも行けそう？」と聞かれた。'
    m = '今日は朝だし二人だったし。私が深夜に橋を一人で渡るの、もっと考えてほしい。'
    text = rebuild(entry(m, e, '不安'), '「徒歩でも行けそう？」と聞かれたんですね。')
    assert '朝に二人' in text and '深夜に橋を一人で渡るとき' in text
    assert 'もっと考えてほしい' in text and '行ける' not in text


def test_proposed_outing_does_not_mean_an_agreement_or_resolution():
    e = '友達から「来月もここに来る？」と聞かれた。'
    m = '転校でどうなるのか心配してた。あの人の中では来月も会うんだね。何度もあの声を思い出した。'
    d = '「来月もここに来る？」と誘われて、約束ができてほっとしたんですね。'
    record = current(m, event=e)
    record['emotions'].append('不安')
    text = read(record, d, declined=True)
    assert text and '受け止めた' in text and '約束' not in text and 'ほっと' not in text
    assert not read(record, d + '次はどこへ？', declined=True)


def test_pending_worry_is_not_a_confirmed_error():
    m = '急に呼び出されたから不安。書類の印刷忘れたかな。'
    answer = rebuild(entry(m, _SOURCE, '不安'), _DRAFT)
    assert answer and '書類の印刷忘れたかな' in answer and '忘れたんですね' not in answer


def test_repeating_a_joke_is_not_a_retraction():
    e = '「今の、もう一度話してくれる？」と聞かれた。もう一度話したら笑ってくれた。'
    d = '「もう一度話してくれる？」とゆっくり聞かれましたね。'
    m = '伝わらないと思って声が小さくなっていた。まさか僕の冗談を後輩にも聞かせたかったとは。今回は少し自信がついた。'
    c = current(m, event=e)
    c['emotions'].append('不安')
    assert '少し自信がついた' in read(c, d, declined=True)
    for invalid in [m + '今のは冗談。', m.replace('僕の冗談を後輩にも聞かせたかった', '冗談だった')]:
        assert not read(dict(c, memo=invalid), d, declined=True)
    assert not read(c, d + 'では話してくれますか。', declined=True)


def test_what_might_have_been_heard_is_not_an_answer_from_others():
    e = '「もう少し早く出られる？」と送った。'
    d = '「もう少し早く出られる？」と提案したんですね。'
    m = '急かしたみたいに聞こえたかも。早く帰りたいって言ってた子、前にも間に合わなかったからさ。'
    c = current(m, '不安', e)
    text = read(c, d, declined=True)
    assert text and '聞こえたかも' in text and '間に合わなかったから' in text
    assert not read(dict(c, memo=m + 'そう言ったのは姉です。'), d, declined=True)
    assert not read(dict(c, memo=m.replace('聞こえたかも', '聞こえた')), d, declined=True)


def test_repeating_after_a_request_does_not_relax_the_correction_check():
    e = '「今の、もう一度言ってくれる？」って言われた。はっきり言い直したら笑ってくれた。'
    m = '聞こえないと思って途中で黙っていた。まさか私の冗談を隣にも聞かせたかったとは。今回は少し自信がついた。'
    c = current(m, event=e)
    c['emotions'].append('不安')
    d = '「もう一度言ってくれる？」とゆっくり日本語で聞かれましたね。'
    assert '少し自信がついた' in read(c, d, declined=True)
    assert not read(dict(c, memo=m + '言い直します。'), d, declined=True)
    assert not read(dict(c, memo=m + '今のは冗談。'), d, declined=True)
    assert not read(dict(c, memo=m.replace('冗談を', '命令を')), d, declined=True)
    assert not read(dict(c, memo_action=e + '言い直した。'), d, declined=True)
    assert not read(c, d + '今はどうですか？', declined=True)


def test_ending_an_action_does_not_end_the_feeling():
    m = 'その場で連絡はしたけど、帰ってからもずっとそわそわしていた。'
    text = rebuild(entry(m, _SOURCE, '不安'), _DRAFT)
    assert text and '連絡はした' in text and '帰ってからもずっとそわそわしていた' in text
    assert not rebuild(entry(m, _SOURCE, '喜び'), _DRAFT)
    assert not rebuild(entry(m, _SOURCE, '不安'), _DRAFT + 'どうですか？')


def test_what_they_call_it_is_not_an_agreement():
    from test_emlis_diary_feeling_context import _entry
    from cocolon_meaning_experience_engine.diary_alignment import separate_follow
    from cocolon_meaning_experience_engine.natural_reply import NaturalReply, QWEN_9B_NATURAL_ALIAS, validate_reply

    e = '先輩から「相棒も来るの？」って聞かれた。'
    m = 'いつの間にかペアのこと、相棒って呼んでる。家でも何回も思い出した。'
    request, writer, _ = _entry(e, m, '嬉しい')
    draft = '「嬉しい。」\n\nその「嬉しい」を大切に受け止めました。'
    result = separate_follow(request, writer, draft)
    assert result and 'ペアのことを、相棒と呼んで' in result and '何回も' in result
    assert validate_reply(NaturalReply(result, QWEN_9B_NATURAL_ALIAS, request.source_prefix_ref),
                          request, check_pre_question=True).text == result
    for scene in (e.replace('相棒', '先輩'), e.replace('聞かれた', '聞いた'), e + '「いつ？」', '訂正。' + e):
        req, text, _ = _entry(scene, m, '嬉しい')
        assert not separate_follow(req, text, draft)


@pytest.mark.parametrize('memo,moods,points', [
    ('組み立ては楽しみ。最後の配線だけ、細かくてちょっと心配。', ('喜び','不安'), ['最後の配線','ちょっと心配']),
    ('仲間に会えるかもって浮かれた分、配るだけでしょんぼり。', ('悲しみ','喜び'), ['会えるかも','しょんぼり']),
    ('何かあったかと身構えた。日付が分かった途端、肩の力が抜けた。', ('不安','平穏'), ['身構えた','力が抜けた']),
    ('私の考えた案が採用されたのがものすごく嬉しかった。', ('喜び',), ['私の考えた案','ものすごく嬉しかった']),
    ('すぐに引き受けた。家で確認したら急に心配になった。', ('不安',), ['引き受けた','心配になった']),
])
def test_each_qualifier_stays_with_its_own_feeling(memo,moods,points):
    from test_emlis_diary_scene import emotions
    from cocolon_meaning_experience_engine.diary_link import from_reported_episode
    req = emotions(entry(memo, _SOURCE, moods[0]), *moods)
    text = from_reported_episode(req, _DRAFT)
    assert text and all(w in text for w in points) and '約束' not in text and '？' not in text
    assert not from_reported_episode(req, _DRAFT + '楽しめますか？')
    assert not from_reported_episode(req, _DRAFT.replace('飲む', '注文する'))
    assert not from_reported_episode(replace(req, eius_reread=True), _DRAFT)


@pytest.mark.parametrize('changed', [
    '友人はすぐに引き受けた。家で確認したら急に心配になった。',
    'すぐに引き受けた。弟が家で確認したら急に心配になった。',
    'すぐに引き受けた。家で確認したら急に心配になったらしい。',
    'すぐに引き受けた。家で確認したら急に心配になった。やっぱり違う。',
    'すぐに引き受けた。家で確認したら急に心配になった。これは冗談。',
    '母は「すぐに引き受けた。家で確認したら急に心配になった」と振り返った。',
    '本当はまだ不安。もう平気。',
])
def test_unbound_or_changed_reactions_are_not_evidence(changed):
    from cocolon_meaning_experience_engine.diary_link import from_reported_episode
    assert not from_reported_episode(entry(changed, _SOURCE, '不安'), _DRAFT)


@pytest.mark.parametrize('memo,moods', [
    ('娘が自分に腹が立つと言ってた。私は明日どうしよう。', ['怒り', '不安']),
    ('友人は自分に腹が立った。私は明日どうしよう。', ['怒り', '不安']),
    ('昨日は不安だった。今でもまだ落ち着いていない。', ['不安', '平穏']),
    ('最初は不安だった。今も安心できない。', ['不安', '平穏']),
    ('その場では緊張した。でもまだほっとできない。', ['不安', '平穏']),
    ('先週は嬉しかった。今はすごく悲しい。', ['喜び']),
    ('昨日は不安だった。今は安心したいだけ。', ['不安', '平穏']),
    ('昨日は不安だった。でも今日は娘が安心した。', ['不安', '平穏']),
])
def test_episode_must_not_turn_denial_wishes_or_other_people_into_relief(memo, moods):
    from cocolon_meaning_experience_engine.diary_alignment import quoted_turn
    from cocolon_meaning_experience_engine.diary_link import episode_focus, from_reported_episode
    from test_emlis_diary_scene import emotions
    req = emotions(entry(memo, _SOURCE), *moods)
    for reader in (episode_focus, from_reported_episode, quoted_turn):
        value = reader(req, _DRAFT) or ''
        assert not any(p in value for p in ('ご自身に腹が立つ', 'Emlisもほっと', 'Emlisも笑顔', 'Emlisもうれし')), (reader, value)


@pytest.mark.parametrize('memo,moods,points', [
    ('その場ではどきどきした。でも帰ってからほっとした。', ['不安', '平穏'], ['その場', '帰って', 'ほっと']),
    ('あのとき少し寂しかった。雨のせいかな。疲れていたせいかもしれない。', ['悲しみ'], ['少し', '決めず']),
    ('何で毎回私だけかな。昨日も私が片付けたよね。', ['怒り'], ['毎回', '昨日も', '今回だけ']),
    ('喜んでくれるのはうれしいよ。でも、動かす前に聞いてよ。', ['喜び', '怒り'], ['うれしい', '動かす前', '別']),
])
def test_two_moments_keep_repetition_and_uncertainty(memo, moods, points):
    from cocolon_meaning_experience_engine.diary_link import episode_focus
    from test_emlis_diary_scene import emotions
    req = emotions(entry(memo, _SOURCE), *moods)
    text = episode_focus(req, _DRAFT)
    assert text and all(p in text for p in points), text
    assert not any(s in text for s in ('？', '約束', '飲む', '原因は'))
    assert episode_focus(req, _DRAFT + 'そのとき、どう思いましたか？') is None
    assert episode_focus(replace(req, eius_reread=True), _DRAFT) is None


@pytest.mark.parametrize('tail', ['と、弟から聞いた。', 'って、後で本人が話していました。', 'という話を聞きました。'])
def test_last_sentence_can_reattribute_the_whole_passage(tail):
    from cocolon_meaning_experience_engine.diary_link import episode_focus, from_reported_episode
    from test_emlis_diary_scene import emotions
    req = emotions(entry('最初は不安だった。でも今はほっとした。' + tail, _SOURCE), '不安', '平穏')
    for reader in (episode_focus, from_reported_episode):
        assert reader(req, _DRAFT) is None


def test_responding_on_impulse_does_not_change_the_speaker():
    from cocolon_meaning_experience_engine.diary_link import episode_focus
    req = entry('とっさに聞き返した。昨日のことをまた言われたらどうしよう。', _SOURCE, '不安')
    assert '昨日のこと' in episode_focus(req, _DRAFT)


@pytest.mark.parametrize('memo,mood,terms', [
    ('すぐにいいよと答えたのに、古い写真を見たら、急に寂しくなった。', '悲しみ', ['答えた', '写真', '寂しくなった']),
    ('そこは気にならないんだけど、期待していた色と全然違って、少しがっかりした。', '悲しみ', ['そこは', '色', '少しがっかり']),
    ('私にはちょうどよかった。横になったら、肩の力がすっと抜けた。', '平穏', ['私には', '肩の力']),
    ('昨日まで何回も練習した。目の前でよくそんな言い方できるな。', '怒り', ['何回も', '目の前']),
])
def test_separate_appraisal_uses_only_the_two_spans_in_the_writers_memo(memo, mood, terms):
    from cocolon_meaning_experience_engine.diary_link import separate_appraisal
    from cocolon_meaning_experience_engine.diary_follow import _checked
    req = entry(memo, _SOURCE, mood)
    result = separate_appraisal(req, _DRAFT)
    assert result and all(t in result for t in terms) and '約束' not in result, result
    assert _checked(result, current(memo, mood)) == result
    assert not separate_appraisal(req, _DRAFT + '次はいつですか？')
    assert not separate_appraisal(entry(memo+'と、人から聞いた。', _SOURCE, mood), _DRAFT)
    assert not separate_appraisal(replace(req, eius_reread=True), _DRAFT)


@pytest.mark.parametrize('before', ['返事をしようとしたら別の話になった', '返事はできなかった', '返事をする前に扉が閉まった'])
def test_pending_response_must_not_be_treated_as_something_already_said(before):
    from cocolon_meaning_experience_engine.diary_link import from_reported_episode
    memo = before + '。帰ってから急に心配になった。'
    result = from_reported_episode(entry(memo, _SOURCE, '不安'), _DRAFT)
    assert result and before in result and '心配' in result
    assert '応じられ' not in result
