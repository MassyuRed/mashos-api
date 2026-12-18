# 東京移行用のDB準備

2026年12月17日。既存のSupabaseに、初回応答、入力後処理、集計、パターン取り込み、通知、定時処理の8つのSQLをまとめて適用するための手順。[release_db.py](release_db.py) は手元の8ファイルのSHA-256を確認し、SQLを標準出力に書き出す。接続・実行は行わない。従来の6本と定時処理2本を個別に確定する手順とは併用しない。

## 適用の順序

| 操作 | 適用直後の状態 |
|---|---|
| `rehearse`（既定） | 8本を同じ取引内で作り、権限・無効化・空表を確認して、成功時も内部で全撤回する。追加したスキーマ、公開関数、トリガーの不在を確認する |
| `stage` | 非公開の6表は空。公開スキーマに追加した12関数は一般利用者とサーバーのどちらにも実行権限なし。新しい集計トリガーだけ無効。従来の受付とワーカーを継続できる |
| `resume` | 旧経路の停止と照合後、12関数をサーバーだけが実行可能。新しい集計トリガーを有効化する |
| `pause` | 新経路の停止と照合後、12関数を再び実行不可にし、新しい集計トリガーを無効化する。既存データ、送信番号、実行履歴は保持する |
| `install` | 未適用のDBを止めて一括有効化する場合専用。段階的な移行には使わない |

リポジトリ直下で次のように一つずつ生成する。どの出力も単一のDO文。実行する場合は対象プロジェクトと生成に使った版を確認し、文全体を独立した短い取引に含める。途中で分割しない。成功時に行データは返さない。

```sh
python -IB ops/cloud_run/live/release_db.py
python -IB ops/cloud_run/live/release_db.py stage
```

- 既定とstageはDB定義と権限を確認する。業務データの抽出、過去分の取り込み、AI実行、外部通知は行わない。管理表は行単位のアクセス制御を有効化し、サーバー用に必要な表と列の操作だけを許可する。非公開スキーマの3補助関数もサーバー用に限る。一般向けの公開スキーマ設定に追加しない。
- 既存の記録、ワーカーの待ち行列、利用者表を参照する外部キーが増える。対象表への書き込みと一時的に競合し得る。記録と待ち行列のロックは即時に取得できる場合だけ進め、ほかのロック待ちも1回100ミリ秒に制限する。実行時間の上限は接続側で設定する。競合、既存名、権限不一致、処理途中の失敗時は確定せず、原因と現状を確認する。通信断後の再送は避ける。
- 既存の集計予約の期限を守るトリガーは有効化直後から旧ワーカーの更新にも影響する。旧経路の受付・ワーカー・定時処理の停止、既存の予約と送信結果の照合、DBの稼働中の処理と未確定の配信が残っていないことの確認後にresumeする。移行対象外の関数や権限は変えない。時刻をまたいだ重複処理や、外部サービスの受信結果は別途照合する。
- pauseを使う前に新しい全経路を停止する。DB内の未完了の予約・処理・送信結果不明のままではpauseとresumeの両方を拒否する。処理を強制的に完了扱いしない。従来の [pause_initial.sql](pause_initial.sql) だけでは定時処理と集計トリガーは停止しない。旧版へ送信番号付きの新規入力を渡さない。
- 12月18日以降の `resume`、`pause`、`install` は、書込みを止めるロックを取った後に端末への送信結果が未確定の印 `native_dispatch_unconfirmed` を再確認する。事前の照会で0件でも、その後に未確定の印が1件あれば、状態や経過時間を問わず権限とトリガーを変更せず停止する。送信結果を照合するまで再送や切替を保留する。この変更で既に済んだ `stage` を繰り返す必要はない。通常の待機予約の引継ぎ判断は従来どおり別途行う。
- 実行権限はサーバー用の役割で確認する。管理者・オブジェクト所有者の権限は維持される。準備段階のサーバー用の役割には非公開の管理表への限定した直接権限がある。本番の鍵の引き継ぎ、アプリ側の公開・切替、旧担当の停止は独立して行う。

### 準備後の確認

次の確認は業務データを返さない。stage直後の期待値は公開関数12、一般への許可0、サーバーへの許可0、管理表6、行制御有効6、トリガーD。resume時のみサーバーへの許可が12、トリガーOとなる。実行時の完全な権限・依存検査は上の各操作の中でも行う。

```sql
with functions as (
  select oid from pg_proc where pronamespace='public'::regnamespace
    and starts_with(proname,'emlis_cloud_')
), tables as (
  select relrowsecurity from pg_class where relnamespace='emlis_delivery'::regnamespace
    and relkind='r'
)
select count(*) as rpc,
       count(*) filter(where has_function_privilege('anon',oid,'execute')
                      or has_function_privilege('authenticated',oid,'execute')) as clients,
       count(*) filter(where has_function_privilege('service_role',oid,'execute')) as server,
       (select count(*) from tables) as ledgers,
       (select count(*) from tables where relrowsecurity) as rls,
       (select tgenabled from pg_trigger where tgrelid='public.astor_jobs'::regclass
           and tgname='emlis_keep_aggregate_deadline') as trigger_state
from functions;
```

