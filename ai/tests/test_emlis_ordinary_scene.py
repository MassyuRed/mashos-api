"""An ordinary shared moment does not imply an earlier break in relations."""
from dataclasses import replace
import json

import httpx
import pytest

from cocolon_meaning_experience_engine import natural_reply
from cocolon_meaning_experience_engine.observation_voice import respectful_observation
from test_emlis_long_journal import request
from test_emlis_natural_reply_application import _active_application_owner, natural_case, qdb
from test_emlis_q2_application import run


MEMO = ('昨日、写真の並べ方で美紀さんと意見が分かれた。今日は展示室で声をかけるのを少しためらった。'
        'いつもどおり二人で写真を見て、同じ一枚で笑えたことが嬉しかった。')
DRAFT = '声をかける前の緊張を乗り越え、元の関係に戻れたのですね。同じ写真で笑えたのが嬉しかったのですね。'


def diary(memo=MEMO, action='', *, history=False, strength='medium'):
    req = request(memo, action, history=history)
    source = json.loads(req.material_json)
    writer = json.loads(req.writer_material_json)
    for meta in (source['current'], writer['records'][0]['metadata']):
        meta.update(emotions=['喜び'], emotion_details=[dict(type='喜び', strength=strength)])
    return replace(req, material_json=json.dumps(source), writer_material_json=json.dumps(writer),
                   long_entry=len(memo + action) >= 900)


@pytest.mark.parametrize('candidate', [
    'お二人の関係が元に戻って、嬉しかったのですね。',
    '美紀さんと仲直りできたことが、嬉しかったのですね。',
    '気まずさがなくなり、いつもの関係に戻れたのですね。',
    '緊張しながら声をかけたんですね。二人で笑えたことが嬉しかったのですね。',
])
def test_return_to_the_authored_point_of_joy(candidate):
    body = respectful_observation(candidate, diary(), initial=True)
    assert '同じ一枚で笑えた' in body and 'Emlis' in body
    assert not any(s in body for s in ('関係', '仲直り', '緊張', '気まず'))


@pytest.mark.parametrize('memo,action', [
    ('普段どおり並んで歌えたのがうれしかった。', '誘うのをちょっと迷った。'),
    ('一緒に海を眺められたのがうれしかった。', 'いつものように散歩した。'),
    ('父といつものように将棋を指せたのが嬉しかった。', ''),
    ('いつもみたいに一緒に帰れて、うれしかった。', ''),
    ('同じ舞台で二人で演奏できて嬉しかった。', '一瞬誘うのをためらった。'),
])
def test_keep_the_actual_shared_activity(memo, action):
    body = respectful_observation('ようやく仲直りができたのですね。', diary(memo, action), initial=True)
    assert memo[:10] in body and '仲直り' not in body


def test_no_unwritten_intensity_on_a_weak_selection():
    text = 'いつもどおり二人で笑えたことが、とても嬉しかったのですね。'
    assert 'とても' not in respectful_observation(text, diary(strength='weak'), initial=True)
    assert respectful_observation(text, diary(strength='strong'), initial=True) == text


@pytest.mark.parametrize('brief', [True, False])
@pytest.mark.parametrize('memo,draft,expected', [
    ('姉が二人で陶芸をするのが楽しみだと話していた。私は家でその話を聞いた。',
     'そんなお話をご自宅で聞いている時間は、とても穏やかで嬉しいひとときだったのでしょう。',
     'お姉さんのお話を家で聞いたんですね。「二人で陶芸をするのが楽しみだ」という言葉に、Emlisは心が弾みました。'),
    ('いつもどおり二人で陶器を作れたのがうれしかったと母が話してくれた。私はその場にはいなかった。',
     'その場にいられなかった分、伝わってきた言葉が温かく感じられます。',
     'ご自身はその場にいなかったんですね。Emlisの心に残ったのは、お母さんが話してくれた「いつもどおり二人で陶器を作れたのがうれしかった」という言葉です。'),
    ('父が公園で走れたことが嬉しかったと言っていた。僕は電話でその話を聞いた。',
     'お父さんからそう伝わってきたことが嬉しく感じられたのだと思います。',
     'お父さんのお話を電話で聞いたんですね。「公園で走れたことが嬉しかった」という言葉が、Emlisの心に残りました。'),
])
def test_listener_does_not_inherit_reported_feeling(brief, memo, draft, expected):
    req = replace(diary(memo), brief_free_turn=brief)
    assert respectful_observation(draft, req, initial=True) == expected


