import asyncio
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

import analysis_cumulative_service
import api_deep_insight as api
import health_consent_guard as consent_guard
import response_microcache
from cocolon_meaning_experience_engine.deep_insight_question import (
    PLAN_SYSTEM_MESSAGE, READ_SYSTEM_MESSAGE, RECORD_REASON_READ_SYSTEM_MESSAGE, WRITE_SYSTEM_MESSAGE,
)


OWNER = "00000000-0000-0000-0000-000000000001"
QUESTION = "00000000-0000-0000-0000-000000000101"
RECORD = {"id": "00000000-0000-0000-0000-000000000201", "source_version": "a" * 64,
          "thought": "頼まれたことを先にした。", "action": None,
          "created_at": "2026-11-21T10:00:00Z", "emlis_open_question": None}
Q = {"id": QUESTION, "lane": "records", "theme": None, "question_text": "何を大切にしていますか？",
     "issued_on": "2026-11-21", "answer_text": None, "answered_at": None}
AUTH = {"Authorization": "Bearer verified"}


def material(*, records=(), prior=(), map_reference=None):
    return {"records": list(records), "prior": list(prior), "map": map_reference}


REFLECTION_PLAN = {"decision": "ask", "focus": "REASON", "source": "r1.thought",
                   "quote": "頼まれたことを先にした", "condition": "", "ask": "頼まれたことを先にした理由"}
REFLECTION_TEXT = {"question": "どんな理由からですか？"}
REFLECTION_READ = {"verdict": "accept", "focus": "REASON", "condition": "",
                   "premise_supported": True, "new_information": True}


@pytest.fixture
def consent_store(monkeypatch):
    # Stub only the server's receipt lookup. The real guard still checks
    # the verified user and pinned revision on every model request.
    store = SimpleNamespace(revisions={OWNER: 1}, reads=[])

    async def receipt(name, payload, *, timeout):
        assert name == "emlis_server_health_consent"
        uid = payload["p_user_id"]
        assert payload == {"p_user_id": uid} and uid in store.revisions
        store.reads.append(uid)
        return httpx.Response(200, json={"version": "test-only", "revision": store.revisions[uid], "granted": True})

    monkeypatch.setattr(consent_guard, "sb_post_rpc", receipt)
    return store


@contextmanager
def _consented_request(store, uid=OWNER):
    token = consent_guard.bind_owner(uid, "test-only", store.revisions[uid])
    try:
        yield
    finally:
        consent_guard.reset_owner(token)


def test_model_transport_uses_the_existing_authenticated_natural_request_contract(monkeypatch, consent_store):
    endpoint = "https://model.invalid/v1/chat/completions"
    model = "test-natural-4b"
    monkeypatch.setenv("EMLIS_NATURAL_REPLY_ENDPOINT", endpoint)
    monkeypatch.setenv("EMLIS_NATURAL_REPLY_MODEL", model)
    monkeypatch.setenv("EMLIS_NATURAL_REPLY_API_KEY", "unit-test-key")
    prepared = {"lane": "theme", "theme": "人間関係", "sources": {}}
    sent = []

    def capture(request):
        sent.append(request)
        post = json.loads(request.content)
        assert str(request.url) == endpoint and request.headers["Authorization"] == "Bearer unit-test-key"
        assert request.extensions["timeout"]["read"] == api._GENERATION_BUDGET_SECONDS
        assert request.extensions["timeout"]["connect"] == 5.0
        assert post["model"] == model and post["temperature"] == 0 and post["max_tokens"] == 2048
        assert post["stream"] is False and post["chat_template_kwargs"] == {"enable_thinking": False}
        assert [row["role"] for row in post["messages"]] == ["system", "user"]
        assert json.loads(post["messages"][1]["content"]) == prepared
        return httpx.Response(200, json={"model": model, "choices": [{"finish_reason": "stop", "message": {
            "role": "assistant", "content": '{"decision":"skip"}'}}]})

    real_client = httpx.AsyncClient
    transport = httpx.MockTransport(capture)
    monkeypatch.setattr(api.httpx, "AsyncClient", lambda **kwargs: real_client(transport=transport, **kwargs))
    with _consented_request(consent_store):
        assert asyncio.run(api._generate_candidate(PLAN_SYSTEM_MESSAGE, prepared)) == '{"decision":"skip"}'
    assert consent_store.reads == [OWNER]
    assert len(sent) == 1


