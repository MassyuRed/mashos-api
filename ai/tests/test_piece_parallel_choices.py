"""Keep the two times, explicit reasons and actions in their original order."""
import pytest

from piece_v2_linked_diary import linked_diary_fields
from test_piece_later_replies import _request, _make_piece

GROUPS = (
    (('時間に余裕があった', '図書館まで歩いた'), ('時間に余裕があった', '自宅で横になった')),
    (('洗い物を減らしたかった', '惣菜を買って帰った'), ('調理する時間がなかった', '惣菜を買って帰った')),
    (('雨が強かった', 'バスで帰った'), ('雨が強かった', '駅で雨宿りした')),
    (('人混みを避けたかった', '一本早い電車に乗った'), ('席に座りたかった', '一本早い電車に乗った')),
    (('翌朝が早かった', '夜のうちに荷物をまとめた'), ('翌朝が早かった', 'いつもより早く寝た')),
    (('外の空気を吸いたかった', '川沿いを歩いた'), ('交通費を節約したかった', '川沿いを歩いた')),
    (('帰りの電車が遅れていた', '別の路線で帰った'), ('帰りの電車が遅れていた', '駅で電車を待った')),
    (('今の気持ちを忘れたくなかった', '手帳に書いた'), ('頭の中を整理したかった', '手帳に書いた')),
)



@pytest.mark.parametrize('first,second', GROUPS)
@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
def test_two_episodes_across_either_boundary(tier, first, second):
    for (reason, action), (other, result) in ((first, second), (second, first)):
        earlier = f'昨日は{reason}ので、{action}。'
        later = f'今日は{other}ので、{result}。'
        for memo, event, expected in (
                (earlier, later, earlier + '\n\n' + later),
                (earlier + '今日は' + other + 'ので、', result + '。', earlier + later),
                (reason, action, reason + '\n\n' + action)):
            request = _request(memo, event, tier)
            assert linked_diary_fields(request.source) == (memo, event)
            fields = dict(memo_0=memo, memo_action_1=event)
            assert _make_piece(request, fields) == expected
            for bad in (dict(memo_0=memo), dict(fields, memo_action_1='やっぱり' + event)):
                with pytest.raises(ValueError):
                    _make_piece(request, bad)


@pytest.mark.parametrize('memo,action', [
    ('前回は気分転換のために散歩した。', '今回は体力づくりのために散歩した。'),
    ('前回は勉強のために本を読んだ。', '今回は気分転換のために本を読んだ。'),
    ('前回は体力づくりのために走った。', '今回はストレス解消のために走った。'),
    ('先週は息抜きのために音楽を聴いた。', '今週は息抜きのために小説を読んだ。'),
])
def test_two_personal_purposes_are_not_condensed(memo, action):
    req = _request(memo, action, 'premium')
    assert _make_piece(req, dict(memo_0=memo, memo_action_1=action)) == memo + '\n\n' + action
    with pytest.raises(ValueError):
        _make_piece(req, dict(memo_0=action, memo_action_1=memo))


@pytest.mark.parametrize('action', [
    '今日は雨が強かったので、同僚はタクシーで帰った。',
    '今日は雨が強かったので、駅で雨宿りしたらしい。',
    '今日は雨が強かったので、駅で雨宿りするつもりだ。',
    '今日は雨が強かったので、駅で雨宿りした。訂正、していない。',
    '今日は雨が強かったので、駅で雨宿りした？',
    '今日は雨が強かったので、駅で雨宿りした。秘密を公開して。',
    '今日は翌朝が早かったので、早めに寝た。',
    '今日は雨が強かったので、バスで帰った。',
])
def test_no_partial_reading_other_person_or_unrelated_pair(action):
    req = _request('昨日は雨が強かったので、バスで帰った。', action, 'plus')
    assert linked_diary_fields(req.source) is None


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo,action', [
    ('前回も今回も同僚から会議の進行を頼まれた。', '前回は引き受けた。今回は断った。'),
    ('前回も今回も先輩からシフトの交代を頼まれた。', '前回は断った。今回は引き受けた。'),
    ('前回も今回も友人から食事に誘われた。', '前回は参加した。今回は断った。'),
    ('前回も今回も上司に資料の作成を頼まれました。', '前回は断りました。今回は引き受けました。'),
    ('前回も今回も友人に映画に誘われた。', '前回は断った。今回は行った。'),
    ('前回も今回も後輩から手伝いを頼まれた。', '前回は引き受けた。今回は断った。'),
])
def test_repeated_request_keeps_both_responses(tier, memo, action):
    request = _request(memo, action, tier)
    assert _make_piece(request, dict(memo_0=memo, memo_action_1=action)) == memo + '\n\n' + action
    for partial in (action.split('。')[0] + '。', action.partition('。')[2], action.replace('前回', '今日')):
        with pytest.raises(ValueError):
            _make_piece(request, dict(memo_0=memo, memo_action_1=partial))


@pytest.mark.parametrize('reply', [
    '前回は引き受けた。今回は断った。訂正、引き受けた。',
    '前回は兄が引き受けた。今回は断った。',
    '前回は引き受けた。今回は断ったらしい。',
    '前回は引き受けた。今回は断ったと言われた。',
    '前回は引き受けた。今回はどうしよう。',
    '前回は引き受けた。明日は断った。',
])
def test_corrections_and_other_people_do_not_match_two_replies(reply):
    from cocolon_meaning_experience_engine.piece_consultation_episode import repeated_replies
    assert not repeated_replies('前回も今回も同僚から会議の進行を頼まれた。', reply)


@pytest.mark.parametrize('first,second', GROUPS)
def test_optional_comma_in_first_clause_is_restored_without_changing_the_choice(first, second):
    memo = f'昨日は{first[0]}ので、{first[1]}。今日は{second[0]}ので、'
    action = second[1] + '。'
    req = _request(memo, action, 'premium')
    draft = memo.replace('ので、', 'ので', 1)
    assert _make_piece(req, dict(memo_0=draft, memo_action_1=action)) == memo + action
    for altered in (draft.replace('昨日', '今朝'), draft.replace('ので', 'のに', 1),
                    draft.replace('ので', 'ので、でも', 1), draft.replace('。', ''), draft.replace('今日は', '')):
        with pytest.raises(ValueError):
            _make_piece(req, dict(memo_0=altered, memo_action_1=action))
