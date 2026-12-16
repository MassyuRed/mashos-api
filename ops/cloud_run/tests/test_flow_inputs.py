"""Local-only contract checks for the pinned Web editor and isolated submission RPC.

Set EMLIS_INPUT_WEB to the matching Web checkout. The API's is_secret option is
separate from the editor, which always submits false. No Web source is copied.
"""
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException

from test_atomic_save import execute, SUBMIT
from test_dispatch import seed
from test_post_save import worker
from test_recovery_model import model, rows

WEB = os.getenv("EMLIS_INPUT_WEB")
NAMES = ["喜び", "悲しみ", "怒り", "不安", "平穏"]
DEGREES = ["weak", "medium", "strong"]
GROUPS = ["生活", "仕事", "趣味", "人間関係", "恋愛", "健康", "学習", "価値観", "人生"]
DRIVER = r"""
import {stripTypeScriptTypes} from 'node:module';
import {runInNewContext} from 'node:vm';
import {readFileSync} from 'node:fs';
import {webcrypto} from 'node:crypto';
const [ui,api,session] = JSON.parse(readFileSync(0, 'utf8'));
const toggles = ui.slice(ui.indexOf('  function toggleEmotion('), ui.indexOf('  function confirmSaved('));
const source = [api,session,toggles].map(x => stripTypeScriptTypes(x.replace(/^import .*;$/gm,''),
    {mode:'transform'}).replace(/^export /gm,'')).join('\n');
const out = runInNewContext(source + `
  let draft, selfSelected;
  const update = value => {
    draft = {...draft, ...value};
    selfSelected = draft.emotions.some(({type}) => type === selfInsight);
  };
  const results = [];
  function pair() {
    results.push([beginRecordSubmission("test",draft),beginRecordSubmission("test",draft)]);
  }
  const levels=Object.keys(strengths);
  for (let round=0; round<3; round++) {
    update({...newDraft(),memo:"引っ越しを前にいろいろな気持ちがある。",memoAction:"友人と荷造りをした。",notify:round!==1});
    for (const name of emotionNames.slice(0,-1)) toggleEmotion(name);
    for (const name of categories.slice(round*3,round*3+3)) toggleCategory(name);
    update({emotions:draft.emotions.map((value,i)=>({...value,strength:levels[(round+i)%3]}))});
    pair();
  }
  update({...newDraft(),memo:"相談する前に自分で調べたいと気づいた。"});
  toggleCategory("価値観");
  toggleEmotion("喜び"); toggleEmotion(selfInsight); toggleEmotion("平穏");
  pair();
  results;`, {crypto:webcrypto}, {timeout: 2000});
process.stdout.write(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def packets(model):
    if not WEB:
        pytest.skip("EMLIS_INPUT_WEB must point to the pinned Web source")
    sources = []
    for name, pin in (
        ("records.tsx", "e998bc0b691ce79d755dc39084900f1a9d1c1c6d2297af864e277a0efe145648"),
        ("records-api.ts", "366d455d9b76422462061c8cae01c91048615e04290adb14c037fa294a399d4b"),
        ("record-session.ts", "d391737a34c60c16fd213ed7a742d63d7231fe5f50b748dd4547bed66239ea49"),
    ):
        data = (Path(WEB) / "app/app" / name).read_bytes()
        assert sha256(data).hexdigest() == pin
        sources.append(data.decode())
    assert "type !== selfInsight && draft.emotions.find" in sources[0]
    assert "hasUserText(draft.memo) && draft.emotions.length > 0 && draft.categories.length > 0" in sources[0]
    pairs = json.loads(subprocess.check_output(
        ["node", "--disable-warning=ExperimentalWarning", "--input-type=module", "-e", DRIVER],
        input=json.dumps(sources).encode(), env={"PATH": os.environ["PATH"]}, timeout=10))
    assert len(pairs) == 4 and all(a == b and a["body"]["is_secret"] is False for a,b in pairs)
    sql = "\n".join(Path(__file__).with_name(f).read_text() for f in (
        "atomic_save.sql", "submission_key.sql", "submission_retention.sql", "effects.sql"))
    model.proc.stdin.write(json.dumps({"sql": sql, "script": True}) + "\n")
    model.proc.stdin.flush()
    assert "code" not in json.loads(model.proc.stdout.readline())
    return pairs


@pytest.mark.parametrize("index", range(5), ids=["multi-a", "multi-b-muted", "multi-c", "insight", "api-private"])
def test_input_contract(model, packets, monkeypatch, index):
    import api_emotion_submit as api
    import emotion_submit_service as service
    import supabase_client
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    from initial_submission import save_with_initial

    user, _ = seed(model, "free", only_user=True)
    first, second = packets[index if index < 4 else 1]
    async def rpc(name, args, **kwargs):
        assert name == SUBMIT
        result = execute(model, name, args)
        assert "code" not in result, result
        return httpx.Response(200, json=result["rows"][0]["result"])
    monkeypatch.setattr(supabase_client, "sb_post_rpc", rpc)

    def send(request):
        body = dict(request["body"])
        if index == 4:
            body["is_secret"] = True  # The Web form has no such toggle.
        item = api.EmotionSubmitRequest(**body)
        normalized = service.normalize_submission_payload(emotions=item.emotions, memo=item.memo,
            memo_action=item.memo_action, category=item.category)
        payload = dict(user_id=user, memo=item.memo, memo_action=item.memo_action,
            category=normalized["category"], emotions=normalized["emotions_tags"],
            emotion_details=normalized["emotion_details"], emotion_strength_avg=normalized["emotion_strength_avg"],
            receive_emlis_questions=item.receive_emlis_questions, is_secret=item.is_secret, created_at=item.created_at)
        receipt = dict(key=request["key"], notify=item.notify_friends, requested_at=item.created_at)
        return asyncio.run(save_with_initial(payload, receipt))

    original, queued = send(first)
    assert queued and send(second) == (original, True)
    key = original["id"]
    if index == 3:
        tags, groups, details = ["自己理解"], ["価値観"], [{"type":"自己理解","strength":"medium"}]
        invalid = dict(first["body"], emotions=details + [{"type":"喜び","strength":"weak"}])
        with pytest.raises(HTTPException) as exc:
            send({"body": invalid, "key": str(uuid4())})
        assert exc.value.status_code == 400
    else:
        offset = 1 if index == 4 else index
        tags, groups = NAMES, GROUPS[offset*3:offset*3+3]
        details = [{"type": name, "strength": DEGREES[(offset+n)%3]} for n,name in enumerate(tags)]
    record, = rows(model, """select id,memo,memo_action,emotions,emotion_details,category,is_secret
        from public.emotions where user_id=$1""", user)
    assert record == dict(id=key, memo=first["body"]["memo"], memo_action=first["body"].get("memo_action"),
                          emotions=tags, emotion_details=details, category=groups, is_secret=index==4)
    assert rows(model, "select input_id from recovery_model.receipts where owner_id=$1", user) == [{"input_id": key}]
    assert rows(model, "select state from recovery_model.jobs where input_id=$1", key) == [{"state": "queued"}]
    effects = rows(model, "select kind from recovery_model.effects where input_id=$1 and state='pending'", key)
    expected = worker.AGGREGATES | {"ingest"} | ({"notify"} if index in (0,2) else set())
    assert sorted(e["kind"] for e in effects) == sorted(expected)