def test_model_transport_accepts_queued_bridge_heartbeat_within_issuance_budget(monkeypatch, consent_store):
    monkeypatch.setenv("EMLIS_NATURAL_REPLY_ENDPOINT", "https://model.invalid/v1/chat/completions")
    monkeypatch.setenv("EMLIS_NATURAL_REPLY_MODEL", "test-natural-4b")
    monkeypatch.setenv("EMLIS_NATURAL_REPLY_API_KEY", "unit-test-key")
    budget = api._GENERATION_BUDGET_SECONDS
    real_timeout = asyncio.timeout
    timeouts = []
    real_client = httpx.AsyncClient

    def record_timeout(seconds):
        timeouts.append(seconds)
        return real_timeout(seconds)

    class QueuedBridgeResponse(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b" "
            await asyncio.sleep(0)
            yield json.dumps({"model": "test-natural-4b", "choices": [{"finish_reason": "stop",
                "message": {"role": "assistant", "content": '{"decision":"skip"}'}}]}).encode()

    def respond(request):
        assert request.extensions["timeout"]["read"] == budget
        return httpx.Response(200, stream=QueuedBridgeResponse())

    monkeypatch.setattr(api.asyncio, "timeout", record_timeout)
    monkeypatch.setattr(api.httpx, "AsyncClient",
                        lambda **kwargs: real_client(transport=httpx.MockTransport(respond), **kwargs))
    with _consented_request(consent_store):
        assert asyncio.run(api._generate_candidate(PLAN_SYSTEM_MESSAGE, {"lane": "records"})) == '{"decision":"skip"}'
    assert consent_store.reads == [OWNER]
    assert timeouts == [budget]


def test_model_transport_forwards_each_issuance_remaining_deadline(monkeypatch, consent_store):
    monkeypatch.setenv("EMLIS_NATURAL_REPLY_ENDPOINT", "https://model.invalid/v1/chat/completions")
    monkeypatch.setenv("EMLIS_NATURAL_REPLY_MODEL", "test-natural-4b")
    monkeypatch.setenv("EMLIS_NATURAL_REPLY_API_KEY", "unit-test-key")
    budgets = {"short": [], "long": []}
    real_client = httpx.AsyncClient

    async def capture(request):
        payload = json.loads(request.content)
        case = json.loads(payload["messages"][1]["content"])["case"]
        provider_deadline = payload["deadline_seconds"]
        assert provider_deadline < request.extensions["timeout"]["read"]
        budgets[case].append(provider_deadline)
        await asyncio.sleep(0)
        return httpx.Response(200, json={"model": "test-natural-4b", "choices": [{"finish_reason": "stop", "message": {
            "role": "assistant", "content": '{"decision":"skip"}'}}]})

    async def generate_question(prepared, sources, *, material, generate):
        await generate(PLAN_SYSTEM_MESSAGE, material)
        await asyncio.sleep(0.01)
        await generate(PLAN_SYSTEM_MESSAGE, material)
        return api.QuestionRun(None, "no_merit")

    monkeypatch.setattr(api.httpx, "AsyncClient",
                        lambda **kwargs: real_client(transport=httpx.MockTransport(capture), **kwargs))
    monkeypatch.setattr(api, "generate_question", generate_question)

    async def exercise():
        now = asyncio.get_running_loop().time()
        command = api.QuestionCommand(lane="records")
        long_owner = "00000000-0000-0000-0000-000000000002"
        expired_owner = "00000000-0000-0000-0000-000000000003"
        consent_store.revisions.update({long_owner: 3, expired_owner: 5})

        async def issue(uid, case, deadline):
            with _consented_request(consent_store, uid):
                return await api._issue_candidate(uid, command, {"case": case}, {}, (), deadline)

        await asyncio.gather(
            issue(OWNER, "short", now + 12),
            issue(long_owner, "long", now + 30),
        )
        with pytest.raises(HTTPException) as result:
            await issue(expired_owner, "short", now)
        assert result.value.status_code == 503
        assert api._ISSUANCE_DEADLINE.get() is None
        assert sorted(consent_store.reads) == sorted([OWNER, long_owner] * 2)

    asyncio.run(exercise())
    assert 0 < budgets["short"][1] < budgets["short"][0] <= 11
    assert 12 < budgets["long"][1] < budgets["long"][0] <= 29
    assert all(len(stages) == 2 for stages in budgets.values())


@pytest.fixture
def api_harness(monkeypatch):
    calls = []
    state = {"day": "2026-11-21", "can_use_theme": True, "records": None, "theme": None,
             "record_available_today": True, "theme_available_today": False, "history": []}

    async def resolve(token):
        assert token == "verified"
        return OWNER

    answers = {PLAN_SYSTEM_MESSAGE: REFLECTION_PLAN, WRITE_SYSTEM_MESSAGE: REFLECTION_TEXT,
               RECORD_REASON_READ_SYSTEM_MESSAGE: REFLECTION_READ}
    input_material = {"value": material(records=[RECORD]), "guard": "source-guard",
                      "theme_value": {"questions": []}, "theme_guard": "theme-guard"}

    async def storage_rpc(name, payload, *, timeout):
        assert payload["p_user_id"] == OWNER
        calls.append((name, payload))
        if not state["can_use_theme"] and name in {
            "deep_insight_question_by_id", "deep_insight_answer_and_refresh", "deep_insight_history_page",
            "deep_insight_theme_notification_write",
        }:
            return httpx.Response(403, json={"code": "42501", "message": api.PAID_PLAN_REQUIRED})
        if name == "deep_insight_state":
            return httpx.Response(200, json=state)
        if name == "deep_insight_history_page":
            return httpx.Response(200, json={"items": [Q], "can_use_records": False, "next_position": None})
        if name == "deep_insight_question_by_id":
            if payload["p_question_id"] == QUESTION:
                return httpx.Response(200, json=Q)
            return httpx.Response(404, json={"code": "P0002", "message": "deep_insight_question_unavailable"})
        if name == "deep_insight_candidate_context":
            return httpx.Response(200, json={"material": input_material["value"], "guard": input_material["guard"]})
        if name == "deep_insight_theme_candidate_context":
            assert set(payload) == {"p_user_id", "p_theme"}
            return httpx.Response(200, json={"material": input_material["theme_value"],
                                             "guard": input_material["theme_guard"]})
        if name == "deep_insight_issue_grounded":
            return httpx.Response(200, json={"status": "issued", "question": {**Q, "question_text": payload["p_question_text"]}})
        if name == "deep_insight_answer_and_refresh":
            return httpx.Response(200, json={"inserted": True, "question": {
                **Q, "answer_text": payload["p_answer_text"], "answered_at": "2026-11-21T10:00:00Z"}})
        if name == "deep_insight_theme_notification_write":
            state["theme_notification_enabled"] = payload["p_enabled"]
            return httpx.Response(200, json={"enabled": payload["p_enabled"]})
        raise AssertionError(name)

    async def generate(system, payload):
        calls.append(("4B", system, payload))
        return json.dumps(answers[system], ensure_ascii=False)

    async def acquire(*, lock_key, ttl_seconds):
        return SimpleNamespace(acquired=True, lock_key=lock_key, owner_id="test-lease")

    async def release(*, lock_key, owner_id):
        assert owner_id == "test-lease"

    monkeypatch.setattr(api, "_resolve_user_id_from_token", resolve)
    monkeypatch.setattr(api, "sb_post_rpc", storage_rpc)
    monkeypatch.setattr(api, "_generate_candidate", generate)
    monkeypatch.setattr(api, "try_acquire_lock", acquire)
    monkeypatch.setattr(api, "release_lock", release)
    monkeypatch.setattr(analysis_cumulative_service, "_map_refresh_queue_enabled", lambda: True)
    app = FastAPI()
    api.register_deep_insight_routes(app)
    return TestClient(app), state, calls, answers, input_material


def test_paid_state_and_existing_record_reread_never_generate(api_harness):
    client, state, calls, _, _ = api_harness
    assert client.get("/deep-insight").status_code == 401
    response = client.get("/deep-insight", headers=AUTH)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert "day" not in response.json()
    state["records"] = Q
    assert client.post("/deep-insight/questions", headers=AUTH, json={"lane": "records"}).json() == {
        "status": "existing", "question": Q, "theme_next_available_at": None}
    assert [name for name, _ in calls] == ["deep_insight_state"] * 2


def test_existing_relationship_feedback_keeps_the_same_id_and_corrected_wording(api_harness, monkeypatch):
    client, state, calls, _, _ = api_harness
    original = "人に改善してほしいことを伝えるとき、口頭で伝える言葉を変えてもよいと考える具体的な状況はどのようなものですか？"
    corrected = "人に改善してほしいことを口頭で伝えるとき、何をきっかけに言い方を変えようと思いますか？"
    for key, value in {"lane": "theme", "theme": "人間関係", "question_text": original}.items():
        monkeypatch.setitem(Q, key, value)
    state["theme"] = Q
    state["theme_next_available_at"] = "2026-11-22T10:00:00Z"

    current = client.get("/deep-insight", headers=AUTH).json()
    assert current["theme"] == {**Q, "question_text": corrected}
    existing = client.post("/deep-insight/questions", headers=AUTH, json={"lane": "theme", "theme": "人間関係"}).json()
    assert existing == {"status": "existing", "question": current["theme"],
                        "theme_next_available_at": state["theme_next_available_at"]}
    detail = client.get(f"/deep-insight/questions/{QUESTION}", headers=AUTH).json()
    assert detail == current["theme"]

    answer = "責めているように聞こえたと分かったとき。"
    saved = client.post("/deep-insight/answers", headers=AUTH, json={"question_id": QUESTION, "answer_text": answer}).json()
    assert saved["question"] == {**detail, "answer_text": answer, "answered_at": "2026-11-21T10:00:00Z"}
    assert Q["question_text"] == original
    assert all(name != "4B" for name, *_ in calls)


@pytest.mark.parametrize("theme,original,edited", [
    ("人間関係", "誰かとの約束を変更する必要が出たとき、相手に連絡するとき、まず何を伝えますか？",
     "誰かとの約束を変更する必要が出たとき、相手への連絡では、最初に何を伝えますか？"),
    ("自分の価値観", "確実な選択と自分が試したい選択の間で迷ったとき、どちらに進むかを決めるとき、何を重く見ますか？",
     "確実な選択と自分が試したい選択の間で迷ったとき、どちらを選ぶか、何が決め手になりますか？"),
    ("仕事・学び", "説明を聞いて分からない点が残ったとき、分からない箇所に気づいたら、その場でまず何をしますか？",
     "説明を聞いて分からない点が残ったとき、疑問を解くために、その場でまず何をしますか？"),
    ("日々の過ごし方", "スマートフォンを見る時間を見直すとき、その日のスマートフォン利用をどこで切り上げるか、何を目安にしますか？",
     "スマートフォンを見る時間を見直すとき、今日はもう見るのをやめようと決める目安は何ですか？"),
    ("これからのこと", "先の状況が読みづらい中で準備を始めるとき、今できる準備を先に進めるか、状況が見えるまで待つかは、何を目安に決めますか？",
     "先の状況が読みづらい中で準備を始めるとき、どの準備を先に進めるか、何を目安に決めますか？"),
    ("人間関係", "初めて会う二人を自分が引き合わせるとき、それぞれの人のことを、どこまで自分から紹介しますか？",
     "初めて会う二人を自分が引き合わせるとき、それぞれのことを、どこまで詳しく紹介しますか？"),
    ("自分の価値観", "自分の大切な予定が二つ重なったとき、どちらを選ぶか決める前に、日程をずらせるかどうかについて何を確かめますか？",
     "自分の大切な予定が二つ重なったとき、どちらかの予定を動かせそうか、まず何を確かめますか？"),
    ("仕事・学び", "学んだことを実際の作業に使ってみるとき、一度に、作業のどの範囲まで覚えた方法を使いますか？",
     "学んだことを実際の作業に使ってみるとき、覚えた方法を一度に試すなら、作業のどこまでにしますか？"),
    ("日々の過ごし方", "休みの日に用事と休息の両方を取り入れたいとき、両方に時間を取れそうにない日は、何を手がかりに用事と休息のどちらを優先しますか？",
     "休みの日に用事と休息の両方を取り入れたいとき、時間が足りない日は、用事と休息のどちらを優先するか、何が決め手になりますか？"),
    ("これからのこと", "先の予定を立てながら、何も入れない時間も残しておきたいとき、何も入れずに空けておく時間帯は、何を手がかりに選びますか？",
     "先の予定を立てながら、何も入れない時間も残しておきたいとき、どの時間帯を空けておくか、何を目安に決めますか？"),
    ("人間関係", "すでに会話が始まっている輪に加わるとき、輪に入ることにしたら、最初にどんなひと言をかけますか？",
     "すでに会話が始まっている輪に加わるとき、最初にどんなひと言をかけますか？"),
    ("自分の価値観", "自分の日記の一部を人に見せるか迷ったとき、読んでもらう相手は、何を基準に選びますか？",
     "自分の日記の一部を人に見せるか迷ったとき、もし見せるとしたら、読んでもらう相手は何を基準に選びますか？"),
    ("仕事・学び", "説明を聞いて分からない点が残ったとき、疑問がいくつかあるなら、どれから確かめるかを何で決めますか？",
     "説明を聞いて分からない点が残ったとき、疑問がいくつかあれば、最初に確かめるものは何を基準に選びますか？"),
    ("日々の過ごし方", "その日の予定が急に変わったとき、いったん組み直した予定の順番をもう一度入れ替えるのは、どんなときですか？",
     "その日の予定が急に変わったとき、予定を組み直したあと、どんなことがあれば、もう一度順番を変えますか？"),
    ("これからのこと", "長い目標の途中に小さな区切りを置くとき、いくつか候補を挙げたら、次にどこで区切るかは何を目安に決めますか？",
     "長い目標の途中に小さな区切りを置くとき、区切りになりそうなところがいくつかあれば、何を目安に一つ選びますか？"),
    ("仕事・学び", "いつもと違う日に出勤を頼まれたとき、引き受けるとしたら、何時間くらいまでなら無理がないですか？",
     "いつもと違う日に出勤を頼まれたとき、引き受けるなら、何時間くらいまで無理なく働けそうですか？"),
    ("日々の過ごし方", "翌朝に予定があり夜の過ごし方を考えるとき、朝の支度に使える時間を見積もるために、翌朝の予定の何を確かめますか？",
     "翌朝に予定があるとき、前の晩に何を確かめて、朝の支度に使える時間を見積もりますか？"),
    ("日々の過ごし方", "買い物の途中で買う予定のなかった物が気になったとき、買うとしたら、予算をいくらまで超えてもいいと思いますか？",
     "買い物の途中で買う予定のなかった物が気になったとき、買うとしたら、もともとの予算にいくらまでなら上乗せできそうですか？"),
    ("自分の価値観", "長く使った道具を直すか買い替えるか迷ったとき、修理にいくらまでなら払ってもいいと思いますか？",
     "長く使った道具を直すか買い替えるか迷ったとき、修理代はいくらまでなら出せそうですか？"),
    ("自分の価値観", "限られた予算を何に使うか決めるとき、どんなことがあれば、いったん決めたお金の配分を見直しますか？",
     "限られた予算を何に使うか決めるとき、何をきっかけに、使い道ごとの金額を見直しますか？"),
    ("人間関係", "人から頼み事を受けたとき、頼まれたことのうち、どこまでなら自分で引き受けられますか？",
     "人から頼み事を受けたとき、頼まれたことのうち、どこまでなら自分で引き受けられますか？"),
    ("人間関係", "人から頼み事を受けたとき、頼まれたことを引き受けるかどうかは、何を目安に決めますか？",
     "人から頼み事を受けたとき、引き受けるかどうかの決め手は何ですか？"),
    ("人間関係", "人から頼み事を受けたとき、返事をする前に、頼まれたことについて相手に何を確かめたいですか？",
     "人から頼み事を受けたとき、相手に何を確かめてから返事をしたいですか？"),
    ("人間関係", "人から頼み事を受けたとき、返事をする前に、必要としている助けについて、相手に何を聞きますか？",
     "人から頼み事を受けたとき、返事をする前に、必要としている助けについて、相手に何を聞きますか？"),
    # The original asked about duration. Preserve it when the new wording asks for a return date.
    ("人間関係", "知り合いから大切な物を貸してほしいと言われたとき、貸すとしたら、どれくらいの間なら手元になくても困りませんか？",
     "知り合いから大切な物を貸してほしいと言われたとき、貸すとしたら、どれくらいの間なら手元になくても困りませんか？"),
])
def test_history_clarifies_only_exact_theme_questions_without_changing_answers(
        api_harness, monkeypatch, theme, original, edited):
    client, state, calls, _, _ = api_harness
    row = {**Q, "lane": "theme", "theme": theme, "question_text": original,
           "answer_text": "その場で考えます。", "answered_at": "2026-11-21T10:00:00Z"}
    state.update(history=[row], history_next_position=None)
    for key, value in row.items():
        monkeypatch.setitem(Q, key, value)
    for text, expected in [(original, edited), ("以前のことです。" + original, "以前のことです。" + original)]:
        row["question_text"] = text
        monkeypatch.setitem(Q, "question_text", text)
        history = client.get("/deep-insight/history", headers=AUTH).json()
        assert history["items"] == [{**row, "question_text": expected}]
        assert client.get("/deep-insight", headers=AUTH).json()["history"] == history["items"]
        assert Q["question_text"] == row["question_text"] == text
    assert all(name != "4B" for name, *_ in calls)


def test_history_continues_the_initial_page_without_exposing_internal_positions(api_harness):
    client, state, calls, _, _ = api_harness
    assert client.get("/deep-insight/history").status_code == 401
    position = {"issued_on": Q["issued_on"], "issued_at": "2026-11-21T12:00:00.123456Z", "id": QUESTION}
    state.update(history=[Q], history_next_position=position)
    initial = client.get("/deep-insight", headers=AUTH)
    cursor = initial.json()["history_next_cursor"]
    assert initial.json()["history"] == [Q]
    assert "history_next_position" not in initial.json()
    page = client.get("/deep-insight/history", params={"cursor": cursor, "limit": 17}, headers=AUTH)
    assert page.status_code == 200 and page.headers["cache-control"] == "no-store"
    assert page.json() == {"items": [Q], "next_cursor": None}
    assert calls[-1] == ("deep_insight_history_page", {
        "p_user_id": OWNER, "p_limit": 17, "p_after_issued_on": position["issued_on"],
        "p_after_issued_at": position["issued_at"], "p_after_id": QUESTION,
    })
    assert client.get("/deep-insight/history", headers=AUTH).status_code == 200
    assert calls[-1] == ("deep_insight_history_page", {"p_user_id": OWNER, "p_limit": 30})


def test_history_rejects_bad_or_other_owner_cursor_and_rechecks_paid_plan(api_harness):
    client, state, calls, _, _ = api_harness
    position = api._HistoryPosition(issued_on="2026-11-21", issued_at="2026-11-21T12:00:00Z", id=QUESTION)
    cursor = api._history_cursor(OWNER, position)
    escaped = api._history_cursor("00000000-0000-0000-0000-000000000002", position)
    for token in ("nonjson", "bad+alphabet", escaped):
        response = client.get("/deep-insight/history", params={"cursor": token}, headers=AUTH)
        assert response.status_code == 422
    assert client.get("/deep-insight/history", params={"limit": 41}, headers=AUTH).status_code == 422
    assert not calls
    state["can_use_theme"] = False
    response = client.get("/deep-insight/history", params={"cursor": cursor}, headers=AUTH)
    assert response.status_code == 403
    assert response.json() == {"detail": api.PAID_PLAN_REQUIRED}
    assert calls[-1][0] == "deep_insight_history_page"


def test_read_by_notification_id_uses_verified_owner_without_history_or_generation(api_harness):
    client, state, calls, _, _ = api_harness
    path = f"/deep-insight/questions/{QUESTION}"
    assert not state["history"] and state["records"] is None
    assert client.get(path).status_code == 401
    response = client.get(path, headers=AUTH)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert response.json() == Q
    unknown = "00000000-0000-0000-0000-000000000102"
    assert client.get(f"/deep-insight/questions/{unknown}", headers=AUTH).status_code == 404
    assert calls == [
        ("deep_insight_question_by_id", {"p_user_id": OWNER, "p_question_id": question_id})
        for question_id in (QUESTION, unknown)
    ]


def test_plus_can_revisit_theme_during_cooldown_and_read_preexisting_records(api_harness):
    client, state, calls, _, _ = api_harness
    available_at = "2026-11-28T10:00:00Z"
    theme = {**Q, "lane": "theme", "theme": "人間関係"}
    state.update(can_use_theme=True, can_use_records=False, record_available_today=False,
                 theme=theme, theme_next_available_at=available_at)
    response = client.get("/deep-insight", headers=AUTH)
    assert response.json()["theme_next_available_at"] == available_at
    assert not response.json()["can_use_records"]
    response = client.post("/deep-insight/questions", headers=AUTH, json={"lane": "theme", "theme": "仕事・学び"})
    assert response.json() == {"status": "existing", "question": theme, "theme_next_available_at": available_at}
    assert client.post("/deep-insight/questions", headers=AUTH, json={"lane": "records"}).status_code == 403
    state["records"] = Q
    response = client.post("/deep-insight/questions", headers=AUTH, json={"lane": "records"})
    assert response.json()["question"] == Q
    assert [name for name, _ in calls] == ["deep_insight_state"] * 4


@pytest.mark.parametrize(("old_slot_busy", "available"), [(False, True), (True, True), (False, False)])
def test_plus_theme_uses_the_fresh_issue_day_when_midnight_passes_before_generation(
        api_harness, monkeypatch, old_slot_busy, available):
    from cocolon_meaning_experience_engine.deep_insight_question import _THEME_READ_SYSTEM_MESSAGE, _THEME_WRITE_SYSTEM_MESSAGE

    client, state, _, _, context = api_harness
    today, tomorrow = "2026-11-21", "2026-11-22"
    state.update(day=today, can_use_records=False, theme_available_today=True)
    theme = "これからのこと"
    storage, prepare = api.sb_post_rpc, api.prepare_question_material
    old_slot, new_slot = (api.build_lock_key(namespace="deep-insight", user_id=OWNER, report_type="theme",
        period_start=day, period_end="theme-slot") for day in (today, tomorrow))
    acquired, released, stages, writes = [], [], [], []

    async def acquire(*, lock_key, ttl_seconds):
        acquired.append(lock_key)
        if lock_key == old_slot:
            state.update(day=tomorrow, theme_available_today=available)
            context["theme_guard"] = "after-midnight-guard"
            return SimpleNamespace(acquired=not old_slot_busy, lock_key=lock_key, owner_id="test-lease")
        else:
            assert lock_key == new_slot and released == ([] if old_slot_busy else [old_slot])
        return SimpleNamespace(acquired=True, lock_key=lock_key, owner_id="test-lease")

    async def release(*, lock_key, owner_id):
        assert owner_id == "test-lease"
        released.append(lock_key)

    def prepare_theme(material, *, lane, theme, excluded_theme_keys=()):
        return prepare(material, lane=lane, theme=theme, excluded_theme_keys=excluded_theme_keys,
            choose_theme=lambda options: next(item for item in options if item[0] in ("change_habits", "change")))

    async def provider(system, payload):
        assert acquired == [old_slot, new_slot] and state['day'] == tomorrow
        if system.startswith(_THEME_WRITE_SYSTEM_MESSAGE):
            stages.append("write")
            return '{"question":"残したい習慣について、暮らしにどんな変化があれば、やり方を見直しますか？"}'
        assert system.startswith(_THEME_READ_SYSTEM_MESSAGE)
        stages.append("review")
        return '{"verdict":"accept"}'

    async def rpc(name, payload, *, timeout):
        if name == "deep_insight_issue_grounded":
            writes.append(payload)
            assert payload["p_day"] == tomorrow and payload["p_material_guard"] == "after-midnight-guard"
            question = {**Q, "lane": "theme", "theme": theme, "issued_on": tomorrow,
                        "question_text": payload["p_question_text"]}
            state.update(theme=question, theme_available_today=False)
            return httpx.Response(200, json={"status": "issued", "question": question})
        if name == "deep_insight_question_by_id":
            assert payload["p_question_id"] == QUESTION
            return httpx.Response(200, json=state["theme"])
        return await storage(name, payload, timeout=timeout)

    monkeypatch.setattr(api, "prepare_question_material", prepare_theme)
    monkeypatch.setattr(api, "_generate_candidate", provider)
    monkeypatch.setattr(api, "sb_post_rpc", rpc)
    monkeypatch.setattr(api, "try_acquire_lock", acquire)
    monkeypatch.setattr(api, "release_lock", release)

    response = client.post("/deep-insight/questions", headers=AUTH, json={"lane": "theme", "theme": theme})
    assert response.status_code == 200
    if not available:
        assert response.json()["status"] == "daily_limit"
        assert acquired == [old_slot] and not stages and not writes
        return
    assert response.json()["status"] == "issued"
    question = response.json()["question"]
    assert question["issued_on"] == tomorrow
    assert stages == ["write", "review"] and len(writes) == 1
    assert client.get(f"/deep-insight/questions/{question['id']}", headers=AUTH).json() == question


@pytest.mark.parametrize("change", [None, "theme_history", "other_theme_answer"])
def test_plus_theme_reuses_validated_question_when_midnight_passes_during_generation(api_harness, monkeypatch, change):
    from cocolon_meaning_experience_engine.deep_insight_question import _THEME_READ_SYSTEM_MESSAGE, _THEME_WRITE_SYSTEM_MESSAGE

    client, state, _, _, context = api_harness
    before, after = "2026-11-21", "2026-11-22"
    state.update(day=before, can_use_records=False, theme_available_today=True)
    theme = "これからのこと"
    body = "どれから取りかかるかを決める基準は何ですか？"
    storage, prepare = api.sb_post_rpc, api.prepare_question_material
    old_slot, new_slot = (api.build_lock_key(namespace="deep-insight", user_id=OWNER, report_type="theme",
        period_start=day, period_end="theme-slot") for day in (before, after))
    acquired, released, stages, writes = [], [], [], []

    async def acquire(*, lock_key, ttl_seconds):
        if lock_key == new_slot:
            assert released == [old_slot]
        acquired.append(lock_key)
        return SimpleNamespace(acquired=True, lock_key=lock_key, owner_id="test-lease")

    async def release(*, lock_key, owner_id):
        assert owner_id == "test-lease"
        released.append(lock_key)

    def prepare_theme(material, *, lane, theme, excluded_theme_keys=()):
        return prepare(material, lane=lane, theme=theme, excluded_theme_keys=excluded_theme_keys,
            choose_theme=lambda options: next(item for item in options if item[0] in ("several_goals", "priority")))

    async def provider(system, payload):
        assert acquired == [old_slot]
        if system.startswith(_THEME_WRITE_SYSTEM_MESSAGE):
            assert state["day"] == before
            stages.append("write")
            state["day"] = after
            return json.dumps({"question": body}, ensure_ascii=False)
        assert system.startswith(_THEME_READ_SYSTEM_MESSAGE)
        stages.append("review")
        return '{"verdict":"accept"}'

    async def get(path, *, params, timeout, read_retry_count):
        assert path == "/rest/v1/deep_insight_questions"
        assert params["theme"] == f"neq.{theme}" and params["answered_at"] == "not.is.null"
        older = "始めてみたいことがいくつかあるとき、どれから取りかかるか、何を基準に決めますか？"
        return httpx.Response(200, json=[{"question_text": older}] if change == "other_theme_answer" and writes else [])

    next_at = "2026-11-22T15:00:04Z"

    async def rpc(name, payload, *, timeout):
        if name == "deep_insight_issue_grounded":
            writes.append(payload)
            if payload["p_day"] != state["day"]:
                if change == "theme_history":
                    context["theme_guard"] = "updated-theme-history"
                return httpx.Response(200, json={"status": "no_question", "question": None})
            question = {**Q, "lane": "theme", "theme": theme, "issued_on": after,
                        "question_text": payload["p_question_text"]}
            state.update(theme=question, theme_available_today=False, theme_next_available_at=next_at)
            return httpx.Response(200, json={"status": "issued", "question": question, "theme_next_available_at": next_at})
        if name == "deep_insight_question_by_id":
            assert payload["p_question_id"] == QUESTION
            return httpx.Response(200, json=state["theme"])
        return await storage(name, payload, timeout=timeout)

    monkeypatch.setattr(api, "prepare_question_material", prepare_theme)
    monkeypatch.setattr(api, "_generate_candidate", provider)
    monkeypatch.setattr(api, "sb_get", get)
    monkeypatch.setattr(api, "sb_post_rpc", rpc)
    monkeypatch.setattr(api, "try_acquire_lock", acquire)
    monkeypatch.setattr(api, "release_lock", release)

    request = {"lane": "theme", "theme": theme}
    response = client.post("/deep-insight/questions", headers=AUTH, json=request)
    assert response.status_code == 200 and stages == ["write", "review"]
    if change is not None:
        assert response.json()["status"] == "no_question"
        assert [write["p_day"] for write in writes] == [before]
        return
    question = response.json()["question"]
    assert response.json()["status"] == "issued" and response.json()["theme_next_available_at"] == next_at
    assert question["issued_on"] == after and body in question["question_text"]
    assert writes == [writes[0], {**writes[0], "p_day": after}] and writes[0]["p_day"] == before
    assert acquired == [old_slot, new_slot]
    assert client.get(f"/deep-insight/questions/{question['id']}", headers=AUTH).json() == question
    assert client.post("/deep-insight/questions", headers=AUTH, json=request).json()["question"] == question


@pytest.mark.asyncio
async def test_plus_theme_reconciles_an_existing_question_when_an_earlier_candidate_is_withheld(api_harness, monkeypatch):
    sync_client, state, _, _, _ = api_harness
    before, after = "2026-11-21", "2026-11-22"
    available_at = "2026-11-22T15:00:04Z"
    state.update(day=before, can_use_records=False, theme_available_today=True)
    previous = {**Q, "id": "00000000-0000-0000-0000-000000000102", "lane": "theme", "theme": "人間関係", "issued_on": "2026-11-20",
                "answer_text": "まず相手の話を聞きます。", "answered_at": "2026-11-21T10:00:00Z"}
    state["history"] = [previous]
    old_request = {"lane": "theme", "theme": "仕事・学び"}
    new_request = {"lane": "theme", "theme": "人間関係"}
    question = {**Q, **new_request, "issued_on": after, "question_text": "初対面の人と話すとき、最初に何を話しますか？"}
    old_attempt_started, finish_old_attempt = asyncio.Event(), asyncio.Event()
    storage = api.sb_post_rpc
    acquired, writes, generated = [], [], []

    async def acquire(*, lock_key, ttl_seconds):
        acquired.append(lock_key)
        return SimpleNamespace(acquired=True, lock_key=lock_key, owner_id="test-lease")

    async def generate(prepared, *args, **kwargs):
        generated.append(prepared["theme"])
        if prepared["theme"] == old_request["theme"]:
            old_attempt_started.set()
            await finish_old_attempt.wait()
            return api.QuestionRun(None, "rejected", rejection_stage="writer")
        candidate = api.QuestionCandidate(question["question_text"], "question-key", "text-key", {})
        return api.QuestionRun(candidate, "selected")

    async def rpc(name, payload, *, timeout):
        if name == "deep_insight_issue_grounded":
            assert payload["p_user_id"] == OWNER and payload["p_day"] == after
            writes.append(payload["p_theme"])
            state.update(theme=question, theme_available_today=False, theme_next_available_at=available_at)
            return httpx.Response(200, json={"status": "issued", "question": question,
                                             "theme_next_available_at": available_at})
        if name == "deep_insight_question_by_id":
            assert payload == {"p_user_id": OWNER, "p_question_id": QUESTION}
            return httpx.Response(200, json=question)
        return await storage(name, payload, timeout=timeout)

    monkeypatch.setattr(api, "try_acquire_lock", acquire)
    monkeypatch.setattr(api, "generate_question", generate)
    monkeypatch.setattr(api, "sb_post_rpc", rpc)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(sync_client.app),
                                 base_url="http://testserver", headers=AUTH) as client:
        old_attempt = asyncio.create_task(client.post("/deep-insight/questions", json=old_request))
        try:
            await asyncio.wait_for(old_attempt_started.wait(), timeout=1)
            state["day"] = after
            issued = await client.post("/deep-insight/questions", json=new_request)
        finally:
            finish_old_attempt.set()
        old_response = await old_attempt
        reread = await client.get(f"/deep-insight/questions/{QUESTION}")
        current = await client.get("/deep-insight")

    assert issued.json() == {"status": "issued", "question": question, "theme_next_available_at": available_at}
    assert old_response.json() == {**issued.json(), "status": "existing"}
    assert reread.json() == current.json()["theme"] == question
    assert current.json()["history"] == [previous]
    assert current.json()["theme_available_today"] is False and current.json()["theme_next_available_at"] == available_at
    assert generated == [old_request["theme"], new_request["theme"]] and writes == [new_request["theme"]]
    assert len(set(acquired)) == 2


