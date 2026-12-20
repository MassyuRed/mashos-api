"""A correction belongs to one decision, and a name can follow a quotation."""
import json

import pytest

from cocolon_meaning_experience_engine.piece_source import long_piece_memo_span
from test_piece_linked_diary import test_exact_source_blocks_and_rejection_of_altered_reasons as check_blocks
from test_piece_model_long_memo import BACKGROUND, PieceContractError
from test_piece_multiple_interactions import _candidate


RESTATED = (
    '私は兄と陶器市について話した。兄は「白い皿がいい」と言った。兄は「雪みたいな色がいい」と言い換えた。兄はまた「白い皿がいい」と言った。私は青い皿を買った。',
    '僕は母と天体観測について話した。母は「月を見たい」と言った。次に「満月を眺めたい」と言い換えた。最後に「月を見たい」と言った。\n僕は望遠鏡を用意した。',
    '僕は友人と散策について話した。友人は「林を歩こう」と言い、「木陰の道にしよう」と言い換え、また「林を歩こう」と言った。僕は林を選んだ。',
    '私は妹とポスターについて話した。妹は「文字は大きく」と言った。妹は「遠くから読めるように」と言った。妹は「文字は大きく」と言った。\n私は文字を大きくした。',
    '私は父に椅子について相談した。\n「父：木がいい。父：木製がいい。父：木がいい」と言われた。私は布張りの椅子に決めた。',
    '私は祖母と誕生日について話した。祖母は「紅茶がいい」と言った。祖母は「香りのよいお茶がいい」と言い直した。祖母はもう一度「紅茶がいい」と言った。私は紅茶を選んだ。',
    '僕は同僚と展示台について話した。\n同僚は「低くしよう」と言った。同僚は「子どもの目の高さにしよう」と言い換えた。最後に同僚は「低くしよう」と言った。僕は台を低くした。',
    '私は姉と弟に夕食について相談した。姉は「うどんがいい」と言った。姉は「温かい麺がいい」と言い換えた。弟は「そばがいい」と言った。姉は「うどんがいい」と言った。私はそばを選んだ。',
    '私は先輩と記念撮影について話した。先輩は「外で撮ろう」と言い、「庭で撮ろう」と言い直し、最後に「外で撮ろう」と言った。私は庭に決めた。',
)
MIXED = (
    '私は朗読会の会場を和室に決めた。私は朗読会の開始時刻を十時に決めた。\n訂正。私は朗読会の会場を図書室に決めた。再訂正。私は朗読会の会場を視聴覚室に決めた。',
    '僕は旅行の行き先を金沢に決めた。僕は旅行の移動手段を電車に決めた。行き先を富山に決め直した。行き先を福井に決め直した。',
    '私は同僚に懇親会について相談した。私は受付を引き受けると決めた。私は司会を断ると決めた。訂正。私は受付を断ると決めた。再訂正。私は受付を引き受けると決めた。',
    '私は写真展の会場を公民館に決めた。訂正。私は写真展の会場を市民会館に決めた。私は写真展の日程を水曜に決めた。再訂正。私は写真展の会場をホールに決めた。',
    '僕は遠足の集合場所を駅前に決めた。僕は遠足の集合時間を九時に決めた。\n訂正：集合時間を八時に決めた。再訂正：集合時間を十時に決めた。',
    '私は姉に手芸教室について相談した。私は参加すると決めた。私は材料係を引き受けると決めた。訂正。私は参加しないと決めた。再訂正。私は参加すると決めた。',
    '私は販売会の品物を栞に決めた。私は販売会の場所を駅前に決めた。雨が降ったので、場所を地下街に決め直した。風が強かったので、場所を店内に決め直した。',
    '私は弟に自治会について相談した。私は清掃を断ることにした。訂正。私は清掃を引き受けることにした。私は集金を引き受けることにした。再訂正。私は清掃を断ることにした。',
    '僕は演奏会の会場を講義室に決めた。僕は演奏会の曲目を春の歌に決めた。\n席が足りなかったので、会場を劇場に決め直した。音が響きすぎたので、会場を音楽堂に決め直した。',
)
AFTER = (
    '私は姉と妹に昼食について相談した。「おにぎりがいい」と言ったのは妹だった。「サンドイッチがいい」と言ったのは姉だった。私はおにぎりを選んだ。',
    '僕は父と母に帰り道について相談した。\n「坂道を下ろう」と母が言った。「川沿いを歩こう」と父が言った。僕は川沿いを歩いた。',
    '私は同僚と後輩に表彰式について相談した。「花を渡そう」「賞状を作ろう」。最初の発言は後輩で、次の発言は同僚だった。私は花を渡した。',
    '私は先生と先輩に合唱について相談した。「私は高音がいい」「私は低音がいい」。一つ目は先輩の発言で、二つ目は先生の発言だった。私は低音を選んだ。',
    '僕は叔父と叔母に犬小屋について相談した。「板を使おう」と話したのは叔母だった。\n「レンガがいい」と話したのは叔父だった。僕は板を選んだ。',
    '私は友人と弟に山歩きについて相談した。\n「早朝に出よう」「午後にしよう」。前者は弟、後者は友人の言葉だった。私は早朝に決めた。',
    '私は父と母に庭の花について相談した。「菊がいい」と父が言った。「椿がいい」と母が言った。「菊がいい」と父が言った。私は椿を植えた。',
    '私は姉と兄に雑貨店について相談した。「月曜はどう？」「火曜なら行ける」。最初に言ったのは兄で、次に言ったのは姉だった。私は火曜に決めた。',
    '僕は祖母と祖父に初詣について相談した。「朝がいい」と言ったのは祖父だ。「夕方がいい」と言ったのは祖母だ。僕は昼に決めた。',
)
BRIEF = (
    '妹は「風鈴がほしい」と言い、「涼しい音がほしい」と言い換え、最後に「風鈴がほしい」と言った。私は風鈴を買った。',
    '私は読書会の場所を教室に決めた。私は読書会の曜日を火曜に決めた。訂正。曜日を水曜に決めた。再訂正。曜日を火曜に決めた。',
    '「丸い箱がいい」と言ったのは弟だった。「四角い箱がいい」と言ったのは姉だった。私は丸い箱を選んだ。',
)

