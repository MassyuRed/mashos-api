"""Attribution follows the quotation. A correction replaces only the matching decision."""
import pytest

from test_analysis_if_multiple_limits import options, scenario
from test_analysis_if_routes import EngineStatus, OWNER, if_route, response, source

HISTORY = ('「私が道具を運ぶ」と言ったのは先輩だった。「道具は私が運ぶ」と言い換えたのも先輩だった。'
           '最後に「私が道具を運ぶ」と元の言い方に戻ったのも先輩だった。「私が地図を作る」と答えたのは私だった。')
CHOICES = ('私は野鳥観察会に参加することにした。私は記録係を断ることにした。'
           '訂正：私は野鳥観察会に参加しないことにした。再訂正：私は野鳥観察会に参加することにした。')
WISH = '今は私が同僚の話を聞きたい。'
LIMITS = ('同僚に求められるまで助言をしない。', '同僚の話を遮らない。')
STEPS = (
    ('都合を確かめる自分', '同僚に今話せるかどうかを尋ねます。', ''),
    ('少し待つ自分', '同僚の話が途切れたら静かに待ちます。', ''),
    ('次の機会を残す自分', '後でも話を聞くと同僚に伝えます。', ''),
)


def propose(history, extra):
    prepared = if_route.prepare_if_model_request(scenario(history + WISH, LIMITS))
    data = options(prepared, STEPS)
    data['scenarios'][1]['nodes'][1]['text'] += extra
    return if_route.admit_if_model_response(prepared, response(prepared, data))


@pytest.mark.parametrize('history', [
    HISTORY, '「私が道具を運ぶ」と言ったのは先輩だった。', '「道具は私が運ぶ」と言い換えたのも先輩だった。',
    '「私が道具を運ぶ」。そう話したのは先輩だった。', '「私が道具を運ぶ」と言ったのは私ではなく先輩だった。',
    '「道具を私が運ぶ」と答えたのは先輩です。', '「私が道具を運ぶ」と元の言い方に戻ったのは先輩。',
])
def test_one_speaker_can_rephrase_and_return_to_the_first_wording(history):
    out = propose(history, '私が道具を運びます。')
    assert out.status is EngineStatus.QUESTION_PENDING and 'ご自身' in out.clarification_request['prompt_private']
    assert propose(history, '先輩の話を聞きます。').status is EngineStatus.QUESTION_PENDING


@pytest.mark.parametrize('owner', [
    '「私が地図を作る」と言ったのは私だった。', '「地図は私が作る」と言い換えたのは私だった。',
    '「私が地図を作る」と言ったのは先輩ではなく私だった。', '「私が地図を作る」。そう答えたのはわたしです。',
])
def test_repeated_content_does_not_remove_a_true_assignment_to_the_writer(owner):
    prior = '三人で相談した。「私が地図を作る」と友人が言った。'
    assert propose(prior + owner, '私は地図を作ります。').status is EngineStatus.GENERATED


def test_a_named_recipient_before_the_quote_is_not_its_speaker():
    history = '同僚に「私が道具を運ぶ」と答えたのは先輩だった。'
    assert propose(history, '道具を運びます。').status is EngineStatus.QUESTION_PENDING
    assert propose(history, '先輩が道具を運ぶと言ったことを振り返ります。').status is EngineStatus.GENERATED


def test_two_speakers_identified_after_the_quotes_need_a_current_listener():
    prior = '「私は相談したい」と話したのは先輩だった。「私が聞く」と言ったのは同僚だった。'
    result = if_route.prepare_if_model_request(scenario(prior + '次は話を聞きたい。', LIMITS))
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
    assert '誰が話す側' in result.clarification_request['prompt_private']


@pytest.mark.parametrize('wrong', ['記録係を引き受けます。', '私は記録係を承諾します。', '野鳥観察会に参加しません。'])
def test_a_correction_leaves_the_other_committed_decision_intact(wrong):
    out = propose(HISTORY + CHOICES, wrong)
    assert out.status is EngineStatus.QUESTION_PENDING and out.artifact is None
    expected = '記録係を断る' if '記録係' in wrong else '野鳥観察会に参加する'
    assert expected in out.clarification_request['prompt_private']