@pytest.mark.parametrize(("outcome", "status"), [("unavailable", 200), ("timeout", 200), ("unpaid", 403)])
def test_plus_theme_keeps_the_withheld_candidate_out_of_storage_if_confirmation_fails(api_harness, monkeypatch, outcome, status):
    client, state, calls, _, _ = api_harness
    state.update(can_use_records=False, theme_available_today=True)
    read_state = api._issue_state
    generated = False

    async def generate(*args, **kwargs):
        nonlocal generated
        generated = True
        state["can_use_theme"] = outcome != "unpaid"
        return api.QuestionRun(None, "rejected", rejection_stage="writer")

    async def read(owner, lane):
        if generated and outcome == "unavailable":
            raise HTTPException(503, "deep_insight_storage_unavailable")
        if generated and outcome == "timeout":
            raise TimeoutError
        return await read_state(owner, lane)

    monkeypatch.setattr(api, "generate_question", generate)
    monkeypatch.setattr(api, "_issue_state", read)
    response = client.post("/deep-insight/questions", headers=AUTH, json={"lane": "theme", "theme": "仕事・学び"})
    assert response.status_code == status
    assert response.json() == ({"detail": api.PAID_PLAN_REQUIRED} if outcome == "unpaid" else
                               {"status": "no_question", "question": None, "theme_next_available_at": None})
    assert generated and not any(name == "deep_insight_issue_grounded" for name, _ in calls)


@pytest.mark.parametrize(("match", "alternate_repeats"), [
    ("literal", False), ("literal", True),
    ("semantic", False), ("semantic", True), ("unconfirmed", False),
])
def test_plus_theme_tries_one_other_position_after_repeating_a_saved_question(
        api_harness, monkeypatch, match, alternate_repeats):
    from cocolon_meaning_experience_engine.deep_insight_question import (
        _THEME_COMPARE_EVIDENCE_SYSTEM_MESSAGE, _THEME_COMPARE_PAIR_SYSTEM_MESSAGE, _THEME_COMPARE_SYSTEM_MESSAGE,
        _THEME_READ_SYSTEM_MESSAGE, _THEME_WRITE_SYSTEM_MESSAGE, _theme_position_key,
    )

    client, state, calls, _, context = api_harness
    state.update(can_use_records=False, theme_available_today=True)
    theme = "日々の過ごし方"
    original = "用事の間に少しだけ空き時間ができたとき、ひと休みするか小さな用事を済ませるか、何が決め手になりますか？"
    alternate = "外出の予定が天気で変わりそうなとき、天気がどう変わると、出かける時刻をずらしますか？"
    prior = original if match == "literal" else (
        "予定と予定の間に少し時間が空いたら、休息と短い用事のどちらにするかを何で決めますか？"
    )
    prior_questions = [prior, alternate] if alternate_repeats else [prior]
    context["theme_value"]["questions"] = [
        {"question_key": f"legacy-{index}", "question_text": text}
        for index, text in enumerate(prior_questions)
    ]
    prepare = api.prepare_question_material
    saved_rpc = api.sb_post_rpc
    tried = []
    drafts = []

    def prepare_theme(material, *, lane, theme, excluded_theme_keys=()):
        plan = ("weather", "change") if excluded_theme_keys else ("between_tasks", "priority")
        def choose(options):
            return next(option for option in options if option[0] in plan)
        prepared, sources = prepare(material, lane=lane, theme=theme, choose_theme=choose,
                                    excluded_theme_keys=excluded_theme_keys)
        tried.append(prepared["question_key"])
        assert set(tried[:-1]) == set(excluded_theme_keys)
        return prepared, sources

    async def generate(system, payload):
        if system.startswith(_THEME_WRITE_SYSTEM_MESSAGE):
            question = (original, alternate)[len(drafts)]
            drafts.append(question)
            return json.dumps({"question": question.split("、", 1)[1]}, ensure_ascii=False)
        if system.startswith(_THEME_READ_SYSTEM_MESSAGE):
            assert payload["answer_kind"] == ("priority" if len(drafts) == 1 else "change")
            assert payload["body"] in drafts[-1]
            return '{"verdict":"accept"}'
        if system in (_THEME_COMPARE_PAIR_SYSTEM_MESSAGE, _THEME_COMPARE_EVIDENCE_SYSTEM_MESSAGE):
            assert payload == {"previous": prior, "question": original}
            if system == _THEME_COMPARE_PAIR_SYSTEM_MESSAGE:
                target = "短い空き時間を休息か用事のどちらに使うかの決め手"
                return json.dumps({"verdict": "repeat", "previous_answer": target, "question_answer": target},
                                  ensure_ascii=False)
            return '{"verdict":"repeat"}' if match == "semantic" else '{"verdict":"unknown"}'
        assert system == _THEME_COMPARE_SYSTEM_MESSAGE
        assert payload["question"] == drafts[-1]
        assert payload["history"] == [{"id": i, "question": text} for i, text in enumerate(prior_questions, 1)]
        if len(drafts) == 1:
            return '{"verdict":"repeat","id":1}'
        return '{"verdict":"distinct"}'

    async def rpc(name, payload, *, timeout):
        if name == "deep_insight_issue_grounded":
            calls.append((name, payload))
            question = {**Q, "lane": "theme", "theme": theme, "question_text": payload["p_question_text"]}
            state.update(theme=question, theme_available_today=False)
            return httpx.Response(200, json={"status": "issued", "question": question})
        if name == "deep_insight_question_by_id" and state["theme"]:
            assert payload["p_question_id"] == state["theme"]["id"]
            return httpx.Response(200, json=state["theme"])
        return await saved_rpc(name, payload, timeout=timeout)

    monkeypatch.setattr(api, "prepare_question_material", prepare_theme)
    monkeypatch.setattr(api, "_generate_candidate", generate)
    monkeypatch.setattr(api, "sb_post_rpc", rpc)
    response = client.post("/deep-insight/questions", headers=AUTH, json={"lane": "theme", "theme": theme})
    assert response.status_code == 200
    assert drafts == ([original] if match == "unconfirmed" else [original, alternate])
    expected_keys = [_theme_position_key(theme, "between_tasks", "priority"),
                     _theme_position_key(theme, "weather", "change")]
    assert tried == expected_keys[:len(drafts)]
    writes = [payload for name, payload in calls if name == "deep_insight_issue_grounded"]
    if alternate_repeats or match == "unconfirmed":
        assert response.json()["status"] == "no_question" and writes == []
    else:
        question = response.json()["question"]
        assert response.json()["status"] == "issued" and question["question_text"] == alternate
        assert client.get(f"/deep-insight/questions/{question['id']}", headers=AUTH).json() == question
        assert len(writes) == 1 and writes[0]["p_question_key"] == tried[1]
        assert writes[0]["p_material_guard"] == context["theme_guard"]


@pytest.mark.parametrize(("lookup", "second_saved"), [
    ("confirmed", True), ("confirmed", False), ("missing", False), ("unavailable", False),
])
def test_plus_theme_tries_one_other_position_after_older_question_blocks_the_write(
        api_harness, monkeypatch, lookup, second_saved):
    from cocolon_meaning_experience_engine.deep_insight_question import (
        _THEME_READ_SYSTEM_MESSAGE, _THEME_WRITE_SYSTEM_MESSAGE, _theme_position_key,
    )

    client, state, _, _, context = api_harness
    state.update(can_use_records=False, theme_available_today=True)
    theme = "日々の過ごし方"
    questions = (
        "用事の間に少しだけ空き時間ができたとき、ひと休みするか小さな用事を済ませるか、何が決め手になりますか？",
        "外出の予定が天気で変わりそうなとき、天気がどう変わると、出かける時刻をずらしますか？",
    )
    prepare = api.prepare_question_material
    saved_rpc = api.sb_post_rpc
    drafts, writes, confirmations = [], [], []
    tried_key = _theme_position_key(theme, "between_tasks", "priority")
    alternate_key = _theme_position_key(theme, "weather", "change")

    def prepare_theme(material, *, lane, theme, excluded_theme_keys=()):
        assert material == {"questions": []}
        if excluded_theme_keys:
            assert excluded_theme_keys == (tried_key,)
        plan = ("weather", "change") if excluded_theme_keys else ("between_tasks", "priority")
        def choose(options):
            return next(option for option in options if option[0] in plan)
        return prepare(material, lane=lane, theme=theme, choose_theme=choose,
                       excluded_theme_keys=excluded_theme_keys)

    async def generate(system, payload):
        if system.startswith(_THEME_WRITE_SYSTEM_MESSAGE):
            question = questions[len(drafts)]
            drafts.append(question)
            return json.dumps({"question": question.split("、", 1)[1]}, ensure_ascii=False)
        assert system.startswith(_THEME_READ_SYSTEM_MESSAGE)
        assert payload["body"] in drafts[-1]
        return '{"verdict":"accept"}'

    async def rpc(name, payload, *, timeout):
        if name != "deep_insight_issue_grounded":
            return await saved_rpc(name, payload, timeout=timeout)
        writes.append(payload)
        if len(writes) == 1 or not second_saved:
            return httpx.Response(200, json={"status": "no_question", "question": None})
        question = {**Q, "lane": "theme", "theme": theme, "question_text": payload["p_question_text"]}
        state.update(theme=question, theme_available_today=False)
        return httpx.Response(200, json={"status": "issued", "question": question})

    async def get(path, *, params, timeout, read_retry_count):
        assert path == "/rest/v1/deep_insight_questions" and read_retry_count == 0
        assert timeout == api._STORAGE_RPC_SECONDS
        if params["select"] == "question_text":
            assert params["user_id"] == f"eq.{OWNER}" and params["answered_at"] == "not.is.null"
            assert not writes
            return httpx.Response(200, json=[])
        assert params == {"select": "id", "user_id": f"eq.{OWNER}",
                          "text_key": f"eq.{writes[0]['p_text_key']}", "limit": "1"}
        confirmations.append(params)
        if lookup == "unavailable":
            return httpx.Response(503)
        return httpx.Response(200, json=[{"id": QUESTION}] if lookup == "confirmed" else [])

    monkeypatch.setattr(api, "prepare_question_material", prepare_theme)
    monkeypatch.setattr(api, "_generate_candidate", generate)
    monkeypatch.setattr(api, "sb_post_rpc", rpc)
    monkeypatch.setattr(api, "sb_get", get, raising=False)

    response = client.post("/deep-insight/questions", headers=AUTH, json={"lane": "theme", "theme": theme})
    assert response.status_code == 200 and len(confirmations) == 1
    assert [row["p_question_key"] for row in writes] == ([tried_key, alternate_key] if lookup == "confirmed" else [tried_key])
    assert [row["p_question_text"] for row in writes] == drafts
    assert all(row["p_theme"] == theme and row["p_material_guard"] == context["theme_guard"] for row in writes)
    if second_saved:
        assert response.json()["status"] == "issued"
        assert response.json()["question"]["question_text"] == questions[1]
    else:
        assert response.json()["status"] == "no_question" and response.json()["question"] is None


