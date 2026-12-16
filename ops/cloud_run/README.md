# Emlis の Cloud Run 移行準備

2026年12月16日。実際の配備版を使い、既存サービスや外部の顧客データに接続せずに起動準備と中断時の挙動を検証する。ここにある SQL は隔離試験専用。Supabase の移行ディレクトリには入れない。

**前提**　Emlis は未リリースで一般利用者は0人。旧アプリの配布後の更新対応は不要。先に Web の初回公開用ビルドと外部から届くイベントの宛先を確認し、iOS・Android は各初回リリースまでに確認する。

**判断**　Google Cloud への移行準備を続ける。現行のままでは入力受付直後の API 停止で返事を失い得る。候補では、Free の入力画面が使う API から待機中の応答を返した直後にプロセスを終了しても、別の処理が対象を DB から発見し、返事を1件だけ保存・再読できた。隔離環境での試作段階。常駐処理への統合、実際の2接続、Docker、外部接続、利用条件の確認が残る。本番への配備には使わない。

| 処理 | Render の配備版 | この作業での確認 |
|---|---|---|
| API | `840c2559` | 起動用ファイルを抽出。アプリ組立、ヘルス確認200、未認証の本人履歴401、ピースの設定と主要経路をローカルで確認 |
| ワーカー | `840c2559` | 起動用ファイルを抽出。実行入口を確認。候補は架空の仕事を1件ずつ DB から取得。実運用のキューは未接続 |
| 5分ごとの配信 | `72f867ef` | 実際の配信処理に模擬の設定・送信先を接続。通知停止、設定の取得失敗、送信失敗、送信結果記録の失敗を区別 |
| 日次集計 | `599b1537` | 実際の日次処理を使い、通常日・月初の日曜、週次登録の失敗、月次の失敗、対象者取得の失敗を確認 |

停止中の問い通知は対象外。各対象の完全なコミット ID と依存ファイルの Git 識別子は [stage.py](stage.py) に固定した。一般販売、配信、クラウドの課金や権限を変更する処理は含まない。

**12月16日の結果**　隔離試験は重複のない2組で25件と96件、合計121件が通過。現行の不具合を再現する試験も含む。独立した2接続を同時に待たせる試験は、この端末でソケットを作れないため1件未実施。PostgreSQL 17.12 の未確定取引を複数プロセスで順に検証した2件は合計に含む。既存の Pydantic 廃止予告が各組に1回出た。4処理のローカル起動確認は別途実施した。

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
- `daily` と `push` も同じコマンドで抽出できる設計。今回、両版は GitHub から対象ソースと依存一覧を直接照合した。配備当時の Git オブジェクトを復元し、両方の起動を確認。旧配信版には当時未導入の Apple 通知署名検証用証明書は含まれない。配信の試運転指定でも候補取得に接続し得るので、本番用の環境変数を渡さない。

### 変更候補を適用した起動確認

次のコマンドは抽出先の新しいフォルダだけに差分を適用する。元の Git ファイルには触れない。検証用イメージを作る場合も、対象フォルダだけを Docker に渡す。

```bash
OUT="$(mktemp -d)"
for role in api worker push daily; do
  python -B ops/cloud_run/stage.py --candidate "$role" "$OUT/$role" || exit 1
  python -B ops/cloud_run/verify_dependencies.py "$OUT/$role" || exit 1
done
```

[verify_dependencies.py](verify_dependencies.py) は既に端末にあるライブラリから、各版の依存とその依存先だけを一時ディレクトリに集め、Python の通常の環境を無効にして起動確認する。収集用に packaging が必要。API 70、ワーカー66、通知配信50、日次集計56パッケージで通過した。OS のライブラリは端末と共有している。変更候補の起動コマンドは全て空にして、検証に限定した。

