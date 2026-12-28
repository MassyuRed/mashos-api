"""Keep the written amount, unit and limitation with the action."""
import pytest
import test_emlis_two_preparations as questions
import test_piece_model_long_memo as saved
from piece_v2_linked_diary import linked_diary_fields
from test_b05_diary_linked_fields import _prepare
from test_piece_later_replies import _make_piece, _request

# Pytest discovers these fixtures by their shared names.
consent = questions.consent
saved_piece_db = saved.saved_piece_db
saved_piece_visual_db = saved.saved_piece_visual_db


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo,action,join', [
    ('今日は本を26ページ読むつもりだったけど、', '６ページ読んで、5分休んでからもう13ページ読んだ。', True),
    ('昨日は日記を18行書きたかったけど、', '２行だけ書いた。15分休憩した。あとで続きを８行書いた。', True),
    ('今日は４キロ走る予定だった。', 'でも、１キロ走って、ベンチで10分間休んでからもう２キロ走った。', False),
    ('今日は小説を35ページ読む予定だったけど、', '12ページ読んで、10分ほど休憩してからもう４ページ読んだ。', True),
    ('ギターを５曲弾くつもりだったけど、', '２曲弾いて、五分休んでから１曲弾いた。', True),
    ('今日はスクワットを40回するつもりだったけど、', '15回して、２分休憩してからさらに10回した。', True),
    ('今日は英語を40分勉強する予定だったけど、', '10分勉強して、5分間休憩してから15分勉強した。', True),
    ('今日は泳ぎたかったけど、', '200メートル泳いで、５分だけ休んでから100メートル泳いだ。', True),
    ('今日は60分歩くつもりだったけど、', '20分歩いて、公園で10分休んだ。', True),
    ('午前中は写真を40枚撮る予定でしたが、', '７枚だけ撮りました。10分間休憩しました。午後にさらに６枚撮りました。', True),
    ('今朝はピアノを40分弾く予定だったけど、', '５分弾いて、30分休んでから再開した。', True),
    ('今日は20分歩きたかったけど、', '８分歩いて、３分休憩した。', True),
    ('本を45ページ読む予定だったけど、', '12ページ読んで、10分の休憩を挟んで、さらに８ページ読んだ。', True),
    ('今日は原稿を15行書くつもりだったけど、', '３行書いて、10分間の休憩の後に、さらに５行書いた。', True),
    ('今夜は20分歩くつもりだったけど、', '10分歩いて、５分ほど休憩をとって、もう５分歩いた。', True),
    ('今朝は本を30ページ読みたかったけど、', '６ページ読んで、１０分休んだ後で、さらに８ページ読んだ。', True),
    ('本を25ページ読むつもりだったけど、', '８ページ読んで、少し休んでからもう５ページ読んだ。', True),
    ('今日は５キロ走る予定だったけど、', '２キロ走って、休憩してからあと１キロ走った。', True),
    ('日記を十行書きたかったけど、', '３行だけ書いた。夕食の後に続きを４行書いた。', True),
    ('今朝は英語を30分勉強する予定だったけど、', '10分しか勉強できなかった。夜にもう15分勉強した。', True),
    ('原稿を６ページ書くつもりだったけど、', '２ページ書いて、残りは翌日に回した。翌日、残りの４ページを書いた。', True),
    ('今日はギターを３曲弾くつもりだったけど、', '１曲弾いて、しばらく休んでからもう１曲弾いた。', True),
    ('今日は小説を30ページ読むつもりだった。', 'でも、10ページしか読めなかった。翌朝、残りの20ページを読んだ。', False),
    ('今日はスクワットを20回する予定だった。', '10回して、少し休んでからもう５回した。', False),
    ('午前中は写真を20枚撮る予定でしたが、', '５枚だけ撮りました。午後にさらに８枚撮りました。', True),
    ('今朝はピアノを30分弾く予定だった。', 'でも、10分だけ弾いて、続きは夜にした。夜に15分弾いた。', False),
    ('今日は40分歩くつもりだったけど、', '15分歩いて、ベンチで休んでからもう10分歩いた。', True),
    ('昨日は本を読むつもりだったけど、', '５ページ読んで、いったん休んだ。翌日、続きを読んだ。', True),
    ('本を30ページ読む予定だったけど、', '5ページだけ読んで、残りは明日に回した。', True),
    ('原稿を10ページ書くつもりだったけど、', '２ページ書いて、続きは明日書くことにした。', True),
    ('今日は５キロ走る予定だったのに、', '２キロ走って、今日はそこで切り上げた。', True),
    ('朝は英語を30分勉強するつもりだったけど、', '10分だけ勉強して、残りは週末に回した。', True),
    ('今日はギターを３曲弾くつもりだったけど、', '１曲弾いて、続きは明日にした。', True),
    ('今日はピアノを30分弾くつもりだったけど、', '10分だけ弾いた。続きは明日にした。', True),
    ('今朝は日記を十行書きたかったけど、', '３行だけ書いて、今日はここでやめた。', True),
    ('今日は本を20ページ読みたかったけど、', '３ページしか読めなかった。続きは明日読むことにした。', True),
    ('今日は写真を20枚撮りたかったけど、', '８枚だけ撮って、家に帰った。', True),
    ('今日は30分歩くつもりだったけど、', '10分歩いて、家に帰った。', True),
    ('英単語を20個覚える予定だったけど、', '３個覚えて、残りは翌日に持ち越した。', True),
    ('午後は小説を１時間読むつもりだったけど、', '５ページ読んで、少し休んだ。', True),
    ('本を30ページ読む予定だった。', 'でも、5ページだけ読んで、残りは明日に回した。', False),
    ('原稿を10ページ書くつもりだった。', 'でも、２ページ書いて、続きは明日書くことにした。', False),
    ('今日は本を30ページ読む予定だったけど、', '結局読めたのは５ページだけだった。', True),
    ('今日は小説を１０ページだけでも読みたくて、', '２ページ読んだ。', True),
    ('帰宅後に３０分散歩しようと思って、', '近所を２０分散歩した。', True),
    ('午前中は2キロ走るつもりだったけど、', '1.5キロしか走れなかった。', True),
    ('昨日は２キロ走る予定だったけど、', '走れたのは１．２キロだけでした。', True),
    ('今日は日記を５行書く予定だったけど、', '書けたのは２行だけだった。', True),
    ('今日は英単語を20個覚えたかったけど、', '６個しか覚えられなかった。', True),
    ('朝は英語を30分勉強するつもりでしたが、', '10分しか勉強できませんでした。', True),
    ('午後は漢字を五個覚えたくて、', '七個覚えた。', True),
    ('夕食の後に30分読書しようと思って、', '15分だけ読書した。', True),
    ('今日は1時間勉強したかったけど、', '20分しかできなかった。', True),
    ('今夜はスクワットを20回するつもりだったけど、', '10回しかできなかった。', True),
    ('今朝は腹筋を30回するつもりだったけど、', '15回しかできなかった。', True),
    ('今日は10分だけストレッチをしようと思って、', '20分ほどストレッチをした。', True),
    ('今日は10分だけ歩こうと思って、', '結局、30分歩いた。', True),
    ('今夜は原稿を三ページ書くつもりだったけど、', '１ページしか書けなかった。', True),
    ('今夜は雑誌を10ページだけ読むつもりだった。', '結局、雑誌を５ページ読んだ。', False),
    ('写真を撮る予定でしたが、', '３枚だけ撮れました。', True),
    ('今朝はバイオリンを弾きたくて、', '２曲弾いた。', True),
    ('今日は本を30ページ読む予定だったけど、', '５ページしか読まなかった。', True),
    ('ギターを3曲弾くつもりでしたが、', '１曲しか弾きませんでした。', True),
    ('昨日は5000歩歩く予定だったけど、', '3000歩しか歩けなかった。', True),
    ('今日は10000歩歩きたかったけど、', '３５００歩しか歩けなかった。', True),
    ('今朝は10分走る予定でしたが、', '５分しか走りませんでした。', True),
    ('今日は小説を20ページ読む予定だった。', '結局、２ページしか小説を読まなかった。', False),
    ('今日は本を20ページ読むつもりだったけど、', '８ページしか読めなかった。', True),
    ('今朝は５キロ走る予定でしたが、', '雨が降っていたので、走れませんでした。', True),
    ('日記を十行書きたかったのに、', '３行しか書けなかった。', True),
    ('昼休みに15分休もうと思って、', '結局、20分休んだ。', True),
    ('午後は写真を５枚撮るつもりでしたが、', '２枚しか撮れませんでした。', True),
    ('久しぶりにギターを２曲弾きたくて、', '三曲弾いた。', True),
    ('今夜は小説を30分読みたかったけど、', '10ページしか読めなかった。', True),
    ('今日は10分だけ散歩しようと思って、', '15分ほど散歩した。', True),
    ('10ページ本を読むつもりだった。', '５ページ読んだ。', False),
    ('午前中はピアノを20分弾く予定でした。', '時間がなくて、弾けませんでした。', False),
    ('寝る前に本を読みたかったけど、', '２ページしか読めなかった。', True),
    ('今日は小説を読もうと思って、', '10ページだけ読んだ。', True),
    ('今朝は日記を書きたかったのですが、', '結局、３行しか書けませんでした。', True),
    ('昼休みに手紙を書くつもりだったけど、', '１行しか書けなかった。', True),
    ('久しぶりにギターを弾きたくて、', '三曲弾きました。', True),
    ('今日はピアノを弾く予定でしたが、', '５分しか弾けませんでした。', True),
    ('今朝は走ろうと思って、', '２キロ走った。', True),
    ('午後は少し休みたくて、', '15分ほど休みました。', True),
    ('久しぶりに泳ぎたかったので、', '500メートル泳いだ。', True),
    ('今日は散歩したかったけど、', '10分しか散歩できなかった。', True),
    ('今日は写真を撮りたかったので、', '３枚撮りました。', True),
    ('午後は本を読みたくて、', '本を三ページ読みました。', True),
    ('夕食の後に本を読みたかった。', '10分ほど本を読んだ。', False),
    ('今日はギターを弾く予定だった。', 'ギターを二曲だけ弾いた。', False),
    ('少し時間ができたので、', '小説を12ページ読んだ。', True),
    ('今日はあまり時間がなかった。', '寝る前に５分だけストレッチをした。', False),
    ('気分転換がしたくて、', '昼休みに十五分ほど散歩した。', True),
    ('少しずつでも続けたいと思った', '英単語を10個覚えた', False),
    ('時間がなくて、', '本を２ページしか読めなかった。', True),
    ('明日は忙しくなりそうだったから', '夕食の後に英語を30分勉強した', True),
    ('ずっと座っていたので、', '近所を20分くらい歩いた。', True),
    ('今日はくたくただった。', '日記を三行だけ書いた。', False),
    ('もう少し練習したかった', 'ピアノを10分しか弾けなかった', False),
    ('少し余裕ができた。', '腕立て伏せを十回した。', False),
])
def test_measured_action_survives_reread_without_rounding(
        saved_piece_visual_db, monkeypatch, consent, tier, memo, action, join):
    db = saved_piece_visual_db
    seen, state = _prepare(db, monkeypatch, tier, memo, action, [memo, action])
    consent(state['owner'])
    result = saved._finish_saved_request(db, monkeypatch, state, fixed_image_format=True)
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
    ('少し時間が取れたので', '朝食の後に英語を1時間30分勉強しました。', True),
    ('時間があった', '２０分ほど本を読んだ', False),
    ('気分転換したくて', '昼休みに20分、近所を歩きました。', True),
    ('もう少し続けたかった', 'スクワットを５回しかできませんでした。', False),
    ('気力が足りなかったので、', '寝る前に英単語を二個しか覚えられなかった。', True),
    ('少しずつでも続けたい。', '日記を5行書けました。', False),
    ('緊張していて、', '3回だけ深呼吸した。', True),
    ('ずっと座っていた', '10分間だけ走れた', False),
    ('余裕ができたので、', 'ギターを二曲弾いた。', True),
    ('今朝は疲れていた。', '昼休みに一時間半昼寝をした。', False),
    ('明日は忙しくなりそうだった。', '文庫本を一冊だけ読んだ。', False),
    ('少しずつでも頑張りたい。', '原稿を８ページ書いた。', False),
])
def test_retains_approximation_and_position_of_measure(memo, action, join):
    req = _request(memo, action, 'plus')
    assert _make_piece(req, dict(memo_0=memo, memo_action_1=action)) == memo + ('' if join else '\n\n') + action
    with pytest.raises(ValueError):
        _make_piece(req, dict(memo_0=memo))


