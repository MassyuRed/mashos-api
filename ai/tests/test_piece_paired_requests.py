"""The two tasks, the writer's reasons and a change to just one reply."""
import json

import pytest

from test_piece_later_replies import (
    BACKGROUND, PROFILE, _make_piece, _request, build_piece_model_messages,
    long_piece_memo_span, prepare_piece_model_request,
)


SCENES = (
    '上司から受付と会場の片付けを頼まれた。私はどちらも引き受けた。翌日、先約と重なったので、会場の片付けだけ断った。',
    '私は友人から撮影と編集を頼まれた。両方引き受けた。翌朝、時間が足りないので、編集だけ断った。',
    '店長から品出しとレジを頼まれました。私はどちらも引き受けました。次の日、レジだけ断りました。',
    '同僚から資料作りと発表を頼まれた。私は資料作りを引き受けた。発表は準備する時間がなかったので断った。',
    '部長から研修の準備と当日の受付を頼まれた。私は研修の準備を引き受けた。当日の受付は断った。',
    '私は先輩から案内と受付を頼まれた。案内は予定が空いていたので引き受けた。受付は先約があったので断った。',
    '上司から会議の進行と議事録の作成を頼まれた。私は会議の進行を引き受け、議事録の作成は断った。',
    '姉から花の手配と飾り付けを頼まれた。僕は飾り付けは断ったが、花の手配は引き受けた。',
    '先生から演奏と司会を頼まれた。私は演奏を断って、司会を引き受けた。',
    '私は先輩から案内と受付を頼まれた。案内は引き受けた。受付は断った。翌日、受付も引き受けた。',
    '上司から会議の進行と議事録の作成を頼まれた。私は会議の進行を引き受けた。議事録の作成も引き受けた。訂正、議事録の作成は断った。',
    '僕は同級生から印刷と製本を頼まれた。印刷は断った。製本も断った。訂正、印刷は引き受けた。',
    '私は先生から合唱の伴奏を頼まれた。練習したかったので、引き受けた。私は先輩から受付を頼まれた。時間が重なったので、断った。',
    '私は弟から買い物を頼まれた。私は母から掃除を頼まれた。掃除は引き受けた。買い物は断った。',
    '私は友人から会場探しを頼まれた。引き受けた。私は同僚から進行を頼まれた。断った。翌日、進行も引き受けた。',
)
SPLIT = (
    ('上司から受付と会場の片付けを頼まれた。', '私はどちらも引き受けた。翌日、先約と重なったので、会場の片付けだけ断った。'),
    ('同僚から資料作りと発表を頼まれた。', '私は資料作りを引き受けた。発表は準備する時間がなかったので断った。'),
    ('部長から研修の準備と当日の受付を頼まれた。', '私は研修の準備を引き受けた。当日の受付は断った。'),
    ('上司から会議の進行と議事録の作成を頼まれた。', '私は会議の進行を引き受け、議事録の作成は断った。'),
    ('姉から花の手配と飾り付けを頼まれた。', '僕は飾り付けは断ったが、花の手配は引き受けた。'),
    ('私は弟から買い物を頼まれた。', '私は母から掃除を頼まれた。掃除は引き受けた。買い物は断った。'),
    ('私は先輩から案内と受付を頼まれた。案内は引き受けた。受付は断った。', '翌日、受付も引き受けた。'),
    ('上司から会議の進行と議事録の作成を頼まれた。私は会議の進行を引き受けた。議事録の作成も引き受けた。', '訂正、議事録の作成は断った。'),
    ('僕は同級生から印刷と製本を頼まれた。印刷は断った。製本も断った。', '訂正、印刷は引き受けた。'),
    ('私は先輩から案内と受付を頼まれた。案内は引き受けた。受付は断った。', '受付も引き受けた。'),
    ('私は先輩から案内と受付を頼まれた。案内は引き受けた。受付は断った。', '翌日、受付は引き受けることにした。'),
    ('上司から冊子の校正と発送を頼まれた。私は校正を引き受けた。', '発送は断った。'),
)


def _long(scene):
    return BACKGROUND + scene + '\n' + BACKGROUND


@pytest.mark.parametrize('scene', SCENES)
@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_preserve_order_and_all_answers(scene, tier):
    request = _request(_long(scene), '会で頼まれた資料を机に置きました。', tier)
    assert _make_piece(request, {'memo_0': scene}) == scene
    with pytest.raises(ValueError):
        _make_piece(request, {'memo_0': scene[:scene.rindex('。', 0, -1) + 1]})


@pytest.mark.parametrize('memo,action', SPLIT)
@pytest.mark.parametrize('long', [False, True])
@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_separate_action_stays_with_the_right_task(memo, action, long, tier):
    req = _request(_long(memo) if long else memo, action, tier)
    prepared = prepare_piece_model_request(req, realization_profile=PROFILE)
    wire = build_piece_model_messages(prepared, include_authoring_constraints=True, source_request=req)
    slots = json.loads(wire[1]['content'])['control']['field_slots']
    fields = {'memo_0': memo, 'memo_action_1': action}
    assert {key: value['literal'] for key, value in slots.items()} == fields
    visible = action.replace('僕は飾り付けは断ったが', '僕は飾り付けを断ったが')
    assert _make_piece(req, fields) == memo + '\n\n' + visible
    with pytest.raises(ValueError):
        _make_piece(req, {'memo_0': memo})
    with pytest.raises(ValueError):
        _make_piece(req, {**fields, 'memo_action_1': '断った。'})


@pytest.mark.parametrize('qualification', [
    '受付の返事を変えた。', '先約があったのは姉だ。', '私はどちらも受けた。',
    'これは私の話ではありません。', 'あくまで予想だ。', '受付は弟が引き受けた。',
    '受付を断ったのは同僚だ。', '断っていません。', '受付は他の人に代わってもらった。',
    '先約があったのは姉で、私は行けた。', 'どちらも受けていません。',
])
def test_never_publish_only_the_earlier_decision(qualification):
    scene = SCENES[5]
    for source in (scene, _long(scene)):
        with pytest.raises(ValueError):
            prepare_piece_model_request(_request(source, qualification, 'plus'), realization_profile=PROFILE)
    assert long_piece_memo_span(_long(scene + '\n' + qualification)) is None


@pytest.mark.parametrize('scene', [
    '私は上司から案内と受付を頼まれた。案内は引き受けた。受付は弟が断った。',
    '私は上司から案内と受付を頼まれた。案内は断った。案内は引き受けた。',
    '上司から案内と受付を頼まれた。案内を引き受けた。受付を断った。',
    '私は上司から研修の受付と講演の受付を頼まれた。研修の受付を引き受けた。受付を断った。',
    '私は上司から案内と受付を頼まれた。どちらも引き受けた。翌日、印刷だけ断った。',
    '私は上司から案内と受付を頼まれた。案内は引き受けた。受付も断った。',
])
def test_unresolved_pair_is_not_an_excerpt(scene):
    assert long_piece_memo_span(_long(scene)) is None