- [受付](initial_job_dispatch.patch)・[初回応答](initial_job_runtime.patch)・[ワーカー1回分](initial_worker.py) を試す。試験用 SQL が必要。一般公開 API に新しい開始・再開用 URL は設けない。
- [入力保存と通信のログ](submit_logging.patch) から、保存先の応答本文・再試行先のパス・例外本文等を除く。[比較試験](tests/test_submit_logging.py) は入力保存失敗、読出し再試行、件数取得失敗で従来と同じ応答・再試行回数を確認。全ての出力経路の検証は残る。
- [ローカルへの複製を止める差分](no_local_data.patch) は、集約処理から日記のファイル追記と DB 障害時のファイル切替を除く。DB を読めない場合に空の値で上書きせず、エラー本文や利用者 ID を出さない。集約先の既存のメモ抜粋と非公開設定は維持。障害時に集約が反映されない分の再処理は別途必要。
- [通知設定の差分](push_settings.patch) は配信対象の全設定を確認してから送信する。取得失敗・欠落疑い・設定の型異常なら配信を保留。正常に取得でき設定行が存在しないと確認した場合のみ既定値を使う。実際の権限で行が見えること、件数ヘッダーとタイムゾーンは要確認。
- [定時処理の出力制限](cron_entry.py) は架空の処理専用で、単独起動は拒否する。件数の整合、部分失敗、結果不明を区別し、元の出力、例外、識別子を標準出力や標準エラーに出さない。部分失敗と結果不明は送信状況を照合するまで再実行しない。[模擬の接続先で実関数を呼ぶ試験](cron_candidate.py) は両版の全実行対象ファイルのハッシュを検査する。実サービスを起動する設定は持たない。

## 2. 試験の再実行

Python 3.12、pytest、API の通常依存、Node.js、PGlite 0.5.8 を用意。PGlite は作業端末内で動く PostgreSQL 互換の試験用データベース。`Q2_PGLITE_MODULE` はインストール先の絶対パスに置き換える。直前の4件の抽出で作った `OUT` を使う。日次・配信の比較用ファイルは Git の対象版から取り出す。外部から受け取った不明なソースは実行しない。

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
EMLIS_CRON_CONTEXTS="$OUT" EMLIS_CRON_SOURCES="$D" EMLIS_STANDALONE_PG_BIN=/path/to/postgresql/17/bin \
  Q2_PGLITE_MODULE=/path/to/node_modules/@electric-sql/pglite \
  PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -B -m pytest -p no:cacheprovider -q -rs ops/cloud_run/tests
