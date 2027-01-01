"""Respond to the shared experience without inferring who approached whom."""
from dataclasses import replace

import pytest

from cocolon_meaning_experience_engine.kokoro_history import shared_joy_comparison
from test_emlis_joy_graph_focus import _selection
from test_emlis_ordinary_scene import diary, respectful_observation, with_history


_DRAFT = '緊張を乗り越えて、仲直りできたのですね。'


def _reply(req):
    body = respectful_observation(_DRAFT, req, initial=True)
    assert 'Emlis' in body and 'こうして聞かせて' not in body
    assert all(s not in body for s in ('緊張', '仲直り', '声をかけた', '誘った', 'からこそ'))
    assert respectful_observation(body, req, initial=True) == body
    return body


@pytest.mark.parametrize('act,focus', [
    ('笛を吹けた', '音を思い浮かべ'), ('曲を歌えた', '歌声を思い浮かべ'),
    ('木箱を組み立てられた', '一緒に組み立てる時間'), ('布をゆっくり織れた', '「ゆっくり」'),
    ('本を最後まで読めた', '「最後まで」'), ('ゲームを楽しめた', '「楽しめた」'),
])
@pytest.mark.parametrize('brief', [False, True])
def test_the_whole_activity_changes_the_response(act, focus, brief):
    lead = '集会所で声をかけるのを少しためらった'
    activity = 'いつもどおり二人で' + act
    memo = f'{lead}。{activity}ことがうれしかった。'
    body = _reply(replace(diary(memo), brief_free_turn=brief))
    assert lead in body and activity in body and focus in body
    assert '一人で' not in body and body.count('。') <= 2
    assert ('一緒に組み立てる' in body) == (body.index(activity) < body.index(lead))


@pytest.mark.parametrize('act', ['琴を運べた', '笛を磨けた', 'シャボン玉を吹けた', '水を弾けた'])
def test_neither_an_instrument_nor_an_ambiguous_verb_supplies_a_sound(act):
    memo = f'演奏室で声をかけるのを迷った。普段どおりふたりで{act}ことがうれしかった。'
    body = _reply(with_history(memo, '演奏室で練習した。一人で琴を弾けたことがうれしかった。'))
    assert 'ふたりで' + act in body
    assert all(s not in body for s in ('音', '歌声', '奏で', '一人で', '弾けたとき'))


def test_receiving_the_music_does_not_turn_solo_into_a_duet_or_a_cause():
    memo = '講堂で話しかけるのを少しためらった。いつもどおり二人でギターを弾けたのが嬉しかった。'
    prior = '講堂で練習した。一人でギターを弾けたことがうれしかった。'
    body = _reply(with_history(memo, prior))
    assert body.index('一人でギターを弾けた') < body.index('ためらった') < body.index('二人でギターを弾けた')
    assert '音を思い浮かべ' in body
    assert all(s not in body for s in ('昨日', '合奏', 'そろ', '合わせ', '聴こえ', 'おかげ'))
    other = _reply(with_history(memo, prior.replace('弾けた', '運べた')))
    assert '一人で' not in other and '音を思い浮かべ' in other


def test_an_unfinished_activity_does_not_supply_a_highlight():
    memo = '図書室で声をかけるのを迷った。いつもどおり二人で本を最後まで読めずに終わったのが嬉しかった。'
    body = _reply(diary(memo))
    assert '読めずに終わった' in body and '「最後まで」' not in body


@pytest.mark.parametrize('strength,level', [('weak', '少し'), ('strong', 'とても')])
def test_selection_belongs_to_the_writers_experience(strength, level):
    memo = '今朝は講堂で声をかけるのを迷った。いつも通りふたりで歌を歌えたのが嬉しかった。'
    body = _reply(diary(memo, strength=strength))
    assert f'歌を歌えたことが、{level}うれしかったんですね。' in body
    assert '今朝は講堂で声をかけるのを迷った' in body and body.count('今朝') == 1
    assert '歌声' not in body


def test_only_the_selection_survives_when_the_chart_and_music_differ():
    chart, source, draft = _selection('工房で声をかけるのを迷った', '笛を吹けた', prior='笛を作れた')
    body = shared_joy_comparison(chart, source, draft)
    assert '今回より一段強く' in body and '二人で笛を吹けたときの音を思い浮かべ' in body
    assert '一人で' not in body and '作れた' not in body
    assert shared_joy_comparison(chart, replace(source, eius_reread=True), draft) is None


@pytest.mark.parametrize('past_action', ['苗を植えられた', '苗を買えた'])
def test_category_is_not_evidence_of_an_ongoing_pursuit(past_action):
    import json
    current = '花壇で声をかけるのを少しためらった。いつもどおり二人で苗を植えられたことがうれしかった。'
    req = with_history(current, '花壇で練習した。一人で' + past_action + 'ことがうれしかった。')
    writer, source = json.loads(req.writer_material_json), json.loads(req.material_json)
    for r in writer['records']:
        r['metadata']['category'] = ['趣味']
    source['current']['category'] = source['past_user_records'][0]['original']['category'] = ['趣味']
    req = replace(req, material_json=json.dumps(source), writer_material_json=json.dumps(writer))
    draft = '趣味で取り組んでいる花壇のことで、昨日は一人で苗を植えられたことがうれしかったのですね。今日は二人で苗を植えられたのですね。'
    body = respectful_observation(draft, req, initial=True)
    assert '趣味' not in body and '昨日' not in body and '二人で苗を植えられた' in body
    assert ('一人で苗を植えられた' in body) == (past_action == '苗を植えられた')