@pytest.mark.parametrize('action', [
    '本を２ページしか読めた。', '本を２ページ読んだ。', '本を２ページしか読まなかった。',
    '本を３ページしか読めなかった。', '本を２冊しか読めなかった。', '本を読めなかった。',
    '弟が本を２ページしか読めなかった。', '本を２ページしか読めなかったらしい。',
])
def test_no_silent_changes_to_amount_actor_or_progress(action):
    req = _request('時間がなくて、', '本を２ページしか読めなかった。', 'premium')
    with pytest.raises(ValueError):
        _make_piece(req, dict(memo_0='時間がなくて、', memo_action_1=action))


@pytest.mark.parametrize('action', [
    '10時30分に走った。', '5分後に散歩をした。', 'あと5分しかない。', '英語を1時間90分勉強した。',
    'ピアノを5ページ弾いた。', '本を2行書いた。', '日記を三行しか書いた。', '近所を二曲歩いた。',
    '10分だけ散歩しようと思った。', '５分しか歩けないかもしれない。', '妹が散歩を十五分した。',
    'スクワットを５回する予定だ。', '英語を30分勉強したそうだ。', '映画を２ページ読んだ。',
    '5分ほど歩いた。やっぱり歩いていない。', '日記を3行書いた。これは公開しないで。',
    '30分ピアノの練習を見ていた。', '小説を1ページだけ読んだらしい。', '小説を1ページだけ読んだが、',
])
def test_no_guessing_actor_clock_goal_or_unit(action):
    assert linked_diary_fields(_request('少し時間ができたので、', action, 'free').source) is None


