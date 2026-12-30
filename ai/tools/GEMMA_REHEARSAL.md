# Emlis の Gemma 4 26B-A4B 移行リハーサル

2026年12月31日 JST。専用の作業用GPUで架空入力を使うための候補版。本番は9Bを継続する。このブランチには配備要求、固定費の追加、利用者の記録の複製、DB移行を含めない。

## 採用前に満たしたいこと

- 本人の言葉を残すことを最優先とする。生成成功、CMEEの受理、保存後の表示、内容の正しさを別々に確認する。PlusとPremiumでは過去の感情を当日に移さず、訂正後に再び同じ話題が出たときの受け取り方を確認する。
- マップは項目の数のほかに、同じ発言を重ねていないか、選択を支える別々の根拠があるかを見る。関連のない記録にも線を引く修正は採用しない。もしもルートの3案、非公開のピース、再操作時に二重保存がないことを独立に見る。
- 本番の既存監視、障害通知、復旧用ボリュームと起動設定を残す。GPU一枚に2つを常駐させる想定は置かない。作業用での試験中も本番に接続しない。月額費用の増える選択は収益が出た後に見直す。

## 検証の準備

作業用に借りている専用 A5000 24GB、Linux x86_64、CUDA 12.8 用。作業場所は権限0700の独立したディレクトリとし、旧環境・旧モデルとは分ける。新しい配布物と展開先に約16GBの余裕を見ておく。旧環境はこのリハーサル用にローカルホストのみを受け付け、ポート18289、gpu_start.sh、仮想環境 env と従来の2種の認証ファイルを持つ構成。起動前に旧環境の通常応答を保存し、待機中も含めて依頼が残っていないこと、他に利用中の処理がないことを確認する。スクリプト自身に利用者の受付を止める機能はない。

1. この版の ai/tools の serve_emlis_natural_reply.py、serve_emlis_gemma_candidate.py、emlis_gemma_map.py、rehearse_emlis_gemma.py と ai/services/ai_inference の analysis_plan_source_choices.py、analysis_merge_wire.py、analysis_merge_response_parser.py を同じ相対パスで置く。ライブラリ以外のアプリ設定や利用者の秘密は持ち込まない。
2. 旧環境の Python で lm-format-enforcer の導入元が `817f944fcc8851917c40300a47f62d1defc3ffc3` であることを確認。0.11.3 の表記だけでは不足。作業用で調べた同パッケージの Python ファイル21本をパス順に連結した SHA-256 は `a0c8a7a36d4c193643f3caf8c6013b705bbfef45b76aa212e03b4233095bc2ed`。AIの仮想環境で以下を実行する。

```python
from importlib.metadata import distribution
import hashlib, json
d = distribution('lm-format-enforcer')
print(json.loads(d.read_text('direct_url.json') or '{}').get('vcs_info', {}).get('commit_id'))
files = sorted(f for f in d.files if str(f).startswith('lmformatenforcer/') and str(f).endswith('.py'))
print(len(files), hashlib.sha256(b''.join(d.locate_file(f).read_bytes() for f in files)).hexdigest())
```

3. [公式QATモデル](https://huggingface.co/google/gemma-4-26B-A4B-it-qat-q4_0-gguf/tree/d1c082be9cf3c8a514acf63b8761f4b41935842e)の gemma-4-26B_q4_0-it.gguf を gemma.gguf として配置。[llama.cpp b13843](https://github.com/ggml-org/llama.cpp/releases/tag/b13843) の llama-b13843-bin-ubuntu-cuda-12.8-x64.tar.gz の SHA-256 が `1595c94ed09c61ccdbf365f359fd1335c465875c73b124b65634ddb2f932e38e` であることを確かめてから tools 配下に展開。スクリプトは重み、サーバー本体の両方を再照合する。
4. 試験では作業用のIDと既存の9B単体プロセスのPIDを作業者が確認して指定する。作業用以外では実行しない。実行例の変数は既知の値を別途用意する。監視処理を含むので実行中に端末を閉じない。

```sh
python3 -IB ai/tools/rehearse_emlis_gemma.py \
  --drained-work-pod "$WORK_POD_ID" --old-root "$WORK_9B_ROOT" \
  --old-pid "$WORK_9B_PID" --seconds 1800
```

## 切り替え中に確認すること

- 旧プロセスのコマンド、作業場所、ポート、状態が一致した時だけ対象の9Bを終了する。作業用Podは稼働を維持する。起動しない場合は supervisor の経過、backend.log、bridge.log の段階名と終了状態を確かめる。本文・生成案・認証ヘッダーはログに含めない。
- `candidate_ready` の後、127.0.0.1 の18732番で /healthz が200。外部にポートを開放しない。18731番のモデルとの間は別の一時鍵。自然文とピースには natural.key、マップともしもには analysis.key を作業プロセスから直接読み、鍵の内容を表示せず送る。一時鍵は3種類ともリハーサル終了時に破棄する。
- 既存クライアントの model は移行検証用の互換名。候補の実モデルは X-Emlis-Backend に `gemma-4-26B-A4B-it-Q4_0` と返る。実モデル名と版、応答形式の版を独立に追跡できるよう本番接続の前に受け手と保存側を更新する。旧名のまま本番の9Bとして集計しない。
- 架空記録で認証の分離、期限切れ、生成打ち切り、再試行、入力と応答の対応、全プランの保存後の再読を確認。出力の一部が欠けた時や形式不正では保存しない。単発、短文20件同時、100件を最大20件並行の混在で確認。分析は4枠中最大2枠。残りの枠を日記やピースが使える。4枠合計65,536トークン、各16,384。受付からの全体時間とGPU内の生成時間を分けて記録する。

## 作業用を戻す

- 正常終了では同じ作業場所に `finish` ファイルを置く。時間上限、子プロセス終了、連続3回の状態確認失敗、監視処理への通常の終了要求でも旧起動処理に戻る。監視自体が強制終了された場合やマシン停止は別の障害。既存の復旧用9B一式を保持し、稼働中のプロセスを確かめてから復旧する。自動で新規GPUを契約しない。
- `old_service_ready` だけで完了にしない。旧18289番で自然文の再生成を行い、切替前の同じ入力の回答と比較する。候補2ポートの閉鎖、一時鍵の破棄、9Bが1プロセスだけで稼働していることを確認。
- 本番に進む際は、利用者への案内と受付制御、未完了ジョブの引き継ぎ、同意撤回、実際の認証と監視、旧モデルへの切り戻しを含む別の手順が必要。結果が基準を満たしてMashが移行を決めるまで現行設定を維持する。
