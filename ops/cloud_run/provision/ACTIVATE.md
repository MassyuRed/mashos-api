# 非公開状態での切替

初回の管理者用です。通常反映からは呼び出しません。4件の作成と権限の割り当てが済み、公開前かつ定期処理の開始前に限定します。稼働開始後は常時実行分の費用が発生します。

| 操作 | 前提 | 変更 |
| --- | --- | --- |
| `enable-worker` | APIとworkerが読み取り専用 | workerをactive、手動1台 |
| `enable-api` | workerの稼働と処理状態を確認済み | APIをactive、常時CPU、最小・最大1台 |
| `close-api` | 両方active | APIを読み取り専用、リクエスト時CPU、最小0台 |
| `close-worker` | APIが読み取り専用、workerのみactive | workerを読み取り専用、手動0台 |

リポジトリ直下から対象を1件ずつ指定します。例の1行目はローカルのみ、2行目はGoogle Cloudの読み取りと未承認の確認書の保存です。

```sh
python3 -IB ops/cloud_run/provision/activate.py refs.json images.json enable-worker
python3 -IB ops/cloud_run/provision/activate.py refs.json images.json enable-worker --inspect > approval.json
```

確認書をリポジトリ外で管理してください。切替中は他のデプロイを止め、Render側のworker停止、書き込み停止、キューと処理中タスクの解消、対象DBへの適用、Google側の書き込み静止を確認します。API有効化前にはworkerの稼働記録も確認します。これらの事実は管理者が別途確認します。スクリプトはRenderやDBに接続しません。

承認を得た操作だけ、確認済みの各項目と `approved` を真にし、`approved_at` に承認日時を秒単位の日本時間で記入します（`YYYY-MM-DDTHH:MM:SS+09:00`）。15分以内に同じ操作を指定します。

```sh
python3 -IB ops/cloud_run/provision/activate.py refs.json images.json enable-worker --apply approval.json
```

4件の状態が変化した場合やスケジュールが存在する場合は停止します。各操作で確認書を作り直します。API公開、購入開始、DB変更、定期処理開始、Render再開は行いません。切戻しは稼働中の処理がないことを確認して逆順に実施します。通信断や不一致時は再送せず、実際のリビジョン、稼働数、キュー、処理履歴を照合してください。
