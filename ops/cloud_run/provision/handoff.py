"""Owner terminal for the first two private transitions, rollback and separate public access."""
import fcntl
import os
from pathlib import Path
import sys
from types import SimpleNamespace

LIMIT = 8
STEPS = {
    "enable-worker": "東京のワーカーを1台起動します。初回応答は同時に最大8件です。常時稼働の費用が発生します。",
    "enable-api": "東京の受付を非公開のまま1台常駐させます。常時稼働の費用が発生します。",
    "close-api": "東京の受付を書込み停止に戻し、常駐を解除します。",
    "close-worker": "東京のワーカーを停止し、書込み停止に戻します。",
}
EVIDENCE = {
    "render_worker_stopped": "Renderのワーカーが停止している",
    "render_writes_stopped": "Renderでの新規書込みが停止している",
    "queue_drained": "実行時刻に達した待機と処理中の仕事が残っていない",
    "database_applied": "本番データベースを今回の手順どおりに設定した",
    "google_writes_quiesced": "東京でも処理中の書込みがない",
    "release_lock_held": "ほかの更新を停止している",
    "worker_heartbeat_verified": "東京のワーカーの稼働記録を確認した",
}


def step(admin, query, refs, images, action):
    # No default yes, saved answers, handwritten JSON, or file holding a grant.
    require = admin["require"]
    require(action in STEPS, "handoff-action")
    ack = admin["transition"](query, refs, images, action, limit=LIMIT)
    conditions = {key for key, value in ack.items() if value is False}
    needed = set(EVIDENCE) - (set() if action == "enable-api" else {"worker_heartbeat_verified"})
    require(ack["action"] == action and ack["initial_concurrency"] == LIMIT and
            conditions == needed | {"approved"} and not ack["approved_at"], "handoff-review")
    print(STEPS[action])
    print("復旧先と、次の全項目を確認してください。外部接続と一般販売は開始しません。")
    for key, text in EVIDENCE.items():
        if key in needed:
            print("・" + text)
    start = admin["S"]["now"]()
    answer = input("全項目を確認し今回の操作だけを承認する場合は " + action + " と入力してください。\n")
    require(answer.strip() == action, "cancelled")
    now = admin["S"]["now"]()
    require(0 <= (now - start).total_seconds() <= 900, "approval-expired")
    ack.update(dict.fromkeys(needed, True), approved=True, approved_at=now.isoformat(timespec="seconds"))
    # transition inspects all four roles again and issues one conditional PATCH.
    result = admin["transition"](query, refs, images, action, ack, limit=LIMIT)
    require(result == {"verified": action}, "handoff-inspect")
    print("Emlis-PRIVATE-STEP", action, flush=True)


def run(access, images, origins):
    require = access["require"]
    require(sys.stdin.isatty() and sys.stdout.isatty(), "private-terminal")
    args = SimpleNamespace(initial_concurrency=LIMIT, cors_origins=origins, google_audience="endpoint")
    config = access["G"]["target"]()
    refs = access["checked_refs"](config, args)
    admin = access["A"]
    admin["P"]["plan"](refs, images)
    folder = Path.home() / ".emlis-production"
    lock = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Emlis-STOP handoff-running") from None
        while True:
            print("次の操作は華恋の確認後に選択してください。空のままEnterで終了します。")
            print("1 ワーカー起動　2 受付の常駐　3 外部接続の開始　4 受付の常駐解除　5 ワーカー停止")
            choice = input().strip()
            if not choice:
                return
            if choice == "3":
                # Independent fresh project, binding, revision and logging checks. Explicit open required.
                access["main"](["open", "--initial-concurrency", str(LIMIT),
                                "--cors-origins", args.cors_origins, "--google-audience", "endpoint"])
                return
            action = {"1": "enable-worker", "2": "enable-api", "4": "close-api", "5": "close-worker"}.get(choice)
            require(action, "handoff-action")
            step(admin, admin["connect"](refs), refs, images, action)
    finally:
        os.close(lock)
