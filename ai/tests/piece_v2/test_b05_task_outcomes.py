"""Read a complete assignment, the voices it contains and its corrected outcome."""
import pytest

from piece_v2_contract import PieceContractError
from cocolon_meaning_experience_engine.piece_consultation_episode import saved_request_and_reply
from cocolon_meaning_experience_engine.piece_source import long_piece_memo_span
from test_b05_diary_activity_and_reaction import (
    consent as consent,
    saved_piece_db as saved_piece_db,
    saved_piece_visual_db as saved_piece_visual_db,
)
from test_b05_piece_model_saved_pipeline import _provider
from test_piece_later_replies import PROFILE, _make_piece, _request
from test_piece_model_long_memo import _prepare_saved_request, _finish_saved_request


CASES = (
    ('私は先輩から受付と会計を頼まれた。',
     '受付は引き受けたけど、会計は断った。翌日、予定が空いたので会計も引き受けた。'),
    ('私は上司から資料の印刷と配布を頼まれた。',
     '同僚が「印刷なら手伝える」と言ってくれた。私は印刷を引き受け、配布は断った。'),
    ('母から買い出しと掃除を頼まれた。',
     '私は掃除は断ったけれど、買い出しは引き受けた。'),
    ('私は先輩から受付と案内を頼まれた。',
     '一度はどちらも引き受けた。授業と重なったので、翌日、受付だけ断った。'),
    ('私は同僚から資料の確認と印刷を頼まれた。',
     '最初は両方とも引き受けた。予定を確認してから、印刷だけは断った。'),
    ('私は先輩から音響と照明を頼まれた。',
     '照明は引き受けた。音響は断った。言い直すと、音響はまだ返事をしていない。'),
    ('私は上司から会議の進行と記録を頼まれた。',
     '進行は引き受けた。記録は断った。訂正、記録は断ったのではなく、返事を保留した。'),
    ('姉から撮影と編集を頼まれた。',
     '私はどちらも引き受けた。訂正、引き受けたのは撮影だけで、編集は断った。'),
    ('私は同僚から受付と会場の片付けを頼まれた。',
     '受付だけ引き受けた。片付けは断った。翌日、予定が変わり、片付けも引き受けた。'),
    ('私は先輩から会場の案内と資料の配布を頼まれた。',
     '案内は引き受けた。配布は保留した。翌朝、配布も引き受けると伝えた。'),
    ('私は母から掃除と洗濯を頼まれた。',
     '母が「洗濯は明日でもいい」と言った。私は掃除を断って、洗濯を引き受けた。'),
    ('私は上司から会議の記録と司会を頼まれた。',
     '「記録なら手伝える」と同僚が言った。記録は引き受けたが、司会は断った。'),
    ('私は父から掃除と買い出しを頼まれた。',
     '姉が「掃除は私がやる」と言った。私は掃除は断り、買い出しを引き受けた。'),
    ('私は先輩から印刷と製本と配布を頼まれた。',
     '私は印刷と製本を引き受けた。先輩が「配布は来週でもいい」と言った。翌日、配布も引き受けた。'),
    ('私は母から買い物を頼まれた。姉からも買い物を頼まれた。',
     '母の分は引き受けたが、姉の分は断った。訂正、姉の分は断らずに保留した。'),
    ('私は上司から資料の確認と修正を頼まれた。',
     '確認は引き受け、修正は断った。訂正、断ったのは修正ではなく確認だった。修正は引き受けた。'),
    ('私は友人から撮影と録音と編集を頼まれた。',
     '撮影は断った。録音と編集は引き受けた。翌日、録音だけは断ると伝えた。'),
    ('私は店長から清掃と品出しを頼まれた。',
     '最初は清掃を断り、品出しを引き受けた。次の日、勤務時間が変わったので、清掃も引き受けた。'),
    ('私は先輩から受付と会計を頼まれた。',
     '最初は受付を断った。会計は保留した。後日、会計を断り、受付は引き受けた。'),
    ('私は先輩から受付と会計を頼まれた。',
     '私は受付を引き受けた。会計はまだ返事をしていない。'),
    ('先輩から受付と会計を頼まれた。',
     '受付は引き受けた。会計は断った。'),
    ('母から買い出しを頼まれた。姉からも買い出しを頼まれた。',
     '母の分は引き受けたが、姉の分は断った。'),
    ('上司から資料の確認と印刷を頼まれた。',
     'どちらも引き受けた。翌日、印刷だけ断った。'),
    ('私は母から掃除と洗濯を頼まれた。',
     'どちらも引き受けた。あとから時間が足りないと分かって、洗濯は断った。'),
    ('私は先輩から印刷と製本を頼まれた。',
     '印刷は済ませた。製本はまだ終わっていない。'),
    ('私は先輩から撮影と編集を頼まれた。',
     '撮影は終わった。編集は明日に回した。'),
    ('私は上司から資料の確認と修正を頼まれた。',
     '確認は済ませたが、修正はまだできていない。'),
    ('私は先輩から資料の準備と配布を頼まれた。',
     '準備は終わらせた。配布はまだしていない。'),
    ('私は上司から資料の印刷と配布を頼まれた。',
     '印刷はまだできていない。配布もまだできていない。'),
    ('私は姉から撮影と編集を頼まれた。',
     '撮影も編集も済ませた。言い直すと、終わったのは撮影だけで、編集は途中だ。'),
    ('私は先輩から原稿の確認と修正を頼まれた。',
     '確認は済ませた。修正は途中だ。'),
    ('母から買い出しと掃除を頼まれた。',
     '私は買い出しを済ませ、掃除は明日に回した。'),
    ('私は友人から撮影と録音と編集を頼まれた。',
     '撮影と録音は済ませた。編集はまだ始めていない。'),
    ('私は先輩から原稿の確認と修正を頼まれた。',
     'どちらも終わった。言い直すと、確認は終わったけど、修正はまだ途中だ。'),
    ('私は姉から掃除と買い物を頼まれた。',
     '掃除は済ませた。姉が「買い物は明日でもいい」と言った。私は買い物を明日に回した。'),
    ('私は上司から資料の印刷と配布を頼まれた。',
     '印刷は同僚が済ませた。配布は私が済ませた。'),
)

