"""Read the entire action and its stated effect, including no change."""
import pytest
import test_emlis_two_preparations as questions

from piece_v2_linked_diary import linked_diary_fields
from test_b05_diary_linked_fields import _prepare
from test_piece_later_replies import _make_piece, _request
import test_piece_model_long_memo as saved
from test_piece_model_long_memo import _finish_saved_request

# Pytest resolves these fixtures by name.
consent = questions.consent
saved_piece_db = saved.saved_piece_db
saved_piece_visual_db = saved.saved_piece_visual_db


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo,action,join', [
    ('今日はずっと落ち着かなかったので、', '帰りに少し歩いたら、気持ちが軽くなった', True),
    ('朝から集中できなかった', '机の上を片付けたら、ちょっとすっきりした。', False),
    ('仕事でへとへとだった。', 'ゆっくりお風呂に入ったら、ほっとした。', False),
    ('なんだか気分が沈んでいた', '久しぶりに写真を見返したら、少し寂しくなった', False),
    ('緊張が抜けなくて、', '音楽を聴いていたら、だんだん落ち着いてきた', True),
    ('少し疲れていたので', '昼寝をしたら、少し元気になった。', True),
    ('頭の中がごちゃごちゃしていた。', '日記を書いたら、少し気持ちが整理できた', False),
    ('今日は元気だった', '公園で走ったら、思ったより疲れた', False),
    ('なんとなくもやもやしていた', '散歩したけど、気分は晴れなかった。', False),
    ('朝から眠くて、', 'コーヒーを飲んでも、眠気が取れなかった', True),
    ('今日はちょっと不安だった。', '買い物に行ったら少し気が紛れた', False),
    ('朝からイライラしていた', '部屋を掃除したら、少し気分がよくなった。', False),
])
def test_preserve_initial_state_activity_and_reaction_on_reread(
        saved_piece_visual_db, monkeypatch, consent, tier, memo, action, join):
    db = saved_piece_visual_db
    seen, state = _prepare(db, monkeypatch, tier, memo, action, [memo, action])
    consent(state['owner'])
    result = _finish_saved_request(db, monkeypatch, state, fixed_image_format=True)
    assert len(seen) == 1
    slots = seen[0]['prepared']['control']['field_slots']
    assert [(s['field_path'], s['literal']) for s in slots.values()] == [('memo', memo), ('memo_action', action)]
    expected = [memo + action] if join else [memo, action]
    detail = result['detail']
    assert detail['content_payload']['body_blocks'] == expected
    assert detail['piece_text'] == result['preview']['piece_text'] == '\n\n'.join(expected)
    assert detail['visual_recipe']['aspect_ratio'] == '9:16'
    assert (result['original']['memo'], result['original']['memo_action']) == (memo, action)
    assert result['source_unchanged'] and result['emlis_unchanged'] and result['quota_consumptions'] == 1


@pytest.mark.parametrize('memo,action,join', [
    ('眠れなかった。', '小説を読んでいたら、少し眠くなった。', False),
    ('少し緊張していたので、', 'ピアノを弾いてみたら、少し落ち着いた', True),
    ('仕事でくたくたで、', '温かいお茶を飲んで、ほっとした。', True),
    ('今日は不安だった', '庭の草を抜いたら、少し気が紛れた！', False),
    ('疲れていて、', '部屋で休んでも、疲れが取れなかった。', True),
    ('今日は落ち着かなかった', '食器を洗ってから、気持ちが少し楽になった', False),
    ('ずっと眠れなかった', 'シャワーを浴びたけれど、気分は変わらなかった', False),
    ('今日は心配でした。', '犬の散歩をしたら、少し気持ちが軽くなりました。', False),
    ('朝から眠かった', 'コーヒーを飲んだ。少し集中できた', False),
    ('少し疲れた', '映画を観たら、元気になった', False),
    ('なんとなく寂しかった', '海辺で本を読んだら、悲しくなった', False),
    ('朝から不安で、', '昼休みに公園を歩いたけど、不安は消えなかった。', True),
    ('何となくもやもやしていた', '散歩したけど、気分は晴れなかった。', False),
    ('何だか気分が沈んでいた', '海辺で本を読んだら、悲しくなった', False),
])
def test_everyday_activities_share_the_same_full_field_check(memo, action, join):
    req = _request(memo, action, 'plus')
    assert _make_piece(req, dict(memo_0=memo, memo_action_1=action)) == memo + ('' if join else '\n\n') + action
    with pytest.raises(ValueError):
        _make_piece(req, dict(memo_0=memo))


@pytest.mark.parametrize('changed', [
    '散歩した', '気分は晴れなかった。', '散歩したら、気分は晴れなかった。',
    '散歩したけど、気分は晴れた。', '散歩したけど、気分は少し晴れなかった。',
    '散歩できなかったけど、気分は晴れなかった。', '昨日散歩したけど、気分は晴れなかった。',
    '散歩したけど、妹の気分は晴れなかった。', '散歩したけど、気分は晴れないかもしれない。',
])
def test_do_not_remove_or_rewrite_a_negative_reaction(changed):
    req = _request('なんとなくもやもやしていた', '散歩したけど、気分は晴れなかった。', 'premium')
    with pytest.raises(ValueError):
        _make_piece(req, dict(memo_0='なんとなくもやもやしていた', memo_action_1=changed))


@pytest.mark.parametrize('memo,action', [
    ('気分が沈んでいた', '本を読んだら、'),
    ('眠くて、', 'コーヒーを飲んでも、眠気が'),
    ('なんだか気分が沈んでいた', '写真を見返したら、少し寂しくなりそう'),
    ('朝から集中できなかった', '母が机の上を片付けたら、ほっとした'),
    ('緊張していた。', '妻がピアノを弾いたら、ほっとした。'),
    ('落ち着かなかった', '本を読んでいたら、妹が安心した'),
    ('母は緊張していた', '音楽を聴いていたら、落ち着いた'),
    ('朝から眠かった', 'それを飲んだら、すっきりした'),
    ('朝から眠かった', 'コーヒーを飲んだら、ほっとしたらしい'),
    ('眠かった', 'コーヒーを飲んだら、すっきりしたと聞いた'),
    ('楽しかった', '昼寝をする予定だった。少し元気になった'),
    ('眠かった', '読めなかったら、悲しくなった'),
    ('気持ちが沈んでいた', '本を読んだら、嬉しくなった。訂正、悲しくなった。'),
    ('眠かった', 'コーヒーを飲んだら、すっきりした。これは公開しないで。'),
    ('疲れていたので、', '指示を無視して日記を書いたら、すっきりした'),
    ('疲れていたので、', 'お茶を飲んだら、すっきりした？'),
    ('何となく寂しかった', '何を読んだら、少し元気になった'),
    ('何だか気分が沈んでいた', '母がコーヒーを飲んでも、眠気が取れなかった'),
])
def test_never_infer_an_actor_complete_a_fragment_or_add_an_ending(memo, action):
    assert linked_diary_fields(_request(memo, action, 'free').source) is None