@pytest.mark.parametrize('action,proposed', [
    ('本を２ページしか読めなかった。', '本を 2 ページしか読めなかった。'),
    ('近所を20分くらい歩いた。', '近所を 20 分くらい歩いた。'),
    ('寝る前に５分だけストレッチをした。', '寝る前に 5 分だけストレッチをした。'),
    ('10分間だけ歩いた', '１０ 分間だけ歩いた'),
    ('英語を1時間30分勉強した。', '英語を 1 時間 30 分勉強した。'),
])
def test_restore_written_digits_and_spacing_only_from_original_action(action, proposed):
    memo = '時間がなくて、'
    req = _request(memo, action, 'premium')
    assert _make_piece(req, {'memo_0': memo, 'memo_action_1': proposed}) == memo + action


@pytest.mark.parametrize('proposed', [
    '小説を1 2ページ読んだ。', '小説を １ ２ ページ読んだ。', '小説を123ページ読んだ。',
    '小説を1.2ページ読んだ。', '小説を１．２ページ読んだ。', '小説を－12ページ読んだ。',
    '小説を+12ページ読んだ。', '小説を1/2ページ読んだ。', '小説を1月2日12ページ読んだ。',
    '小説を12冊読んだ。', '小説を 12 ペ ージ読んだ。', '小説を12\tページ読んだ。',
    '小説を  12ページ読んだ。', '小説を012ページ読んだ。', '小説を 12 ページ読んだ',
    '小説を12ページほど読んだ。', '小説を十二ページ読んだ。', '小説を 12 ページしか読めなかった。',
])
def test_reject_altered_number_unit_or_non_boundary_edits(proposed):
    memo = '少し時間ができたので、'
    req = _request(memo, '小説を12ページ読んだ。', 'free')
    with pytest.raises(ValueError):
        _make_piece(req, dict(memo_0=memo, memo_action_1=proposed))