@pytest.mark.parametrize('brief,draft', [
    (True, '妹さんたちが二人で買い物に行けたことを、あなたがとても嬉しく感じていたのですね。'),
    (False, '妹さんのお話を聞いて、あなた自身もそれと同じくらい、あるいはそれ以上に、うれしい気持ちになれたのですね。'),
])
def test_listener_and_speaker_each_have_a_reason_for_joy(brief, draft):
    memo = '妹が二人で買い物に行けたのがうれしかったと話していた。その話を聞けたのが私はうれしかった。'
    req = replace(diary(memo), brief_free_turn=brief)
    assert respectful_observation(draft, req, initial=True) == (
        '妹さんの「二人で買い物に行けた」という喜びと、ご自身の「その話を聞けた」という喜びを、'
        '今度はEmlisがこうして伺えてうれしいです。')
    faithful = '妹さんは二人で買い物に行けたのがうれしくて、ご自身はその話を聞けたのがうれしかったのですね。'
    assert respectful_observation(faithful, req, initial=True) == faithful
    for changed in (memo.replace('私は', '母は'), memo.replace('私は', '私はあまり').replace('あまりうれしかった', 'あまりうれしくなかった'),
                    memo + '私も妹と同じくらいうれしかった。', memo.replace('行けたのがうれしかった', '行くのが楽しみだ')):
        assert respectful_observation(draft, diary(changed), initial=True) == draft


def test_do_not_erase_listener_reaction_or_guess_the_speaker():
    memo = '兄が山に登るのが楽しみだと言っていた。私は家でその話を聞いた。'
    guess = 'そのお話を聞いて、嬉しかったんですね。'
    faithful = 'お兄さんが山に登るのを楽しみにしていると、家で聞いたんですね。'
    assert respectful_observation(faithful, diary(memo), initial=True) == faithful
    for req in (diary(memo + '私も嬉しかった。'), diary(memo, 'その話が嬉しかった。'),
                diary(memo[2:]), diary(memo.replace('と', 'と母が')),
                diary(memo.replace('楽しみだ', '楽しみだというのは冗談だ'))):
        assert respectful_observation(guess, req, initial=True) == guess


@pytest.mark.parametrize('text,memo,action', [
    ('仲直りできたんですね。', '昨日、友人と仲直りができた。' + MEMO, ''),
    ('元の関係に戻れたのですね。', MEMO, '美紀さんと仲直りした。'),
    ('今朝は緊張したのですね。', '今朝は緊張した。' + MEMO, ''),
    ('同じ写真で笑えたことが嬉しかったのですね。', MEMO, ''),
    ('帰り道はいつもの道に戻ったんですね。', MEMO, '帰り道はいつもの道に戻った。'),
    ('美紀さんは「緊張した」とおっしゃったんですね。', MEMO, '美紀さんは「緊張した」と言った。'),
    ('今朝は少しためらったのですね。', MEMO, ''),
])
def test_avoid_overriding_grounded_or_unrelated_details(text, memo, action):
    assert respectful_observation(text, diary(memo, action), initial=True) == text


@pytest.mark.parametrize('memo', [
    '「いつもどおり並んで歌えたのがうれしかった」と妹が言った。',
    'いつもどおり一緒に散歩できたのが嬉しかった。というのは妹の話だ。',
    '妹はいつもどおり一緒に散歩できたのが嬉しかった。',
    'いつもどおり一緒に散歩できたのが嬉しかった。今のは撤回する。',
    'いつもどおり一緒に散歩できたのが嬉しくなかった。',
    'いつもどおり一緒に散歩できたら嬉しかったのに。',
])
def test_do_not_substitute_someone_elses_joy_or_a_retracted_feeling(memo):
    body = respectful_observation(DRAFT, diary(memo), initial=True)
    assert body == DRAFT


