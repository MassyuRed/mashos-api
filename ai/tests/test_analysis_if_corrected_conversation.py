"""A group transcript and an earlier answer are not the writer's current choice."""
import pytest

from test_analysis_if_multiple_limits import options, scenario
from test_analysis_if_routes import EngineStatus, OWNER, if_route, response, source

HISTORY = ('市民劇の舞台係を引き受けるか母に相談した。家族のやりとりは'
           '「母：私は少し話を聞いてほしい。父：私は舞台係を引き受けてほしい。私：舞台係を引き受ける」。'
           'もう一度、同じ舞台係のことを母に相談した。')
CORRECTION = '私は前の返事を訂正して、今回は舞台係を断ることにした。'
WISH = '今は私が母の話を聞きたい。'
LIMITS = ('母に求められるまで助言をしない。', '母の話を遮らない。')
STEPS = (
    ('都合を確かめる自分', '母に今話せるかどうかを尋ねます。', ''),
    ('少し待つ自分', '母の話が途切れたら静かに待ちます。', ''),
    ('次の機会を残す自分', '後でも話を聞くと母に伝えます。', ''),
)


def propose(wish, step, *, title=None):
    prepared = if_route.prepare_if_model_request(scenario(wish, LIMITS))
    data = options(prepared, STEPS)
    data['scenarios'][1]['nodes'][1]['text'] += step
    if title:
        data['scenarios'][1]['label'] = title
    return if_route.admit_if_model_response(prepared, response(prepared, data))


@pytest.mark.parametrize('transcript', [
    HISTORY, '「母:相談したい／父:私は話を聞いてほしい」', '『母：私は声をかけたい。父：私の話も聞いて』',
    '「母：相談がある\n父：私が先に相談する\n私：少し待って」',
])
def test_only_labelled_speakers_count_even_when_a_quote_contains_several_sentences(transcript):
    outcome = propose(transcript + '。' + WISH, '父の話を聞きます。')
    assert outcome.status is EngineStatus.QUESTION_PENDING and '母' in outcome.clarification_request['prompt_private']
    pending = if_route.prepare_if_model_request(scenario(transcript + '。次は話を聞きたい。', LIMITS))
    assert pending.status is EngineStatus.QUESTION_PENDING and pending.artifact is None
    assert '誰が話す側' in pending.clarification_request['prompt_private']


def test_first_person_in_the_last_speakers_words_is_not_the_writers_current_intent():
    transcript = '「母：私は相談したい。父：今は私が母の話を聞きたい。」'
    out = if_route.prepare_if_model_request(scenario(transcript, LIMITS))
    assert out.status is EngineStatus.QUESTION_PENDING and out.artifact is None


