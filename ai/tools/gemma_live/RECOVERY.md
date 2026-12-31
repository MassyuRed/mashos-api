# Emlis の通常復旧は Gemma 4 26B-A4B

2026-12-31 JST。会話の根拠を記録ごとに分ける版は、従来と同じモデル本体・エンジン・依存ライブラリを使い、起動側とアプリを別名で同じ保存先に置く。復旧時はこの版の restore_host.py と restore.py を使う。以前の版のファイル名を手で付け替えない。本番の RTX A5000（24GB）1枚で公式 QAT Q4_0 を実行する。推論は4枠、1枠16,384トークン。通常の復旧で9Bを選ばない。同じボリューム内の Emlis-9B-20261226 は、運営者が明示的に切り戻すときの控え。9B用ディレクトリ内の手順書は当時のもの。

## 一時的なプロセス障害

- GPUのディスクが残っていれば、標準起動時の /post_start.sh から監視を開始。推論プロセスの消失はローカルで再起動。応答サービスと接続処理の消失は外側でチェックし、他の所有者、利用中のGPU、認証不一致、未確認の版には介入しない。ディスク消失、GPU機の消失、外部への経路の変更には別途の復旧が必要。
- /usr/bin/python3 -IB /opt/emlis-9b-start/gemma_status.py は読み取り専用。guard、gemma、reply_https、analysis_https がすべて true、local が ready、last_ok_age_s が0から150なら点検時は正常。recovery_age_s は直近の復旧からの秒数。監視自体が読めないときに障害と決めつけない。
- 互換性のため監視のパスと監視サービスの期待文字列、アプリとの既存接続名には 9B が残る。実際の判定は Gemma の実行ファイルと子プロセス、ループバック、更新時刻、モデル名、応答用・分析用の認証と接続。外部の公開確認は正常・異常だけを返す。接続入口だけの成功を生成の成功とはみなさない。
- 計画停止時は受付・実行中の処理と両接続が空いていることを確認し、監視と起動の排他を守る。結果不明の生成は自動再送しない。旧版を手で起動して競合させない。

## GPU機を失った場合

1. 運営者の予算と引き継ぎ先を確認。既存の稼働機は初期化しない。空の互換Podで runpod/pytorch:1.4.1-cu1281-torch280-ubuntu2404、Python 3.12、RTX A5000、/opt と /workspace が同じローカルディスク、空き17.5GB以上を確認する。グローバルボリュームだけを /workspace-global に接続。8000、18731 はループバック限定。
2. 運営者が管理するリポジトリの確認済み版から restore_host.py と restore.py をルート専用のローカルディレクトリに用意。ボリューム上のファイルをそのまま実行しない。検証の基準はボリューム外に保持する。
3. そのディレクトリで以下を実行する。確認モードは起動用18ファイルの検査。通常モードは14分割の重み、合計、エンジン、Python依存、サービス、起動時の構成を検証して空の環境だけに展開する。鍵の再設定前には起動しない。

```bash
set -eu
umask 077
sha256sum -c <<'HASHES'
fc3c5def6e049b67ba2e1e2a8412b124eb645de6111c45cc9cf91232903ea181  restore_host.py
378eb46ceb1b85375537f5bf930498a2e51054c2afff8fbbc362ae4a4d742690  restore.py
HASHES
src=/workspace-global/Emlis-Gemma4-26B-20261231
/usr/bin/python3 -IB restore_host.py "$src" --verify-host
/usr/bin/python3 -IB restore_host.py "$src"
```

4. 既存の安全な保管先から応答用、分析用に異なる資格情報を個別に設定する。管理用認証とは分離。各環境ファイルは従来の /workspace/natural-reply.env と /workspace/analysis.env、所有者 root、権限0600。ボリューム、Git、ログに鍵や利用者の文章を置かない。
5. bash /post_start.sh の後、監視が正常になり、両経路の認証、用途違いの拒否、架空入力の応答・分析を確認する。Podが変わる場合は東京の接続先、1分ごとの監視、毎時点検の対象を更新し、架空入力の保存・再読を別途確認する。新Podの契約や接続変更は自動化していない。

## 復旧物の識別

- release-dialogue-1.json の SHA-256 は af5eedf4b22a604c391d00ae390bf2655c51750fad992f0dfaae8d2e9864a7fc。
- gemma-host-dialogue-1.tar.xz の SHA-256 は 543857af9e532b8b93a8b02ebeb9d227abf3177a85144f0ffc454a8a92ecc1fa。起動・監視5ファイルは本番の同一ファイルと照合。9Bの重みや9Bの保存フォルダへの参照は復旧に不要。
- Gemma GGUF の SHA-256 は 3eca3b8f6d7baf218a7dd6bba5fb59a56ee25fe2d567b6f5f589b4f697eca51d。エンジンは llama.cpp b13843。
- 本番で切り戻しが必要な場合、移行直前の起動・監視ファイルとローカルの旧重みを保持している。新規受付と処理中の依頼、監視の排他、対象プロセスと配備版を照合し、切り戻し後に両方の認証と生成を検証する。監視通知の基準も実モデルに合わせ直す。

- アプリは app-dialogue-1.tar.xz を使う。復旧後の runtime-index.json は ef7af7e8a80e1b867aec92522ffc03f8bad87863cd70ac05a8e26ff7d5f13cbf。旧版の復旧資料と旧版の保存物は変更していない。既存の鍵は復旧セットに含めない。
