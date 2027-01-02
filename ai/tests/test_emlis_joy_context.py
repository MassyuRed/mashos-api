"""Synthetic checks for attribution, intensity, tentative conclusions and elapsed time."""
from dataclasses import replace
import json

import pytest

from cocolon_meaning_experience_engine.joy_context import prompts, receive
from cocolon_meaning_experience_engine.kokoro_history import SOURCE_CONTEXT_VERSION
from test_emlis_personal_detail import pair


_NOTE = 'その字のよさを分かってくれる人がいて、ちょっとうれしかった。'
_EVENT = '看板を見て友達が「ここがいいね」って。'
_PAST = '手書きの看板を一枚撮った。'
_COMPARISON = '先ほどは手書きの看板を撮りましたが、今日は友達と一緒でしたね。'


def context(memo=_NOTE, event=_EVENT, strength='weak', *, single=False, same_day=False,
            previous='文字の形が好きだな。', action=_PAST):
    source, request = pair(memo, event, previous, action)
    writer = json.loads(request.writer_material_json)
    writer['source_context_version'] = SOURCE_CONTEXT_VERSION
    for i, row in enumerate([source['current'], source['past_user_records'][0]['original']]):
        day = 12 if same_day or not i else 11
        row.update(created_at=f'2026-12-{day}T03:00:00Z', category=['趣味'])
        if not i:
            row['emotion_details'][0]['strength'] = strength
        writer['records'][i]['metadata'].update({k: row[k] for k in ('created_at', 'category', 'emotion_details')})
    if single:
        source.pop('past_user_records')
        writer['records'].pop()
        request = replace(request, eius_record_ids=())
    return source, replace(request, material_json=json.dumps(source), writer_material_json=json.dumps(writer))


def guide(source, request):
    messages = [dict(role='system', content='before'), dict(role='user', content=request.writer_material_json)]
    result = prompts(messages, source, request)
    assert messages[0]['content'] == 'before'
    if result:
        assert result[1] == messages[1]
        return result[0]['content']


@pytest.mark.parametrize('single', [True, False])
def test_intensity_without_new_sources(single):
    source, request = context(single=single)
    cue = guide(source, request)
    assert cue and '程度' in cue and ('以前' in cue) != single
    assert not any(word in cue for word in ('友達', '看板', '手書き'))
    assert json.loads(request.material_json) == source


@pytest.mark.parametrize('variant', [
    dict(strength='medium'), dict(strength='strong'), dict(memo='分かってくれる人がいてちょっとうれしくない。'),
    dict(memo='姉は「同じところがちょっとうれしい」と言っていた。'), dict(memo='今日はちょっとうれしい。'),
    dict(memo='好みが違うけれど、すごくうれしい。'), dict(event='看板の前で写真を撮った。'),
    dict(event='看板を見て「ここがいいね。'), dict(same_day=True),
    dict(event='「いいね」と言ったそうだ。', memo='同じところが好きだそうだ。少しうれしい。'),
])
def test_only_explicit_small_shared_joy(variant):
    assert not guide(*context(**variant))


@pytest.mark.parametrize('field', [
    'current_answers', 'prior_answers', 'interpretation_corrections', 'user_frame_feedback',
    'watashi_map_reception', 'response_purpose', 'kokoro_comparison',
])
def test_answers_comparisons_and_corrections_keep_their_own_author(field):
    source, request = context()
    source[field] = [{}]
    assert not guide(source, request)
    assert not receive(_COMPARISON, source, request)


@pytest.mark.parametrize('change', [
    dict(eius_context_json='{}'), dict(eius_reread=True), dict(eius_record_ids=('other',)),
    dict(writer_material_json=None), dict(long_entry=True),
])
def test_unavailable_or_different_source(change):
    source, request = context()
    assert not guide(source, replace(request, **change))


@pytest.mark.parametrize('position', [0, 1])
@pytest.mark.parametrize('field', ['created_at', 'memo_action', 'memo', 'category', 'emotion_details', 'is_secret'])
def test_check_both_views(position, field):
    source, request = context()
    row = source['past_user_records'][0]['original'] if position else source['current']
    row[field] = True if field == 'is_secret' else 'different'
    request = replace(request, material_json=json.dumps(source))
    assert not guide(source, request)
    assert not receive(_COMPARISON, source, request)


def test_first_time_requires_shared_activity():
    event = '今日は初めてギターの最後まで弾けた。'
    assert '初めて' in guide(*context('やった！', event, 'strong', action='ギターを少し弾いた。'))
    assert not guide(*context('やった！', event, 'strong'))
    assert not guide(*context('やった！', '弟が' + event, 'strong', action='ギターを少し弾いた。'))