@pytest.mark.parametrize('prefix', ['訂正：', '訂正: ', '言い直すと、'])
def test_explicit_correction_sets_the_last_direction_and_preserves_all_three_choices(prefix):
    wish = HISTORY + CORRECTION + prefix + WISH
    prepared = if_route.prepare_if_model_request(scenario(wish, LIMITS))
    assert prepared.messages()[0]['content'].endswith(if_route._IF_LISTENING)
    assert propose(wish, '母に話を聞いてもらいます。').status is EngineStatus.QUESTION_PENDING
    raw = response(prepared, options(prepared, STEPS))
    outcome = if_route.admit_if_model_response(prepared, raw)
    assert outcome.status is EngineStatus.GENERATED
    stored = outcome.artifact.to_storage()
    assert stored['model_receipt']['raw'] == raw.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    for row in stored['safe_projection']['scenarios']:
        step = row['nodes'][1]['visible_label']
        assert '母' in step and step.endswith('？') and step in stored['content_text']
        assert [edge['visible_condition_labels'] for edge in row['edges']] == [list(LIMITS), []]
        ref = row['scenario_ref']
        saved = if_route.save_route_intent(outcome.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-20T10:45:00+00:00').to_storage()
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved


@pytest.mark.parametrize('decision,wrong', [
    (CORRECTION, '舞台係を引き受けます。'),
    (CORRECTION, '今回は舞台係を引き受けると伝えます。'),
    ('訂正：私は舞台係を引き受けないことにした。', '舞台係を引き受けます。'),
    ('私は先ほどの判断を訂正して、説明会に参加しないことにした。', '説明会に参加します。'),
    ('訂正：私は実行委員に応募することにした。', '実行委員に応募しません。'),
    ('訂正：私は舞台係を引き受けることにした。', '舞台係を断ります。'),
    ('私は前の判断を訂正し、読み合わせの進行役を引き受けると決めた。', '読み合わせの進行役を辞退します。'),
    (CORRECTION + '訂正：私は舞台係を引き受けることにした。', '舞台係を断ります。'),
])
def test_withdrawn_decision_cannot_reappear_in_the_second_sentence(decision, wrong):
    out = propose(HISTORY + decision + WISH, wrong)
    assert out.status is EngineStatus.QUESTION_PENDING and out.artifact is None
    assert '決め' in out.clarification_request['prompt_private']


def test_a_title_cannot_restore_the_withdrawn_answer():
    out = propose(HISTORY + CORRECTION + WISH, '', title='舞台係を引き受ける自分')
    assert out.status is EngineStatus.QUESTION_PENDING and out.artifact is None


def test_last_correction_changes_only_the_latest_named_decision():
    wish = HISTORY + CORRECTION + '訂正：私は舞台係を引き受けることにした。' + WISH
    assert propose(wish, '舞台係を引き受けます。').status is EngineStatus.GENERATED


@pytest.mark.parametrize('valid', [
    '照明係を引き受けます。', '舞台係を引き受けるのは避けます。', '舞台係を引き受けません。',
    '舞台係を引き受けると答えたときのことを思い出します。', '父に相談したことを振り返ります。',
])
def test_history_negation_and_another_role_are_distinct(valid):
    assert propose(HISTORY + CORRECTION + WISH, valid).status is EngineStatus.GENERATED


@pytest.mark.parametrize('history', [
    '母と相談した。「父の話も聞いてみた」と母が言った。', '「母：私は父に相談した。私：私は考え中」。',
    '「母：私は前の返事を訂正して、今回は舞台係を断ることにした。父：私は考える」。',
    '「母：私は先に話したい。母親：私はまだ決めていない」。',
])
def test_mentions_and_other_peoples_quoted_corrections_are_not_writers_decisions(history):
    assert propose(history + WISH, '舞台係を引き受けます。').status is EngineStatus.GENERATED
    if '父：' not in history:
        assert if_route.prepare_if_model_request(scenario(history + '話を聞きたい。', LIMITS)).messages()


def test_the_same_listener_receipt_keeps_the_saved_version_and_new_cards_have_three_questions(monkeypatch):
    prepared = if_route.prepare_if_model_request(scenario(HISTORY + CORRECTION + WISH, LIMITS))
    data = options(prepared, (
        ('今すぐ座る自分', '母の横に座り、スマホを置き、視線を合わせて「ゆっくり話しましょう」と伝える。', ''),
        ('合図を待つ自分', '母の近くで立ち続け、話しかけられるまで静かに待つ。', ''),
        ('ドアを開ける自分', '母の部屋に立ち寄り、「いつでも話せるので、今すぐでも構いません」と伝える。', ''),
    ))
    raw = response(prepared, data)
    with monkeypatch.context() as prior:
        step = if_route.listening_step
        prior.setattr(if_route, 'listening_step', lambda peer, text, *, conversation, **kw:
                      step(peer, text, conversation=conversation))
        old = if_route.admit_if_model_response(prepared, raw).artifact.to_storage()
    new = if_route.admit_if_model_response(prepared, raw).artifact.to_storage()
    assert old['model_receipt'] == new['model_receipt']
    assert '立ち続け' in old['content_text'] and '立ち続け' not in new['content_text']
    assert 'ドア' not in new['content_text']
    for view in (old, new):
        assert if_route.from_storage(view, authenticated_owner_scope=OWNER).to_storage() == view
    for row, action in zip(new['safe_projection']['scenarios'], ('スマホ', '待ちます', '機会'), strict=True):
        label = row['nodes'][1]['visible_label']
        assert action in label and '母' in label and label.endswith('？') and label in new['content_text']
