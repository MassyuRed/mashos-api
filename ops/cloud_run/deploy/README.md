# Emlis 東京の通常反映

対象は `emlis-api`（受付）、`emlis-worker`（初回の返事と集計等）、`emlis-push`（5分間隔の通知）、`emlis-daily`（日本時間0時）の4件。変更したものだけを個別に更新する。停止中の問い配信は含めない。Web、アプリの署名・ストア、Supabase の定義変更、Runpod、外部通知先、一般販売も別管理。

## 12月20日の切替結果

[通常反映の照合45回目](https://github.com/MassyuRed/mashos-api/actions/runs/50568626123)で4処理の版が一致。東京の外部受付は `GET /app/bootstrap` の起動情報と `GET /emotion/piece/history` の未認証拒否を確認する。内部起動用の `/healthz` は維持している。旧手順で発生した外部確認の404を理由に再配備しない。Google側で許可した手順とGitHub側の呼出し元を下記の版に揃えた。照合とコンテナの更新は別操作。

## 反映を始める前に

- 本番用の対象指定は GitHub の `emlis-production` に登録した `EMLIS_PRODUCTION_TARGET`。プロジェクト番号と識別子のみ。Google の秘密鍵やアプリの鍵は置かない。リポジトリ全体のシークレットは空の状態を確認済み。呼び出し側は `secrets: inherit` を使い、固定された呼び出し先だけがこの環境の識別子を参照する。新たな共通シークレットの追加時は範囲を再点検する。
- 反映元は `MassyuRed/mashos-api` の `agent/emlis-cloud-run-prep-20261216`。実行する手順は [636ae43c](https://github.com/MassyuRed/mashos-api/blob/636ae43cb3aa063845a3fbc6c76ec18bbd82a320/.github/workflows/emlis-publish.yml) に固定。手順自体を更新するときは Google 側の許可条件の更新が必要。通常のアプリ変更は反映元の完全なコミット番号を変えるだけでよい。
- [初回の接続](https://github.com/MassyuRed/mashos-api/actions/runs/50022721699)と[4件の保管](https://github.com/MassyuRed/mashos-api/actions/runs/50022834999)は成功。保管と4件の初回作成、初回の更新権限付与、実際の利用開始は別の段階。初回は [接続情報を持たない非公開版](../provision/first.py) で更新経路を試す。個別に更新した場合、以降の照合に使う images.json は現在の4件に合わせる。
- 次の要求は前の実行が完了してから出す。GitHub で対象ブランチの先頭と `ops/cloud_run/request.json` を確認する。このファイルだけを変更した1コミットを作り、元の先頭からの早送りで反映。要求ごとに serial を1増やす。強制更新、再実行、複数コミットのまとめ送りは不可。機密値、プロジェクト番号、利用者情報は要求に書かない。

## 操作と結果

[接続後の個別反映試験](test_bound_release.py)は開発用の手元で `python3 -IB -m unittest discover -s ops/cloud_run/deploy` を実行する。管理者用の構成手順と架空の設定参照91件から4処理を組み立て、停止中と稼働中の各処理を順に更新して戻す。参照先・版、停止状態、同時処理数、他の3処理に差分が残らないことを比較する。通常反映で使う固定済みの手順や認証条件は変更しない。実環境での確認は別途行う。

| action | serial と action に加える内容 | 結果 |
|---|---|---|
| connect | なし | 保管者・更新者の両方が東京の保管先を読めたら PRODUCTION_IDENTITY_OK |
| rehearse | sources に役割と40桁のコミット番号 | GitHub 内で組立て、外部通信を止めて起動検査。Google 操作なし |
| publish | 同上。役割は api、worker、push、daily の任意の組合せ | 組立て、検査、東京への非公開保管、再照合。PUBLISHED の役割別 sha256 を記録。稼働版は変わらない |
| inspect | なし | OBSERVED の4件の sha256、準備状態、受付の状態を確認 |
| replace | role 1件、before と after には sha256: に続く64桁の照合値 | 現行・旧版・更新先を照合して1件だけ変更。VERIFIED と再度の inspect で確認 |

API と worker の切替にまたがる変更では、前後の組合せの互換性を試験する。新旧のDB定義を同時に読めない場合は受付停止を伴う別の切替として扱う。ワーカーの更新では処理中の件数と未確定の結果を確認する。1台が稼働中なら一旦0台にして更新し1台へ戻す。停止中なら0台を保つ。定時処理の版変更で送信や集計を開始しない。

公開後の受付はヘルスチェックと未認証の履歴取得拒否を確認する。非公開時の PRIVATE_REVISION_READY_EXTERNAL_API_NOT_TESTED は Google 側の起動検査設定と準備状態だけの確認。利用者の端末での処理完了を示さない。接続先を切り替えた後は実際のログイン、入力、返事、履歴、通知、集計、購入通知の照合も必要。

## 復旧と初回の境界

エラー時はまず inspect で確定状態を照合する。更新結果が確定している場合のみ前版へ自動復帰を試みる。手動で戻すときも稼働中の値を before に、保管済みの直前版を after に指定する。別の変更、期限切れ、未確定の結果があれば上書きしない。旧版が読む権限・データ構造と送信番号の扱いを確認する。初回の仮設定に本番の秘密情報はない。実設定を有効化した後に仮版へ単純に戻しても設定は戻らない。

初回に管理者が扱うものは [秘密情報の保管](../provision/CREATE.md)、非公開のまま参照を付ける [attach.py](../provision/attach.py)、[初回の稼働と退避](../provision/ACTIVATE.md)、[定時処理の引き継ぎ](../provision/SCHEDULES.md)。通常反映で課金先、台数の恒久変更、鍵、権限、公開範囲、外部向け宛先を変更しない。アプリ出力の制限に加え、公開前に Cloud Run 標準のリクエストログに含まれる URL・IP 等の保管先、除外と保持期間も確認する。