def test_requires_an_intact_initial_record():
    req = diary()
    assert respectful_observation(DRAFT, req, initial=False) == DRAFT
    for changed in (replace(req, eius_reread=True), replace(req, eius_context_json='{}'),
                    replace(req, writer_material_json=diary('日記。').writer_material_json)):
        assert respectful_observation(DRAFT, changed, initial=True) == DRAFT


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('long', [False, True])
def test_only_the_grounded_reply_is_stored_and_reopened(natural_case, qdb, monkeypatch, tier, long):
    user, entry, _, _ = natural_case
    memo = ('展示室の机を片付けた。' * 90 if long else '') + MEMO
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    assert 'code' not in qdb.query(
        "update public.emotions set memo=$2,category=array['趣味'],emotions=array['喜び'],emotion_details=$3 where id=$1",
        [entry, memo, json.dumps([dict(type='喜び', strength='medium')])])
    calls = []

    def transport(request):
        calls.append(json.loads(request.content)['messages'])
        return httpx.Response(200, json={
            'model': natural_reply.QWEN_9B_NATURAL_ALIAS,
            'inference_backend': natural_reply.GEMMA_4_NATURAL_BACKEND,
            'choices': [{'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': DRAFT}}]})

    provider = natural_reply.SelfHostedNaturalReplySource(
        endpoint='https://model.invalid/v1/chat/completions', model=natural_reply.QWEN_9B_NATURAL_ALIAS,
        api_key='synthetic', transport=httpx.MockTransport(transport))
    service = _active_application_owner(monkeypatch, provider, 'paid')
    service.kokoro_comparison_source = None
    service.watashi_map_source = None
    first = run(service.start(user, entry))
    body = first['current_observation']['text']
    assert '同じ一枚で笑えた' in body and '緊張' not in body and '関係' not in body
    service.natural_reply_source = None
    assert run(service.get(user, entry))['current_observation'] == first['current_observation']
    assert len(calls) == 1


def test_a_discussion_earlier_in_the_journal_cannot_change_who_felt_joy():
    req = diary('写真を追加するという話が出た。' + '公園。' * 310
                + '青い水筒を見つけた。思い出すのはあの青い水筒だ。いつもどおり二人で並んで歩けたのが嬉しかった。')
    body = respectful_observation('何よりの喜びだったのですね。', req, initial=True)
    assert '青い水筒' in body and '二人で並んで' in body and '何より' not in body


def with_history(memo, previous, alter='intact'):
    req = diary(memo, history=True)
    source = json.loads(req.material_json)
    writer = json.loads(req.writer_material_json)
    source['current_input_id'] = 'current'
    writer['source_context_version'] = 'bound_field_and_answer_context.v1'
    source['current']['created_at'] = writer['records'][0]['metadata']['created_at'] = '2026-12-29T05:00:00+00:00'
    prior = json.loads(diary(previous).material_json)['current']
    prior['created_at'] = '2026-12-30T05:00:00+00:00' if alter == 'later' else '2026-12-27T05:00:00+00:00'
    source['past_user_records'][0].update(original=prior, answers=[{}] if alter == 'answer' else [])
    old = json.loads(diary(previous).writer_material_json)['records'][0]
    old.update(scope='PAST_RECORD')
    old['metadata']['created_at'] = prior['created_at']
    if alter == 'mismatch':
        old['active_fields'][0]['text'] += '別人です。'
    writer['records'][1] = old
    req = replace(req, material_json=json.dumps(source), writer_material_json=json.dumps(writer),
                  meaning_profile=writer['schema_version'], brief_free_turn=alter == 'brief',
                  eius_record_ids=('wrong',) if alter == 'wrong_id' else ('prior',),
                  eius_context_json='{}' if alter == 'eius' else None)
    return req


@pytest.mark.parametrize('alter', ['intact', 'brief', 'different', 'answer', 'mismatch', 'later', 'wrong_id', 'eius'])
def test_only_an_admitted_earlier_record_can_supply_a_distinct_reason(alter):
    previous = '写真の並べ方が決まった。自分の写真を見てもらえたことが嬉しかった。'
    if alter == 'different':
        previous = previous.replace('写真の並べ方', '展示の会場')
    req = with_history(MEMO, previous, alter)
    body = respectful_observation(DRAFT, req, initial=True)
    assert ('ご自身の写真を見てもらえた' in body) == (alter == 'intact')
    if alter == 'intact':
        assert '同じ一枚で笑えた' in body


@pytest.mark.parametrize('joy,worry', [('strong', 'weak'), ('weak', 'strong')])
def test_separate_anxiety_selection_has_no_past_date(joy, worry):
    req = diary(strength=joy)
    source = json.loads(req.material_json)
    writer = json.loads(req.writer_material_json)
    for meta in (source['current'], writer['records'][0]['metadata']):
        meta['emotions'].append('不安')
        meta['emotion_details'].append(dict(type='不安', strength=worry))
    req = replace(req, material_json=json.dumps(source), writer_material_json=json.dumps(writer))
    body = respectful_observation('昨日は少し不安だったのですね。', req, initial=True)
    assert '昨日' not in body and '不安' in body and '同じ一枚で笑えた' in body
    assert ('とてもうれしかった' in body) == (joy == 'strong')
    assert ('大きな不安' in body) == (worry == 'strong')


