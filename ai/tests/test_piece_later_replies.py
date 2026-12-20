"""Preserve the whole reply, attribution and current written value."""
from dataclasses import replace
import json

import pytest

from cocolon_meaning_experience_engine.piece_source import long_piece_memo_span
from test_piece_linked_diary import test_exact_source_blocks_and_rejection_of_altered_reasons as check_blocks
from test_piece_model_long_memo import (
    BACKGROUND, PROFILE, PieceContractError, PieceModelInputV1, PIECE_FIELD_SLOTS_FORMAT,
    build_piece_model_messages, canonical_json_bytes, generate_piece_candidate,
    prepare_piece_model_request, receive_piece_model_candidate, saved_request,
)
from test_piece_multiple_interactions import _candidate


REPLIES = (
    '先輩から図書室の当番を頼まれた。家族に相談したかったので、私は返事を保留した。翌日、予定が空いたので、引き受けた。',
    '先輩から図書室の当番を頼まれた。勤務表を確認したかったので、私は返事を保留した。翌日、先約と重なっていたので、断った。',
    '私は上司から月末の応援を頼まれた。いったん返事を保留した。翌朝、手帳を確認した。家族と過ごす時間を確保したかったので、断った。',
    '私は同僚から物販の手伝いを頼まれた。予定を確かめたかったので、いったん返事を保留した。翌日、引き受けた。',
    '友人から旅行の幹事を頼まれた。僕は返事を保留した。翌日、断った。断ったのは、家族との約束を守りたかったからだ。',
    '後輩に原稿の確認を頼まれました。私は返事を保留しました。次の日、予定が空いたので、引き受けました。',
    '店長から日曜の出勤を頼まれた。私は返事を保留した。手帳を見た。翌日、先約があったので、私は断った。',
    '私は母から買い出しを頼まれた。弟と予定を合わせたかったから、返事を保留した。翌日、一緒に出かけたかったので、私は引き受けた。',
    '上司から講習会の受付を頼まれた。私はいったん返事を保留した。翌日、引き受けた。',
)
CHANGES = (
    '私は春合宿の会場を体育館にした。時間を四時にした。訂正、四時を五時にした。訂正、体育館を講堂にした。',
    '私は昼食会の曜日を木曜にした。料理を和食にした。時間を七時にした。訂正、和食を洋食にした。訂正、木曜を金曜にした。',
    '僕は会議の場所を本館に決めた。開始時刻を九時にした。訂正、本館を別館にした。訂正、九時を十時にした。再訂正、別館を本館にした。',
)
PEERS = (
    ('私は同僚の加藤さんと同僚の中村さんと同僚の吉田さんに席順について相談した。吉田さんは「窓際がいい」と言った。加藤さんは「入口がいい」と言った。中村さんは「真ん中がいい」と言った。私は入口を選んだ。',
     '私は一人目の同僚と二人目の同僚と三人目の同僚に席順について相談した。三人目の同僚は「窓際がいい」と言った。一人目の同僚は「入口がいい」と言った。二人目の同僚は「真ん中がいい」と言った。私は入口を選んだ。'),
    ('配色の相談で、先輩の川村さん「赤がいい」先輩の小林さん「白がいい」先輩の大野さん「青がいい」。明るさを優先したかったので、私は白を選んだ。',
     '配色の相談で、一人目の先輩「赤がいい」二人目の先輩「白がいい」三人目の先輩「青がいい」。明るさを優先したかったので、私は白を選んだ。'),
    ('僕は友人のＡさんと友人のＢさんと友人のＣさんに旅行について相談した。Ｂさんは「銭湯がいい」と言った。Ｃさんも「銭湯がいい」と言った。Ａさんは「温泉がいい」と言った。僕は温泉を選んだ。',
     '僕は一人目の友人と二人目の友人と三人目の友人に旅行について相談した。二人目の友人は「銭湯がいい」と言った。三人目の友人も「銭湯がいい」と言った。一人目の友人は「温泉がいい」と言った。僕は温泉を選んだ。'),
    ('昼食の相談で、友人の山口さん「パンがいい」友人の川口さん「お米がいい」友人の森田さん「麺がいい」。私はうどんを選んだ。',
     '昼食の相談で、一人目の友人「パンがいい」二人目の友人「お米がいい」三人目の友人「麺がいい」。私はうどんを選んだ。'),
    ('私は後輩の伊藤さんと後輩の山本さんと後輩の松井さんに演目について相談した。伊藤さんは「合奏がいい」と言った。松井さんは「朗読がいい」と言った。山本さんは「合唱がいい」と言った。私は合唱を選んだ。',
     '私は一人目の後輩と二人目の後輩と三人目の後輩に演目について相談した。一人目の後輩は「合奏がいい」と言った。三人目の後輩は「朗読がいい」と言った。二人目の後輩は「合唱がいい」と言った。私は合唱を選んだ。'),
    ('会場の相談で、同僚の甲さん「屋上がいい」同僚の乙さん「広場がいい」同僚の丙さん「公園がいい」。私は公園を選んだ。',
     '会場の相談で、一人目の同僚「屋上がいい」二人目の同僚「広場がいい」三人目の同僚「公園がいい」。私は公園を選んだ。'),
)


