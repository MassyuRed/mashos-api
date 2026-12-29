"""Exercise the real observation API and private SQL with an isolated writer."""
import json
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI

import api_emlis_thread as api
import emlis_interpretation_updates as updates
from cocolon_meaning_experience_engine.natural_reply import NaturalReply, build_natural_reply_messages
from test_emlis_natural_reply_application import natural_case as natural_case
from test_emlis_q2_application import run
from test_emlis_q3_application import qdb as qdb


@pytest.fixture(scope="module", autouse=True)
def migration(qdb):
    install_eius(qdb)


def install_eius(qdb):
    sql = """alter table public.emotions add column if not exists is_secret boolean default false;
create schema emlis_health_consent;
create table emlis_health_consent.active_document(singleton boolean, revision integer);
insert into emlis_health_consent.active_document values(true,1);
create function emlis_health_consent.server_status(uuid) returns jsonb language sql as $$
  select jsonb_build_object('version','synthetic','revision',revision,'granted',true)
  from emlis_health_consent.active_document $$;
create table public.subscription_entitlements(user_id uuid, plan_code text,status text,expires_at timestamptz);
"""
    root = Path(__file__).parents[2]
    gate = (root / "ops/cloud_run/health_consent/revision-gate.sql").read_text()
    start = gate.index("CREATE FUNCTION emlis_health_consent.lock_grant")
    sql += gate[start:gate.index("END $fn$;", start)] + "END $fn$;"
    tiers = (root / "supabase/migrations/20261205113000_subscription_effective_tier.sql").read_text()
    sql += tiers[tiers.index("create function public.subscription_effective_tier"):tiers.index("$$;")] + "$$;"
    sql += (root / "supabase/migrations/20261228125000_emlis_interpretation_updates.sql").read_text()
    qdb.proc.stdin.write(json.dumps(dict(sql=sql, script=True)) + "\n")
    qdb.proc.stdin.flush()
    result = json.loads(qdb.proc.stdout.readline())
    assert "code" not in result, result


REPLY = "資料を読み直して一息つけても、会議で決まったことにはまだ気がかりがあるのですね。"
EXPLANATION = "読み直して一息つけたのは合っています。会議で決まったことにはまだ気がかりがあります。"


def bind_eius(qdb, monkeypatch):

    async def sql(name, payload, **kwargs):
        assert name == "emlis_interpretation_update"
        params = [payload["p_user_id"], payload["p_action"], json.dumps(payload["p_body"]),
                  payload["p_version"], payload["p_revision"]]
        r = qdb.query(f"select public.{name}($1,$2,$3,$4,$5) as v", params, "service_role", error_message=True)
        if r.get("code") in ("42501", "40001"):
            return httpx.Response(400, json={"code": r["code"]})
        assert "code" not in r, r
        return httpx.Response(200, json=r["rows"][0]["v"])

    monkeypatch.setattr(updates, "sb_post_rpc", sql)


@pytest.fixture
def client_case(natural_case, qdb, monkeypatch):
    user, parent, service, calls = natural_case
    service.eius_enabled = True
    bind_eius(qdb, monkeypatch)

    async def auth(token):
        assert token == "Bearer test"
        return user

    monkeypatch.setattr(api, "_require_user_id", auth)
    monkeypatch.setattr(api, "read_enabled", lambda: True)
    monkeypatch.setattr(api, "writes_enabled", lambda: True)
    app = FastAPI()
    api.register_emlis_thread_routes(app, service=service)

    async def fetch(path, body):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="https://test",
                                     headers={"authorization": "Bearer test"}) as client:
            return await client.get(path) if body is None else await client.post(path, json=body)

    def request(body=None, path="/emlis/interpretation-updates", status=200):
        response = run(fetch(path, body))
        assert response.status_code == status, response.text
        assert "no-store" in response.headers.get("cache-control", "")
        return response.json()

    def start(tier="plus"):
        qdb.query("update public.profiles set subscription_tier=$2 where id=$1", [user, tier])
        dto = run(service.start(user, parent))
        return (f"/emlis/threads/{dto['thread_id']}/corrections",
                dict(expected_revision=dto["revision"], target_event_id=dto["current_observation"]["event_id"],
                     target_text="少し安心できた", explanation=EXPLANATION, idempotency_key="test-key", eius=True))

    return request, start, user, parent, service, calls


