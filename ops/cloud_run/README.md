# Emlis の Cloud Run 移行準備

2026年12月16日。実際の配備版を使い、既存サービスや外部の顧客データに接続せずに起動準備と中断時の挙動を検証する。ここにある SQL は隔離試験専用。Supabase の移行ディレクトリには入れない。

**前提**　Emlis は未リリースで一般利用者は0人。旧アプリの配布後の更新対応は不要。先に Web の初回公開用ビルドと外部から届くイベントの宛先を確認し、iOS・Android は各初回リリースまでに確認する。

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

### 変更候補を適用した起動確認

次のコマンドは抽出先の新しいフォルダだけに差分を適用する。元の Git ファイルには触れない。検証用イメージを作る場合も、対象フォルダだけを Docker に渡す。

```bash
OUT="$(mktemp -d)"
for role in api worker; do
  python -B ops/cloud_run/stage.py --candidate "$role" "$OUT/$role" || exit 1
  python -B ops/cloud_run/verify_dependencies.py "$OUT/$role" || exit 1
done
```

[verify_dependencies.py](verify_dependencies.py) は既に端末にあるライブラリから、各版の依存とその依存先だけを一時ディレクトリに集め、Python の通常の環境を無効にして起動確認する。収集用に packaging が必要。API 70、ワーカー66パッケージで通過した。OS のライブラリは端末と共有している。Docker の確認と両定時処理の完全な起動確認は残る。

- [ローカルへの複製を止める差分](no_local_data.patch) は、集約処理から日記のファイル追記と DB 障害時のファイル切替を除く。DB を読めない場合に空の値で上書きせず、エラー本文や利用者 ID を出さない。集約先の既存のメモ抜粋と非公開設定は維持。障害時に集約が反映されない分の再処理は別途必要。
- [通知設定の差分](push_settings.patch) は配信対象の全設定を確認してから送信する。取得失敗・欠落疑い・設定の型異常なら配信を保留。正常に取得でき設定行が存在しないと確認した場合のみ既定値を使う。実際の権限で行が見えること、件数ヘッダーとタイムゾーンは要確認。
- [定時処理の出力制限](cron_entry.py) は架空の処理専用で、単独起動は拒否する。件数の整合、部分失敗、結果不明を区別し、元の出力、例外、識別子を標準出力や標準エラーに出さない。部分失敗と結果不明は送信状況を照合するまで再実行しない。新しい定時処理候補の起動引数は空にしてある。実際の実行経路への組込みは未完了。

## 2. 試験の再実行

Python 3.12、pytest、API の通常依存、Node.js、PGlite 0.5.8 を用意。PGlite は作業端末内で動く PostgreSQL 互換の試験用データベース。`Q2_PGLITE_MODULE` はインストール先の絶対パスに置き換える。日次・配信の対象ファイルは Git の対象版から取り出す。外部から受け取った不明なソースは実行しない。

```bash
D="$(mktemp -d)"
mkdir "$D/push" "$D/daily"
for role in push daily; do
  case "$role" in
    push) rev=72f867ef110c7b33831cad55d68bc58db9182521 ;;
    daily) rev=599b153762a0c4627f7393b31858b137b9cae798 ;;
  esac
  for file in app.py astor_core.py astor_patterns.py; do
    git show "$rev:ai/services/ai_inference/$file" > "$D/$role/$file" || exit 1
  done
done
for file in api_cron_distribution.py report_distribution_settings_store.py; do
  git show "72f867ef110c7b33831cad55d68bc58db9182521:ai/services/ai_inference/$file" > "$D/push/$file" || exit 1
done
EMLIS_CRON_SOURCES="$D" Q2_PGLITE_MODULE=/path/to/node_modules/@electric-sql/pglite \
  PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -B -m pytest -p no:cacheprovider -q -rs ops/cloud_run/tests
```

