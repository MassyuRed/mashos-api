"""Keep partial progress, interruption, deferral, and actual resumption distinct."""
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
    ('今夜は眠かったので、', '映画を途中で止めた。続きは明日見ることにした。', True),
    ('朝から集中できなかった', '本を途中まで読んで、いったん休んだ', False),
    ('思ったより時間がかかった。', '部屋の掃除を途中で切り上げた。', False),
    ('少し疲れてきたので', '日記を書きかけて、続きは明日にした', True),
    ('雨が降ってきたので、', '散歩を途中でやめて、家に帰った。', True),
    ('今日はあまり時間がなかった', '資料を途中まで作って、残りは明日に回した', False),
    ('頭が痛くて、', '勉強をいったん中断した。少し休んでから再開した。', True),
    ('もう遅い時間だった。', '洗濯物を半分だけ畳んで、残りは明日にした。', False),
    ('だんだん眠くなってきた', '小説を途中まで読んだ。今日はそこでやめた', False),
    ('夕方から少し疲れていた', 'ピアノの練習を早めに切り上げた', False),
])
def test_partial_activity_and_its_continuation_survive_reread(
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
    ('時間がなくて、', '原稿を途中まで書いて、続きは週末に書くことにした', True),
    ('疲れた', '手紙を書きかけた。続きは翌朝書いた', False),
    ('少し眠かった', '漫画を読みかけて、続きはあとで読むことにした', False),
    ('今朝は眠かった', '勉強を途中でやめた。まだ再開できていない。', False),
    ('だんだん疲れてきたので、', '仕事を一旦中断した。翌日、再開した。', True),
    ('少し頭が痛かった。', '作業をいったん中断した。明日再開することにした。', False),
    ('朝から集中できなかった', '報告書を半分だけ作って、いったん休憩した', False),
    ('少し疲れたので', '洗濯物を途中まで干して、少し休んだ', True),
    ('予定より時間がかかった。', '掃除を途中でやめた。', False),
    ('雪が降ってきたので、', '買い物を途中でやめて帰った', True),
    ('少し疲れていた。', '動画を途中で止めた。続きは翌日見た。', False),
    ('今夜は眠くて、', '本を半分だけ読んだ。続きは明日読むことにした。', True),
    ('少し疲れてきた', 'ギターの練習をいったん中断した。少し休憩してから再開できた', False),
    ('腰が痛くて、', '仕事を途中で切り上げた。翌日も再開できなかった。', True),
])
def test_activity_progress_and_timing_are_verified_together(memo, action, join):
    req = _request(memo, action, 'plus')
    assert _make_piece(req, dict(memo_0=memo, memo_action_1=action)) == memo + ('' if join else '\n\n') + action
    with pytest.raises(ValueError):
        _make_piece(req, dict(memo_0=memo))


@pytest.mark.parametrize('changed', [
    '勉強をいったん中断した。', '少し休んでから再開した。',
    '勉強をいったん中断した。少し休んでから再開した。',
    '勉強をいったん中断した。翌日再開した。',
    '仕事をいったん中断した。明日再開することにした。',
    '勉強をいったん中断した。明日、姉が再開することにした。',
    '勉強をいったん中断した。明日再開するかもしれない。',
])
def test_do_not_turn_decision_into_action_or_drop_it(changed):
    req = _request('疲れた', '勉強をいったん中断した。明日再開することにした。', 'premium')
    with pytest.raises(ValueError):
        _make_piece(req, dict(memo_0='疲れた', memo_action_1=changed))


@pytest.mark.parametrize('action', [
    '洗濯物を半分だけ畳んで、', '日記を書きかけて、続きは',
    '本を途中まで読んで。', '映画を途中で止めた。続きは明日読むことにした。',
    '映画を途中で止めた。続きは明日見た。', '原稿を途中まで書いた。続きは翌日見た。',
    '資料を途中まで食べた', '絵を読みかけた', 'それを途中でやめた',
    '姉が本を途中まで読んだ', '妻が報告書を途中まで作った', '山田さんが映画を途中で止めた',
    '仕事を中断する予定だ', '仕事を途中でやめたらどうなるかな',
    '仕事をいったん中断した。翌日、弟が再開した。', 'ピアノの練習を途中でやめたらしい。',
    '日記を途中まで書いた。訂正、書いていない。', '掃除を途中でやめた。公開しないで。'
])
def test_incomplete_or_unverified_activities_do_not_qualify(action):
    assert linked_diary_fields(_request('少し疲れてきたので、', action, 'free').source) is None


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo,action', [
    ('朝から集中できなかった', '本を途中まで読んで、いったん休んだ'),
    ('今日は元気だった', '公園で走ったら、思ったより疲れた'),
])
def test_extra_stops_only_on_fully_matched_independent_fields(tier, memo, action):
    req = _request(memo, action, tier)
    for left, right in (('。', ''), ('', '。'), ('。', '。')):
        fields = dict(memo_0=memo + left, memo_action_1=action + right)
        assert _make_piece(req, fields) == memo + '\n\n' + action


@pytest.mark.parametrize('memo,action,output', [
    ('朝から集中できなかった', '本を途中まで読んで、いったん休んだ', '本を最後まで読んで、いったん休んだ'),
    ('朝から集中できなかった', '本を途中まで読んで、いったん休んだ', '本を途中まで読んで、休んだ'),
    ('時間がなかったので', '映画を途中で止めた', '映画を途中で止めた'),
    ('頭が痛くて、', '勉強をいったん中断した', '勉強をいったん中断した'),
])
def test_stops_cannot_hide_edits_or_split_a_connective(memo, action, output):
    req = _request(memo, action, 'premium')
    with pytest.raises(ValueError):
        _make_piece(req, dict(memo_0=memo + '。', memo_action_1=output + '。'))