BEFORE = (
    '朝、少し早く目が覚めた。カーテンを開けると、窓の向こうの空は一面の雲だった。'
    'ベランダの植物に水をやって、朝ごはんにパンを焼いた。昨日の夜に作った野菜のスープを温めた。'
    'コーヒーを飲んでいるうちに少しずつ日が差してきた。\n'
    '駅までの道で、花壇の端に白い小さな花が咲いていた。途中のパン屋の前にはいつもより長い列ができていた。'
    '駅の階段を上がると、ちょうど電車が到着した。空いた席に座り、途中まで読んでいた本を開いた。'
    '橋を渡るところで窓の外を見た。川面がきらきら光っていた。\n'
)
AFTER = (
    '\n昼は川沿いの公園でサンドイッチを食べた。大きな木の下には木陰ができていた。'
    '風が吹くたびに木の葉が揺れて、ベンチの上を光が行ったり来たりしていた。'
    '噴水の前を通ると、足元に小さな虹が見えた。\n'
    '帰りは駅の近くにある本屋に寄った。窓のそばの棚に立ち寄って、絵のきれいな図鑑を開いた。'
    '外へ出るころには日が傾いていた。大通りの横断歩道を渡り、坂道をゆっくり下って家に帰った。'
    '玄関で靴をそろえて洗濯物を取り込んだ。夕食の後はシャワーを浴びて早めに布団に入った。'
)


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('index', range(len(CASES)))
@pytest.mark.parametrize('diary', [False, True])
def test_saved_assignment_and_outcomes(saved_piece_visual_db, monkeypatch, consent, tier, index, diary):
    db = saved_piece_visual_db
    focus, action = CASES[index]
    memo = BEFORE + focus + AFTER if diary else focus
    if diary:
        assert len(memo) > 420
    category = '生活' if any(p in focus for p in ('姉', '母', '父')) else '趣味' if '友人' in focus else '仕事'
    record = dict(id='tasks-replies', memo=memo, memo_action=action, category=[category],
                  created_at=db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
                  emotions=['平穏'], emotion_details=[dict(type='平穏', strength='medium')])
    seen = _provider(monkeypatch, record['id'], [focus, action],
                     realization_profile=PROFILE, qwen9b=True)
    state = _prepare_saved_request(db, monkeypatch, record, tier=tier, receive_questions=False)
    consent(state['owner'])
    result = _finish_saved_request(db, monkeypatch, state, fixed_image_format=True)
    assert len(seen) == 1
    slots = seen[0]['prepared']['control']['field_slots']
    assert [(s['field_path'], s['literal']) for s in slots.values()] == [('memo', focus), ('memo_action', action)]
    detail = result['detail']
    # Only the object following the explicit writer is polished. The
    # quotation, model input and saved observation stay untouched.
    visible = action.replace('私は掃除は断', '私は掃除を断')
    assert detail['content_payload']['body_blocks'] == [focus, visible]
    assert detail['piece_text'] == result['preview']['piece_text'] == focus + '\n\n' + visible
    assert detail['visual_recipe']['aspect_ratio'] == '9:16'
    assert (result['original']['memo'], result['original']['memo_action']) == (memo, action)
    assert result['source_unchanged'] and result['emlis_unchanged'] and result['quota_consumptions'] == 1