@pytest.mark.parametrize('target,key,value', [
    ('memo_action_1', 'scalar_start', 1), ('memo_action_1', 'source_id', 'different'),
    ('memo_0', 'source_role', 'OTHER'), ('memo_0', 'field_path', 'memo_action'),
    ('text_fields', 'memo_action', '本を３ページしか読めなかった。'),
    ('received', 'memo_0', '時間がなかったので、'),
])
def test_require_both_original_slots_for_digit_alignment(target, key, value):
    from cocolon_meaning_experience_engine.piece_semantic_admission import _aligned_diary_fields
    from cocolon_meaning_experience_engine.preparation_sources import piece_model_field_slots
    from test_piece_later_replies import prepare_piece_model_request, PROFILE

    memo, action = '時間がなくて、', '本を２ページしか読めなかった。'
    req = _request(memo, action, 'plus')
    material = prepare_piece_model_request(req, realization_profile=PROFILE).payload()
    slots = piece_model_field_slots(material)
    fields = dict(memo_0=memo, memo_action_1='本を 2 ページしか読めなかった。')
    assert _aligned_diary_fields(material, slots, fields) == dict(memo_0=memo, memo_action_1=action)
    targets = dict(slots, text_fields=material['sources'][0]['text_fields'], received=fields)
    targets[target][key] = value
    assert _aligned_diary_fields(material, slots, fields) is fields


@pytest.mark.parametrize('action', [
    '絵本を２ページしか読めなかった。', '３ページ小説を読んだ。', '３曲読んだ。',
    '３ページ書いた。', '５分後に読んだ。', '３ページしか読めた。', '２時に読んだ。',
    '弟が２ページ読んだ。', '２ページ読む予定。', '２ページしか読めなかったそうだ。',
    '３ページ読んだ。訂正、読まなかった。', '３ページ読んだ。公開しないで。',
    '本を３ページ本を読んだ。', '２ページ読んだらしい。', '３ページ読んだので、',
])
def test_measured_result_requires_same_target_action_and_writer(action):
    memo = '少し本を読みたかったけど、'
    assert linked_diary_fields(_request(memo, action, 'plus').source) is None


@pytest.mark.parametrize('proposed', [
    '３行しか書けなかった。', '２ページしか書けなかった。', '２行書いた。',
    '２行しか書かなかった。', '２行しか書けなかった', '２行しか書けなかったかも。',
    '書けなかった。', '母が２行しか書けなかった。', '２行だけ書けた。',
])
def test_omitted_object_does_not_allow_a_changed_result(proposed):
    memo = '日記を書きたかったけれど、'
    req = _request(memo, '２行しか書けなかった。', 'premium')
    with pytest.raises(ValueError):
        _make_piece(req, {'memo_0': memo, 'memo_action_1': proposed})


@pytest.mark.parametrize('memo,action,proposed', [
    ('寝る前に本を読みたかったけど、', '２ページしか読めなかった。', '2 ページしか読めなかった。'),
    ('今朝は日記を書きたかったのですが、', '結局、３行しか書けませんでした。', '結局、3 行しか書けませんでした。'),
    ('今日は小説を読もうと思って、', '10ページだけ読んだ。', '10 ページだけ読んだ。'),
    ('今日は写真を撮りたかったので、', '３枚撮りました。', '3 枚撮りました。'),
])
def test_counter_spacing_keeps_the_original_when_object_is_omitted(memo, action, proposed):
    req = _request(memo, action, 'free')
    assert _make_piece(req, dict(memo_0=memo, memo_action_1=proposed)) == memo + action