@pytest.mark.parametrize("tier", ["plus", "premium"])
def test_paid_reread_and_next_observation(client_case, qdb, tier):
    request, start, user, parent, service, calls = client_case
    path, body = start(tier)
    before = run(service.store.read(user, input_id=parent))

    async def writer(material):
        calls.append(material)
        messages = build_natural_reply_messages(material)
        assert EXPLANATION in messages[-1]["content"]
        if material.eius_reread:
            assert "少し安心できた" in messages[1]["content"]
            assert "少し安心できた" not in messages[-1]["content"]
        else:
            assert "少し安心できた" not in material.eius_context_json
        return NaturalReply(REPLY, "synthetic", material.source_prefix_ref)

    service.natural_reply_source = writer
    saved = request(body, path)
    assert saved["state"] == "ready" and saved["reply_text"] == REPLY, saved
    assert request(body, path) == saved and len(calls) == 2
    assert request()["items"] == [saved]
    after = run(service.store.read(user, input_id=parent))
    assert before["events"] == after["events"] and before["thread"] == after["thread"]
    assert EXPLANATION not in json.dumps(after, ensure_ascii=False)
    request(dict(body, idempotency_key="new"), path, 409)
    later = str(uuid4())
    qdb.query("insert into public.emotions values ($1,$2,now() at time zone 'UTC',$3,'',array['仕事'],array['平穏'],$4)",
              [later, user, "会議の資料をもう一度読み直した。", json.dumps([dict(type="平穏", strength="medium")])])
    result = run(service.start(user, later))
    assert result["current_observation"], result
    assert len(calls) == 3 and EXPLANATION in calls[-1].eius_context_json
    current = run(service.get(user, later))
    assert current["current_observation"] and parent not in calls[-1].eius_context_json
    # A comment on the *later* reply must not expose the first one by
    # quoting it in settings after that first source has been paused.
    chained = request(dict(body, expected_revision=current["revision"], explanation="違う",
                           target_event_id=current["current_observation"]["event_id"],
                           target_text=current["current_observation"]["text"]),
                      "/emlis/threads/" + current["thread_id"] + "/corrections")
    assert request()["items"] == [chained, saved]
    url = "/emlis/interpretation-updates/" + saved["id"]
    rev = saved["revision"]
    assert request(dict(action="pause", expected_revision=rev), url)["ok"]
    assert [item["id"] for item in request()["items"]] == [saved["id"]]
    assert not request()["items"][0]["reuse"]
    assert not run(service.get(user, later))["current_observation"]
    assert run(updates.read_context(user, [parent])) == []
    request(dict(action="resume", expected_revision=rev), url, 409)
    request(dict(action="resume", expected_revision=rev + 1), url)
    assert not run(service.get(user, later))["current_observation"]
    request(dict(action="edit", expected_revision=rev + 2, explanation="資料の日付のことでした。"), url)
    assert request()["items"][0]["reply_text"] is None
    assert run(updates.read_context(user, [parent]))[0]["explanation"] == "資料の日付のことでした。"
    qdb.query("update public.emotions set is_secret=true where id=$1", [parent])
    assert run(updates.read_context(user, [parent])) == [] and request()["items"] == []
    qdb.query("update public.emotions set is_secret=false where id=$1", [parent])
    request(dict(action="delete", expected_revision=rev + 3), url)
    assert request()["items"] == []
    request(body, path, 409)
    assert run(updates.read_context(user, [parent])) == []


def test_unexplained_disagreement_and_duplicates(client_case):
    request, start, user, parent, service, calls = client_case
    path, body = start()
    request(dict(body, target_event_id=str(uuid4())), path, 409)
    request(dict(body, target_text="本人が書いていない箇所"), path, 422)
    request(dict(body, expected_revision=1), path, 409)
    saved = request(dict(body, explanation="そう決めつけないでください。"), path)
    assert saved["state"] == "needs_detail" and len(calls) == 1
    assert run(updates.read_context(user, [parent]))[0]["disputed"] is True
    assert request(dict(body, idempotency_key="second"), path)["state"] == "ready"


