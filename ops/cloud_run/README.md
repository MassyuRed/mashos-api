# Emlis の Cloud Run 移行準備

2026年12月16日。実際の配備版を使い、既存サービスや外部の顧客データに接続せずに起動準備と中断時の挙動を検証する。ここにある SQL は隔離試験専用。Supabase の移行ディレクトリには入れない。

**前提**　Emlis は未リリースで一般利用者は0人。旧アプリの配布後の更新対応は不要。先に Web の初回公開用ビルドと外部から届くイベントの宛先を確認し、iOS・Android は各初回リリースまでに確認する。

**判断**　Google Cloud への移行準備を続ける。現行のままでは入力受付直後に API が止まると、返事を失い得る。試作では Free の日記と初回の予約が DB で確定した直後、保存完了を受け取る前に API を強制終了した。別プロセスのワーカーが対象を見つけ、返事を1件だけ保存し、後から読み返せた。Plus・Premium でも AI に送る前の中断から復旧できる条件を確認した。実環境への適用は保留。

| 処理 | Render の配備版 | この作業での確認 |
|---|---|---|
| API | `840c2559` | 起動用ファイルを抽出。アプリ組立、ヘルス確認200、未認証の本人履歴401、ピースの設定と主要経路をローカルで確認 |
| ワーカー | `840c2559` | 返事を作る処理と既存の集計を並行して待機。集計の取得先を模擬し、停止時の処理を確認。通常起動は無効 |
| 5分ごとの配信 | `72f867ef` | 実際の配信処理に模擬の設定・送信先を接続。通知停止、設定の取得失敗、送信失敗、送信結果記録の失敗を区別 |
| 日次集計 | `599b1537` | 実際の日次処理を使い、通常日・月初の日曜、週次登録の失敗、月次の失敗、対象者取得の失敗を確認 |

停止中の問い通知は対象外。各対象の完全なコミット ID と依存ファイルの Git 識別子は [stage.py](stage.py) に固定した。一般販売、配信、クラウドの課金や権限を変更する処理は含まない。

**12月16日の結果**　隔離試験は重複を除き206件通過、1件未実施。前回の121件を含み、現行の欠落を再現する試験も通過数に含めた。PostgreSQL 17.12 の未確定取引を複数プロセスで順に検証した2件は含む。この端末でソケットが作れなかったため、独立した2接続の同時競合は試していない。既存の Pydantic 廃止予告あり。4処理の起動確認は別途実施。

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

- [入力受付](atomic_save.patch)・[保存と再照会](initial_submission.py)・[初回応答](initial_job_runtime.patch)・[ワーカー](initial_worker.py)・[常駐処理](initial_worker_loop.patch) を試す。試験用 SQL が必要。一般公開 API に新しい開始・再開用 URL は設けない。
- [入力保存と通信のログ](submit_logging.patch) から、保存先の応答本文・再試行先のパス・例外本文等を除く。[比較試験](tests/test_submit_logging.py) は入力保存失敗、読出し再試行、件数取得失敗で従来と同じ応答・再試行回数を確認。全ての出力経路の検証は残る。
- [ローカルへの複製を止める差分](no_local_data.patch) は、集約処理から日記のファイル追記と DB 障害時のファイル切替を除く。DB を読めない場合に空の値で上書きせず、エラー本文や利用者 ID を出さない。集約先の既存のメモ抜粋と非公開設定は維持。障害時に集約が反映されない分の再処理は別途必要。
- [通知設定の差分](push_settings.patch) は配信対象の全設定を確認してから送信する。取得失敗・欠落疑い・設定の型異常なら配信を保留。正常に取得でき設定行が存在しないと確認した場合のみ既定値を使う。実際の権限で行が見えること、件数ヘッダーとタイムゾーンは要確認。
- [定時処理の出力制限](cron_entry.py) は架空の処理専用で、単独起動は拒否する。件数の整合、部分失敗、結果不明を区別し、元の出力、例外、識別子を標準出力や標準エラーに出さない。部分失敗と結果不明は送信状況を照合するまで再実行しない。[模擬の接続先で実関数を呼ぶ試験](cron_candidate.py) は両版の全実行対象ファイルのハッシュを検査する。実サービスを起動する設定は持たない。

## 2. 試験の再実行

Python 3.12、pytest、API の通常依存、Node.js 24.24.0、PGlite 0.5.8 を用意。PGlite は作業端末内で動く PostgreSQL 互換の試験用データベース。`Q2_PGLITE_MODULE` はインストール先の絶対パスに置き換える。直前の4件の抽出で作った `OUT` を使う。日次・配信の比較用ファイルは Git の対象版から取り出す。外部から受け取った不明なソースは実行しない。