@pytest.mark.parametrize('valid', [
    '私は記録係を断ります。', '野鳥観察会に参加します。', '私は地図を作ります。', '案内係を引き受けます。',
    '記録係を引き受けるのは避けます。', '先輩が道具を運ぶと言ったことを振り返ります。',
])
def test_same_person_and_topic_do_not_bind_unrelated_actions(valid):
    assert propose(HISTORY + CHOICES, valid).status is EngineStatus.GENERATED


def test_a_repeated_correction_of_the_role_does_not_change_attendance():
    speakers = ('「私が掲示板にポスターを貼る」と話したのは友人だった。「ポスターは私が貼る」と言い換えたのも友人。'
                '「私が掲示板にポスターを貼る」と言ったのも友人だ。「私が案内状を書く」と言ったのは私。')
    decisions = ('私は交流会に参加することにした。私は進行役を断ることにした。'
                 '訂正：私は進行役を引き受けることにした。再訂正：私は進行役を断ることにした。')
    for wrong in ('交流会に参加しません。', '進行役を引き受けます。', '掲示板にポスターを貼ります。', '私はポスターを貼ります。'):
        assert propose(speakers + decisions, wrong).status is EngineStatus.QUESTION_PENDING
    assert propose(speakers + decisions, '私は案内状を書きます。').status is EngineStatus.GENERATED


@pytest.mark.parametrize('speaking', [False, True])
def test_previous_statement_and_its_repetition_remain_grounded_on_every_reload(speaking):
    wish = HISTORY + CHOICES + ('今は私が友人に自分の話だけ聞いてほしい。' if speaking else WISH)
    limits = ('友人に助言を求めない。', '友人に判断を任せない。') if speaking else LIMITS
    prepared = if_route.prepare_if_model_request(scenario(wish, limits))
    assert prepared.messages_json.count('私が道具を運ぶ') == 2
    if speaking:
        steps = (
            ('希望を伝える自分', '友人に「私の話を最後まで聞いてほしい」と伝えます。', '最後まで聞いてほしい'),
            ('気持ちを書く自分', '友人に「自分の気持ちを短く書き出して、何から話したいか考えます」と伝えます。', '友人に何から話すか'),
            ('時間を尋ねる自分', '友人に「落ち着いて話せる時間があるか、相手の都合を先に尋ねます」と伝えます。', '友人に尋ねます'),
        )
    else:
        steps = (
            ('今すぐ席を譲る自分', '「今、少しお話しできますか？」と尋ね、同僚の話を遮らずに静かに耳を傾ける。', '聞いてもいいか'),
            ('間を空けて待つ自分', '「いつでも聞きます」と伝え、話題が途切れたらその空気をそのまま保ち続ける。', '質問を重ねずに待ちます'),
            ('後でも聞く自分', '「後でも話せるようにしておきます」と伝えます。', '機会を残しておく'),
        )
    data = options(prepared, steps)
    if speaking:
        data['scenarios'][1]['frictions'] = ['自分の気持ちを整理するための紙とペンを用意する']
    raw = response(prepared, data)
    out = if_route.admit_if_model_response(prepared, raw)
    assert out.status is EngineStatus.GENERATED
    stored = out.artifact.to_storage()
    assert stored['session_sources'][0]['text'] == wish and stored['model_receipt']['raw'] == raw.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    assert '席を譲る' not in stored['content_text'] and '紙とペン' not in stored['content_text']
    for row, (_, _, expected) in zip(stored['safe_projection']['scenarios'], steps, strict=True):
        step = row['nodes'][1]['visible_label']
        assert expected in step and step.endswith('？') and step in stored['content_text']
        assert [edge['visible_condition_labels'] for edge in row['edges']] == [list(limits), []]
        ref = row['scenario_ref']
        saved = if_route.save_route_intent(out.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-20T11:45:00+00:00').to_storage()
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
