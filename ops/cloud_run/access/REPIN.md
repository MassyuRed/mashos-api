# 通常更新に使う GitHub 手順の版を一度だけ入れ替える

現在の許可版 `36818cb4815e1288269ea73badbdc3c4178aa590` から、外部の起動確認を `/app/bootstrap` に変更する `636ae43cb3aa063845a3fbc6c76ec18bbd82a320` への変更専用。手順の用意だけでは Google 側も GitHub 側も切り替わらない。

1. GitHub の通常更新と他の管理操作を止め、実行中の処理が終わったことを確認する。対象リポジトリの両コミットを照合し、差分が外部確認とその試験だけであることを確認する。新しい版が GitHub から利用できることも確認する。
2. 管理者の Cloud Shell で、照合済みの [setup_link.py](../provision/setup_link.py) に、その管理者手順の40桁のコミット番号と `--release-policy inspect` を渡す。表示は Google 側が許可する版。旧版と新版以外は停止する。管理者手順のコミット番号と通常更新用の版は別に扱う。
3. 旧版の場合に限り、同じ手順に `--release-policy apply` を渡す。画面で2つの版を照合し、変更するときだけ新版の先頭12桁を15分以内に入力する。新旧の同時許可、権限追加、鍵の作成、再配備は行わない。
4. `Emlis-RELEASE-POLICY` に続く新版の全桁を確認する。通信断等の場合は更新を再送せず `inspect` で確認する。
5. `.github/workflows/emlis-release.yml` で呼ぶ `emlis-publish.yml` の版だけを同じ新版へ変更する。別の単独コミットで [通常の inspect](../deploy/README.md) を行い、認証と4件の稼働版、外部からの受付と未認証拒否を照合する。

[Google の更新対象](https://docs.cloud.google.com/iam/docs/reference/rest/v1/projects.locations.workloadIdentityPools.providers/patch) は、本番の専用プールにある既存の GitHub 提供元の `attributeCondition` だけ。既存の11条件のうち、呼出し先の参照とそのコミット番号の2か所だけを置き換える。提供元には更新時の競合を防ぐ etag がない。変更直前と直後の再照合だけでは同時編集を防げないため、同時に別の担当が変更しないこと。結果が不明な場合は自動で元に戻さない。
