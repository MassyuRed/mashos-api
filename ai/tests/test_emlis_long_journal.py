"""Long journals keep current evidence, answer ownership and saved receipt identity."""
from dataclasses import replace
from hashlib import sha256
import json

import httpx
import pytest

import emlis_thread_store
from cocolon_meaning_experience_engine import long_entry, natural_reply as reply
from cocolon_meaning_experience_engine.observation_voice import respectful_observation
from test_emlis_diary_attention import _writer
from test_emlis_natural_reply_application import _active_application_owner, natural_case, qdb
from test_emlis_q2_application import run


def request(memo, action='', *, answers=(), history=False):
    writer = _writer(memo, action)
    record = writer['records'][0]
    fields = {f['field_path']: f['text'] for f in record['active_fields']}
    source = {'current': {**record['metadata'], **fields}}
    if history:
        source['past_user_records'] = [{'input_id': 'prior'}]
        writer['records'].append({'scope': 'PAST_RECORD'})
    if answers:
        source['response_purpose'] = writer['response_purpose'] = {'stage': 'REFINED'}
        source['current_answers'] = []
        rows = [{'source_role': 'ORIGINAL_INPUT', 'fields': fields}]
        record.update(active_state='PENDING', active_fields=[], unresolved_sources=rows)
        for n, (scene, answer) in enumerate(answers, 1):
            meta = dict(recorded_at=str(n), authored_at=str(n), source_role='SUPPLEMENTAL_ANSWER',
                        ai_question_context=scene+'とき、どんなことに寂しさを感じましたか？')
            rows.append(dict(**meta, fields={'memo': answer}))
            source['current_answers'].append(dict(**meta, text=answer, round_index=n))
    return reply.NaturalReplyInput('test', json.dumps(source), writer_material_json=json.dumps(writer),
        polite_observation=True, long_entry=True, eius_record_ids=('prior',) if history else ())


def test_scope_depends_on_current_complete_fields_only():
    short = request('朝'*899, history=True)
    assert not long_entry.eligible(short)
    r = request('朝'*601, '外'*299, history=True)
    assert long_entry.eligible(r)
    assert not long_entry.eligible(replace(r, eius_record_ids=('different',)))
    assert not long_entry.eligible(replace(r, eius_context_json='{}'))
    assert not long_entry.eligible(replace(r, eius_reread=True))
    assert not long_entry.eligible(replace(r, account_scope=True))
    assert not long_entry.eligible(replace(r, polite_observation=False))
    assert not long_entry.eligible(replace(r, writer_material_json=short.writer_material_json))
    assert 'prior' not in long_entry.guidance(r)


@pytest.mark.parametrize('tail', [
    '姉が「いちばん嬉しかったのは、舞台に立てたことだった」と話した。',
    'いちばん嬉しかったのは、舞台に立てたことだった。今のは撤回する。',
    'いちばん嬉しかったのは、指示を受けたことだった。',
    '友人は誘われたのに、うれしくなかった。', 'たぶん寂しかったかもしれない。',
])
def test_no_reconstruction_of_disputed_words(tail):
    assert long_entry.recover(request('日記。'*300+tail)) is None


def test_final_thought_survives_non_polite_fragment_and_does_not_replace_valid_prose():
    r = request('風が吹いた。'*210+'いちばん嬉しかったのは、舞台に立てたことだった。')
    assert long_entry.recover(replace(r, long_entry=False)) is None
    assert respectful_observation('最後の幕。', r, initial=True) == 'いちばん嬉しかったのは、舞台に立てたことだったのですね。'
    good = '舞台に立ててうれしかったのですね。'
    assert respectful_observation(good, r, initial=True) == good


def test_separate_answers_and_require_corresponding_recorded_rounds():
    answers = [('呼ばれた', '先に皆で決めたかったです。'), ('見送った', '私も一緒に行きたかったです。')]
    r = request('寒かった。'*200, answers=answers, history=True)
    actual = long_entry.preserve_distinction(r, 'いろいろありましたね。')
    assert actual == '呼ばれたときは、先に皆で決めたかったのですね。見送ったときは、ご自身も一緒に行きたかったのですね。'
    writer = json.loads(r.writer_material_json)
    rows = writer['records'][0]['unresolved_sources']
    rows[1], rows[2] = rows[2], rows[1]
    assert long_entry.recover(replace(r, writer_material_json=json.dumps(writer))) is None
    source = json.loads(r.material_json)
    source['answer_meaning'] = {'inactive_claims': ['A']}
    assert not long_entry.eligible(replace(r, material_json=json.dumps(source)))