@pytest.mark.parametrize("tier", ["plus", "premium"])
@pytest.mark.parametrize("explanation,kept", [
    ("当番を断ったのは、出かけたかったからです。係を引き受けたのは、経験を積みたかったからです。"
     "係の理由は取り消します。訂正、当番の方は、一人で休みたかったからです。", "当番の方は、一人で休みたかったからです。"),
    ("当番を断った理由は二つです。一つ目は、出かけたかったからです。二つ目は、一人で休みたかったからです。"
     "一つ目の理由だけ取り消します。", "一人で休みたかったからです。"),
    ("当番を断ったのは、出かけたかったのと、一人で休みたかったからです。前者を取り消します。",
     "一人で休みたかった"),
    ("先輩が当番を断ったのは、出かけたかったからです。私が当番を断ったのは、一人で休みたかったからです。",
     "私が当番を断ったのは、一人で休みたかったからです。"),
    ("当番を断った理由は二つです。一つ目は、出かけたかったからです。二つ目は、約束を守りたかったからです。"
     "訂正、一つ目は、一人で休みたかったからです。", "一人で休みたかったからです。\n約束を守りたかったからです。"),
    ("当番を断った理由は三つです。一つ目は、一人で休みたかったからです。二つ目は、出かけたかったからです。"
     "三つ目は、約束を守りたかったからです。二つ目を撤回します。", "一人で休みたかったからです。\n約束を守りたかったからです。"),
])
def test_uncertainty_then_an_explanation_about_one_decision(client_case, qdb, tier, explanation, kept):
    request, start, user, parent, service, calls = client_case
    memo = "別の仕事が入ったので、私は当番を断りました。"
    assert "code" not in qdb.query("update public.emotions set memo=$2 where id=$1", [parent, memo])
    path, body = start(tier)
    first = dict(body, explanation="違います。今はまだうまく言えません。")
    awaiting = request(first, path)
    assert awaiting["state"] == "needs_detail" and awaiting["reply_text"] is None
    assert request(first, path) == awaiting and len(calls) == 1
    assert run(updates.read_context(user, [parent]))[0]["disputed"]

    async def writer(material):
        calls.append(material)
        draft = "出かけたくて、当番を断ったんですね。" if material.eius_reread else "今回は別の仕事が入ったんですね。"
        return NaturalReply(draft, "synthetic", material.source_prefix_ref)

    service.natural_reply_source = writer
    update = dict(body, explanation=explanation, idempotency_key="later-explanation")
    saved = request(update, path)
    expected = ("一人で休みたいという思いも、約束を守りたいという思いもあって、当番を断ったんですね。"
                if "約束" in kept else "一人で休みたくて、当番を断ったんですね。")
    assert saved["state"] == "ready" and saved["reply_text"] == expected
    assert request(update, path) == saved and request()["items"] == [saved, awaiting]
    assert saved["explanation"] == explanation and len(calls) == 2
    later = str(uuid4())
    assert "code" not in qdb.query(
        "insert into public.emotions values ($1,$2,now() at time zone 'UTC',$3,'',array['仕事'],array['平穏'],$4)",
        [later, user, memo, json.dumps([dict(type="平穏", strength="medium")])])
    assert run(service.start(user, later))["current_observation"]
    context, = json.loads(calls[-1].eius_context_json)
    assert context["person_explanation"] == kept
    prompt = build_natural_reply_messages(calls[-1])[-1]["content"]
    assert "出かけたかった" not in prompt
    assert all(part in prompt for part in kept.splitlines())
    assert "出かけたい" not in str(run(service.get(user, later)))
    url = "/emlis/interpretation-updates/" + saved["id"]
    assert request(dict(action="pause", expected_revision=saved["revision"]), url)["ok"]
    assert not run(service.get(user, later))["current_observation"]


def test_no_free_write_even_through_legacy_post(client_case):
    request, start, _, _, _, calls = client_case
    path, body = start("free")
    request(body, path, 403)
    request(dict(body, eius=False), path, 403)
    request(status=403)
    assert len(calls) == 1


