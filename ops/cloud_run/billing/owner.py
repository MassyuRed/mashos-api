"""Load verified Cloud Shell controls. The default action only inspects readiness."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
from pathlib import Path
import re
import runpy
import subprocess
import tempfile

SOURCES = {
    "billing/checkout.py": "9e2da221e1f4512cac814196d886c48268ab4cf31686ae99436e2e7545dd2139",
    "provision/setup_link.py": "198d444578685e59aae7900dcc7063c976789f6fbe7d420619171601fa8e959e",
    "access/bootstrap.py": "f02980b6d673d42d6213c41aee03c72f78cf896a416e0ecd6969631312750620",
    "access/repin.py": "94c5aae425e33fd917cdc2c273245a04f5f2903199c2dbf5084734527ea4ad6d",
    "access/project.py": "669c7bb5fcb53fecc21903f113ac0eb833a128331f8692eae68efe6ece783ec8",
    "provision/first.py": "d65048e26d73c9fcf9e8c45da308b5d88ebd7e7a940feb13a9f45fee1072af38",
    "provision/first.json": "ee7ea648e347aadf8392ccb1dcb7146b138a73bc54a519f9d7412d7c391248a3",
    "provision/offline.py": "f8909c944e91407b69b80a615881edfad1065c9088aa1352cbc290a534754803",
    "provision/create.py": "7fe1576cced7069db5899a7ecad7aec627011b42567b0617818140c1fba048bd",
    "provision/import_secrets.py": "b90c58036ffd224c55f87cdad3d696f51cdec6d1a06dbab6b46207da024250eb",
    "deploy/rollout.py": "c709cbe067b33f8c68b2ed813b0babe9232a965dfdfc8f932804044d5453e742",
    "provision/schedules.py": "d9aee64be764025776addd367bcf2b85b98a79b241622e5c5aa978c009d0c4e8",
    "provision/activate.py": "5b7310556bb4a5309d34ee2a7e7653f42702758ba6365f10d4dd73e5f86552c9",
    "provision/logging_guard.py": "2c4ffd42f775dee79047aa1b58926bb1c719b0816a3910261f05e984c03343cf",
    "provision/attach.py": "2432867c2ebc2b8c1cc7559f1e4d8228099547232d97f5f90baa5e8ceebf3147",
    "provision/from_render.py": "8f0345cc5e514ab30c9a7c55267e7a8fb771d40997a90b6a85c05127dd9115bf",
    "provision/measure_settings.py": "8889d5bb7ef15fbfb8f380d91af6827794c438f6346f682c9dcfc31e013dccfe",
    "provision/measure_login.py": "dbee903e781ed10ccc416ba7b234dbae708d8b6c86bf252b4a400408081d04c3",
    "provision/link_login.py": "89bd83e14a2f0d94291ba723194dd17246fbd4a77e88bfdf5262cab97f51e560",
    "provision/link_private.py": "30711226f553959cec8e5e5c2824da9351827e3744590833857902b75a138188",
    "provision/play_notifications.py": "7f6e70535df71897ee6c48fefb35ba5fd7598c114a431bb72909cb766c56aad9",
    "provision/api_access.py": "0da73d6a5e16efdb4f8d0b08dff8f29a706b28c0c8bb29bcd2b1df05b9e9c6a6",
    "provision/timers.py": "8ff1ef4e727e95af8cd5373118e1b198b9efcb881727186f63603f5c8015a62d",
    "provision/handoff.py": "adf0aef4108f8901239a4e2626dc4cd2e5a9f93eaff1a759b4543f89cbe3e080",
    "provision/billing_probe.py": "c8f23f8bb7d2898f6d1453999070c1ceafaf20aafa8dbcea021ffce9496bdaad",
}


def prepare(root, revision, fetch=subprocess.run):
    if not re.fullmatch("[0-9a-f]{40}", revision):
        raise ValueError("source")
    prefix = f"https://raw.githubusercontent.com/MassyuRed/mashos-api/{revision}/ops/cloud_run/"

    def load(entry):
        name, expected = entry
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        fetch(["curl", "-q", "-fsS", "--proto", "=https", "--retry", "2", "--max-time", "60",
               "--max-filesize", "524288", "-o", str(path), prefix + name], check=True, timeout=200)
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError("source")

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(load, SOURCES.items()))
    return runpy.run_path(str(root / "billing/checkout.py"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("revision")
    parser.add_argument("action", choices=["inspect", "open-app", "close-app", "start-plus", "start-early-plus", "add-premium", "stop"],
                        default="inspect", nargs="?")
    args = parser.parse_args()
    try:
        with tempfile.TemporaryDirectory() as directory:
            operator = prepare(Path(directory), args.revision)
            try:
                operator["main"](["--" + args.action])
            except operator["Stop"] as exc:
                print("Emlis-STOP", str(exc))
                raise SystemExit(1)
    except (Exception, KeyboardInterrupt):
        raise SystemExit("Emlis-STOP preparation-or-connection") from None