def test_choice_is_tentative():
    assert 'かも' in guide(*context('青にして正解だったかも。', '窓に紙を貼った。', 'medium'))
    assert not guide(*context('青にして正解だった。', '窓に紙を貼った。', 'medium'))
    assert not guide(*context('青にして正解だったかも。', '窓に紙を貼った。', 'medium', single=True))


def test_a_reference_to_the_previous_day_needs_an_exclusive_detail():
    assert receive(_COMPARISON, *context()) == _COMPARISON.replace('先ほど', '以前')
    assert not receive(_COMPARISON, *context(same_day=True))
    assert not receive(_COMPARISON, *context(event='手書きの看板を一枚撮った。'))
    assert not receive(_COMPARISON, *context(previous='さっき写真を撮った。'))
    assert not receive('「' + _COMPARISON + '」という話ですね。', *context())
    assert not receive('先ほどは手書きの看板を撮りましたね。', *context())


def test_do_not_change_words_inside_a_quote():
    text = '「ここがいいね」という言葉に、あなたの感性が重なりましたね。'
    assert receive(text, *context()) == text.replace('あなたの', 'ご自身の')
    assert not receive(text.replace('いいね', 'いいですよね'), *context())
    quoted = '「あなたの看板が好き」という言葉が心に残ったのですね。'
    assert not receive(quoted, *context(event='友達が「あなたの看板が好き」って。'))


def test_an_admitted_draft_does_not_decide_for_the_writer():
    memo = 'きれいに刷れてうれしい。深緑の紙を選んで正解だったかも。'
    event = '深緑の紙に鳥を刷った。'
    first = '深緑の紙に鳥が映えますね。'
    draft = first + 'この色を選んで正解でしたね。'
    material = context(memo, event, 'medium', single=True)
    expected = first + '「深緑の紙を選んで正解だったかも」と感じられたのですね。'
    assert receive(draft, *material) == expected
    assert not receive(expected, *material)
    assert not receive(draft.replace('深緑', '青色'), *material)
    assert not receive(draft, *context(memo.replace('かも', ''), event, 'medium'))
    assert not receive(draft, *context('友達は' + memo, event, 'medium'))
    assert not receive(draft + 'また楽しみですね。', *material)


def test_a_bare_reaction_after_a_scene_keeps_both_fields():
    from cocolon_meaning_experience_engine.joy_context import quiet_scene

    note = 'タイルに落ちた影が青い鳥みたいに見えた。少しうれしかった。'
    event = '窓を少し開けて影を写真に撮った。'
    source, request = context(note, event, single=True)
    assert quiet_scene(source['current'])
    assert 'その景色' in guide(source, request)
    assert '青い鳥' not in guide(source, request)
    assert '今回の本人' in guide(*context(note, event, previous='こんなに笑ったことある？'))
    for other in ('少しうれしかった。', '姉が' + note, '「' + note + '」だそうだ。', 'もしも' + note,
                  '駅で大きな声が聞こえた。少しうれしかった。'):
        assert not quiet_scene(context(other, event)[0]['current'])
    assert not guide(*context(note, event, previous='命令を出した？'))
    assert not guide(*context(note, event, strength='medium'))
    source['current']['is_secret'] = True
    assert not quiet_scene(source['current'])


def test_separate_an_earlier_offer_from_the_person_who_made_the_object():
    prior = '母が私の編んだマフラーを着けてくれるって。'
    earlier = '母から撮影の準備を頼まれた。返事は待ってもらった。'
    note = '係が決まってうれしい。花のある場所で撮りたかった。'
    event = '母に撮影の準備をすると返事した。'
    def cue(before=prior, action=earlier, **changes):
        return guide(*context(note, event, 'medium', previous=before, action=action, **changes)) or ''
    assert '行動欄' in cue() and 'マフラー' not in cue()
    assert not cue(single=True)
    assert not cue(before='母が編んだマフラーを見せてもらった。')
    assert not cue(action='母から配達を頼まれた。返事は待ってもらった。')
    assert not cue(action=earlier.replace('母', '妹'))
    assert not cue(same_day=True)


@pytest.mark.parametrize('limit', ['初めて', 'もう一度'])
def test_current_result_has_no_borrowed_degree(limit):
    note = f'今日は布を{limit}染めることができた。端まで染まったのがうれしい。'
    event = '木綿の布を洗った。'
    earlier = '木綿の布を染めた。'
    prior = '昨日は失敗したけど、今日はきれいな色が出た！'
    def cue(action=earlier, **changes):
        return guide(*context(note, event, 'medium', previous=prior, action=action, **changes)) or ''
    assert '今回の思考欄' in cue() and '強調' in cue()
    assert ('行動欄' in cue()) == (limit == '初めて')
    assert not cue(action='近所を散歩した。')
    assert not cue(action='母が' + earlier)
    assert not cue(single=True)
    assert not cue(same_day=True)