def test_private_database_and_no_foreign_change(client_case, qdb):
    request, start, user, parent, service, calls = client_case
    path, body = start()
    saved = request(body, path)
    for role in ("anon", "authenticated", "service_role"):
        assert qdb.query("select * from public.emlis_interpretation_updates", [], role)["code"] == "42501"
    other = str(uuid4())
    qdb.query("insert into auth.users values ($1)", [other])
    qdb.query("insert into public.profiles values ($1,'premium')", [other])
    sql = "select public.emlis_interpretation_update($1,$2,$3,'synthetic',1) as v"
    assert qdb.query(sql, [other, "list", "{}"], "authenticated")["code"] == "42501"
    assert qdb.query(sql, [other, "list", "{}"], "service_role")["rows"][0]["v"]["items"] == []
    assert qdb.query(sql, [other, "delete", json.dumps(dict(id=saved["id"], expected_revision=2))],
                     "service_role")["rows"][0]["v"] == {"error": "changed"}
    assert request()["items"] == [saved]
    qdb.query("delete from public.emotions where id=$1", [parent])
    assert request()["items"] == []


def test_relevance_limits_do_not_cut_exceptions():
    current = dict(memo="今日も後輩に頼まれた。", category=["仕事"])
    past = [dict(input_id=str(i), original=current) for i in range(6)]
    rows = [dict(input_id=str(i), explanation=str(i) + "あ" * size + "ただし今回は例外でした。")
            for i, size in enumerate([900, 1300, 900, 120, 10, 10])]
    assert [r["input_id"] for r in updates.select_explanations(current, past, rows)] == ["0", "2", "3"]
    assert not updates.select_explanations(dict(memo="今日も上司に頼まれた。", category=["仕事"]), past, rows)
    assert not updates.select_explanations(dict(current, category=["家庭"]), past, rows)


def test_consent_revision_and_expired_entitlement(client_case, qdb):
    request, start, user, parent, service, calls = client_case
    path, body = start()
    qdb.query("update emlis_health_consent.active_document set revision=2")
    try:
        request(body, path, 403)
        request(status=403)
    finally:
        qdb.query("update emlis_health_consent.active_document set revision=1")
    assert not request()["items"] and len(calls) == 1
    qdb.query("insert into public.subscription_entitlements values ($1,'plus','active',now()-interval '1 day')",
              [user])
    request(body, path, 403)
    request(status=403)
    assert len(calls) == 1


def test_no_publication_if_revoked_during_generation(client_case, qdb):
    request, start, user, parent, service, calls = client_case
    path, body = start()

    async def withdrawn(material):
        qdb.query("update public.emotions set is_secret=true where id=$1", [parent])
        return NaturalReply(REPLY, "synthetic", material.source_prefix_ref)

    service.natural_reply_source = withdrawn
    request(body, path, 409)
    assert request()["items"] == []
    assert not run(updates.read_context(user, [parent]))


def test_dispute_is_not_a_replacement_reason_or_part_of_the_three_comment_budget():
    current = dict(memo="会議資料の見直し", category=["仕事"])
    past = [dict(input_id=str(i), original=current) for i in range(6)]
    rows = [dict(input_id=str(i), explanation=str(i) + "人に確認したかったです。") for i in range(5)]
    rows.append(dict(input_id="5", disputed=True, explanation=None))
    result = updates.select_explanations(current, past, rows)
    assert len(result) == 4 and result[0] == rows[-1]


def test_projection_does_not_restore_omitted_history():
    from cocolon_meaning_experience_engine.natural_reply import NaturalReplyInput

    material = NaturalReplyInput("ref", json.dumps({"past_user_records": [
        {"input_id": "hidden"}, {"input_id": "shown"}]}), meaning_profile="active", eius_record_ids=("shown",))
    assert updates.writer_inputs(material) == [{"input_id": "shown"}]
    result = updates.attach(material, [dict(input_id="shown", disputed=True)])
    assert json.loads(result.eius_context_json) == [{"record": 2, "interpretation_disputed": True}]


