# P7 評価資料の再検証

旧観測応答の人手評価と判定記録の再現に使う Python モジュールを保管しています。通常の API とワーカーからは読み込みません。

評価記録に入っている `services/ai_inference/emlis_ai_p7_*.py` は検証当時のファイル名です。記録の照合に使うため、そのまま保持しています。モジュール本体はこのディレクトリ内の同名ファイルです。

既存のテストと手動評価ツールがそれぞれ読み込み先を設定します。リポジトリ直下で次のコマンドを実行できます。

```sh
python -m pytest -q ai/tests/test_emlis_p7_p5_actual_local_review_20260710.py
python ai/tools/emlis_p7_p5_actual_local_review.py --help
```

評価者の回答や原文を含むファイルは、従来どおりリポジトリ外の専用ディレクトリだけで扱います。
