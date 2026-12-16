# Emlis の Cloud Run 移行準備

2026年12月16日。実際の配備版を使い、既存サービスや外部の顧客データに接続せずに起動準備と中断時の挙動を検証する。ここにある SQL は隔離試験専用。Supabase の移行ディレクトリには入れない。

**結論**　現行版では、受付成功後、初回生成の開始前に API が終了すると、入力だけが残ることを再現した。復旧案では架空の Free 入力で返事が1件だけ保存され、再読できた。アプリ本体は変更していない。このまま本番へ配備しない。

| 処理 | Render の配備版 | この作業での確認 |
|---|---|---|
| API | `840c2559` | 起動用ファイルを抽出。アプリ組立、ヘルス確認200、未認証の本人履歴401、ピースの設定と主要経路をローカルで確認 |
| ワーカー | `840c2559` | 起動用ファイルを抽出。モジュール読込と入口を確認。キュー取得は実行しない |
| 5分ごとの配信 | `72f867ef` | 実配備版の CLI に模擬結果を渡し、一部失敗でも正常終了して識別子を出力し得ることを確認 |
| 日次集計 | `599b1537` | 実配備版の CLI と実行対象の判定を抽出して確認。月初の日曜、東京0時の前後と月次エラーを試験 |

停止中の問い通知は対象外。各対象の完全なコミット ID と依存ファイルの Git 識別子は [stage.py](stage.py) に固定した。一般販売、配信、クラウドの課金や権限を変更する処理は含まない。

## 1. 起動準備

リポジトリ直下で実行する。Git に該当する版がローカルにあることが前提。未取得なら失敗する。別の版で代用しない。検証時の直接依存は [constraints.txt](constraints.txt) に記録した。実稼働中の全依存の固定やクリーン環境からの再ビルド確認は残っている。

```bash
OUT="$(mktemp -d)"
python -B ops/cloud_run/stage.py api "$OUT/api"
python -B ops/cloud_run/stage.py worker "$OUT/worker"
python -B "$OUT/api/verify.py"
python -B "$OUT/worker/verify.py"
```

- `stage.py` は作業ツリーの手元の設定に依存せず、対象コミットから選んだ Python、辞書、スキーマ、公開 CA 証明書等を新しいディレクトリに抽出する。環境ファイル、ローカル状態、元のログ、学習素材は含めない。`manifest.json` に各ファイルの SHA-256 と将来の起動引数を記録する。入力に変更があれば `verify.py` は失敗する。
- API では [start_api.py](start_api.py) が現在のピース設定を再現する。公開の可否は独立した設定に残す。検証では外部認証情報を渡さずに動かすため、ストア未設定の警告が出る。
- Docker がある環境では `docker build -t emlis-api-check "$OUT/api"`、`docker run --rm --network=none --read-only emlis-api-check` で検証する。ワーカーも同様。リポジトリ全体をビルドに渡さない。[Dockerfile.verify](Dockerfile.verify) の既定動作はネットワーク不要の確認と終了。本文のローカル書込みを防ぐため非 root とデータの書込み制限を設定。今回の作業端末には Docker がなく、イメージのビルドと起動は未確認。
- `daily` と `push` も同じコマンドで抽出できる設計。今回、両版は GitHub から対象ソースと依存一覧を直接照合した。過去版一式が端末になく全体の起動は未確認。配信の試運転指定でも候補取得に接続し得るので、本番用の環境変数を渡さない。

## 2. 試験の再実行

Python 3.12、pytest、API の通常依存、Node.js、PGlite 0.5.8 を用意。PGlite は作業端末内で動く PostgreSQL 互換の試験用データベース。`Q2_PGLITE_MODULE` はインストール先の絶対パスに置き換える。日次・配信の2ファイルは Git の対象版から取り出す。外部から受け取った不明なソースは実行しない。

```bash
D="$(mktemp -d)"
mkdir "$D/push" "$D/daily"
git show 72f867ef110c7b33831cad55d68bc58db9182521:ai/services/ai_inference/app.py > "$D/push/app.py"
git show 599b153762a0c4627f7393b31858b137b9cae798:ai/services/ai_inference/app.py > "$D/daily/app.py"
EMLIS_CRON_SOURCES="$D" Q2_PGLITE_MODULE=/path/to/node_modules/@electric-sql/pglite \
  PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -B -m pytest -p no:cacheprovider -q -rs ops/cloud_run/tests
```

| 試験 | 確認できる範囲 |
|---|---|
| [受付直後の中断](tests/test_initial_reply_stop.py) | 架空入力の HTTP 200 の後、生成開始前に子プロセスを強制終了。保存済み入力が残り、再起動後は通常・読取専用の両方で `NOT_CREATED`、再試行不可。通常完了なら同じ入力を二重に予約しても模擬推論・保存は各1回 |
| [復旧案](tests/test_recovery_model.py) と [試験用 SQL](tests/recovery_model.sql) | 入力と同じトランザクションで仕事を登録。保存の取消、入力削除、期限切れの引継ぎ、古い担当による開始・保存の拒否、二重完了拒否、推論開始後の再送禁止。初回生成と再読は既存の実装を使用 |
| [同時取得](tests/test_claim_race.py) | 非 root、psycopg 3 と PostgreSQL 17 の実行ファイルがある場合に `EMLIS_TEST_PG_BIN` を設定すると実行。専用の空 DB を作り、Unix ソケットだけで2接続を競合させる。この端末ではソケット作成が拒否され未検証。単独セッションの結果とは分けて扱う |
| [定時処理](tests/test_cron_contract.py) | ファイルの識別子を照合して該当関数だけを実行。配信処理・期間の計算元・月次処理は模擬。実際の通知は発生しない |
| [梱包](tests/test_stage.py) と [接続先](tests/test_endpoints.py) | 版別の依存、混入防止、既存ディレクトリの保護、旧接続先、検査結果からの本文除外、圧縮された架空の配布物 |

## 3. 接続先の確認

```bash
python -B ops/cloud_run/check_endpoints.py --api . --web ../emlis-web --mobile ../Cocolon
python -B ops/cloud_run/check_endpoints.py --bundle ../emlis-web/.next/static --bundle ../emlis-web/.next/server
```

公開先が決まったらアプリ配布物も `--bundle` で1件ずつ渡し、各配布物での検出が必要な場合は `--require-host` に新ホスト名を指定。終了値は0が検出なし、1が旧参照ありまたは指定先がない、2が検査不能。出力は既知の設定名・参照有無・件数に限定する。コメント等も拾うため実通信と区別し、動的な URL と端末の通信は別途確認する。

## 4. 本番の前に残ること

1. 試験用の初回登録は全件が対象になる架空 Free 入力に限った。実装時は対象となる入力、本人、プラン、削除、訂正、同じ入力の再送、認可を既存の保存経路と照合する。履歴全体を生成し直さない。
2. 生成スレッド作成後から推論開始までの中断と、推論開始後に結果が不明な場合の照合方法を決める。試験用 SQL のセッション変数は検証用。実処理への移植には、DB 接続が切り替わっても有効な担当確認が必要。
3. `astor_core.py` の感情メモのファイル追記と `astor_patterns.py` のローカル代替を見直す。コンテナ側での書込み拒否だけに頼らない。通知の出力は件数に限定し、識別子・例外本文を除く。実行終了コードだけで配信成功を判断しない。
4. クリーンなイメージのビルド、実際の同時取得、旧版からの更新、Web と端末、Plus・Premium、外部通知・決済、実データの利用条件と復旧手順を確認してから本番への適用を判断する。
