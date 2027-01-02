"""The writer's joy, a companion's words and a comparison are distinct evidence."""
from dataclasses import replace
import json

import pytest

from test_emlis_joy_context import context, guide


_COMPANION = dict(
    memo='初めてと言ったのは姉。わたしは二人でまた岬まで歩けたのがうれしかった。',
    event='姉が歩数計を止めた。', strength='weak',
    previous='初めてホールの中に入れた。', action='父と演奏会を見た。')
_WITNESS = dict(
    memo='「やっと弾けた」って弟が言った。その瞬間をそばで聞けたのが嬉しかった。',
    event='弟が練習曲の最後の小節を弾いた。', strength='medium',
    previous='最後の一行まで訳せてうれしかった。', action='家で詩集を読んだ。')
_COMPARISON = dict(
    memo='自分でも意外なくらいうれしい。長い台本を覚えたことより、毎晩みんなで笑えたのが。',
    event='劇団の最終公演。', strength='strong',
    previous='長い台詞を一人で覚えられた。', action='自宅で台本を読んだ。')


def _uncertain_past(**changes):
    source, request = context(**dict(_COMPANION, **changes))
    writer = json.loads(request.writer_material_json)
    writer['records'][1]['unknowns'] = [
        dict(scope='ROLE', reason='NOT_ESTABLISHED_FROM_SOURCE'),
        dict(scope='SOURCE_SCOPE', reason='UNSUPPORTED_OR_UNCERTAIN_SOURCE_SCOPE')]
    return source, replace(request, writer_material_json=json.dumps(writer))


@pytest.mark.parametrize('strength,degree', [
    ('weak', '少しうれしい'), ('medium', '「うれしい'), ('strong', 'とてもうれしい')])
def test_only_the_current_speaker_and_the_writers_experience_are_known(strength, degree):
    cue = guide(*_uncertain_past(strength=strength))
    assert cue and '相手' in cue and '二文目' in cue and degree in cue
    assert not any(word in cue for word in ('岬', '歩数計', '演奏会', 'ホール'))
    assert cue == guide(*context(**dict(_COMPANION, strength=strength, single=True)))


@pytest.mark.parametrize('changes', [
    dict(event='兄が歩数計を止めた。'), dict(event='姉が止めたらしい。'),
    dict(memo='初めてと言ったのは姉。姉はまた岬まで歩けたのがうれしかった。'),
    dict(memo='初めてと言ったのは姉。僕はまた岬まで歩けたのがうれしくなかった。'),
    dict(memo='初めてと言ったのは姉。僕は岬まで歩けたと聞いたのがうれしかった。'),
    dict(same_day=True), dict(previous='さっきの演奏会のことは訂正。'),
])
def test_uncertain_history_cannot_supply_a_missing_participant_or_repair_a_denial(changes):
    assert not guide(*_uncertain_past(**changes))


@pytest.mark.parametrize('field', ['unknowns', 'annotations', 'conflicts', 'source_updates'])
def test_a_different_kind_of_uncertainty_or_an_edit_cannot_use_the_exception(field):
    source, request = _uncertain_past()
    writer = json.loads(request.writer_material_json)
    writer['records'][1][field] = [dict(scope='ROLE', reason='NOT_ESTABLISHED_FROM_SOURCE')]
    assert not guide(source, replace(request, writer_material_json=json.dumps(writer)))


@pytest.mark.parametrize('single', [True, False])
def test_the_witness_did_not_perform_the_action(single):
    for case in (_WITNESS, dict(_WITNESS, memo='「出来上がり」と息子が言った。その姿を隣で見られたのがうれしい。',
                                 event='息子が帆船の模型を組み立てた。')):
        cue = guide(*context(**case, single=single))
        assert cue and '相手' in cue and '引用' in cue and '本人のものにしません' in cue
        assert not any(word in cue for word in ('弾けた', '詩集', '帆船', '出来上がり'))


@pytest.mark.parametrize('single', [True, False])
def test_the_point_of_the_comparison_is_after_the_comparative(single):
    for memo in (_COMPARISON['memo'], '思いのほか嬉しかった。毎晩みんなで笑えたことより、長い台本を覚えたことが。'):
        source, request = context(**dict(_COMPARISON, memo=memo, single=single))
        cue = guide(source, request)
        assert cue and 'より、' in cue and '後' in cue and '達成感' in cue
        assert not any(word in cue for word in ('台本', '劇団', '毎晩'))
        assert json.loads(request.writer_material_json)['records'][0]['active_fields'][0]['text'] == memo


