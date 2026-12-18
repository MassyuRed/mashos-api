"""One-time transition from the empty private install. No outside access by default."""
import argparse
import base64
import fcntl
from hashlib import sha256
import hmac
import json
from pathlib import Path
import re
import resource
import runpy
import stat
import sys
import os
from unicodedata import normalize
from urllib.parse import unquote
from uuid import UUID

HERE = Path(__file__).resolve().parent
FIRST = runpy.run_path(str(HERE / "first.py"))
BRIDGE = runpy.run_path(str(HERE / "from_render.py"))
LINK = runpy.run_path(str(HERE / "attach.py"))
OFFLINE, PROJECT, require = FIRST["OFFLINE"], FIRST["PROJECT"], FIRST["require"]
ADMIN = LINK["A"]
LOGGING = runpy.run_path(str(HERE / "logging_guard.py"))
PLAY = runpy.run_path(str(HERE / "play_notifications.py"))
BILLING = runpy.run_path(str(HERE / "billing_probe.py"))
# NIST SP 800-186, P-256 subgroup order. The Cloud Shell bundle uses only
# the standard library and never signs a message to check a VAPID key.
P256_ORDER = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551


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
    require(cfg.get(BRIDGE["BYPASS"]) == "false" and BRIDGE["BYPASS_USERS"] not in cfg,
            "purchase-policy")
    require(cfg["EMLIS_STRIPE_ENABLED"] == "true" and cfg["EMLIS_STRIPE_MODE"] == "live"
            and cfg["EMLIS_STRIPE_ACCOUNT_DELETE_GUARD"] == "true"
            and re.fullmatch(r"(?:sk|rk)_live_[!-~]+", cfg["EMLIS_STRIPE_SECRET_KEY"])
            and re.fullmatch(r"whsec_[!-~]+", cfg["EMLIS_STRIPE_WEBHOOK_SECRET"])
            # Match api_stripe_web.stripe_id. A prefix alone can leave the
            # live webhook unavailable or silently drop the Premium price.
            and re.fullmatch(r"bpc_[A-Za-z0-9_]{1,150}", cfg["EMLIS_STRIPE_PORTAL_CONFIGURATION_ID"])
            and all(re.fullmatch(r"price_[A-Za-z0-9_]{1,150}", cfg[key]) for key in
                    ("EMLIS_STRIPE_PLUS_PRICE_ID", "EMLIS_STRIPE_PREMIUM_PRICE_ID"))
            and cfg["EMLIS_STRIPE_PLUS_PRICE_ID"] != cfg["EMLIS_STRIPE_PREMIUM_PRICE_ID"],
            "stripe-live-notifications")
    require(cfg["EMLIS_STRIPE_WEB_ORIGIN"] in cfg["MYMODEL_CORS_ORIGINS"].split(","),
            "stripe-return-origin")
    # Apple requires a positive numeric app ID to authenticate production
    # notifications. Google compares the verified sender email literally.
    try:
        app_id = int(cfg["COCOLON_IAP_APPLE_APP_ID"])
    except ValueError:
        app_id = 0
    require(app_id > 0, "apple-app-id")
    # The current review and test accounts and signed Sandbox notifications
    # rely on subscription_config.get_apple_try_sandbox. Never enable it here.
    require(cfg["COCOLON_IAP_APPLE_TRY_SANDBOX"].strip().lower() in {"1", "true", "yes", "on"},
            "apple-sandbox")
    require(re.fullmatch(r"[^@\s]+@[^@\s]+", cfg["COCOLON_IAP_GOOGLE_PUBSUB_SERVICE_ACCOUNT_EMAIL"].strip()),
            "google-push-sender")


