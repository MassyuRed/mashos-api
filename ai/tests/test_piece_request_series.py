"""Keep the complete account of what was asked, by whom and how the writer replied."""
import json
import os

import httpx
import pytest

from test_emlis_two_preparations import consent as consent
from test_piece_later_replies import (
    PRE, POST, PROFILE, _make_piece, _request, long_piece_memo_span, prepare_piece_model_request,
)
from test_piece_model_long_memo import (
    PIECE_FIELD_SLOTS_FORMAT, _finish_saved_request, _prepare_saved_request,
    saved_piece_db as saved_piece_db, saved_piece_visual_db as saved_piece_visual_db,
)


# Includes changes of the task itself, distinct people asking for the same
# task, a different answer order and a later revision of just one of three.
SPLIT = (
    ('私は先輩から印刷と製本と配布を頼まれた。', '配布だけ断った。製本は引き受けた。印刷も引き受けた。'),
    ('店長から清掃、品出し、レジを頼まれた。', '私は三つとも引き受けた。翌日、授業と重なったのでレジだけ断った。'),
    ('私は母から買い物を頼まれた。姉から買い物を頼まれた。', '姉の分は断った。母の分は引き受けた。'),
    ('私は弟から引っ越しの手伝いを頼まれた。引き受けた。', '兄から引っ越しの手伝いを頼まれた。予定が重なったので断った。'),
    ('私は先輩から会場の受付を頼まれた。', '翌日、受付の依頼が案内に変わった。案内は引き受けた。'),
    ('私は母に掃除を頼まれた。', '翌日、母から掃除の代わりに買い物を頼まれた。私は断った。'),
    ('私は父から留守番を頼まれた。', '断った。'),
    ('私は祖母から庭の草むしりを頼まれた。', '一緒に作業したかったので引き受けた。'),
    ('友人に犬の散歩を頼まれた。', '私はまだ返事をしていない。'),
    ('私は同僚から電話番を頼まれた。', '迷ったけど、断った。'),
    ('私は友人に送迎を頼まれた。', '返事を待ってもらった。'),
    ('私は部長から発表を頼まれた。', '返事はまだしていません。'),
    ('私は上司から編集と印刷と配布を頼まれた。', '印刷と配布は引き受けた。編集は時間が足りないので断った。'),
    ('私は姉と母からそれぞれ買い出しを頼まれた。', '姉の分は断った。母の分は引き受けた。'),
    ('私は店長から清掃と品出しとレジを頼まれた。', 'レジだけ断った。残りの二つは引き受けた。'),
)
SCENES = (
    '私は友達から会場探しと買い出しと飾り付けを頼まれた。買い出しは先約があったので断った。会場探しは引き受けた。飾り付けは保留した。',
    '私は上司から資料作りを頼まれた。先輩からも資料作りを頼まれた。上司からの依頼は引き受けた。先輩からの依頼は断った。',
    '私は部長から会計を頼まれた。引き受けた。翌日、会計から受付に変更になった。時間が合わなかったので受付は断った。',
    '姉から撮影と録音と編集を頼まれた。私は録音を引き受け、撮影を断り、編集は保留した。',
    '僕は父から掃除を頼まれた。母から洗濯を頼まれた。兄から草取りを頼まれた。草取りは断った。洗濯は引き受けた。掃除も引き受けた。',
    '私は上司に受付と司会を頼まれた。どちらも引き受けた。翌日、受付の依頼が案内に変わった。案内は断った。',
)
TIERS = ('free', 'plus', 'premium')
NO_STOPS = (
    ('私は先輩から仕分けを頼まれた', '引き受けた'),
    ('同僚に会議の進行を頼まれた', '私は先約があったので断った'),
    ('私は友達から留守番を頼まれた', '返事はまだしていない'),
)


@pytest.mark.parametrize('memo,action', NO_STOPS)
@pytest.mark.parametrize('memo_stop,action_stop', [('', ''), ('。', ''), ('', '。')])
def test_no_missing_stop_is_added_or_used_to_attach_another_answer(memo, action, memo_stop, action_stop):
    memo, action = memo + memo_stop, action + action_stop
    req = _request(memo, action, 'plus')
    fields = {'memo_0': memo, 'memo_action_1': action}
    assert _make_piece(req, fields) == memo + '\n\n' + action
    with pytest.raises(ValueError):
        _make_piece(req, {**fields, 'memo_action_1': '私は引き受けなかった'})