@pytest.mark.parametrize(("history", "write_collision"), [
    ("answered", False), ("answered", True), ("quoted", False), ("changed_condition", False),
    ("unanswered", False), ("unavailable", False),
])
def test_plus_theme_reuses_another_position_after_an_answered_degree_alias_in_another_theme(
        api_harness, monkeypatch, history, write_collision):
    from cocolon_meaning_experience_engine.deep_insight_question import (
        _normal, _text_key, _THEME_READ_SYSTEM_MESSAGE, _THEME_WRITE_SYSTEM_MESSAGE,
    )

    client, state, _, _, _ = api_harness
    state.update(can_use_records=False, theme_available_today=True)
    theme = "これからのこと"
    first_body = "ほかの予定と両立するには、どのくらいの時間まで使えそうですか？"
    second_body = "取りかかる順番を決める基準は何ですか？"
    prepare = api.prepare_question_material
    saved_rpc = api.sb_post_rpc
    drafts, writes, lookups = [], [], []
    first_display = None

    def prepare_theme(material, *, lane, theme, excluded_theme_keys=()):
        assert material == {"questions": []}
        choice = ("several_goals", "priority") if excluded_theme_keys else ("time_budget", "boundary")
        def choose(options):
            return next(option for option in options if option[0] in choice)
        return prepare(material, lane=lane, theme=theme, choose_theme=choose,
                       excluded_theme_keys=excluded_theme_keys)

    async def generate(system, payload):
        nonlocal first_display
        if system.startswith(_THEME_WRITE_SYSTEM_MESSAGE):
            body = (first_body, second_body)[len(drafts)]
            drafts.append(body)
            return json.dumps({"question": body}, ensure_ascii=False)
        assert system.startswith(_THEME_READ_SYSTEM_MESSAGE)
        if len(drafts) == 1:
            first_display = f"{payload['scene']}、{payload['body']}"
        return '{"verdict":"accept"}'

    async def get(path, *, params, timeout, read_retry_count):
        assert path == "/rest/v1/deep_insight_questions" and read_retry_count == 0
        expected_aliases = [_text_key(_normal(first_display.replace("どのくらい", alias)))
                            for alias in ("どれくらい", "どの程度")]
        assert params == {"select": "question_text", "user_id": f"eq.{OWNER}", "lane": "eq.theme",
                          "theme": f"neq.{theme}", "answered_at": "not.is.null",
                          "text_key": "in.(" + ",".join(expected_aliases) + ")", "limit": "2"}
        assert writes == [] and timeout == api._STORAGE_RPC_SECONDS
        lookups.append(params)
        if history == "unavailable":
            return httpx.Response(503)
        if history == "unanswered":
            return httpx.Response(200, json=[])
        older = first_display.replace("どのくらい", "「どの程度」" if history == "quoted" else "どの程度")
        if history == "changed_condition":
            older = older.replace("ほかの予定と両立するには", "ほかの予定を動かせるなら")
        return httpx.Response(200, json=[{"question_text": older}])

    async def rpc(name, payload, *, timeout):
        if name != "deep_insight_issue_grounded":
            return await saved_rpc(name, payload, timeout=timeout)
        writes.append(payload)
        if write_collision:
            return httpx.Response(200, json={"status": "no_question", "question": None})
        question = {**Q, "lane": "theme", "theme": theme, "question_text": payload["p_question_text"]}
        state.update(theme=question, theme_available_today=False)
        return httpx.Response(200, json={"status": "issued", "question": question})

    monkeypatch.setattr(api, "prepare_question_material", prepare_theme)
    monkeypatch.setattr(api, "_generate_candidate", generate)
    monkeypatch.setattr(api, "sb_post_rpc", rpc)
    monkeypatch.setattr(api, "sb_get", get)

    response = client.post("/deep-insight/questions", headers=AUTH, json={"lane": "theme", "theme": theme})
    expected = second_body if history == "answered" else first_body
    assert response.status_code == 200
    assert len(writes) == 1 and writes[0]["p_question_text"].endswith(expected)
    assert len(lookups) == 1 and drafts == ([first_body, second_body] if history == "answered" else [first_body])
    if write_collision:
        assert response.json()["status"] == "no_question"
    else:
        assert response.json()["status"] == "issued" and response.json()["question"]["question_text"].endswith(expected)


@pytest.mark.parametrize(("older_ending", "different_condition", "expected_repeat"), [
    ("何を決め手にしますか？", False, True),
    ("何を基準に決めますか？", False, True),
    ("何を基準にしますか？", False, True),
    ("何を目安に決めますか？", False, True),
    ("何を目安にしますか？", False, True),
    ("決め手は何ですか？", False, True),
    ("何を決め手にしますか？", True, False),
    ("何を基準にしますか？", True, False),
    ("何を目安にしますか？", True, False),
    ("「何を目安にしますか？」", False, False),
    ("「何を決め手にしますか？」", False, False),
])
def test_plus_theme_avoids_reasking_the_same_choice_with_a_new_criterion_ending(
        api_harness, monkeypatch, older_ending, different_condition, expected_repeat):
    from cocolon_meaning_experience_engine.deep_insight_question import (
        _normal, _text_key, _theme_position_key, _THEME_READ_SYSTEM_MESSAGE, _THEME_WRITE_SYSTEM_MESSAGE,
    )

    client, state, _, _, context = api_harness
    state.update(can_use_records=False, theme_available_today=True)
    theme = "人間関係"
    first_key = _theme_position_key(theme, "contact_channel", "priority")
    original = "何が決め手になりますか？"
    alternate = "人にしかできない作業で誰かに助けを求めるかどうかを決める際、どんなことを手がかりにしますか？"
    answer_text = ("資料の専門用語を自分では確認できないときは、詳しい人に相談します。" if expected_repeat
                   else "受け取り方が分かれそうな話なら、直接伝えます。")
    prepare = api.prepare_question_material
    storage = api.sb_post_rpc
    drafts, writes, lookups = [], [], []

    def prepare_theme(material, *, lane, theme, excluded_theme_keys=()):
        assert material == {"questions": []}
        if excluded_theme_keys:
            assert excluded_theme_keys == (first_key,)
        position = ("asking_help" if excluded_theme_keys else "contact_channel", "priority")
        return prepare(material, lane=lane, theme=theme, excluded_theme_keys=excluded_theme_keys,
            choose_theme=lambda options: next(option for option in options if option[0] in position))

    async def generate(system, payload):
        if system.startswith(_THEME_WRITE_SYSTEM_MESSAGE):
            body = (original, alternate)[len(drafts)]
            drafts.append(body)
            return json.dumps({"question": body}, ensure_ascii=False)
        assert system.startswith(_THEME_READ_SYSTEM_MESSAGE)
        return '{"verdict":"accept"}'

    async def get(path, *, params, timeout, read_retry_count):
        scene = "大切な話をメッセージにするか直接伝えるか迷ったとき、"
        stored_scene = scene if not different_condition else "その日のうちに返事が必要なとき、" + scene
        baseline_hashes = {_text_key(_normal(scene + ending)) for ending in (
            "何を決め手にしますか？", "何を基準に決めますか？", "何を目安に決めますか？", "決め手は何ですか？",
        )}
        assert path == "/rest/v1/deep_insight_questions" and writes == []
        assert timeout == api._STORAGE_RPC_SECONDS and read_retry_count == 0
        query_keys = params["text_key"]
        assert query_keys.startswith("in.(") and query_keys.endswith(")")
        hashes = set(query_keys.removeprefix("in.(").removesuffix(")").split(","))
        assert baseline_hashes <= hashes
        assert params == {"select": "question_text", "user_id": f"eq.{OWNER}", "lane": "eq.theme",
                          "theme": f"neq.{theme}", "answered_at": "not.is.null",
                          "text_key": query_keys, "limit": str(len(hashes))}
        lookups.append(params)
        older = stored_scene + older_ending
        rows = [{"question_text": older}] if _text_key(_normal(older)) in hashes else []
        return httpx.Response(200, json=rows)

    async def rpc(name, payload, *, timeout):
        if name == "deep_insight_issue_grounded":
            writes.append(payload)
            question = {**Q, "lane": "theme", "theme": theme, "question_text": payload["p_question_text"]}
            state.update(theme=question, theme_available_today=False)
            return httpx.Response(200, json={"status": "issued", "question": question})
        if name == "deep_insight_answer_and_refresh":
            assert payload == {"p_user_id": OWNER, "p_question_id": QUESTION,
                               "p_answer_text": answer_text, "p_enqueue_map": True}
            question = {**state["theme"], "answer_text": payload["p_answer_text"], "answered_at": "2026-11-21T10:00:00Z"}
            state.update(theme=question)
            return httpx.Response(200, json={"inserted": True, "question": question})
        if name == "deep_insight_question_by_id":
            assert payload["p_question_id"] == QUESTION
            return httpx.Response(200, json=state["theme"])
        return await storage(name, payload, timeout=timeout)

    monkeypatch.setattr(api, "prepare_question_material", prepare_theme)
    monkeypatch.setattr(api, "_generate_candidate", generate)
    monkeypatch.setattr(api, "sb_post_rpc", rpc)
    monkeypatch.setattr(api, "sb_get", get)

    response = client.post("/deep-insight/questions", headers=AUTH, json={"lane": "theme", "theme": theme})
    assert response.status_code == 200 and response.json()["status"] == "issued"
    shown = response.json()["question"]
    assert shown["question_text"].endswith(alternate if expected_repeat else original)
    assert len(lookups) == len(writes) == 1
    assert writes[0]["p_material_guard"] == context["theme_guard"]
    assert drafts == ([original, alternate] if expected_repeat else [original])
    answered = client.post("/deep-insight/answers", headers=AUTH, json={
        "question_id": shown["id"], "answer_text": answer_text,
    })
    assert answered.status_code == 200
    same_question = client.get(f"/deep-insight/questions/{shown['id']}", headers=AUTH)
    assert same_question.json() == answered.json()["question"]
    assert same_question.json()["question_text"] == shown["question_text"]


@pytest.mark.parametrize("history", ["same-choice", "rephrased-choice", "different-condition", "different-choice-count", "quoted"])
@pytest.mark.parametrize("theme,scene,scene_text,choice,other_wording,other_count,prior_ending,other_scene,other_angle,alternate_body", [
    ("これからのこと", "several_goals", "始めてみたいことがいくつかあるとき",
     "どれから取りかかるか", "どれから始めるか", "どちらを先にするか", "何を基準に決めますか", "change_habits", "change",
     "残したい習慣について、暮らしにどんな変化があれば、やり方を見直しますか？"),
    ("仕事・学び", "scope", "進めている課題に新しい依頼や情報が加わったとき",
     "進めていた作業と追加で必要になった対応のどちらを先にするか",
     "進めていた作業と追加で必要になった対応のどちらから取りかかるか",
     "進めていた作業と追加で必要になった対応のどれから取りかかるか",
     "何を目安に決めますか", "feedback", "cue",
     "どこを直すか決める前に、相手の指摘のどんな点を確かめますか？"),
], ids=["several-goals", "work-scope"])
def test_plus_theme_uses_a_new_question_after_an_answered_start_order_paraphrase(
        api_harness, monkeypatch, history, theme, scene, scene_text, choice, other_wording, other_count, prior_ending,
        other_scene, other_angle, alternate_body):
    from cocolon_meaning_experience_engine.deep_insight_question import (
        _normal, _text_key, _THEME_READ_SYSTEM_MESSAGE, _THEME_WRITE_SYSTEM_MESSAGE, _theme_position_key,
    )

    client, state, _, _, _ = api_harness
    next_at = "2026-11-22T07:00:00Z"
    state.update(can_use_records=False, theme_available_today=False, theme_next_available_at=next_at)
    earlier_choice = {"rephrased-choice": other_wording, "different-choice-count": other_count}.get(history, choice)
    earlier = f"{scene_text}、{earlier_choice}、{prior_ending}？"
    actual_body = f"{choice}を決める基準は何ですか？"
    answer = "あとで戻せるものから先に確認します。"
    prepare, storage = api.prepare_question_material, api.sb_post_rpc
    first_key = _theme_position_key(theme, scene, "priority")
    drafts, writes = [], []

    def prepare_theme(material, *, lane, theme, excluded_theme_keys=()):
        assert material == {"questions": []}
        if excluded_theme_keys:
            assert excluded_theme_keys == (first_key,)
        position = (other_scene, other_angle) if excluded_theme_keys else (scene, "priority")
        return prepare(material, lane=lane, theme=theme, excluded_theme_keys=excluded_theme_keys,
            choose_theme=lambda options: next(option for option in options if option[0] in position))

    async def generate(system, payload):
        if system.startswith(_THEME_WRITE_SYSTEM_MESSAGE):
            body = (actual_body, alternate_body)[len(drafts)]
            drafts.append(body)
            return json.dumps({"question": body}, ensure_ascii=False)
        assert system.startswith(_THEME_READ_SYSTEM_MESSAGE)
        return '{"verdict":"accept"}'

    async def get(path, *, params, timeout, read_retry_count):
        assert path == "/rest/v1/deep_insight_questions" and read_retry_count == 0
        assert params["user_id"] == f"eq.{OWNER}" and params["answered_at"] == "not.is.null" and params["theme"] == f"neq.{theme}"
        older = earlier
        if history == "different-condition":
            older = "期限が迫っていて、" + older
        elif history == "quoted":
            older = older.replace(prior_ending, f"「{prior_ending}」")
        keys = params["text_key"].removeprefix("in.(").removesuffix(")").split(",")
        assert not writes
        return httpx.Response(200, json=[{"question_text": older}] if _text_key(_normal(older)) in keys else [])

    async def rpc(name, payload, *, timeout):
        if name == "deep_insight_issue_grounded":
            writes.append(payload)
            assert payload["p_day"] == "2026-11-22"
            question = {**Q, "lane": "theme", "theme": theme, "question_text": payload["p_question_text"],
                        "issued_on": payload["p_day"]}
            state.update(theme=question, theme_available_today=False)
            return httpx.Response(200, json={"status": "issued", "question": question})
        if name == "deep_insight_answer_and_refresh":
            assert payload["p_answer_text"] == answer and payload["p_enqueue_map"] is True
            question = {**state["theme"], "answer_text": answer, "answered_at": "2026-11-22T07:01:00Z"}
            state.update(theme=question)
            return httpx.Response(200, json={"inserted": True, "question": question})
        if name == "deep_insight_question_by_id":
            assert payload["p_question_id"] == QUESTION
            return httpx.Response(200, json=state["theme"])
        return await storage(name, payload, timeout=timeout)

    monkeypatch.setattr(api, "prepare_question_material", prepare_theme)
    monkeypatch.setattr(api, "_generate_candidate", generate)
    monkeypatch.setattr(api, "sb_post_rpc", rpc)
    monkeypatch.setattr(api, "sb_get", get)

    held = client.post("/deep-insight/questions", headers=AUTH, json={"lane": "theme", "theme": theme})
    assert held.status_code == 200 and held.json()["status"] == "daily_limit"
    assert held.json()["theme_next_available_at"].replace("+00:00", "Z") == next_at
    assert drafts == writes == []
    state.update(day="2026-11-22", theme_available_today=True, theme_next_available_at=None)
    reply = client.post("/deep-insight/questions", headers=AUTH, json={"lane": "theme", "theme": theme})
    assert reply.status_code == 200 and reply.json()["status"] == "issued"
    question = reply.json()["question"]
    repeated = history in ("same-choice", "rephrased-choice")
    assert question["question_text"].endswith(alternate_body if repeated else actual_body)
    assert len(writes) == 1
    saved = client.post("/deep-insight/answers", headers=AUTH, json={"question_id": question["id"], "answer_text": answer})
    assert saved.status_code == 200
    read = client.get(f"/deep-insight/questions/{question['id']}", headers=AUTH)
    assert read.json() == saved.json()["question"]
    assert read.json()["question_text"] == question["question_text"]


