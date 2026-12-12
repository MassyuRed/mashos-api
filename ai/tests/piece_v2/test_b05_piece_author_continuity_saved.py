"""Carry short, referential and polite B08 cases through the saved-record path.

Only the model response is fixed prose. The author must preserve the recorded
speaker, linked objects, time, and uncertainty through review and SQL replay.
"""
import pytest

from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE
from piece_v2_contract import PieceContractError
from test_b05_piece_model_saved_pipeline import _provider
from test_cmee_piece_request_saved_pipeline import (
    _finish_saved_request, _prepare_saved_request, saved_piece_db,
)


_SHORT = '私は自分で選びたい。私は小さく試したい。'
_POLITE = '僕は自分で納得して選びたいです。僕は小さく試して確かめたいです。'
_NEGATIVE = ('私にとって大切なのは、一人で静かに手帳を開く時間です。'
             'まだ迷っているけれど、私はその時間を望んでいませんでした。まだ、毎朝続けるかは決めていません。')
_PAIR = ('私にとって川辺でゆっくり歩く時間が大切です。私にとって自分の考えを紙に書くことが大切です。'
         '私はそのことより、この時間が好きかもしれません。まだ、毎日続けるかは決めていません。')
_NAMED = ('僕にとって友人の森さんと落ち着いて話す時間が大切です。僕にとって先輩の原さんへ手紙を書くことが必要です。'
          '僕はその時間と、このことが好きかもしれません。まだ、始める日は決めていません。')


def _prepare(db, monkeypatch, tier, memo, blocks):
    record = dict(id='bound-author', created_at=db.query('SELECT now()::text AS t')['rows'][0]['t'],
                  memo=memo, memo_action='', category=['生活'], emotions=['平穏'],
                  emotion_details=[dict(type='平穏', strength='medium')])
    _provider(monkeypatch, record['id'], blocks, realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    return _prepare_saved_request(db, monkeypatch, record, tier=tier, receive_questions=False)


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo,draft,expected', (
    (_SHORT, _SHORT, '私は、自分で選びたい。小さく試したい。'),
    (_POLITE, _POLITE, '僕は、自分で納得して選びたいです。小さく試して確かめたいです。'),
    (_NEGATIVE, _NEGATIVE, '私にとって、一人で静かに手帳を開く時間が大切です。'
     'まだ迷っているけれど、私はその時間を望んでいませんでした。まだ、毎朝続けるかは決めていません。'),
    (_PAIR, _PAIR, '私にとって、川辺でゆっくり歩く時間が大切です。私にとって、自分の考えを紙に書くことが大切です。'
     'そのことより、この時間が好きかもしれません。まだ、毎日続けるかは決めていません。'),
    (_NAMED, _NAMED.replace('の森さん', '').replace('の原さん', ''),
     '僕にとって、友人と落ち着いて話す時間が大切です。僕にとって、先輩へ手紙を書くことが必要です。'
     'その時間と、このことが好きかもしれません。まだ、始める日は決めていません。'),
))
def test_same_author_edit_reaches_saved_piece_without_losing_the_source(
        saved_piece_db, monkeypatch, tier, memo, draft, expected):
    state = _prepare(saved_piece_db, monkeypatch, tier, memo, [draft])
    result = _finish_saved_request(saved_piece_db, monkeypatch, state)
    assert result['preview']['piece_text'] == result['detail']['piece_text'] == expected
    assert result['original']['memo'] == memo
    assert result['source_unchanged'] and result['emlis_unchanged']
    assert result['quota_consumptions'] == 1
    assert result['preview']['safety_state'] == ('adjusted' if memo == _NAMED else 'ready')


@pytest.mark.parametrize('memo,draft', (
    (_SHORT, _SHORT.replace('私は小さく', '彼は小さく')),
    (_POLITE, _POLITE.split('。')[0] + '。'),
    (_NEGATIVE, _NEGATIVE.replace('望んでいませんでした', '望んでいました')),
    (_NEGATIVE, _NEGATIVE.replace('望んでいませんでした', '望んでいません')),
    (_PAIR, _PAIR.replace('そのことより、この時間', 'その時間より、このこと')),
    (_PAIR, _PAIR.replace('かもしれません', 'です')),
    (_NAMED, _NAMED),
))
def test_changed_speaker_scope_or_unredacted_name_never_issues_a_preview(
        saved_piece_db, monkeypatch, memo, draft):
    state = _prepare(saved_piece_db, monkeypatch, 'premium', memo, [draft])
    with pytest.raises(PieceContractError, match='PIECE_SOURCE_NOT_ELIGIBLE'):
        _finish_saved_request(saved_piece_db, monkeypatch, state)
    for table in ('piece_records', 'piece_quota_consumptions'):
        assert saved_piece_db.query(f'SELECT count(*)::int AS n FROM public.{table} WHERE owner_user_id=$1',
                                    [state['owner']])['rows'] == [{'n': 0}]


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('first, second, draft_stop, echo_stop', (
    ('庭で鳥を見た', 'また会いたいと思う。', '。', ''),
    ('今日は疲れた', 'もう寝たい。', '', '。'),
    ('公園を歩いた。', '気持ちが軽い。', '', ''),
    ('朝から雨が降っていた。', '今はもう晴れている。', '。', '。'),
))
def test_merged_echo_does_not_change_saved_sentences_or_their_punctuation(
        saved_piece_db, monkeypatch, tier, first, second, draft_stop, echo_stop):
    memo = first + '\n' + second
    draft = first.removesuffix('。') + '。' + second[:-1] + draft_stop
    state = _prepare(saved_piece_db, monkeypatch, tier, memo, [draft, second[:-1] + echo_stop])
    result = _finish_saved_request(saved_piece_db, monkeypatch, state)
    assert result['detail']['content_payload']['body_blocks'] == [first, second]
    assert result['preview']['piece_text'] == result['detail']['piece_text'] == first + '\n\n' + second
    assert result['original']['memo'] == memo
    assert result['source_unchanged'] and result['emlis_unchanged']
    assert result['quota_consumptions'] == 1


@pytest.mark.parametrize('first', ('庭で鳥を見た', '庭で鳥を見た。'))
@pytest.mark.parametrize('draft, echo', (
    ('庭で鳥を見た。また会いたいと思う。', 'また会った'),
    ('庭で鳥を見なかった。また会いたいと思う。', 'また会いたいと思う'),
    ('庭で鳥を見たまた会いたいと思う。', 'また会いたいと思う'),
    ('庭で鳥を見た。また会いたいと思う。', 'また会いたいと思う。。'),
))
def test_merged_draft_with_changed_meaning_or_missing_boundary_cannot_be_saved(
        saved_piece_db, monkeypatch, first, draft, echo):
    state = _prepare(saved_piece_db, monkeypatch, 'plus', first + '\nまた会いたいと思う。', [draft, echo])
    with pytest.raises(PieceContractError, match='PIECE_SOURCE_NOT_ELIGIBLE'):
        _finish_saved_request(saved_piece_db, monkeypatch, state)
    for table in ('piece_records', 'piece_quota_consumptions'):
        assert saved_piece_db.query(f'SELECT count(*)::int AS n FROM public.{table} WHERE owner_user_id=$1',
                                    [state['owner']])['rows'] == [{'n': 0}]
