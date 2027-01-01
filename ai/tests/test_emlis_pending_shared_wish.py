"""A wish to do something together says neither who the other person is nor that the event is certain."""
from dataclasses import replace
import json

import pytest

from cocolon_meaning_experience_engine.observation_voice import respectful_observation
from test_emlis_ordinary_scene import diary


MEMO = '二人でいつもどおり演奏できたらうれしい。まだ出演は決まっていない。'
DRAFT = '出演が決まっていない状況の中でも、大切なパートナーと一緒に奏でる時間を大切に願っているのですね。'


@pytest.mark.parametrize('draft', [
    DRAFT,
    '二人で演奏できたのですね。出演が決まったのはうれしいですね。',
    '出演が決まるのを待っている今の時間も、大切に過ごせるといいですね。',
    '二人で演奏できたらうれしいという、出演が決まる前の願いですね。',
])
def test_the_wish_and_what_is_undecided_both_survive(draft):
    assert respectful_observation(draft, diary(MEMO), initial=True) == (
        '出演はまだ決まっていないんですね。「二人でいつもどおり演奏できたらうれしい」という今の願いが、'
        'Emlisにも伝わってきました。')


@pytest.mark.parametrize('memo', [
    '普段通りふたりで出場できたら嬉しいです。日程はまだ未定です。',
    '一緒に展示できたらうれしい。参加はまだ決まっていません。',
])
def test_other_events_keep_the_writers_words(memo):
    body = respectful_observation(DRAFT, diary(memo), initial=True)
    assert memo.partition('。')[0].removesuffix('です') in body and 'パートナー' not in body
    assert ('日程はまだ未定' if '日程' in memo else '参加はまだ決まっていない') in body


@pytest.mark.parametrize('memo', [
    '姉が「二人でいつもどおり演奏できたらうれしい」と言った。まだ出演は決まっていない。',
    '大切なパートナーと二人で演奏できたらうれしい。出演はまだ未定だ。',
    '二人で演奏できたら嬉しかったのに。出演はまだ未定。',
    '二人で演奏できたら嬉しい。出演はもう決まった。',
    MEMO + '今のは私の話ではない。',
])
def test_do_not_override_other_readings(memo):
    assert respectful_observation(DRAFT, diary(memo), initial=True) == DRAFT


def test_keep_a_faithful_reading_and_require_the_current_original():
    answer = '出演は未定でも、ふたりでいつもどおり演奏できたらうれしいと思っているのですね。'
    req = diary(MEMO)
    assert respectful_observation(answer, req, initial=True) == answer
    assert respectful_observation(DRAFT, req, initial=False) == DRAFT
    for altered in (replace(req, eius_reread=True), replace(req, eius_context_json='{}'), diary(MEMO, history=True),
                    diary(MEMO, '練習をした。'), replace(req, writer_material_json=diary('別の話。').writer_material_json)):
        assert respectful_observation(DRAFT, altered, initial=True) == DRAFT


def test_not_yet_is_the_only_established_fact():
    req = diary(MEMO)
    writer = json.loads(req.writer_material_json)
    row = writer['records'][0]
    row['meaning_state'] = 'GENERATED'
    row['active_fields'][0]['field'] = 1
    row['unknowns'] = [dict(scope='ROLE', reason='NOT_ESTABLISHED_FROM_SOURCE')]
    reading = dict(actor='UNSPECIFIED', time='current_input', result='NOT_YET', predicate='決まる',
                   arguments=[['は', '出演']], polarity='negative', modality='fact')
    row['source_duties']['claims'] = [dict(field=1, reading=reading)]

    def response():
        return respectful_observation(DRAFT, replace(req, writer_material_json=json.dumps(writer)), initial=True)

    assert response().startswith('出演はまだ決まっていないんですね。')
    reading['arguments'] = [['は', '参加']]
    assert response() == DRAFT
    reading.update(arguments=[['は', '出演']], result='COMPLETED')
    assert response() == DRAFT


@pytest.mark.parametrize('draft', [
    '予定はまだ決まっていませんが、大切な人と映画館に行けたらうれしいのですね。',
    '映画館に行けたらうれしいという穏やかな喜びですね。予定は未定なんですね。',
    '映画館に行けたことがうれしかったんですね。',
    '予定は未定でも、映画館に行けたらと想像するだけで心が弾みますね。',
])
def test_unsettled_outing_keeps_the_wish_without_inventing_a_relationship(draft):
    wish = 'ふたりで映画館に行けたらうれしい'
    req = diary(wish + '。まだ予定は決まっていない。')
    body = respectful_observation(draft, req, initial=True)
    assert wish in body and '予定はまだ決まっていない' in body
    assert 'Emlis' in body and all(s not in body for s in ('大切な人', '穏やか', '心が弾', '行けたこと'))
    original = '予定はまだ未定で、ふたりで映画館に行けたらうれしいんですね。'
    assert respectful_observation(original, req, initial=True) == original


@pytest.mark.parametrize('memo', [
    '妹が「二人で映画館に行けたらうれしい」と言った。まだ予定は決まっていない。',
    '二人で映画館に行けたらうれしい。もう予定は決まった。',
    '二人で映画館に行けたらうれしい。予定は未定。これは私の話ではない。',
])
def test_outing_preserves_speaker_and_actual_outcome(memo):
    assert respectful_observation(DRAFT, diary(memo), initial=True) == DRAFT


def test_outing_with_mixed_script_does_not_label_the_companion():
    memo = 'ふたりで秋祭りに行けたらうれしい。まだ予定は決まっていない。'
    body = respectful_observation('大切な人と秋祭りに行けたらと心が弾むのですね。', diary(memo), initial=True)
    assert 'ふたりで秋祭りに行けたらうれしい' in body and '予定はまだ決まっていない' in body
    assert '大切な人' not in body and '心が弾む' not in body


@pytest.mark.parametrize('topic', ['行く日', '出かける日'])
def test_unscheduled_date_does_not_mean_the_writer_is_impatient(topic):
    wish = '二人で潮干狩りに行けたらうれしい'
    req = diary(f'{wish}。{topic}はまだ決まっていない。')
    for extra in ('そんな日が待ち遠しいですね。', '想像できること自体が楽しみなんですね。'):
        draft = f'{topic}は未定で、{wish}んですね。'
        assert respectful_observation(draft, req, initial=True) == draft
        body = respectful_observation(draft + extra, req, initial=True)
        assert wish in body and topic + 'はまだ決まっていない' in body and extra not in body
    other = diary(f'二人で演奏できたらうれしい。{topic}はまだ決まっていない。')
    assert respectful_observation(DRAFT, other, initial=True) == DRAFT