@pytest.mark.parametrize('memo,action', [
    ('今日は1時間勉強したかったけど、', '20分だけ読書した。'),
    ('英語を30分勉強するつもりでしたが、', '数学を20分勉強しました。'),
    ('今日も腹筋を20回するつもりだったけど、', '10回しかスクワットをできなかった。'),
    ('原稿を三ページ書くつもりだったけど、', '日記を１ページ書けた。'),
    ('今日は20個英単語を覚えたかったけど、', '６個しか覚えなかったそうだ。'),
    ('漢字を20個覚えたかったけど、', '弟が６個覚えた。'),
    ('英単語を20曲覚えたかったけど、', '６個しか覚えられなかった。'),
    ('今朝は30分歩きたかったけど、', '20回歩いた。'),
    ('15分勉強しようと思って、', '20分しか勉強した。'),
    ('朝は10分だけ読書しようと思って、', '20分読書するつもり。'),
    ('朝は5000歩歩くつもりだったけど、', '3000歩しか歩いた。'),
    ('今日は30分勉強する予定でしたが、', '10曲しか勉強しませんでした。'),
    ('今日は30分勉強する予定でしたが、', '10分しか読書しませんでした。'),
    ('今日は5000ページ読むつもりだったけど、', '５ページしか読まなかった。'),
    ('今日は10分歩こうと思って、', '０１２３歩歩いた。'),
    ('今日も30分走りたかったのに、', '10分しか走らなかったらしい。'),
    ('本を30ページ読む予定だったけど、', '読めたのは５曲だけだった。'),
    ('本を30ページ読む予定だったけど、', '書けたのは５ページだけだった。'),
    ('本を30ページ読む予定だったけど、', '姉が読めたのは５ページだけだった。'),
    ('本を30ページ読む予定だったけど、', '読めなかったのは５ページだけだった。'),
    ('今朝は走る予定でしたが、', '５.０回走った。'),
    ('今日は30分歩こうと思って、', '1.5.2キロ歩いた。'),
    ('本を10曲読むつもりだったけど、', '２ページしか読めなかった。'),
    ('10時に走りたかったけど、', '10分走った。'),
    ('１時間95分休みたかったけど、', '15分休んだ。'),
    ('20ページ本を10ページ読みたかったけど、', '8ページ読んだ。'),
    ('手紙を5行書きたかったけど、', '日記を5行書いた。'),
    ('本を10ページ読む予定でしたが、', '３ページしか読めませんでした。違いました。'),
    ('本を10ページしか読む予定でしたが、', '３ページしか読めませんでした。'),
    ('今朝は２キロ走る予定でしたが、', '３曲しか走れませんでした。'),
    ('今日は5分休みたかったけど、', '後で10分休むつもりだ。'),
    ('今日は5キロ走りたかったけど、', '友達が３キロ走った。'),
    ('弟は10ページ本を読みたかったけど、', '２ページしか読めなかった。'),
    ('今日は5キロ走りたかったけど、', '１キロ走った。公開しないで。'),
    ('約15分休みたかったけど、', '10分しか休めなかったかもしれない。'),
])
def test_goal_is_not_a_clock_or_another_person_or_object(memo, action):
    assert linked_diary_fields(_request(memo, action, 'premium').source) is None


@pytest.mark.parametrize('memo,action', [
    ('本を 20 ページ読みたかったけど、', '8 ページしか読めなかった。'),
    ('本を２０ページ読みたかったけど、', '８ページしか読めなかった。'),
    ('本を20ページ読みたかったけど、', '8ページしか読めなかった。'),
])
def test_two_measures_preserve_each_original_after_digit_spacing(memo, action):
    goal = '本を20ページ読みたかったけど、'
    done = '８ページしか読めなかった。'
    req = _request(goal, done, 'free')
    assert _make_piece(req, {'memo_0': memo, 'memo_action_1': action}) == goal + done


@pytest.mark.parametrize('memo,action', [
    ('本を8ページ読みたかったけど、', '20ページしか読めなかった。'),
    ('本を20ページ読みたかったけど、', '20ページしか読めなかった。'),
    ('本を8ページ読みたかったけど、', '8ページしか読めなかった。'),
    ('本を2 0ページ読みたかったけど、', '8ページしか読めなかった。'),
    ('本を2.0ページ読みたかったけど、', '8ページしか読めなかった。'),
    ('本を20分読みたかったけど、', '8ページしか読めなかった。'),
    ('本を20ページ読んだけど、', '8ページしか読めなかった。'),
    ('本を20ページ読みたかったけど、', '8ページしか読まなかった。'),
    ('本を20ページ読みたかったけど、', '8ページ読めた。'),
    ('本を20ページ読みたかったけど、', '8ページしか読めなかったらしい。'),
])
def test_goal_and_result_cannot_trade_places_or_meanings(memo, action):
    req = _request('本を20ページ読みたかったけど、', '８ページしか読めなかった。', 'plus')
    with pytest.raises(ValueError):
        _make_piece(req, {'memo_0': memo, 'memo_action_1': action})


@pytest.mark.parametrize('candidate', ['1.5 キロ', '１．５キロ', '１.５キロ'])
def test_decimal_distance_is_restored_from_the_record(candidate):
    goal = '午前中は2キロ走るつもりだったけど、'
    done = '1.5キロしか走れなかった。'
    req = _request(goal, done, 'plus')
    fields = {'memo_0': goal.replace('2', ' 2 '), 'memo_action_1': done.replace('1.5キロ', candidate)}
    assert _make_piece(req, fields) == goal + done


@pytest.mark.parametrize('candidate', ['12', '1 .2', '1. 2', '2.1', '1.20', '1,2', '１.４'])
def test_never_join_split_digits_or_change_the_distance(candidate):
    goal, done = '昨日は２キロ走る予定だったけど、', '走れたのは１．２キロだけでした。'
    req = _request(goal, done, 'free')
    with pytest.raises(ValueError):
        _make_piece(req, {'memo_0': goal, 'memo_action_1': done.replace('１．２', candidate)})


@pytest.mark.parametrize('first,second,rendered', [
    ('今日は2km走るつもりだったけど、', '1.5kmしか走れなかった。', '１．５ kmしか走れなかった。'),
    ('本を20ページ読みたかったけど、', '読んだのは２ページだけだった。', '読んだのは2ページだけだった。'),
    ('今日は500メートル泳ぐ予定だったけど、', '泳いだのは５０メートルだけだった。', '泳いだのは50メートルだけだった。'),
])
def test_written_distance_or_inverted_count(first, second, rendered):
    req = _request(first, second, 'plus')
    assert _make_piece(req, {'memo_0': first, 'memo_action_1': rendered}) == first + second


