"""Keep assignment edits scoped to the words actually eligible for a Piece."""
from hashlib import sha256

import pytest

from cocolon_meaning_experience_engine.piece_consultation_episode import (
    saved_request_and_reply, task_object_particle,
)
from cocolon_meaning_experience_engine.piece_semantic_admission import piece_model_source_plan
from cocolon_meaning_experience_engine.piece_v1c import PieceArtifact
from piece_v2_content_policy import validate_piece_model_preservation
from piece_v2_contract import PieceContractError
from test_b05_diary_activity_and_reaction import (
    consent as consent,
    saved_piece_db as saved_piece_db,
    saved_piece_visual_db as saved_piece_visual_db,
)
from test_b05_task_outcomes import BEFORE, AFTER
from test_b05_piece_model_saved_pipeline import _provider
from test_piece_later_replies import PROFILE, _request, _make_piece
from test_piece_model_long_memo import _prepare_saved_request, _finish_saved_request


CASES = (
    ('私は先輩から原稿の確認と修正を頼まれた。',
     '私は確認は引き受けた。修正は断った。確認はもう済ませた。',
     '私は確認を引き受けた。修正は断った。確認はもう済ませた。'),
    ('私は友人から写真の撮影と編集を頼まれた。',
     '私は撮影は引き受けたけれど、編集は断った。撮影は昨日終わった。',
     '私は撮影を引き受けたけれど、編集は断った。撮影は昨日終わった。'),
    ('私は上司から資料の印刷と配布を頼まれた。',
     '私は印刷は引き受けた。配布は保留した。印刷は済ませた。',
     '私は印刷を引き受けた。配布は保留した。印刷は済ませた。'),
    ('私は姉から片付けと掃除を頼まれた。',
     '私は掃除は断り、片付けを引き受けた。片付けはまだ途中だ。',
     '私は掃除を断り、片付けを引き受けた。片付けはまだ途中だ。'),
    ('私は同僚から議事録の作成と共有を頼まれた。',
     'どちらも引き受けた。作成は終わった。共有は明日に回した。',
     None),
    ('私は父から洗濯と買い物を頼まれた。',
     '両方とも引き受けた。洗濯は済ませたけど、買い物はまだできていない。',
     None),
    ('私は先輩から印刷と製本と配布を頼まれた。',
     '三つとも引き受けた。印刷と製本は終わった。配布はまだ始めていない。',
     None),
    ('私は母から掃除と洗濯を頼まれた。',
     '掃除は引き受けた。洗濯は断った。掃除は終わった。洗濯は母が済ませた。',
     None),
    ('私は上司から会場の準備と片付けを頼まれた。',
     '私は準備は引き受けたけど、片付けは断った。準備はまだ終わっていない。',
     '私は準備を引き受けたけど、片付けは断った。準備はまだ終わっていない。'),
    ('私は友人から録音と編集を頼まれた。',
     '録音は引き受けた。編集は保留した。翌日、編集も引き受けた。録音は終わった。編集は途中だ。',
     None),
    ('私は母から買い出しと掃除を頼まれた。',
     '母が「掃除は明日でもいい」と言った。私は掃除は引き受け、買い出しは断った。掃除は明日に回した。',
     '母が「掃除は明日でもいい」と言った。私は掃除を引き受け、買い出しは断った。掃除は明日に回した。'),
    ('私は先輩から発表と資料の準備を頼まれた。',
     '同僚が「準備なら手伝える」と言ってくれた。私は発表は断り、準備を引き受けた。準備は済ませた。',
     '同僚が「準備なら手伝える」と言ってくれた。私は発表を断り、準備を引き受けた。準備は済ませた。'),
    ('私は姉から撮影と録音を頼まれた。',
     'どちらも引き受けた。撮影も録音も済ませた。言い直すと、終わったのは撮影だけで、録音は途中だ。',
     None),
    ('私は先生から朗読と伴奏を頼まれた。',
     '朗読は断った。伴奏は引き受けた。伴奏はまだ練習中だ。',
     None),
    ('私は先輩から受付と配布を頼まれた。',
     '私は配布は引き受けた。受付は断った。配布はまだ始めていない。',
     '私は配布を引き受けた。受付は断った。配布はまだ始めていない。'),
    ('母から食器洗いと洗濯を頼まれた。',
     '私は洗濯は引き受けた。食器洗いは断った。洗濯はもう終わった。',
     '私は洗濯を引き受けた。食器洗いは断った。洗濯はもう終わった。'),
    ('私は先輩から会場の準備と片付けを頼まれた。',
     '二つとも引き受けた。準備は済ませた。片付けはこれからだ。',
     None),
    ('私は上司から案内の作成と送信を頼まれた。',
     'どちらも引き受けた。作成は済ませた。送信はまだしていない。',
     None),
    ('母から買い出しと掃除を頼まれた。',
     '私は掃除は断ったけれど、買い出しは引き受けた。',
     '私は掃除を断ったけれど、買い出しは引き受けた。'),
    ('私は父から掃除と買い出しを頼まれた。',
     '姉が「掃除は私がやる」と言った。私は掃除は断り、買い出しを引き受けた。',
     '姉が「掃除は私がやる」と言った。私は掃除を断り、買い出しを引き受けた。'),
)


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('focus,action,edited', CASES)
@pytest.mark.parametrize('diary', [False, True])
def test_reported_progress_round_trip(saved_piece_visual_db, monkeypatch, consent, tier,
                                      focus, action, edited, diary):
    db = saved_piece_visual_db
    if diary:
        # An oversized diary must name its focus. The withheld event
        # field is not a hint for choosing an arbitrary paragraph.
        from cocolon_meaning_experience_engine.piece_source import long_piece_memo_span
        assert long_piece_memo_span(BEFORE + focus + AFTER) is None
        focus = '私が今回の記録に残したいのは、' + focus.removeprefix('私は').removesuffix('。') + 'ことです。'
    memo = BEFORE + focus + AFTER if diary else focus
    if diary:
        assert len(memo) > 420
    category = '生活' if any(p in focus for p in ('姉', '母', '父')) else '趣味' if '友人' in focus else '仕事'
    record = dict(id='tasks-replies', memo=memo, memo_action=action, category=[category],
                  created_at=db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
                  emotions=['平穏'], emotion_details=[dict(type='平穏', strength='medium')])
    # The event field stays private even when it contains the answer to the request.
    expected = focus
    seen = _provider(monkeypatch, record['id'], [focus],
                     realization_profile=PROFILE, qwen9b=True)
    state = _prepare_saved_request(db, monkeypatch, record, tier=tier, receive_questions=False)
    consent(state['owner'])
    result = _finish_saved_request(db, monkeypatch, state, fixed_image_format=True)
    assert len(seen) == 1
    slots = seen[0]['prepared']['control']['field_slots']
    assert [(s['field_path'], s['literal']) for s in slots.values()] == [('memo', focus)]
    detail = result['detail']
    assert detail['content_payload']['body_blocks'] == [expected]
    assert action not in detail['piece_text']
    if edited:
        assert edited not in detail['piece_text']
    assert detail['piece_text'] == result['preview']['piece_text'] == '\n\n'.join(detail['content_payload']['body_blocks'])
    assert detail['visual_recipe']['aspect_ratio'] == '9:16'
    assert (result['original']['memo'], result['original']['memo_action']) == (memo, action)
    assert result['source_unchanged'] and result['emlis_unchanged'] and result['quota_consumptions'] == 1