CROSS_FEATURE = (
    '菓子の相談で、姉は「栗がいい」と言い、「栗を使ったものがいい」と言い換えた後、もう一度「栗がいい」と言った。秋を感じたかったので、私は栗きんとんを選んだ。',
    '贈り物の相談で、父は「時計がいい」と言った。父は「時間がわかる物がいい」と言い換えた。父はまた「時計がいい」と言った。僕は腕時計を選んだ。',
    '上映会の相談で「私は短編がいい」と叔父が言った。「私は長編がいい」と叔母が言った。終電に間に合わせたかったので、私は短編を選んだ。',
    '布地の相談で「私は絹がいい」「私は綿がいい」。最初の発言は母、二つ目の発言は姉だった。自宅で洗いたかったので、私は綿を選んだ。',
    '私は運動会の集合場所を裏門に決めた。準備に間に合うので、集合時刻は八時に決めた。集合場所を訂正、花壇前に決めた。集合場所を再訂正、階段が少ないので、体育館前に決めた。',
    '僕は勉強会の開始時刻を十時に決めた。開始時刻を訂正、十一時に決めた。駅から近いので、会場は集会所に決めた。開始時刻を再訂正、全員がそろうので、正午に決めた。',
)
ORDERED = (
    '休憩場所の相談で「東屋がいい」「芝生がいい」「ベンチがいい」。最初と最後の発言は祖父、二つ目は母だった。私は芝生に決めた。',
    '額縁の相談で「木がいい」「金属がいい」「木がいい」。最初と最後は友人の発言で、二つ目は先輩の発言だった。私は金属を選んだ。',
    '旅行先の相談で「奈良にしよう」「滋賀に行きたい」「京都がいい」。発言者は順に先輩、後輩、同僚だった。僕は奈良を選んだ。',
    '行き方の相談で「電車がいい」「船がいい」「歩きたい」「電車がいい」。発言者は順に母、弟、姉、母だった。私は船を選んだ。',
    '紙の相談で「横がいい」と弟が言い、「横長がいい」と言い換え、また「横がいい」と言った。私は縦に決めた。',
)
SWEET, WATCH, SHOW, CLOTH, SPORTS, STUDY = CROSS_FEATURE
PLATE, MOON, WOODS, POSTER, CHAIR, TEA, STAND, SOBA, CAMERA = RESTATED
ROOM, TOUR, MEAL, GALLERY, TIME, CRAFTS, STORE, JOB, CONCERT = MIXED
RICE, RIVER, PRIZE, CHORUS, DOG, HIKE, FLOWER, SHOP, NEW_YEAR = AFTER


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('focus', RESTATED + MIXED + AFTER + BRIEF + CROSS_FEATURE + ORDERED)
def test_whole_scene_keeps_the_exact_evidence_and_original_blocks(tier, focus):
    if focus != STORE:
        check_blocks(tier, focus)
        return
    # One split character is encoded as a whole code point in the prompt,
    # never in the original evidence or in the piece.
    from test_piece_model_long_memo import PROFILE, saved_request, prepare_piece_model_request, build_piece_model_messages
    req = saved_request(tier=tier, focus=focus)
    prepared = prepare_piece_model_request(req, realization_profile=PROFILE)
    _, msg = build_piece_model_messages(prepared, include_authoring_constraints=True, source_request=req)
    sent = json.loads(msg['content'])['control']['field_slots']['memo_0']['literal']
    assert sent == focus.replace('栞', '【U681E】')
    assert _candidate(focus, [sent]) == focus
    # The wrong article is never accepted or repaired.
    with pytest.raises(PieceContractError):
        _candidate(focus, [focus.replace('栞', '棚')])
    from piece_9b_json import decode_selected_memo
    original = {'memo_0': {'field_path': 'memo', 'literal': focus}}
    for wrong in [sent.replace('681E', '68DA'), sent.replace('駅前', '店内'), sent[:-1]]:
        with pytest.raises(ValueError, match='character_spelling'):
            decode_selected_memo({'memo_0': wrong}, original)
        with pytest.raises(PieceContractError, match='piece_model_receipt_invalid_format'):
            _candidate(focus, [wrong])