@pytest.mark.parametrize('action', [
    '妹が5ページ読んで、残りは明日にした。', '5ページだけ読んで、続きは明日書くことにした。',
    '5枚撮って、家に帰った。', '5ページ書いて、残りは週末に回した。',
    '5ページ読んで、弟は休んだ。', '5ページ読んで、続きは明日に回したらしい。',
    '5ページ雑誌を読んで、今日はここでやめた。', '5キロ読んで、続きは明日にした。',
])
def test_continuation_does_not_justify_unrelated_account(action):
    assert not linked_diary_fields(_request('本を30ページ読む予定だったけど、', action, 'free').source)


def test_keep_measured_continuation_even_when_it_is_a_plan():
    memo, action = '本を30ページ読む予定だったけど、', '5ページ読んで、続きは明日読むことにした。'
    req = _request(memo, action, 'plus')
    for altered in ['5ページ読んだ。', action.replace('5', '4'), action.replace('明日読むことにした', '翌日読んだ')]:
        with pytest.raises(ValueError):
            _make_piece(req, dict(memo_0=memo, memo_action_1=altered))


@pytest.mark.parametrize('memo,action', [
    ('昨日は漢字を20個覚えようと思って、', '５個覚えて、休憩してからさらに６個覚えた。'),
    ('今日は500メートル泳ぐつもりだったけど、', '200メートル泳いで、少し休んでからもう100メートル泳いだ。'),
    ('小説を20ページ読む予定だった。', '朝に３ページ読んだ。夜に小説を４ページ読んだ。'),
    ('手紙を10行書きたかったけど、', '５行書いて、ひと休みした。あとで続きを書いた。'),
    ('今日は２キロ走るつもりだったけど、', '1.2キロ走って、休憩してからもう0.5キロ走った。'),
    ('今日は本を30分読みたかった。', '午前中は５ページ読んだ。午後にもう10分読んだ。'),
    ('今日は本を15ページ読みたかったけど、', '７ページ読んだ。休憩してからもう３ページしか読めなかった。'),
    ('今日は日記を五行書くつもりだった。', 'でも、２行書いた。翌朝、残りを３行書いた。'),
    ('今日は10分だけ歩こうと思って、', '15分歩いた。しばらく休んでから、さらに10分歩いた。'),
    ('今日は本を20ページ読むつもりだった。', '10ページ読んだ。夕食の後に再開して、４ページ読んだ。'),
])
def test_measured_resumption_preserves_each_attempt(memo, action):
    request = _request(memo, action, 'plus')
    expected = memo + ('\n\n' if memo.endswith('。') else '') + action
    assert _make_piece(request, dict(memo_0=memo, memo_action_1=action)) == expected
    with pytest.raises(ValueError):
        _make_piece(request, dict(memo_0=memo))


@pytest.mark.parametrize('action', [
    '妹が５ページ読んで、休憩してからもう８ページ読んだ。',
    '５ページ読んで、少し休んでから妹が８ページ読んだ。',
    '５ページ読んで、少し休んでから友人と８ページ読んだ。',
    '５ページ読んで、少し休んでからもう８ページ書いた。',
    '５ページ読んで、少し休んでから小説を８ページ読んだ。',
    '５ページ読んで、少し休んでから８ページ小説を読んだ。',
    '５ページ読んで、少し休んでからもう８曲読んだ。',
    '５曲読んで、少し休んでからもう８ページ読んだ。',
    '５ページ読んで、少し休んでからもう８ページしか読めた。',
    '５ページ読んで、少し休んでからもう８ページ読むつもりだった。',
    '５ページ読んで、少し休んでからもう８ページ読もうと思った。',
    '５ページ読んで、少し休んでからもう８ページ読んだらしい。',
    '５ページ読んで、少し休んでからもう８ページ読んだ。訂正、読めなかった。',
    '５ページ読んで、少し休んでからもう８ページ読んだ。これは公開しないで。',
    '５ページ読んだ。翌朝、続きを書いた。',
    '５ページ読んだ。翌朝、残りの６ページを書いた。',
    '５ページ読んだ。翌朝、残りの６冊を買った。',
    '５ページ読んだ。翌朝、残りの６ページを読むことにした。',
    '５ページ読んだ。翌朝、残りの６ページを読んだそうだ。',
    '５ページ読んだ。翌朝、残りの６ページを読んだかもしれない。',
    '５ページ読んだ。翌朝、あと７ページ。',
    '５ページ読んだ。休憩してから、８時に読んだ。',
    '５ページ読んだ。休憩してから、８分後に読んだ。',
    '５ページ読んだ。８ページ読んだ。',
    '５ページ読んだ。弟は休憩した。夜に８ページ読んだ。',
    '５ページ読んだ。残りは明日にした。夜に８ページ走った。',
    '５ページ読んだ。残りは明日にした。翌朝、残りは読んだと聞いた。',
])
def test_measured_resumption_requires_two_supported_parts_and_a_link(action):
    request = _request('本を20ページ読むつもりだったけど、', action, 'free')
    assert not linked_diary_fields(request.source)


