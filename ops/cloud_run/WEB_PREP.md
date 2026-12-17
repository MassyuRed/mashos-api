# Web の送信が途中で止まったときの確認と再開

対象は [Emlis Web の検証版](https://github.com/MassyuRed/emlis-web/tree/3a10213d2a7879df3b51b836c687aac8537b7330) に [移行候補の差分](web_submission.patch) を適用した隔離コピー。Web 本体・配信先・本番 DB への反映は行っていない。

## 利用者から見える動き

| 状況 | 画面と保存の扱い |
|---|---|
| 送信前 | 通常の下書きはこれまでどおりメモリ内だけ。送信時の端末保存と期限を画面で案内する。送信番号・時刻・本文・感情・強さ・分類・今回の通知設定の暗号化と再読が済むまで、保存要求を出さない。 |
| 送信の結果が不明 | 以前の画面に戻ったときも、再読込みやブラウザ再起動後も、自動で送らない。同じ人が同じブラウザで開くと確認待ちの内容を復元し「保存状態を確認する」を表示する。 |
| 履歴で確認 | 本人の新しい順の50件を読み、UTC の時刻がミリ秒まで同じで、本文・行動欄が一致する1件に絞る。感情と強さ、分類、非公開設定も照合。1ミリ秒未満の差、重複、次のページに同時刻の行が残り得る場合は保存済みと決めない。 |
| 履歴で確認できない | 履歴取得の失敗時はもう一度確認できる。該当行が見つからないだけでは保存失敗と決めない。「再送前に内容を確認する」の後に「同じ番号で再送する」を選んだときだけ、同じ内容を送る。送信番号を外した再送や編集中の内容への使い回しはしない。 |
| 保存成功・削除 | 保存成功と履歴照合成功で端末の確認待ちを消す。本人が Web の履歴で該当記録を削除した場合も、時刻・本文・行動欄・非公開設定・カテゴリ・感情と強さを照合して消す。別の記録でいずれかが違えば保持する。確認待ちにサーバーの日記 ID はない。別端末での削除は即時検知できず、同じ番号での再登録は API 側で拒否する。 |
| 競合・期限切れ・認証エラー | HTTP 409 は再送を止め、削除・期限切れ・番号の不一致の可能性を伝える。401・403 は認証の確認を促す。400・422 は確認待ちを消して入力を修正できる。旧版への切り戻し用 API の 503 は保存結果不明として扱う。 |
| 自分で破棄 | 「端末の確認待ちを消去」は未保存の内容が消えることを確認してから実行する。サーバーの記録は消さない。新しい入力を始める前に、保存済みの記録がないか履歴を確認する。 |

## 端末とサーバーの境界

- 送信番号は UUIDv7。発行時刻を最初の送信時刻に合わせる。端末では48時間以上経過、または5分を超える未来の番号を使用しない。保存受付の最終判定は DB の時計に従う。端末側の期限判定と消去は次のアクセス時に行う。ブラウザが閉じている間の物理消去を保証しない。
- 同一配信元につき確認待ちは1件。Web Locks で複数タブの操作を直列化する。IndexedDB に置くのは書き出し不可の AES-GCM 鍵、初期化ベクトル、暗号文。本人と認証先を追加認証データに使い、日記本文・利用者 ID・送信番号を平文で保存しない。ログアウトとアカウント切替で消去を試みる。端末保存が利用できない場合は送信を止める。
- 暗号鍵も同じブラウザにあるため、同一配信元で動く不正なコードや、ログインしたまま第三者が使える端末には別途対策が必要。共有端末、ブラウザによるデータ削除、プライベートブラウズ、別端末・別の配信元への移動では復元を保証できない。設定が認証先を変える場合も自動復元しない。
- 送信番号だけで保存を問い合わせる本人用 API は未導入。履歴には当時の通知設定や送信番号がないため、端末をまたいだ完全な同一性の判定はできない。新しい番号で同じ文章を入力し直せば別件になる。旧 API が番号を無視する構成には接続しない。

## 隔離で実行した確認

- [Web の送信と再開](tests/web_submission.mjs) は JS の実行環境を作り直し、手動再送の番号・本文・時刻の一致を検査。端末保存とロックを [試験用の代替処理](tests/web_storage.mjs) に置き換え、暗号は Web Crypto を使用。別人、内容変更、48時間経過、409、保存機能の欠落、別の記録と該当記録の削除を確認した。取得した2要求を [候補 API と隔離 DB](tests/test_atomic_save.py) に渡し、保存・初回応答は各1件。
- [旧 API へ戻した場合](tests/web_rollback.mjs) は東京、ロサンゼルス、UTC で履歴日時を照合。503 の後、確認を挟むまで重ねて送信せず、番号を外す経路も使わなかった。
- [ブラウザ再起動](tests/web_storage_browser.mjs) では外部通信を止め、実際の Chromium の IndexedDB・Web Locks・Web Crypto を使用。競合する2操作のうち1件だけを保存し、ブラウザプロセスを終了した後、同じ一時プロファイルで開き直した。元の内容・送信番号を復元し、異なる本人の復号拒否、確認後の消去、アカウント切替とログアウト時の消去を確認した。認証イベントは模擬。試験後にプロファイルを削除した。
- [入力画面の操作](tests/web_submission_screen.mjs) では指定版の React コンポーネント `HomeRecords` と `MemoField` を Chromium で描画した。通知をオフにして送信、503、ページ再読込み、履歴確認、同じ番号での手動再送、別件の履歴一致による確認、409 後の再読込みを操作した。初回送信から再読込みまで送信は1回、履歴が一致したときも追加送信0回。認証、API 応答、画面間の移動先を模擬し、CSS と全体ナビゲーションは対象外。
- 運用前には実際の HTTPS 配信元、ホーム画面への追加、対象のブラウザと OS、実際のログイン、送信番号を通すプロキシ、保存・履歴照合・削除の画面遷移を、専用の検証アカウントで確認する。実利用者の入力を試験に使わない。

## 検証用 Web のビルドと接続先

指定版のビルド対象132ファイルと試験用15ファイルを照合した。Node.js 24.24.0、Next.js 16.5.1 で依存を準備し、接続先には試験専用の架空ホストを指定した。送信・復元の差分だけを適用した場合は静的ページ32件、既存試験16件が通過。ただし、サーバー用 JavaScript 2ファイルとソースマップ2ファイルには、公開プロフィール取得時の旧 Render の既定値が残っていた。

[公開プロフィールの接続先を統一する差分](web_profile_destination.patch) を併用した。本人の画面・公開プロフィール・共有画像が参照する API の配信元を `NEXT_PUBLIC_EMLIS_API_URL` に統一。接続を有効にするビルドで URL が未設定、または `MASHOS_PUBLIC_API_BASE_URL`・`MASHOS_API_BASE_URL` の設定と食い違う場合はビルドが止まる。両方を適用した結果、静的ページ32件の生成と試験18件が成功した。サーバー向け663ファイル、ブラウザ向け84ファイルを走査し、両方に試験ホストがあり、旧 Render は0件だった。外部サービスへの実ログインや利用者データの送受信は行っていない。

### 再実行

リポジトリ直下で、Web の指定版を取得済みのディレクトリに `EMLIS_WEB_CHECKOUT`、PGlite 0.5.8 に `Q2_PGLITE_MODULE` を設定する。Node.js 24 と、ブラウザ試験には Playwright のパッケージディレクトリ `EMLIS_PLAYWRIGHT` と Chromium の実行ファイル `EMLIS_CHROMIUM` を用意する。

```sh
set -eu
python -B -m pytest -p no:cacheprovider -q \
  ops/cloud_run/tests/test_atomic_save.py::test_web_resubmission \
  ops/cloud_run/tests/test_key_rollback.py::test_web_rollback_503_keeps_key

OPS="$PWD/ops/cloud_run"
CHECK=$(mktemp -d)
mkdir -p "$CHECK/app/app"
for file in client.ts records-api.ts record-session.ts records.tsx
do
  cp "$EMLIS_WEB_CHECKOUT/app/app/$file" "$CHECK/app/app/$file"
done
(
  cd "$CHECK"
  patch -p1 --batch --forward --fuzz=0 -i "$OPS/web_submission.patch"
  node --disable-warning=ExperimentalWarning "$OPS/tests/web_storage_browser.mjs"
)
```

Web 全体のビルドは、上記の4ファイルの試験とは別に、指定版のクリーンな隔離コピーで行う。下記の `WEB_COPY` はその作業用ルート、`OPS` は API リポジトリの `ops/cloud_run` の絶対パス。依存パッケージとフォントの取得が必要な場合がある。本番用の設定・鍵は渡さない。

```sh
(
  cd "$WEB_COPY"
  patch -p1 --batch --forward --fuzz=0 -i "$OPS/web_submission.patch"
  patch -p1 --batch --forward --fuzz=0 -i "$OPS/web_profile_destination.patch"
  npm ci --ignore-scripts --no-audit --no-fund
  export NEXT_PUBLIC_EMLIS_API_URL=https://emlis-api-test.invalid
  npm run build
  node --test tests/*.test.mjs
  node "$OPS/tests/web_submission_screen.mjs"
  python -B "$OPS/check_endpoints.py" --bundle .next/server --bundle .next/static --require-host emlis-api-test.invalid
)
```

<a id="login-rehearsal"></a>
## 12月17日　認証、保存の確認と再読

[移行候補の組み立て](stage_login.py)は、従来のAPI候補と復旧用APIに対し、旧入力を停止する差分と[確認済みのセッションを再利用する期間の修正](login_expiry.patch)を適用する。[東京でのWeb接続試験](login_bundle.py)と[APIの復旧試験](#tokyo-rollback)の両方にこれらの差分を含めた。

- [試験用DBとAPI](tests/login_store_check.py)では、架空の2人で保存と履歴取得を17回確認した。本人が同じ番号で再送すると同じ記録IDを返し、内容の不一致・期限外の送信番号・終了した旧入力は拒否した。別の人が同じ送信番号を使ってもその人の記録として独立して保存した。ここでは認証結果とDBへの通信を試験用に置き換えた。
- [Supabase AuthとPostgRESTを使った試験](https://github.com/MassyuRed/mashos-api/actions/runs/49953900868/job/153972242106)では、外部と通信できないコンテナでSupabase Auth、PostgREST、認証用と記録用のPostgreSQL 17、2経路のFastAPIを起動した。実行中に発行した試験専用の鍵だけを使用した。保存処理が成功した直後に中継でエラーを返すと、APIは送信番号の記録を1回読み直して復旧した。認証情報の更新とAPIの作り直しを挟んで再送しても、記録・初回応答の予約は各1件、後続処理の予約は6種類各1件。Freeの本人には保存した1件、Plusの別人には0件が返った。本人のログアウト後、同じ認証情報での更新は拒否された。
- [有効期限の試験](tests/test_login_expiry.py)では、本人確認が済んだ場合だけ、確認結果の再利用期間を認証側の期限までに制限した。期限が読めない場合は再利用しない。認証の可否と本人IDは認証サーバーの応答に従う。移行用・復旧用の2通りで確認した。上記の実認証ソフトでは別人のログインを維持したまま16秒の期限が切れるのを待ち、保存と履歴がともに401、DBへの追加要求が0件であることを確認した。
- ログアウト直後に発行済みの全アクセス権が失効するという判定はしていない。実際のWeb画面は別の試験で検査した。ホスト型Supabase、東京のCloud Run、実端末を一緒に使った確認、外部への通知・推論・決済、本番切替は含まない。

[隔離実行の定義](../../.github/workflows/emlis-login-local.yml)は移行準備ブランチで自身のファイルを変更したときに限り動く。Google Cloudの権限は付けない。DB接続先、実ユーザー、鍵を指定しない。手元のAPI試験は上記の依存とPostgreSQL 17、psycopgを用意し、一般ユーザーで次のように実行する。

```sh
export EMLIS_TEST_PG_BIN=/path/to/postgresql17/bin
python -IB ops/cloud_run/tests/login_store_check.py
PYTHON_DOTENV_DISABLED=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -IB -m pytest -p no:cacheprovider -q ops/cloud_run/tests/test_login_expiry.py
```

## 12月17日　東京の試験結果

[東京での実行](https://github.com/MassyuRed/mashos-api/actions/runs/49955769669/job/153982352415)で、[ログイン試験用の構成](login_bundle.py)にSupabase AuthとPostgRESTを同梱し、試験専用のCloud SQLに別々の認証用・記録用DBを用意した。[受け付けた要求](login_entry.py)の結果を別の読み取り専用接続から照合し、30秒後にも同じ件数を確認した。架空6人、ログイン11回、保存要求4回、履歴取得10回、ログアウト1回。記録と受付が各3件、初回応答の予約3件、後続処理の予約18件。保存直後の最初の結果をエラーに置き換え、同じ記録を再読して復旧した。Webが同じ番号で再送した条件でも重複はなかった。

[試験の終了処理](tokyo_login.py)は日本時間11時25分06秒までに完了。今回の試験専用設定は再使用しない。実際のWeb配信先、本番Supabase、本番への反映と長時間運転は別に確認する。

<a id="precommit-overlap"></a>
## 12月17日　保存確定の直前に旧版と新版へ同時に接続

[確定前の停止試験](tests/rollback_overlap.py)は、東京試験に使う2通りのAPIを別々のプロセスで動かす。手元のPostgreSQL 17.12に今回限りの検証用クラスタを作る。外部のDBは指定できない。

新版が記録、送信番号の受付、初回応答の依頼、後続処理の予約6件を作成し、まだ確定していない時点で処理を止める。復旧用の旧版から参照できる履歴は本人の既存1件、別人0件。同じ番号による再送を旧版は503で拒否した。

| 新版で止めていた保存 | 確定後または中断後の状態 | 新版で同じ番号を再送した結果 |
| --- | --- | --- |
| 続行して確定 | 本人の履歴2件、受付1件、依頼1件、予約6件 | 元の記録IDを返し、各行の日時を含め変更なし |
| 試験用のDB接続だけ切断 | 保存要求は500。未確定分はすべて取り消され、既存の履歴1件のみ | 1回目で保存し、2回目は同じIDを返した。最終件数は通常確定と同じ |

この500は試験用のDB接続とAPIを直接つないだ場合の応答。Webの画面、実際の接続先やGoogle側の通信断は別に確認する。

[処理が中断した場合](tests/test_post_dispatch.py)の別試験では、Free・Plus・Premiumの各プランで送信開始後、受領後、保存確定後を区別した。保存済みなら同じ本文を再読し、結果不明なら元の試行期限後も再送しない。初回応答の引き継ぎ、取り消し、通知の復旧条件などに関する追加試験62件が合格した。

### 確定前の停止試験を手元で再実行する

Linuxの一般ユーザーでPython 3.12、検証用アーカイブの `requirements.txt` にある依存関係とPostgreSQL 17の実行ファイルを用意する。APIリポジトリ直下から実行する。アーカイブの照合値と一時DBの場所を確認し、両方の試験後にDBを停止して削除する。Googleの権限は使わない。

```bash
(
  set -eu
  tmpdir=$(mktemp -d)
  trap 'rm -f "$tmpdir/rb.tar"; rmdir "$tmpdir"' EXIT
  python3 -IB ops/cloud_run/rollback_bundle.py "$tmpdir/rb.tar"
  EMLIS_TEST_PG_BIN=/path/to/pg17/bin python3 -IB ops/cloud_run/tests/rollback_overlap.py "$tmpdir/rb.tar"
)
```

<a id="tokyo-rollback"></a>
## 12月17日　東京でAPIを更新し、旧版へ戻して処理を再開

**[東京の実行](https://github.com/MassyuRed/mashos-api/actions/runs/49960583138/job/153997432801)で4段階とも合格。** 検証用のCloud Runサービス1つに[2通りのAPI](rollback_bundle.py)を用意した。1つの配備イメージに現行版を基にした復旧用コードと移行候補のコードを同梱し、設定に応じて別々のソースを起動した。[通信の切り替え](tokyo_rollback.py)では同じサービスの別の版に通信を100％割り当てた。各段階でサービスの識別子、配分、実際に応答した版の識別子と実装を照合し、匿名の呼び出しが拒否されることも確認した。

| 確認時刻（日本時間） | 接続先 | 試験結果 |
| --- | --- | --- |
| 11時53分06秒 | 旧版 | 既存の架空記録を本人は1件、別人は0件取得 |
| 11時53分35秒 | 新版 | もう1件を保存。初回応答の依頼を担当が取得し、AIへ送る直前で停止。別の担当は同時取得できなかった |
| 11時54分03秒 | 同じ旧版 | 本人は2件、別人は0件。送信番号付きの再送と新規入力はともに503。記録、受付、依頼、後続予約の照合値に変化なし |
| 11時54分45秒 | 同じ新版 | 再送は元の記録IDを返した。最初の担当の期限60秒が過ぎてから次の担当が同じ依頼を取得し、応答1件を確定して再読。次の取得は0件 |

[記録の確認](rollback_entry.py)と[処理の回収](rollback_pending.py)では試験用Cloud SQLのPostgreSQL 17を使い続けた。記録2件、送信番号の受付1件、初回応答の依頼1件、後続予約6件。担当の取得は2回、試験用の応答生成は1回、確定した応答も1件。後続予約は内容を照合し、実行していない。[GitHubの事前試験](https://github.com/MassyuRed/mashos-api/actions/runs/49960583138/job/153994564334)と東京実行のソース照合値は `502247e884e90542c52c0c92a15e255cf7673bdb1bfa7637bda6bad8bc7d90a5`。

**運用条件**　[復旧用の変更](rollback_key_guard.patch)がある旧版を使う。送信番号を外して再送しない。DB全体を巻き戻さず、新形式の依頼を処理する仕組みを維持する。本人確認、APIとDBをつなぐ処理、生成結果は試験用。初回応答の処理は試験用サービスの中で実行した。独立ワーカーの版変更、外部AIの呼び出し中の切り替え、本番Supabase、実際のWeb画面や端末は今回の東京試験の範囲外。

**終了処理**　11時57分20秒までに準備ジョブ、サービス、DB、専用パスワード、配備イメージを削除した。[設定手順](rollback_trial_setup.py)が許可した実行は終了。検証プロジェクトの更新権限は13時38分49秒まで。権限の定義と期限付きの設定は残る。共通権限の期限は延長していない。Renderの稼働4件の版と停止中1件の状態は試験前と一致した。