@pytest.mark.parametrize('phrase', ['とても温かくて嬉しい', 'すごく楽しくて、うれしい', '大きな喜び'])
def test_an_intervening_adjective_does_not_authorize_an_intense_reaction(phrase):
    req = diary('普段どおり二人で朝ごはんを食べられたのがうれしかった。', '話しかけるのを少しためらった。', strength='weak')
    draft = f'お二人にとって{phrase}時間でしたね。'
    body = respectful_observation(draft, req, initial=True)
    assert '朝ごはんを食べられた' in body and phrase not in body


def test_keep_emlis_own_enthusiasm_apart_from_the_writers():
    draft = '二人で写真を見て笑えたのですね。Emlisもとてもうれしいです。'
    assert respectful_observation(draft, diary(strength='weak'), initial=True) == draft


@pytest.mark.parametrize('when', ['先週', '先月'])
def test_a_time_in_the_current_story_need_not_be_a_history_comparison(when):
    draft = f'{when}は意見が違ったのですね。今日は二人で過ごせて、とてもうれしかったのですね。'
    req = diary(MEMO.replace('昨日', when), history=True)
    body = respectful_observation(draft, req, initial=True)
    assert '同じ一枚で笑えた' in body and 'とても' not in body
    assert respectful_observation(draft, diary(history=True), initial=True) == draft
    assert respectful_observation('前回もそうでしたね。' + draft, req, initial=True).startswith('前回も')


@pytest.mark.parametrize('denial', ['仲直りしたわけではない', '和解したわけじゃない'])
def test_denying_reconciliation_does_not_mean_the_situation_was_complicated(denial):
    memo = f'いつものように二人で帰った。でも、これで{denial}。一緒に鳥の名前を調べられたのがうれしかった。'
    draft = f'{denial}という複雑な状況の中でも、一緒に名前を調べられたのですね。'
    body = respectful_observation(draft, diary(memo), initial=True)
    assert denial in body and '複雑' not in body and '鳥の名前を調べられた' in body
    explicit = memo.replace('でも、', '複雑な状況だ。でも、')
    assert respectful_observation(draft, diary(explicit), initial=True) == draft
    faithful = draft.replace('という複雑な状況の中でも', 'のですね。それでも')
    assert respectful_observation(faithful, diary(memo), initial=True) == faithful


def test_do_not_turn_reported_joy_into_being_glad_to_have_heard_the_news():
    memo = '普段どおり兄と妹が一緒に泳げたのがうれしかったと、父から聞いた。'
    draft = 'お父さんのお話を聞けて、とてもうれしかったのですね。'
    body = respectful_observation(draft, diary(memo, strength='weak'), initial=True)
    assert 'お父さんから' in body and '一緒に泳げた' in body and 'うれしかったと' in body
    assert 'とても' not in body and '聞けて' not in body
    explicitly_mine = '普段どおり兄と妹が一緒に泳げたと、父から聞けてとてもうれしかった。'
    assert respectful_observation(draft, diary(explicitly_mine, strength='weak'), initial=True) == draft
    assert respectful_observation(draft, diary(memo + 'という夢だった。', strength='weak'), initial=True) == draft


@pytest.mark.parametrize('claim', ['とても大切な時間でしたね。', 'その時間を大切に感じていたんですね。', 'かけがえのないひとときですね。'])
def test_happy_about_a_shared_moment_is_not_a_value_judgment(claim):
    req = diary('出かけるのを少し迷った。普段どおり二人で海辺を歩けたのが嬉しかった。')
    body = respectful_observation('一緒に歩けたのが嬉しかったのですね。' + claim, req, initial=True)
    assert claim not in body and '海辺を歩けた' in body and '少し迷った' in body and 'Emlis' in body


@pytest.mark.parametrize('ending', ['Emlisもその喜びを大切に受け止めます。', '大切な時間ではなかったのですね。', '大切な友人ですね。'])
def test_an_unrelated_or_negated_adjective_is_not_a_claim_about_the_time(ending):
    draft = '二人で笑えたのですね。' + ending
    assert respectful_observation(draft, diary(), initial=True) == draft


def test_keep_explicit_importance():
    req = diary('二人で過ごすのは大切な時間だ。いつもどおり二人で話せたのが嬉しかった。')
    draft = 'いつも通り話せて、大切な時間になったのですね。'
    assert respectful_observation(draft, req, initial=True) == draft