def verify_shared(settings, *, stage=False):
    """Compare the destinations of shared work, without copying one role's credentials."""
    api, worker = settings["api"], settings["worker"]
    # The worker handles the initial reply. Analysis history is bound to the
    # selector, endpoint and model across processes, not to the transport key.
    for key in ("EMLIS_NATURAL_REPLY_ENDPOINT", "EMLIS_NATURAL_REPLY_MODEL",
                "COCOLON_ANALYSIS_MODEL_ENDPOINT", "COCOLON_ANALYSIS_MODEL"):
        require(api[key] == worker[key], "model-route")
    require(api["COCOLON_ANALYSIS_MODEL_SOURCE"].strip()
            == worker["COCOLON_ANALYSIS_MODEL_SOURCE"].strip(), "model-route")

    # Each FCM sender builds the destination URL with the project's ID from
    # its own file. Different service accounts can target the same project.
    projects = set()
    for role in ("api", "worker", "push"):
        cfg = settings[role]
        if cfg["FCM_PUSH_ENABLED"].strip().lower() in {"1", "true", "yes", "y", "on"}:
            project = json.loads(cfg["FCM_SERVICE_ACCOUNT_FILE"])["project_id"]
            require(isinstance(project, str) and project.strip(), "fcm-project")
            projects.add(project)
    require(len(projects) <= 1, "fcm-project")

    # Registration and delivery must use the same VAPID identity and pilot.
    enabled = [cfg["EMLIS_WEB_PUSH_ENABLED"] == "true" for cfg in (api, worker)]
    require(enabled[0] == enabled[1], "web-push-mode")
    if enabled[0]:
        key = "EMLIS_WEB_PUSH_VAPID_PRIVATE_KEY"
        require(hmac.compare_digest(api[key].encode(), worker[key].encode()), "web-push-key")
        # Mirror web_push.web_push_config before pinning version 1. Matching
        # malformed keys disable delivery even when the pilot IDs agree.
        encoded = api[key]
        require(re.fullmatch(r"[A-Za-z0-9_-]{43}", encoded), "web-push-key")
        raw = base64.urlsafe_b64decode(encoded + "=")
        require(base64.urlsafe_b64encode(raw).rstrip(b"=") == encoded.encode()
                and 0 < int.from_bytes(raw, "big") < P256_ORDER, "web-push-key")
        if stage:
            return  # No contact address or pilot values in this phase.
        for cfg in (api, worker):
            require(re.fullmatch(r"(?:mailto:[A-Za-z0-9._+%-]+@|https://)(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,63}",
                                 cfg["EMLIS_WEB_PUSH_VAPID_SUBJECT"]), "web-push-subject")

        def pilot(cfg):
            ids = {v.strip() for v in cfg["EMLIS_WEB_PUSH_ALLOWED_USER_IDS"].split(",")}
            try:
                require(all(UUID(v).int and str(UUID(v)) == v for v in ids), "web-push-pilot")
            except ValueError:
                raise SystemExit("Emlis-STOP web-push-pilot") from None
            return ids

        require(pilot(api) == pilot(worker), "web-push-pilot")


def verify_destinations(settings, overrides):
    require(all(settings["api"][key] == value for key, value in overrides.items()),
            "destination-mismatch")
    # Plain legacy names and noncanonical origins were rejected by the
    # importer. Also catch URL/IDNA encodings in the less constrained fields.
    for role in ("api", "worker"):
        for key in ("EMLIS_NATURAL_REPLY_ENDPOINT", "COCOLON_ANALYSIS_MODEL_ENDPOINT",
                    "EMLIS_WEB_PUSH_VAPID_SUBJECT", BRIDGE["AUDIENCE"]):
            value = normalize("NFKC", unquote(settings[role].get(key, ""))).casefold()
            value = value.replace("。", ".").replace("\t", "").replace("\r", "").replace("\n", "")
            require("onrender.com" not in value, "legacy-destination")


def preflight_secrets(project, number, settings, pending=None, *, stage=False):
    """Compare every existing secret before allowing the first new write."""
    config = BRIDGE["CONFIG"]
    expected = config["selected"]() if stage else config["ALLOWED"]
    require({role: set(values) for role, values in settings.items()} == expected,
            "secret-setting-set")
    client = config["client"](config["admin_token"](project, number), number)

    def read_only(path, body=None, optional=False):
        require(body is None, "secret-incomplete")
        return client(path, optional=optional)

    # Check the three worker settings used in Tokyo first, then all remaining
    # normalized settings, including worker values inherited from the API.
    measured = [("worker", "EMLIS_NATURAL_REPLY_" + suffix)
                for suffix in ("ENDPOINT", "MODEL", "API_KEY")]
    all_keys = {(role, key) for role, values in settings.items() for key in values}
    for role, key in measured + sorted(all_keys.difference(measured)):
        if stage and (role, key) in measured:
            require(read_only("/" + config["secret_id"](role, key), optional=True) is not None, "measured-missing")
        config["provision"](read_only, project, number, role, key, settings[role][key],
                            pending=pending, check=True, seal=stage and (role, key) not in measured)


def load(path):
    return json.loads(path.read_bytes(), object_pairs_hook=LINK["P"]["unique"])


