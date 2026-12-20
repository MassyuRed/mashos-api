"""Whole authored episodes: distinguish motives, retractions and named peers."""
import json
import pytest

from cocolon_meaning_experience_engine.piece_source import long_piece_memo_span
from test_piece_linked_diary import test_exact_source_blocks_and_rejection_of_altered_reasons as check_blocks
from test_piece_model_long_memo import (
    BACKGROUND, PieceContractError, PROFILE, build_piece_model_messages,
    prepare_piece_model_request, saved_request,
)
from test_piece_multiple_interactions import _candidate


ACCOUNTS = (
    '上司から週末の棚卸しを頼まれた。部下ならすぐ応じるものだと思って、私は引き受けた。',
    '上司から新人研修の講師を頼まれた。私は一度やってみたかったので、引き受けた。',
    '先輩から日曜の受付を頼まれた。家族との約束があったので、私は断った。',
    '私は後輩から資料の確認を頼まれた。後輩が自分で見直す時間を残したかったので、返事を保留した。',
    '母から買い物を頼まれた。私は引き受けた。引き受けたのは、久しぶりに一緒に歩きたかったからだ。',
    '友人から同窓会の幹事を頼まれた。手帳を見た。自分の予定も大切にしたかったので、私は返事を保留した。',
    '私は上映会の会場を講堂に決めた。開始時刻を六時にした。持ち物を毛布にした。会場を中庭に決め直した。開始時刻を七時に決め直した。持ち物を上着に決め直した。',
    '僕は宿泊研修の日程を土曜にした。移動手段をバスにした。宿泊先を旅館にした。訂正、日程を金曜にした。訂正、宿泊先を民宿にした。',
    '私は朗読会の会場を公民館に決めた。時間を二時にした。会場を訂正、図書館にした。会場の訂正を取り消した。時間を三時に決め直した。',
    '私は夏合宿の出発日を火曜にした。宿泊先を旅館にした。出発日を訂正、水曜にした。宿泊先を訂正、民宿にした。出発日の訂正を撤回した。',
    '夕飯の相談で「麺がいい」「米がいい」。発言者は順に姉、父だった。訂正、最初の発言は姉ではなく母だった。今の訂正を取り消した。私はお米を炊いた。',
    '僕は父と母に庭木について相談した。「桜がいい」と言ったのは母だった。訂正。「桜がいい」と言ったのは父だった。訂正を撤回した。僕は桜を植えた。',
    '絵の相談で「姉：海がいい。妹：山がいい」。訂正、最初の発言は姉ではなく兄だった。この訂正を取り消す。景色を楽しみたかったので、私は海を選んだ。',
    '絵の相談で「兄：川がいい。弟：湖がいい」。訂正、二つ目の発言は弟ではなく妹だった。この訂正を撤回する。静かさを優先したかったので、私は湖を選んだ。',
    '私は会食の料理を和食に決めた。会場を別館に決めた。時間を五時に決めた。訂正、料理を中華にした。会場を本館に決め直した。時間を六時に決め直した。',
    '上司から工場の案内を頼まれた。一度やってみたかったので、私はその場で引き受けた。',
    '祖母から買い物を頼まれた。私は手帳を見た。先約があったので、私は断りました。',
)

PEERS = (
    ('私は同僚のＡさんと同僚のＢさんに席替えについて相談した。Ａさんは「窓側がいい」と言った。Ｂさんは「廊下側がいい」と言った。私は真ん中を選んだ。',
     '私は一人目の同僚と二人目の同僚に席替えについて相談した。一人目の同僚は「窓側がいい」と言った。二人目の同僚は「廊下側がいい」と言った。私は真ん中を選んだ。'),
    ('僕は友人のAさんと友人のBさんに旅行について相談した。Aさんは「海がいい」と言った。Bさんは「山がいい」と言った。僕は山を選んだ。',
     '僕は一人目の友人と二人目の友人に旅行について相談した。一人目の友人は「海がいい」と言った。二人目の友人は「山がいい」と言った。僕は山を選んだ。'),
    ('私は先輩の甲さんと先輩の乙さんにチラシについて相談した。甲さんは「白がいい」と言った。乙さんは「青がいい」と言った。私は青を選んだ。',
     '私は一人目の先輩と二人目の先輩にチラシについて相談した。一人目の先輩は「白がいい」と言った。二人目の先輩は「青がいい」と言った。私は青を選んだ。'),
    ('生地の相談で、同僚の田中さん「青がいい」同僚の山田さん「白がいい」。統一感を優先したかったので、私は紺を選んだ。',
     '生地の相談で、一人目の同僚「青がいい」二人目の同僚「白がいい」。統一感を優先したかったので、私は紺を選んだ。'),
    ('私は友人の佐藤さんと友人の高橋さんに昼食について相談した。高橋さんは「そばがいい」と言った。佐藤さんは「うどんがいい」と言った。私はそばを選んだ。',
     '私は一人目の友人と二人目の友人に昼食について相談した。二人目の友人は「そばがいい」と言った。一人目の友人は「うどんがいい」と言った。私はそばを選んだ。'),
    ('色の相談で、後輩の林さん「水色がいい」後輩の清水さん「黄色がいい」。私は水色を選んだ。',
     '色の相談で、一人目の後輩「水色がいい」二人目の後輩「黄色がいい」。私は水色を選んだ。'),
)


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('focus', ACCOUNTS)
def test_motive_or_withdrawal_cannot_be_detached(tier, focus):
    check_blocks(tier, focus)


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('scene,public', PEERS)
def test_disclosure_order_stays_stable_even_when_the_second_person_speaks_first(tier, scene, public):
    original = saved_request(focus=scene, tier=tier)
    prepared = prepare_piece_model_request(original, realization_profile=PROFILE)
    for enabled in (False, True):
        _, wire = build_piece_model_messages(prepared, include_authoring_constraints=enabled,
                                              source_request=original)
        assert 'さん' not in wire['content']
        assert json.loads(wire['content'])['control']['field_slots']['memo_0']['literal'] == public
    assert scene in original.source.original_text
    assert _candidate(scene, [public]) == public