def _request(memo, action, tier):
    original = saved_request(focus=memo, tier=tier)
    record = json.loads(original.source.saved_original_json)
    record.update(memo=memo, memo_action=action)
    return replace(original, source=replace(original.source, original_text=memo + ('\n\n' + action if action else ''),
                                           saved_original_json=canonical_json_bytes(record)))


def _make_piece(request, fields):
    prepared = prepare_piece_model_request(request, realization_profile=PROFILE)
    reply = receive_piece_model_candidate(prepared,
        raw_output=json.dumps(dict(field_blocks=fields), ensure_ascii=False), finish_reason='stop',
        candidate_format=PIECE_FIELD_SLOTS_FORMAT, realization_profile=PROFILE)
    return generate_piece_candidate(request.source, authenticated_owner_id='owner', tier=request.tier,
                                    model_candidate=PieceModelInputV1(prepared, reply))['piece_text']


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('scene', REPLIES + CHANGES)
def test_do_not_detach_the_hold_from_the_reply_or_discard_the_previous_value(tier, scene):
    check_blocks(tier, scene)


@pytest.mark.parametrize('scene', REPLIES)
@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_response_in_action_field_is_not_lost(tier, scene):
    split = scene.index('。') + 1
    memo, action = scene[:split], scene[split:]
    request = _request(memo, action, tier)
    fields = {'memo_0': memo, 'memo_action_1': action}
    assert _make_piece(request, fields) == memo + '\n\n' + action
    with pytest.raises(PieceContractError):
        _make_piece(request, dict(fields, memo_action_1='私は返事を保留した。'))


@pytest.mark.parametrize('long', [True, False])
@pytest.mark.parametrize('scene,expected', PEERS)
@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_three_speakers_are_distinguished_before_transmission(long, scene, expected, tier):
    request = saved_request(focus=scene, tier=tier) if long else _request(scene, '', tier)
    prepared = prepare_piece_model_request(request, realization_profile=PROFILE)
    for enabled in (True, False):
        _, wire = build_piece_model_messages(prepared, include_authoring_constraints=enabled,
                                              source_request=request)
        assert 'さん' not in wire['content']
        assert json.loads(wire['content'])['control']['field_slots']['memo_0']['literal'] == expected
    assert scene in request.source.original_text
    assert _make_piece(request, {'memo_0': expected}) == expected


@pytest.mark.parametrize('scene,expected', PEERS)
def test_reject_incorrect_speaker_number_or_original_names(scene, expected):
    for text in (scene, expected.replace('三人目', '一人目'), expected.replace('二人目', '三人目', 1)):
        with pytest.raises(PieceContractError):
            _candidate(scene, [text])


@pytest.mark.parametrize('scene', [
    REPLIES[0].replace('翌日、', '翌日、母は'),
    REPLIES[1].replace('私は返事', '父は返事'),
    REPLIES[2].replace('手帳を', '妹が手帳を'),
    REPLIES[2].replace('断った。', '断る予定だ。'),
    REPLIES[4].replace('断ったのは', '引き受けたのは'),
    REPLIES[5].replace('保留しました', '断りました'),
    REPLIES[6].replace('私は断った', '僕は断った'),
    REPLIES[7].replace('私は引き受けた', '弟が引き受けた'),
    REPLIES[8].replace('翌日、', '別の仕事を'),
    REPLIES[0] + '\n断ったのは弟だ。',
    REPLIES[3] + '\n依頼が流れた。',
    CHANGES[0].replace('四時を', '三時を'),
    CHANGES[0].replace('訂正、体育館を', '訂正、四時を'),
    CHANGES[2].replace('再訂正、別館を', '再訂正、本館を'),
    CHANGES[2].replace('九時にした', '本館にした'),
    PEERS[0][0].replace('中村さんは', '吉田さんは'),
    PEERS[1][0].replace('小林さん', '川村さん'),
    PEERS[2][0].replace('Ｃさん', 'aさん'),
    PEERS[3][0].replace('麺がいい', '森田と同じでいい'),
    PEERS[4][0].replace('山本さんは', '後輩は'),
    PEERS[5][0].replace('同僚の丙', '先輩の丙'),
])
def test_do_not_infer_a_missing_actor_or_target(scene):
    assert long_piece_memo_span(BACKGROUND + scene + '\n' + BACKGROUND) is None