def test_theme_notification_is_explicit_private_opt_in(api_harness):
    client, _, calls, _, _ = api_harness
    path = "/deep-insight/theme-notification"
    assert not client.get("/deep-insight", headers=AUTH).json()["theme_notification_enabled"]
    assert client.patch(path, json={"enabled": True}).status_code == 401
    assert client.patch(path, headers=AUTH, json={"enabled": "true"}).status_code == 422
    assert client.patch(path, headers=AUTH, json={"enabled": True, "user_id": OWNER}).status_code == 422
    response = client.patch(path, headers=AUTH, json={"enabled": True})
    assert response.json() == {"enabled": True} and response.headers["cache-control"] == "no-store"
    assert calls[-1] == ("deep_insight_theme_notification_write", {"p_user_id": OWNER, "p_enabled": True})
    assert client.get("/deep-insight", headers=AUTH).json()["theme_notification_enabled"]
    assert client.patch(path, headers=AUTH, json={"enabled": False}).json() == {"enabled": False}


@pytest.mark.usefixtures("consent_store")
def test_profile_registers_deep_insight_capability_only_with_the_current_token(monkeypatch, caplog):
    from unittest.mock import AsyncMock

    import api_account_lifecycle as lifecycle

    async def patch_profile(path, **kwargs):
        assert path == "/rest/v1/profiles"
        assert kwargs["params"] == {"id": f"eq.{OWNER}"}
        return httpx.Response(200, json=[kwargs["json"]])

    patch = AsyncMock(side_effect=patch_profile)
    monkeypatch.setattr(lifecycle, "_require_user_id", AsyncMock(return_value=OWNER))
    monkeypatch.setattr(lifecycle, "_fetch_profile_me", AsyncMock(return_value={"display_name": "架空"}))
    monkeypatch.setattr(lifecycle, "sb_patch", patch)
    app = FastAPI()
    lifecycle.register_account_lifecycle_routes(app)
    client = TestClient(app)
    path = "/account/profile/me"

    response = client.patch(path, headers=AUTH,
        json={"push_token": "  new-device  ", "push_deep_insight_supported": True})
    assert response.status_code == 200
    assert "push_deep_insight_token_sha256" not in response.json()
    assert patch.await_args.kwargs["json"] == {
        "push_token": "new-device", "push_deep_insight_token_sha256": sha256(b"new-device").hexdigest(),
    }

    assert client.patch(path, headers=AUTH, json={"push_enabled": False}).status_code == 200
    assert patch.await_args.kwargs["json"] == {"push_enabled": False}
    assert client.patch(path, headers=AUTH, json={"push_token": "old-device"}).status_code == 200
    assert patch.await_args.kwargs["json"] == {"push_token": "old-device", "push_deep_insight_token_sha256": None}
    assert client.patch(path, headers=AUTH,
        json={"push_token": None, "push_deep_insight_supported": True}).status_code == 200
    assert patch.await_args.kwargs["json"] == {"push_token": None, "push_deep_insight_token_sha256": None}

    diagnostic = "backend error echoed a private synthetic token"
    patch.side_effect = None
    patch.return_value = httpx.Response(400, json={"message": diagnostic})
    response = client.patch(path, headers=AUTH,
        json={"push_token": "private-synthetic-token", "push_deep_insight_supported": True})
    assert response.status_code == 502
    assert diagnostic not in response.text and diagnostic not in caplog.text


@pytest.mark.asyncio
@pytest.mark.usefixtures("consent_store")
@pytest.mark.parametrize("lane,body", [
    ("record", "「わたしを知る問い」に新しいふりかえりの問いが届きました"),
    ("theme", "「わたしを知る問い」で新しいテーマの問いを受け取れます"),
])
async def test_question_notification_delivery_claim_and_owner(monkeypatch, lane, body):
    from unittest.mock import AsyncMock

    import astor_worker as worker

    event = f"deep_insight_{lane}_ready"
    data = dict(type=event, target="deep_insight", user_id=OWNER, question_id=QUESTION)
    payload = dict(recipient_mode="user_ids", recipient_user_ids=[OWNER], exclude_user_ids=[],
        actor_user_id=OWNER, event_type=event, title="Emlis", body=body, data=data)
    tokens = AsyncMock(return_value={OWNER: "legacy-device"})
    send = AsyncMock(return_value={"status": "sent"})
    rpc = AsyncMock(side_effect=[httpx.Response(200, json={"eligible": True, "token": "compatible-device"}),
                                httpx.Response(200, json={"eligible": False})])
    monkeypatch.setattr(worker, "_fetch_push_tokens_for_users", tokens)
    monkeypatch.setattr(worker, "_send_fcm_push", send)
    monkeypatch.setattr(worker, "sb_post_rpc", rpc)

    for changed in (dict(body="private text"), dict(data=dict(data, user_id=QUESTION)),
                    dict(recipient_user_ids=[OWNER, QUESTION]), dict(actor_user_id=QUESTION),
                    dict(data=dict(data, question_id="not-a-uuid"))):
        result = await worker._handle_send_fcm_push_v1(user_id=OWNER, payload=dict(payload, **changed))
        assert result["status"] == f"skipped_invalid_deep_insight_{lane}_notification"
    tokens.assert_not_awaited()
    send.assert_not_awaited()
    rpc.assert_not_awaited()

    result = await worker._handle_send_fcm_push_v1(user_id=OWNER, payload=payload)
    assert result["status"] == "sent"
    rpc.assert_awaited_once_with(f"deep_insight_{lane}_notification_can_send",
        {"p_user_id": OWNER, "p_question_id": QUESTION}, timeout=5.0)
    send.assert_awaited_once_with(tokens=["compatible-device"], title="Emlis", body=body, data=data)
    tokens.assert_not_awaited()

    replay = await worker._handle_send_fcm_push_v1(user_id=OWNER, payload=payload)
    assert replay["status"] == f"skipped_stale_deep_insight_{lane}_notification"
    assert send.await_count == 1

    rpc.side_effect = None
    rpc.return_value = httpx.Response(200, json={"eligible": True})
    with pytest.raises(RuntimeError, match="^deep_insight_worker_storage_response_invalid$"):
        await worker._handle_send_fcm_push_v1(user_id=OWNER, payload=payload)
    assert send.await_count == 1

    rpc.return_value = httpx.Response(200, json={"eligible": True, "token": "rotated-compatible-device"})
    send.return_value = {"status": "failed", "errors": ["sensitive-provider-diagnostic"]}
    with pytest.raises(RuntimeError, match="^deep_insight_notification_delivery_unavailable$"):
        await worker._handle_send_fcm_push_v1(user_id=OWNER, payload=payload)


@pytest.mark.asyncio
@pytest.mark.parametrize("protocol", ["v1", "legacy"])
async def test_deep_insight_delivery_provider_errors_omit_raw_details(monkeypatch, caplog, protocol):
    import api_emotion_submit as submit

    diagnostic = "sensitive-provider-diagnostic"
    client = httpx.AsyncClient
    transport = httpx.MockTransport(lambda _: httpx.Response(400, text=diagnostic))
    monkeypatch.setattr(submit.httpx, "AsyncClient", lambda **options: client(transport=transport, **options))
    monkeypatch.setattr(submit, "FCM_PUSH_ENABLED", True)
    monkeypatch.setattr(submit, "FCM_SERVER_KEY", "synthetic-key")
    monkeypatch.setattr(submit, "_has_fcm_v1_credentials", lambda: True)
    monkeypatch.setattr(submit, "_get_fcm_oauth_access_token",
                        lambda: ("synthetic-oauth", None, "example", "test@example.invalid"))
    send = submit._send_fcm_push_v1 if protocol == "v1" else submit._send_fcm_push_legacy
    result = await send(tokens=["test-device"], title="Emlis", body="body",
                        data={"type": "deep_insight_record_ready"})
    assert result["status"] == "failed" and result["failure"] == 1 and result["errors"] == []
    assert diagnostic not in caplog.text


def test_issue_and_exact_answer_pass_verified_owner_to_the_store(api_harness):
    client, _, calls, _, _ = api_harness
    response = client.post("/deep-insight/questions", headers=AUTH, json={"lane": "records"})
    assert response.status_code == 200 and response.json()["status"] == "issued"
    assert calls[-1][0] == "deep_insight_issue_grounded" and calls[-1][1]["p_material_guard"] == "source-guard"
    assert [row[1] for row in calls if row[0] == "4B"] == [
        PLAN_SYSTEM_MESSAGE, WRITE_SYSTEM_MESSAGE, RECORD_REASON_READ_SYSTEM_MESSAGE,
    ]
    receipt = calls[-1][1]["p_grounding_receipt"]
    assert receipt["source_id"] == RECORD["id"] and receipt["source_version"] == RECORD["source_version"]
    assert "quote" not in receipt and "question" not in receipt
    assert "p_grounding_receipt" not in response.json()["question"]
    response = client.post("/deep-insight/answers", headers=AUTH, json={"question_id": QUESTION, "answer_text": "本人の回答\n次の段落"})
    assert response.status_code == 200 and response.json()["question"]["answer_text"] == "本人の回答\n次の段落"
    assert "inserted" not in response.json()
    assert calls[-1] == ("deep_insight_answer_and_refresh", {
        "p_user_id": OWNER, "p_question_id": QUESTION, "p_answer_text": "本人の回答\n次の段落",
        "p_enqueue_map": True,
    })


@pytest.mark.parametrize("text", [" \n　", "\u200b", " \u200c\u200d\u2060\n", "\u00ad"])
def test_theme_answer_does_not_write_invisible_formatted_text(api_harness, text):
    client, state, calls, _, _ = api_harness
    state["can_use_records"] = False
    response = client.post("/deep-insight/answers", headers=AUTH, json={"question_id": QUESTION, "answer_text": text})
    assert response.status_code == 422
    assert not any(name == "deep_insight_answer_and_refresh" for name, _ in calls)


def test_theme_answer_keeps_formatting_with_substantive_text(api_harness):
    client, state, calls, _, _ = api_harness
    state["can_use_records"] = False
    text = " \u200b絵を描いて落ち着きます👩\u200d🎨。\n次の段落 "
    response = client.post("/deep-insight/answers", headers=AUTH, json={"question_id": QUESTION, "answer_text": text})
    assert response.status_code == 200
    assert response.json()["question"]["answer_text"] == text
    assert calls[-1] == ("deep_insight_answer_and_refresh", {
        "p_user_id": OWNER, "p_question_id": QUESTION, "p_answer_text": text, "p_enqueue_map": True,
    })


def test_paid_answer_enqueues_map_when_map_read_is_unavailable(api_harness, monkeypatch):
    client, _, calls, _, _ = api_harness

    async def unavailable(_owner):
        raise HTTPException(503, "analysis_cumulative_storage_unavailable")

    monkeypatch.setattr(analysis_cumulative_service, "has_watashi_map_plan", unavailable)
    response = client.post("/deep-insight/answers", headers=AUTH, json={
        "question_id": QUESTION, "answer_text": "本人の回答",
    })
    assert response.status_code == 200, response.text
    assert response.json()["question"]["answer_text"] == "本人の回答"
    assert calls[-1] == ("deep_insight_answer_and_refresh", {
        "p_user_id": OWNER, "p_question_id": QUESTION,
        "p_answer_text": "本人の回答", "p_enqueue_map": True,
    })


def test_paid_answer_saves_when_map_refresh_is_disabled(api_harness, monkeypatch):
    client, _, calls, _, _ = api_harness
    monkeypatch.setattr(analysis_cumulative_service, "_map_refresh_queue_enabled", lambda: False)
    response = client.post("/deep-insight/answers", headers=AUTH, json={
        "question_id": QUESTION, "answer_text": "本人の回答",
    })
    assert response.status_code == 200, response.text
    assert response.json()["question"]["answer_text"] == "本人の回答"
    assert calls[-1] == ("deep_insight_answer_and_refresh", {
        "p_user_id": OWNER, "p_question_id": QUESTION,
        "p_answer_text": "本人の回答", "p_enqueue_map": False,
    })


@pytest.mark.parametrize(("outcome", "expected_status"), [
    ("saved", 200), ("unsaved", 503), ("different_answer", 503),
    ("plan_ended", 403), ("another_owner", 404),
])
def test_theme_answer_recovers_only_the_same_saved_answer_after_a_lost_reply(
        api_harness, monkeypatch, outcome, expected_status):
    client, state, calls, _, _ = api_harness
    original_rpc = api.sb_post_rpc
    answer = "週末の公園なら話しやすいです。\n時計を気にせず聞いてもらえるからです。"
    question = {**Q, "lane": "theme", "theme": "人間関係"}

    async def rpc(name, payload, *, timeout):
        if name == "deep_insight_answer_and_refresh":
            calls.append((name, payload))
            if outcome == "plan_ended":
                state["can_use_theme"] = False
            if outcome in {"saved", "different_answer", "plan_ended"}:
                question.update(answer_text=answer if outcome != "different_answer" else "別の回答",
                                answered_at="2026-11-21T10:00:00Z")
            raise httpx.ReadError("response lost after answer request")
        if name == "deep_insight_question_by_id" and state["can_use_theme"]:
            calls.append((name, payload))
            if outcome == "another_owner":
                return httpx.Response(404, json={"code": "P0002"})
            return httpx.Response(200, json=question)
        return await original_rpc(name, payload, timeout=timeout)

    monkeypatch.setattr(api, "sb_post_rpc", rpc)
    response = client.post("/deep-insight/answers", headers=AUTH, json={
        "question_id": QUESTION, "answer_text": answer,
    })
    assert response.status_code == expected_status
    assert calls == [
        ("deep_insight_answer_and_refresh", {"p_user_id": OWNER, "p_question_id": QUESTION,
                                             "p_answer_text": answer, "p_enqueue_map": True}),
        ("deep_insight_question_by_id", {"p_user_id": OWNER, "p_question_id": QUESTION}),
    ]
    if outcome == "saved":
        reread = client.get(f"/deep-insight/questions/{QUESTION}", headers=AUTH)
        assert response.json()["question"] == reread.json()
        assert reread.json()["answer_text"] == answer


@pytest.mark.parametrize('outcome,expected_status', [('answered', 200), ('unsaved', 503), ('read_stalled', 503)])
def test_theme_answer_has_separate_elapsed_time_bounds_for_write_and_confirmation(
        api_harness, monkeypatch, outcome, expected_status):
    client, _, _, _, _ = api_harness
    answer = '目印を先に決めておくと、一人でも迷わずに進めます。'
    question = {**Q, 'lane': 'theme', 'theme': '日々の過ごし方'}
    writes, reads = [], []
    acknowledged = False

    async def rpc(name, payload, *, timeout):
        nonlocal acknowledged
        assert payload['p_user_id'] == OWNER and payload['p_question_id'] == QUESTION
        if name == 'deep_insight_answer_and_refresh':
            writes.append(payload)
            if outcome != 'unsaved':
                question.update(answer_text=answer, answered_at='2026-11-21T10:00:00Z')
            await asyncio.sleep(0.15)
            acknowledged = True
            if outcome != 'answered':
                raise httpx.ReadError('response lost')
            return httpx.Response(200, json={'inserted': True, 'question': question})
        assert name == 'deep_insight_question_by_id'
        reads.append(payload)
        if outcome == 'read_stalled':
            await asyncio.sleep(0.15)
        return httpx.Response(200, json=question)

    monkeypatch.setattr(api, '_STORAGE_RPC_SECONDS', 0.04)
    monkeypatch.setattr(api, 'sb_post_rpc', rpc)
    response = client.post('/deep-insight/answers', headers=AUTH, json={
        'question_id': QUESTION, 'answer_text': answer,
    })
    assert response.status_code == expected_status
    assert not acknowledged
    assert len(writes) == len(reads) == 1
    assert writes[0]['p_enqueue_map'] is True
    if outcome == 'answered':
        reread = client.get(f'/deep-insight/questions/{QUESTION}', headers=AUTH)
        assert reread.json() == response.json()['question'] == question