def test_previous_practice_does_not_turn_the_current_event_into_practice():
    import json
    current = '練習室で声をかけるのを少しためらった。いつもどおり二人で三味線を弾けたのがうれしかった。'
    req = with_history(current, '練習室で練習した。一人で三味線を弾けたことがうれしかった。')
    writer, source = json.loads(req.writer_material_json), json.loads(req.material_json)
    for r in writer['records']:
        r['metadata']['category'] = ['趣味']
    source['current']['category'] = source['past_user_records'][0]['original']['category'] = ['趣味']
    req = replace(req, material_json=json.dumps(source), writer_material_json=json.dumps(writer))
    draft = '趣味の三味線の練習で、昨日は一人で弾けたことがうれしかったのですね。今日は練習室で二人で弾けたんですね。'
    body = respectful_observation(draft, req, initial=True)
    assert '一人で三味線を弾けた' in body and '二人で三味線を弾けた' in body
    assert all(t not in body for t in ('の練習', '昨日', '今日', '趣味'))


@pytest.mark.parametrize('history', [None, '模型を作れた', '模型を運べた'])
def test_shared_activity_does_not_mean_finished(history):
    memo = '工作室で声をかけるのを少しためらった。いつもどおり二人で模型を作れたことがうれしかった。'
    req = diary(memo) if not history else with_history(memo, f'工作室で練習した。一人で{history}ことがうれしかった。')
    body = respectful_observation('いつもどおり二人で模型を完成させられたんですね。', req, initial=True)
    assert '完成' not in body and '二人で模型を作れた' in body
    assert ('一人で模型を作れた' in body) == (history == '模型を作れた')


@pytest.mark.parametrize('prior', [False, True])
def test_dont_let_yesterdays_music_replace_todays_listener(prior):
    memo = '父の鼻歌が聞こえてきて、ちょっとうれしかった。あの人が歌ってるの久しぶりに聞いたな。'
    draft = 'ピアノの練習で、左手がつられずに弾けるようになって嬉しいですね。'
    req = diary(memo, 'ピアノを弾いてたら、隣の部屋から同じメロディーが聞こえた。', strength='weak', history=prior)
    body = respectful_observation(draft, req, initial=True)
    assert all(s in body for s in ('お父さんの鼻歌', 'ちょっとうれしかった', '久しぶり'))
    assert '左手' not in body
    assert respectful_observation(body, req, initial=True) == body
    for changed in (replace(req, eius_reread=True), replace(req, eius_context_json='{}')):
        assert respectful_observation(draft, changed, initial=True) == draft


@pytest.mark.parametrize('history', [False, True])
@pytest.mark.parametrize('degree', ['少し', 'ちょっと'])
def test_weak_current_appraisal_stays_attached_to_the_authored_action(degree, history):
    memo = f'隣の人が私の弾き方をまねしてて、{degree}うれしかった。'
    action = '演奏会で隣の人が同じ手つきで演奏した。'
    draft = '演奏会で練習の成果が出て、とても嬉しい気持ちになりましたね。'
    request = diary(memo, action, strength='weak', history=history)
    if history:
        import json
        writer = json.loads(request.writer_material_json)
        assert respectful_observation(draft, request, initial=True) == draft
        writer['records'][1]['active_state'] = 'RESOLVED'
        request = replace(request, writer_material_json=json.dumps(writer))
    result = respectful_observation(draft, request, initial=True)
    assert '成果' not in result and 'とても' not in result and degree in result and 'まねしていて' in result
    assert respectful_observation(result, request, initial=True) == result
    assert respectful_observation(draft, replace(request, eius_reread=True), initial=True) == draft
    assert respectful_observation(draft, diary(memo, action, strength='strong'), initial=True) == draft


def test_waiting_preserves_duration_and_degree_without_anticipation():
    memo = '私は待っていた楽譜が届いてちょっと嬉しかった。'
    action = '注文していた楽譜が届いた。'
    draft = 'ずっと待っていた楽譜が届いて、少し心が弾むような嬉しい気持ちになれたのですね。'
    request = diary(memo, action, strength='weak')
    reply = respectful_observation(draft, request, initial=True)
    assert reply == '待っていた楽譜が届いて、ちょっと嬉しかったんですね。'
    assert respectful_observation(reply, request, initial=True) == reply
    for changed in (memo.replace('待って', 'ずっと待って'), memo.replace('私は', '妹は'),
                    memo.replace('届いて', '届くと聞いて'), memo + '今のは冗談。'):
        assert respectful_observation(draft, diary(changed, action, strength='weak'), initial=True) == draft