@pytest.mark.parametrize('memo,action,edited', CASES)
def test_only_an_unambiguous_object_after_the_writer_can_be_edited(memo, action, edited):
    request = _request(memo, action, 'plus')
    assert _make_piece(request, dict(memo_0=memo, memo_action_1=action)) == memo + '\n\n' + (edited or action)
    pos = task_object_particle(memo, action)
    if edited:
        assert pos is not None and action[pos] == 'は'
        assert edited == action[:pos] + 'を' + action[pos + 1:]
    else:
        assert pos is None


@pytest.mark.parametrize('index,changed', [
    (0, '私は確認を引き受けた。修正は断った。'),
    (0, '私は確認を引き受けた。修正は断った。修正はもう済ませた。'),
    (0, '私は確認を引き受けた。修正を断った。確認はもう済ませた。'),
    (0, '私は確認を引き受けた。修正は断った。確認はまだ終わっていない。'),
    (2, '私は印刷を引き受けた。配布は断った。印刷は済ませた。'),
    (4, 'どちらも引き受けた。作成は終わった。共有も済ませた。'),
    (7, '掃除は引き受けた。洗濯は断った。掃除は終わった。洗濯は私が済ませた。'),
    (9, '録音は引き受けた。編集は保留した。録音は終わった。編集は途中だ。'),
    (10, '母が「掃除は今日でもいい」と言った。私は掃除を引き受け、買い出しは断った。掃除は明日に回した。'),
    (11, '同僚が「準備なら手伝える」と言ってくれた。私は発表を断り、準備を引き受けた。準備は同僚が済ませた。'),
    (12, 'どちらも引き受けた。撮影も録音も済ませた。'),
    (16, '二つとも引き受けた。準備は済ませた。片付けは終わった。'),
    (19, '姉が「掃除を私がやる」と言った。私は掃除を断り、買い出しを引き受けた。'),
])
def test_object_particle_does_not_license_a_second_edit(index, changed):
    memo, action, _ = CASES[index]
    request = _request(BEFORE + memo + AFTER, action, 'premium')
    with pytest.raises(PieceContractError):
        _make_piece(request, dict(memo_0=memo, memo_action_1=changed))