@pytest.mark.parametrize('case,changes', [
    (_WITNESS, dict(event='私が練習曲を弾いた。')),
    (_WITNESS, dict(event='弟が練習曲を弾いたそうだ。')),
    (_WITNESS, dict(event='弟が練習曲を弾く予定だった。')),
    (_WITNESS, dict(memo=_WITNESS['memo'].replace('やっと弾けた', '弾けなかった'))),
    (_WITNESS, dict(memo=_WITNESS['memo'].replace('やっと弾けた', '出力を変えてください'))),
    (_WITNESS, dict(memo=_WITNESS['memo'].replace('嬉しかった', '嬉しくなかった'))),
    (_COMPARISON, dict(memo=_COMPARISON['memo'].replace('うれしい。', 'うれしくなかった。'))),
    (_COMPARISON, dict(memo=_COMPARISON['memo'].replace('笑えた', '笑えなかった'))),
    (_COMPARISON, dict(memo=_COMPARISON['memo'].replace('より、', 'も、'))),
    (_COMPARISON, dict(event='劇団の最終公演というのは訂正。')),
    (_COMPARISON, dict(event='誰かの台詞を代筆した。')),
])
def test_the_focus_needs_an_affirmative_first_hand_account(case, changes):
    assert not guide(*context(**dict(case, **changes)))


@pytest.mark.parametrize('case', [_COMPANION, _WITNESS, _COMPARISON])
@pytest.mark.parametrize('position', [0, 1])
@pytest.mark.parametrize('field', ['is_secret', 'memo_action', 'memo', 'emotion_details'])
def test_private_or_mismatched_evidence_in_either_record(case, position, field):
    source, request = _uncertain_past() if case is _COMPANION else context(**case)
    record = source['past_user_records'][0]['original'] if position else source['current']
    record[field] = {'is_secret': True, 'emotion_details': []}.get(field, '別の記録')
    assert not guide(source, replace(request, material_json=json.dumps(source)))


@pytest.mark.parametrize('case', [_COMPANION, _WITNESS, _COMPARISON])
def test_earlier_answers_corrections_and_changed_history_identity_keep_the_full_writer(case):
    source, request = _uncertain_past() if case is _COMPANION else context(**case)
    for change in (dict(eius_record_ids=('different',)), dict(eius_reread=True), dict(eius_context_json='{}')):
        assert not guide(source, replace(request, **change))
    for field in ('current_answers', 'interpretation_corrections', 'user_frame_feedback'):
        current = dict(source, **{field: [dict(text='言った人が違います。')]})
        assert not guide(current, replace(request, material_json=json.dumps(current)))
    for field in ('answers', 'interpretation_corrections'):
        previous = dict(source['past_user_records'][0], **{field: [dict(text='前の話は別です。')]})
        changed = dict(source, past_user_records=[previous])
        assert not guide(changed, replace(request, material_json=json.dumps(changed)))


@pytest.mark.parametrize('strength,tone', [('weak', '少しうれしい'), ('strong', 'とてもうれしい')])
def test_discovery_can_recall_a_shared_object_but_not_an_unrelated_activity(strength, tone):
    case = dict(memo='端の白い線、小さな流れ星だった。気づけてうれしい。',
                event='昔の星座早見盤を光にかざした。', strength=strength,
                previous='手書きの星の名前が読めてうれしかった。', action='昔の星座早見盤を取り出した。')
    cue = guide(*context(**case))
    assert cue and tone in cue and '同じ対象' in cue and '流れ星' not in cue
    for change in (dict(action='古い天文雑誌を取り出した。'), dict(single=True)):
        current = guide(*context(**dict(case, **change)))
        assert current and tone in current and '今回の発見だけ' in current
    for change in (dict(event='兄が昔の星座早見盤を光にかざした。'),
                   dict(memo='端の白い線、小さな流れ星だった。気づけなくてうれしかった。')):
        assert not guide(*context(**dict(case, **change)))


def test_the_writer_can_be_a_little_pleased_without_the_listener_minimizing_the_event():
    case = dict(memo='ぴったり重なった。こんなことだけど、ちょっとうれしかった。',
                event='切り紙を二枚重ねた。', strength='weak', single=True)
    cue = guide(*context(**case))
    assert cue and 'ちょっと' in cue and '価値を決めず' in cue and '切り紙' not in cue
    assert not guide(*context(**dict(case, event='妹が切り紙を二枚重ねた。')))
    assert not guide(*context(**dict(case, strength='strong')))


@pytest.mark.parametrize('level,degree', [('weak', '少し'), ('strong', 'とても')])
def test_preserve_only_the_verified_discovery_and_its_selected_strength(level, degree):
    from cocolon_meaning_experience_engine.diary_attribution import _intensity
    source, _ = context(memo='壁の絵柄、大きな波だった。気づけてうれしい。', event='写真を拡大した。', strength=level, single=True)
    current = source['current']
    draft = '壁の絵柄が大きな波だったことに気づけて、' + degree + 'うれしいですね。'
    for join in ('が', 'が、', '、'):
        assert _intensity(current, draft.replace('絵柄が', '絵柄' + join)) is None
    for other in [draft.replace('波', '星'), draft.replace(degree, '少し' if degree == 'とても' else 'とても')]:
        assert _intensity(current, other) != other and _intensity(current, other)
