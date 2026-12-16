# Emlis｜感情通知と本人の記録を分けた移行前試験

2026年12月17日、日本時間。手元・GitHub・東京の検証用プロジェクトで架空データを使用。Render の配備、Supabase のデータと定義、外部への通知は変更していない。旧設定の保存欄は移行時に維持する。

## 現在の入力と旧データの区別

- 「今回だけ感情通知を送らない」は他の人への通知を止める。本人の記録は残る。Web の `send_friend_notification` とアプリの `send_emotion_notification` の両方を検査する。
- 旧シークレットメモの変更処理を撤去した。移行候補は旧変更要求と、旧設定を明示した新規保存を 410 で終了する。通常の記録として黙って保存しない。切り戻し候補では再送番号付きの保存拒否も維持する。
- 本人の履歴と保存済みの印を読む処理、旧版からの履歴検索条件は維持する。保存処理・グラフ・ピース配信等が旧列を参照している。列の削除やデータの書き換えは含まない。
- 12月16日の東京の試験では、通知しない場合に旧設定も付けた入力があった。その結果だけでは現行の通知オフを証明できない。過去の試験を再現する場合のみ当時の入力と照合条件をコミット ced900f4 から復元する。現在の試験用には [6条件](tests/test_tokyo_diary_flow.py) と [HTTPS 用の組み立て](stage_delivery.py) を使う。過去の試験イメージを配備に使わない。

## 結果

| 試験 | 結果 |
| --- | --- |
| [保存と旧操作](../../ai/tests/contract/test_emotion_notification_independence.py)、経路一覧、通知設定、履歴とグラフなど | 108件通過。旧設定の有効化を拒否し、通常入力で通知のどちらの項目名も受け付けた |
| [移行と切り戻しのAPI](tests/test_retire_input_secret.py) | 2件通過。別プロセスで各版に旧変更・保存要求を送った。保存処理の呼び出しは0件 |
| Free・Plus・Premiumで通知する／しない | 6件通過。全件で本人の入力と模擬の返事を1件ずつ再読。送る場合は許可した相手1人だけ、送らない場合は通知一覧、Web通知予約、アプリ通知予約が各0件。中断・再送後に重複なし |
| [HTTPS 照合](tests/delivery_https.py) | 変更前後と全件対象外の計7状態 × 画面3期間・更新確認1件・PDF用3期間を照合。49応答が従来の[基準値](delivery_oracle.json)と一致。別の配信元、認証なし、不正な認証情報、書き込みを拒否 |

ブラウザの画面と保存したPDFは別途Web側で確認した。認証・プラン・日時・PostgREST の通信、AI応答、通知先は試験用。PostgreSQL 17 の読み取りは別の読み取り専用接続。外部データ、東京の入口、実機での検証は含まない。

## 12月17日の東京接続に向けた事前確認