@pytest.mark.parametrize('memo,action', [
    ('私は上司から何を頼まれた', '断った'),
    ('私は先輩に荷造りを頼まれた', '私は引き受けたのかな'),
    ('私は妹から手伝いを頼まれた', '父が手伝いを引き受けた'),
    ('友達から掃除を頼まれた', '断った'),
    ('私は先輩から取材を頼まれた', '引き受けた\n訂正、取材は断った'),
    ('私は先輩から手伝いを頼まれた', '断ったのは弟です'),
    ('私は上司に何かを頼まれた？', '断った'),
    ('私は上司から司会を頼まれた', '断ったら'),
])
def test_incomplete_unstopped_request_cannot_yield_just_the_first_field(memo, action):
    with pytest.raises(ValueError):
        prepare_piece_model_request(_request(memo, action, 'free'), realization_profile=PROFILE)


@pytest.mark.parametrize('index', range(len(SPLIT)))
@pytest.mark.parametrize('diary', [False, True])
def test_short_reply_and_full_diary_keep_the_correct_action(index, diary):
    memo, action = SPLIT[index]
    req = _request(PRE + memo + POST if diary else memo, action, TIERS[index % 3])
    assert _make_piece(req, {'memo_0': memo, 'memo_action_1': action}) == memo + '\n\n' + action
    with pytest.raises(ValueError):
        _make_piece(req, {'memo_0': memo})
    with pytest.raises(ValueError):
        _make_piece(req, {'memo_0': memo, 'memo_action_1': '母が代わりに引き受けた。'})


@pytest.mark.parametrize('tier', TIERS)
@pytest.mark.parametrize('scene', SCENES)
def test_one_episode_in_an_over_budget_diary(tier, scene):
    req = _request(PRE + scene + POST, '', tier)
    assert _make_piece(req, {'memo_0': scene}) == scene
    with pytest.raises(ValueError):
        _make_piece(req, {'memo_0': scene[:scene.rindex('。', 0, -1) + 1]})


@pytest.mark.parametrize('memo,action', [
    (SPLIT[0][0], 'どちらも引き受けた。'),
    (SPLIT[0][0], '印刷は引き受けた。製本は断った。'),
    (SPLIT[0][0], '三つとも引き受けた。翌日、弟が配布だけ断った。'),
    (SPLIT[0][0], '三つとも引き受けた。翌日、撮影だけ断った。'),
    (SPLIT[2][0], '買い物は断った。母の分は引き受けた。'),
    (SPLIT[2][0], '叔母の分は断った。母の分は引き受けた。'),
    (SPLIT[2][0], '母の分は引き受けた。姉の分は弟が断った。'),
    (SPLIT[2][0], '買い物の依頼が洗濯に変わった。洗濯は断った。母の分は引き受けた。'),
    (SPLIT[4][0], '引き受けた。翌日、受付の依頼が案内に変わった。'),
    (SPLIT[4][0], '翌日、受付の依頼が案内に変わった。受付は時間が合わないので断った。'),
    (SPLIT[4][0], '翌日、会計の依頼が案内に変わった。案内は引き受けた。'),
    (SPLIT[5][0], '翌日、父から掃除の代わりに買い物を頼まれた。私は断った。'),
    (SPLIT[5][0], '叔父の分は時間があるので引き受けた。'),
    (SPLIT[6][0], '妹が断った。'),
    (SPLIT[6][0], '引き受けた。翌日、留守番はまだ返事をしていない。'),
    (SPLIT[6][0], '断りたいと伝えたのは弟です。'),
    (SPLIT[8][0], 'まだ返事をしていない。'),
    ('私は母から買い物を頼まれた。母から買い物を頼まれた。', '母の分は断った。'),
    ('私は母から掃除と洗濯を頼まれた。', '母の分は引き受けた。洗濯は断った。'),
    ('私は母と母からそれぞれ買い出しを頼まれた。', 'どちらも断った。'),
    ('私は先輩から印刷と編集と配布を頼まれた。', '印刷と印刷は断った。配布を引き受けた。'),
    ('私は先輩から印刷と編集と配布を頼まれた。', '印刷を断った。編集は引き受けた。残りの二つも引き受けた。'),
])
def test_ambiguous_or_incomplete_request_is_not_a_complete_exchange(memo, action):
    assert long_piece_memo_span(PRE + memo + action + POST) is None
    for source in (memo, PRE + memo + POST):
        with pytest.raises(ValueError):
            prepare_piece_model_request(_request(source, action, 'plus'), realization_profile=PROFILE)