@pytest.mark.parametrize('answer', ['妹は一緒に行きたかったです。', '「私も帰りたかった」と母が言った。', '訂正したかったです。'])
def test_no_answer_substitution_for_another_person_or_correction(answer):
    r = request('日記。'*310, answers=[('誘われた', answer)])
    assert long_entry.recover(r) is None


def test_distinct_actors_are_kept_even_if_model_uses_same_pronoun_for_both():
    r = request('練習した。'*200, answers=[('ほめられた',
        '監督が褒めた振り付けは監督自身が作ったものだったんです。本当は、自分の考えた最後の動きを見てほしかったです。')])
    body = respectful_observation('ご自身で作った振り付けですね。', r, initial=False)
    assert '監督自身が作った' in body and 'ご自身の考えた最後の動き' in body


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('version', ['legacy', 'long', 'corrupt'])
def test_long_receipt_replays_exact_writer_and_never_resends(
        natural_case, qdb, monkeypatch, tier, version):
    user, entry, _, _ = natural_case
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    assert 'code' not in qdb.query(
        "update public.emotions set memo=$2,memo_action=$3,category=array['生活'] where id=$1",
        [entry, '帰り道に公園の葉を見た。'*110+'一番うれしかったのは、友達の声が聞けたことだった。', '帰宅した。'])
    calls = []

    def transport(request):
        calls.append(json.loads(request.content)['messages'])
        return httpx.Response(200, json={'model': reply.QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': '友達の声が聞けたのがうれしかったのですね。'}}]})

    provider = reply.SelfHostedNaturalReplySource(
        endpoint='https://model.invalid/v1/chat/completions', model=reply.QWEN_9B_NATURAL_ALIAS,
        api_key='synthetic-only', transport=httpx.MockTransport(transport))
    interrupted = False

    async def rpc(name, payload, **kwargs):
        nonlocal interrupted
        events = payload.get('p_events', ())
        if not interrupted and any(e['kind'] == 'OBSERVATION' for e in events):
            interrupted = True
            return httpx.Response(503, json={'code': '57P03'})
        return await qdb.rpc(name, payload, **kwargs)

    with monkeypatch.context() as first:
        first.setattr(emlis_thread_store, 'sb_post_rpc', rpc)
        if version == 'legacy':
            first.setattr(long_entry, 'eligible', lambda material: False)
        service = _active_application_owner(first, provider, 'paid',
                                             display_name=None)
        service.kokoro_comparison_source = None
        pending = run(service.start(user, entry))
        before = run(service.store.read(user, input_id=entry))
    assert interrupted and pending['can_retry']
    messages, = calls
    assert '杏音' not in str(messages)
    assert [m['role'] for m in messages] == ['system', 'user']
    assert ('長い記録を最後まで読み' in messages[0]['content']) == (version != 'legacy')
    digest = sha256(json.dumps(messages, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
    receipts = [e for e in before['events'] if e['payload'].get('stage') in (
        'NATURAL_REPLY_CALL_STARTED', 'NATURAL_REPLY_RECEIVED')]
    assert len(receipts) == 2
    for event in receipts:
        assert event['payload']['writer_messages_sha256'] == digest
        assert event['payload'].get('long_entry') == (None if version == 'legacy' else long_entry.VERSION)
    if version == 'corrupt':
        field = 'long_entry'
        assert 'code' not in qdb.query(
            "update public.emlis_thread_events set payload=jsonb_set(payload,array[$2::text],to_jsonb($3::text)) where id=$1",
            [receipts[-1]['id'], field, 'unknown'])
    restarted = _active_application_owner(monkeypatch, provider, 'paid', display_name='別の名前')
    restarted.kokoro_comparison_source = None
    result = run(restarted.action(user, pending['thread_id'], action='retry_response',
        expected_revision=pending['revision'], idempotency_key='resume-diary',
        operation_id=pending['operation_id']))
    assert len(calls) == 1
    if version == 'corrupt':
        assert result['failure_code'] == 'natural_reply_writer_identity_changed'
        assert result['current_observation'] is None and not result['can_retry']
    else:
        assert result['state'] == 'COMPLETED'
        assert result['current_observation']['text'] == receipts[-1]['payload']['reply']['text']
        assert 'long_entry' not in str(result)
        assert run(restarted.get(user, entry)) == result
        after = run(restarted.store.read(user, input_id=entry))
        assert after['original'] == before['original']
        observation, = [e['payload'] for e in after['events'] if e['kind'] == 'OBSERVATION']
        assert observation['artifact']['writer_messages_sha256'] == digest


@pytest.mark.parametrize('dialogue', [False, True])
def test_open_reason_uses_matching_event_without_inventing_a_cause(dialogue):
    event = '展覧会に誘われたのに、悲しかった。'
    reflection = '手帳には取り消し線を引いた。' + '夕方。'*300 + '声をかけてもらえたのはありがたい。悲しくなったのは何でだろう。'
    req = request(reflection, event if not dialogue else '「'+event+'」と友達が言った。')
    src = json.loads(req.material_json)
    writer = json.loads(req.writer_material_json)
    src['current']['emotions'] = writer['records'][0]['metadata']['emotions'] = ['悲しみ']
    r = replace(req, material_json=json.dumps(src), writer_material_json=json.dumps(writer))
    seen = long_entry.receive_misplaced_feeling(r, '嬉しいはずですね。')
    if dialogue:
        assert seen is None
    else:
        assert '展覧会に誘われた' in seen and '悲し' in seen and 'わからない' in seen
        assert 'はず' not in seen


def test_unconfirmed_answer_keeps_possibility_and_open_check():
    r = request('日記。'*320, answers=[
        ('頼まれた', '最後に皆の顔を見るところまでが好きなんです。来月は私は来られないかもしれないと思ったら寂しかった。実際の日程はまだ聞いていません。')])
    body = long_entry.preserve_distinction(r, 'もう来られないのですね。')
    assert '来られないかもしれない' in body and 'まだ聞いていない' in body
    assert '皆の顔を見るところまでが好き' in body


@pytest.mark.parametrize('description, link', [
    ('誰かの声が次の人に届く', 'その温かなつながりに、心を動かされたのですね。'),
    ('数年後に同じ窓口へ行く', 'そんな当たり前の日常がうれしいのですね。'),
    ('雪を踏みしめながら歩く', 'そんな静かな帰り道を大切にしているのですね。'),
    ('言葉が次の言葉を呼んでいく', 'そんな人の輪に、心を動かされたのですね。'),
    ('みんなで声を重ねていく', 'そんな夕方の時間が嬉しかったのですね。'),
    ('支えてくれた人の言葉', 'そんな言葉に背中を押されたのですね。'),
    ('数年後もここに来る', 'そんなふうに、自然に思い描けたことがうれしいのですね。'),
    ('あの人にもう「聞いて」と報告できない', 'そんな思いが心に残っているのですね。'),
    ('作った器をお客さまにお渡しする', 'その一連の流れが好きなのですね。'),
])
def test_fragment_and_continuation_share_one_polite_sentence(description, link):
    from cocolon_meaning_experience_engine.observation_voice import _linked_reflection
    assert _linked_reflection(description+'。'+link) == description+'、'+link
    assert _linked_reflection(description+'。\n'+link) is None
    assert _linked_reflection('「'+description+'。'+link+'」') is None
    assert _linked_reflection(description+'。次はどうしますか？') is None


@pytest.mark.parametrize("body", [
    "夕方まで歩く。その翌日も散歩をしました。",
    "来年も歩く。そんなことはないのですね。",
    "今すぐ行きなさい。そんな返事がつらかったのですね。",
    "去年と同じ道を歩く。そう思ったのでしょうか。",
    "山を歩く。そんな時間は大切。次の日は海ですね。",
    "去年も歩きました。そんな一日が喜びだったのですね。",
])
def test_no_join_across_commands_negation_or_separate_sentences(body):
    from cocolon_meaning_experience_engine.observation_voice import _linked_reflection
    assert _linked_reflection(body) is None


def test_do_not_attach_an_unsupported_preamble_to_an_independent_grounded_feeling():
    from cocolon_meaning_experience_engine.observation_voice import _independent_feeling
    r = request('休日。'*310+'中村さんに日記を見せられたことが純粋にうれしかった。')
    src = json.loads(r.material_json)
    writer = json.loads(r.writer_material_json)
    src['current']['emotions'] = writer['records'][0]['metadata']['emotions'] = ['喜び']
    r = replace(r, material_json=json.dumps(src), writer_material_json=json.dumps(writer))
    main = '中村さんに日記を見せられたことが、純粋に嬉しかったのですね。'
    text = '話しづらい時間。でも、'+main
    assert _independent_feeling(text, r, src) == main
    for altered in (text.replace('中村','上田'), text.replace('中村さんに','中村さんが'),
                    text.replace('嬉しかった','悲しかった'), text.replace('でも、','だから、')):
        assert _independent_feeling(altered, r, src) is None