@pytest.mark.parametrize('topic,kind', [('星座', '名前'), ('野鳥', '名前'), ('地名', '読み方')])
def test_discovery_does_not_replace_recognition(topic, kind):
    memo = f'図鑑を開かなくても{topic}の{kind}が分かって、ちょっとうれしかった。'
    action = f'散歩の途中で珍しい{topic}を見つけた。'
    draft = f'図鑑を使わずに{topic}を見つけられたことに、ささやかな喜びを感じたのですね。'
    req = diary(memo, action, strength='weak')
    reply = respectful_observation(draft, req, initial=True)
    assert f'{topic}の{kind}が分かって、ちょっとうれしかった' in reply
    assert '図鑑を開かなくても' in reply and '見つけ' not in reply
    faithful = f'図鑑なしで{topic}の{kind}が分かって、少し嬉しかったのですね。'
    assert respectful_observation(faithful, req, initial=True) == faithful
    assert respectful_observation(draft, replace(req, eius_context_json='{}'), initial=True) == draft


def _supplies(alter, *, example=None):
    import json
    memo = '私は自分で縫ったポケットに鍵がぴったり収まったのが少しうれしかった。'
    action = '手作りのトートバッグに内ポケットを付けて、家の鍵を入れてみた。'
    if alter == 'use':
        action += '前の布を使った。'
    if example:
        memo, action, earlier = example
    req = diary(memo, action, strength='medium' if example else 'weak', history=alter != 'alone')
    if alter == 'alone':
        return req
    previous = (diary('明日は何を作ろう。', earlier) if example else
                diary('探していた布が見つかってうれしい！', '手芸店でトートバッグ用の布を買った。'))
    source = json.loads(req.material_json)
    writer = json.loads(req.writer_material_json)
    source['current_input_id'] = 'current'
    writer['source_context_version'] = 'bound_field_and_answer_context.v1'
    old = json.loads(previous.material_json)['current']
    view = json.loads(previous.writer_material_json)['records'][0]
    view['scope'] = 'PAST_RECORD'
    writer['records'][1] = view
    source['current']['created_at'] = writer['records'][0]['metadata']['created_at'] = '2026-12-29T05:00:00+00:00'
    old['created_at'] = view['metadata']['created_at'] = ('2026-12-30' if alter == 'future' else '2026-12-20') + 'T05:00:00+00:00'
    source['past_user_records'][0].update(original=old, answers=['違う'] if alter == 'answer' else [])
    if alter == 'hidden':
        old['is_secret'] = True
    if alter == 'source':
        view['active_fields'][1]['text'] = '別の物を買った。'
    return replace(req, material_json=json.dumps(source), writer_material_json=json.dumps(writer),
                   brief_free_turn=alter == 'brief', eius_record_ids=('other',) if alter == 'wrong-id' else ('prior',))


def test_prior_purchase_is_not_subsequent_use():
    req = _supplies('ok')
    draft = '探していた布を使って、内ポケットが完成したのですね。鍵が収まったのが嬉しかったのですね。'
    reply = respectful_observation(draft, req, initial=True)
    assert 'トートバッグ用の布を買った' in reply and '鍵がぴったり収まったのが「少しうれしかった」' in reply
    assert 'Emlisもうれしくなりました' in reply
    assert '使' not in reply and '完成' not in reply
    assert respectful_observation(reply, req, initial=True) == reply
    for alter in ('brief', 'future', 'wrong-id', 'answer', 'hidden', 'source', 'use'):
        assert respectful_observation(draft, _supplies(alter), initial=True) == draft
    req = _supplies('alone')
    draft = '手作りのトートバッグに縫い付けたポケットへ鍵がぴったり収まったのは嬉しい瞬間でしたね。'
    reply = respectful_observation(draft, req, initial=True)
    assert '布' not in reply and '少しうれしかった' in reply


@pytest.mark.parametrize('obj,device', [('卵焼き', '銅の卵焼き器'), ('クッキー', '星のクッキー型')])
def test_an_earlier_purchase_is_not_proof_of_the_tool_used(obj, device):
    memo = '切ったときに模様が真ん中に来てたのがうれしい。端っこまでちゃんとぐるぐる。'
    action = f'朝、{obj}を焼いてお弁当に詰めた。'
    earlier = f'ずっと気になってた{device}を買った。'
    draft = f'{device}を使って、{obj}が理想通りにできたのですね。'
    req = _supplies('ok', example=(memo, action, earlier))
    result = respectful_observation(draft, req, initial=True)
    assert '真ん中に来ていた' in result and 'ぐるぐる' in result and 'Emlis' in result
    assert obj in result and device not in result and '理想' not in result
    assert respectful_observation(result, req, initial=True) == result
    for fields in [(memo, action + f'{device}を使った。', earlier),
                   (memo, action, '友達のプレゼントを買った。'),
                   ('妹が' + memo, action, earlier)]:
        assert respectful_observation(draft, _supplies('ok', example=fields), initial=True) == draft