def test_free_status_is_compatible_and_feature_endpoints_are_locked(api_harness):
    client, state, calls, _, _ = api_harness
    state.update(can_use_theme=False, can_use_records=False, record_available_today=False)
    response = client.get("/deep-insight", headers=AUTH)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "can_use_theme": False, "can_use_records": False, "theme": None, "records": None,
        "theme_available_today": False, "record_available_today": False,
        "theme_next_available_at": None, "theme_notification_enabled": False, "history": [],
    }
    for method, path, options in (
        ("GET", f"/deep-insight/questions/{QUESTION}", {}),
        ("POST", "/deep-insight/questions", {"json": {"lane": "theme", "theme": "人間関係"}}),
        ("POST", "/deep-insight/questions", {"json": {"lane": "records"}}),
        ("POST", "/deep-insight/answers", {"json": {"question_id": QUESTION, "answer_text": "本人の回答"}}),
        ("PATCH", "/deep-insight/theme-notification", {"json": {"enabled": False}}),
    ):
        response = client.request(method, path, headers=AUTH, **options)
        assert response.status_code == 403
        assert response.json() == {"detail": api.PAID_PLAN_REQUIRED}
    assert not any(name == "4B" for name, *_ in calls)


@pytest.mark.asyncio
@pytest.mark.parametrize("lane", ["records", "theme"])
@pytest.mark.parametrize("cancel_release", [False, True], ids=["pending-release", "cancelled-release"])
async def test_confirmed_question_returns_and_rereads_while_lock_release_is_pending(
        api_harness, monkeypatch, lane, cancel_release):
    sync_client, state, _, _, _ = api_harness
    question = {**Q, "lane": lane, "theme": "人間関係" if lane == "theme" else None}
    state.update(can_use_theme=True, theme_available_today=True)
    started, finish_release, released = (asyncio.Event() for _ in range(3))
    saved_rpc = api.sb_post_rpc
    issued = []

    async def rpc(name, payload, *, timeout):
        if name == "deep_insight_issue_grounded":
            assert payload["p_user_id"] == OWNER and payload["p_lane"] == lane
            issued.append(QUESTION)
            state[lane] = question
            return httpx.Response(200, json={"status": "issued", "question": question})
        if name == "deep_insight_question_by_id":
            assert payload == {"p_user_id": OWNER, "p_question_id": QUESTION}
            return httpx.Response(200, json=question)
        return await saved_rpc(name, payload, timeout=timeout)

    async def generate(*_args, **_kwargs):
        return SimpleNamespace(candidate=SimpleNamespace(
            text=question["question_text"], question_key="question-key", text_key="text-key", receipt={}))

    async def release(*, lock_key, owner_id):
        assert owner_id == "test-lease"
        started.set()
        try:
            await finish_release.wait()
        finally:
            released.set()

    monkeypatch.setattr(api, "sb_post_rpc", rpc)
    monkeypatch.setattr(api, "generate_question", generate)
    monkeypatch.setattr(api, "release_lock", release)
    monkeypatch.setattr(api, "_GENERATION_BUDGET_SECONDS", 0.1)
    body = {"lane": lane, **({"theme": question["theme"]} if lane == "theme" else {})}

    async with httpx.AsyncClient(transport=httpx.ASGITransport(sync_client.app),
                                 base_url="http://testserver", headers=AUTH) as client:
        try:
            first = await client.post("/deep-insight/questions", json=body)
            assert first.status_code == 200 and first.json()["status"] == "issued"
            assert first.json()["question"] == question
            await asyncio.wait_for(started.wait(), timeout=1)
            assert not released.is_set()
            release_task, = api._PENDING_LOCK_RELEASES
            if cancel_release:
                release_task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await release_task
            retry = await client.post("/deep-insight/questions", json=body)
            assert retry.status_code == 200 and retry.json()["status"] == "existing"
            assert retry.json()["question"] == question
            by_id = await client.get(f"/deep-insight/questions/{QUESTION}")
            assert by_id.status_code == 200 and by_id.json() == question
            assert released.is_set() == cancel_release
            assert issued == [QUESTION]
        finally:
            finish_release.set()
    await asyncio.wait_for(released.wait(), timeout=1)
    await asyncio.sleep(0)
    assert not api._PENDING_LOCK_RELEASES


@pytest.mark.asyncio
@pytest.mark.parametrize("competition", ["acquired", "write"])
async def test_concurrent_plus_theme_uses_the_confirmed_question_while_lock_cleanup_waits(
        api_harness, monkeypatch, competition):
    sync_client, state, calls, _, _ = api_harness
    question = {**Q, "lane": "theme", "theme": "人間関係"}
    available_at = "2026-11-22T10:00:00Z"
    state.update(can_use_records=False, theme_available_today=True)
    saved_rpc, acquire = api.sb_post_rpc, api.try_acquire_lock
    started, finish_release, released = (asyncio.Event() for _ in range(3))
    model_calls, issue_writes = [], []

    async def grant(**kwargs):
        lease = await acquire(**kwargs)
        if competition == "acquired":
            state.update(theme=question, theme_next_available_at=available_at)
        return lease

    async def generate(*_args, **_kwargs):
        model_calls.append(QUESTION)
        return SimpleNamespace(candidate=SimpleNamespace(
            text=question["question_text"], question_key="question-key", text_key="text-key", receipt={}))

    async def rpc(name, payload, *, timeout):
        if name == "deep_insight_issue_grounded":
            issue_writes.append(payload)
            state.update(theme=question, theme_next_available_at=available_at)
            return httpx.Response(200, json={"status": "existing", "question": question,
                                             "theme_next_available_at": available_at})
        if name == "deep_insight_question_by_id":
            assert payload == {"p_user_id": OWNER, "p_question_id": QUESTION}
            return httpx.Response(200, json=question)
        return await saved_rpc(name, payload, timeout=timeout)

    async def release(*, lock_key, owner_id):
        assert owner_id == "test-lease"
        started.set()
        try:
            await finish_release.wait()
        finally:
            released.set()

    monkeypatch.setattr(api, "try_acquire_lock", grant)
    monkeypatch.setattr(api, "generate_question", generate)
    monkeypatch.setattr(api, "sb_post_rpc", rpc)
    monkeypatch.setattr(api, "release_lock", release)
    monkeypatch.setattr(api, "_GENERATION_BUDGET_SECONDS", 0.1)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(sync_client.app),
                                 base_url="http://testserver", headers=AUTH) as client:
        try:
            result = await client.post("/deep-insight/questions", json={"lane": "theme", "theme": "仕事・学び"})
            assert result.status_code == 200, result.text
            assert result.json() == {"status": "existing", "question": question,
                                     "theme_next_available_at": available_at}
            await asyncio.wait_for(started.wait(), timeout=1)
            assert not released.is_set()
            by_id = await client.get(f"/deep-insight/questions/{QUESTION}")
            assert by_id.status_code == 200 and by_id.json() == question
            expected = 1 if competition == "write" else 0
            assert len(model_calls) == len(issue_writes) == expected
            assert not any(name == "deep_insight_answer_and_refresh" for name, _ in calls)
        finally:
            finish_release.set()
    await asyncio.wait_for(released.wait(), timeout=1)


@pytest.mark.asyncio
@pytest.mark.parametrize("lane", ["records", "theme"])
async def test_withheld_question_returns_while_lock_release_is_pending(api_harness, monkeypatch, lane):
    sync_client, state, calls, answers, context = api_harness
    state.update(can_use_theme=True, theme_available_today=True)
    context["guard"] = "withheld-question-pending-release"
    answers[PLAN_SYSTEM_MESSAGE] = {"decision": "skip"}
    original_generate = api._generate_candidate
    started, finish_release, released = (asyncio.Event() for _ in range(3))

    async def generate(system, material):
        if lane == "theme":
            return "{}"  # No theme candidate passes review.
        return await original_generate(system, material)

    async def release(*, lock_key, owner_id):
        assert owner_id == "test-lease"
        started.set()
        try:
            await finish_release.wait()
        finally:
            released.set()

    monkeypatch.setattr(api, "_generate_candidate", generate)
    monkeypatch.setattr(api, "release_lock", release)
    monkeypatch.setattr(api, "_GENERATION_BUDGET_SECONDS", 0.1)
    body = {"lane": lane, **({"theme": "人間関係"} if lane == "theme" else {})}

    async with httpx.AsyncClient(transport=httpx.ASGITransport(sync_client.app),
                                 base_url="http://testserver", headers=AUTH) as client:
        try:
            response = await client.post("/deep-insight/questions", json=body)
            assert response.status_code == 200
            assert response.json()["status"] == "no_question" and response.json()["question"] is None
            await asyncio.wait_for(started.wait(), timeout=1)
            assert not released.is_set()
            if lane == "records":
                repeat = await client.post("/deep-insight/questions", json=body)
                assert repeat.json() == response.json()
                assert len([row for row in calls if row[0] == "4B"]) == 1
            assert not [row for row in calls if row[0] == "deep_insight_issue_grounded"]
        finally:
            finish_release.set()
    await asyncio.wait_for(released.wait(), timeout=1)


@pytest.mark.asyncio
async def test_unconfirmed_question_issue_still_times_out_without_a_success_response(api_harness, monkeypatch):
    sync_client, _, _, _, _ = api_harness
    saved_rpc = api.sb_post_rpc
    issue_started, released = asyncio.Event(), asyncio.Event()

    async def rpc(name, payload, *, timeout):
        if name == "deep_insight_issue_grounded":
            issue_started.set()
            await asyncio.Event().wait()
        return await saved_rpc(name, payload, timeout=timeout)

    async def release(*, lock_key, owner_id):
        assert owner_id == "test-lease"
        released.set()

    monkeypatch.setattr(api, "sb_post_rpc", rpc)
    monkeypatch.setattr(api, "release_lock", release)
    monkeypatch.setattr(api, "_GENERATION_BUDGET_SECONDS", 0.1)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(sync_client.app),
                                 base_url="http://testserver", headers=AUTH) as client:
        response = await client.post("/deep-insight/questions", json={"lane": "records"})
    assert issue_started.is_set()
    assert response.status_code == 503
    await asyncio.wait_for(released.wait(), timeout=1)
    assert not api._PENDING_LOCK_RELEASES


@pytest.mark.parametrize(("write_outcome", "expected_status"), [
    ("committed", 200), ("not_committed", 503), ("downgraded_after_commit", 403),
    ("committed_at_deadline", 200), ("not_committed_at_deadline", 503),
    ("downgraded_after_commit_at_deadline", 403),
])
def test_theme_issue_recovers_only_a_confirmed_question_after_a_lost_reply(
        api_harness, monkeypatch, write_outcome, expected_status):
    from cocolon_meaning_experience_engine.deep_insight_question import (
        _THEME_READ_SYSTEM_MESSAGE, _THEME_WRITE_SYSTEM_MESSAGE,
    )

    client, state, calls, _, _ = api_harness
    state.update(can_use_records=False, theme_available_today=True)
    command = {"lane": "theme", "theme": "仕事・学び"}
    original_rpc = api.sb_post_rpc
    writes = []
    at_deadline = write_outcome.endswith("_at_deadline")
    outcome = write_outcome.removesuffix("_at_deadline")
    if at_deadline:
        monkeypatch.setattr(api, "_GENERATION_BUDGET_SECONDS", 0.15)

    def prepare_theme(material, *, lane, theme):
        from cocolon_meaning_experience_engine.deep_insight_question import prepare_question_material

        choose = lambda options: next(row for row in options if row[0] in {"feedback", "cue"})
        return prepare_question_material(material, lane=lane, theme=theme, choose_theme=choose)

    async def generate(system, payload):
        calls.append(("generator", system))
        if system.startswith(_THEME_WRITE_SYSTEM_MESSAGE):
            return '{"question":"何を手がかりに考えますか？"}'
        assert system.startswith(_THEME_READ_SYSTEM_MESSAGE)
        return '{"verdict":"accept"}'

    async def rpc(name, payload, *, timeout):
        if name == "deep_insight_question_by_id" and state["can_use_theme"] and state["theme"]:
            assert payload["p_question_id"] == state["theme"]["id"]
            return httpx.Response(200, json=state["theme"])
        if name != "deep_insight_issue_grounded":
            return await original_rpc(name, payload, timeout=timeout)
        writes.append(payload["p_question_text"])
        if outcome != "not_committed":
            state.update(theme={**Q, **command, "question_text": writes[-1]},
                         theme_available_today=False, theme_next_available_at="2026-11-22T10:00:00Z")
        if outcome == "downgraded_after_commit":
            state["can_use_theme"] = False
        if at_deadline:
            await asyncio.Event().wait()
        raise httpx.ReadError("response lost after request")

    monkeypatch.setattr(api, "prepare_question_material", prepare_theme)
    monkeypatch.setattr(api, "_generate_candidate", generate)
    monkeypatch.setattr(api, "sb_post_rpc", rpc)
    response = client.post("/deep-insight/questions", json=command, headers=AUTH)
    assert response.status_code == expected_status
    assert len(writes) == 1
    if outcome == "committed":
        assert response.json() == {
            "status": "existing", "question": state["theme"], "theme_next_available_at": "2026-11-22T10:00:00Z",
        }
        other_theme = {"lane": "theme", "theme": "人間関係"}
        assert client.post("/deep-insight/questions", json=other_theme, headers=AUTH).json() == response.json()
        question_path = f'/deep-insight/questions/{state["theme"]["id"]}'
        assert client.get(question_path, headers=AUTH).json() == state["theme"]
        assert len(writes) == 1
        assert len([call for call in calls if call[0] == "generator"]) == 2


@pytest.mark.parametrize("read_by_id", [False, True], ids=["save-answer", "read-answer-by-id"])
@pytest.mark.parametrize("path", ["eligible", "unavailable", "timeout", "missing", "theme", "preview-disabled"])
def test_owned_answer_offers_only_an_eligible_piece_source(api_harness, monkeypatch, path, read_by_id):
    import piece_v2_source_adapter

    client, _, calls, _, _ = api_harness
    enabled = path != "preview-disabled"
    client.app.state.piece_v2_runtime = {
        setting: {"piece_v2_preview_enabled": enabled} for setting in ("requested", "ready")
    }
    saved_rpc = api.sb_post_rpc
    original = {"id": RECORD["id"]}
    question_rpc = "deep_insight_question_by_id" if read_by_id else "deep_insight_answer_and_refresh"

    async def rpc(name, payload, *, timeout):
        if name == question_rpc:
            response = await saved_rpc(name, payload, timeout=timeout)
            result = response.json()
            question = result if read_by_id else result["question"]
            if read_by_id:
                question.update(answer_text="本人の回答", answered_at="2026-11-21T10:00:00Z")
            if path == "theme":
                question.update(lane="theme", theme="仕事・学び")
            return httpx.Response(200, json=result)
        assert name == "deep_insight_piece_history_links"
        assert payload == {"p_owner": OWNER, "p_question_ids": [QUESTION]}
        calls.append((name, payload))
        if path == "unavailable":
            return httpx.Response(503, json={})
        if path == "timeout":
            await asyncio.sleep(1)
        return httpx.Response(200, json={QUESTION: original} if path == "eligible" else {})

    def eligible(owner, question_id, answer, answered_at, source):
        assert (owner, question_id, answer) == (OWNER, QUESTION, "本人の回答")
        assert answered_at == "2026-11-21T10:00:00+00:00"
        if source is None:
            raise ValueError("No eligible record")
        assert source == original
        return source["id"]

    if path == "timeout":
        monkeypatch.setattr(api, "_PIECE_SOURCE_LOOKUP_SECONDS", 0.01)
    monkeypatch.setattr(api, "sb_post_rpc", rpc)
    monkeypatch.setattr(piece_v2_source_adapter, "eligible_deep_insight_history_source", eligible)
    if read_by_id:
        response = client.get(f"/deep-insight/questions/{QUESTION}", headers=AUTH)
    else:
        response = client.post("/deep-insight/answers", headers=AUTH,
                               json={"question_id": QUESTION, "answer_text": "本人の回答"})
    assert response.status_code == 200, response.text
    assert "inserted" not in response.json()
    question = response.json() if read_by_id else response.json()["question"]
    assert question["answer_text"] == "本人の回答"
    if path == "eligible":
        assert question["piece_source_input_id"] == RECORD["id"]
    else:
        assert "piece_source_input_id" not in question
    assert [name for name, _ in calls] == [question_rpc] + (
        ["deep_insight_piece_history_links"] if path in {"eligible", "unavailable", "timeout", "missing"} else []
    )