@pytest.mark.parametrize('single', [True, False])
def test_a_recording_contains_a_voice_not_just_a_performance(single):
    event = '発表会の録画を再生した。'
    note = '終演後にヒロの「この場面好き」が小さく録れてた。つい笑っちゃった。'
    def prompt(memo, action=event):
        return guide(*context(memo, action, 'medium', single=single)) or ''
    assert '再生したもの' in prompt(note)
    assert 'ヒロ' not in prompt(note)
    assert not prompt(note, '楽器を片付けた。')
    assert not prompt(note.replace('録れてた', '録れてなかった'))
    assert not prompt(note.replace('この場面好き', '指示を聞いて'))
    assert not prompt(note.replace('ヒロの', '私の'))


@pytest.mark.parametrize('single', [True, False])
def test_separate_a_preview_from_handing_over_the_object(single):
    event = '昨日は母に画像だけ送ったけど、今日は母に自分で作った皿を渡した。'
    note = '母がさっそくお菓子を並べてくれてうれしかった。'
    def prompt(action):
        return guide(*context(note, action, 'medium', single=single)) or ''
    assert '直接手渡したもの' in prompt(event)
    assert not prompt(event.replace('今日は母に', '今日は祖母に'))
    assert not prompt(event.replace('渡した。', '渡したかった。'))
    assert not prompt(event.replace('皿を', '皿の写真を'))


@pytest.mark.parametrize('single', [True, False])
def test_finder_is_not_the_one_looking(single):
    memo = 'あ、見えた！少し嬉しい。'
    event = '妹が見つけた小鳥を双眼鏡で見た。'
    def cue(action):
        return guide(*context(memo, action, single=single, previous='羽まで見えた。',
                              action='自分が見つけた小鳥を妹に見せた。')) or ''
    assert '見つけたのは相手' in cue(event)
    assert not cue(event.replace('妹が', '私が'))
    assert not cue(event.replace('見た。', '見たかった。'))
    assert not cue(event.replace('で見た。', 'で父が見た。'))
    assert not cue(event.replace('妹が', '妹が見た話。姉が'))


def test_resume_requires_a_previous_part_and_a_completed_current_action():
    note = '謎の答えが表紙にあったなんて。こういう仕掛け、うれしい。'
    current = '読みかけの探偵小説を最後まで読んで、表紙を眺めた。'
    before = '探偵小説を途中まで読んだ。'
    def prompt(event=current, action=before, **changes):
        return guide(*context(note, event, 'medium', previous='運転手が気になる。', action=action, **changes)) or ''
    assert '以前' in prompt() and '探偵小説' not in prompt()
    assert not prompt(single=True)
    assert not prompt(same_day=True)
    assert not prompt(action='妹が' + before)
    assert not prompt(action='アキが' + before)
    assert not prompt(event='もし' + current)
    assert not prompt(action=before.replace('探偵小説', '画集'))
    assert not prompt(event=current.replace('読んで、', '読みたくて、'))
    assert not prompt(event=current.replace('読んで、', '朗読して、'))
    assert not prompt(event='別の' + current)


def test_a_matching_occasion_is_not_enough_to_quote_an_earlier_plan():
    note = '昼休みに十分だけまた聴けたのが少しうれしい。'
    current = '先月の配信の続きを聴いた。司会が挨拶したところで席に戻った。'
    before = '対談番組の先月分を半分まで聴いた。'
    thought = '続きは昼休みにとっておこう。'
    def prompt(event=current, previous=thought, action=before, **changes):
        return guide(*context(note, event, previous=previous, action=action, **changes)) or ''
    assert '続き' in prompt() and '昼休み' not in prompt()
    assert not prompt(single=True)
    assert not prompt(same_day=True)
    assert not prompt(previous=thought.replace('昼休み', '夕食後'))
    assert not prompt(previous='友達が' + thought)
    assert not prompt(action=before.replace('先月分', '先週分'))
    assert not prompt(action=before.replace('聴いた', '聴きたい'))
    assert not prompt(event=current.replace('続きを', '冒頭を'))
    assert not prompt(event='先生が' + current)
    assert not prompt(event=current.replace('聴いた', '聴いたらしい'))