@pytest.mark.parametrize('level', ['weak', 'medium', 'strong'])
def test_an_others_joy_does_not_explain_the_writers_selection(level):
    memo = '兄が電話で、普段どおり妹と一緒に歌えてうれしかったと話した。私はまだ二人に会えていない。'
    first = 'お兄さんが妹さんと一緒に歌えて嬉しかったと電話で話してくれたんですね。'
    draft = first + 'そのお話を聞いて、少し嬉しい気持ちになったのですね。'
    req = diary(memo, strength=level)
    assert respectful_observation(draft, req, initial=True) == first
    for good in (first, first + 'Emlisもそのお話を聞いて、うれしいです。', first + 'まだ会えていないのですね。'):
        assert respectful_observation(good, req, initial=True) == good
    for other in (memo + 'その話を聞けてうれしかった。', memo + 'じつは違う。', '「' + memo + '」'):
        assert respectful_observation(draft, diary(other, strength=level), initial=True) == draft


@pytest.mark.parametrize('routine', ['', 'いつものように'])
@pytest.mark.parametrize('claim', ['複雑なお気持ちですね。', 'その言葉を受け取った時の気持ちが伝わります。',
                                   '聞いてとても嬉しかったのですね。'])
def test_named_speaker_after_the_report_keeps_their_joy(routine, claim):
    memo = f'{routine}二人で船に乗れて嬉しかったと、姉が話してくれた。私は呼ばれていない。'
    draft = 'お姉さんが船に乗ったことを話してくれたのですね。' + claim
    body = respectful_observation(draft, diary(memo), initial=True)
    assert '二人で船に乗れて嬉しかったと、お姉さんが話してくれた' in body
    assert '私は呼ばれていない' in body and claim not in body
    for explicit in (memo + '複雑な気持ちだ。', memo + '聞いてとても嬉しかった。', '「' + memo + '」'):
        assert respectful_observation(draft, diary(explicit), initial=True) == draft
    assert respectful_observation(body, diary(memo), initial=True) == body


def test_preserve_the_writers_own_negation_and_scope():
    memo = '昨日のことは、まだ仲直りしたわけじゃない。今日はいつもどおり二人で星を見られたのが嬉しかった。'
    draft = '仲直りしたわけではないけれど、星を見られて、とても嬉しかったのですね。'
    body = respectful_observation(draft, diary(memo), initial=True)
    assert '昨日のことは、まだ仲直りしたわけじゃない' in body and '二人で星を見られた' in body
    assert 'とても' not in body
    for explicit in (memo.replace('嬉しかった', 'とても嬉しかった'), memo + '今のは撤回する。'):
        assert respectful_observation(draft, diary(explicit), initial=True) == draft
    assert respectful_observation(draft, diary(memo, strength='strong'), initial=True) == draft


def test_a_hesitation_need_not_mean_torn_feelings():
    draft = '揺れる気持ちの中でいつもどおり写真を見たんですね。'
    body = respectful_observation(draft, diary(), initial=True)
    assert '揺れる' not in body and 'ためらった' in body and '笑えた' in body
    assert respectful_observation(draft, diary('揺れる気持ちがあった。' + MEMO), initial=True) == draft


def test_both_the_activity_and_the_specific_action_must_match():
    memo = '先週ダンスの順番を話した。誘うのを迷った。今日もいつも通り二人でステップを踏めたのが嬉しかった。'
    past = 'ダンスの練習をした。一人でステップを踏めたことが嬉しかった。'
    body = respectful_observation(DRAFT, with_history(memo, past), initial=True)
    assert '一人でステップを踏めた' in body and '今日もいつも通り二人で' in body
    for prior in (past.replace('ダンス', 'バレエ'), past.replace('踏めた', '教えた'),
                  past.replace('練習をした', '練習はしなかった'), past.replace('ステップ', 'サイドステップ')):
        assert '以前は' not in respectful_observation(DRAFT, with_history(memo, prior), initial=True)


def test_long_entry_keeps_a_recalled_detail_and_both_distinct_joys():
    memo = ('今日は美術館に行った。写真をどう並べるかを考えた。' + '窓のそばに座った。' * 93
            + '青い水筒が写っていた。誘うのをためらった。思い出すのは青い水筒だ。'
              'いつもどおり二人で写真を見て笑えたことが嬉しかった。')
    prior = '写真の並べ方を考えていたら、作品が美術館の壁に掛かった。自分の写真を見てもらえたことが嬉しかった。'
    body = respectful_observation(DRAFT, with_history(memo, prior), initial=True)
    assert '青い水筒' in body and 'ご自身の写真を見てもらえた' in body and '二人で写真を見て笑えた' in body
    for other in (prior.replace('美術館', '公民館'), prior.replace('並べ方', '選び方')):
        assert '以前は' not in respectful_observation(DRAFT, with_history(memo, other), initial=True)


