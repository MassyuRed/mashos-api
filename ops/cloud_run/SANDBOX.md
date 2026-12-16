# Emlis 検証プロジェクトでの初回確認

2026年12月16日。Google Cloud の検証専用プロジェクトを作成。Mash の実行画面で ACTIVE、請求は無効、有効なサービスの一覧は空、Cloud Shell で Docker のサーバー版を確認した。本番の通知用プロジェクトと Firebase は変更していない。プロジェクト番号、メール、請求先の情報は記載しない。

## 段階と目的

| 段階 | 何を確認するか | 進める条件 |
|---|---|---|
| プロジェクト作成 | 既存の通知や購入確認を扱うプロジェクトとは分離 | 検証専用であることを確認。ここまで完了 |
| Cloud Shell の Docker | 下記の5試験。テスト対象は架空の入力と起動確認だけ | ビルドと起動の結果を個別に確認。Google Cloud の請求設定の変更は不要 |
| 東京の Cloud Run | 実環境での起動、認証、ログ、設定、停止・復旧 | 費用と権限を確認後に別途実施。検証用の接続先だけを指定する |
| 本番 | 日記取扱条件と外部接続、履歴、購入、通知、切り戻し | 通し試験と契約条件を確認して判断する。今は Render を維持 |

## 実行する人向け

受け取った試験用 ZIP を展開せず、[Cloud Shell](https://shell.cloud.google.com/) の「︙」からホームへアップロードする。移行用のソースを含むため、他の人とは共有しない。ZIP をアップロードした端末で次を実行する。

```bash
python3 ~/Emlis-Check.zip
```

この ZIP は [shell_probe.py](shell_probe.py) を実行する。Docker がベースイメージ・OS パッケージ・Python 依存を外部から取得する。各テストコンテナは外部ネットワークなし、ホストのファイル共有なし、読取り専用のルート、専用の一時領域で実行する。Cloud Run の配備、イメージの外部公開、秘密情報の読取り、請求の変更、定時実行の登録は行わない。

| 出力 | 何を確認するか |
|---|---|
| db | [PostgreSQL 17 の同時取得](tests/test_claim_race.py)。別々の2接続を同時に待たせ、初回と期限切れ後で取得者が1人になり、古い担当の書込みが拒否されるかを確認。管理用の接続も一つ使う。空の試験用 DB で、スキップは不合格 |
| api | 実際のアプリを組み立て、内部でヘルス確認と未認証の履歴拒否を確認。その後、検証専用の HTTP 受付だけを起動。コンテナ内で GET /healthz が200、業務パスが404であることを確認 |
| worker | ワーカーと入力後処理を読み込み、起動条件を確認して終了。実際の待機中の仕事を取得しない |
| push | 配信対象版の定時処理を確認して終了。配信しない |
| daily | 日次集計対象版の起動条件を確認して終了。集計は行わない |

失敗した処理だけを再実行する例は `python3 ~/Emlis-Check.zip db api`。画面末尾の PASS、FAIL、件数だけを共有する。全件成功でも実際の Cloud Run への配備や利用許可は確定しない。コンテナは終了後に破棄し、ZIP と Docker のイメージやビルドキャッシュは端末に残り得る。他の作業のファイルやキャッシュを一括削除しない。

## 再作成する人向け

配備元3版の Git オブジェクトを用意する。履歴が浅い場合は [stage.py](stage.py) の TARGETS に指定されたコミット3つを取得してから作業する。アプリの現行作業フォルダをそのままビルドに渡さない。リポジトリのルートで実行する。

```bash
OUT="$(mktemp -d)"
python3 -B ops/cloud_run/shell_package.py "$OUT/Emlis-Check.zip"
python3 -B ops/cloud_run/sandbox_package.py api "$OUT/api.tar"
```

[作成処理](shell_package.py) は [検査済みの構成](sandbox_versions.json) に一致する [ビルド入力](sandbox_package.py) を使う。更新時は取り出した版、差分、依存の変更を確認し、試験を通した版だけを採用する。未登録のファイル、リンク、版の違い、書換えを検出したものを使用しない。入力の照合はファイル内容の同一性を調べるもので、署名による発行者の証明は行わない。

[検証用コンテナ](Dockerfile.sandbox) は Python 3.12、Linux amd64。API、ワーカー、通知、日次でそれぞれ70、66、50、56パッケージの版を固定。コンテナのベースタグ、OS パッケージ、取得する配布物のハッシュは未固定。ビルド済みの同一イメージを本番へ昇格する工程は別途必要。検証パッケージは [起動確認専用](sandbox_entry.py) で、日記受付や常駐処理は有効にならない。[DB 用コンテナ](Dockerfile.race) は独立した構成で起動する。

検証用プロジェクトの照会は認証済みの Cloud Shell などで、検証用の ID を明示して [project_check.py](project_check.py) を使う。既存2件の識別子を拒否し、出力から請求先番号とプロジェクト番号を除外する。

```bash
python3 -B ops/cloud_run/project_check.py --validation-project "$VALIDATION_PROJECT_ID"
```

有効化の候補10件は監視・短期認証・定時処理まで含む将来の構成。初回のローカル試験では有効化不要。終了値0は照会項目を満たした場合、1は不足または未確認、2は対象指定の誤り。権限や金額の保証はしない。

## 検証範囲

- [パッケージ検査](tests/test_sandbox_package.py) は同じ入力の再生成、余分なファイルや改変の拒否、重複した依存条件の矛盾を確認する。
- [起動検査](tests/test_sandbox_entry.py) は候補版で実際の子プロセスを使う。HTTP の待受けは模擬する。
- [実行手順の検査](tests/test_shell_probe.py) は Docker 呼出しを模擬し、スキップや失敗を成功としないことを確認する。
- [プロジェクト照会の検査](tests/test_project_check.py) は Google 側の応答を模擬する。試験中に認証情報や支払い情報を要求しない。

参考　[Cloud Shell のファイル操作](https://docs.cloud.google.com/shell/docs/uploading-and-downloading-files) ・ [Cloud Run の実行条件](https://docs.cloud.google.com/run/docs/container-contract) ・ [Docker のビルド入力](https://docs.docker.com/build/concepts/context/) ・ [Docker のネットワークなし設定](https://docs.docker.com/engine/network/drivers/none/)