def private_file(path, reason):
    require(os.path.lexists(path), reason)
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
            and info.st_nlink == 1 and info.st_mode & 0o077 == 0, reason)


def source_subscription(config, project, audience):
    # The existing subscription explicitly authenticates the full endpoint.
    # Check access before opening the temporary Render session.
    require(project and audience in ("endpoint", "keep"), "play-endpoint")
    row = PLAY["subscription"](ADMIN["connect"](config), project)
    require(row == PLAY["routed"](row, PLAY["RENDER"]), "play-source")
    return row


def verify_source(config, project, before, settings, *, stage=False):
    api = settings["api"]
    require(api[PLAY["SENDER"]] == before["pushConfig"]["oidcToken"]["serviceAccountEmail"],
            "play-source-sender")
    require(api[PLAY["AUDIENCE"]] == PLAY["tokyo"](config) + PLAY["PATH"], "play-endpoint")
    if not stage:
        BILLING["verify"](BILLING["RENDER"], api[BILLING["KEY"]])
    require(PLAY["subscription"](ADMIN["connect"](config), project) == before, "play-source-changed")


def run(images, allowed, origins, audience, api, *, play_project, owner_login=False, stage=False):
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
    lock = os.open(private, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Emlis-STOP link-running") from None
        connect_private(private, lock, project, number, config, initial, images, origins, audience, api, owner_login, play_project, stage)
    finally:
        os.close(lock)


def connect_private(private, lock, project, number, config, initial, images, origins, audience, api, owner_login, play_project, stage):
    filename = private / "refs.json"
    resume = os.path.lexists(filename)
    if stage:
        require(not resume and owner_login and audience == "endpoint" and sys.stdout.isatty(),
                "stage-options")
    require(audience in ("origin", "endpoint", "keep"), "google-audience")
    args = argparse.Namespace(number=number, project=project, out=str(filename), apply=not resume,
                              api_origin=api, cors_origins=origins, google_audience=audience)
    overrides = BRIDGE["inputs"](args)
    # The importer only creates version 1 or verifies byte-for-byte equality.
    # Remember the exact approved request, including the keep/override choice,
    # without storing or retrieving any additional secret values.
    pin = private / "destinations.sha256"
    binding = sha256(json.dumps([project, number, audience, overrides],
                                sort_keys=True).encode()).hexdigest().encode("ascii")
    pinned = os.path.lexists(pin)
    if resume or pinned:
        private_file(pin, "destination-binding")
        with pin.open("rb") as stream:
            require(hmac.compare_digest(stream.read(65), binding), "destination-mismatch")
    importer = BRIDGE["CONFIG"]
    pending = importer["Pending"](private)
    require(not pending.identifier or (pinned and not resume), "pending-state")
    if resume:
        private_file(filename, "private-refs")
        refs = load(filename)
        require(refs["project"] == project and refs["number"] == number, "ref-target")
        LINK["P"]["plan"](refs, images)  # Fixed role, name and version for every reference.
        query = ADMIN["connect"](refs)
        pending = LINK["attach"](query, refs, images)
        if pending:
            print("登録済みの設定参照を使って非公開の接続設定を再開します。")
            require(input("適用する場合は yes を入力してください。\n").strip() == "yes", "cancelled")
            LINK["attach"](query, refs, images, apply=True)
        print("Emlis-CONFIG-PRIVATE")
        return
    else:
        # A fresh installation must be wholly closed and contain no credentials.
        # Resumption above reuses only the pinned, credential-free reference map.
        ADMIN["inspect"](ADMIN["connect"](config), config, initial, set())
        require(api == PLAY["tokyo"](config), "play-endpoint")
        source = source_subscription(config, play_project, audience)
        print("Emlis Production の4件が非公開で実設定のない状態です。")
        if stage:
            seal_technical(config, initial, play_project, source, overrides, pin, binding, pending, pinned)
            return
        print("Render の接続鍵・署名ファイル・テスト利用者の設定を東京の Secret Manager に保管します。")
        print("東京ではストア購入の確認を必須に固定します。開発用の確認省略設定は引き継ぎません。")
        print("利用料が発生します。受付は実際の接続先で起動確認します。公開・配信・購入開始は行いません。")
        if owner_login:
            print("一時ログインは更新権限を伴います。4件の登録対象だけを読み、保管前にログアウトします。")
        print("Playの送信者を照合し、Renderの決済受付へ購入情報のない空の署名試験を行います。")
        print("データの取扱い、接続元、通知先の確認後に限り yes を入力してください。")
        require(input().strip() == "yes", "cancelled")
        resource.setrlimit(resource.RLIMIT_CORE, (0,0))
        if owner_login:
            payload = runpy.run_path(str(HERE / "link_login.py"))["collect"](overrides)
        else:
            payload = BRIDGE["collect"](BRIDGE["render"](), overrides)
        settings = BRIDGE["CONFIG"]["normalize"](payload)
        verify_destinations(settings, overrides)
        verify_billing(settings)
        preflight_secrets(project, number, settings, pending)
        verify_shared(settings)
        verify_source(config, play_project, source, settings)
        del settings
        # Persist before transfer: an interruption after refs.json is written
        # must not allow a different set of destinations to be attached.
        if not pinned:
            importer["write_private"](pin, binding)
        args.link_lock = lock
        BRIDGE["transfer"](args, payload)
        del payload
        refs = load(filename)
        require(refs["project"] == project and refs["number"] == number, "ref-target")
        LINK["attach"](ADMIN["connect"](refs), refs, images, apply=True)
        print("Emlis-CONFIG-PRIVATE")
        if not owner_login:
            print("Renderの一時キーを失効させてください。")


def seal_technical(config, initial, play_project, source, overrides, pin, binding, pending, pinned):
    """Keep v1 in Tokyo without granting access, attaching resources or activating the app."""
    project, number = config["project"], config["number"]
    importer = BRIDGE["CONFIG"]
    pairs = {(role, key) for role, keys in importer["selected"]().items() for key in keys}
    targets = pairs - importer["MEASURED"]
    active = pending.identifier
    require(len(pairs) == 85 and len(targets) == 82 and (not active or active in
            {importer["secret_id"](r, k) for r, k in targets}), "technical-scope")
    print("東京に技術設定82件（DB・決済・通知・AIの本番用の鍵を含む）を保管します。保管料が発生し得ます。")
    print("東京ではストア購入の確認を必須に固定します。開発用の確認省略設定は引き継ぎません。")
    print("利用者IDと通知用連絡先の設定6件は取得しません。新たな権限付与、接続、公開、配信はしません。")
    print("Renderの一時ログインには更新権限があります。読取りだけに使い、保管前に解除します。")
    require(input("保管のみ実行する場合は yes を入力してください。\n").strip() == "yes", "cancelled")
    resource.setrlimit(resource.RLIMIT_CORE, (0,0))
    payload = runpy.run_path(str(HERE / "link_login.py"))["collect"](overrides, stage=True)
    settings = importer["normalize"](payload, stage=True)
    del payload
    verify_destinations(settings, overrides)
    verify_billing(settings)
    verify_shared(settings, stage=True)
    verify_source(config, play_project, source, settings, stage=True)
    preflight_secrets(project, number, settings, pending, stage=True)
    query = ADMIN["connect"](config)
    verify_route(query, config, PLAY["tokyo"](config))
    ADMIN["inspect"](query, config, initial, set())
    if not pinned:
        importer["write_private"](pin, binding)
    client = importer["client"](importer["admin_token"](project, number), number)

    def storage(path, body=None, optional=False):
        require(body is None or path.startswith("?secretId=") or path.endswith(":addVersion"),
                "stage-write")
        return client(path, body, optional=optional)

    order = sorted(targets, key=lambda p: (importer["secret_id"](*p) != active, p))
    for i, (role, key) in enumerate(order, start=1):
        importer["provision"](storage, project, number, role, key,
                              settings[role][key], pending=pending, seal=True)
        if i % 10 == 0:
            print("保管確認", i, "/ 82", flush=True)
    require(not pending.identifier, "sealed-pending")
    preflight_secrets(project, number, settings, pending, stage=True)
    del settings
    ADMIN["inspect"](ADMIN["connect"](config), config, initial, set())
    print("Emlis-STAGED 85/91 sealed=82 deferred=6")


def main():
    cli = argparse.ArgumentParser(allow_abbrev=False)
    cli.add_argument("--api-origin")
    cli.add_argument("--cors-origins")
    cli.add_argument("--google-audience", choices=("endpoint","origin","keep"))
    cli.add_argument("--play-project")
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
        play_project=args.play_project, owner_login=args.owner_login)


if __name__ == "__main__":
    try:
        main()
    except (Exception, KeyboardInterrupt):
        raise SystemExit("Emlis-STOP configuration-review") from None