@pytest.mark.parametrize('index,invalid', [
    (0, '確認は引き受けた。修正は断った。修正は済ませた。'),
    (0, '確認は引き受けた。修正は断った。確認は姉が済ませた。'),
    (1, '撮影は引き受けた。編集は保留した。編集は昨日終わった。'),
    (4, 'どちらも引き受けた。作成は終わった。'),
    (4, 'どちらも引き受けた。作成は終わった。共有は明日に回したというのは嘘だ。'),
    (7, '掃除は引き受けた。洗濯は断った。洗濯は母が済ませた。掃除は終わった。'),
    (7, '掃除は引き受けた。洗濯は断った。掃除は終わった。洗濯は弟が済ませた。'),
    (10, '母が「掃除は明日でもいい」と言った。私は掃除は引き受け、買い出しは断った。買い出しは済ませた。'),
    (13, '朗読は断った。伴奏は保留した。伴奏はまだ練習中だ。'),
    (16, '二つとも引き受けた。準備は済ませた。これからだ。'),
    (16, '二つとも引き受けた。準備は済ませた。片付けはこれからだと聞いた。'),
])
def test_unresolved_and_reassigned_work_is_not_the_writers_progress(index, invalid):
    memo = CASES[index][0]
    assert not saved_request_and_reply(memo, invalid)
    assert task_object_particle(memo, invalid) is None


@pytest.mark.parametrize('index,altered', [
    (10, '母が「掃除は明日でもいい」を言った。私は掃除を引き受け、買い出しは断った。掃除は明日に回した。'),
    (19, '姉が「掃除は私がやる」を言った。私は掃除は断り、買い出しを引き受けた。'),
    (18, '私は掃除を断ったけれど、買い出しは引き受けた。'),
])
def test_even_the_intended_edit_is_not_a_license_to_change_the_raw_model_body(index, altered):
    memo, action, _ = CASES[index]
    request = _request(memo, action, 'free')
    with pytest.raises(PieceContractError):
        _make_piece(request, dict(memo_0=memo, memo_action_1=altered))


@pytest.mark.parametrize('index', [0, 10, 19])
def test_object_particle_has_its_own_display_review_permission(index):
    memo, action, edited = CASES[index]
    meaning, plan = piece_model_source_plan(_request(memo, action, 'plus'), realization_profile=PROFILE)

    def display(text):
        body = memo + '\n\n' + text
        return PieceArtifact((memo, text), body, sha256(body.encode()).hexdigest(),
                             'short_essay', ('short_essay',))

    validate_piece_model_preservation(meaning, plan, display(edited), allow_task_object_particle=True)
    for options in ({}, {'allow_bound_editorial': True}, {'allow_grouped_answered_thought': True}):
        with pytest.raises(PieceContractError):
            validate_piece_model_preservation(meaning, plan, display(edited), **options)
    changed = edited.replace('と言った', 'を言った') if 'と言った' in edited else edited.replace('断った', '保留した')
    with pytest.raises(PieceContractError):
        validate_piece_model_preservation(meaning, plan, display(changed), allow_task_object_particle=True)