```

| 試験 | 確認できる範囲 |
|---|---|
| [受付直後の中断](tests/test_initial_reply_stop.py) | 架空入力の HTTP 200 の後、生成開始前に子プロセスを強制終了。保存済み入力が残り、再起動後は通常・読取専用の両方で `NOT_CREATED`、再試行不可。通常完了なら同じ入力を二重に予約しても模擬推論・保存は各1回 |
| [復旧案](tests/test_recovery_model.py) と [試験用 SQL](tests/recovery_model.sql) | 入力と同じトランザクションで仕事を登録。保存の取消、入力削除、期限切れの引継ぎ、古い担当による開始・保存の拒否、二重完了拒否、推論開始後の再送禁止。初回生成と再読は既存の実装を使用 |
| [初回処理の引継ぎ](tests/test_admitted_recovery.py) | Free でスレッド作成の直後に強制終了。同じ入力、本人、プラン、実行記録、処理期限を照合。推論開始前だけ既存の処理を引き継ぐ。期限切れや矛盾は隔離し、削除・推論開始後は再送しない |
| [回答待ちへの引継ぎ](tests/test_paid_initial.py) | 初回質問の保存時に最初の担当権を解放。回答後は本人と現在の回答処理を照合。Plus 1問・Premium 3問、スキップ、途中終了、即時応答と再読を確認 |
| [保存先](tests/test_local_data.py)・[通知設定](tests/test_push_settings.py)・[出力](tests/test_cron_entry.py) | 変更候補の HTTP 応答を模擬。設定取得の途中失敗、通知オフ、時刻前、集約先の異常、識別子を含む出力を検査 |
| [受付から初回応答](tests/test_dispatch.py) と [再開](tests/test_initial_job_runtime.py) | 実際の HTTP 経路と専用の保存関数を使用。受付・記録の直後と AI 呼出し以降の中断、応答消失、誤った担当、訂正、削除、本人の回答を確認 |
| [利用期限](tests/test_tier_dispatch.py) | [テスト用の読込み](tests/tier_fixture.py) で配備版の実効プラン判定と関連する7関数の更新を使用。架空の有効期限と状態を変えて確認 |
| [未確定の取引](tests/test_claim_prepared.py) | PostgreSQL 17 を単独モードで起動し、初回取得・期限切れ後の再取得・AI 呼出し開始時に未確定取引のロックを保持。次のプロセスで競合、別入力の進行、確定・取消時の違いを検証。新規の一時 DB のみ使用 |
| [同時取得](tests/test_claim_race.py) | 非 root、psycopg 3 と PostgreSQL 17 の実行ファイルがある場合に `EMLIS_TEST_PG_BIN` を設定すると実行。専用の空 DB を作り、Unix ソケットだけで2接続を競合させる。この端末ではソケット作成が拒否され未検証。単独セッションの結果とは分けて扱う |
| [配信・日次の全モジュール試験](tests/test_cron_candidate.py) | 実際の処理の外部境界を置換。配信結果と日次集計の件数・異常終了・個人識別情報の非出力を確認 |
| [定時処理](tests/test_cron_contract.py) | ファイルの識別子を照合して該当関数だけを実行。配信処理・期間の計算元・月次処理は模擬。実際の通知は発生しない |
| [梱包](tests/test_stage.py) と [接続先](tests/test_endpoints.py) | 版別の依存、混入防止、既存ディレクトリの保護、旧接続先、検査結果からの本文除外、圧縮された架空の配布物 |

## 3. 接続先の確認

```bash
python -B ops/cloud_run/check_endpoints.py --api . --web ../emlis-web --mobile ../Cocolon
python -B ops/cloud_run/check_endpoints.py --bundle ../emlis-web/.next/static --bundle ../emlis-web/.next/server
```

公開先が決まったらアプリ配布物も `--bundle` で1件ずつ渡し、各配布物での検出が必要な場合は `--require-host` に新ホスト名を指定。終了値は0が検出なし、1が旧参照ありまたは指定先がない、2が検査不能。出力は既知の設定名・参照有無・件数に限定する。コメント等も拾うため実通信と区別し、動的な URL と端末の通信は別途確認する。

## 4. 受付から返事が保存されるまで

[基本](tests/recovery_model.sql) → [回答待ち](tests/paid_model.sql) → [初回の引継ぎ](tests/admitted_model.sql) → [取得](tests/dispatch.sql) → [担当を限定した書込み](tests/initial_job_rpc.sql) を空の試験用 DB に順に適用する。既存の入力やスレッドがある DB には適用しない。テスト用のトリガーは既存データの訂正を妨げる可能性がある。

1. 入力と同じ取引で保留中の仕事を記録。API が既存の初回応答経路で対象を確定した場合だけ取得可能にする。確定が確認できるまで待機中の表示を返さない。確定済みで応答だけ失った場合は、ワーカーが続行できる。
2. ワーカーが1件分の担当権を取得する。本人、元入力、実効プラン、現在の試行を照合し、保存ごとに担当を確認する。取得後の変更や権限失効、取得上限到達は隔離する。取得上限3回は試験値。AI 呼出しの回数ではない。
3. 初回処理を記録した後の引継ぎは、Free で元の処理期限内かつ推論開始前の場合だけを実証した。送信開始後は結果を確認できるまで自動再送しない。Plus・Premium は保存済みの架空入力から開始し、即時の返事と問いの両方を試験した。
4. 問いを保存したら最初の担当を終了。回答時は別の保存関数を通し、サーバーで確認した本人と回答処理だけを書込み対象にする。試験では認証済みの本人を模擬。担当と本人の設定は書込み後に元の値に戻す。複数問・スキップ・途中終了は従来の試験用モデルで確認している。

## 5. 本番切替までの残件

- 入力保存後、初回応答の対象が確定する前に停止した場合、入力を保持し、誤って生成しない。対象未確定のまま残る分を安全に判定し、対象外の入力と区別して復旧する必要がある。過去の日記を一括で再生成しない。
- 既存スレッドの閲覧・訂正を維持できる DB 変更、ワーカーの常駐処理への組込み、有料プランの問いを出す途中での停止、送信済みか判別できない結果の照合、重複通知の防止を実装・検証する。
- PostgreSQL の2接続同時待機、実イメージのビルド、Google Cloud の検証先での4処理、外部接続・通知、障害復旧と切り戻しを確認する。試験時のストア未設定警告は外部の認証情報を渡していないために出る。実際の署名・購入確認には別の検証が必要。
- データ取扱条件を確認し、初回公開用 Web の接続先を照合する。iOS・Android はそれぞれの初回公開前に確認する。
