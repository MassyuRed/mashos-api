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
    "provision/import_secrets.py": "baede12a9ac27d33b16bfe0205c82151b8ddbcfdf156b40b67f580980d4953c7",
    "deploy/rollout.py": "c709cbe067b33f8c68b2ed813b0babe9232a965dfdfc8f932804044d5453e742",
    "provision/schedules.py": "ca1ff57a36fa07d8d2fd8e7c3bc4d934d417ceca9269c988159996199a03ea53",
    "provision/activate.py": "d819bf535af0ebcaaac77810d3f925cf669580009fca9890a06d417225036a45",
    "provision/logging_guard.py": "2c4ffd42f775dee79047aa1b58926bb1c719b0816a3910261f05e984c03343cf",
    "provision/from_render.py": "34fb0b85f1bda42000dc8c63c794dc5a8e7c3a0e9ab165ca135170666c64281a",
    "provision/measure_settings.py": "aa13ef544a41a58d3e8923fdf7cd654c59505b295ee274fc2593fdc27e4900a6",
    "provision/measure_tokyo.py": "cb348f906244b8dbd5b63585a9c9a8e925e199ba4e31689d28f71a6caaa96b47",
    "provision/private_images.json": "c0068ba43876d0f02298a512fa3a3215c3a3305f7287df7f4f984a2db4ed33bb",
    "live/measure/images.py": "e57fdc9a3f333ae4c04be8ce5db01d77692d06835593ad5fe6b48dac882b6107",
    "provision/recover_measure.py": "4e3df0c6cdd53a2d5be9222fd90b725f32271b1d29fede95a2a39b13e8cfcc99"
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
