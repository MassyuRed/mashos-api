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


def load(path):
    return json.loads(path.read_bytes(), object_pairs_hook=LINK["P"]["unique"])


def run(images, allowed, origins, audience, api):
    require(sys.stdin.isatty(), "private-terminal")
    source, project, number = PROJECT["discover"]()
    require(project and sha256((number + ":" + project).encode()).hexdigest() == allowed,
            "target")
    require(PROJECT["billing"](project) and PROJECT["billing"](project) == PROJECT["billing"](source),
            "billing")
    config = OFFLINE["config"](project, number)
    initial = OFFLINE["plan"](project, number, images)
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
        print("データの取扱い、接続元、通知先の確認後に限り yes を入力してください。")
        require(input().strip() == "yes", "cancelled")
        resource.setrlimit(resource.RLIMIT_CORE, (0,0))
        payload = BRIDGE["collect"](BRIDGE["render"](), overrides)
        BRIDGE["CONFIG"]["normalize"](payload)
        BRIDGE["transfer"](args, payload)
        del payload
        refs = load(filename)
        require(refs["project"] == project and refs["number"] == number, "ref-target")
        LINK["attach"](ADMIN["connect"](refs), refs, images, apply=True)
        print("Emlis-CONFIG-PRIVATE")
        print("Renderの一時キーを失効させてください。")


def main():
    cli = argparse.ArgumentParser(allow_abbrev=False)
    cli.add_argument("--api-origin")
    cli.add_argument("--cors-origins")
    cli.add_argument("--google-audience", choices=("endpoint","origin","keep"))
    cli.add_argument("--apply", action="store_true")
    args = cli.parse_args()
    images = load(HERE / "private_images.json")
    require(set(images) == set(LINK["P"]["KINDS"]), "image-set")
    if not args.apply:
        print("Emlis-OFFLINE no cloud access")
        return
    require(args.api_origin and args.cors_origins and args.google_audience, "endpoints")
    run(images, load(HERE / "first.json")["target_hash"], args.cors_origins, args.google_audience, args.api_origin)


if __name__ == "__main__":
    try:
        main()
    except (Exception, KeyboardInterrupt):
        raise SystemExit("Emlis-STOP configuration-review") from None
