"""One-time transition from the empty private install. No outside access by default."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import resource
import runpy
import sys
import os

HERE = Path(__file__).resolve().parent
FIRST = runpy.run_path(str(HERE / "first.py"))
BRIDGE = runpy.run_path(str(HERE / "from_render.py"))
LINK = runpy.run_path(str(HERE / "attach.py"))
OFFLINE, PROJECT, require = FIRST["OFFLINE"], FIRST["PROJECT"], FIRST["require"]
ADMIN = LINK["A"]
LOGGING = runpy.run_path(str(HERE / "logging_guard.py"))


def verify_route(query, config, api):
    state, _, (service, *_) = LOGGING["inspect"](query, config)
    require(state == "enabled", "request-log-storage")
    require(service.get("ingress") == "INGRESS_TRAFFIC_INTERNAL_ONLY"
            and not service.get("invokerIamDisabled"), "private-api")
    if api != "https://api.emlis.app":
        expected = f"https://emlis-api-{config['number']}.asia-northeast1.run.app"
        require(api == expected and not service.get("defaultUriDisabled")
                and expected in [service.get("uri"), *service.get("urls", [])], "tokyo-api")


def verify_billing(settings):
    # The live webhook must still be able to reconcile a paid subscription
    # while the two independent checkout flags stay off in create.CLOSED.
    cfg = settings["api"]
    require(cfg["EMLIS_STRIPE_ENABLED"] == "true" and cfg["EMLIS_STRIPE_MODE"] == "live"
            and cfg["EMLIS_STRIPE_ACCOUNT_DELETE_GUARD"] == "true"
            and cfg["EMLIS_STRIPE_SECRET_KEY"].startswith(("sk_live_", "rk_live_"))
            and cfg["EMLIS_STRIPE_WEBHOOK_SECRET"].startswith("whsec_")
            and cfg["EMLIS_STRIPE_PORTAL_CONFIGURATION_ID"].startswith("bpc_")
            and all(cfg[key].startswith("price_") for key in
                    ("EMLIS_STRIPE_PLUS_PRICE_ID", "EMLIS_STRIPE_PREMIUM_PRICE_ID"))
            and cfg["EMLIS_STRIPE_PLUS_PRICE_ID"] != cfg["EMLIS_STRIPE_PREMIUM_PRICE_ID"],
            "stripe-live-notifications")
    require(cfg["EMLIS_STRIPE_WEB_ORIGIN"] in cfg["MYMODEL_CORS_ORIGINS"].split(","),
            "stripe-return-origin")


def preflight_secrets(project, number, settings):
    """Compare every existing secret before allowing the first new write."""
    config = BRIDGE["CONFIG"]
    require({role: set(values) for role, values in settings.items()} == config["ALLOWED"],
            "secret-setting-set")
    client = config["client"](config["admin_token"](project, number), number)

    class Absent(Exception):
        pass

    def read_only(path, body=None, optional=False):
        # Only a missing secret is new. Never repair an existing, incomplete
        # import or grant access during this check.
        require(body is None, "secret-incomplete")
        result = client(path, optional=optional)
        if optional and result is None:
            raise Absent
        if ":getIamPolicy" in path:
            require(result.get("bindings"), "unexpected-access")
        return result

    # Check the three worker settings used in Tokyo first, then all remaining
    # normalized settings, including worker values inherited from the API.
    measured = [("worker", "EMLIS_NATURAL_REPLY_" + suffix)
                for suffix in ("ENDPOINT", "MODEL", "API_KEY")]
    all_keys = {(role, key) for role, values in settings.items() for key in values}
    for role, key in measured + sorted(all_keys.difference(measured)):
        try:
            config["provision"](read_only, project, number, role, key, settings[role][key])
        except Absent:
            continue


def load(path):
    return json.loads(path.read_bytes(), object_pairs_hook=LINK["P"]["unique"])


def run(images, allowed, origins, audience, api, *, owner_login=False):
    require(sys.stdin.isatty(), "private-terminal")
    source, project, number = PROJECT["discover"]()
    require(project and sha256((number + ":" + project).encode()).hexdigest() == allowed,
            "target")
    require(PROJECT["billing"](project) and PROJECT["billing"](project) == PROJECT["billing"](source),
            "billing")
    config = OFFLINE["config"](project, number)
    initial = OFFLINE["plan"](project, number, images)
    verify_route(ADMIN["connect"](config), config, api)
    private = Path.home() / ".emlis-production"
    private.mkdir(mode=0o700, exist_ok=True)
    require(private.resolve() == private and private.stat().st_uid == os.getuid()
            and private.stat().st_mode & 0o077 == 0, "private-directory")
    filename = private / "refs.json"
    if filename.exists():
        require(not filename.is_symlink() and filename.stat().st_uid == os.getuid()
                and filename.stat().st_mode & 0o077 == 0, "private-refs")
        refs = load(filename)
        require(refs["project"] == project and refs["number"] == number, "ref-target")
        query = ADMIN["connect"](refs)
        pending = LINK["attach"](query, refs, images)
        if pending:
            print("登録済みの設定参照を使って非公開の接続設定を再開します。")
            require(input("適用する場合は yes を入力してください。\n").strip() == "yes", "cancelled")
            LINK["attach"](query, refs, images, apply=True)
        print("Emlis-CONFIG-PRIVATE")
        return
    else:
        args = argparse.Namespace(number=number, project=project, out=str(filename), apply=True,
                                  api_origin=api, cors_origins=origins, google_audience=audience)
        overrides = BRIDGE["inputs"](args)
        # A fresh installation must be wholly closed and contain no credentials.
        # Resumption above reuses only the pinned, credential-free reference map.
        ADMIN["inspect"](ADMIN["connect"](config), config, initial, set())
        print("Emlis Production の4件が非公開で実設定のない状態です。")
        print("Render の接続鍵・署名ファイル・テスト利用者の設定を東京の Secret Manager に保管します。")
        print("利用料が発生します。受付は実際の接続先で起動確認します。公開・配信・購入開始は行いません。")
        if owner_login:
            print("一時ログインは更新権限を伴います。4件の登録対象だけを読み、保管前にログアウトします。")
        print("データの取扱い、接続元、通知先の確認後に限り yes を入力してください。")
        require(input().strip() == "yes", "cancelled")
        resource.setrlimit(resource.RLIMIT_CORE, (0,0))
        if owner_login:
            payload = runpy.run_path(str(HERE / "link_login.py"))["collect"](overrides)
        else:
            payload = BRIDGE["collect"](BRIDGE["render"](), overrides)
        settings = BRIDGE["CONFIG"]["normalize"](payload)
        verify_billing(settings)
        preflight_secrets(project, number, settings)
        del settings
        BRIDGE["transfer"](args, payload)
        del payload
        refs = load(filename)
        require(refs["project"] == project and refs["number"] == number, "ref-target")
        LINK["attach"](ADMIN["connect"](refs), refs, images, apply=True)
        print("Emlis-CONFIG-PRIVATE")
        if not owner_login:
            print("Renderの一時キーを失効させてください。")


def main():
    cli = argparse.ArgumentParser(allow_abbrev=False)
    cli.add_argument("--api-origin")
    cli.add_argument("--cors-origins")
    cli.add_argument("--google-audience", choices=("endpoint","origin","keep"))
    cli.add_argument("--apply", action="store_true")
    cli.add_argument("--owner-login", action="store_true")
    args = cli.parse_args()
    images = load(HERE / "private_images.json")
    require(set(images) == set(LINK["P"]["KINDS"]), "image-set")
    if not args.apply:
        print("Emlis-OFFLINE no cloud access")
        return
    require(args.api_origin and args.cors_origins and args.google_audience, "endpoints")
    run(images, load(HERE / "first.json")["target_hash"], args.cors_origins, args.google_audience, args.api_origin,
        owner_login=args.owner_login)


if __name__ == "__main__":
    try:
        main()
    except (Exception, KeyboardInterrupt):
        raise SystemExit("Emlis-STOP configuration-review") from None
