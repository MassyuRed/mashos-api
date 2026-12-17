"""Pinned, owner-only first connection in Cloud Shell. Offline unless explicitly requested."""
import hashlib
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile


FILES = {
    "access/bootstrap.py": "f02980b6d673d42d6213c41aee03c72f78cf896a416e0ecd6969631312750620",
    "access/project.py": "669c7bb5fcb53fecc21903f113ac0eb833a128331f8692eae68efe6ece783ec8",
    "provision/first.py": "d65048e26d73c9fcf9e8c45da308b5d88ebd7e7a940feb13a9f45fee1072af38",
    "provision/first.json": "ee7ea648e347aadf8392ccb1dcb7146b138a73bc54a519f9d7412d7c391248a3",
    "provision/offline.py": "f8909c944e91407b69b80a615881edfad1065c9088aa1352cbc290a534754803",
    "provision/create.py": "7fe1576cced7069db5899a7ecad7aec627011b42567b0617818140c1fba048bd",
    "provision/import_secrets.py": "38e0ea2d0fbaf950abe9fccf959889d620bf8968f6daa0012d64d1f92e2f841e",
    "deploy/rollout.py": "c709cbe067b33f8c68b2ed813b0babe9232a965dfdfc8f932804044d5453e742",
    "provision/schedules.py": "536d230791f84d2a13b9e8ac97472f7aaea1179d341fe6ac3169d6c4e6d62ed8",
    "provision/activate.py": "aeb3c28ff0ebc014ba568a765c8a09502716f3fc0fe900b29289405ada825f27",
    "provision/logging_guard.py": "2c4ffd42f775dee79047aa1b58926bb1c719b0816a3910261f05e984c03343cf",
    "provision/attach.py": "2432867c2ebc2b8c1cc7559f1e4d8228099547232d97f5f90baa5e8ceebf3147",
    "provision/from_render.py": "b6947b8d27927beeb8ef2ed70b41540e16f55eacdd79e1ba9260cd8e7f86404c",
    "provision/measure_settings.py": "8889d5bb7ef15fbfb8f380d91af6827794c438f6346f682c9dcfc31e013dccfe",
    "provision/measure_login.py": "2b3959b218d4190679fd7b1c21e82d947e5cbfe41c11c0c0f397b008341bb9bf",
    "provision/link_login.py": "5d3a8f9935eaffe506e3ff39100adfb688b1b0a68f9613151cfedcc4b7b5faa5",
    "provision/link_private.py": "941bbc62bdd54426e15f0a8f48f192be32880b40e8983101aae562ca6ae23201",
    "provision/private_images.json": "7fea76d4ecb241b75ac3678f958bf999e36b7ac3972e40d5ecdb61df84bd09ee"
}


PLAY = {"provision/play_notifications.py": "4177fde3fe26b9ac3cfbf628dbb29c24fd7dec862712d8de0d63ae71aa13e28a"}


def prepare(root, revision, play=False):
    base = "https://raw.githubusercontent.com/MassyuRed/mashos-api/" + revision + "/ops/cloud_run/"
    for name, digest in ({**FILES, **PLAY} if play else FILES).items():
        path = root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        subprocess.run(["curl", "-q", "-fsS", "--proto", "=https", "--retry", "2", "--max-time", "60",
                        "--max-filesize", "524288", "-o", str(path), base + name], check=True)
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise SystemExit("Emlis-STOP link-source")
    # Load the entire login path before asking for approval. No session starts on import.
    here = root / "provision"
    runpy.run_path(str(here / "link_login.py"))
    link = runpy.run_path(str(here / "link_private.py"))
    return link, link["load"](here / "private_images.json"), link["load"](here / "first.json")["target_hash"]


def main(argv):
    if not argv:
        print("Emlis-OFFLINE no cloud access")
        return
    revision, *options = argv
    if not re.fullmatch("[a-f0-9]{40}", revision):
        raise SystemExit("Emlis-STOP revision")
    if options[:1] == ["--play"]:
        if len(options) != 3 or options[2] not in ("inspect", "tokyo", "render"):
            raise SystemExit("Emlis-STOP play-options")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            link, _, _ = prepare(root, revision, play=True)
            runpy.run_path(str(root / "provision/play_notifications.py"))["run"](link, *options[1:])
        return
    verify = options == ["--verify"]
    if not verify:
        if len(options) != 4 or options[0] != "--apply" or options[3] not in ("endpoint", "origin", "keep"):
            raise SystemExit("Emlis-STOP link-options")
        if not sys.stdin.isatty() or not sys.stdout.isatty():
            raise SystemExit("Emlis-STOP private-terminal")
    with tempfile.TemporaryDirectory() as folder:
        link, images, target = prepare(Path(folder), revision)
        if verify:
            print("Emlis-LINK-VERIFIED")
            return
        _, api, origins, audience = options
        config = link["BRIDGE"]["CONFIG"]
        # Show only canonical, non-secret addresses. link_private rechecks the
        # selected production project, logging, internal ingress and image pins.
        if not all(config["origin"](x) and "onrender.com" not in x and not x.endswith("/")
                   for x in [api, *origins.split(",")]):
            raise SystemExit("Emlis-STOP link-origin")
        print("東京の受付", api)
        print("接続を許可するWebサイト", origins)
        print("Google Playの通知で照合する宛先",
              {"endpoint": api + "/subscription/webhooks/google", "origin": api,
               "keep": "現在の照合値を維持"}[audience])
        link["run"](images, target, origins, audience, api, owner_login=True)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (KeyboardInterrupt, Exception):
        raise SystemExit("Emlis-STOP link-setup") from None
