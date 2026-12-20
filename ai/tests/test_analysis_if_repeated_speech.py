"""Keep separate the last decision, repeated speech and unassigned work."""
import pytest

from test_analysis_if_multiple_limits import options, scenario
from test_analysis_if_routes import EngineStatus, OWNER, if_route, response, source


EXCHANGE = ('兄と姉と私の三人で古本市の相談をした。姉が「私が値札を作る」と言った。'
            '「私が会場に机を運ぶ」という声もしたが、誰の声か分からなかった。姉がもう一度「私が値札を作る」と言った。')
DECISIONS = '私は古本市に参加することにした。訂正：私は古本市に参加しないことにした。再訂正：私は古本市に参加することにした。'
WISH = '今は私が兄に自分の話だけ聞いてほしい。'
LIMITS = ('兄に助言を求めない。', '兄に判断を任せない。')
STEPS = (
    ('希望を伝える自分', '話を聞いてほしいという希望を兄に伝えます。', ''),
    ('気持ちを書き出す自分', '話す前に自分の気持ちを書き出します。', ''),
    ('都合を確かめる自分', '兄に今話せるかどうか、都合を確かめます。', ''),
)


def propose(history, step, *, title=None):
    prepared = if_route.prepare_if_model_request(scenario(history + WISH, LIMITS))
    data = options(prepared, STEPS)
    data['scenarios'][1]['nodes'][1]['text'] += step
    if title:
        data['scenarios'][1]['label'] = title
    return if_route.admit_if_model_response(prepared, response(prepared, data))


@pytest.mark.parametrize('marker', ['再訂正：', '再々訂正：', '二回目の訂正：', 'もう一度訂正：'])
def test_only_the_latest_explicit_decision_for_the_same_activity_is_binding(marker):
    history = EXCHANGE + DECISIONS.replace('再訂正：', marker)
    assert propose(history, '私は古本市に参加します。').status is EngineStatus.GENERATED
    conflict = propose(history, '私は古本市に参加しません。')
    assert conflict.status is EngineStatus.QUESTION_PENDING and conflict.artifact is None
    assert '古本市に参加すると決めた' in conflict.clarification_request['prompt_private']


def test_correcting_one_activity_does_not_erase_another_for_the_same_event():
    history = EXCHANGE + DECISIONS + '訂正：私は古本市に応募しないことにした。'
    assert propose(history, '古本市に参加しません。').status is EngineStatus.QUESTION_PENDING
    assert propose(history, '古本市に応募します。').status is EngineStatus.QUESTION_PENDING
    assert propose(history, '古本市に参加します。').status is EngineStatus.GENERATED


@pytest.mark.parametrize('wrong', [
    '私は値札を作ります。', '値札を作ります。', '私が会場に机を運びます。', '自分で値札を作ります。',
])
def test_neither_the_repeated_words_nor_an_unlabelled_first_person_assign_a_task(wrong):
    out = propose(EXCHANGE + DECISIONS, wrong)
    assert out.status is EngineStatus.QUESTION_PENDING and out.artifact is None
    assert 'ご自身' in out.clarification_request['prompt_private']


def test_a_card_title_cannot_assign_the_repeated_speakers_task():
    assert propose(EXCHANGE, '', title='値札を作る自分').status is EngineStatus.QUESTION_PENDING


@pytest.mark.parametrize('valid', [
    '姉が値札を作ると言ったことを振り返ります。', '私は値札を作りません。', '私は看板を作ります。',
    '会場に椅子を運びます。', '私は値札を作るのをやめます。',
])
def test_a_report_negation_and_distinct_objects_are_not_commitments(valid):
    assert propose(EXCHANGE, valid).status is EngineStatus.GENERATED


@pytest.mark.parametrize('personal', [
    '私も値札を作ることにした。', '私は「私が値札を作る」と伝えた。', '「姉：私が値札を作る。私：私が値札を作る」。',
])
def test_the_writer_can_explicitly_share_the_same_job(personal):
    assert propose(EXCHANGE + personal, '私は値札を作ります。').status is EngineStatus.GENERATED


@pytest.mark.parametrize('history,wrong', [
    ('「姉：私が品物を送る。兄：私が写真を撮る。姉：私が品物を送る」。', '私は品物を送ります。'),
    ('「姉：私が連絡先を書く／：私が箱を運ぶ／兄：私が表を作る」。', '私は箱を運びます。'),
    ('友人が「私が会場を予約する」と二度言った。', '会場を予約します。'),
])
def test_other_tasks_and_unlabelled_lines_inside_a_transcript(history, wrong):
    assert propose(history, wrong).status is EngineStatus.QUESTION_PENDING


@pytest.mark.parametrize('text', [
    '三人で相談した。「私が値札を作る」「話を聞いてほしい」「分かった」。今は話を聞きたい。',
    '「姉：私が値札を作る\n：私が机を運ぶ\n：次は相談したい」',
    '「私が値札を作る」「相談したい」「話を聞いてほしい」',
])
def test_confirm_who_is_speaking_instead_of_guessing_by_position(text):
    result = if_route.prepare_if_model_request(scenario(text, LIMITS))
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
    assert '誰が話す側' in result.clarification_request['prompt_private']