def test_actual_writer_messages_keep_model_excerpt_separate(client_case):
    from cocolon_meaning_experience_engine.natural_reply import SelfHostedNaturalReplySource

    request, start, user, parent, service, calls = client_case
    path, body = start()
    sent = []

    def endpoint(req):
        sent.append(json.loads(req.content)["messages"])
        return httpx.Response(200, json={"model": "test", "choices": [{"finish_reason": "stop",
            "message": {"role": "assistant", "content": REPLY}}]})

    service.natural_reply_source = SelfHostedNaturalReplySource(
        endpoint="https://model.invalid/v1/chat/completions", model="test",
        api_key="synthetic", transport=httpx.MockTransport(endpoint))
    assert request(body, path)["reply_text"] == REPLY
    messages, = sent
    assert [m["role"] for m in messages] == ["system", "assistant", "user"]
    assert "謝らず" in messages[0]["content"]
    assert body["target_text"] in messages[1]["content"] and body["target_text"] not in messages[2]["content"]
    assert EXPLANATION in messages[2]["content"]


@pytest.mark.parametrize("text", ["ここの理解違うなー", "ここの決めつけやめてほしい", "ちょっと違う。"])
def test_disagreement_without_a_replacement_is_not_a_new_fact(text):
    assert updates.needs_explanation(text)
    assert not updates.needs_explanation(text + "。自分が手伝いたくて声をかけたんです。")


def test_release_enables_eius_only_for_configured_application(monkeypatch):
    from emlis_thread_factory import application_thread_service
    from emlis_thread_service import EmlisThreadService

    monkeypatch.delenv("EMLIS_INTERPRETATION_UPDATES", raising=False)
    monkeypatch.delenv("EMLIS_AI_RESPONSE_PROFILE", raising=False)
    assert not application_thread_service().eius_enabled
    monkeypatch.setenv("EMLIS_AI_RESPONSE_PROFILE", "natural_reply.v1")
    assert application_thread_service().eius_enabled
    assert not EmlisThreadService(response_profile="natural_reply.v1").eius_enabled
    monkeypatch.setenv("EMLIS_INTERPRETATION_UPDATES", "false")
    assert not application_thread_service().eius_enabled


def test_one_explanation_stays_with_its_own_event_and_never_hides_extra_sources():
    from dataclasses import replace
    from cocolon_meaning_experience_engine.natural_reply import (
        NaturalReplyInput, SOURCE_CONTEXT_VERSION, _eius_simple_comparison)

    def record(scope, text, day):
        return dict(scope=scope, metadata=dict(created_at=day, category=['趣味'], emotions=['喜び'],
            emotion_details=[dict(type='喜び', strength='medium')]), meaning_state='NOT_GENERATED',
            active_state='RESOLVED', active_fields=[dict(field_path='memo', text=text, source_role='ORIGINAL_INPUT')])

    writer = dict(schema_version='synthetic', source_context_version=SOURCE_CONTEXT_VERSION, user_frame_feedback=[],
                  records=[record('CURRENT_INPUT', '今日は一人で練習した。', '2026-12-27'),
                           record('PAST_RECORD', '二人で練習できた。', '2026-12-26')])
    note = '先生に聴いてほしかったのはその日だけです。'
    request = NaturalReplyInput('source', '{}', writer_material_json=json.dumps(writer),
        eius_context_json=json.dumps([dict(record=2, person_explanation=note)]))

    def compare(data):
        messages = [dict(role='system', content='existing'), dict(role='user', content=data.writer_material_json)]
        changed = _eius_simple_comparison(data, messages)
        if not changed:
            assert messages[-1]['content'] == data.writer_material_json
        return changed, json.loads(messages[-1]['content'])

    def directions(comment, details):
        fresh = json.loads(request.writer_material_json)
        now = fresh['records'][0]['metadata']
        now.update(emotions=[x['type'] for x in details], emotion_details=details)
        data = replace(request, writer_material_json=json.dumps(fresh),
                       eius_context_json=json.dumps([dict(record=2, person_explanation=comment)]))
        messages = [dict(role='system', content='existing'), dict(role='user', content=data.writer_material_json)]
        assert _eius_simple_comparison(data, messages)
        assert comment not in messages[0]['content']
        return messages[0]['content']

    sad = dict(type='悲しみ', strength='medium')
    calm = dict(type='平穏', strength='medium')
    prior = '安心したのは一緒に練習できたからです。'
    assert '今回だけにお返事' in directions(note, [sad])
    assert '今回だけにお返事' in directions('先生が心配していました。私は平気です。', [calm])
    assert '今回だけにお返事' not in directions(prior, [sad])
    assert '悲しかった' in directions(prior, [sad])
    assert '穏やかな気持ち' in directions(prior, [calm])
    for details in ([calm, sad], [dict(sad, strength='strong')], [dict(sad, type='書き換えます')]):
        directions_text = directions(prior, details)
        assert not any(x in directions_text for x in ('書き換えます', '悲しかった', '穏やかな気持ち'))

    changed, shown = compare(request)
    assert changed
    assert shown['今回お返事する記録']['本人の言葉'] == ['今日は一人で練習した。']
    assert note not in json.dumps(shown['今回お返事する記録'], ensure_ascii=False)
    assert shown['以前の記録とその補足'][0]['本人が後から教えてくれたこと'] == [note]
    assert not compare(replace(request, eius_context_json='[{"record":2,"interpretation_disputed":true}]'))[0]
    for key in ('kokoro_comparison', 'watashi_map_reception', 'response_purpose'):
        assert not compare(replace(request, writer_material_json=json.dumps({**writer, key: 'keep'})))[0]
    writer['records'][0]['source_updates'] = ['keep']
    assert not compare(replace(request, writer_material_json=json.dumps(writer)))[0]


