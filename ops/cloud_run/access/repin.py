"""One owner-only change to the existing GitHub provider, via setup_link.py."""
from http.client import HTTPException
import sys
import time

OLD = "36818cb4815e1288269ea73badbdc3c4178aa590"
NEW = "636ae43cb3aa063845a3fbc6c76ec18bbd82a320"
IAM = "https://iam.googleapis.com/v1/"


def snapshot(query, boot, setup, new):
    require = boot.require
    pool = query(IAM + setup.pool)
    require(pool["name"] == setup.pool and pool["displayName"] == boot.MARK
            and pool["state"] == "ACTIVE" and not pool.get("disabled")
            and pool.get("mode", "FEDERATION_ONLY") in ("MODE_UNSPECIFIED", "FEDERATION_ONLY"),
            "policy-pool")
    name = setup.pool + "/providers/" + boot.PROVIDER
    page = query(IAM + setup.pool + "/providers?pageSize=2")
    require(not page.get("nextPageToken") and not page.get("unreachable")
            and [p["name"] for p in page["workloadIdentityPoolProviders"]] == [name], "policy-shared")
    doc = query(IAM + name)
    oidc = doc["oidc"]
    require(doc["name"] == name and doc["state"] == "ACTIVE" and not doc.get("disabled")
            and not doc.get("actorProviders") and oidc["issuerUri"] == boot.ISSUER
            and not oidc.get("allowedAudiences") and not oidc.get("jwksJson")
            and oidc.get("discoveryUri", "") in ("", boot.ISSUER + "/.well-known/openid-configuration")
            and doc["attributeMapping"] == setup.mapping
            and doc["attributeCondition"] in (setup.condition, new), "policy-provider")
    return pool, doc


def run(link, action):
    boot = link["FIRST"]["boot"]
    require = boot.require
    require(action in ("inspect", "apply") and sys.stdin.isatty() and sys.stdout.isatty(),
            "policy-terminal")
    cfg = link["LOGGING"]["target"]()  # project discovery + first.json target hash
    setup = boot.Setup(cfg["project"], cfg["number"], OLD)
    mapping, new = boot.identity(NEW)
    require(link["FIRST"]["POLICY"] == OLD and OLD != NEW and mapping == setup.mapping
            and setup.condition.count(OLD) == 2 and setup.condition.replace(OLD, NEW) == new,
            "policy-pins")
    query = link["ADMIN"]["connect"](cfg)
    pool, before = snapshot(query, boot, setup, new)
    if before["attributeCondition"] == new:
        print("Emlis-RELEASE-POLICY", NEW)
        return
    print("Emlis-RELEASE-POLICY", OLD)
    if action == "inspect":
        return
    print("東京の通常更新を許すGitHub手順を次の版に限定します。", NEW)
    print("外部の受付確認を /app/bootstrap に変更した版です。権限の追加や再配備は行いません。")
    print("通常更新と他の管理操作を停止し、対象の版を確認してください。")
    start = time.monotonic()
    require(input("変更する場合は " + NEW[:12] + " を入力してください。\n").strip() == NEW[:12],
            "cancelled")
    # No provider etag. Verify again, then submit only the exact condition
    # once. Never roll back or replay if a response is lost.
    require(snapshot(query, boot, setup, new) == (pool, before), "policy-changed")
    require(time.monotonic() - start <= 900, "policy-expired")
    body = {"name": before["name"], "attributeCondition": new}
    try:
        op = query(IAM + body["name"] + "?updateMask=attributeCondition", body, "PATCH")
        require(not op.get("error"), "policy-inspect")
    except (OSError, HTTPException, ValueError):
        pass
    for delay in (0, 1, 2, 4, 8, 16):
        if delay:
            time.sleep(delay)
        try:
            current, after = snapshot(query, boot, setup, new)
        except (OSError, HTTPException, ValueError):
            continue
        require(current == pool and dict(after, attributeCondition=setup.condition) == before,
                "policy-changed")
        if after["attributeCondition"] == new:
            print("Emlis-RELEASE-POLICY", NEW)
            return
    raise SystemExit("Emlis-STOP policy-inspect")