@pytest.mark.parametrize('later', [
    '母の分を断ったのは父だ。', '依頼の内容が変わった。', '姉の依頼はなくなった。',
    '翌日、買い物の依頼が洗濯に変わった。', 'これは私の話ではありません。',
    '翌日、買い物から掃除に変わった。', '翌日、掃除に変わった。',
])
def test_no_partial_publication_when_a_later_paragraph_changes_the_episode(later):
    memo = ''.join(SPLIT[2])
    assert long_piece_memo_span(PRE + memo + '\n' + later + POST) is None
    with pytest.raises(ValueError):
        prepare_piece_model_request(_request(memo, later, 'free'), realization_profile=PROFILE)


def test_a_weather_change_in_an_outside_paragraph_is_not_a_change_to_the_request():
    scene = ''.join(SPLIT[2])
    memo = PRE + scene + '\n朝から雨になった。帰りに雨から雪に変わった。' + POST
    assert long_piece_memo_span(memo) == (len(PRE), len(PRE) + len(scene))


@pytest.mark.skipif(not os.environ.get('Q2_PGLITE_MODULE'), reason='disposable PostgreSQL required')
@pytest.mark.parametrize('tier,index', [('free', 0), ('plus', 2), ('premium', 4)])
def test_preview_sql_save_and_reread_with_the_same_two_fields(saved_piece_visual_db, monkeypatch, consent, tier, index):
    import piece_model_source as model

    memo, action = SPLIT[index]
    fields = {'memo_0': memo, 'memo_action_1': action}

    def receive(request):
        payload = json.loads(request.content)
        slots = json.loads(payload['messages'][1]['content'])['control']['field_slots']
        assert {k: v['literal'] for k, v in slots.items()} == fields
        output = json.dumps(dict(field_blocks=fields), ensure_ascii=False)
        return httpx.Response(200, json=dict(model=payload['model'], candidate_format=PIECE_FIELD_SLOTS_FORMAT,
            choices=[dict(finish_reason='stop', message=dict(role='assistant', content=output))]))

    factory = model.SharedPieceModelSource
    monkeypatch.setattr(model, 'SharedPieceModelSource',
                        lambda **kw: factory(**kw, transport=httpx.MockTransport(receive)))
    monkeypatch.setenv('PIECE_MODEL_SOURCE', model.CMEE_9B_SELECTOR)
    monkeypatch.setenv('EMLIS_NATURAL_REPLY_ENDPOINT', 'https://synthetic.invalid/v1/chat/completions')
    monkeypatch.setenv('EMLIS_NATURAL_REPLY_MODEL', model.NINE_B_MODEL)
    monkeypatch.setenv('EMLIS_NATURAL_REPLY_API_KEY', 'synthetic-existing-piece-key-32')
    db = saved_piece_visual_db
    record = json.loads(_request(PRE + memo + POST, action, tier).source.saved_original_json)
    record['category'] = ['生活']
    record['created_at'] = db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp']
    state = _prepare_saved_request(db, monkeypatch, record, tier=tier, receive_questions=False)
    consent(state['owner'])
    result = _finish_saved_request(db, monkeypatch, state, fixed_image_format=True)
    assert result['detail']['content_payload']['body_blocks'] == [memo, action]
    assert result['detail']['piece_text'] == memo + '\n\n' + action
    assert result['detail']['visual_recipe']['aspect_ratio'] == '9:16'
    assert result['source_unchanged'] and result['emlis_unchanged'] and result['quota_consumptions'] == 1
