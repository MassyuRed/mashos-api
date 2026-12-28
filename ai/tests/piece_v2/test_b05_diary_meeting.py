"""Keep a state and an anticipated reaction just as written in the memo."""
import json

import pytest

from piece_v2_contract import PieceContractError
from piece_v2_generation import saved_original_literal_piece
from test_b05_diary_activity_and_reaction import (
    consent as consent, saved_piece_db as saved_piece_db, saved_piece_visual_db as saved_piece_visual_db,
)
from test_b05_piece_model_saved_pipeline import _provider
from test_cmee_piece_request_saved_pipeline import _finish_saved_request, _prepare_saved_request
from test_piece_later_replies import PROFILE, _make_piece, _request


MEMOS = (
    'まだ実感がない。\nきっと三人と顔を合わせたら笑ってしまう',
    '特に何も感じていない気がする。\n３人と会えたら涙が出そう',
    '今はぼーっとしてる。\nふたりと会うとほっとすると思う',
    '今は落ち着いている。\n発表が始まったら、きっと緊張しそう',
    '少し不安\r\n結果を見たら安心するかもしれない',
    'ちょっと緊張してる！\n本番になったら緊張しない気がする',
)
ACTIONS = ('', '見本橋でミカさんと食事した。', '訂正、昨日は誰とも会わなかった。', '連絡先は owner@example.invalid。')


def _saved(db, monkeypatch, tier, memo, action):
    record = dict(id='expectation', memo=memo, memo_action=action, category=['人間関係'],
                  created_at=db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
                  emotions=['不安', '平穏'], emotion_details=[
                      dict(type='不安', strength='weak'), dict(type='平穏', strength='medium')])
    return _prepare_saved_request(db, monkeypatch, record, tier=tier, receive_questions=False)


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo', MEMOS)
@pytest.mark.parametrize('action', ACTIONS)
def test_two_lines_keep_their_meaning_without_reading_the_action(
        saved_piece_visual_db, monkeypatch, consent, tier, memo, action):
    db = saved_piece_visual_db
    state = _saved(db, monkeypatch, tier, memo, action)
    consent(state['owner'])

    def no_model(*args, **kwargs):
        pytest.fail('The complete written memo needs no model input')

    monkeypatch.setattr('piece_model_source.application_piece_model_source', no_model)
    monkeypatch.setattr('piece_model_source.call_piece_model_source', no_model)
    result = _finish_saved_request(db, monkeypatch, state, fixed_image_format=True, expected_piece_author_calls=0)
    detail = result['detail']
    assert detail['content_payload']['body_blocks'] == memo.splitlines()
    assert result['preview']['piece_text'] == detail['piece_text'] == '\n\n'.join(memo.splitlines())
    assert result['preview']['safety_state'] == detail['content_status'] == 'ready'
    assert result['preview']['visibility_scope'] == detail['visibility_scope'] == 'private'
    for screen in ('preview', 'replay', 'save', 'detail'):
        if action:
            assert action not in json.dumps(result[screen], ensure_ascii=False)
    assert result['original']['memo_action'] == action
    assert result['source_unchanged'] and result['emlis_unchanged'] and result['quota_consumptions'] == 1


@pytest.mark.parametrize('tier,memo,requested', [
    (tier, memo, None)
    for tier in ('free', 'plus', 'premium')
    for memo in ('今日はよく眠れた\n体が軽い', '作品を提出した\n結果が少し不安かもしれない')
] + [('premium', memo, 'short_essay') for memo in (MEMOS[0], MEMOS[3])])
def test_model_candidate_only_receives_the_two_memo_lines(
        saved_piece_visual_db, monkeypatch, consent, tier, memo, requested):
    db = saved_piece_visual_db
    state = _saved(db, monkeypatch, tier, memo, ACTIONS[1])
    consent(state['owner'])
    state['request']['requested_format'] = requested
    seen = _provider(monkeypatch, 'expectation', memo.splitlines(), realization_profile=PROFILE, qwen9b=True)
    result = _finish_saved_request(db, monkeypatch, state, fixed_image_format=True)
    request, = seen
    blocks = request['prepared']['control']['field_slots']
    assert [(s['field_path'], s['literal']) for s in blocks.values()] == [('memo', s) for s in memo.splitlines()]
    source, = request['prepared']['sources']
    assert 'memo_action' not in source['original'] and 'memo_action' not in source['text_fields']
    assert not any(word in str(request['messages']) for word in ('ミカ', '見本橋', '食事した'))
    assert result['detail']['piece_text'] == '\n\n'.join(memo.splitlines())
    assert result['source_unchanged'] and result['emlis_unchanged']


@pytest.mark.parametrize('second', [
    'きっと三人と顔を合わせたら', 'きっと三人と顔を合わせたら、',
    'ふたりに会えたらどうなる？', '本番になったら緊張しそうと友人が言った',
    '本番になったら緊張しそう。訂正、取り消します。', '結果が来たら、安心するけど',
    '本番になったら誰が緊張する', 'ミカさんと会えたら涙が出そう',
])
def test_never_complete_a_fragment_question_or_unattributed_utterance(second):
    request = _request('まだ実感がない。\n' + second, '', 'plus')
    assert saved_original_literal_piece(request.source) is None


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('second', [
    '三人と顔を合わせて笑った', 'きっと四人と顔を合わせたら笑ってしまう',
    'きっと三人と顔を合わせたら笑わない', 'きっと三人と顔を合わせたら笑ってしまう。食事した。',
])
def test_model_cannot_turn_a_prediction_into_a_fact_or_change_people(tier, second):
    request = _request(MEMOS[0], '', tier)
    with pytest.raises(PieceContractError):
        _make_piece(request, dict(memo_0=MEMOS[0].splitlines()[0], memo_1=second))