[検査対象](https://github.com/MassyuRed/mashos-api/commit/376fa4126af93e44bb36e0ac501cbc7b4ae05ab3)を [GitHub の隔離環境](https://github.com/MassyuRed/mashos-api/actions/runs/49928720946/job/153886267255)で実行し、8時12分35秒に終了した。ここでは Google への接続はない。手元と検査用ソースの照合値が一致した。事前の権限と削除手順等の模擬試験46件も通過。

- [準備処理](delivery_entry.py)は試験用 PostgreSQL 17 に変更前、編集後、削除後、旧設定の値を直接付けた状態、全件が集計対象外の状態を作る。外からの書換え口はなく、処理中の入れ替わりは前日の[自動再集計試験](REFRESH.md)で検査した。
- [照合処理](delivery_checks.py)は各状態で今日・週・月、更新の判定、PDF用の3期間を読み、35応答の内容と件数を手元のWeb試験の基準値と照合した。認証がない場合や不正な認証、許可されない配信元、未知の状態、書き込みも検査した。
- [Chromeでの通信](delivery_browser.py)では、検査用ページから変更前と削除後に「今日」の画面用と「月」のPDF用を再取得した。通信前の配信元の確認、件数が2件から1件・6件から5件へ変化すること、更新番号が変わることを照合。ブラウザは実行端末上の中継に接続する。Googleの認証情報はブラウザに渡さない。
- 東京の確認には検証用の Cloud Run ジョブ1件・サービス1件と専用の Cloud SQL 1台だけを使う。起動時は別の検証環境、既存の試験対象、未承認の試行を拒否する。検証環境の Google Cloud 権限を設定する際は、Cloud Shell の既定プロジェクトが未設定でも、アクセス可能なプロジェクトから対象のIDが事前の照合値に一致するものを1件だけ選ぶ。既定値を書き換えない。
- この試験には配布用Webそのもの、完成したPDFの描画、実アカウント、本番Supabase・外部AI・実送信を含めない。実際のWeb移行候補の画面とPDFは手元で確認している。

## 東京の実行結果

[12月17日8時16分59秒〜8時30分37秒](https://github.com/MassyuRed/mashos-api/actions/runs/49928720946/job/153890148517)に承認された1回を完了した。準備処理と読み取り用サービスは同じイメージ `sha256:b0ddb158904d7d8819c547892fb6aa937e120f8d0abb0237e0f42955075b0496`。事前試験と東京で使用したソースと依存パッケージ一覧の照合値も一致した。

| 日本時間 | 確認したこと |
| --- | --- |
| 8時27分03秒 | 専用のCloud SQLが起動。8時27分36秒に入力の準備を終え、8時27分42秒に準備ジョブを削除 |
| 8時28分07秒 | Googleの呼び出し認証のない要求を拒否。架空のアプリ認証だけでも拒否 |
| 8時28分16秒 | 5状態で35応答を照合。変更前と編集後は今日2・週3・月6件。削除時と旧設定付きは1・2・5件。全件対象外のときは0件 |
| 8時28分18秒 | Chromeの検査用ページから中継して今日の画面用と月のPDF用を取得。削除後に2件から1件、6件から5件へ変わり、更新番号も変わった |
| 8時28分26秒 | 読み取りサービスを削除。検査前後の版は同じ |
| 8時30分30〜35秒 | 専用DBの消滅、専用パスワードと実行イメージの削除を確認 |

検証用の権限のうち今回追加した分は10時14分42秒まで。既存の共通権限は延長していない。実際の請求額は未確認。Renderの4処理の稼働版は試験前後で一致。実際のWeb画面とPDF出力は同じ試験用処理を手元で動かして別に9通りを照合した。東京側で配布用Webや実アカウントを動かした試験には含めない。

## 手元での再実行

Git履歴全体を取得した作業コピーで、Python 3.12、APIの試験依存、psycopg、PostgreSQL 17、OpenSSL と PGlite を用意する。EMLIS_TEST_PG_BIN は PostgreSQL 17 の bin、Q2_PGLITE_MODULE は PGlite のモジュールを絶対パスで指定する。作業コピーに配備用の環境変数や秘密情報を置かない。

```sh
set -eu
export PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
python -B -m pytest -p no:cacheprovider -q ops/cloud_run/tests/test_retire_input_secret.py ops/cloud_run/tests/test_tokyo_diary_flow.py
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
export EMLIS_DELIVERY_STAGE="$scratch/stage"
export EMLIS_TEST_LOCAL_CERT="$scratch/cert.pem" EMLIS_TEST_LOCAL_KEY="$scratch/key.pem"
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=127.0.0.1 -addext subjectAltName=IP:127.0.0.1 -keyout "$EMLIS_TEST_LOCAL_KEY" -out "$EMLIS_TEST_LOCAL_CERT"
python -B ops/cloud_run/stage_delivery.py "$EMLIS_DELIVERY_STAGE"
python -B ops/cloud_run/tests/delivery_https.py
```

組み立て時に旧試験のアーカイブと5ファイルの変更内容のハッシュを確認する。試験用ディレクトリに配備用の Dockerfile を含めない。Web側の追試を続ける場合は上のシェルを終了する前に同じ試験用ディレクトリと証明書を使う。