@pytest.mark.parametrize('claim', ['とても温かい時間だったようですね。', '温かい気持ちになりましたね。',
                                   '聞いてとても嬉しかったのですね。', 'とても嬉しい時間でしたね。',
                                   'Emlisにもその温かい気持ちが伝わってきました。'])
def test_own_location_and_someone_elses_report_are_independent(claim):
    memo = 'いつも通り二人で食事ができて嬉しかったと、兄が電話で話してくれた。'
    action = 'その時、私は宿泊先にいた。'
    draft = '電話で聞いたのですね。' + claim
    body = respectful_observation(draft, diary(memo, action), initial=True)
    assert 'お兄さんが電話で、いつも通り二人で食事ができて嬉しかったと話してくれた' in body
    assert 'ご自身は宿泊先に' in body and claim not in body
    for other in (action.replace('私', '妹'), action + '私も温かい気持ちになった。', '「' + action + '」'):
        assert respectful_observation(draft, diary(memo, other), initial=True) == draft
    reaction = 'Emlisも温かい気持ちになりました。'
    assert respectful_observation(reaction, diary(memo, action), initial=True) == reaction


def test_denied_reconciliation_and_a_shared_activity_do_not_imply_progress():
    memo = 'まだ和解はしていない。それでも、いつもどおり二人で窓を開けられたのが嬉しかった。'
    draft = 'まだ和解していないけれど、大切な一歩ですね。'
    body = respectful_observation(draft, diary(memo), initial=True)
    assert 'まだ和解はしていない' in body and 'それでも、いつもどおり二人で窓を開けられた' in body
    assert '一歩' not in body
    for other in ('大切な一歩だと思った。' + memo, memo + 'というのは父の話だ。', '別のことが嬉しかった。' + memo):
        assert respectful_observation(draft, diary(other), initial=True) == draft


def test_an_invitation_needs_an_explicit_author_and_completed_action():
    memo = '声をかけるのをちょっとためらった。一緒に最後まで歌えたのが嬉しかった。'
    action = '練習のあと、僕からもう一度やろうと誘った。'
    draft = '勇気を出して誘えたんですね。一緒に歌えてとても嬉しかったのですね。'
    body = respectful_observation(draft, diary(memo, action), initial=True)
    assert 'ちょっとためら' in body and '練習のあと' in body and 'ご自身からもう一度やろうと誘った' in body
    assert '一緒に最後まで歌えた' in body and '勇気' not in body and 'とても' not in body
    for other in (action.replace('僕から', '姉から'), action.replace('誘った', '誘うつもりだった'), action + '誘ったのは弟だ。'):
        assert 'ご自身から' not in respectful_observation(draft, diary(memo, other), initial=True)


def test_distinct_actions_in_a_shared_activity_need_a_common_partner_and_clear_agent():
    memo = '囲碁の片付けの前に、姉が盤を出した。いつも通り二人で盤を囲んで笑えたのが嬉しかった。'
    previous = '姉と囲碁を打った。相手の次の手を自分で読めたことが嬉しかった。'
    body = respectful_observation(DRAFT, with_history(memo, previous), initial=True)
    assert '相手の次の手を自分で読めた' in body and '二人で盤を囲んで笑えた' in body
    for other in (previous.replace('姉', '妹'), previous.replace('囲碁', '麻雀'),
                  previous.replace('自分で', '弟が'), previous.replace('自分で', '')):
        assert '以前は' not in respectful_observation(DRAFT, with_history(memo, other), initial=True)


@pytest.mark.parametrize('claim', ['昨日までは一人で、今日は二人で見られたんですね。',
                                   '二人で見られたことが、とても大切なものとして伝わってきます。',
                                   '一緒に見られたことが大切に感じられたのですね。'])
def test_two_observations_cannot_supply_a_duration_or_value_judgment(claim):
    memo = '映画館で誘うのをためらった。いつもどおり二人で映画を見られたのが嬉しかった。'
    previous = '映画館に行った。一人で映画を見られたことが嬉しかった。'
    body = respectful_observation(claim, with_history(memo, previous), initial=True)
    assert '以前は、一人で映画を見られた' in body and '二人で映画を見られた' in body
    assert '昨日まで' not in body and '大切' not in body
    for other in (previous.replace('映画館', '自宅'), previous.replace('映画を', '芝居を')):
        assert '以前は' not in respectful_observation(claim, with_history(memo, other), initial=True)
    explicit = '昨日までは一人で見ることが大切だった。' + memo
    assert respectful_observation(claim, with_history(explicit, previous), initial=True) == claim


