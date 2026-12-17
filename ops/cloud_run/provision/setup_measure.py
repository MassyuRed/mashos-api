"""Pinned synthetic first-reply measurement. Run only from a personal Cloud Shell."""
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
    "provision/import_secrets.py": "baede12a9ac27d33b16bfe0205c82151b8ddbcfdf156b40b67f580980d4953c7",
    "deploy/rollout.py": "c709cbe067b33f8c68b2ed813b0babe9232a965dfdfc8f932804044d5453e742",
    "provision/schedules.py": "ca1ff57a36fa07d8d2fd8e7c3bc4d934d417ceca9269c988159996199a03ea53",
    "provision/activate.py": "0e1cbc91002ce6fc6cc270d38b1c77c437cf815a6f3c2115222dbec8ece65dc0",
    "provision/logging_guard.py": "2c4ffd42f775dee79047aa1b58926bb1c719b0816a3910261f05e984c03343cf",
    "provision/from_render.py": "34fb0b85f1bda42000dc8c63c794dc5a8e7c3a0e9ab165ca135170666c64281a",
    "provision/measure_settings.py": "aa13ef544a41a58d3e8923fdf7cd654c59505b295ee274fc2593fdc27e4900a6",
    "provision/measure_tokyo.py": "4d272e5d37ce857bc0b4339ed73b19c6015caaef663bf245f24be1bdf6183ff0",
    "provision/private_images.json": "c0068ba43876d0f02298a512fa3a3215c3a3305f7287df7f4f984a2db4ed33bb",
    "live/measure/entry.py": "984a4b710c74b596d2f57d7a00085ee242d4f18e82bcee459e15564902232a42",
    "live/measure/trial.py": "6a3279c5db6b6f9227f9a7a89135abccc8e0488efb948ca09085b65d642a3545",
    "live/measure/database.py": "bd8872a4225f905aae7ef99eae257d4453d282da6aa67eb975eb00c99fe4f64a",
    "live/measure/images.py": "1bc1f152920993579cd2f3fe53bf43914def868de5b305470c6ba0e14fbf0a9c",
    "live/measure/schema.json": "9a2f35933aa1054b4adbb5d0716914230debe5ab556fc0d2a11a5e4b470c76d9",
    "live/measure/Dockerfile": "8a1f21c353bc13eea2d4796a8cb6a15daebcc39a99bdd47f4aa43997a89ab718"
}

def main():
    revision, = sys.argv[1:]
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
        raise SystemExit(subprocess.call([sys.executable, "-IB", str(Path(workspace) / "provision/measure_tokyo.py"), "--apply"]))


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, Exception):
        raise SystemExit("Emlis-STOP setup")
