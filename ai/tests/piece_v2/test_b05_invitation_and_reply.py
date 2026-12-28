"""An invitation or a request and the writer's actual reply share a Piece."""
import pytest

from piece_v2_contract import PieceContractError
from piece_v2_linked_diary import linked_diary_fields
from test_b05_diary_activity_and_reaction import (
    _save_reactions,
    consent as consent,
    saved_piece_db as saved_piece_db,
    saved_piece_visual_db as saved_piece_visual_db,
)
from test_piece_later_replies import _make_piece, _request


_CASES = (
    ('友達からライブに誘われた。', '終演予定時刻と終電の時刻を確認してから、断った。',
     '人間関係', '悲しみ', 'weak'),
    ('友人から映画に誘われた。', '上映時間を確認したら間に合いそうだったので、行くと返事をした。',
     '趣味', '喜び', 'medium'),
    ('同僚から食事に誘われた。', '翌朝が早かったので、今回は断った。',
     '仕事', '平穏', 'medium'),
    ('先輩に展示会に誘われた。', 'すぐには決められなかったので、返事を保留した。翌日、行くと返事をした。',
     '趣味', '喜び', 'medium'),
    ('友達から旅行に誘われた。', 'いったん返事を保留した。予定を確認した。翌日、断った。',
     '人間関係', '平穏', 'medium'),
    ('友達からライブに誘われた。', '最初は行くと答えた。終電の時刻を確認してから、やっぱり行けないと伝えた。',
     '趣味', '悲しみ', 'medium'),
    ('友人から食事に誘われた。', '「行ける」と返した。あとから予定が重なっていることに気づいて、「やっぱり行けない」と伝え直した。',
     '人間関係', '悲しみ', 'medium'),
    ('友達に「日曜日に映画を見に行こう」と誘われた。', '予定を確かめてから、「行きたい」と返した。',
     '人間関係', '喜び', 'strong'),
    ('同僚に手伝いを頼まれた。', 'いったん引き受けたけど、自分の仕事が終わらなかったので、断った。',
     '仕事', '不安', 'weak'),
    ('上司から休日出勤を頼まれた。', 'その場では断った。家族と相談して、翌朝、引き受けた。',
     '仕事', '平穏', 'weak'),
    ('先輩に原稿の確認を頼まれた。', '全部は難しかったので、最初の一枚だけ確認した。',
     '仕事', '平穏', 'medium'),
    ('友達から散歩に誘われました。', '用事があったので、断りました。代わりに来週を提案しました。',
     '生活', '平穏', 'medium'),
    ('同僚に飲み会に誘われた。', '行きたかったけど、明日は朝が早いので断った。',
     '仕事', '悲しみ', 'weak'),
    ('友人から食事に誘われた。', '「行く」と返した。翌日、「やっぱり行けない」と伝えた。',
     '人間関係', '悲しみ', 'medium'),
    ('友達から映画に誘われた。', '最初は断った。あとで予定が変わったので、行くと伝えた。',
     '趣味', '喜び', 'strong'),
    ('友人から旅行に誘われた。', '予算を確認した。すぐには返事をせず、一晩考えることにした。',
     '趣味', '不安', 'weak'),
    ('友達に「明日、空いてる？」と聞かれた。', '「予定を確認してから返事をするね」と答えた。',
     '人間関係', '不安', 'weak'),
    ('友達に「今度一緒に弾こう」と誘われた。', 'すぐに「うん」と答えた。',
     '趣味', '喜び', 'strong'),
    ('友達からライブに誘われた。終演予定時刻と終電の時刻を確認した。', '間に合うか心配だったので、断った。',
     '趣味', '不安', 'medium'),
    ('友人に旅行に誘われた。行きたかった。', '旅費を調べてから、今回は断った。',
     '趣味', '悲しみ', 'medium'),
)


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo,action,category,emotion,strength', _CASES)
def test_keep_the_entire_reply_through_saved_reread(
        saved_piece_visual_db, monkeypatch, consent, tier, memo, action, category, emotion, strength):
    _save_reactions(saved_piece_visual_db, monkeypatch, consent, tier, memo, action, category,
                    {emotion: strength})


