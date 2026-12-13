"""Replay the captured initial responses through the application and a fresh SQL read."""
import json
from uuid import uuid4

import httpx
import pytest

from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource
from test_emlis_natural_question_application import natural_questions, qdb  # noqa: F401
from test_emlis_natural_reply_application import _active_application_owner, _pre_rollout_application_owner, _archived_text
from test_emlis_q2_application import run


INSIGHT = "手話サークルで、発表の順番を先に選べるなら自分のペースで参加したいと気づきました。"
DENIAL = "みんなの役の決め方を変えたいわけではありません。"
ACTION = "次に集まるとき、自分が参加する順番だけは相談したいです。"
HISTORY = "手話サークルでは、発表の順番を先に知りたいと思っていました。"
FOCUS = "どんな場面なら進行役を引き受けたくなるのか"
QUESTION = f"「{FOCUS}」について、思い当たる場面があれば聞かせてもらえますか？"
RAW_INITIAL = {
    "free": (
        "手話サークルで、発表の順番を先に選べるなら自分のペースで参加したいと気づかれたんですね。みんなの役の決め方を変えたいわけではないというお気持ち、Emlis も受け取りました。\n\n"
        "次に集まるとき、自分が参加する順番だけは相談したいというメモも、その気づきから自然に生まれた次の行動として、Emlis は大切に受け止めます。\n"
    ),
    "plus": (
        "手話サークルでの発表の順番について、昨日は「先に知りたい」と思っていたけれど、今日は「みんなの役の決め方を変えたいわけではない」というニュアンスが加わって、より具体的な希望が形になったように感じます。\n\n"
        "「自分のペースで参加したい」という願いが、単に順番を先取りしたいという欲求から、「順番を相談したい」という建設的な行動へと変わってきたこと、とても大切に受け取りました。\n\n"
        "この変化を通じて、自分のペースを大切にするという気持ちと、周囲との調和を損なわないという配慮の両方をバランスよく持てていることが見えてきました。その具体的な気づきを、もう少し深めて教えていただけますか？\n"
    ),
    "premium": (
        "手話サークルでの発表の順番について、昨日は「先に知りたい」という漠然とした気持ちだったのが、今日は「自分のペースで参加したい」という具体的な理由が見えてきましたね。みんなの役の決め方を変えたいわけではないけれど、自分の参加する順番だけは相談したいという、とても丁寧な願いを Emlis は受け取りました。\n\n"
        "この「自分のペース」を大切にしたいという気づき、とても大切なことだと思います。それが、昨日の「知りたい」という気持ちとどうつながっているのか、Emlis も一緒に考えてみたいですね。\n"
    ),
}


def _initial_round_trip(tier, memo, action, history, raw, natural_questions, qdb, monkeypatch, *, archived=False):
    user, current, _, _ = natural_questions(tier=tier, memo=memo)
    details = json.dumps([{"type": "自己理解", "strength": "medium"}])
    result = qdb.query("update public.emotions set memo_action=$2,category=array['生活'],"
                       "emotions=array['自己理解'],emotion_details=$3 where id=$1", [current, action, details])
    assert 'code' not in result, result
    for age_seconds, thought, original_action in history:
        result = qdb.query("insert into public.emotions select $1,user_id,created_at-$3::int*interval '1 second',"
                           "$4,$5,category,emotions,emotion_details from public.emotions where id=$2",
                           [str(uuid4()), current, age_seconds, thought, original_action])
        assert 'code' not in result, result

    calls = []

    def acquire(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200, json=dict(model=QWEN_9B_NATURAL_ALIAS, choices=[
            dict(finish_reason='stop', message=dict(role='assistant', content=raw))]))

    provider = SelfHostedNaturalReplySource(endpoint='https://fiction.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic', transport=httpx.MockTransport(acquire))

    def owner():
        create_owner = _pre_rollout_application_owner if archived else _active_application_owner
        return create_owner(monkeypatch, provider, 'paid', initial_follow=True)

    opened = run(owner().start(user, current))
    assert run(owner().get(user, current)) == opened
    assert len(calls) == 1
    material = calls[0]['messages'][-1]['content']
    assert all(json.dumps(value, ensure_ascii=False)[1:-1] in material for value in (memo, action))
    for _, thought, _ in history:
        assert (json.dumps(thought, ensure_ascii=False)[1:-1] in material) is (tier != 'free')
    if archived:
        return opened, _archived_text(owner(), user, current, opened)
    return opened


@pytest.mark.parametrize(('tier', 'previous_days'), [('free', 1), ('plus', 1), ('plus', 3), ('premium', 1)])
def test_recorded_initial_reply_keeps_the_condition_intention_and_timing(
        tier, previous_days, natural_questions, qdb, monkeypatch):
    pending = tier == 'premium'
    history = [(previous_days * 86400, HISTORY, '')]
    if pending:
        history.append((1, INSIGHT + DENIAL, ACTION))
    opened, recorded = _initial_round_trip(tier, INSIGHT + (FOCUS + 'はまだ分からない。' if pending else DENIAL),
        ACTION, history, RAW_INITIAL[tier], natural_questions, qdb, monkeypatch, archived=True)
    first = ('手話サークルで、発表の順番を先に選べるなら、' if tier == 'free' else
             '以前の記録では、発表の順番を先に知りたいと書いていましたね。今回は、発表の順番を先に選べるなら、')
    expected = (first + 'ご自身のペースで参加したいと気づいたんですね。'
                + ('' if pending else 'みんなの役の決め方を変えたいわけではなく、')
                + '次に集まるときは、ご自身が参加する順番だけ相談したいということも、Emlisに伝わりました。')
    assert opened['state'] == ('AWAITING_ANSWER' if pending else 'COMPLETED')
    assert opened['issued_count'] == int(pending)
    assert (opened['pending_question'] or {}).get('text') == (QUESTION if pending else None)
    assert ''.join(recorded.split()) == expected


