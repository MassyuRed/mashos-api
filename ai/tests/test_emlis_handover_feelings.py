"""Giving someone a document does not establish its arrival or their reaction."""

import json
import httpx
import pytest
from test_emlis_premium_watashi_map import (
    _mapped_thread,
    _active_application_owner,
    QWEN_9B_NATURAL_ALIAS,
)
from test_emlis_premium_watashi_map import (
    _synthetic_consent as _synthetic_consent,
    choice_sql_source as choice_sql_source,
    sql_source as sql_source,
)
from cocolon_meaning_experience_engine.natural_reply import SelfHostedNaturalReplySource
from test_emlis_receiving_news import _start, _continue, answer, run
from test_emlis_receiving_news import natural_questions as natural_questions, qdb as qdb
from cocolon_meaning_experience_engine import handover_feelings as view

CASES = [
    (
        "ほっとしたけど、少し不安",
        "上司に企画書を送った。",
        "仕事",
        {"平穏": "strong", "不安": "weak"},
        [
            "数字が合っているか心配です。",
            "締め切りに間に合ったからです。",
            "明日の朝に元の資料と照らし合わせたいです。",
        ],
    ),
    (
        "まだ心配。でも、ほっとした。",
        "先生にレポートを提出しました。",
        "学習",
        {"不安": "medium", "平穏": "medium"},
        [
            "引用の書き方が合っているか気になります。",
            "何度も書き直したからです。",
            "先生に確認したいです。",
        ],
    ),
    (
        "ちょっと安心したけど、すごく不安",
        "応募書類を郵送した",
        "仕事",
        {"平穏": "weak", "不安": "strong"},
        [
            "無事に届くかどうかです。",
            "今日中に出せたからです。",
            "明日、配達状況を確認したいです。",
        ],
    ),
    (
        "ほっとした。けど、ちゃんと伝わったか心配。",
        "友達にメッセージを送った",
        "人間関係",
        {"平穏": "medium", "不安": "medium"},
        ["断った理由です。", "やっと言えたからです。", "返事を待ちたいです。"],
    ),
    (
        "少し不安。でも、安心した",
        "原稿を送った",
        "趣味",
        {"不安": "weak", "平穏": "strong"},
        [
            "誤字が残っていないか不安です。",
            "最後まで書けたからです。",
            "少し休みたいです。",
        ],
    ),
    (
        "ほっとしたけど心配",
        "同僚に資料を渡した",
        "仕事",
        {"平穏": "medium", "不安": "strong"},
        ["まだよく分かりません。"],
    ),
    (
        "安心したけど、まだ不安",
        "母に手紙を送った。",
        "生活",
        {"不安": "medium", "平穏": "medium"},
        [
            "言い方がきつくなかったか心配です。",
            "気持ちを書けたからです。",
            "今度は直接話したいです。",
        ],
    ),
    (
        "不安だけど、ほっとした",
        "課題を提出した",
        "学習",
        {"平穏": "weak", "不安": "medium"},
        [
            "提出先が合っているかどうかです。",
            "期限に間に合ったからです。",
            "提出先を確認したいです。",
        ],
    ),
]


def _entry(idx):
    memo, event, category, moods, _ = CASES[idx]
    return dict(
        memo=memo,
        memo_action=event,
        category=[category],
        emotions=list(moods),
        emotion_details=[dict(type=k, strength=v) for k, v in moods.items()],
    )


@pytest.mark.parametrize("tier", ["free", "plus", "premium"])
@pytest.mark.parametrize("idx", range(len(CASES)))
def test_handover_turns(natural_questions, qdb, monkeypatch, tier, idx):
    current = _entry(idx)
    item = view.read(current)
    answers = CASES[idx][-1]
    user, key, svc, dto = _start(qdb, natural_questions, monkeypatch, tier, current)
    target = min(len(answers), {"free": 0, "plus": 1, "premium": 3}[tier])
    prompts = []
    for i, response in enumerate(answers[:target]):
        if i:
            dto = _continue(svc, user, dto)
        assert not dto["current_observation"]
        assert dto == run(svc.get(user, key))
        prompt = dto["pending_question"]["text"]
        assert prompt.endswith("？") and prompt not in prompts
        if i == 0:
            assert (
                item.what in prompt
                and ("伝えたかった" if idx == 3 else "気になって") in prompt
            )
        elif i == 1:
            assert ("ほっと" if "ほっと" in item.calm else "安心") in prompt
        elif idx == 0:
            assert "数字" in prompt
        prompts.append(prompt)
        dto = run(answer(svc, user, dto, response, f"handover-{i}"))
    assert dto == run(svc.get(user, key))
    assert (
        dto["state"] == "COMPLETED"
        and dto["issued_count"] == target
        and not dto["can_continue"]
    )
    text = dto["current_observation"]["text"]
    assert all(w in text for w in [item.calm, item.worry, item.what, item.who])
    assert not any(
        w in text
        for w in (
            "届きました",
            "伝わったんですね",
            "一歩",
            "とのこと。",
            "確認したんですね",
            "きっと",
            "んですね。まだ",
        )
    )
    if not target:
        assert text.count("。") <= 2 and len(text) < 85
    if idx != 5:
        assert (answers[0][:4] in text) == (target > 0)
        assert (answers[1][:4] in text) == (target == 3)
        last = (
            "元の資料",
            "先生に確認",
            "配達状況",
            "返事",
            "ひと息",
            "",
            "直接",
            "どこに提出",
        )[idx]
        assert (last in text) == (target == 3 or (idx == 7 and target == 1))
    if idx == 4:
        assert "趣味" in text and "仕事" not in text
    if idx == 7:
        assert "勉強" in text