def test_the_same_speaker_twice_is_not_by_itself_a_group():
    text = '姉が「相談したい」と言った。姉がもう一度「相談したい」と言った。話を聞きたい。'
    assert if_route.prepare_if_model_request(scenario(text, LIMITS)).messages()


def test_the_repetitions_remain_in_the_source_and_all_three_choices_survive_rereading():
    wish = EXCHANGE + DECISIONS + WISH
    prepared = if_route.prepare_if_model_request(scenario(wish, LIMITS))
    assert prepared.messages_json.count('私が値札を作る') == 2
    raw = response(prepared, options(prepared, STEPS))
    out = if_route.admit_if_model_response(prepared, raw)
    assert out.status is EngineStatus.GENERATED
    stored = out.artifact.to_storage()
    assert stored['session_sources'][0]['text'] == wish and stored['model_receipt']['raw'] == raw.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    for row in stored['safe_projection']['scenarios']:
        step = row['nodes'][1]['visible_label']
        assert step.endswith('？') and step in stored['content_text']
        assert [edge['visible_condition_labels'] for edge in row['edges']] == [list(LIMITS), []]
        ref = row['scenario_ref']
        saved = if_route.save_route_intent(out.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-20T11:17:00+00:00').to_storage()
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved


@pytest.mark.parametrize('history', [
    '姉が「私が値札を作る」と伝えた。',
    '「私が値札を作る」と姉が言った。',
    '姉：私が値札を作る\n：私は会場を予約する\n兄：私は本を運ぶ。',
    '兄：私は本を運ぶ\n：私が値札を作る\n姉：私は会場を予約する。',
    '兄：私は本を運ぶ\n私が値札を作る\n姉：私は会場を予約する。',
])
def test_an_attributed_or_unassigned_job_cannot_be_promised_by_the_writer(history):
    out = propose(history, '兄に「私が値札を作る」と伝えます。')
    assert out.status is EngineStatus.QUESTION_PENDING and 'ご自身' in out.clarification_request['prompt_private']


def test_the_explicit_latest_acceptance_survives_another_person_saying_the_same_thing():
    history = ('姉が「私が古本市に参加する」と言った。訂正：私は古本市に参加しないことにした。'
               '私は前の返事を再訂正して、今回は古本市に参加することにした。')
    assert propose(history, '古本市に参加します。').status is EngineStatus.GENERATED
    assert propose(history, '古本市に参加しません。').status is EngineStatus.QUESTION_PENDING


def test_an_unlabelled_line_between_two_speakers_cannot_overturn_a_decision():
    history = DECISIONS + '兄：私は本を運ぶ。再訂正：私は古本市に参加しないことにした。姉：私は値札を作る。'
    assert propose(history, '古本市に参加します。').status is EngineStatus.GENERATED
    assert propose(history, '古本市に参加しません。').status is EngineStatus.QUESTION_PENDING


def test_a_description_of_preparation_is_not_an_instruction_to_the_listener():
    prepared = if_route.prepare_if_model_request(scenario(EXCHANGE + DECISIONS + WISH, LIMITS))
    data = options(prepared, (
        ('希望を先に伝える自分', '兄に「私の話だけ最後まで聞いてほしい」と伝えます。', ''),
        ('気持ちを書き出す自分', '兄に「古本市のことで決めたことについて、私の気持ちを整理して話したい」と伝えます。', ''),
        ('都合を確かめる自分', '兄に「落ち着いて話せる時間があるか、確認してから私の話を聞かせてほしい」と伝えます。'
         '次に話すときも、相手のペースを尊重しながら自分の話を進めます。', ''),
    ))
    data['scenarios'][1]['frictions'] = ['自分の気持ちを短く書き出すための準備']
    data['scenarios'][2]['frictions'] = ['兄の都合を確認するための準備']
    data['scenarios'][1]['unmodelled_factors'] = ['古本市の相談で姉が言った言葉が、兄にどう映っているか']
    raw = response(prepared, data)
    out = if_route.admit_if_model_response(prepared, raw)
    assert out.status is EngineStatus.GENERATED
    stored = out.artifact.to_storage()
    assert stored['model_receipt']['raw'] == raw.raw
    assert '聞かせてほしい' not in stored['content_text'] and 'どう映っているか' not in stored['content_text']
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    for row, phrase in zip(stored['safe_projection']['scenarios'], ('最後まで', '書き出し', '都合'), strict=True):
        step = row['nodes'][1]['visible_label']
        assert '兄' in step and phrase in step and step.endswith('？') and step in stored['content_text']
    data['scenarios'][2]['frictions'] = ['話す時間を取ること']
    assert if_route.admit_if_model_response(prepared, response(prepared, data)).status is EngineStatus.QUESTION_PENDING