def test_history_returns_saved_answers_when_optional_piece_links_are_slow_and_recovers(api_harness, monkeypatch):
    import piece_v2_source_adapter

    client, state, calls, _, _ = api_harness
    state["history"] = [Q | {"answer_text": "本人の回答", "answered_at": "2026-11-21T10:00:00Z"}]
    client.app.state.piece_v2_runtime = {
        setting: {"piece_v2_preview_enabled": True} for setting in ("requested", "ready")
    }
    saved_rpc = api.sb_post_rpc
    cancelled = []
    lookups = 0

    async def rpc(name, payload, *, timeout):
        nonlocal lookups
        if name != "deep_insight_piece_history_links":
            return await saved_rpc(name, payload, timeout=timeout)
        assert payload == {"p_owner": OWNER, "p_question_ids": [QUESTION]}
        lookups += 1
        if lookups == 1:
            try:
                await asyncio.sleep(0.1)
            except asyncio.CancelledError:
                cancelled.append(QUESTION)
                raise
        return httpx.Response(200, json={QUESTION: {"id": RECORD["id"]}})

    def eligible(owner, question_id, answer, answered_at, source):
        assert (owner, question_id, answer, answered_at) == (
            OWNER, QUESTION, "本人の回答", "2026-11-21T10:00:00+00:00")
        return source["id"]

    monkeypatch.setattr(api, "_PIECE_SOURCE_LOOKUP_SECONDS", 0.01)
    monkeypatch.setattr(api, "sb_post_rpc", rpc)
    monkeypatch.setattr(piece_v2_source_adapter, "eligible_deep_insight_history_source", eligible)
    first = client.get("/deep-insight", headers=AUTH)
    assert first.status_code == 200 and first.headers["cache-control"] == "no-store"
    assert first.json()["history"] == state["history"]
    assert cancelled == [QUESTION]

    recovered = client.get("/deep-insight", headers=AUTH)
    assert recovered.status_code == 200
    assert recovered.json()["history"] == [state["history"][0] | {"piece_source_input_id": RECORD["id"]}]
    assert [name for name, _ in calls] == ["deep_insight_state"] * 2
    assert lookups == 2


def test_no_merit_is_reused_for_same_material_but_rechecked_after_edit(api_harness):
    client, _, calls, answers, context = api_harness
    context["guard"] = "no-merit-1"
    answers[PLAN_SYSTEM_MESSAGE] = {"decision": "skip"}
    for _ in range(2):
        response = client.post("/deep-insight/questions", headers=AUTH, json={"lane": "records"})
        assert response.json() == {"status": "no_question", "question": None, "theme_next_available_at": None}
    assert len([row for row in calls if row[0] == "4B"]) == 1
    context["guard"] = "no-merit-2"
    assert client.post("/deep-insight/questions", headers=AUTH, json={"lane": "records"}).status_code == 200
    assert len([row for row in calls if row[0] == "4B"]) == 2


@pytest.mark.parametrize('opener', ('その理由は', 'なぜなら'))
@pytest.mark.parametrize('anchor_field', ('thought', 'action'))
def test_records_skip_a_written_reason_and_accept_a_new_question_after_edit(api_harness, opener, anchor_field):
    client, state, calls, answers, context = api_harness
    choice = "図書館の読み聞かせ当番を引き受けました"
    entry = f"私は、{choice}。"
    reason = f"\n{opener}、翌朝の予定を動かせたからです。"
    later = "帰宅後に借りた本を机に置きました。"
    action = entry if anchor_field == "action" else ""
    context["value"] = material(records=[{**RECORD, "thought": entry + reason + later, "action": action}])
    context["guard"] = "recorded-reason-1"
    answers[PLAN_SYSTEM_MESSAGE] = {**REFLECTION_PLAN, "source": f"r1.{anchor_field}",
                                    "quote": choice, "ask": "読み聞かせ当番を引き受けた理由"}
    request = {"lane": "records"}
    response = client.post("/deep-insight/questions", headers=AUTH, json=request)
    assert response.status_code == 200 and response.json()["status"] == "no_question"
    assert [row[1] for row in calls if row[0] == "4B"] == [PLAN_SYSTEM_MESSAGE]
    assert not any(row[0] == "deep_insight_issue_grounded" for row in calls)

    context["value"] = material(records=[{**RECORD, "thought": entry + later, "action": action}])
    context["guard"] = "recorded-reason-2"
    response = client.post("/deep-insight/questions", headers=AUTH, json=request)
    assert response.status_code == 200 and response.json()["status"] == "issued"
    question = response.json()["question"]
    assert question["question_text"] == f"「{choice}」と書いていましたが、どんな理由からですか？"
    state["records"] = question
    assert client.post("/deep-insight/questions", headers=AUTH, json=request).json()["question"] == question


@pytest.mark.parametrize("rewrite_succeeds", [True, False])
@pytest.mark.parametrize("combined", [
    "発表するとき、誰に、いつ話す順番を確認してもらいますか？",
    "いつ話を切り出し、誰に順番の確認を頼みますか？",
    "誰に順番の確認を頼むかと、いつ確認するかを教えてもらえますか？",
    "誰に順番の確認を頼むか、いつ確認するか、教えてもらえますか？",
], ids=["same-verb", "timing-then-recipient", "two-embedded-questions", "two-questions-without-particle"])
def test_records_issue_and_reread_only_a_single_answer_target(api_harness, monkeypatch, rewrite_succeeds, combined):
    client, _, _, _, context = api_harness
    quote = "発表前に話す順番を何度も確認した"
    single = "話す順番を誰かに確認してもらうのは、どんなときですか？"
    ask = "話す順番を人に確認してもらう条件"
    context["value"] = material(records=[{**RECORD, "thought": f"{quote}。"}])
    context["guard"] = "one-record-question"
    plan = {**REFLECTION_PLAN, "focus": "CONDITION", "quote": quote, "ask": ask}
    calls = []
    saved = {}
    rpc = api.sb_post_rpc

    async def generate(system, payload):
        calls.append((system, payload))
        if system == PLAN_SYSTEM_MESSAGE:
            return json.dumps(plan)
        if system == WRITE_SYSTEM_MESSAGE:
            body = single if rewrite_succeeds and "rewrite" in payload else combined
            return json.dumps({"question": body})
        assert system == READ_SYSTEM_MESSAGE
        return json.dumps({**REFLECTION_READ, "focus": plan["focus"], "quote": quote, "source": plan["source"]})

    async def save_and_read(name, payload, *, timeout):
        if name == "deep_insight_issue_grounded":
            saved[QUESTION] = {**Q, "question_text": payload["p_question_text"]}
            return httpx.Response(200, json={"status": "issued", "question": saved[QUESTION]})
        if name == "deep_insight_question_by_id":
            assert payload["p_user_id"] == OWNER
            return httpx.Response(200, json=saved[payload["p_question_id"]])
        return await rpc(name, payload, timeout=timeout)

    monkeypatch.setattr(api, "_generate_candidate", generate)
    monkeypatch.setattr(api, "sb_post_rpc", save_and_read)
    issued = client.post("/deep-insight/questions", headers=AUTH, json={"lane": "records"})
    assert issued.status_code == 200, issued.text
    if rewrite_succeeds:
        question = issued.json()["question"]
        reread = client.get(f"/deep-insight/questions/{question['id']}", headers=AUTH)
        assert reread.status_code == 200
        assert reread.json() == question == saved[QUESTION]
        assert question["question_text"] == f"「{quote}」と書いていましたが、{single}"
        assert [system for system, _ in calls] == [
            PLAN_SYSTEM_MESSAGE, WRITE_SYSTEM_MESSAGE, WRITE_SYSTEM_MESSAGE, READ_SYSTEM_MESSAGE,
        ]
        assert calls[-1][1]["question"] == question["question_text"]
    else:
        assert issued.json() == {"status": "no_question", "question": None, "theme_next_available_at": None}
        assert saved == {}
        assert [system for system, _ in calls] == [PLAN_SYSTEM_MESSAGE, WRITE_SYSTEM_MESSAGE, WRITE_SYSTEM_MESSAGE]
    assert calls[2][1]["ask"] == ask
    assert calls[2][1]["quote"] == quote


@pytest.mark.parametrize(("stage", "generation_count"), [
    ("plan", 1), ("writer", 2), ("duplicate", 2), ("reader", 3),
])
def test_records_rejection_stage_is_logged_without_private_content(api_harness, caplog, stage, generation_count):
    client, _, calls, answers, context = api_harness
    context["guard"] = "private-material-guard"
    private_model_output = "private-model-content"
    if stage == "plan":
        answers[PLAN_SYSTEM_MESSAGE] = {**REFLECTION_PLAN, "source": private_model_output}
    elif stage == "writer":
        answers[WRITE_SYSTEM_MESSAGE] = {"question": private_model_output}
    elif stage == "duplicate":
        context["value"]["prior"] = [{"question_text": "「頼まれたことを先にした」と書いていましたが、どんな理由からですか？",
                                       "answer_text": None, "answered_at": None}]
    else:
        answers[RECORD_REASON_READ_SYSTEM_MESSAGE] = {"verdict": "reject", "reason": private_model_output}

    caplog.set_level("INFO", logger=api.__name__)
    response = client.post("/deep-insight/questions", headers=AUTH, json={"lane": "records"})
    assert response.status_code == 200
    assert response.json() == {"status": "no_question", "question": None, "theme_next_available_at": None}
    assert not [row for row in calls if row[0] == "deep_insight_issue_grounded"]
    assert len([row for row in calls if row[0] == "4B"]) == generation_count
    reason = " reason=source_unbound" if stage == "plan" else ""
    assert [entry.getMessage() for entry in caplog.records if entry.name == api.__name__] == [
        f"DeepInsight generation records rejected stage={stage}{reason}",
    ]


@pytest.mark.parametrize("answered", [False, True], ids=["open", "answered"])
def test_records_api_does_not_repeat_the_home_question_for_the_same_journal(api_harness, answered):
    client, _, calls, model_answers, context = api_harness
    prompt = "何が気になりますか？"
    quote = "まだちょっと気になる"
    record = {**RECORD, "thought": quote + "。"}
    if answered:
        record["emlis_answered_questions"] = [{
            "id": "00000000-0000-0000-0000-000000000301",
            "source_version": RECORD["source_version"], "question": prompt,
            "answer": "相手に負担をかけた気がします。", "answered_at": RECORD["created_at"],
        }]
    else:
        record["emlis_open_question"] = prompt
    context["value"] = material(records=[record])
    model_answers[PLAN_SYSTEM_MESSAGE] = {
        **REFLECTION_PLAN, "quote": quote, "focus": "CONDITION", "ask": "今回気になっている内容",
    }
    model_answers[WRITE_SYSTEM_MESSAGE] = {"question": prompt}

    response = client.post("/deep-insight/questions", headers=AUTH, json={"lane": "records"})
    assert response.status_code == 200
    assert response.json() == {"status": "no_question", "question": None, "theme_next_available_at": None}
    assert len([call for call in calls if call[0] == "4B"]) == 2
    assert not [call for call in calls if call[0] == "deep_insight_issue_grounded"]


def test_second_instance_does_not_generate_while_the_same_slot_is_locked(api_harness, monkeypatch):
    client, _, calls, _, context = api_harness
    context["guard"] = "busy-guard"

    async def busy(**kwargs):
        return SimpleNamespace(acquired=False)

    monkeypatch.setattr(api, "try_acquire_lock", busy)
    response = client.post("/deep-insight/questions", headers=AUTH, json={"lane": "records"})
    assert response.status_code == 503 and response.headers["retry-after"] == "3"
    assert not [row for row in calls if row[0] in {"4B", "deep_insight_issue_grounded"}]


MAP_GUARD = "analysis-db-cumulative-v1:" + "a" * 64
MAP_REFERENCE = {"source_version": sha256(MAP_GUARD.encode()).hexdigest(),
                 "summary": "架空のマップ", "generated_at": "2026-11-21T10:00:00Z"}


@pytest.mark.parametrize("condition,status", [
    ("wrong_plan", "records_locked"), ("pending", "existing"), ("used_today", "daily_limit"),
    ("superseded_map", "stale_map"), ("no_person_source", "no_material"),
])
def test_closed_app_assessment_checks_prerequisites_before_model(api_harness, condition, status):
    _, state, calls, _, context = api_harness
    context["value"] = material(records=[RECORD], map_reference=dict(MAP_REFERENCE))
    if condition == "wrong_plan":
        state["can_use_records"] = False
    elif condition == "pending":
        state["records"] = Q
    elif condition == "used_today":
        state["record_available_today"] = False
    elif condition == "superseded_map":
        context["value"]["map"]["source_version"] = "b" * 64
    elif condition == "no_person_source":
        context["value"]["records"] = []

    assert asyncio.run(api.assess_deep_insight_records(OWNER, MAP_GUARD)) == status
    assert not [row for row in calls if row[0] in {"4B", "deep_insight_issue_grounded"}]


def test_closed_app_assessment_uses_current_map_and_reuses_no_merit(api_harness):
    _, _, calls, answers, context = api_harness
    context.update(guard="assessment-source", value=material(records=[RECORD],
        map_reference=MAP_REFERENCE))
    answers[PLAN_SYSTEM_MESSAGE] = {"decision": "skip"}

    async def assess_twice():
        assert await api.assess_deep_insight_records(OWNER, MAP_GUARD) == "no_merit"
        assert await api.assess_deep_insight_records(OWNER, MAP_GUARD) == "no_merit"

    asyncio.run(assess_twice())
    assert [row[1] for row in calls if row[0] == "4B"] == [PLAN_SYSTEM_MESSAGE]
    assert not [row for row in calls if row[0] == "deep_insight_issue_grounded"]


def test_closed_app_and_foreground_share_the_same_slot_after_source_edit(api_harness, monkeypatch):
    client, _, calls, _, context = api_harness
    context["value"]["map"] = MAP_REFERENCE
    generate = api._generate_candidate
    lock_keys = []

    async def run():
        started, release = asyncio.Event(), asyncio.Event()

        async def acquire(*, lock_key, ttl_seconds):
            lock_keys.append(lock_key)
            return SimpleNamespace(acquired=len(lock_keys) == 1, lock_key=lock_key, owner_id="test-lease")

        async def generate_in_background(system, payload):
            if system == PLAN_SYSTEM_MESSAGE:
                started.set()
                await release.wait()
            return await generate(system, payload)

        monkeypatch.setattr(api, "try_acquire_lock", acquire)
        monkeypatch.setattr(api, "_generate_candidate", generate_in_background)
        background = asyncio.create_task(api.assess_deep_insight_records(OWNER, MAP_GUARD))
        await started.wait()
        context["guard"] = "updated-while-assessing"
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=client.app), base_url="http://test") as session:
            response = await session.post("/deep-insight/questions", headers=AUTH, json={"lane": "records"})
        release.set()
        return response, await background

    response, result = asyncio.run(asyncio.wait_for(run(), timeout=5))
    assert response.status_code == 503 and response.headers["retry-after"] == "3"
    assert result == "issued" and len(lock_keys) == 2 and lock_keys[0] == lock_keys[1]
    assert len([row for row in calls if row[0] == "deep_insight_issue_grounded"]) == 1


@pytest.mark.asyncio
async def test_record_assessment_worker_settles_exact_claim_and_retries_failures(monkeypatch):
    from unittest.mock import AsyncMock

    import astor_worker as worker

    claim = SimpleNamespace(job_key="deep_insight_records_assessment:" + OWNER, user_id=OWNER,
        payload={"source_guard": MAP_GUARD}, attempts=1, max_attempts=3, worker_id="worker-1",
        started_at="2026-11-21T00:00:01Z", updated_at="2026-11-21T00:00:02Z")
    request = AsyncMock(return_value=httpx.Response(200, json={"settled": True}))
    assess = AsyncMock(return_value="issued")
    monkeypatch.setattr(worker, "sb_post_rpc", request)
    monkeypatch.setattr(api, "assess_deep_insight_records", assess)

    assert await worker._run_deep_insight_record_assessment(claim) == "issued"
    assess.assert_awaited_once_with(OWNER, MAP_GUARD)
    request.assert_awaited_once_with("deep_insight_record_assessment_settle", {
        "p_job_key": claim.job_key, "p_worker_id": claim.worker_id, "p_started_at": claim.started_at,
        "p_updated_at": claim.updated_at, "p_retry": False,
    }, timeout=5.0)
    assess.side_effect = RuntimeError("private failure")
    assert await worker._run_deep_insight_record_assessment(claim) == "unavailable"
    assert request.await_args.args[1]["p_retry"] is True
    claim.attempts = claim.max_attempts + 1
    assert await worker._run_deep_insight_record_assessment(claim) == "retry_exhausted"
    assert assess.await_count == 2
    claim.payload["foreign_user"] = QUESTION
    assert await worker._run_deep_insight_record_assessment(claim) == "skipped_invalid"
    assert assess.await_count == 2


