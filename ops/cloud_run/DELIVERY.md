# Emlis｜感情通知と本人の記録を分けた移行前試験

2026年12月17日、日本時間。隔離した手元の試験。Render の配備、Supabase のデータと定義、東京の環境、外部への通知は変更していない。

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
