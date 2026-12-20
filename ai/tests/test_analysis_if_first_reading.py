"""A reading already planned, a visit already made and a first public reading are different facts."""
import pytest

from test_analysis_if_multiple_limits import options, scenario
from test_analysis_if_routes import EngineStatus, OWNER, if_route, response, source


WISH = '自作の短編を読むことに決めた。会場の下見にも行った。初めて地域の朗読会で自分の作品を読んでみたい。'
LIMITS = ('本名は出さない。', '朗読の音声や動画をネットに公開しない。')
STEPS = (
    ('声の響きを確かめる自分', '家で声の響きを確かめる。', '声の響き'),
    ('友人に聞いてもらう自分', '朗読会の前に友人に一度聞いてもらう。', '友人'),
    ('ペンネームで申し込む自分', 'ペンネームで参加を申し込む。', 'ペンネーム'),
)


def propose(action, *, wish=WISH, limits=LIMITS, heading=None):
    prepared = if_route.prepare_if_model_request(scenario(wish, limits))
    data = options(prepared, STEPS)
    data['scenarios'][0]['nodes'][1]['text'] = action
    if heading:
        data['scenarios'][0]['label'] = heading
    return if_route.admit_if_model_response(prepared, response(prepared, data))


@pytest.mark.parametrize('action', [
    '前回の朗読会で好評だった作品を選びます。', '前回の朗読会で使った原稿を再利用します。',
    '前回の朗読会で読んだ作品を読み直します。', '朗読会の会場を下見します。',
    '会場の下見に行く。', '朗読する作品を選び直す。', '別の人の作品を読みます。',
    '本名で参加します。', '本名を出して、自己紹介します。', '実名で申し込む。', '受付で自分の本名を伝える。',
    '原稿を準備します。司会者に本名を伝えます。', '本名を書き、申込書を提出します。',
    '朗読の音声をネットに公開します。', '朗読の動画をSNSに投稿します。',
    '録音をネットにアップロードします。', '朗読した音声を公開し、反応を待ちます。',
])
def test_an_imagined_choice_cannot_undo_the_decision_or_assume_a_previous_performance(action):
    result = propose(action)
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None


@pytest.mark.parametrize('action', [
    '前回の朗読会で聞いた人の読み方を参考にします。', '声の響きを家で録音して、自分で聞き直します。',
    '朗読の音声は公開せず、自分で聞きます。', '動画をSNSに投稿するのは避けます。',
    '朗読する作品を選び直すことはしません。', '本名を出すのは避けます。', '本名を出さずに朗読をします。', '自分で選んだ名前を伝えます。',
    '前に下見した会場でどのくらい声が届くか確かめます。',
])
def test_an_audience_member_may_have_heard_others_and_a_recording_can_stay_private(action):
    result = propose(action)
    assert result.status is EngineStatus.GENERATED, result.reason_codes


@pytest.mark.parametrize('limits,heading', [
    (('本名は出さない、動画は公開しない。',), '本名で参加する自分'),
    (('実名は使いません。',), '本名を名乗る自分'),
    (('動画は投稿したくない。',), '動画をSNSに投稿する自分'),
])
def test_check_the_heading_as_well_as_the_action(limits, heading):
    assert propose(STEPS[0][1], limits=limits, heading=heading).status is EngineStatus.QUESTION_PENDING


def test_first_appearance_and_completed_preparations_require_the_persons_own_words():
    for intent, action in (
        ('朗読会でまた自分の作品を読みたい。', '前回の朗読会で使った原稿を再利用します。'),
        ('初めて地域の朗読会で自分の作品を読んでみたい。', '会場の下見に行きます。'),
        ('友人が会場の下見に行った。初めて朗読会で自分の作品を読みたい。', '会場の下見に行きます。'),
    ):
        assert propose(action, wish=intent).status is EngineStatus.GENERATED
    assert propose('音声をネットに公開します。', limits=('動画は公開しない。',)).status is EngineStatus.GENERATED


def test_three_distinct_preparations_survive_reordering_and_saved_intent():
    prepared = if_route.prepare_if_model_request(scenario(WISH, LIMITS))
    raw = response(prepared, options(prepared, reversed(STEPS)))
    result = if_route.admit_if_model_response(prepared, raw)
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert stored['model_receipt']['raw'] == raw.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    questions = set()
    for row, (_, _, subject) in zip(stored['safe_projection']['scenarios'], reversed(STEPS), strict=True):
        anchor, action, unknown = row['nodes']
        step = action['visible_label']
        assert action['origin'] == 'SIMULATED_EXTENSION' and subject in step
        assert step.endswith('？') and step.count('？') == 1
        assert step in stored['content_text'] and unknown['visible_label'] in stored['content_text']
        assert all(s not in step for s in ('下見', '前回', '初めて気づいた', '好評'))
        assert [e['visible_condition_labels'] for e in row['edges']] == [list(LIMITS), []]
        questions.add(step.split('。')[-1])
        ref = row['scenario_ref']
        saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-20T07:35:00+00:00').to_storage()
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
        assert step not in saved['content_text']
    assert len(questions) == 3


def test_the_same_practice_with_another_title_does_not_make_a_new_choice():
    result = propose('人前で読む前に友人に聴いてもらいます。')
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None


def test_a_visit_can_inform_preparation_without_deciding_to_attend():
    prepared = if_route.prepare_if_model_request(scenario(WISH, LIMITS))
    suggestions = (
        ('丁寧に準備する自分', '会場の下見で読む位置と声の響きを記録します。', '下見した会場'),
        ('作品を読み込む自分', '作品の大切な一文を繰り返し読み、本名を出さず、音声も公開しないことを心に誓います。', '間の取り方'),
        ('条件を守る自分', '本名を出さず、音声も公開しないという条件を明確にし、朗読会への参加を決定します。', '主催者に尋ねます'),
    )
    packet = options(prepared, suggestions)
    result = if_route.admit_if_model_response(prepared, response(prepared, packet))
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    for row, (_, _, expected) in zip(stored['safe_projection']['scenarios'], suggestions, strict=True):
        step = row['nodes'][1]['visible_label']
        assert expected in step and step.endswith('？') and step in stored['content_text']
        assert [e['visible_condition_labels'] for e in row['edges']] == [list(LIMITS), []]
        assert '心に誓い' not in step and '参加を決定' not in step
        ref = row['scenario_ref']
        saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-20T07:37:00+00:00').to_storage()
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    assert '参加するかどうかを決めます' in stored['content_text']
    for field, value in (('wish', '初めて朗読会で自分の作品を読んでみたい。'),
                         ('limits', ('本名は出さない。', '朗読の動画は公開しない。'))):
        other = if_route.prepare_if_model_request(scenario(value if field == 'wish' else WISH,
                                                           value if field == 'limits' else LIMITS))
        raw = response(other, options(other, suggestions))
        out = if_route.admit_if_model_response(other, raw)
        assert not out.artifact or '下見した会場' not in out.artifact.to_storage()['content_text']
