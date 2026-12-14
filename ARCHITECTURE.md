# Emlis の API とワーカー

**API とワーカーは同じコミットから起動します。** このリポジトリのサービス本体は [ai/services/ai_inference](ai/services/ai_inference/) にあります。Render では API とワーカーを独立したサービスとして動かし、それぞれの起動コマンドと環境設定を使います。

| 入口 | 担当 |
|---|---|
| [app.py](ai/services/ai_inference/app.py) | アプリと Web の認証、記録の保存、応答、ピース、分析、購読、通知設定の HTTP 窓口 |
| [astor_worker.py](ai/services/ai_inference/astor_worker.py) | 保存後の集計、マップ、問い、アプリと Web の通知を処理 |
| [astor_job_types.py](ai/services/ai_inference/astor_job_types.py) | ワーカーと稼働確認コマンドで共用する処理の一覧 |
| [astor_job_queue.py](ai/services/ai_inference/astor_job_queue.py) | Supabase の astor_jobs への登録、取得、実行権の照合、完了・再試行 |
| [supabase/migrations](supabase/migrations/) | DB の変更。手動復元用の SQL は [rollback](supabase/rollback/) に分離 |

## 一件の記録の扱い

- 感情入力の保存と生成の完了は別に扱います。本人の原入力、問いに対する回答、訂正と、AI が生成した内容を区別します。回答や再試行で入力件数を増やしません。
- [CMEE](ai/services/ai_inference/cocolon_meaning_experience_engine/) では、誰の経験か、いつの話か、何が起きたか、本人はどう受け取ったかを区別します。本人への返答、作品としてのピース、分析の文章や図、わたしを知る問いには、それぞれの生成と公開の条件があります。
- ピースの画像化に月間上限はありません。本人・作品の版・再送の確認とプラン別の編集条件を維持します。過去の利用上限は [旧端末に返す表示の変換](ai/services/ai_inference/api_piece_v2.py) だけに使います。
- Web 通知は [API での登録](ai/services/ai_inference/api_web_push.py) と [配信直前の資格確認・送信](ai/services/ai_inference/web_push.py) を分けています。保留中に内容が更新された場合は、先に処理を始めたワーカーが新しい登録を完了扱いにしないようにします。

## 変更の確認

1. 共通の作業元で API とワーカーを一緒に検証します。通知は [登録・配信・再試行の試験](ai/tests/contract/test_api_worker_web_push.py)、処理一覧と監視は [ワーカー運用資料](ai/docs/WORKER_OPERATIONS.md) を参照してください。
2. Render には検証済みの同じコミットを指定します。片方の切り替え中には前の版と同時に動くことがあります。キューに残る処理と保存済みの記録を読み取れることを確認します。
3. API の起動と認証、ワーカーの処理、キューの滞留・失敗、両サービスが実際に稼働させているコミットを照合します。DB の変更はサービスの配備と別に履歴を確認します。

過去の人手評価を再現する場合は [P7 評価用ツール](ai/tools/p7_review/) を使います。通常のサービス起動時に評価用の検索パスを追加する必要はありません。
