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
    "provision/import_secrets.py": "38e0ea2d0fbaf950abe9fccf959889d620bf8968f6daa0012d64d1f92e2f841e",
    "deploy/rollout.py": "c709cbe067b33f8c68b2ed813b0babe9232a965dfdfc8f932804044d5453e742",
    "provision/schedules.py": "f54f619a1883a887d5eb83d18a464c594a227a302e156718660f6f4ab8700759",
    "provision/activate.py": "212ca97685b47a3467193740332ffef69ff193731534647d6abb8c8531889da7",
    "provision/logging_guard.py": "2c4ffd42f775dee79047aa1b58926bb1c719b0816a3910261f05e984c03343cf",
    "provision/from_render.py": "b6947b8d27927beeb8ef2ed70b41540e16f55eacdd79e1ba9260cd8e7f86404c",
    "provision/measure_settings.py": "8889d5bb7ef15fbfb8f380d91af6827794c438f6346f682c9dcfc31e013dccfe",
    "provision/measure_tokyo.py": "1de25027842862a16c1da1f559412b78a3ab5273e1ba826c6ead9d3a4a2e0d51",
    "provision/private_images.json": "7fea76d4ecb241b75ac3678f958bf999e36b7ac3972e40d5ecdb61df84bd09ee",
    "live/measure/entry.py": "b7f9a67e0b126a44e97ea937451a0ee10ec5eb46479d0dadc49cbe20436dfcc3",
    "live/measure/trial.py": "c7eff6dcd07d8a7aa2f17c10b1bbccb7a92098a354157609cb5f182f7509f18e",
    "live/measure/database.py": "bd8872a4225f905aae7ef99eae257d4453d282da6aa67eb975eb00c99fe4f64a",
    "live/measure/images.py": "e3b079d9426996ab15ed339ff582c7ff7d3e7800d1a8587e21b43ef97024f89f",
    "live/measure/schema.json": "9a2f35933aa1054b4adbb5d0716914230debe5ab556fc0d2a11a5e4b470c76d9",
    "live/measure/Dockerfile": "a5dbf2bee88c2432925b27ea5957d36b6b0532c6357701875a75ac3f966b7489",
    "provision/measure_login.py": "2b3959b218d4190679fd7b1c21e82d947e5cbfe41c11c0c0f397b008341bb9bf",
    "provision/finish_upload.py": "8cb5a8287fdfd153cc858e10120cc7ad8077cab2a47970c8df51ef41f64c5750",
    "live/measure/monolithic.py": "16f032fa4d18639687667bf7b1388ac4d42383be30ea2342f50bfbcf27eaeb23",
    "live/measure/split.py": "3a539fe04933d676c2a86bcf912d557b5f95e56265b35a9f2baf1ba7eb61be77"
}

def main():
    revision, *extra = sys.argv[1:]
    if extra and (len(extra) != 1 or not re.fullmatch("m[a-f0-9]{14}",extra[0]) or
                  hashlib.sha256(extra[0].encode()).hexdigest() !=
                  "a15433e0d4d73829a83935780b310c525566f7d3748aaafe493af22ad1b35308"):
        raise SystemExit("Emlis-STOP interruption")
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
        command = [sys.executable, "-IB", str(Path(workspace) / "provision/measure_tokyo.py"),
                   "--apply", "--registered-only"]
        if extra:
            command.extend(["--after-create",extra[0]])
        raise SystemExit(subprocess.call(command))


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, Exception):
        raise SystemExit("Emlis-STOP setup")