@pytest.mark.parametrize(('memo', 'action', 'reply'), [
    (INSIGHT + DENIAL, ACTION, '発表の順番を先に選べるなら、自分のペースで参加したいと思ったんですね。'),
    (INSIGHT + 'この気づきがきっかけで順番を相談しました。', 'その日、参加する順番を相談しました。',
     'その気づきがきっかけで、参加する順番を相談したんですね。'),
    ('先生は「発表の順番を先に選べるなら、自分のペースで参加したい」と話していました。'
     '私は譜面を選べると落ち着くと気づきました。', '次は手持ちの譜面を使いたいです。',
     '手持ちの譜面を使いたいと思っているんですね。'),
])
def test_grounded_initial_draft_retains_the_written_speaker_and_reason(memo, action, reply, natural_questions,
                                                                       qdb, monkeypatch):
    opened = _initial_round_trip('free', memo, action, [], reply, natural_questions, qdb, monkeypatch)
    assert opened['current_observation']['text'] == reply
    assert opened['state'] == 'COMPLETED' and opened['pending_question'] is None


def test_plus_preserves_the_grounded_yesterday_and_current_wishes(natural_questions, qdb, monkeypatch):
    reply = ('昨日は発表の順番を先に知りたいと思っていたんですね。今回は、順番を先に選べるなら、'
             'ご自身のペースで参加したいと気づいたんですね。次は自分が参加する順番だけ相談したいんですね。')
    opened = _initial_round_trip('plus', INSIGHT + DENIAL, ACTION, [(86400, HISTORY, '')], reply,
                                 natural_questions, qdb, monkeypatch)
    assert opened['state'] == 'COMPLETED' and opened['issued_count'] == 0
    assert opened['current_observation']['text'] == reply


@pytest.mark.parametrize('draft', [
    '今日はどんな気持ちでしたか？\n\n' + RAW_INITIAL['free'],
    '```\n' + RAW_INITIAL['free'].strip() + '\n```',
])
def test_an_extra_question_inside_the_reply_or_an_invalid_format_still_fails(draft, natural_questions, qdb,
                                                                            monkeypatch):
    opened = _initial_round_trip('plus', INSIGHT + DENIAL, ACTION, [(86400, HISTORY, '')], draft,
                                 natural_questions, qdb, monkeypatch)
    assert opened['state'] == 'RESPONSE_FAILED'
    assert opened['current_observation'] is None
    assert opened['issued_count'] == 0 and opened['pending_question'] is None


READING_MEMO = ('読書会で、朗読の順番を先に選べるなら、自分のペースで読みたいと気づきました\n'
                '会の進め方を変えたいわけではありません。')
READING_ACTION = '次回、自分が読む順番だけは相談したいです。'
READING_HISTORY = '読書会では\n先に朗読の順番を知りたかったです。'
OTHER_SCENE = '朗読講座では\n先に朗読の順番を知りたかったです。'
REPORTED_HISTORY = '先生は「読書会では、先に朗読の順番を知りたかったです」と話していました。'
# Constructed controls; RAW_INITIAL above contains the acquired model responses.
READING_DRAFT = ('朗読の順番を先に選べるなら、自分のペースで読みたいと気づいたんですね。'
                 '順番を相談したいという希望を、その気づきから自然に生まれた次の行動として受け取りました。')
GROUNDED_READING = ('朗読の順番を選べるなら自分のペースで読みたいと思ったんですね。'
                    '次回は、ご自身が読む順番だけ相談したいんですね。')


@pytest.mark.parametrize(('prior', 'compare'), [
    pytest.param(READING_HISTORY, True, id='same-person-same-setting-different-word-order'),
    pytest.param(OTHER_SCENE, False, id='another-setting'),
    pytest.param(REPORTED_HISTORY, False, id='another-speaker'),
])
def test_reading_group_compares_only_the_authors_previous_wish(prior, compare, natural_questions, qdb, monkeypatch):
    opened = _initial_round_trip('plus', READING_MEMO, READING_ACTION, [(86400, prior, '')], READING_DRAFT,
                                 natural_questions, qdb, monkeypatch)
    start = '以前の記録では、朗読の順番を先に知りたいと書いていましたね。今回は、' if compare else '読書会で、'
    expected = (start + '朗読の順番を先に選べるなら、ご自身のペースで読みたいと気づいたんですね。'
                '会の進め方を変えたいわけではなく、次回は、ご自身が読む順番だけ相談したいということも、Emlisに伝わりました。')
    assert opened['state'] == 'COMPLETED' and opened['pending_question'] is None
    assert ''.join(opened['current_observation']['text'].split()) == expected


@pytest.mark.parametrize('prior', [OTHER_SCENE, REPORTED_HISTORY], ids=['another-setting', 'another-speaker'])
def test_reading_group_keeps_an_already_grounded_current_reply(prior, natural_questions, qdb, monkeypatch):
    opened = _initial_round_trip('plus', READING_MEMO, READING_ACTION, [(86400, prior, '')], GROUNDED_READING,
                                 natural_questions, qdb, monkeypatch)
    assert opened['state'] == 'COMPLETED' and opened['pending_question'] is None
    assert opened['current_observation']['text'] == GROUNDED_READING