@pytest.mark.parametrize(
    "action",
    [
        "妹が企画書を送った",
        "上司が私に企画書を送った",
        "上司に企画書を送ったと思ったけど、下書きでした",
        "上司に企画書を送る予定です",
        "上司に企画書を同僚に送った",
        "上司に企画書を送っていません",
        "上司に企画書を送った？",
        "先生からレポートを渡された。",
    ],
)
def test_only_the_writers_single_completed_handover(action):
    assert not view.read(dict(_entry(0), memo_action=action))


def test_evidence_and_answer_pairing():
    entry = _entry(0)
    event = view.read(entry)
    scene = view.experience(*view.fields(entry))
    source = dict(
        current=entry,
        current_answers=[dict(ai_question_context=scene.prompt, text=CASES[0][-1][0])],
    )
    assert "数字" in view.receive(source, "相手に届きました。")
    assert not view.receive(dict(source, interpretation_corrections=["違います"]), "")
    assert not view.receive(
        dict(
            source,
            current_answers=[
                dict(ai_question_context="ほかの問い", text=CASES[0][-1][0])
            ],
        ),
        "",
    )
    assert not view.answers_for(event, ["母が数字を心配しています。"])
    assert not view.answers_for(
        event, ["まだよく分かりません。", "提出できたからです。"]
    )
    assert not view.read(dict(entry, memo="ほっとしたけど、とても不安"))
    assert not view.read(dict(entry, memo="ほっとした。けど、もう不安はない"))
    assert not view.read(dict(entry, memo="ほっとした。次は？けど、心配"))
    old = dict(original=dict(category=["仕事"], memo="企画書の数字を確認した。"))
    assert "以前" in view.receive(dict(source, past_user_records=[old]), "")
    old["original"]["category"] = ["趣味"]
    assert not view.receive(dict(source, past_user_records=[old]), "")
    old["original"].update(category=["仕事"], memo="兄が企画書の数字を確認した。")
    assert not view.receive(dict(source, past_user_records=[old]), "")


@pytest.mark.parametrize("tier", ["premium", "plus"])
def test_prior_same_project_and_chart_change(choice_sql_source, monkeypatch, tier):
    history = "体験教室で織り機を使ってみました。"
    db, owner, current, earlier, later, report, insert, svc, calls, _ = _mapped_thread(
        choice_sql_source,
        monkeypatch,
        history,
        target="織り機",
        positive="替え糸が店頭受取の対象だった",
        negative="替え糸が店頭受取の対象ではなかった",
    )
    insert(
        current,
        "0 seconds",
        "ほっとしたけど、少し不安",
        "上司に企画書を送った。",
        "不安",
        "weak",
    )
    assert "code" not in db.query(
        "update public.emotions set category=array['仕事'],emotions=array['平穏','不安'],emotion_details=$2 where id=$1",
        [
            current,
            json.dumps(
                [
                    dict(type="平穏", strength="strong"),
                    dict(type="不安", strength="weak"),
                ]
            ),
        ],
    )
    assert "code" not in db.query(
        "update public.emotions set is_secret=true where id=$1", [earlier]
    )
    assert "code" not in db.query(
        "update public.emotions set category=array['仕事'],memo='企画書の数字を確認した。',memo_action='' where id=$1",
        [later],
    )
    assert "code" not in db.query(
        "update public.profiles set subscription_tier=$2 where id=$1", [owner, tier]
    )

    def capture(req):
        calls.append(req)
        return httpx.Response(
            200,
            json={
                "model": QWEN_9B_NATURAL_ALIAS,
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "role": "assistant",
                            "content": "間違いなく相手に届いています。",
                        },
                    }
                ],
            },
        )

    provider = SelfHostedNaturalReplySource(
        model=QWEN_9B_NATURAL_ALIAS,
        endpoint="https://model.invalid/v1/chat/completions",
        api_key="replay-only",
        transport=httpx.MockTransport(capture),
    )
    svc = _active_application_owner(monkeypatch, provider, "paid", initial_follow=True)
    dto = run(svc.start(owner, current))
    for i, response in enumerate(
        [
            "数字が合っているか心配です。",
            "締め切りに間に合ったからです。",
            "明日の朝に元の資料と照らし合わせたいです。",
        ][: 3 if tier == "premium" else 1]
    ):
        if i:
            dto = _continue(svc, owner, dto)
        assert dto["pending_question"], dto["state"]
        dto = run(answer(svc, owner, dto, response, f"R-{i}"))
    assert dto == run(svc.get(owner, current))
    text = dto["current_observation"]["text"]
    assert (
        "企画書の数字" in text
        and "ひとつ前の記録" in text
        and "今回の不安は弱く" in text
    )
    assert "間違いなく" not in text and "織り機" not in text
    assert ("締め切り" in text and "元の資料" in text) == (tier == "premium")
    assert len(calls) == 1
