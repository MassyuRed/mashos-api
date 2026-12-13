"""Selected Emlis answer through the real preview, save and reread RPCs on disposable SQL."""
from copy import deepcopy
import json
from uuid import uuid4

import pytest

from cocolon_meaning_experience_engine.natural_reply import _bound_answer_observation
from cocolon_meaning_experience_engine.piece_refined import _complete_role_or_decision_answer
from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE
from test_b05_effective_round_sql_fence import _case
from test_b05_natural_refined_saved_pipeline import _prepare_natural, _finish_refined_pipeline, _provider
from test_b05_refined_source_fence_sql import (
    _catalog, _issue_args, _mutation_args, _piece_state, _saved_args, _update, rpc,
)
from test_piece_image_quota_sql import (
    corrected_db, effective_fence_db, history_piece_db, image_quota_db, mixed_fence_db,
    natural_refined_db, piece_db, recovered_natural_db, refined_pipeline_db, revised_frame_db,
    save_definition_before_image_quota, saved_piece_db, migrate,
)


@pytest.fixture(scope='module')
def selected_answer_db(image_quota_db):
    before = _catalog(image_quota_db)
    quota = """SELECT oid,prosecdef,proconfig,proacl::text FROM pg_proc
               WHERE proname='piece_save_with_image_quota_v2'"""
    save = image_quota_db.query(quota)['rows']
    assert len(save) == 1
    migrate(image_quota_db, '20261213020000_piece_selected_answer_time.sql')
    migrate(image_quota_db, '20261213033000_piece_selected_original_occasion.sql')
    assert before == _catalog(image_quota_db)
    assert save == image_quota_db.query(quota)['rows']
    return image_quota_db


_CONSULTATION = '同僚から相談されました。'
_LISTENED = '助言はせずに、話を聞きました。'
_LISTENING_ANSWERS = ('助言を求めていないと思ったからです。',
                      '解決策を聞かずに、つらかったことをずっと話していたからです。',
                      '自分の意見を押し付けたくなかったからです。')
_ROLE_MEMO = '自治会の集まりで初めて進行役を頼まれたとき、少し胸が高鳴りました。'
_ROLE_ANSWERS = ('みんなが話しやすいようにする役だと思いました。', '一人ずつ話を聞きたいです。',
                 '一人ひとりの意見を大切にしています。')
_REQUEST_MEMO = '上司から新人研修の資料作りを頼まれました。'
_DECISION = '引き受けることにしました。'
_REQUEST_ANSWERS = ('部下として上司の力になりたかったからです。', '同僚からの依頼なら、まず予定を確認します。',
                    '先にした約束を大切にしています。')


