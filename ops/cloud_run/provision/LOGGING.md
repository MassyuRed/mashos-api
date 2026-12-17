# 東京の受付で URL と IP アドレスの保存を減らす

12月17日。初回の管理者向け。実設定を渡す前の非公開期間に使う。既定は接続なし。12月17日に本番管理者から `Emlis-LOG-CONFIG enabled` と `Emlis-TOKYO-URL listed` の結果を受領した。受付の標準URLがGoogle側の一覧と一致し、標準保存からの除外は設定済み。外部からの到達、実記録の除外、保存地・保持日数の具体値は未照合。

## 対象と影響

Cloud Run が自動生成する HTTP リクエストログには URL、送信元 IP アドレス、参照元、ブラウザ名などが入り得る。受付アプリのアクセスログを無効にしても Google 側の自動生成は続く。今回の4件のうち HTTP サービスは東京の `emlis-api` だけ。ワーカープールと定期ジョブ2件は対象外。

`logging_guard.py` は本番用プロジェクトの `_Default` に専用の除外条件を1件作る。対象は `run.googleapis.com/requests`、`cloud_run_revision`、`asia-northeast1`、`emlis-api` のすべてに一致する新規ログに限る。成功・失敗とも1件単位で除外する。Google による生成・処理、他サービスの記録、既存ログの保存期間や閲覧権限は変わらない。監査ログ、`_Required`、システムログ、アプリの標準出力・標準エラーには手を加えない。

Cloud Run 標準の件数・応答時間・CPU・メモリ・ジョブ完了の指標を使う。アプリ側は受付や生成の種類、時間、状態を出す。除外した個別リクエストの追跡や保存済みログに依存する集計・警報には制約が生じる。またプロジェクト単位のユーザー定義ログ指標は除外前の記録から値を取り出せることがある。ログ指標・通知ポリシー・追加の転送先・別の除外条件・組織やフォルダの上位設定がある場合、または一覧取得が不完全な場合、この初回用手順は変更を行わない。外部監視や別の監視プロジェクト、既存ダッシュボードが自動リクエストログに依存する場合は、先に代替の指標と警報が機能することを確かめる。

## 実行

管理者自身の Cloud Shell で、内容と版を確認したリポジトリのルートから使う。通常反映用の GitHub 権限にログの更新を追加しない。ツールはプロジェクト・受付・保存先・保持日数・監視設定を確認し、ログの本文を取得しない。表示される `global` は保存地を東京と断定できない。閲覧者と処理地域の許容範囲を別途確認する。

1. `python3 -IB ops/cloud_run/provision/logging_guard.py --inspect` で変更せずに確認する。`absent` は未作成、`disabled` は除外無効、`enabled` は除外有効。
2. 自動設定や他の管理者からの同時変更を止める。実データが流れていないことを確認し、`python3 -IB ops/cloud_run/provision/logging_guard.py --apply` を実行する。対象と範囲を確認し `yes` を入力する。作成済みで無効なら `disabled` だけを更新する。同じ版で有効なら再変更しない。
3. 最後の `Emlis-LOG-CONFIG enabled` は設定の再読成功を示す。中断・通信切断・失敗時は `--inspect` で状態を確かめてから判断する。一覧の反映が遅れている可能性がある。エラー時に権限や対象を広げない。
4. 復元する場合は実通信を止め、非公開であることと今後の URL・IP 等の保存を許容できることを確認する。`python3 -IB ops/cloud_run/provision/logging_guard.py --restore` で当該条件のみ無効にする。以後の標準保存を再開する。除外中のデータは復元できない。既存の証跡は削除しない。

## 実機での確認が残る項目

非公開の受付へ到達できる承認済みの接続元から、架空の目印だけをパス・クエリに付けた通信を行う。認証を外したり URL に鍵や個人情報を入れたりしない。アクセスの成否と時刻を記録し、標準指標や匿名の処理イベントで到達を確認する。ログの反映を待ち、Logs Explorer で同時間帯の対象サービスのリクエストログとアプリ・例外・監視ログに目印が残っていないことを照合する。ログが見つからないだけでは成功としない。別途、決済・ログインの戻り先、外部配信、ビルド、監視通知の実効設定も確認する。

[Cloud Run のログ](https://docs.cloud.google.com/run/docs/logging) ・ [HTTP 記録の項目](https://docs.cloud.google.com/logging/docs/reference/v2/rest/v2/LogEntry#HttpRequest) ・ [除外の作成](https://docs.cloud.google.com/logging/docs/reference/v2/rest/v2/projects.exclusions/create) ・ [除外の部分更新](https://docs.cloud.google.com/logging/docs/reference/v2/rest/v2/projects.exclusions/patch) ・ [標準指標](https://docs.cloud.google.com/run/docs/monitoring) ・ [ログ依存の監視](https://docs.cloud.google.com/logging/docs/alerting/monitoring-logs) ・ [ログ保存先](https://docs.cloud.google.com/logging/docs/reference/v2/rest/v2/projects.locations.buckets)
