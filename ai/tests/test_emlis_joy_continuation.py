"""Anticipating a story: keep the plot apart from the reader and their last entry."""
from dataclasses import replace
import json

import pytest

from test_emlis_joy_context import context, guide


_BOOK = dict(
    memo='古い切符のところから読んだ。あの三人が船に乗るんだ。続きが楽しみ。',
    event='夕方に小説を二章読んだ。明日の電車で読むために本を袋に入れた。',
    previous='机の端から出てきた切符、よく見ると鳥の絵がある。', action='古い切符を本に挟んだ。')
_PROGRAM = dict(
    memo='主題歌が変わった。あの二人、また同じチームになるんだ。次回が楽しみ。',
    event='夜にドラマを一話観た。',previous='いつもの歌がよかった。',action='初回の放送を見た。')
_PAST = dict(
    memo='旅人が古い鍵を見つけた。次の巻が楽しみです。',
    event='漫画を一冊読んだ。', previous='表紙の花の模様が好き。',action='図書室で本を借りた。')


@pytest.mark.parametrize('example,part', [(_BOOK,'続き'), (_PROGRAM,'次回'), (_PAST,'次の巻')])
@pytest.mark.parametrize('single', [True,False])
@pytest.mark.parametrize('strength,degree', [('weak','少し'), ('medium',''), ('strong','とても')])
def test_stated_scene_and_own_anticipation_have_separate_roles(example, part, single, strength, degree):
    cue = guide(*context(**example, strength=strength, single=single))
    assert cue and '直前の一文' in cue
    assert part + 'が' + degree + '楽しみ' in cue
    assert ('既に' in cue) == (example is _PAST)
    assert not any(w in cue for w in ('切符', 'チーム', '古い鍵', '三人', '鳥の絵'))
    assert '以前の話は加えません' in cue


def _focused(source, request):
    return '直前の一文' in (guide(source,request) or '')


@pytest.mark.parametrize('variant', [
    dict(memo='彼が王になる。続きは楽しみじゃない。'),
    dict(memo='前は続きが楽しみだった。今日は眠い。'),
    dict(memo='今日は貸し出しの日。続きが楽しみ。'),
    dict(memo='三人が船に乗るかもしれない。続きが楽しみ。'),
    dict(memo='三人が船に乗るのは想像しただけ。続きが楽しみ。'),
    dict(memo='三人が船に乗るという予想をした。続きが楽しみ。'),
    dict(memo='兄が言うには二人とも帰るそうだ。続きが楽しみ。'),
    dict(memo='友人がまた家に来る。続きが楽しみ。'),
    dict(memo='娘が本を読んだ。続きが楽しみ。'),
    dict(memo='明日は彼と二人で会う。続きが楽しみ。'),
    dict(memo='主人公が進む。寂しいけど続きが楽しみ。'),
    dict(memo='子どもが話した。あの二人、旅に出る。続きが楽しみ。'),
    dict(memo='主人公が進む。「続きが楽しみ」と言った。'),
    dict(memo='主人公が進む。続きがとても楽しみ。'),
    dict(memo='店に注文した本が届いた。続きが楽しみ。'),
    dict(event='時間が空いたら漫画を読むつもり。'),
    dict(event='駅前で見かけた小説の題名だけ読んだ。'),
    dict(event='小説を読み始めたのは母。'),
    dict(event='二人が小説を読んだ。'), dict(event='図書館の係員は小説を読んだ。'),
    dict(event='姪に漫画を読んだ。'), dict(event='司書は漫画を読んだ。'),
    dict(event='家で兄妹とアニメを見た。'),dict(event='姪と一緒にドラマを見た。'),
    dict(memo='恋人が誕生日を覚えていた。続きが楽しみ。'),
    dict(memo='店長がまた来る。次回が楽しみ。'),
    dict(memo='あの人が話した。次回が楽しみ。'),
    dict(event='小説を一冊読んだ。というのは訂正。'),
    dict(event='ドラマの予告を見た。'),
    dict(event='小説を読んだ。次に漫画を読んだ。'),
    dict(event='小説を読んだという話を聞いた。'),
    dict(event='手紙を読んだ。'),
    dict(event='庭で木の枝を拾った。'),
    dict(event=''),dict(strength='other'),
])
def test_do_not_reassign_untold_story_or_shift_the_focus(variant):
    assert not _focused(*context(**dict(_BOOK,**variant)))


@pytest.mark.parametrize('position', [0,1])
@pytest.mark.parametrize('field', ['is_secret','memo_action','memo','emotion_details','created_at'])
def test_current_and_past_views_must_match(position,field):
    source, request = context(**_BOOK)
    row = source['current'] if not position else source['past_user_records'][0]['original']
    row[field] = {'is_secret':True,'emotion_details':[]}.get(field,'異なる記録')
    assert not _focused(source,replace(request,material_json=json.dumps(source)))


def test_a_reply_or_correction_can_change_what_was_expected():
    source, request = context(**_BOOK)
    for attr in ('eius_context_json','eius_reread','long_entry','account_scope','recipient_display_name_call'):
        assert not _focused(source,replace(request,**{attr:True}))
    for attr in ('current_answers','prior_answers','interpretation_corrections','user_frame_feedback','kokoro_comparison','watashi_map_reception'):
        changed = dict(source,**{attr:[{'text':'楽しみだったのは別のこと。'}]})
        assert not _focused(changed,replace(request,material_json=json.dumps(changed)))
