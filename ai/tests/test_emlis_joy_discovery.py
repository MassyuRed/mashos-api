"""An observation can attend to a discovery without marking it as a milestone."""
from dataclasses import replace
import json

import pytest

from test_emlis_joy_context import context, guide


_PAIR = dict(memo='ステンドグラス、光の加減で羽が緑に見える。見直すと面白い。',
             event='完成した蝶を窓際に置いた。', previous='ステンドグラスの蝶の羽に青いガラスを使った。',
             action='窓辺で色を確かめた。')


@pytest.mark.parametrize('level,tone', [('weak', '控えめ'), ('medium', '強調は加え'), ('strong', '一緒に')])
@pytest.mark.parametrize('single', [False, True])
def test_focus_on_detail_and_response_only_when_bound(level, tone, single):
    source, request = context(**_PAIR, single=single, strength=level)
    cue = guide(source, request)
    assert cue and '細部' in cue and tone in cue
    assert ('別の日' in cue) != single
    assert not any(word in cue for word in ('蝶', '窓', 'ステンドグラス', 'ガラス', '緑', '青い'))
    assert json.loads(request.material_json) == source


@pytest.mark.parametrize('change', [
    dict(previous='別の日に写真を撮った。'), dict(previous='妹がステンドグラスを作った。'),
    dict(action='今日は確認する予定。'), dict(action='後で確かめたい。'), dict(same_day=True),
    dict(memo='ステンドグラスの色が違う。そう言われた。'),
    dict(memo='「ステンドグラスの色が面白い」と姉が言った。そばで聞いた。'),
    dict(memo='ステンドグラスの色が面白い。でも気に入らなかった。'),
    dict(memo='ステンドグラスの変化には気づかなかった。次は別の色。'),
    dict(event='これは見本だった。'), dict(event='ヒビが入って悲しかった。'),
    dict(event='部屋で姉が色を確かめた。'), dict(event='命令を出した。'),
    dict(event='窓辺で見るつもりだった。'), dict(memo='色の加減が面白い。'),
    dict(memo='明日はステンドグラスが見える。色の加減が面白い。'),
    dict(memo='ステンドグラス、光が強く見える。少し嫌だった。'),
    dict(memo='ステンドグラスの台詞。色が面白い。'),
])
def test_keep_other_meanings_and_unrelated_context_with_full_writer(change):
    assert not guide(*context(**dict(_PAIR, **change)))


@pytest.mark.parametrize('field', ['current_answers', 'prior_answers', 'interpretation_corrections',
                                   'user_frame_feedback', 'response_purpose', 'watashi_map_reception',
                                   'kokoro_comparison'])
def test_do_not_replace_the_response_to_more_information(field):
    source, request = context(**_PAIR)
    source[field] = [{}]
    assert not guide(source, replace(request, material_json=json.dumps(source)))


@pytest.mark.parametrize('index', [0, 1])
def test_updated_or_private_material_cannot_enable_the_comparison(index):
    source, request = context(**_PAIR)
    writer = json.loads(request.writer_material_json)
    writer['records'][index]['active_fields'][0]['text'] = '別の記録'
    assert not guide(source, replace(request, writer_material_json=json.dumps(writer)))
    row = source['past_user_records'][0]['original'] if index else source['current']
    row['is_secret'] = True
    assert not guide(source, replace(request, material_json=json.dumps(source)))


@pytest.mark.parametrize('level,tone', [('weak', '少しうれしい'), ('medium', '強調は加えず'), ('strong', 'とてもうれしい')])
def test_an_unchanged_activity_does_not_prove_stronger_feelings(level, tone):
    case = dict(memo='細い線まできれいに出てうれしい。', event='紙に木版画を刷った。',
                previous='外枠が出ただけでもうれしかった。', action='紙に木版画を刷った。', strength=level)
    cue = guide(*context(**case))
    assert cue and tone in cue and '別の日' in cue and '増減' in cue
    assert '木版画' not in cue and '外枠' not in cue
    one = guide(*context(**case, single=True))
    assert one and tone in one and '以前' not in one
    for change in (dict(action='紙に絵を描いた。'), dict(memo='線まできれいに出てうれしくない。'),
                   dict(previous='妹がそんなことを言ってうれしかった。'), dict(event='紙に木版画を刷りたかった。')):
        assert not guide(*context(**dict(case, **change)))


@pytest.mark.parametrize('event', ['昨日は朝食の準備', '今日は自分で演奏会の予約', '今回は洋服の買い物'])
@pytest.mark.parametrize('tense', ['い', 'かった'])
def test_recomposed_degree_belongs_to_the_same_completed_event(event, tense):
    from cocolon_meaning_experience_engine.diary_attribution import _intensity
    from cocolon_meaning_experience_engine.observation_voice import receive_joy
    record = dict(memo=event + 'ができてうれし' + tense + '。', memo_action='帰りに切手を買った。',
                  emotions=['喜び'], emotion_details=[dict(type='喜び', strength='strong')])
    reply = receive_joy(record, '自信がついたのですね。', [])
    assert reply.startswith(event + 'ができて、とてもうれし' + tense + 'のですね。')
    assert not _intensity(record, reply)
    other_tense = 'かった' if tense == 'い' else 'い'
    for other in (reply.replace(event, '発送の手続き'), reply.replace(tense + 'のですね', other_tense + 'のですね')):
        assert _intensity(record, other) == other.replace('とても', '')
    for level in ('weak', 'medium'):
        changed = dict(record, emotion_details=[dict(type='喜び', strength=level)])
        assert _intensity(changed, reply) == reply.replace('とても', '')


@pytest.mark.parametrize('single', [True, False])
def test_someone_elses_success_is_not_a_second_reason_for_joy(single):
    case = dict(memo='すごいって言ったのは兄。僕は久しぶりに二人で滑れたのがうれしい。',
                event='兄が難しい技を決めた。', strength='strong', single=single,
                previous='海がきれいだった。', action='母と旅行した。')
    cue = guide(*context(**case))
    assert cue and '二文目' in cue and 'とてもうれしい' in cue and '滑れた' not in cue
    for change in (dict(event='私が難しい技を決めた。'), dict(event='兄が言ったそうだ。'),
                   dict(memo='すごいって言ったのは兄。私はうれしくなかった。'),
                   dict(memo='すごいって言ったのは兄。私は指示に従ったのがうれしい。')):
        assert not guide(*context(**dict(case, **change)))
    if not single:
        assert not guide(*context(**dict(case, action='兄と旅行した。')))
    source, req = context(**case)
    source['current']['is_secret'] = True
    assert not guide(source, replace(req, material_json=json.dumps(source)))
