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


@pytest.mark.parametrize('alter', ['intact', 'brief', 'different', 'answer', 'mismatch', 'later', 'wrong_id', 'eius'])
def test_only_an_admitted_earlier_record_can_supply_a_distinct_reason(alter):
    previous = '写真の並べ方が決まった。自分の写真を見てもらえたことが嬉しかった。'
    if alter == 'different':
        previous = previous.replace('写真の並べ方', '展示の会場')
    req = diary(history=True)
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