@pytest.mark.parametrize('index,substitute', [
    (0, '受付は引き受けたけど、会計は断った。'),
    (1, '私は印刷を引き受け、配布は断った。'),
    (1, '上司が「印刷なら手伝える」と言ってくれた。私は印刷を引き受け、配布は断った。'),
    (5, '照明は引き受けた。音響は断った。'),
    (7, '私はどちらも引き受けた。'),
    (9, '案内は引き受けた。配布は保留した。'),
    (12, '私は「掃除は私がやる」と言った。私は掃除は断り、買い出しを引き受けた。'),
    (14, '母の分は引き受けたが、姉の分は断った。'),
    (15, '確認は引き受け、修正は断った。'),
    (16, '撮影は断った。録音と編集は引き受けた。'),
    (24, '印刷も製本も済ませた。'),
    (29, '撮影も編集も済ませた。'),
    (32, '撮影と録音は済ませた。編集も終わった。'),
    (35, '印刷は私が済ませた。配布は同僚が済ませた。'),
])
def test_reject_a_changed_speaker_decision_or_completion(index, substitute):
    focus, action = CASES[index]
    request = _request(BEFORE + focus + AFTER, action, 'premium')
    for fields in (dict(memo_0=focus), dict(memo_0=focus, memo_action_1=substitute)):
        with pytest.raises(PieceContractError):
            _make_piece(request, fields)


@pytest.mark.parametrize('memo,action', [
    (CASES[1][0], '同僚が「印刷なら手伝える」と言った。配布は断った。'),
    (CASES[1][0], '同僚が「製本なら手伝える」と言った。印刷は引き受け、配布は断った。'),
    (CASES[1][0], '同僚が「印刷なら手伝える」と言った。弟が印刷を引き受け、配布は断った。'),
    (CASES[1][0], '同僚が「印刷は引き受けた」と言った。配布は断った。'),
    (CASES[1][0], '同僚が「印刷なら手伝える」と言った。印刷は引き受けた。印刷は断った。'),
    (CASES[5][0], '照明は引き受けた。言い直すと、音響はまだ返事をしていない。'),
    (CASES[6][0], '進行は引き受けた。記録も引き受けた。訂正、記録は断ったのではなく、返事を保留した。'),
    (CASES[6][0], '進行は引き受けた。記録は断った。訂正、記録は断ったのではなく、断った。'),
    (CASES[7][0], '私はどちらも引き受けた。訂正、引き受けたのは撮影だけで、録音は断った。'),
    (CASES[14][0], '母の分は引き受けたが、姉の分は断った。訂正、買い物は断らずに保留した。'),
    (CASES[15][0], '確認は引き受け、修正は断った。訂正、断ったのは修正ではなく確認だった。'),
    (CASES[15][0], '確認は引き受け、修正は断った。訂正、断ったのは修正ではなく確認だった。確認は引き受けた。'),
    (CASES[18][0], '受付は断った。会計は保留した。翌日、会計を断り、会計は引き受けた。'),
    (CASES[20][0], '受付は引き受けた。弟が会計を断った。'),
    (CASES[20][0], '受付は引き受けた。断った。'),
    (CASES[20][0], '受付は引き受けた。会計は断った。これは姉の日記です。'),
    (CASES[24][0], '印刷だけ済ませた。'),
    (CASES[24][0], '印刷は済ませた。製本もまだできていない。'),
    (CASES[24][0], '印刷は済ませた。製本は終わっていないと聞いた。'),
    (CASES[29][0], '撮影も編集も済ませた。言い直すと、終わったのは撮影だけで、撮影は途中だ。'),
    (CASES[29][0], '撮影は済ませた。編集は途中だ。言い直すと、終わったのは撮影だけで、編集は途中だ。'),
    (CASES[35][0], '印刷は同僚が済ませた。配布も済ませた。'),
    (CASES[35][0], '印刷は同僚が済ませた。配布は上司が済ませた。'),
    ('私は先輩から会議の記録と練習の記録を頼まれた。', '記録は済ませた。練習の記録は途中だ。'),
])
def test_never_solve_an_ambiguous_assignment_or_invent_a_second_answer(memo, action):
    assert not saved_request_and_reply(memo, action)


@pytest.mark.parametrize('after', [
    'この依頼はなくなった。', '引き受けたのは友人です。', 'これは作り話です。',
    '姉が代わりに引き受けた。', '翌日、配布の依頼が製本に変わった。',
])
def test_later_qualification_cannot_be_clipped_out_of_a_long_memo(after):
    focus, action = CASES[1]
    assert long_piece_memo_span(BEFORE + focus + '\n' + after + AFTER, action=action) is None
