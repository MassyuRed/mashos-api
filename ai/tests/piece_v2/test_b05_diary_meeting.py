"""Keep an anticipated reaction distinct from an outing already under way."""
import json

import pytest

import piece_model_source
from piece_v2_contract import PieceContractError
from piece_v2_generation import saved_original_adjusted_piece
from piece_v2_safe_transform import review_piece_source_text
from test_b05_diary_activity_and_reaction import (
    consent as consent, saved_piece_db as saved_piece_db, saved_piece_visual_db as saved_piece_visual_db,
)
from test_cmee_piece_request_saved_pipeline import _finish_saved_request, _prepare_saved_request
from test_piece_later_replies import _make_piece, _request


CASES = (
    ('まだ実感がない。\nきっと三人と顔を合わせたら笑ってしまう',
     'ぺこさんとナギとルルと架空港でランチする行き道', '三人とランチに行く途中',
     ('ぺこ', 'ナギ', 'ルル', '架空港')),
    ('特に何も感じていない気がする。\n３人と会えたら涙が出そう',
     'すずくんとカナとメルと見本橋でお茶に行く途中', '３人とお茶に行く途中',
     ('すず', 'カナ', 'メル', '見本橋')),
    ('今はぼーっとしてる。\nふたりと会うとほっとすると思う',
     'ゆめちゃんとリクと架空駅で映画を見る行き道。', 'ふたりと映画を見に行く途中。',
     ('ゆめ', 'リク', '架空駅')),
)


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo,action,trip,private', CASES)
def test_private_outing_is_reviewed_without_model_io(
        saved_piece_visual_db, monkeypatch, consent, tier, memo, action, trip, private):
    db = saved_piece_visual_db
    record = dict(id='outing', memo=memo, memo_action=action, category=['人間関係'],
                  created_at=db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
                  emotions=['不安', '平穏'], emotion_details=[
                      dict(type='不安', strength='weak'), dict(type='平穏', strength='medium')])
    state = _prepare_saved_request(db, monkeypatch, record, tier=tier, receive_questions=False)
    consent(state['owner'])

    def no_model(*args, **kwargs):
        pytest.fail('A named outing must not reach the Piece provider')

    monkeypatch.setattr(piece_model_source, 'application_piece_model_source', no_model)
    monkeypatch.setattr(piece_model_source, 'call_piece_model_source', no_model)
    result = _finish_saved_request(db, monkeypatch, state, fixed_image_format=True, expected_piece_author_calls=0)
    detail = result['detail']
    expected = [*memo.splitlines(), trip]
    assert detail['content_payload']['body_blocks'] == expected
    assert result['preview']['piece_text'] == detail['piece_text'] == '\n\n'.join(expected)
    assert result['preview']['safety_state'] == detail['content_status'] == 'adjusted'
    assert result['preview']['visibility_scope'] == detail['visibility_scope'] == 'private'
    for screen in ('preview', 'replay', 'save', 'detail'):
        assert all(name not in json.dumps(result[screen], ensure_ascii=False) for name in private)
    assert result['source_unchanged'] and result['emlis_unchanged'] and result['quota_consumptions'] == 1


@pytest.mark.parametrize('index', range(len(CASES)))
@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('merged', [False, True])
def test_anonymous_party_keeps_all_three_original_blocks(index, tier, merged):
    memo, _, trip, _ = CASES[index]
    first, second = memo.splitlines()
    fields = dict(memo_0=first, memo_1=second, memo_action_2=trip)
    if merged:
        fields.update(memo_0=first + second, memo_1=trip)
    assert _make_piece(_request(memo, trip, tier), fields) == '\n\n'.join((first, second, trip))


@pytest.mark.parametrize('key,replacement', [
    ('memo_0', 'まだ実感がない。三人と顔を合わせて笑った'),
    ('memo_0', 'まだ実感がない。きっと二人と顔を合わせたら笑ってしまう'),
    ('memo_0', 'きっと三人と顔を合わせたら笑ってしまう'),
    ('memo_1', '三人とランチに行った'),
    ('memo_action_2', '三人とお茶に行く途中'),
])
def test_misplaced_action_never_repairs_changed_words(key, replacement):
    memo, _, trip, _ = CASES[0]
    fields = dict(memo_0=''.join(memo.splitlines()), memo_1=trip, memo_action_2=trip)
    fields[key] = replacement
    with pytest.raises(PieceContractError):
        _make_piece(_request(memo, trip, 'plus'), fields)


@pytest.mark.parametrize('old,new', [
    ('三人', '二人'), ('ルル', 'ナギ'), ('ルル', '両親'), ('ナギ', '家族'),
    ('ルル', 'ペコ'), ('ルル', 'グループ'), ('ルル', 'チーム'), ('ルル', 'キャンセル'),
    ('ぺこさん', 'みなさん'), ('ぺこさん', 'お客さん'), ('ぺこさん', '母さん'),
    ('ぺこさん', '母がぺこさん'), ('ぺこさん', '訂正ぺこさん'), ('ぺこさん', '秘密のぺこさん'),
    ('まだ', 'ぺこはまだ'), ('まだ', '「まだ'), ('架空港', '架空港一丁目三番地'),
    ('笑ってしまう', '笑ってしまうと聞いた'), ('笑ってしまう', '笑ってしまう？'),
    ('笑ってしまう', '笑ってしまう。やっぱり取り消す。'),
    ('行き道', '行き道。でも中止になった。'), ('行き道', '行き道。公開しないで。'),
    ('行き道', '行き道と友人が言った。'), ('行き道', '行き道。訂正、行くと決めてない。'),
    ('行き道', '行き道。パスワード: SAMPLE'),
])
def test_abstain_on_ambiguous_person_count_speaker_or_revision(old, new):
    memo, action, _, _ = CASES[0]
    result = review_piece_source_text((memo + '\n\n' + action).replace(old, new))
    assert result.decision == 'blocked' and result.text is None


def test_a_blank_line_is_not_proof_of_a_saved_action_or_permission_to_change_the_text():
    memo, action, _, _ = CASES[0]
    text = memo + '\n\n' + action
    projected = review_piece_source_text(text)
    assert projected.decision == 'adjusted'
    with pytest.raises(PieceContractError):
        saved_original_adjusted_piece(_request(text, '', 'free').source, projected.text)
    with pytest.raises(PieceContractError):
        saved_original_adjusted_piece(_request(memo, action, 'free').source, projected.text.replace('三人', '四人'))