@pytest.mark.parametrize('focus,changed', [
    (ORDERED[0], ORDERED[0].replace('祖父、二つ目は母', '母、二つ目は祖父')),
    (ORDERED[2], ORDERED[2].replace('先輩、後輩、同僚', '同僚、後輩、先輩')),
    (ORDERED[4], ORDERED[4].replace('と弟が言い', 'と姉が言い')),
    (CLOTH, CLOTH.replace('母、二つ目の発言は姉', '姉、二つ目の発言は母')),
    (SPORTS, SPORTS.replace('集合時刻は八時', '集合時刻は七時')),
    (STUDY, STUDY.replace('全員がそろうので、', '')),
    (SHOW, SHOW.replace('と叔父が言った', 'と叔母が言った')),
    (PLATE, PLATE.replace('雪みたいな色', '白い皿')),
    (MOON, MOON.replace('最後に「月を見たい」と言った。', '')),
    (WOODS, WOODS.replace('「木陰の道にしよう」と言い換え、', '')),
    (SOBA, SOBA.replace('弟は', '姉は')),
    (ROOM, ROOM.replace('十時', '九時')),
    (TIME, TIME.replace('集合時間を八時', '集合時間を九時')),
    (MEAL, MEAL.replace('司会を断る', '司会を引き受ける')),
    (JOB, JOB.replace('私は清掃を断ることにした。', '', 1)),
    (STORE, STORE.replace('風が強かったので、', '')),
    (CONCERT, CONCERT.replace('音楽堂', '講義室')),
    (RICE, RICE.replace('妹だった', '姉だった')),
    (RIVER, RIVER.replace('と母が言った', 'と父が言った')),
    (PRIZE, PRIZE.replace('最初の発言は後輩で、次の発言は同僚だった。', '')),
    (CHORUS, CHORUS.replace('先輩の発言で、二つ目は先生', '先生の発言で、二つ目は先輩')),
    (HIKE, HIKE.replace('「早朝', '「友人：早朝')),
    (FLOWER, FLOWER.replace('「菊がいい」と父が言った。', '', 1)),
])
def test_never_exchange_edit_or_drop_a_recorded_turn(focus, changed):
    with pytest.raises(PieceContractError):
        _candidate(focus, changed.splitlines())