@pytest.mark.parametrize('now,before,keep', [
    ('友だちに相談した。','友人に相談しました。',True),
    ('父親に電話で話した。','父に話しました。',True),
    ('姉に相談した。','妹に相談した。',False),
    ('母に資料の確認を頼んだ。','父に資料の確認を頼んだ。',False),
    ('後輩に誘われた。','後輩の資料を見直した。',False),
    ('佐藤さんと練習した。','高橋さんと練習した。',False),
    ('佐藤さんを誘った。','佐藤さんと話した。',False),
    ('佐藤さんと練習した。','佐藤さんと練習しました。',True),
    ('同僚と後輩に確認した。','同僚と先輩に確認した。',False),
    ('後輩の資料を見直した。','後輩に資料について確認した。',True),
    ('友達を誘った。','友人に教えた。',False),
])
def test_explanation_stays_with_the_people_and_the_occasion(now, before, keep):
    history = [dict(input_id='one', original=dict(memo=before, category=['生活']))]
    row = dict(input_id='one', explanation='時間があったのは、その日だけです。')
    selected = updates.select_explanations(dict(memo_action=now, category=['生活']), history, [row])
    assert selected == ([row] if keep else [])
    assert not updates.select_explanations(dict(memo=now, category=['仕事']), history, [row])
    assert not updates.select_explanations(dict(memo=now, category=['生活']), [], [row])


@pytest.mark.parametrize("tier", ["plus", "premium"])
@pytest.mark.parametrize("objection", ["そう決めつけないでください。", "そうは言っていません。"])
def test_new_objection_replaces_prior_explanation_before_reuse(client_case, tier, qdb, objection):
    request, start, user, parent, service, calls = client_case
    path, body = start(tier)
    saved = request(body, path)
    assert saved["state"] == "ready"
    before = run(updates.read_context(user, [parent]))
    assert before[0]["explanation"] == EXPLANATION
    later = str(uuid4())
    qdb.query("insert into public.emotions values ($1,$2,now() at time zone 'UTC',$3,'',array['仕事'],array['平穏'],$4)",
              [later, user, "会議の資料をもう一度読み直した。", json.dumps([dict(type="平穏", strength="medium")])])
    assert run(service.start(user, later))["current_observation"]
    assert EXPLANATION in calls[-1].eius_context_json
    dispute = request(dict(body, idempotency_key="withdraw", explanation=objection), path)
    assert dispute["state"] == "needs_detail"
    assert not run(service.get(user, later))["current_observation"]
    current = run(updates.read_context(user, [parent]))
    assert updates.guards(current) == [[dispute["id"], dispute["revision"]]]
    assert current[0]["disputed"] and current[0]["explanation"] is None
    assert EXPLANATION not in json.dumps(current, ensure_ascii=False)
    assert [item["id"] for item in request()["items"]] == [dispute["id"], saved["id"]]
    history = [dict(input_id=parent, original=dict(memo="会議資料を見直した。"))]
    for rows in (before + current, current + before):
        assert updates.select_explanations(history[0]["original"], history, rows) == current