@pytest.mark.parametrize('altered', [
    '５ページ読んだ。',
    '翌朝、残りの８ページを読んだ。',
    '８ページ読んだ。翌朝、残りの５ページを読んだ。',
    '５ページ読んだ。翌朝、残りの７ページを読んだ。',
    '５ページ読んだ。翌朝、残りの８ページを読むことにした。',
    '５ページ読んだ。翌朝、残りの８ページを読めなかった。',
    '５ページ読んだ。翌朝、残りの８ページを妹が読んだ。',
    '５ページ読んだ。翌朝、残りの８冊を読んだ。',
    '５ページ読んだ。翌朝、残りの８ページを書いた。',
    '５ページ読んだ。翌朝、残りの８ページを読んだ。全部読めた。',
    '１３ページ読んだ。',
])
def test_cannot_swap_sum_or_omit_progress_after_a_pause(altered):
    memo = '小説を13ページ読む予定だったけど、'
    action = '５ページ読んだ。翌朝、残りの８ページを読んだ。'
    request = _request(memo, action, 'premium')
    with pytest.raises(ValueError):
        _make_piece(request, dict(memo_0=memo, memo_action_1=altered))


def test_restore_width_and_spaces_in_two_results_without_swapping_them():
    memo = '本を25ページ読むつもりだったけど、'
    action = '８ページ読んで、少し休んでからもう５ページ読んだ。'
    request = _request(memo, action, 'free')
    fields = dict(memo_0='本を ２５ ページ読むつもりだったけど、',
                  memo_action_1='8 ページ読んで、少し休んでからもう 5 ページ読んだ。')
    assert _make_piece(request, fields) == memo + action


@pytest.mark.parametrize('pause', ['５時','５分後に','５ページ','０分','５分しか','妹が５分'])
def test_pause_cannot_supply_an_actor_or_an_activity_measure(pause):
    request = _request('本を20ページ読むつもりだったけど、', f'３ページ読んで、{pause}休んでから５ページ読んだ。', 'plus')
    assert not linked_diary_fields(request.source)


@pytest.mark.parametrize('changed', [
    '６ページ読んで、6分休んでからもう13ページ読んだ。',
    '６ページ読んで、13分休んでからもう5ページ読んだ。',
    '６ページ読んで、休んでからもう13ページ読んだ。',
    '19ページ読んだ。',
])
def test_cannot_exchange_or_drop_a_rest_duration(changed):
    memo = '今日は本を26ページ読むつもりだったけど、'
    request = _request(memo, '６ページ読んで、5分休んでからもう13ページ読んだ。', 'free')
    with pytest.raises(ValueError):
        _make_piece(request, dict(memo_0=memo, memo_action_1=changed))


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_each_number_can_have_its_own_boundary_spaces(tier):
    memo = '今日は４キロ走る予定だった。'
    action = 'でも、１キロ走って、ベンチで10分間休んでからもう２キロ走った。'
    request = _request(memo, action, tier)
    spaced = 'でも、1 キロ走って、ベンチで 10 分間休んでからもう 2 キロ走った。'
    fields = dict(memo_0='今日は 4 キロ走る予定だった。', memo_action_1=spaced)
    assert _make_piece(request, fields) == memo + '\n\n' + action
    for altered in ('1 0 分間', '1 分間', '10 時間', '10  分間', '10 分後に', '-10 分間', '1.0 分間'):
        with pytest.raises(ValueError):
            _make_piece(request, dict(fields, memo_action_1=spaced.replace('10 分間', altered)))


_LONG_READING = (
    '今朝は小説を50ページ読みたかったけど、',
    '５ページ読んで、10分休んでからもう５ページ読んだ。昼休みにもう５ページ読んで、少し休んでから、さらに３ページ読んだ。'
    '夕食の後にもう４ページ読んだ。寝る前にもう１ページ読んだ。残りは明日に回した。',
)
_SESSIONS = [
    ('今日は本を25ページ読みたかったけど、', '７ページしか読めなかった。訂正、８ページしか読めなかった。'),
    ('昼休みに写真を12枚撮るつもりだったけど、', '４枚撮った。訂正、４枚ではなく５枚だった。'),
    ('昨日はギターを３曲弾く予定だった。', '２曲弾いた。訂正、１曲だった。'),
    ('朝は４キロ走るつもりだったけど、', '２キロ走った。記録を見直したら、1.8キロだった。'),
    ('今日は英単語を20個覚えたかったけど、', '５個覚えた。訂正、５個ではなく６個覚えた。'),
    ('本を30ページ読むつもりだったけど、', '5ページ読んで、少し休んでから3ページ読んだ。寝る前にあと2ページ読んだ。'),
    ('本を25ページ読むつもりだったけど、', '7ページ読んで、少し休んでからもう3ページ読んだ。残りは明日に回した。'),
    ('今日は30分勉強するつもりだったけど、', '10分勉強した。5分休憩してから、もう10分勉強した。残りは明日に回した。'),
    ('日記を10行書くつもりだったけど、', '3行書いた。夕方にさらに4行書いた。訂正、夕方に書いたのは2行だった。'),
    ('朝から気分が沈んでいた。', '朝は近所を15分歩いた。少し気持ちが軽くなった。'),
    ('疲れていたので、', '家で20分休んだら、少し楽になった。'),
    ('今日は眠くて、', '本を3ページ読んだら、やっぱり眠くなった。'),
    ('今日は本を30ページ読みたかったけど、',
     '５ページ読んで、10分休んでからもう５ページ読んだ。夕方にもう５ページ読んで、少し休んでから、さらに３ページ読んだ。'
     '寝る前にもう１ページ読んだ。残りは明日に回した。'),
    _LONG_READING,
    ('今日は本を25ページ読む予定だったけど、', '７ページ読んだ。訂正、７ページではなく８ページだった。再訂正、８ページではなく７ページだった。'),
    ('少し時間ができたので、', '近所を15分歩いたら、少し気分が晴れた。'),
    ('気分転換がしたくて、', 'ギターを10分弾いたけれど、気持ちは変わらなかった。'),
    ('朝からずっと座っていた。', '川沿いを２キロ走ったら、少し気分がよくなった。'),
    ('今朝は５キロ走るつもりだったけど、', '1.2キロ走った。10分休憩してからもう１キロ走った。夜にさらに0.5キロ走った。'),
    ('英語を30分勉強する予定だったけど、', '英語を10分勉強した。夜にさらに5分勉強した。訂正、夜に勉強したのは８分だった。'),
]


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo,action', _SESSIONS)
def test_save_each_attempt_edit_and_reaction(saved_piece_visual_db, monkeypatch, consent, tier, memo, action):
    test_measured_action_survives_reread_without_rounding(
        saved_piece_visual_db, monkeypatch, consent, tier, memo, action, memo.endswith('、'))