@pytest.mark.parametrize('focus', [
    ORDERED[0].replace('「芝生がいい」', ''),
    ORDERED[1].replace('最初と最後', '最初'),
    ORDERED[2].replace('順に', ''), ORDERED[3].replace('、姉、母', '、姉'),
    ORDERED[3].replace('、姉、母', '、姉、誰か'),
    ORDERED[4].replace('また「横がいい」', 'また「縦がいい」'),
    STUDY.replace('開始時刻を再訂正', '会場を再訂正'),
    STUDY.replace('会場は集会所', '集合時間は昼'),
    SPORTS.replace('花壇前', '裏門'),
    SPORTS.replace('再訂正、階段が少ないので、', '再訂正、姉が言ったので、'),
    CLOTH.replace('二つ目の発言は姉', '二つ目の発言は母'),
    SWEET.replace('栗を使ったものがいい', '栗がいい'),
    WATCH.replace('父はまた', '姉はまた'),
    PLATE.replace('雪みたいな色がいい', '「白」'),
    PLATE.replace('兄は「雪', '弟は「雪'), MOON.replace('母と', '父と母と'),
    WOODS.replace('友人は', '兄は'), TEA.replace('もう一度「紅茶', 'もう一度「水'),
    SOBA.replace('弟は「そば', '友人は「そば'), CAMERA.replace('私は庭に', '先輩は庭に'),
    ROOM.replace('朗読会の会場を図書室', '演奏会の会場を図書室'),
    ROOM.replace('朗読会の会場を図書室', '朗読会の開始時刻を八時'),
    ROOM.replace('再訂正。私は', '再訂正。姉は'),
    TOUR.replace('行き先を福井', '集合場所を福井'),
    MEAL.replace('受付を断る', '司会を引き受ける'),
    TIME.replace('再訂正：集合時間', '再訂正：集合場所'),
    CRAFTS.replace('私は材料係', '姉は材料係'),
    STORE.replace('場所を店内', '場所を地下街'),
    JOB.replace('再訂正。', '仮に、'), CONCERT + '訂正。まだ決めていない。',
    RICE.replace('妹だった', '兄だった'), RIVER.replace('母が', '父が'),
    PRIZE.replace('後輩で', '部長で'), CHORUS.replace('二つ目', '一つ目'),
    HIKE.replace('後者は友人', '後者は弟'), SHOP.replace('次に言ったのは姉', '次に言ったのは誰か'),
    NEW_YEAR.replace('だ。', 'らしい。'), PRIZE + 'ほかの人の発言だった。',
    'この話は創作だ。\n' + CHORUS, PLATE + '\n訂正。私は何も買わなかった。',
    TIME + '\n' + GALLERY, HIKE + '\n' + TIME,
])
def test_an_unrelated_name_target_or_qualification_never_yields_a_shorter_scene(focus):
    assert long_piece_memo_span(BACKGROUND + focus + '\n' + BACKGROUND) is None