@pytest.mark.parametrize('scene,public', PEERS)
def test_do_not_leak_real_names_or_merge_two_speakers(scene, public):
    for altered in (scene, public.replace('一人目', '二人目'), public.replace('二人目', '一人目', 1)):
        with pytest.raises(PieceContractError):
            _candidate(scene, [altered])


@pytest.mark.parametrize('source', [
    ACCOUNTS[0].replace('私は', '同僚は'),
    ACCOUNTS[1].replace('上司から', '弟は上司から'),
    ACCOUNTS[2].replace('私は', '父は'),
    ACCOUNTS[3].replace('返事を保留', '妹が返事を保留'),
    ACCOUNTS[4].replace('引き受けたのは', '断ったのは'),
    ACCOUNTS[5].replace('手帳を見た。', '弟が返事をした。'),
    ACCOUNTS[6].replace('持ち物を上着', '時間を上着'),
    ACCOUNTS[6].replace('開始時刻を七時', '七時'),
    ACCOUNTS[7].replace('日程を金曜', '曜日を金曜'),
    ACCOUNTS[8].replace('会場の訂正', '時間の訂正'),
    ACCOUNTS[9].replace('出発日の訂正', '訂正'),
    ACCOUNTS[9].replace('出発日の訂正', '予算の訂正'),
    ACCOUNTS[10].replace('姉ではなく母', '父ではなく母'),
    ACCOUNTS[10].replace('今の訂正', '夕飯の相談'),
    ACCOUNTS[11].replace('訂正。「桜がいい」と言ったのは父だった。', ''),
    ACCOUNTS[12].replace('最初の発言は姉', '最初の発言は妹'),
    ACCOUNTS[13].replace('二つ目の発言は弟', '三つ目の発言は弟'),
    PEERS[0][0].replace('Ｂさん', 'Ａさん'),
    PEERS[0][0].replace('Ｂさん', 'Aさん'),
    PEERS[1][0].replace('Bさんは', 'Cさんは'),
    PEERS[3][0].replace('山田さん', '田中さん'),
    PEERS[4][0].replace('高橋さんは', '友人は'),
    PEERS[5][0].replace('黄色がいい', '林さんがいい'),
    PEERS[4][0].replace('そばがいい', '佐藤が好きなそばがいい'),
    PEERS[4][0].replace('私はそば', '私は佐藤とそば'),
    PEERS[3][0].replace('生地の相談', '山田の生地の相談'),
    PEERS[0][0].replace('窓側がいい', 'aと窓側がいい'),
    ACCOUNTS[1] + '\nやっぱり引き受けなかった。',
    'これは創作です。\n' + ACCOUNTS[9],
])
def test_ambiguous_or_retracted_episode_must_not_yield_a_prefix(source):
    assert long_piece_memo_span(BACKGROUND + source + '\n' + BACKGROUND) is None


@pytest.mark.parametrize('later', ['上司の話は創作です。', '断ったのは同僚だ。', '訂正、まだ決めていない。'])
def test_a_later_action_can_change_the_whole_reading(later):
    assert long_piece_memo_span(BACKGROUND + ACCOUNTS[0] + '\n' + BACKGROUND, action=later) is None


@pytest.mark.parametrize('later', [
    '引受けたのは弟だ。', '承諾したのは同僚です。', '頼まれたのは私の父だ。',
    '依頼はなくなった。', 'これは全部夢だった。', 'それは夢だった。', '依頼自体が白紙になった。',
])
def test_do_not_leave_a_cancelled_request_or_changed_actor_out_of_the_excerpt(later):
    scene = BACKGROUND + ACCOUNTS[0] + '\n'
    assert long_piece_memo_span(scene + later + '\n' + BACKGROUND) is None
    assert long_piece_memo_span(scene + BACKGROUND, action=later) is None


def test_an_unrelated_note_about_a_document_does_not_reassign_a_request():
    scene = BACKGROUND + ACCOUNTS[0] + '\n' + BACKGROUND
    assert long_piece_memo_span(scene, action='頼まれた資料を机に置きました。') is not None