# A short memo, including the opening and closing paragraphs, can exceed
# the sentence budget even though the entire text is well below 420 chars.
PRE = '朝から雨が降っていた。駅の階段はぬれていた。売店で傘を買った。\n'
POST = '\n夕方には晴れた。月が出ていた。駅まで歩いた。'


@pytest.mark.parametrize('scene', [REPLIES[0], REPLIES[7], REPLIES[8], CHANGES[0],
                                   '家族と過ごしたかったので、私は早めに帰ることにした。',
                                   '私が今日の記録に残したいのは、朝の散歩に出かけたことです。'])
def test_sentence_count_can_trigger_selection_even_in_a_short_memo(scene):
    memo = PRE + scene + POST
    assert long_piece_memo_span(memo) == (len(PRE), len(PRE) + len(scene))
    request = _request(memo, '', 'plus')
    assert _make_piece(request, {'memo_0': scene}) == scene


@pytest.mark.parametrize('text', [
    '朝、駅に着いた。\n' + REPLIES[0] + '\n午後は雨だった。帰りは歩いた。',
    PRE + REPLIES[1] + POST + '前の話は取り消します。',
    PRE + '私が今日の記録に残したいのは、朝の散歩に出かけたことです。' + POST + '実際は姉の話だ。',
    PRE + '私は「おはよう。こんにちは。こんばんは。」と書いた。' + '\n帰りは歩いた。',
    (PRE + REPLIES[0] + POST).replace('\n', ''),
])
def test_never_split_a_short_writable_scene_or_drop_a_qualification(text):
    assert long_piece_memo_span(text) is None


@pytest.mark.parametrize('action', ['翌日、断った。', '翌日、私は断ることに決めた。', '翌日断りました。'])
def test_schedule_check_before_waiting_does_not_hide_the_final_answer(action):
    memo = '私は上司から休日出勤を頼まれた。予定を見た。返事を保留した。'
    req = _request(memo, action, 'plus')
    assert _make_piece(req, {'memo_0': memo, 'memo_action_1': action}) == memo + '\n\n' + action


@pytest.mark.parametrize('scene', [
    PEERS[0][0].replace('窓際', '加藤の窓際'),
    PEERS[0][0].replace('吉田さんは', '同僚は'),
    PEERS[2][0].replace('Ｃさんも', 'Ｂさんも'),
    PEERS[1][0].replace('白がいい', '大野がいい'),
])
def test_short_ambiguous_peers_do_not_fall_back_to_transmitting_names(scene):
    req = _request(scene, '', 'premium')
    prepared = prepare_piece_model_request(req, realization_profile=PROFILE)
    for enabled in (False, True):
        with pytest.raises(ValueError):
            build_piece_model_messages(prepared, include_authoring_constraints=enabled, source_request=req)


@pytest.mark.parametrize('scene,action', [
    (PEERS[0][0], '私は入口を選ぶのをやめた。'),
    (REPLIES[-1], 'その依頼はなくなった。'),
    (PEERS[0][0], '入口を選んだのは私ではなく中村さんだ。'),
    (PEERS[0][0], '訂正、私は入口ではなく窓際を選んだ。'),
    (CHANGES[0], '会場の訂正を取り消した。'),
    (REPLIES[-1], '訂正、引き受けたのは弟だ。'),
])
def test_a_changed_account_in_an_action_cannot_be_ignored(scene, action):
    from cocolon_meaning_experience_engine.piece_semantic_admission import PieceSemanticUnsupported
    with pytest.raises(PieceSemanticUnsupported, match='unresolved_revision'):
        prepare_piece_model_request(_request(scene, action, 'free'), realization_profile=PROFILE)


@pytest.mark.parametrize('scene', [REPLIES[0], PEERS[0][0], CHANGES[1]])
@pytest.mark.parametrize('remark', ['そう書いたのは私の妹だ。', 'これは母の話だ。', 'それは仮の話だ。',
                                    'これは例文です。', 'あれは夢だ。', '選んだのは別人だ。'])
def test_later_disclaimer_is_kept_in_scope(scene, remark):
    assert long_piece_memo_span(BACKGROUND + scene + '\n' + remark + '\n' + BACKGROUND) is None