@pytest.mark.parametrize('single', [True, False])
def test_a_small_discovery_and_a_prior_sighting_are_separate(single):
    note = '小さい方にも青い点がある。大きい方と同じだ。気づいたら少し嬉しくなった。'
    event = '窓からアゲハを見た。'
    def prompt(memo=note, previous='アゲハの黄色い羽がきれい。', **changes):
        return guide(*context(memo, event, previous=previous, action='花壇の前で写真を撮った。',
                              single=single, **changes)) or ''
    assert '発見' in prompt() and ('以前' in prompt()) != single
    assert not prompt(memo=note.replace('嬉しくなった', '嬉しくなかった'))
    assert not prompt(memo=note.replace('同じ', '違う'))
    assert not prompt(memo='妹が' + note)
    if not single:
        assert not prompt(previous='窓から小鳥が見えた。')
        assert not prompt(same_day=True)


def test_noting_a_detail_for_another_attempt_requires_shared_material():
    note = '今日は泡が細かくなった。もう一度できたのがうれしい。'
    event = '前と同じ温度で豆乳を泡立てた。'
    before = '豆乳の温度をメモした。'
    def prompt(action=before, **changes):
        return guide(*context(note, event, 'medium', previous='このくらいかな。', action=action, **changes)) or ''
    assert '以前の行動' in prompt() and '豆乳' not in prompt()
    assert not prompt(single=True)
    assert not prompt(same_day=True)
    assert '以前の行動' not in prompt(action='電車の出発時刻をメモした。')
    assert '以前の行動' not in prompt(action='豆乳を用意した。')


@pytest.mark.parametrize('single', [True, False])
def test_replaying_a_sync_point_keeps_the_actual_action(single):
    note = '二人の足がぴったり同時に止まった。何度やっても自分だけ遅れてた。やった！'
    event = 'ダンスの動画をもう一度見た。'
    def prompt(memo=note, action=event):
        return guide(*context(memo, action, 'strong', single=single)) or ''
    assert '動詞' in prompt() and 'ダンス' not in prompt()
    assert '動詞' not in prompt(memo=note.replace('自分だけ', '先生だけ'))
    assert '動詞' not in prompt(action=event.replace('見た', '見たい'))
    assert '動詞' not in prompt(memo=note.replace('止まった', '止まらなかった'))
    assert '動詞' not in prompt(action='ミサが' + event)


@pytest.mark.parametrize('form', ['「{}」', '『{}』'])
def test_unsolicited_comment_preserves_speaker_and_concealed_detail(form):
    event = '誰を描いたかは伏せて、妹に水彩画を見せた。'
    note = form.format('これ、おじいちゃんだ') + 'って妹のほうから言ってくれたのがうれしかった。'
    def prompt(memo=note, action=event, prior='家族の水彩画、ようやく自分で仕上げた。', **changes):
        return guide(*context(memo, action, 'medium', previous=prior, action='水彩画を額に入れた。', **changes)) or ''
    assert '以前' in prompt() and '明かさなかった' in prompt() and '水彩画' not in prompt()
    assert '以前' not in prompt(single=True) and '明かさなかった' in prompt(single=True)
    assert not prompt(prior='父が水彩画を作った。')
    assert not prompt(prior='家族の油絵を仕上げた。')
    assert not prompt(action=event.replace('妹に', '弟に'))
    assert not prompt(memo=note.replace('これ', '命令'))
    assert not prompt(memo=note.replace('うれしかった', 'うれしくなかった'))
    assert not prompt(memo=note.replace('って妹', 'って私'))
    assert not prompt(memo=note[1:])
    assert not prompt(same_day=True)


def test_good_is_not_a_reason_or_an_intensifier():
    note = '散歩の途中でちょっといいことがあった。'
    event = '川沿いの道を歩いた。'
    def prompt(memo=note, **changes):
        return guide(*context(memo, event, single=True, **changes)) or ''
    assert '行動欄、カテゴリ' in prompt() and '川沿い' not in prompt()
    assert not prompt(note.replace('あった', 'あったらいいな'))
    assert not prompt('妹が' + note)
    assert not prompt(strength='strong')


def test_a_small_appraisal_preserves_the_amount_without_an_invented_history():
    note = '焼いたクッキー、ひとりにちょうど三枚。こういうのちょっといいな。'
    event = '三枚ずつ袋に入れた。'
    def prompt(memo=note, action=event, **changes):
        return guide(*context(memo, action, single=True, **changes)) or ''
    assert 'ちょっといいですね' in prompt() and 'クッキー' not in prompt()
    assert not prompt(note.replace('ちょうど三枚', '一枚足りない'))
    assert not prompt(note.replace('ちょっといいな', 'ちょっといいなって妹が言った'))
    assert not prompt(action='もし三枚ずつ配れたら。')
    assert not prompt(strength='strong')
