# 定時処理の重複防止

[5分ごとの通知](https://github.com/MassyuRed/mashos-api/commit/eaa940875052f26ed39409ef3c3b23414e7e1c95) と [日本時間0時の日次処理](https://github.com/MassyuRed/mashos-api/commit/604ab0228891f793b1a1c2559fde7ce90684a000) は、各々の Render 稼働版を基にした独立した版。初回作成・版更新ではジョブを起動しない。

**切替条件**　両SQLは12月17日に[一括準備](../RELEASE_DB.md)済み。再適用しない。実行権は切替時に resume で有効化する。既存のプッシュ通知の履歴、処理中の件数、端末での到達と同意、旧版停止の結果を照合した後に[定時起動](../../provision/SCHEDULES.md)を登録する。新しい表には過去の Render の処理履歴が入っていない。

- 1実行1タスク、再試行なし。Cloud Run Jobs が与える処理名、タスク番号、総数、試行番号が一致したときだけ先へ進む。処理時刻は DB の時刻で決める。通知は5分枠の先頭180秒、日次は日本時間0時から1時間以内のみ取得できる。起動元が予定していた時刻の保証はない。遅い到着や欠落があれば最終処理枠を確認する。
- 同じ処理枠の二重取得と、未完了の前枠との重なりを拒否する。通知は240秒、日次は600秒で強制終了する設定。DBの重複防止時間は各々30秒長い。停止時間を変える場合は両側を一緒に見直す。開始済みのまま残った行を完了扱いしない。
- 通知設定の読出しに失敗したら中断。端末へ送る前に利用者と配信日ごとに1回の許可を記録する。送信後の状態記録に失敗した分は再送しない。完了した記録と実際の到達は別で、失敗・未確定は対象を特定して照合する。古い未確定の候補が増えて通常候補を圧迫しないか監視する。日次処理が一部失敗した場合は同じ枠全体を再実行しない。
- 既存のサービス用アカウントだけが関数を呼べる。新しい管理表には本文・送信先・通知用トークンを写さない。通知の重複防止には利用者番号が含まれ、アカウント削除に連動する。保持期間と保留分の整理、実際のプロバイダーとの照合は公開前に確認する。

## 日曜と月初が重なる日の確認

[旧日次版](https://github.com/MassyuRed/mashos-api/commit/202e20809edcf539ae2c43ecdf9b05bbfc85bd32) は2人のうち1人しか取得できない場合にも、日・週・月の依頼を3件だけ登録して完了していた。修正版は利用者番号順で1回最大1,000人ずつ取得する。各ページの件数と残り人数を照合し、全件の取得後に登録を始める。重複、途中の件数不一致、件数不明、設定上限（既定10,000人）超過なら完了扱いにしない。

月初の「わたしマップ」は有料対象者の境界前の保存済みデータから選ぶ。集計対象者一覧とは独立して先に保存する。対象者一覧の取得が途中で止まった場合も、保存済みの月初分は維持し、日・週・月の依頼が未登録であることを確認する。枠全体を再実行しない。

[test_midnight.py](test_midnight.py) は上記2版を手元のGitから組み立て、別プロセスで同じ隔離PostgreSQL 17に接続する。2026年11月1日（日）日本時間0時の予約を両方が取ってから処理を始め、同じ枠の再起動を両方が拒否することを確認した。正常時は2人分の依頼6件、一覧の2ページ目で人数が合わない場合は依頼0件で日次枠が未完了。いずれも一覧外の有料対象者の月初保存は1件、模擬通知は1件、停止中の4種類は送信0件。予約・送信許可・端末所有者の照合・月初保存には実際のSQLを使い、一覧応答・依頼先・配信事業者を模擬した。1,001人と10,000人については一覧取得だけを検査した。実際の処理時間や端末への到達は別途確認する。

`EMLIS_TEST_PG_BIN` は [一括準備の試験](../RELEASE_DB.md) と同様に設定する。外部のDB接続先は指定しない。

```sh
python3 -B -m pytest -p no:cacheprovider -q ops/cloud_run/live/cron/test_midnight.py
```

`test_schedule.py` は隔離した PostgreSQL 17 を使う。別に、処理別コミットを展開した作業コピーを指定し、次のように実際のジョブ関数を模擬プロバイダーと接続して試験する。APIとワーカーのコピーを指定しない。

```bash
python3 -B -P ops/cloud_run/live/cron/check_jobs.py push /path/to/push
python3 -B -P ops/cloud_run/live/cron/check_jobs.py daily /path/to/daily
```

## 通知を受け取る人の照合

[ワーカー](https://github.com/MassyuRed/mashos-api/commit/65fabdb5f90f3bb492d6d73fedfd12816874bdf6) と5分通知は、現在のアプリ通知の設定と同じ端末を他の利用者も登録していないかを、既存の emotion_notification_unique_tokens で同時に確認する。明示OFFを除外。未設定の扱いは既存の関数どおり。設定の照会失敗時に端末番号だけで送り直す経路を廃止。5分通知の時刻と許可は最大64人ずつ件数まで確認し、未登録の人だけに既定値を使う。

5分通知で端末を確認できなければ、その利用者の配信日ごとの許可を取らず、配信済みにしない。再確認時に1回だけ送れる。送信後の応答が失われた場合には許可が残り、未確定の結果を要照合として扱う。汎用アプリ通知の送信結果喪失後の再試行とは別の動作。実機での受信確認は別途行う。

切り離した版を2つ用意し、テスト専用の PostgreSQL 17 と Python 環境を使う。環境変数 EMLIS_TEST_PG_BIN は [一括準備の試験](../RELEASE_DB.md) と同じ。各検査は新しいプロセスで実行する。

```sh
python3 -IB ops/cloud_run/live/cron/check_settings.py /path/to/push
python3 -IB ops/cloud_run/live/cron/check_push_ownership.py push /path/to/push
python3 -IB ops/cloud_run/live/cron/check_push_ownership.py worker /path/to/worker
EMLIS_TEST_ROLE=worker EMLIS_TEST_CANDIDATE=/path/to/worker python3 -B -m pytest -q ops/cloud_run/live/cron/test_delivery.py
EMLIS_TEST_ROLE=push EMLIS_TEST_CANDIDATE=/path/to/push python3 -B -m pytest -q ops/cloud_run/live/cron/test_delivery.py
```


## 12月18日　停止中の東京の日次を単独更新

[保管](https://github.com/MassyuRed/mashos-api/actions/runs/50207605169) → [更新](https://github.com/MassyuRed/mashos-api/actions/runs/50207848915) → [4件を再照合](https://github.com/MassyuRed/mashos-api/actions/runs/50207958856)。受付は非公開のまま。ワーカー・通知・受付の配備版に変更なし。定時起動・鍵の接続・本番データの読み書きなし。日次の切り戻し時は前後の版を照合し、一覧が途中で切れる旧版で定時処理を開始しない。

| 日次 | 配備物 |
|---|---|
| 直前 | `sha256:62858d20fd160ef5c91647e724b51e2041378fca1476f1ac622dc37184100f36` |
| 更新後 | `sha256:97ca783fffa8d6383e26eec98517ae423fb8669f10f434ee78179f63ddd19f5a` |