@pytest.mark.parametrize('alter', ['intact', 'answer', 'mismatch', 'later', 'wrong_id', 'eius', 'brief'])
def test_one_current_sentence_can_miss_a_verified_solo_and_shared_contrast(alter):
    memo = '体育館で声をかけるのを少しためらった。いつもどおり二人で体操を続けられたことがうれしかった。'
    old = '体育館で練習した。一人で体操を続けられたことがうれしかった。'
    draft = 'いつもどおり二人で体操を続けられたことがうれしかったのですね。'
    body = respectful_observation(draft, with_history(memo, old, alter), initial=True)
    if alter == 'intact':
        assert '以前は、一人で体操を続けられた' in body and '声をかけるのを少しためらったあと' in body
        assert 'いつもどおり二人で体操を続けられた' in body
        for other in (old.replace('体育館', '集会所'), old.replace('一人で', 'みんなで'), old.replace('続けられた', '教えた')):
            assert respectful_observation(draft, with_history(memo, other), initial=True) == draft
        prior_draft = '以前は一人で、今回は二人で体操を続けられたんですね。'
        assert respectful_observation(prior_draft, with_history(memo, old), initial=True) == prior_draft
    else:
        assert body == draft


def test_short_venue_requires_identical_direct_setting():
    memo = '食堂で誘うのをためらった。いつも通り二人で朝食を食べられたことが嬉しかった。'
    prior = '食堂で休んだ。一人で朝食を食べられたことが嬉しかった。'
    draft = '二人で朝食を食べられたのが嬉しかったのですね。'
    assert '以前は、一人で' in respectful_observation(draft, with_history(memo, prior), initial=True)
    for other in (prior.replace('食堂で', '大食堂で'), prior.replace('食堂で', '食堂の横で')):
        assert respectful_observation(draft, with_history(memo, other), initial=True) == draft


@pytest.mark.parametrize('lead, event, previous, reminder', [
    ('練習に誘うのを迷った', '今日もいつもどおり二人でコートを走れた',
     '最後までコートを走れた', '「今日も」'),
    ('今朝は声をかけるのを少しためらった', '普段どおり二人で動画を見て笑えた',
     '自分の動画を見てもらえた', 'Emlisも笑顔'),
    ('練習場で話しかけるのをちょっとためらった', '普段通りふたりで演奏を続けられた',
     '一人で演奏を続けられた', '「普段通り」、Emlisも'),
])
def test_prior_joy_does_not_erase_the_approach_to_todays_activity(lead, event, previous, reminder):
    old = 'リハーサルの前に動画の並べ方を考えた。' + previous + 'ことが嬉しかった。'
    memo = 'リハーサルのあとで動画を並べた。' + lead + '。' + event + 'ことが嬉しかった。'
    body = respectful_observation(DRAFT, with_history(memo, old), initial=True)
    assert previous.replace('自分の', 'ご自身の') in body
    assert lead in body and event in body and reminder in body
    assert '緊張' not in body and '元の関係' not in body and len(body) <= 125
    assert '以前は' not in respectful_observation(DRAFT, with_history(memo, old, 'mismatch'), initial=True)


@pytest.mark.parametrize('first', ['兄が声をかけるのをためらった', '誘うのをためらったと聞いた',
                                   '誘うのをためらった。昼食をとった', '誘うのをためらったかもしれない'])
def test_unrelated_or_indirect_hesitation_is_not_a_personal_lead_in(first):
    past = '発表会場で練習した。一人で合唱曲を歌えたことがうれしかった。'
    memo = '発表会場で練習した。' + first + '。いつもどおり二人で合唱曲を歌えたのが嬉しかった。'
    result = respectful_observation(DRAFT, with_history(memo, past), initial=True)
    assert 'ためらったあと' not in result


