"""Inspect aggregate results and leftovers. Optional explicit cleanup. Never launches a trial."""
import hashlib
from pathlib import Path
import re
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
    "provision/import_secrets.py": "b90c58036ffd224c55f87cdad3d696f51cdec6d1a06dbab6b46207da024250eb",
    "deploy/rollout.py": "c709cbe067b33f8c68b2ed813b0babe9232a965dfdfc8f932804044d5453e742",
    "provision/schedules.py": "cf468e68e1ab91293b7631146db404785aa94e1c0c8682845a1d258c161f4972",
    "provision/activate.py": "5b7310556bb4a5309d34ee2a7e7653f42702758ba6365f10d4dd73e5f86552c9",
    "provision/logging_guard.py": "2c4ffd42f775dee79047aa1b58926bb1c719b0816a3910261f05e984c03343cf",
    "provision/from_render.py": "8f0345cc5e514ab30c9a7c55267e7a8fb771d40997a90b6a85c05127dd9115bf",
    "provision/measure_settings.py": "8889d5bb7ef15fbfb8f380d91af6827794c438f6346f682c9dcfc31e013dccfe",
    "provision/measure_tokyo.py": "f4cf30f1b7c33fb386a06bf2fd333d32179f77d8e82dcfdf48ef8e6272c7198b",
    "provision/private_images.json": "775d032c498aa1475ca0f6051d457cabc97d071105ac8ef28ac2ddee21dc50ec",
    "live/measure/images.py": "c1aa9c9f57d08685f7ae6e84924b474bdf79cddff34791b2f9080353f07763d6",
    "provision/recover_measure.py": "19df846e2b745debaa409996d16a183a99237c7331f0efc1670190d4f2dfa969",
    "provision/measure_login.py": "dbee903e781ed10ccc416ba7b234dbae708d8b6c86bf252b4a400408081d04c3",
    "provision/finish_upload.py": "8cb5a8287fdfd153cc858e10120cc7ad8077cab2a47970c8df51ef41f64c5750"
}

def main():
    revision, *rest = sys.argv[1:]
    if rest and not (len(rest) == 2 and rest[0] == "--cleanup" and re.fullmatch("m[a-f0-9]{14}",rest[1])):
        raise SystemExit("Emlis-STOP arguments")
    action = rest or ["--inspect"]
    if not re.fullmatch("[a-f0-9]{40}", revision):
        raise SystemExit("Emlis-STOP revision")
    root = "https://raw.githubusercontent.com/MassyuRed/mashos-api/" + revision + "/ops/cloud_run/"
    with tempfile.TemporaryDirectory() as workspace:
        for name, expected in FILES.items():
            output = Path(workspace) / name
            output.parent.mkdir(exist_ok=True, parents=True)
            subprocess.run(["curl", "-q", "-fsS", "--proto", "=https", "--retry", "2", "--max-time", "60",
                            "-o", str(output), root + name], check=True)
            if hashlib.sha256(output.read_bytes()).hexdigest() != expected:
                raise SystemExit("Emlis-STOP source")
        raise SystemExit(subprocess.call([sys.executable, "-IB", str(Path(workspace) / "provision/recover_measure.py"), *action]))


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, Exception):
        raise SystemExit("Emlis-STOP setup")
