# Emlis 検証プロジェクトでの初回確認

2026年12月16日。Google Cloud の検証専用プロジェクトを作成。作成直後は請求未接続。認証の初期設定より前に Mash の Cloud Shell で対象 ID と ACTIVE、請求先の接続 True、有効サービスの一覧は空、完了表示を確認した。この時点で Docker は使用可能。Cloud Run は未有効だった。請求先の接続と、クレジット残高・利用料の確認は別に扱う。本番の通知用プロジェクトと Firebase は変更していない。プロジェクト番号、メール、請求先の情報は記載しない。

## 段階と目的

| 段階 | 何を確認するか | 進める条件 |
|---|---|---|
| プロジェクト作成 | 既存の通知や購入確認を扱うプロジェクトとは分離 | 検証用の作成完了 |
| GitHub Actions の Docker | 2接続の競合と4処理の起動を隔離して検証 | [5件すべて通過](https://github.com/MassyuRed/mashos-api/actions/runs/49725337322)。Cloud Shell での再実行は不要 |
| GitHub から Google への照会 | 専用の実行元、検証先の一致、実効権限 | [12月16日15時27分に成功](https://github.com/MassyuRed/mashos-api/actions/runs/49733144070/job/153209653463)。配備には別の権限が必要 |
| 東京の Cloud Run | 検証先での非公開起動と削除 | [4件すべて成功](#東京での初回起動試験)。処理間の連携、ログの詳細と復旧は未検証 |
| 本番 | 日記取扱条件と外部接続、履歴、購入、通知、切り戻し | 通し試験と契約条件を確認して判断する。今は Render を維持 |

## GitHub から検証先を読み取る手順

**12月16日15時27分（日本時間）に[同じ版の再実行](https://github.com/MassyuRed/mashos-api/actions/runs/49733144070/job/153209653463)で接続を確認。** Mash が Cloud Shell で初期設定を実行し、華恋が検証用環境だけに接続先番号を非公開登録した。Google が認証を受け入れ、検証対象の番号、ID、表示名が一致し、状態は ACTIVE。権限の有効期限は2026年12月17日15時25分11秒（日本時間）。実行ログに接続先番号とプロジェクト ID の記載なし。

権限の照会結果は次の通り。変更操作を試すことなく、指定した10項目を確認した。

| 結果 | 確認した操作 |
|---|---|
| 許可1件 | プロジェクトの基本情報の取得 |
| 許可なし9件 | プロジェクトの権限変更、プロジェクトの更新、権限の定義の作成、サービスアカウントとしての操作、API の有効化、Cloud Run サービス作成、ジョブ実行、秘密値の読取り、イメージ等のアップロード |

照会対象外の権限を網羅した検査ではない。契約・請求内容、Cloud Run の配備と稼働、未許可の版での実際の拒否はこの試験で確認していない。

[照会専用ジョブ](https://github.com/MassyuRed/mashos-api/blob/c918348dcce6678568baf3947fc6755801edd384/.github/workflows/emlis-validation-read.yml)を既存の起動試験から分離した。[初回](https://github.com/MassyuRed/mashos-api/actions/runs/49733144070/attempts/1)は GitHub の発行情報が想定と一致。Google への通信はない。GitHub の環境 `emlis-validation-read` は移行準備用の1ブランチに限定し、タグを許可していない。

1. 管理者の Cloud Shell で [設定プログラム](https://github.com/MassyuRed/mashos-api/blob/2f5c97c9e2ea1e504acac832f4248f7870db101e/ops/cloud_run/github_read.py) の固定版を照合する。SHA-256 は `488c6663262313933306f192699d94a07a061337f1147a6f1287ef94256c35ab`。対象 ID と Google の応答が一致し、状態が ACTIVE の場合のみ処理する。
2. 認証・照会用に IAM、Resource Manager、Service Account Credentials、Security Token Service を有効化する。外部の実行元を照合する専用プールとプロバイダーを作り、所有者・リポジトリ・実行者の数値 ID、ブランチ、push、環境、実行ファイルと版、GitHub 提供の実行機を制限する。対象はこの1つの版。長期鍵やサービスアカウントの代理実行は使わない。
3. プロジェクトへの許可は `resourcemanager.projects.get` 1項目、設定時から24時間。再実行で期限を延ばさない。期限を過ぎても API の有効化、認証設定、権限の定義、期限切れの割り当ては残る。早期停止は Google 側でこの条件付きの割り当てを外す。発行済みの認証情報に対しても権限の反映には時間差がある。
4. 結果のプロジェクト番号のみ、対象の GitHub 環境の Secret `EMLIS_VALIDATION_NUMBER` に登録。番号は行き先を指定するために使う。同じ版のジョブを再実行し、Google が認証を受け入れ、対象の番号・ID・表示名・ACTIVE が一致し、指定した10項目のうちプロジェクト情報の読取りだけが許可されたときに `EMLIS_READ_OK` となる。GitHub の初回確認だけでは接続完了と扱わない。
5. 追加の権限はこの版から取得できない。Cloud Run の配備・復旧は別の版と権限で実証する。この設定では請求・料金・既存のサーバーや日記を扱えない。

[設定の模擬試験](tests/test_github_read.py) は13件。別の対象、無効な状態、異なる発行元、許可先の追加、過大な権限、期限切れを拒否する。Google の実環境への接続結果と区別する。

参考　[Google の GitHub 認証手順](https://docs.cloud.google.com/iam/docs/workload-identity-federation-with-deployment-pipelines) ・ [権限の期限](https://docs.cloud.google.com/iam/docs/configuring-temporary-access) ・ [GitHub の再実行](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/re-run-workflows-and-jobs)

## 東京での初回起動試験

**2026年12月16日15時56分52秒、東京で4処理の起動と片付けを確認。** [GitHub の実行2](https://github.com/MassyuRed/mashos-api/actions/runs/49736778342/job/153220960410)は15時50分49秒から15時56分53秒まで。Google Cloud での初回試験に成功した。失敗時のみ許可された再試行は使わず、ここで終了。設定のやり直しと GitHub 内の事前確認は東京での起動回数に含めない。

| 処理 | 起動確認または単発処理の完了 | サービス・ジョブ削除確認 | イメージ削除確認 | 配備したイメージの照合値 |
|---|---|---|---|---|
| 受付 | 15:54:11 | 15:54:18 | 15:56:36 | `sha256:829231bf42aa47e616ddbcd58ba25aa7790e63f700f6e322030e85505c1a245e` |
| 返事の準備 | 15:54:54 | 15:55:01 | 15:56:41 | `sha256:a84b7a8b55b26d999796d06afdbed744cdb29fe55e7d232aa205f727ca2f5973` |
| 通知 | 15:55:33 | 15:55:40 | 15:56:46 | `sha256:15e69205016fec4255c793ed160e362e5916df1f8ab66a52bb8b96a682b62ab5` |
| 日次集計 | 15:56:24 | 15:56:31 | 15:56:52 | `sha256:57020ff84b4b3d0dfe465e61107dcc915db3aecfe9758a1a4a98d829aa480815` |

時刻は日本時間。内部限定の受付は `PRIVATE_STARTUP_OK`、単発3件は各1タスクが失敗・再試行なしで `ONE_TASK_OK`。各サービス・ジョブは対象のラベルを確認し、削除後の照会が404または削除日時あり。各イメージは今回のタグと版が両方404。最後に `TOKYO_FOUR_STARTUPS_CLEAN` を確認した。対象外の資材、監査ログや保管領域の解放状況はこの判定に含まない。

**試験後の状態**　Render の4件は試験前と同じ版で全件 live。東京の試験に本番 DB、AI、実通知、決済を接続していない。4処理は単独で順に起動した。次に検証するのは、架空の入力を受け付けてから返事を保存・再読するまでの引継ぎと、中断時の欠落・重複、通知と集計の連携、前版への復旧。新しい版の配備には別の許可が必要。

12月16日、Render の API・ワーカー・配信・日次集計の稼働版が[準備資料](README.md)の基準と変わっていないことを確認。GitHub の [実行1](https://github.com/MassyuRed/mashos-api/actions/runs/49736778342/attempts/1) は15時41分に終了。固定した4つの入力からすべてのコンテナを作成し、外部通信なしで起動した。GitHub が発行する実行元の情報も確認した。この段階の Google 呼び出しは0件。各処理の合計は約1.23 GB（圧縮前の重複を含む）。認証・権限・安全な削除等の模擬試験は今回11件と従来25件で計36件通過。

**実施範囲**　[試験プログラム](https://github.com/MassyuRed/mashos-api/blob/144293eedcb7d03b5ee253a5aba57db79b18917d/ops/cloud_run/tokyo_probe.py) は GitHub の同じ版と実行に固定。認証設定上は実行2と3に限定。初回成功により実行3の使用条件は満たさない。今回の許可は2027年1月15日15時45分44秒（日本時間）まで。期限内でも追加試験や別の版の配備に流用しない。

| 検証対象 | 東京の試験条件 | この試験に含めないこと |
|---|---|---|
| 受付 | 内部通信に限定。最小0・最大1台。起動時に構成と未認証の履歴拒否を検査し、Cloud Run の起動確認で `/healthz` だけに応答 | 日記の受付・保存、外部インターネット公開 |
| 返事の準備 | 単発ジョブでワーカーと保存後の処理を読み込み、起動時の検査を行う | 常駐、実際のキューの取得、AI への送信 |
| 配信・日次集計 | 対応する起動処理を各1回ずつ単発ジョブで確認。定時実行なし | 通知の送信、日付の更新、集計の保存、停止中の問い通知 |

**設定時の修正**　保管場所の権限に直接期限を設定したところ、Google が INVALID_ARGUMENT を返した。試験サーバーの起動前で、実行回数は消費していない。Artifact Registry は[権限の条件を直接設定できるサービス](https://docs.cloud.google.com/iam/docs/resource-types-with-conditional-roles)に含まれていない。[再開用の設定](https://github.com/MassyuRed/mashos-api/blob/704e8f6883f90e7c4aeae5ca5fdd49fcfbf6278f/ops/cloud_run/tokyo_setup.py) は、全地域を通じて今回の専用保管場所だけであることを確認する。試験用プロジェクトに同じ期限で保管権限を付ける。期間中に同じプロジェクトに増やす保管場所にも権限が及ぶ。別の保管場所や本番資材はここへ置かない。

**権限**　[当初の設定](https://github.com/MassyuRed/mashos-api/blob/4857a20a70e51b7a2287d5199c9c8ddd5018e52c/ops/cloud_run/tokyo_setup.py) は検証専用。GitHub 環境 `emlis-validation-tokyo` は準備ブランチ1本に限定。保管担当と配備担当、権限を付けない実行用4アカウントに分ける。試験の許可は最長30日、実行時の認証は各10分。配備担当の Cloud Run 作成・取得・実行・削除の権限は検証プロジェクト単位で、東京と対象名の指定は固定したプログラム内で行う。今回の権限では別の版の配備や本番更新は行えない。24時間の照会用権限とは独立している。試験後には API の有効化、空の保管場所、アカウント、認証設定と期限付きの権限が残る。

**見積もり**　各1 vCPU・1 GiB、サービスの課金対象を180秒、各ジョブを180秒と仮定して、計算処理は1回約0.01557米ドル。保管を2 GiB・24時間と仮定して約0.00658米ドル。1ドル150円の仮定で合計約3.3円。通常ログや通信量等も考慮し、目安は1回3〜5円。実行時間、保管期間、為替、税、無料枠、クレジット適用で変わる。上限や実際の請求額は示さない。高額な追加検査を自動で開始しない。イメージは各試験後に削除し、途中で中断した場合に備えて専用の名前で1日以上経過したものを削除対象にする。保管領域の解放には時間差がある。

[Cloud Run の料金](https://cloud.google.com/run/pricing) ・ [保管と転送の料金](https://cloud.google.com/artifact-registry/pricing) ・ [ログ料金](https://cloud.google.com/products/observability/pricing) ・ [短時間認証の制限](https://docs.cloud.google.com/iam/docs/federated-identity-supported-services) ・ [保管物の自動削除](https://docs.cloud.google.com/artifact-registry/docs/repositories/cleanup-policy)

## 自動試験の記録

東京での起動後、ローカルで照会、梱包、起動、設定作成、権限の制限と削除に関する7ファイルの試験104件が通過。これまでの試験との重複を含む。Google への接続と実際の削除の根拠は上の実行記録を用いる。

[14時59分の再試験](https://github.com/MassyuRed/mashos-api/actions/runs/49730644311)では 11b120a4 の2ジョブが成功した。DB の同時取得、1・10・100件、4処理の起動、および別ジョブの分析と削除後の期限に関する2件を含む。Google の管理画面は作業用ブラウザで HTTP 403。Cloud Shell での本人による照会だけを行った。この起動試験には Google の操作権限がない。

12月16日14時20分（日本時間）に [GitHub Actions](../../.github/workflows/emlis-cloud-run-smoke.yml) で5件すべて通過した。検証対象の版は `1d950f0c`。移行準備ブランチの指定ファイルを更新した場合だけ実行する。リポジトリの読取りだけを許可し、Google の認証、環境変数の秘密値、コンテナの外部登録は使用しない。端末でのアップロードは不要。

API・ワーカー、通知、日次の配備元3版と検証用の変更から試験用 ZIP をその場で生成した。SHA-256 は `8086cb5ae27c324b8066ec52f797dcb717a4632a94d3bd93c46b956a17a95118` で事前に作成したものと一致した。これは入力の照合値。配備先で必要なコンテナの digest は別途取得する。

この ZIP は [shell_probe.py](shell_probe.py) を実行する。Docker がベースイメージ・OS パッケージ・Python 依存を外部から取得する。各テストコンテナは外部ネットワークなし、ホストのファイル共有なし、読取り専用のルート、専用の一時領域で実行する。Cloud Run の配備、イメージの外部公開、秘密情報の読取り、請求の変更、定時実行の登録は行わない。

| 出力 | 何を確認するか |
|---|---|
| db | [PostgreSQL 17 の同時取得](tests/test_claim_race.py)。別々の2接続を同時に待たせ、初回と期限切れ後で取得者が1人になり、古い担当の書込みが拒否されるかを確認。管理用の接続も一つ使う。空の試験用 DB で、スキップは不合格 |
| api | 実際のアプリを組み立て、内部でヘルス確認と未認証の履歴拒否を確認。その後、検証専用の HTTP 受付だけを起動。コンテナ内で GET /healthz が200、業務パスが404であることを確認 |
| worker | ワーカーと入力後処理を読み込み、起動条件を確認して終了。実際の待機中の仕事を取得しない |
| push | 配信対象版の定時処理を確認して終了。配信しない |
| daily | 日次集計対象版の起動条件を確認して終了。集計は行わない |

GitHub の記録には結果とローカルのイメージ ID の先頭だけを出す。実際の Cloud Run での動作、外部サービスへの接続、契約上の許可はこの結果からは判定できない。

## 東京の初回起動用の設定

[設定生成](sandbox_plan.py) は検証用のプロジェクト ID と4種類の異なるイメージの digest を受け取る。指定 ID と検証用 ID の一致を確認し、認証済みの環境からプロジェクトの情報を読み取る。照会先の ID と ACTIVE 状態を確かめ、番号は同じ応答から取得する。別の ID、照会失敗、番号の欠落、タグ指定では設定を書き出さない。作成先はリポジトリ外の新しいフォルダに限る。生成処理によるクラウドの変更はない。

- API は内部からのみ到達できるサービス1つ。呼出し権限の確認を有効にし、最小0台、リビジョンごとに最大1台、同時処理1件。起動時に /healthz を確認する。インターネットからの疎通確認は想定しない。
- ワーカー、通知、日次は各1回の起動確認用ジョブ。各1タスク、再試行0、スケジュールなし。ワーカーの常駐と終了処理は別の検証が必要。停止中の通知は含めない。
- 全処理とも東京、1 vCPU・1 GiB、タイムアウト180秒、実行用アカウントを分離する。本番の認証情報や接続先は設定しない。
- 実際の配備前に請求先・費用と権限を確認する。検証用の保存先と専用アカウントを準備し、対象のソースからビルドして登録したイメージと digest の対応を照合する。形式だけでは生成元を保証できない。設定の作成と配備を分け、実際のアクセス許可と起動状態を確認する。

## 開発環境での再現手順

配備元3版の Git オブジェクトを用意する。履歴が浅い場合は [stage.py](stage.py) の TARGETS に指定されたコミット3つを取得してから作業する。アプリの現行作業フォルダをそのままビルドに渡さない。リポジトリのルートで実行する。

```bash
OUT="$(mktemp -d)"
python3 -B ops/cloud_run/shell_package.py "$OUT/Emlis-Check.zip"
python3 -B "$OUT/Emlis-Check.zip"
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
- [設定生成の検査](tests/test_sandbox_plan.py) は架空の照会結果で4処理の設定と誤った対象の拒否を確認した。東京ではこの設定を Cloud Run v2 に変換し、実際の起動結果を照合した。

参考　[Cloud Run の設定仕様](https://docs.cloud.google.com/run/docs/reference/yaml/v1) ・ [Cloud Run の実行条件](https://docs.cloud.google.com/run/docs/container-contract) ・ [Docker のビルド入力](https://docs.docker.com/build/concepts/context/) ・ [Docker のネットワークなし設定](https://docs.docker.com/engine/network/drivers/none/)