## 隔離試験

空のPostgreSQL 17.12に既存のマイグレーションと簡略化した関連表を適用して、架空の入力と予約を使う。外部DBに接続しない。試験用PostgreSQLのbinの絶対パスを環境変数 `EMLIS_TEST_PG_BIN` に指定し、Unixソケットを使えない環境では `EMLIS_RACE_LOOPBACK=1` を設定する。

```sh
python -B -m pytest -p no:cacheprovider -q ops/cloud_run/live/test_release_db.py
python -B -m pytest -p no:cacheprovider -q ops/cloud_run/live/test_handoff_snapshot.py
```

一括準備8件と引継ぎ5件を確認。成功時の撤回、別接続からの不可視、既存の入力の保持、一般権限の拒否、想定外の既定権限・依存不足・同名関数・途中失敗・書込競合の拒否、旧処理と並行した準備、二重準備の拒否、停止と再開を含む。事前照会後に別接続で未確定の印を追加した場合は、24時間より前の失敗でも停止と再開の両方を拒否し、将来の集計予約は維持した。既存DBの各関数本文、実際の権限設定、全ての分岐の初回実行、外部接続と実機配信はこの試験だけでは確認できない。

## 担当交代の前後に読み取る値

[handoff_snapshot.sql](handoff_snapshot.sql) を管理用の読み取りで使う。関数本文、利用者ID、端末情報、仕事の内容は返さない。初回の停止前・停止後、稼働確認、退避時に各1回、時刻と役割の実行状態を別に記録する。監視目的で常時繰り返さない。

- PostgreSQL 17.12 で8本の定義から作成した12関数と集計トリガー関数1本の定義を名前順に連結した SHA-256 は `0d946f7ca2de2a295f6ba4e5d27af12a64eeb2fb2c024caef90f4867c16bb430`。12月17日19時57分（日本時間）の本番と一致した。所有者、実行権、表や既存関数の定義はこの値の対象外。版が変われば差を調べる。
- 初期状態は routines 13、client_access 0、server_access 0、aggregate_trigger D。resume 後の想定は server_access 12、aggregate_trigger O。一般権限は停止中も稼働後も0件。
- running、active_attempts、expired_attempts、due、review_status と未完了の件数が残っていれば、旧担当の取得と結果の確定を調べる。deferred は将来の実行予約として引継ぎ先が処理できるか確認する。failed_24h は過去24時間だけの失敗件数。native_unconfirmed は24時間を過ぎたものも含め、送信予約後に結果が確定していない件数。送信中のものもあるため、旧担当を停止してから再照合する。1件でも残れば再送・再開を保留し、端末向け通知の受付記録と処理状態を照合する。結果不明のまま再送したり、完了とみなしたりしない。
- 読取後に仕事が増える場合がある。旧APIの書込み・旧担当の停止と、切替手順のロック下での再検査が必要。ジョブの停止完了、外部事業者の受理、端末への到着はこの照会だけでは判定できない。

### 東京のワーカーが仕事を取りに行けているか

[初回起動](../provision/ACTIVATE.md)のワーカー起動後、受付を常駐させる前に華恋が確認する。旧担当停止、書込み停止、他の試験なし、東京の版と1台稼働の確認を先に行う。確認用に利用者の記録を作ったり、仕事を取得する関数を直接呼んだりしない。

1. [集計の照会](worker_activity.sql) を本番DBで読み取り専用で実行する。起動後の初回呼出しが記録されてから、同じDBで約10秒後に独立した2回目の照会を行う。初回の返事を取得する処理と、保存後の処理を分けて調べる。結果は時刻、権限の状態、統計の世代を表す照合値、件数だけ。SQL本文や引数は取り出さない。
2. 2行を時刻順のJSON配列で [比較処理](worker_activity.py) の標準入力に渡す。各照会で両方の処理が1種類ずつ観測され、5秒から90秒の間に双方の完了回数が2以上増えた場合に限り `observed` を表示する。起動直後の未計上、停止中、権限不足、統計のリセットや集計単位の変化、DB再起動、対象が複数ある場合は `unconfirmed`。利用できない場合も統計の設定を変更せず、実際の稼働記録で確認する。
3. 回数はDBでの実行を示す。呼出元の一意な特定、1件ごとの受信、AIの応答成功、利用者の端末での受信は別に確認する。集計だけで受付の起動・公開は許可しない。初回の稼働確認に限り実行し、定期監視には使わない。

[隔離試験](test_worker_activity.py) は専用の一時DBでのみ実行する。PostgreSQL 17 の pg_stat_statements を読み込んで初回と保存後の取得を別々に実行し、管理者の照会、片方の停止、統計リセット、権限の停止を確認する。