def test_elapsed_tension_cannot_be_inferred_from_reconciliation_and_joy():
    memo = ('今朝は稽古場で声をかけるのをためらって緊張した。森さんと仲直りした。'
            'いつもどおり二人で同じところで笑えたのがうれしかった。')
    draft = '緊張が、仲直りして一緒に笑えたことで、喜びへと変わったのですね。'
    body = respectful_observation(draft, diary(memo), initial=True)
    assert '緊張した' in body and '森さんと仲直りした' in body and '同じところで笑えた' in body
    assert 'Emlisも笑顔' in body and '変わった' not in body
    for altered in (memo.replace('今朝は', '母が'), memo.replace('仲直りした', '仲直りできなかった'),
                    memo.replace('仲直りした', '仲直りしたと聞いた'), memo + '緊張が喜びに変わった。',
                    memo + 'というのは妹の話だ。'):
        assert respectful_observation(draft, diary(altered), initial=True) == draft
    for faithful in ('緊張したことも仲直りしたこともあったのですね。', '緊張が喜びに変わったとは書かれていませんね。'):
        assert respectful_observation(faithful, diary(memo), initial=True) == faithful


def test_a_new_shared_experience_is_not_a_change_in_what_brings_joy():
    memo = '工作室で制作に誘うのを迷った。いつも通り二人で絵具の色をきれいに合わせられたのが嬉しかった。'
    old = '工作室で試作をした。絵具の色の違いを自分で見分けられたことが嬉しかった。'
    draft = '昨日は色の違いを見分ける喜びで、今日は合わせる喜びへと変化していますね。'
    body = respectful_observation(draft, with_history(memo, old), initial=True)
    assert '絵具の色の違いを自分で見分けられた' in body and '制作に誘うのを迷ったあと' in body
    assert '二人で絵具の色をきれいに合わせられた' in body and '変化' not in body
    assert '「きれいに」' in body and 'Emlis' in body
    for different in (old.replace('工作室', '準備室'), old.replace('絵具', '色鉛筆'),
                      old.replace('自分で', '友人が')):
        assert respectful_observation(draft, with_history(memo, different), initial=True) == draft
    for altered in ('wrong_id', 'mismatch', 'brief', 'answer', 'eius'):
        assert respectful_observation(draft, with_history(memo, old, altered), initial=True) == draft


def test_pause_before_speaking_and_pause_before_inviting_do_not_establish_an_invitation():
    past = '調理室で練習した。一人で生地を伸ばせたことがうれしかった。'
    draft = '昨日までは一人で、今日は二人で生地を伸ばせたんですね。'

    def read(lead):
        note = '調理室で' + lead + 'のを少しためらった。いつもどおり二人で生地を伸ばせたことがうれしかった。'
        return respectful_observation(draft, with_history(note, past), initial=True)

    speaking, inviting = read('声をかける'), read('誘う')
    assert '声をかけるのを少しためらったあと、いつもどおり二人で生地を伸ばせたこと' in speaking
    assert '誘うのを少しためらったあと、「いつもどおり二人で生地を伸ばせた」' in inviting
    for body in (speaking, inviting):
        assert '一人で生地を伸ばせた' in body and '二人で生地を伸ばせた' in body
        assert 'Emlis' in body and 'うれし' in body.split('Emlis')[1]
        assert not any(claim in body for claim in ('昨日まで', '声をかけた', '誘った', '勇気', '喜びたいです'))


@pytest.mark.parametrize('report', ['綴られています。', 'つづられています。', '書かれています。'])
def test_restore_the_writers_routine_only_from_the_same_verified_activity(report):
    memo = '体育館で誘うのを少しためらった。いつも通り二人でダンスを踊れたことがうれしかった。'
    old = '体育館で練習した。一人でダンスを踊れたことがうれしかった。'
    draft = '昨日は一人で踊れたのがうれしかったのですね。今日は二人で踊れたのがうれしかったと' + report
    body = respectful_observation(draft, with_history(memo, old), initial=True)
    assert '以前は、一人でダンスを踊れた' in body and '誘うのを少しためらった' in body
    assert '「いつも通り二人でダンスを踊れた」' in body and 'Emlis' in body and report not in body
    for prior in (old.replace('体育館', '公民館'), old.replace('踊れた', '見られた'),
                  old.replace('一人で', '兄が一人で'), old + 'というのは作り話だ。'):
        assert respectful_observation(draft, with_history(memo, prior), initial=True) == draft
    for altered in ('wrong_id', 'mismatch', 'brief', 'answer', 'later', 'eius'):
        assert respectful_observation(draft, with_history(memo, old, altered), initial=True) == draft
    for clear in ('一人で踊れた喜びと、今回は二人で踊れた喜びがあったんですね。',
                  '一人で踊れた喜びと、いつも通り二人で踊れた喜びが' + report,
                  draft + 'Emlisも笑顔になりました。'):
        assert respectful_observation(clear, with_history(memo, old), initial=True) == clear