Web の試験には [Web 検証版](https://github.com/MassyuRed/emlis-web/tree/3a10213d2a7879df3b51b836c687aac8537b7330) の作業ディレクトリを `EMLIS_WEB_CHECKOUT` で指定する。4ファイルの Git 識別子を照合して一時フォルダにコピーし、[変更候補](web_submission.patch) をコピーにだけ適用する。未指定ではこの試験を省く。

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
EMLIS_WEB_CHECKOUT=/path/to/pinned-emlis-web EMLIS_CRON_CONTEXTS="$OUT" EMLIS_CRON_SOURCES="$D" EMLIS_STANDALONE_PG_BIN=/path/to/postgresql/17/bin \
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
| [従来の二段階の予約](tests/test_dispatch.py) と [再開](tests/test_initial_job_runtime.py) | 比較用に [前回の差分](initial_job_dispatch.patch) を保持。予約確定前に停止すると未確定のまま残る。現候補では次の試験に移行 |
| [保存と再送](tests/test_atomic_save.py) | 保存確定直後の強制終了、完了通知の消失、予約失敗の復旧、同一キーの再送・内容の不一致・削除後の再送、自己理解入力、非公開と問い・通知の設定を確認。本人認証・AI・外部送信は模擬 |
| [Web から再送](tests/web_submission.mjs) | Web の送信関数、下書き管理、通信関数を Node 上で実行。応答消失、同じ画面での連打抑止、保存状態の確認後に入力に戻る操作、65秒後の再送を模擬。取り出した2通の送信番号と本文を候補 API に渡し、1件保存・初回応答・再読を確認 |
| [有料プランの再開](tests/test_paid_reclaim.py) | 初回記録直後に例外で中断。即時応答と問いを確認。本人の入力、参照履歴、利用権、訂正情報の変更、問いの発行後、AI 呼出し後を区別 |
| [常駐ワーカー](tests/test_initial_worker_loop.py) | 集計待機中の初回処理、停止通知後の取得抑止、処理中の猶予、打切り、障害時の待機とログを確認。停止通知は登録された関数の呼出しで模擬 |
| [既存の会話](tests/test_coexist.py)・[通常の AI に送らない場合](tests/test_safety_model.py) | 既存の会話を新規予約から除外し、再読・回答・簡単な訂正を確認。通常の生成を経ない完了は、本人向けの文を残す場合と本文を表示しない場合の両方で再送なし |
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

[試験用の DB](tests/test_recovery_model.py) では [基本](tests/recovery_model.sql) → [回答待ち](tests/paid_model.sql) → [初回の引継ぎ](tests/admitted_model.sql) → [取得](tests/dispatch.sql) → [担当を限定した書込み](tests/initial_job_rpc.sql) → [既存会話との共存](tests/coexist.sql) → [通常の生成を経ない完了](tests/safety_model.sql) の順に準備する。受付試験でさらに [入力保存と予約](tests/atomic_save.sql) と [再送の照合](tests/submission_key.sql) を適用する。試験用の一括予約トリガーをここで外す。既存 DB に適用しない。

1. **保存**　有効な初回応答経路で、日記と予約を同じ DB 取引で確定する。保存の返答を確認できない場合は1回だけ読み直す。再度の書込みはしない。読み直しも失敗したら HTTP 502 となり、保存済みの可能性が残る。通常のインポートや過去の入力には自動で予約を作らない。
2. **端末からの再送**　試験用 API は `Idempotency-Key` ヘッダーに小文字の UUID v4 を受け付ける。1回の新規投稿ごとに作り、その投稿の再送だけに使う。本人とキーが同じ場合、内容、指定時刻、通知希望等を照合し、同じなら初回の保存 ID と日時を返す。本文、非公開設定、通知希望等が異なる場合や削除後は HTTP 409。入力を削除すると内容の照合値も消し、再登録を防ぐ記録を残す。登録者の削除でその記録も削除する設計。キーなしでは独立した再送同士を区別できない。
3. **予約のみ失敗**　日記の保存を優先する。予約を確かめられなければ作成中と表示しない。登録エラー時に入力 ID・照合値・プラン・期限を残せた場合だけ、試験用の `recovery_model.repair` を本人と入力に限定して呼べる。本人、入力、権限、会話や予約の有無を検査し、一度だけ予約を作る。期限は仮に5分。自動で実行する設定はない。復旧記録も失敗した分を全日記から推定しない。
4. **生成**　ワーカーは1件ずつ担当を取得し、本人、元入力、実効プラン、現在の試行を確認する。初回記録後は元の期限内で AI 送信前に限り再開する。取得上限3回は試験値で、AI 呼出し回数を表さない。送信開始後は自動再送しない。問いを保存した時点で最初の担当を終了。回答には本人と対象を確認する別の保存関数を使う。
5. **停止**　集計と初回処理の両方に停止を伝える。新しい仕事の取得を止め、進行中の処理を待つ猶予は試験値7秒。中断した作業を成功扱いしない。2プロセスの試験は API 停止後にワーカーを起動し、共通の PGlite に順番に接続した。DB の同時接続試験とは分けて扱う。

## 5. 本番切替までの残件

- Web の試作は同じページ内の下書きが維持されている場合に限る。確定後の新規投稿、編集、アカウント変更、下書き期限切れでは別のキーになる。ページ再読込み・端末再起動時はキーを失う。実際の Web ビルド、画面遷移、履歴からの保存確認、削除・再送を確認。iOS・Android は各初回公開前に対応。実通信・プロキシのヘッダー通過、保存が不明なときの画面表示、照合記録の保持期間を確認する。API の対応が先。ヘッダーを無視する旧版へ再送してはならない。
- 保存直後に停止した場合、返事以外の通知・集計が開始されていない可能性がある。再送では二重に開始しないため、必要な後処理を個別に照合して補う。予約失敗の検出・復旧、AI 送信後の結果不明、通知の重複を扱う手順を整える。
- 実際のテーブル定義・権限・既存の重複・再生成を伴う訂正・同時回答を確認し、DB 変更と切り戻しを別途設計する。実際の2接続、継続負荷、同期処理中の停止を試験する。
- Docker でのビルドと Google Cloud の検証先での4処理、外部接続、署名、購入確認、障害復旧と切り戻しを検証する。ストア未設定の警告は外部の認証情報を渡していないために出る。日記の取扱条件・ログと初回公開用 Web の接続先を確認する。
