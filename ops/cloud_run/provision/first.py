"""Cloud Shell: create the four closed production resources and restrict routine updates."""
import hashlib
import json
from pathlib import Path
import re
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PROJECT = runpy.run_path(str(HERE.parent / "access" / "project.py"))
OFFLINE = runpy.run_path(str(HERE / "offline.py"))
P = OFFLINE["P"]
boot = PROJECT["boot"]
require = P["require"]
POLICY = "36818cb4815e1288269ea73badbdc3c4178aa590"


def install(images, expected):
    source, project, number = PROJECT["discover"]()
    require(project and hashlib.sha256((number + ":" + project).encode()).hexdigest() == expected,
            "wrong-project")
    require(PROJECT["billing"](project) and PROJECT["billing"](project) == PROJECT["billing"](source),
            "billing")
    config = OFFLINE["config"](project, number)
    specs = OFFLINE["plan"](project, number, images)
    require(sys.stdin.isatty(), "interactive-only")
    print("Emlis Production の東京に非公開の受付・ワーカー・通知・日次処理を準備します。")
    print("実データ・実際の接続鍵は使いません。受付の起動検査などは課金対象です。")
    print("受付は待機時0台、ワーカーは0台、定時起動なし。Renderは変更しません。")
    print("指定のGitHub手順に、この4件の版の更新と実行用アカウントの使用を許可します。")
    require(input("続行するには yes を入力してください。\n").strip().lower() in {"yes", "はい"}, "cancelled")
    require(PROJECT["discover"]() == (source, project, number), "target-changed")
    print("東京の配備物と権限を確認しています。", flush=True)
    setup = boot.Setup(project, number, POLICY, apply=True, bind=True)
    # Check deployment identity without adding privileges or creating accounts.
    boot.Setup(project, number, POLICY).run()
    query = P["connect"](config)
    stage = "preflight"

    def traced(url, body=None, optional=False):
        nonlocal stage
        actor = next((k for k, v in P["KINDS"].items()
                      if "/"+v+"/emlis-"+k in url or "Id=emlis-"+k in url), "project")
        method = "verify" if body is None else "validate" if "validateOnly=true" in url else "submit"
        if "/operations/" not in url:
            stage = actor + "-" + method
        try:
            return query(url, body, optional)
        except SystemExit as error:
            raise SystemExit(str(error) + " " + stage) from None

    try:
        P["provision"](config, specs, traced)
    except (KeyError, TypeError, AttributeError, ValueError, OSError) as exc:
        field = str(exc.args[0]) if isinstance(exc, KeyError) and exc.args else ""
        field = field if re.fullmatch(r"[A-Za-z]{1,40}", field) else "response"
        raise SystemExit("Emlis-STOP " + stage + " " + field) from None
    print("4件の更新権限を設定しています。数分かかります。", flush=True)
    setup.run()
    print("Emlis-PRIVATE-BOUND")


if __name__ == "__main__":
    try:
        pin = json.loads((HERE / "first.json").read_bytes(), object_pairs_hook=P["unique"])
        install(pin["images"], pin["target_hash"])
    except (KeyboardInterrupt, EOFError):
        raise SystemExit("Emlis-STOP interrupted")
    except subprocess.TimeoutExpired:
        raise SystemExit("Emlis-STOP timeout")
    except Exception:
        raise SystemExit("Emlis-STOP response")