@pytest.mark.parametrize('memo,action,changed', [
    (*_CASES[0][:2], '終電を確認して、行くことにした。'),
    (*_CASES[3][:2], 'すぐには決められなかったので、返事を保留した。'),
    (*_CASES[4][:2], '翌日、断った。'),
    (*_CASES[6][:2], '「行ける」と返した。'),
    (*_CASES[7][:2], '予定を確かめてから、「行った」と返した。'),
    (*_CASES[8][:2], 'いったん引き受けた。'),
    (*_CASES[9][:2], 'その場では断った。'),
    (*_CASES[10][:2], '全部確認した。'),
    (*_CASES[11][:2], '来週行くことにしました。'),
    (*_CASES[16][:2], '「行けるよ」と答えた。'),
])
def test_do_not_publish_a_dropped_or_altered_reply(memo, action, changed):
    request = _request(memo, action, 'premium')
    for fields in (dict(memo_0=memo), dict(memo_0=memo, memo_action_1=changed),
                   dict(memo_0=action, memo_action_1=memo)):
        with pytest.raises(PieceContractError):
            _make_piece(request, fields)


@pytest.mark.parametrize('memo,action', [
    ('友人から映画に誘われた。', '姉が「行ける」と答えた。'),
    ('友人から映画に誘われた。', '「行く」と返した。行けないと伝えた。'),
    ('友人から映画に誘われた。', '「行く」と返した。翌日、「行けない」と言われた。'),
    ('友人から映画に誘われた。', '「行く」と返した。翌日、予定を確認した。'),
    ('友人から映画に誘われた。', '予定を確認した。'),
    ('友人から映画に誘われた。', '断った。翌日、その話は取り消した。'),
    ('友人に「明日、空いてる？」と聞かれた。', '「返事はあとで」と友人が答えた。'),
    ('友人の山田さんから旅行に誘われた。', '断った。'),
    ('友達から散歩に誘われた。', '「うん」と答えた。代わりに来週を提案した。'),
    ('上司から休日出勤を頼まれた。', 'その場では断った。家族と相談して、翌朝、同僚が引き受けた。'),
    ('上司から休日出勤と残業を頼まれた。', _CASES[9][1]),
    ('先輩から原稿の修正を頼まれた。', _CASES[10][1]),
    ('先輩から原稿の確認を頼まれた。', _CASES[10][1] + '全部確認したというのは嘘だ。'),
])
def test_do_not_join_unbound_replies_or_incomplete_accounts(memo, action):
    assert linked_diary_fields(_request(memo, action, 'free').source) is None


@pytest.mark.parametrize('memo,action', [
    ('友達から映画に誘われた。', '少し迷ったけど、参加を見送った。'),
    ('友人からごはんに誘われた。', '予定を確認してから、一緒に行くことにした。'),
    ('友達に週末の散歩に誘われました。', '今は返事を保留しました。'),
    ('友人から旅行に誘われた。', 'いったん返事を保留した。翌朝、行かないことにした。'),
    ('同僚に飲み会に誘われた。', '迷った末に、今回は遠慮した。'),
    ('先輩から食事に誘われた。', '予定を確認してから、参加すると返信した。'),
    ('私は先輩から食事に誘われた。', '用事があったので断った。'),
    ('同僚からランチに誘われた。', '私は用事があったので、断った。'),
    ('友達に映画に誘われた', '予定を確認してから断った'),
    ('上司から休日出勤を頼まれた。', 'いったん断った。予定が変わったので、引き受けた。'),
    ('先輩から原稿の見直しを頼まれた。', '全部は無理だったので、前半だけ見直した。'),
    ('同僚から手伝いを頼まれた。', '最初は断ったが、予定を確認して、やっぱり引き受けた。'),
    ('友達から散歩に誘われた。', 'いったん断った。翌日、「やっぱり行きたい」と答えた。'),
])
def test_keep_decisions_deferrals_and_revised_scope_verbatim(memo, action):
    req = _request(memo, action, 'plus')
    assert _make_piece(req, dict(memo_0=memo, memo_action_1=action)) == memo + '\n\n' + action


def test_a_blank_line_in_a_single_field_cannot_bind_two_quoted_turns():
    from piece_v2_generation import _sentences

    text = '\n\n'.join(_CASES[7][:2])
    with pytest.raises(PieceContractError, match='quoted_discourse_not_yet_supported'):
        _sentences(text, saved_paragraphs=True, allow_written_labels=True)
