# 東京の定時処理を初めて引き継ぐとき

初回の本番切替で管理者が使う手順です。通常の版更新では呼びません。コマンドの既定動作は手元のファイルと時刻の検査だけです。実際に作成すると次の時刻から課金や配信が発生し得ます。停止中の問い通知は対象外です。

| 対象 | 最後の担当 | 新しい担当と時刻 | 起動専用の実行者 |
|---|---|---|---|
| push | report-distribution-push | emlis-push、毎時00、05、10分以降も5分間隔 | emlis-trigger-push |
| daily | daily-rollover | emlis-daily、毎日0時（日本時間） | emlis-trigger-daily |

[Cloud Scheduler は東京に対応](https://docs.cloud.google.com/scheduler/docs/locations)しています。時刻は `Asia/Tokyo`、配信は `*/5 * * * *`、日次は `0 0 * * *` です。[Google が案内する起動方法](https://docs.cloud.google.com/run/docs/execute/jobs-on-schedule)に従い、Cloud Run v2 の同じプロジェクト・東京の対象ジョブにのみ OAuth 認証で POST します。実行者の権限は対象ジョブの `roles/run.invoker` だけです。起動時に環境やコマンドを上書きしません。

## 実行前の照合

1. Google 側の API と常駐処理が指定した版で稼働し、旧担当が本番の仕事を取得しない状態を確認します。定時処理にはまだ実行履歴がなく、一般購入は停止した状態を維持します。
2. [Cloud Scheduler は同じ時刻に複数回配信する場合があります](https://docs.cloud.google.com/scheduler/docs/overview)。同一枠で重複があっても送信や集計が二重にならないことを実際に使う版で確認します。Scheduler の再試行回数と期間、Cloud Run 側の再試行回数を0にしても、この確認が必要です。
3. Render で対象の定時処理を停止し、実行中の処理が残っていないこと、最終枠までの処理結果と未達分を照合します。受付結果が分からないものを再送しません。停止状態と処理結果の確認は管理者が外部で行います。このスクリプトは Render や本番の利用者データにアクセスしません。
4. 引継ぎの承認を記録後、役割ごとに非公開の確認ファイルを作成します。以下の日時は形式の例で、過去の日時は拒否されます。`images` には通常反映用の4役の確定済みダイジェストを入れます。空欄や省略した識別子は通りません。

```json
{
  "version": "emlis-schedule-cutover-v1",
  "project": "<専用プロジェクトID>",
  "number": "<専用プロジェクト番号>",
  "role": "push",
  "images": {"api": "sha256:…", "worker": "sha256:…", "push": "sha256:…", "daily": "sha256:…"},
  "render_service": "report-distribution-push",
  "render_state": "suspended",
  "reconciled": true,
  "duplicate_handling_verified": true,
  "approved": true,
  "approved_at": "2026-12-17T18:02:00+09:00",
  "last_render_slot": "2026-12-17T18:00:00+09:00",
  "first_google_slot": "2026-12-17T18:05:00+09:00"
}
```

時刻は実行終了時刻ではなく、担当した予定枠の開始時刻です。日次は `role` を `daily`、`render_service` を `daily-rollover` にし、連続した2日分の0時を指定します。15分以内の承認と、次の枠までの余裕60秒を作成直前にも確認します。時刻を過ぎた場合、未処理分を先に照合してから確認ファイルを作り直します。過去分の自動補完は行いません。

## 作成と確認

初回の [作成](CREATE.md) で用いた `refs.json` と、切替対象の `images.json` を使います。`schedules.py`、`create.py`、`import_secrets.py` は同一版を同じディレクトリに置きます。以下は配信の手順です。日次は確認ファイルを分け、末尾の役割に `daily` を指定します。

```bash
python3 -IB schedules.py refs.json images.json push-approval.json
python3 -IB schedules.py refs.json images.json push-approval.json --activate push
```

スクリプトは専用プロジェクト内の全対応地域を確認し、先に作成済みのもう一方の正しい定時処理だけを許します。対象の重複、他地域の定時処理、実行権限の食い違い、初期設定からの予期しない変更は停止理由です。受付とワーカーの設定参照先・版、ワーカー初回応答の同時数（既定1、明示2〜8）も照合します。先に作成した側はそれまでの実行履歴を許し、処理数・再試行・設定参照・起動権限を再確認します。先行する予約の消失や権限変更があれば次の予約を作りません。実行者と権限の作成後にも、対象の状態と時刻を再確認します。初回作成の応答を失った場合、勝手に再実行・再開・削除しません。中断時は既に作成した実行者、権限、予約の状態を確認します。

`Emlis-SCHEDULE-READY` は予約と次回起動時刻の一致を表します。送信完了や集計反映は、5分配信を複数回と日本時間0時の日次処理を少なくとも1回、実行履歴と結果を突き合わせて判定します。
