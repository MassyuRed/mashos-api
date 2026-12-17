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

## 初回応答を同時に進める件数

起動時のワーカーは1台のまま、初回応答だけの同時処理数を `--initial-concurrency N` で指定する。現在の中継を使う起動時は整数1〜8に限定し、省略時は既定の1件ずつを維持する。東京の試験で最大20件のときに503が返り、同じ中継プログラムで10枠を超えた待機の失敗を再現した。初回応答の上限を8件とし、残り2枠をほかの処理に使えるようにした。ほかの処理で利用できる数を保証する設定ではない。以前の上限で動作中の処理を止められるよう、停止時の照合は20件まで許す。待ち時間、入力保存、日次処理や他の返答への影響を調べて決める。

- `enable-worker` の照会と適用で同じ値を指定する。確認書は v2 の `initial_concurrency` も照合する。以前の確認書は再利用しない。
- ワーカーを稼働させた後の `enable-api`、`close-api`、`close-worker` の照会と適用も同じ値で行う。稼働状態と指定が異なる場合は変更しない。
- 2件以上を選んだ場合だけ、起動中のワーカーに `EMLIS_INITIAL_CONCURRENCY` を持たせる。受付、通知、日次集計には設定しない。通常反映はそのまま引き継ぐ。初回切替を取り消してワーカーを停止する場合は、設定も起動前に戻す。