def test_same_revision_requests_share_one_issue_and_receive_the_same_question(api_harness, monkeypatch):
    client, _, calls, _, context = api_harness
    context["guard"] = "concurrent-guard"
    generate = api._generate_candidate

    async def both():
        started, coalesced = asyncio.Event(), asyncio.Event()

        async def wait_on_other_request(system, payload):
            if system == PLAN_SYSTEM_MESSAGE:
                started.set()
                await coalesced.wait()
            return await generate(system, payload)

        monkeypatch.setattr(api, "_generate_candidate", wait_on_other_request)
        monkeypatch.setattr(response_microcache, "record_cache_coalesced", lambda _: coalesced.set())
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=client.app), base_url="http://test") as session:
            def request():
                return session.post("/deep-insight/questions", headers=AUTH, json={"lane": "records"})

            first = asyncio.create_task(request())
            await started.wait()
            return await asyncio.gather(first, request())

    first, second = asyncio.run(asyncio.wait_for(both(), timeout=5))
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert len([row for row in calls if row[0] == "4B"]) == 3
    assert len([row for row in calls if row[0] == "deep_insight_issue_grounded"]) == 1


def test_record_issuance_does_not_change_concurrent_theme_material(api_harness, monkeypatch):
    client, state, _, _, context = api_harness
    state.update(can_use_theme=True, theme_available_today=True)
    context["guard"] = "before-record-issue"
    storage = api.sb_post_rpc
    try_issue = api._try_issue
    theme_inputs = []
    theme_deadlines = []
    writes = []

    async def both():
        theme_generating = asyncio.Event()
        record_issued = asyncio.Event()

        async def generate(prepared, sources, *, material, generate):
            lane = prepared["lane"]
            if lane == "theme":
                theme_inputs.append((prepared["theme"], prepared["previous_questions"]))
                if len(theme_inputs) == 1:
                    theme_generating.set()
                    await record_issued.wait()
            candidate = SimpleNamespace(text=f"{lane}の問いですか？", question_key=lane, text_key=lane, receipt={})
            return SimpleNamespace(candidate=candidate)

        async def remember_deadline(owner, command, day, guard, material, deadline):
            if command.lane == "theme":
                theme_deadlines.append(deadline)
            return await try_issue(owner, command, day, guard, material, deadline)

        async def issue(name, payload, *, timeout):
            if name != "deep_insight_issue_grounded":
                return await storage(name, payload, timeout=timeout)
            assert payload["p_user_id"] == OWNER and payload["p_day"] == state["day"]
            lane, guard, theme = (payload[k] for k in ("p_lane", "p_material_guard", "p_theme"))
            writes.append((lane, guard, theme))
            assert guard == context["theme_guard" if lane == "theme" else "guard"]
            question = {**Q, "lane": lane, "theme": theme, "question_text": payload["p_question_text"]}
            if lane == "records":
                state["records"] = question
                context.update(guard="after-record-issue", value=material(records=[RECORD], prior=[question]))
                record_issued.set()
            else:
                question["id"] = "00000000-0000-0000-0000-000000000102"
                state["theme"] = question
            return httpx.Response(200, json={"status": "issued", "question": question})

        monkeypatch.setattr(api, "generate_question", generate)
        monkeypatch.setattr(api, "_try_issue", remember_deadline)
        monkeypatch.setattr(api, "sb_post_rpc", issue)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=client.app), base_url="http://test") as session:
            request_url = "/deep-insight/questions"
            theme = asyncio.create_task(session.post(request_url, headers=AUTH,
                json={"lane": "theme", "theme": "仕事・学び"}))
            await theme_generating.wait()
            records = await session.post(request_url, headers=AUTH, json={"lane": "records"})
            issued = await theme
            return records, issued, await session.post(request_url, headers=AUTH,
                json={"lane": "theme", "theme": "人間関係"})

    records, theme, revisit = asyncio.run(asyncio.wait_for(both(), timeout=5))
    assert records.json()["status"] == theme.json()["status"] == "issued"
    assert theme.json()["question"]["theme"] == "仕事・学び"
    assert revisit.json() == {"status": "existing", "question": theme.json()["question"], "theme_next_available_at": None}
    assert theme_inputs == [("仕事・学び", [])]
    assert writes == [("records", "before-record-issue", None), ("theme", "theme-guard", "仕事・学び")]
    assert len(theme_deadlines) == 1


@pytest.mark.parametrize(("change", "http_status", "result", "attempts"), [
    ("same_guard", 200, "no_question", 1),
    ("next_day", 200, "no_question", 1),
    ("next_day_and_slot_filled", 200, "existing", 1),
    ("entitlement_lost", 403, api.PAID_PLAN_REQUIRED, 1),
    ("slot_filled", 200, "existing", 1),
    ("new_guard_again", 200, "no_question", 2),
])
def test_theme_recovery_rechecks_day_entitlement_slot_and_guard(api_harness, monkeypatch,
                                                          change, http_status, result, attempts):
    client, state, _, _, context = api_harness
    state.update(can_use_theme=True, theme_available_today=True)
    context["theme_guard"] = change
    storage = api.sb_post_rpc
    generations = []
    writes = []

    async def generate(prepared, sources, *, material, generate):
        assert prepared["theme"] == "仕事・学び"
        generations.append(prepared)
        candidate = SimpleNamespace(text="何を大事にしていますか？", question_key="theme", text_key="theme", receipt={})
        return SimpleNamespace(candidate=candidate)

    async def issue(name, payload, *, timeout):
        if name != "deep_insight_issue_grounded":
            return await storage(name, payload, timeout=timeout)
        writes.append(payload["p_material_guard"])
        if change != "same_guard":
            context["theme_guard"] = f"{change}-{len(writes)}"
        if change in ("next_day", "next_day_and_slot_filled"):
            state["day"] = "2026-11-22"
        if change == "entitlement_lost":
            state["can_use_theme"] = False
        if change in ("slot_filled", "next_day_and_slot_filled"):
            state["theme"] = {**Q, "lane": "theme", "theme": "人間関係"}
        return httpx.Response(200, json={"status": "no_question", "question": None})

    monkeypatch.setattr(api, "generate_question", generate)
    monkeypatch.setattr(api, "sb_post_rpc", issue)
    response = client.post("/deep-insight/questions", headers=AUTH, json={"lane": "theme", "theme": "仕事・学び"})
    assert response.status_code == http_status
    payload = response.json()
    assert payload.get("status", payload.get("detail")) == result
    if result == "existing":
        assert payload["question"] == state["theme"]
    assert len(generations) == len(writes) == attempts
    assert len(set(writes)) == attempts


def test_normal_app_routes_expose_only_deep_insight_as_active_question_feature():
    from app import create_application

    paths = create_application().openapi()["paths"]
    assert "get" in paths["/deep-insight"]
    assert "patch" in paths["/deep-insight/theme-notification"]
    assert "post" in paths["/deep-insight/questions"]
    assert "get" in paths["/deep-insight/questions/{question_id}"]
    assert "post" in paths["/deep-insight/answers"]
    assert not any(path.startswith("/today-question/") for path in paths)


def test_deep_insight_migration_in_isolated_postgres():
    if not os.environ.get("Q2_PGLITE_MODULE"):
        pytest.skip("Existing PostgreSQL WASM dependency not configured")
    root = Path(__file__).parents[2]
    result = subprocess.run(["node", "ai/tests/deep_insight_sql.cjs"], cwd=root,
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize(("theme", "scene_id", "angle", "scene", "received", "revised", "needs_repair"), [
    ("仕事・学び", "feedback", "priority", "取り組んだことに改善点を指摘されたとき",
     "どこを先に直すかと、その理由も聞かせてもらえますか？",
     "先に直す箇所は、何を手がかりに選びますか？", True),
    ("人間関係", "listening", "change", "相手が話を聞いてほしそうなとき",
     "相手がどんな反応をしても、自分の考えを伝えることはありますか？",
     "相手のどんな反応をきっかけに、自分の考えも伝えようと思いますか？", True),
    ("これからのこと", "postpone", "priority", "やりたいことを今始めるか少し先にするか迷ったとき",
     "今始めるか少し待つかは、何を決め手にしますか？", "始める時期を決めるうえで、何を一番大切にしますか？", False),
    ("仕事・学び", "new_method", "boundary", "仕事や勉強で新しいやり方を初めて試すとき",
     "初めて新しいやり方を試す際、作業のどの範囲までそのやり方で進めますか？",
     "作業のどの範囲までそのやり方で進めますか？", False),
    ("仕事・学び", "new_method", "boundary", "仕事や勉強で新しいやり方を初めて試すとき",
     "初めてなら、作業のどの範囲までそのやり方で進めますか？",
     "作業のどの範囲までそのやり方で進めますか？", False),
    ("仕事・学び", "collaboration", "first_action", "共同作業で役割を分けるとき",
     "役割分担を話し合う際、最初に話題にするのは何ですか？", "まず何から話し合いますか？", False),
    ("これからのこと", "new_role", "cue", "今後どんな役割を引き受けてみたいか考えるとき",
     "役割を引き受ける前に、どんな事実を確認しておきますか？",
     "実際に担うか決める前に、任される内容や条件のうち何を確かめますか？", False),
    ("自分の価値観", "public_private", "change", "誰にも見られない場で自分のルールを守るか迷ったとき",
     "今後のために、決めていたルールそのものを見直すのは、どんなときですか？",
     "どんな事情があれば、そのルール自体を見直しますか？", False),
    ("日々の過ごし方", "sleep", "change", "翌朝に予定があり夜の過ごし方を考えるとき",
     "今夜の予定を途中で切り上げるのは、どんなときですか？",
     "何をきっかけに、その晩の予定を途中で切り上げますか？", False),
    ("人間関係", "contact_channel", "priority", "大切な話をメッセージにするか直接伝えるか迷ったとき",
     "どちらの方法で伝えるかは決めていますか？",
     "どんなことを決め手に、伝え方を選びますか？", True),
    ("人間関係", "contact_channel", "priority", "大切な話をメッセージにするか直接伝えるか迷ったとき",
     "どちらの伝え方を選び、いつ伝えますか？",
     "どんなことを決め手に、伝え方を選びますか？", True),
    ("人間関係", "contact_channel", "priority", "大切な話をメッセージにするか直接伝えるか迷ったとき",
     "どちらの伝え方を選んで、いつ相手に伝えますか？",
     "どんなことを決め手に、伝え方を選びますか？", True),
    ("人間関係", "contact_channel", "priority", "大切な話をメッセージにするか直接伝えるか迷ったとき",
     "誰にどの方法で伝えますか？",
     "伝え方を決めるとき、何を重視しますか？", True),
    ("人間関係", "contact_channel", "priority", "大切な話をメッセージにするか直接伝えるか迷ったとき",
     "誰にどんな方法で伝えますか？",
     "伝え方の決め手は何ですか？", True),
    ("人間関係", "contact_channel", "priority", "大切な話をメッセージにするか直接伝えるか迷ったとき",
     "誰にどうやって伝えますか？",
     "伝え方の決め手は何ですか？", True),
    ("人間関係", "contact_channel", "priority", "大切な話をメッセージにするか直接伝えるか迷ったとき",
     "どのように、いつ伝えますか？",
     "伝え方の決め手は何ですか？", True),
    pytest.param("人間関係", "contact_channel", "priority", "大切な話をメッセージにするか直接伝えるか迷ったとき",
     "いつ話を切り出し、どこで伝えますか？",
     "伝え方の決め手は何ですか？", True, id="timing-then-location"),
    pytest.param("人間関係", "contact_channel", "priority", "大切な話をメッセージにするか直接伝えるか迷ったとき",
     "どこで相手に相談し、いつ伝えますか？",
     "伝え方の決め手は何ですか？", True, id="location-then-timing"),
    pytest.param("人間関係", "contact_channel", "priority", "大切な話をメッセージにするか直接伝えるか迷ったとき",
     "いつ知らせるか、誰に知らせるか、教えてもらえますか？",
     "伝え方の決め手は何ですか？", True, id="two-answers-without-particle"),
    pytest.param("人間関係", "contact_channel", "priority", "大切な話をメッセージにするか直接伝えるか迷ったとき",
     "いつ知らせるか、誰に知らせるか教えてもらえますか？",
     "伝え方の決め手は何ですか？", True, id="two-answers-without-final-comma"),
    pytest.param("人間関係", "contact_channel", "priority", "大切な話をメッセージにするか直接伝えるか迷ったとき",
     "いつ知らせるか、あわせて誰に知らせるか、聞かせていただけますか？",
     "伝え方の決め手は何ですか？", True, id="two-answers-with-explicit-addition"),
    ("自分の価値観", "money", "priority", "使いたいことがいくつかあり、予算が限られているとき",
     "何をどこで買いますか？",
     "買うものの優先順位は、何を目安に決めますか？", True),
])
def test_theme_wording_read_by_id_matches_the_correction_saved_at_issue(
        api_harness, monkeypatch, theme, scene_id, angle, scene, received, revised, needs_repair):
    from cocolon_meaning_experience_engine.deep_insight_question import (
        _THEME_FORM_REPAIR_SYSTEM_MESSAGE, _THEME_READ_SYSTEM_MESSAGE, _THEME_WRITE_SYSTEM_MESSAGE,
        _theme_position_key,
    )

    client, state, _, _, _ = api_harness
    state.update(can_use_theme=True, can_use_records=False, theme_available_today=True)
    prepare = api.prepare_question_material
    rpc = api.sb_post_rpc
    stored = {}
    model_calls = []

    def prepare_theme(*args, **kwargs):
        kwargs["choose_theme"] = lambda choices: next(c for c in choices if c[0] in {scene_id, angle})
        return prepare(*args, **kwargs)

    async def generate(system, payload):
        model_calls.append((system, payload))
        if system.startswith(_THEME_WRITE_SYSTEM_MESSAGE):
            return json.dumps({"question": f"{scene}、{received}"}, ensure_ascii=False)
        if needs_repair and system == _THEME_FORM_REPAIR_SYSTEM_MESSAGE:
            return json.dumps({"question": revised}, ensure_ascii=False)
        assert system.startswith(_THEME_READ_SYSTEM_MESSAGE)
        return '{"verdict":"accept"}'

    async def save_and_read(name, payload, *, timeout):
        if name == "deep_insight_issue_grounded":
            assert payload["p_question_key"] == _theme_position_key(theme, scene_id, angle)
            stored[QUESTION] = {**Q, "lane": payload["p_lane"], "theme": payload["p_theme"],
                                "question_text": payload["p_question_text"]}
            return httpx.Response(200, json={"status": "issued", "question": stored[QUESTION]})
        if name == "deep_insight_question_by_id":
            assert payload["p_user_id"] == OWNER
            return httpx.Response(200, json=stored[payload["p_question_id"]])
        return await rpc(name, payload, timeout=timeout)

    monkeypatch.setattr(api, "prepare_question_material", prepare_theme)
    monkeypatch.setattr(api, "_generate_candidate", generate)
    monkeypatch.setattr(api, "sb_post_rpc", save_and_read)
    issued = client.post("/deep-insight/questions", headers=AUTH, json={"lane": "theme", "theme": theme})
    assert issued.status_code == 200, issued.text
    question = issued.json()["question"]
    reread = client.get(f"/deep-insight/questions/{question['id']}", headers=AUTH)

    assert reread.status_code == 200
    assert reread.json() == question == stored[QUESTION]
    assert question["question_text"] == f"{scene}、{revised}"
    reader = model_calls[-1][1]
    assert len(model_calls) == (3 if needs_repair else 2)
    assert reader["body"] == revised
    if not needs_repair:
        assert model_calls[0][1]["form"] == revised
    assert reader["answer_kind"] == angle