@pytest.mark.parametrize('tier,memo,action,answers', [
    pytest.param('plus', _CONSULTATION, _LISTENED, _LISTENING_ANSWERS[:1], id='listen-first'),
    pytest.param('premium', _CONSULTATION, _LISTENED,
                 (_LISTENING_ANSWERS[0], '同僚が解決方法を一度も聞いてこなかったからです。'), id='listen-second'),
    pytest.param('premium', _CONSULTATION, _LISTENED, _LISTENING_ANSWERS, id='listen-third'),
    ('plus', _ROLE_MEMO, '', _ROLE_ANSWERS[:1]),
    ('premium', _ROLE_MEMO, '', _ROLE_ANSWERS[:1]),
    ('premium', _ROLE_MEMO, '', _ROLE_ANSWERS[:2]),
    ('premium', _ROLE_MEMO, '', _ROLE_ANSWERS),
    ('plus', '上司に休日出勤を頼まれた。', '引き受けました。', _REQUEST_ANSWERS[:1]),
    ('plus', _REQUEST_MEMO, _DECISION, ('資料作りそのものに興味があったからです。',)),
    ('premium', _REQUEST_MEMO, _DECISION, _REQUEST_ANSWERS[:2]),
    ('premium', _REQUEST_MEMO, _DECISION, _REQUEST_ANSWERS),
    ('premium', '上司から、講習会で受付を頼まれました。', _DECISION,
     (*_REQUEST_ANSWERS[:2], '先約があるときは断ります。')),
])
def test_selected_role_or_decision_answer_survives_saved_piece(
        selected_answer_db, monkeypatch, tier, memo, action, answers):
    def follow(writer):
        scene = writer.get('focused_answer_scene')
        if scene:
            return _bound_answer_observation(scene) + 'どんな役をイメージしたのか、Emlisにも伝わりました。'
        return '責任感から引き受けたのですね。'

    state, handoff, _ = _prepare_natural(selected_answer_db, monkeypatch, tier=tier,
        case_id='selected-role-or-decision', memo_text=memo, action_text=action, first_answer=answers[0],
        category='人間関係' if memo == _ROLE_MEMO else '仕事', strength='strong',
        following_answers=answers[1:], rounds=len(answers), stopped=tier == 'premium' and len(answers) < 3,
        paid_reply_bodies=('責任感から引き受けたのですね。', follow))
    assert handoff.supplemental.answer_text_private == answers[-1]
    blocks = [memo, *([action] if action else []), answers[-1]]
    _provider(monkeypatch, state['case_id'], blocks, realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    result = _finish_refined_pipeline(selected_answer_db, monkeypatch, state, expected_blocks=blocks,
                                      visual_change=True)
    assert result['detail']['piece_text'] == '\n\n'.join(blocks)
    assert result['source_unchanged'] and result['emlis_unchanged']


@pytest.mark.parametrize('memo,action,answer,number', [
    (_CONSULTATION, _LISTENED, _LISTENING_ANSWERS[1], 2),
    (_CONSULTATION, _LISTENED, '弟が' + _LISTENING_ANSWERS[1], 2),
    (_CONSULTATION, _LISTENED, 'その人が' + _LISTENING_ANSWERS[1], 2),
    (_CONSULTATION, _LISTENED, _LISTENING_ANSWERS[2], 1),
    (_CONSULTATION, _LISTENED, '母は' + _LISTENING_ANSWERS[0], 1),
    (_CONSULTATION, _LISTENED, '助言を求めていないと思ったから', 1),
    (_CONSULTATION, _LISTENED, '力になりたかったので', 3),
    (_ROLE_MEMO, '', '姉は' + _ROLE_ANSWERS[0], 1),
    (_ROLE_MEMO, '', '「' + _ROLE_ANSWERS[0] + '」と聞いた。', 1),
    (_ROLE_MEMO, '', '話を聞きたいです。実際に進行役を引き受けました。', 2),
    (_ROLE_MEMO, '返事はまだです。', _ROLE_ANSWERS[0], 1),
    (_ROLE_MEMO, '', '「約束」を大切にしています。', 3),
    (_REQUEST_MEMO, '引き受けたいです。', _REQUEST_ANSWERS[0], 1),
    (_REQUEST_MEMO, _DECISION, '資料作りに興味があったから', 1),
    (_REQUEST_MEMO, _DECISION, 'その仕事に興味があったからです。', 1),
    (_REQUEST_MEMO, _DECISION, '接客そのものに興味があったからです。', 1),
    (_REQUEST_MEMO, _DECISION, _REQUEST_ANSWERS[1], 1),
    (_REQUEST_MEMO, _DECISION, '断ります。', 3),
    (_REQUEST_MEMO, _DECISION, '同僚は先約があるときは断ります。', 3),
    (_REQUEST_MEMO, _DECISION, '先約を優先します。', 3),
])
def test_selected_reply_needs_a_complete_personal_clause(memo, action, answer, number):
    record = dict(memo=memo, memo_action=action, category=['仕事'])
    assert not _complete_role_or_decision_answer(record, answer, number)


@pytest.mark.parametrize('memo,action,answers', [
    (_REQUEST_MEMO, _DECISION, _REQUEST_ANSWERS),
    (_CONSULTATION, _LISTENED, _LISTENING_ANSWERS),
])
def test_selected_reply_writers_reject_foreign_owner_or_wrong_round(
        selected_answer_db, monkeypatch, memo, action, answers):
    db = selected_answer_db
    state, _, _ = _prepare_natural(db, monkeypatch, tier='premium', rounds=3, memo_text=memo,
        action_text=action, first_answer=answers[0], following_answers=answers[1:],
        paid_reply_bodies=('責任感から引き受けたのですね。',) * 2)
    case = _case(state)
    other = str(uuid4())
    _update(db, 'INSERT INTO auth.users VALUES ($1)', [other])
    _update(db, "INSERT INTO public.profiles VALUES ($1,'premium')", [other])
    preview = rpc(db, 'piece_issue_preview_v2', _issue_args(case))
    assert 'code' not in preview, preview
    for name, request in [('piece_issue_preview_v2', _issue_args(case)),
                          ('piece_mutate_preview_visual_v2', _mutation_args(db, case, preview)),
                          ('piece_save_v2', _saved_args(case, preview))]:
        for change in ('owner', 'anchor', 'target'):
            args = deepcopy(request)
            assert 'code' not in db.query('BEGIN')
            try:
                if change == 'owner':
                    args['p_owner_user_id'] = other
                else:
                    # Change both stored and expected checkpoints, so a matching
                    # JSON snapshot alone cannot authorize the wrong round.
                    cps = args['p_expected_source_state']['meaning_checkpoints']
                    current = cps[-1]['answer_update']['updates'][0]
                    if change == 'anchor':
                        current['temporal_binding']['anchor_source_ref'] = cps[-2]['answer_update']['answer_source_ref']
                    else:
                        target = cps[0]['answer_update']['updates'][0]['changed_claim_refs']
                        current['target_meaning_refs'] = target
                        question = [e for e in case['snapshot']['events'] if e['kind'] == 'QUESTION'][-1]
                        _update(db, """UPDATE public.emlis_thread_events SET payload=jsonb_set(
                            payload,'{decision,affected_meaning_refs}',$2::jsonb) WHERE id=$1""",
                            [question['id'], json.dumps(target)])
                    _update(db, 'UPDATE public.emlis_thread_events SET payload=$2::jsonb WHERE id=$1',
                            [case['snapshot']['thread']['current_meaning_event_id'], json.dumps(cps[-1])])
                before = _piece_state(db)
                result = rpc(db, name, args)
                assert result.get('code') == 'P0001', (name, change, result)
                if change != 'owner':
                    assert result['message'] == 'PIECE_CONFLICT'
                assert _piece_state(db) == before
            finally:
                assert 'code' not in db.query('ROLLBACK')