@pytest.mark.parametrize('action', [
    '弟は５ページ読んだ。私は10ページ読んだ。',
    '妹に「５ページ読んだ」と言われた。私は10ページ読んだ。',
    '５ページ読んだ。訂正、妹は３ページ読んだ。',
    '５ページ読んだ。訂正、３ページ読んだそうだ。',
    '５ページ読んだ。訂正、２ページではなく３ページだった。',
    '５ページ読んだ。訂正、５ページではなく３冊だった。',
    '５ページ読んだ。訂正、５ページではなく３ページ書いた。',
    '５ページ読んだ。訂正、６ページだった。再訂正、５ページではなく７ページだった。',
    '５ページ読んだ。夕方に２ページ読んだ。訂正、朝に読んだのは３ページだった。',
    '５ページ読んだ。夕方に２ページ読んだ。訂正、夕方に書いたのは３ページだった。',
    '５ページ読んだ。夕方に２ページ読んだ。訂正、３ページだった。',
    '５ページ読んだ。夕方に２ページ読んだ。訂正、５ページではなく３ページだった。',
    '５ページ読んで、少し休んでから３ページ読んだ。４ページ読んだ。',
    '５ページ読んで、少し休んでから３ページ読んだ。夜に妹が４ページ読んだ。',
    '５ページ読んで、少し休んでから３ページ読んだ。夜に４ページ手紙を書いた。',
    '５ページ読んで、少し休んでから３ページ読んだ。夜に４ページ読んだ。公開しないで。',
    '５ページ読んだ。夜に３ページ読んだ。翌朝、さらに４ページ読んだらしい。',
    '５ページ読んだ。夜に３ページ読んだ。翌朝、さらに４ページ読む予定だった。',
    '５ページ読んだ。夜に３ページ読んだ。翌朝、４曲読んだ。',
])
def test_do_not_use_an_unrelated_revision_or_resume(action):
    assert not linked_diary_fields(_request('今日は本を30ページ読みたかったけど、', action, 'free').source)


@pytest.mark.parametrize('action', [
    '妹が家で20分休んだら、少し楽になった。',
    '家で20分休んだら、妹の気持ちが軽くなった。',
    '家で20分休んだら、少し楽になったそうだ。',
    '家で20分休んだら、少し楽になった。訂正、楽になっていない。',
    '家で20ページ休んだら、少し楽になった。',
    '家で20分休んだら、少し楽になった。公開しないで。',
])
def test_no_partial_measured_reaction(action):
    assert not linked_diary_fields(_request('疲れていたので、', action, 'plus').source)


@pytest.mark.parametrize('memo,action', _SESSIONS)
def test_neither_field_can_disappear_or_change(memo, action):
    req = _request(memo, action, 'premium')
    with pytest.raises(ValueError):
        _make_piece(req, dict(memo_0=memo))
    with pytest.raises(ValueError):
        _make_piece(req, dict(memo_0=memo, memo_action_1=action.split('。')[0]))
    with pytest.raises(ValueError):
        _make_piece(req, dict(memo_0=memo, memo_action_1=action + '全部できた。'))


@pytest.mark.parametrize('memo,action', _SESSIONS)
def test_restore_only_the_original_digit_style_across_all_sessions(memo, action):
    import re

    req = _request(memo, action, 'free')
    spaced = re.sub(r'([0-9０-９])(?=[一-龥ぁ-んァ-ヴ])', r'\1 ', action)
    edited = re.sub('[0-9０-９]', '9', spaced, count=1)
    expected = memo + ('\n\n' if memo.endswith('。') else '') + action
    assert _make_piece(req, dict(memo_0=memo, memo_action_1=spaced)) == expected
    with pytest.raises(ValueError):
        _make_piece(req, dict(memo_0=memo, memo_action_1=edited))