| 試験 | 確認できる範囲 |
|---|---|
| [受付直後の中断](tests/test_initial_reply_stop.py) | 架空入力の HTTP 200 の後、生成開始前に子プロセスを強制終了。保存済み入力が残り、再起動後は通常・読取専用の両方で `NOT_CREATED`、再試行不可。通常完了なら同じ入力を二重に予約しても模擬推論・保存は各1回 |
| [復旧案](tests/test_recovery_model.py) と [試験用 SQL](tests/recovery_model.sql) | 入力と同じトランザクションで仕事を登録。保存の取消、入力削除、期限切れの引継ぎ、古い担当による開始・保存の拒否、二重完了拒否、推論開始後の再送禁止。初回生成と再読は既存の実装を使用 |
| [初回処理の引継ぎ](tests/test_admitted_recovery.py) | Free でスレッド作成の直後に強制終了。同じ入力、本人、プラン、実行記録、処理期限を照合。推論開始前だけ既存の処理を引き継ぐ。期限切れや矛盾は隔離し、削除・推論開始後は再送しない |
| [回答待ちへの引継ぎ](tests/test_paid_initial.py) | 初回質問の保存時に最初の担当権を解放。回答後は本人と現在の回答処理を照合。Plus 1問・Premium 3問、スキップ、途中終了、即時応答と再読を確認 |
| [保存先](tests/test_local_data.py)・[通知設定](tests/test_push_settings.py)・[出力](tests/test_cron_entry.py) | 変更候補の HTTP 応答を模擬。設定取得の途中失敗、通知オフ、時刻前、集約先の異常、識別子を含む出力を検査 |
| [同時取得](tests/test_claim_race.py) | 非 root、psycopg 3 と PostgreSQL 17 の実行ファイルがある場合に `EMLIS_TEST_PG_BIN` を設定すると実行。専用の空 DB を作り、Unix ソケットだけで2接続を競合させる。この端末ではソケット作成が拒否され未検証。単独セッションの結果とは分けて扱う |
| [定時処理](tests/test_cron_contract.py) | ファイルの識別子を照合して該当関数だけを実行。配信処理・期間の計算元・月次処理は模擬。実際の通知は発生しない |
| [梱包](tests/test_stage.py) と [接続先](tests/test_endpoints.py) | 版別の依存、混入防止、既存ディレクトリの保護、旧接続先、検査結果からの本文除外、圧縮された架空の配布物 |

## 3. 接続先の確認

```bash
python -B ops/cloud_run/check_endpoints.py --api . --web ../emlis-web --mobile ../Cocolon
python -B ops/cloud_run/check_endpoints.py --bundle ../emlis-web/.next/static --bundle ../emlis-web/.next/server
```

公開先が決まったらアプリ配布物も `--bundle` で1件ずつ渡し、各配布物での検出が必要な場合は `--require-host` に新ホスト名を指定。終了値は0が検出なし、1が旧参照ありまたは指定先がない、2が検査不能。出力は既知の設定名・参照有無・件数に限定する。コメント等も拾うため実通信と区別し、動的な URL と端末の通信は別途確認する。

## 4. 確認できた範囲と次の作業

- 試験用 DB では [基本](tests/recovery_model.sql) → [回答待ち](tests/paid_model.sql) → [初回処理の引継ぎ](tests/admitted_model.sql) の順で同じ定義を読み込む。3プランともこの組み合わせで試験した。テスト専用の一時テーブルが必要。実際の本人確認には使えないセッション変数で担当を模擬している。
- API 受付後に子プロセスを止める経路は Free で実施。Plus と Premium は保存直後に相当する架空入力から開始。回答を待つ間に最初の担当権が切れると止まる問題を試作の段階で再現し、初回質問を確定すると同時に担当を終了して解消した。推論はすべて模擬。Free の途中再開にはアプリ内部の処理を使用した。
- 本番コードには初回仕事の記録、担当の回収、再開専用の処理、書込みごとの本人・処理・権限の確認が必要。試験では対象を限定したため、実際のプラン変更、削除、同時更新、応答待ちでの障害と通知の重複には追加検証が必要。既存入力の一括再生成は行わない。
- Google Cloud に移す判断には、利用条件、クリーンなイメージのビルド、並行取得、API とワーカーの外部接続、定時処理、Web の初回公開用接続先、署名付きの外部通知と復旧手順の確認が残る。ストア配布の準備は各 OS の初回リリースと分けて進める。