@pytest.mark.parametrize("today,previous,keep", [
    ("佐藤さんと田中さんに相談した。", "佐藤さんと吉田さんに相談した。", False),
    ("同僚と後輩に資料を確認した。", "同僚に資料を確認した。", False),
    ("母に資料の確認を頼んだ。", "母に資料の確認を頼まれた。", False),
    ("後輩を演奏会に誘った。", "後輩から演奏会に誘われた。", False),
    ("友人から旅行に誘われた。", "友人に食事に誘われた。", False),
    ("上司に休日出勤を頼まれた。", "上司に資料の確認を頼まれた。", False),
    ("同僚から手伝いを頼まれた。", "同僚の佐藤さんから手伝いを頼まれた。", False),
    ("先輩から後輩へ資料を渡した。", "後輩から先輩へ資料を渡した。", False),
    ("後輩に資料を見直してもらった。", "後輩の資料を見直した。", False),
    ("上司に手伝ってもらった。", "上司を手伝った。", False),
    ("母に会議の資料を確認してもらった。", "母と会議の資料を確認した。", False),
    ("先輩にもらった本を後輩に渡した。", "先輩にもらった本を後輩に渡した。", True),
    ("後輩に手伝いを頼まれた。", "後輩から手伝いを頼まれた。", True),
])
def test_explanation_respects_participants_direction_and_subject(today, previous, keep):
    history = [dict(input_id="past", original=dict(memo=previous, category=["仕事"]))]
    row = dict(input_id="past", explanation="この前も助けてもらったからです。")
    result = updates.select_explanations(dict(memo=today, category=["仕事"]), history, [row])
    assert result == ([row] if keep else [])


def test_earlier_explanation_and_current_feeling_do_not_change_speaker_or_supply_a_new_reason():
    from cocolon_meaning_experience_engine.natural_reply import _receive_explained_pair
    note = 'ほっとしたのは、私が途中で止まっても友達が隣で弾き続けてくれたからです。'
    prior = '前回は、私が途中で止まっても友達が隣で弾き続けてくれたと教えていただいたんですね。'

    def read(memo, candidate, mood='喜び', strength='medium', explanation=note):
        now = {'本人の言葉': [memo], '本人が選んだ気持ち': [dict(type=mood, strength=strength)]}
        pair = {'今回お返事する記録': now, '以前の記録とその補足': [{'本人が後から教えてくれたこと': [explanation]}]}
        return _receive_explained_pair(candidate, [{'content': '「うれしかったんですね」'},
            {'content': json.dumps(pair, ensure_ascii=False, separators=(',', ':'))}])

    line = '今回は、最初から最後まで二人で弾いたんですね。うれしかったんですね。'
    memo = '合奏の練習に行った。今日は最初から最後まで二人で弾いた。'
    assert read(memo, prior + line) == ('前回は、途中で止まっても友達が隣で弾き続けてくれたことに、ほっとしたんですね。'
                                       '今回は、最初から最後まで二人で弾いて、うれしかったんですね。')
    assert read(memo, line, mood='悲しみ') == line
    assert read(memo, line, strength='weak') == line
    assert read('友達が弾いた。', line) == line
    assert read(memo, prior + line, explanation=note.replace('私が', '弟が')).startswith(prior)
    for statement in ('一緒に弾きたかった', '一緒に弾かなかった', '一緒に弾く予定だった', '一緒に弾いたと言った'):
        text = statement + 'んですね。うれしかったんですね。'
        assert read(statement + '。', text) == text
